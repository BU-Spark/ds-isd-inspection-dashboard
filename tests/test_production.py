"""Production pieces: deployment files, Drive folder lookup, the Power BI Google Sheet, Outlook,
alerts, doctor, init and unattended sign-in. Everything runs against fakes (no network)."""
from __future__ import annotations

import base64
import json
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest

import isd_pipeline.settings as settings_mod
from isd_pipeline.errors import LiveSetupError
from isd_pipeline.settings import AlertSettings, load_settings
from tests.test_live_adapters import FakeDrive


# ---------------------------------------------------------------------------
# Deployment files
# ---------------------------------------------------------------------------
def _write_dep(name: str, text: str):
    path = settings_mod.DEPLOYMENTS_DIR / f"{name}.yaml"
    path.write_text(text)
    return path


def test_deployment_overrides_base_config(monkeypatch):
    _write_dep("t1", """
mode: live
mailbox: {provider: outlook}
email_rules: {sender: {address: reports@example.org}, label: ISD}
outlook: {client_id: abc, tenant: consumers}
storage: {root_folder_name: "ISD (test)", parent_folder_id: P1}
sheets: {enabled: true}
alerts: {kind: teams, row_drop_pct: 30}
""")
    s = load_settings(deployment="t1")
    assert (s.deployment, s.mode, s.mailbox_provider) == ("t1", "live", "outlook")
    assert s.email_rules.sender_address == "reports@example.org" and s.email_rules.label == "ISD"
    assert len(s.email_rules.subjects) == 3                      # untouched base values survive the merge
    assert s.root_folder_name == "ISD (test)" and s.drive_parent_folder_id == "P1"
    assert s.sheets_enabled and s.alerts.kind == "teams" and s.alerts.row_drop_pct == 30
    assert s.outlook.client_id == "abc" and s.low_n_threshold == 10
    monkeypatch.setenv("ISD_DEPLOYMENT", "t1")
    assert load_settings().deployment == "t1"


def test_deployment_errors():
    with pytest.raises(FileNotFoundError, match="cli init"):
        load_settings(deployment="nope")
    _write_dep("bad", "mailbox: {provider: yahoo}\n")
    with pytest.raises(ValueError, match="gmail' or 'outlook"):
        load_settings(deployment="bad")


# ---------------------------------------------------------------------------
# Drive: finding the app's folder, parents, shared drives
# ---------------------------------------------------------------------------
def _drive(fake, **kw):
    from isd_pipeline.ingestion.gdrive_adapter import GoogleDriveAdapter
    return GoogleDriveAdapter(fake, retry_base_delay=0, **kw)


def test_root_folder_found_after_move_to_shared_drive():
    fake = FakeDrive()
    first = _drive(fake)
    first.ensure_folders()
    root = first.root_id
    fake.items[root]["parents"] = ["SHARED_DRIVE_FOLDER"]       # someone moves it in the Drive UI
    again = _drive(fake)
    again.ensure_folders()
    assert again.root_id == root
    assert fake.list_kwargs.get("supportsAllDrives") and fake.list_kwargs.get("includeItemsFromAllDrives")


def test_root_created_inside_parent_folder():
    fake = FakeDrive()
    d = _drive(fake, parent_folder_id="CITY_FOLDER")
    d.ensure_folders()
    assert fake.items[d.root_id]["parents"] == ["CITY_FOLDER"]


def test_parent_folder_the_app_cannot_see_gives_clear_error():
    fake = FakeDrive()
    fake.forbidden_parents.add("CITY_FOLDER")
    with pytest.raises(LiveSetupError, match="move that folder"):
        _drive(fake, parent_folder_id="CITY_FOLDER").ensure_folders()


def test_two_app_roots_ask_for_root_folder_id():
    fake = FakeDrive()
    _drive(fake).ensure_folders()
    _drive(fake, parent_folder_id="ELSEWHERE")._find_or_create_folder("Permit Inspection Automation", "ELSEWHERE", "")
    with pytest.raises(LiveSetupError, match="root_folder_id"):
        _drive(fake).ensure_folders()


# ---------------------------------------------------------------------------
# Google Sheet for Power BI
# ---------------------------------------------------------------------------
class FakeSheets:
    def __init__(self):
        self.tabs: dict[str, dict] = {}         # sid -> {title: {"id":, "values": [...]}}
        self.batches = []

    def spreadsheets(self):
        return self

    def values(self):
        return self

    def _q(self, fn):
        from tests.test_live_adapters import Req
        return Req(fn)

    def get(self, spreadsheetId, fields=None):
        book = self.tabs.setdefault(spreadsheetId, {"Sheet1": {"id": 0, "values": []}})
        return self._q(lambda: {"sheets": [{"properties": {"title": t, "sheetId": v["id"]}} for t, v in book.items()]})

    def batchUpdate(self, spreadsheetId, body):
        book = self.tabs[spreadsheetId]
        self.batches.append(body)
        replies = []
        for r in body["requests"]:
            if "addSheet" in r:
                title = r["addSheet"]["properties"]["title"]
                book[title] = {"id": len(book) + 100, "values": []}
                replies.append({"addSheet": {"properties": {"title": title, "sheetId": book[title]["id"]}}})
            if "deleteSheet" in r:
                for t in [t for t, v in book.items() if v["id"] == r["deleteSheet"]["sheetId"]]:
                    del book[t]
        return self._q(lambda: {"replies": replies})

    def clear(self, spreadsheetId, range):
        self.tabs[spreadsheetId][range.strip("'")]["values"] = []
        return self._q(lambda: {})

    def update(self, spreadsheetId, range, valueInputOption, body):
        title, cell = range.rsplit("!", 1)
        assert valueInputOption == "RAW"
        self.tabs[spreadsheetId][title.strip("'")]["values"].extend(body["values"])
        return self._q(lambda: {})


def _tabs():
    return {"requests_classified": pd.DataFrame({"status": ["on_time", "late"], "is_judged": [True, True],
                                                 "business_days_late": [0, 3],
                                                 "call_date": pd.to_datetime(["2026-10-05", "2026-10-06"])}),
            "meta": pd.DataFrame({"key": ["batch_id"], "value": ["B1"]})}


def test_to_values_keeps_numbers_booleans_and_dates():
    from isd_pipeline.dashboard.sheets_export import to_values
    v = to_values(_tabs()["requests_classified"])
    assert v[0] == ["status", "is_judged", "business_days_late", "call_date"]
    assert v[1] == ["on_time", True, 0, "2026-10-05"]
    assert to_values(pd.DataFrame({"x": [float("nan"), None]}))[1:] == [[""], [""]]


def test_sheet_created_once_and_rewritten_in_place():
    from isd_pipeline.dashboard.sheets_export import SheetsPublisher
    drive, sheets = _drive(FakeDrive()), FakeSheets()
    pub = SheetsPublisher(sheets, drive, "ISD - Power BI")
    url1 = pub.publish(_tabs())
    url2 = pub.publish(_tabs())
    assert url1 == url2 and drive.files_created == 0      # the spreadsheet is not a versioned dataset
    sid = url1.split("/d/")[1].split("/")[0]
    book = sheets.tabs[sid]
    assert "Sheet1" not in book and set(book) == {"requests_classified", "meta"}
    assert book["requests_classified"]["values"][2] == ["late", True, 3, "2026-10-06"]   # cleared, not appended twice
    assert len(book["requests_classified"]["values"]) == 3


def test_mock_run_publishes_xlsx_and_publish_failure_does_not_fail_run(env, storyline, monkeypatch):
    env.settings = env.settings.with_overrides(sheets_enabled=True)
    day = storyline["report_days"][0]
    env.deliver(day)
    res = env.run(day)
    assert res.status == "SUCCESS" and res.published_to.endswith(".xlsx")
    book = pd.read_excel(res.published_to, sheet_name=None)
    assert {"requests_classified", "on_time_summary", "holidays", "sla", "meta"} <= set(book)
    assert "contact_name" not in book["requests_classified"].columns

    import isd_pipeline.dashboard.sheets_export as se
    monkeypatch.setattr(se, "publish_to_sheets", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("quota")))
    nxt = storyline["report_days"][1]
    env.deliver(nxt)
    res2 = env.run(nxt)
    assert res2.status == "SUCCESS" and res2.manifest_updated and "quota" in res2.publish_error



def test_backfill_publishes_the_sheet_once_at_the_end(env, storyline, monkeypatch):
    import argparse

    import isd_pipeline.cli as cli
    import isd_pipeline.dashboard.sheets_export as se
    import isd_pipeline.factory as factory
    env.settings = env.settings.with_overrides(sheets_enabled=True)
    days = storyline["report_days"][:3]
    env.deliver(*days)
    calls = []
    real = se.publish_to_sheets
    monkeypatch.setattr(se, "publish_to_sheets", lambda *a, **k: calls.append(k["batch_id"]) or real(*a, **k))
    monkeypatch.setattr(cli, "_settings", lambda args: env.settings)
    monkeypatch.setattr(factory, "make_storage", lambda s: env.storage)
    args = argparse.Namespace(start=days[0], end=days[-1], include_weekends=True, publish_every_day=False)
    assert cli.cmd_backfill(args) == 0
    assert len(calls) == 1                                   # once, with the last day
    from isd_pipeline.ingestion.manifest import read_manifest
    assert calls[0] == read_manifest(env.storage)["batch_id"]

    # rerun: every day already processed, nothing new saved -> nothing to publish
    calls.clear()
    assert cli.cmd_backfill(args) == 0 and calls == []

    # new data, but the last day of the range has no email: what was saved is still published, once
    nxt = storyline["report_days"][3]
    env.deliver(nxt)
    args.start, args.end = nxt, (date.fromisoformat(nxt) + timedelta(days=1)).isoformat()
    cli.cmd_backfill(args)
    assert len(calls) == 1 and calls[0].endswith("-rc")

    # --publish-every-day keeps the old behavior
    calls.clear()
    nxt = storyline["report_days"][4]
    env.deliver(nxt)
    args.start = args.end = nxt
    args.publish_every_day = True
    assert cli.cmd_backfill(args) == 0 and len(calls) == 1


# ---------------------------------------------------------------------------
# Outlook (Microsoft Graph)
# ---------------------------------------------------------------------------
class Resp:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


SUBJ = "Permit Inspection Request - Building Summary"


def _graph(status_for=None):
    msgs = [
        {"id": "m1", "conversationId": "c1", "subject": SUBJ, "receivedDateTime": "2026-11-02T12:03:00Z",
         "bodyPreview": "report", "from": {"emailAddress": {"name": "Microsoft Power BI",
                                                            "address": "no-reply-powerbi@microsoft.com"}}},
        {"id": "m2", "conversationId": "c2", "subject": SUBJ, "receivedDateTime": "2026-11-02T12:05:00Z",
         "bodyPreview": "spoof", "from": {"emailAddress": {"name": "x", "address": "someone@else.com"}}},
        {"id": "m3", "conversationId": "c3", "subject": "Re: " + SUBJ, "receivedDateTime": "2026-11-02T13:00:00Z",
         "bodyPreview": "", "from": {"emailAddress": {"address": "no-reply-powerbi@microsoft.com"}}},
    ]
    calls = []

    def get(url, params=None):
        calls.append((url, params))
        if status_for and status_for in url:
            return Resp(401, {"error": {"message": "expired"}})
        if url.endswith("/mailFolders"):
            return Resp(200, {"value": [{"id": "F1", "displayName": "ISD"}]})
        if url.endswith("/messages") and "page2" not in url:
            return Resp(200, {"value": msgs[:2], "@odata.nextLink": url + "?page2"})
        if "page2" in url:
            return Resp(200, {"value": msgs[2:]})
        if url.endswith("/attachments"):
            return Resp(200, {"value": [{"@odata.type": "#microsoft.graph.fileAttachment", "id": "A1",
                                         "name": "Permit Inspection Request.xlsx", "contentType": "x", "size": 9}]})
        if url.endswith("/attachments/A1"):
            return Resp(200, {"contentBytes": base64.b64encode(b"xlsx").decode()})
        return Resp(404, {})
    return get, calls


def test_outlook_search_download_and_folder():
    from isd_pipeline.ingestion.email_base import EmailQuery
    from isd_pipeline.ingestion.outlook_adapter import OutlookGraphAdapter
    get, calls = _graph()
    a = OutlookGraphAdapter(get, mail_folder="ISD", retry_base_delay=0)
    found = a.search(EmailQuery(subject=SUBJ, after=date(2026, 11, 1), before=date(2026, 11, 3),
                                sender_address="no-reply-powerbi@microsoft.com"))
    assert [m.email_id for m in found] == ["m1"]                # wrong sender and "Re:" subject dropped
    assert found[0].received_at == datetime(2026, 11, 2, 12, 3, tzinfo=timezone.utc)
    assert "/mailFolders/F1/messages" in calls[1][0]
    assert "receivedDateTime ge 2026-11-01T00:00:00Z" in calls[1][1]["$filter"]
    assert a.download_attachment("m1", found[0].attachments[0]) == b"xlsx"


def test_outlook_with_find_daily_reports_and_expired_login():
    from isd_pipeline.ingestion.email_base import find_daily_reports
    from isd_pipeline.ingestion.outlook_adapter import OutlookGraphAdapter
    rules = replace(load_settings().email_rules, sender_address="no-reply-powerbi@microsoft.com")
    get, _ = _graph()
    fr = find_daily_reports(OutlookGraphAdapter(get, retry_base_delay=0), rules, date(2026, 11, 2), retry_base_delay=0)
    assert fr.divisions["Building"].status == "FOUND" and fr.divisions["Building"].attachment.content == b"xlsx"
    bad, _ = _graph(status_for="/messages")
    with pytest.raises(LiveSetupError, match="outlook_auth"):
        find_daily_reports(OutlookGraphAdapter(bad, retry_base_delay=0), rules, date(2026, 11, 2), retry_base_delay=0)


# ---------------------------------------------------------------------------
# Alerts
# ---------------------------------------------------------------------------
def _res(**div_status):
    from isd_pipeline.pipeline import DivisionResult, RunResult
    r = RunResult(batch_id="B2", report_date=date(2026, 11, 2), status="PARTIAL_SUCCESS")
    for d, (st, rows) in div_status.items():
        r.divisions[d.replace("_", "/")] = DivisionResult(division=d.replace("_", "/"), status=st, rows=rows,
                                                         message="No email" if st == "MISSING" else "")
    return r


def _alert_settings(**kw):
    return load_settings().with_overrides(alerts=AlertSettings(kind="teams", **kw), deployment="isd")


def test_alert_for_missing_report_and_row_drop():
    from isd_pipeline.alerts import build_run_alert
    log = pd.DataFrame([{"division": "Electric", "status": "PROCESSED", "report_date": "2026-10-30",
                         "run_started_at": "x", "ingestion_batch_id": "B1", "rows_extracted": "120"}])
    a = build_run_alert(_alert_settings(), _res(Building=("PROCESSED", 400), Electric=("PROCESSED", 40),
                                                Plumbing_Gas=("MISSING", 0)), log)
    text = "\n".join(a.lines)
    assert "Plumbing/Gas: MISSING" in text and "only 40 rows, down from 120" in text
    assert "Building" not in text and "--date 2026-11-02" in text


def test_no_alert_on_clean_run_and_holiday_rule():
    from isd_pipeline.alerts import build_run_alert
    ok = _res(Building=("PROCESSED", 10), Electric=("ALREADY_PROCESSED", 0), Plumbing_Gas=("PROCESSED", 10))
    assert build_run_alert(_alert_settings(), ok) is None
    assert build_run_alert(_alert_settings(on_success=True), ok).level == "info"
    s = _alert_settings(expect_reports_on_holidays=False)
    hol = _res(Building=("MISSING", 0), Electric=("MISSING", 0), Plumbing_Gas=("MISSING", 0))
    hol.report_date = date(2026, 11, 11)                         # Veterans Day
    assert build_run_alert(s, hol) is None
    hol.report_date = date(2026, 11, 2)
    assert build_run_alert(s, hol) is not None


def test_payloads_and_send(monkeypatch):
    from isd_pipeline.alerts import Alert, payload, send
    a = Alert("error", "ISD pipeline Mon 11/02: failure", ["Building: MISSING"])
    teams = payload("teams", a, "isd")
    assert teams["attachments"][0]["contentType"] == "application/vnd.microsoft.card.adaptive"
    assert "Building: MISSING" in json.dumps(teams)
    assert payload("google_chat", a, "isd")["text"].count("•") == 1
    s = _alert_settings()
    assert send(s, a, post=lambda u, b: None) is False           # no webhook URL configured
    monkeypatch.setenv("ISD_ALERT_WEBHOOK", "https://hooks.example/x")
    sent = []
    assert send(s, a, post=lambda u, b: sent.append((u, b))) is True and sent[0][0] == "https://hooks.example/x"
    assert send(s, a, post=lambda u, b: (_ for _ in ()).throw(OSError("down"))) is False   # never raises


# ---------------------------------------------------------------------------
# doctor and init
# ---------------------------------------------------------------------------
def test_doctor_mock_ready_and_alert_failures(env, storyline, monkeypatch):
    from isd_pipeline.doctor import render, run_checks
    from isd_pipeline.factory import make_email_source
    env.deliver(storyline["report_days"][0])
    kwargs = dict(today=date(2026, 10, 6), make_storage=lambda s: env.storage, make_email_source=make_email_source)
    checks = run_checks(env.settings, **kwargs)
    status = {c.name: c.status for c in checks}
    assert "FAIL" not in status.values(), render(checks)
    assert status["Reports: Building"] == "PASS" and status["Drive folder"] == "PASS"
    assert status["Alerts"] == "WARN"
    s = env.settings.with_overrides(alerts=AlertSettings(kind="teams"))
    assert {c.name: c.status for c in run_checks(s, **kwargs)}["Alerts"] == "FAIL"
    monkeypatch.setenv("ISD_ALERT_WEBHOOK", "https://hooks.example/x")
    got = []
    c = {c.name: c for c in run_checks(s, send_test_alert=True, post=lambda u, b: got.append(b), **kwargs)}
    assert c["Alerts"].status == "PASS" and got


def test_doctor_reports_missing_next_year_holidays():
    from isd_pipeline.doctor import run_checks
    s = load_settings()
    checks = {c.name: c for c in run_checks(s, today=date(2026, 11, 2), make_storage=lambda s: (_ for _ in ()).throw(
        LiveSetupError("no drive")), make_email_source=lambda s: (_ for _ in ()).throw(LiveSetupError("no mail")))}
    assert checks["Holidays"].status == "WARN" and "2027" in checks["Holidays"].detail
    assert checks["Drive folder"].status == "FAIL" and checks["Mailbox sign-in"].status == "FAIL"


def test_init_writes_a_loadable_deployment():
    from isd_pipeline.setup_wizard import build_config, next_steps, write_deployment
    answers = iter(["live", "gmail", "no-reply-powerbi@microsoft.com", "ISD-Reports", "n",
                    "ISD (test)", "", "oauth_user", "y", "google_chat", ""])
    cfg = build_config(lambda q: next(answers))
    path = write_deployment("mine", cfg)
    s = load_settings(deployment="mine")
    assert s.email_rules.sender_address == "no-reply-powerbi@microsoft.com" and s.email_rules.label == "ISD-Reports"
    assert s.sheets_enabled and s.alerts.kind == "google_chat" and s.root_folder_name == "ISD (test)"
    assert "No secrets in this file" in path.read_text()
    assert "isd_pipeline.auth --deployment mine" in next_steps("mine", cfg)
    with pytest.raises(FileExistsError):
        write_deployment("mine", cfg)


# ---------------------------------------------------------------------------
# Unattended Google sign-in
# ---------------------------------------------------------------------------
def test_service_account_with_delegation(tmp_path, monkeypatch):
    from google.oauth2 import service_account

    from isd_pipeline.auth import SCOPES, load_credentials
    key = tmp_path / "sa.json"
    key.write_text(json.dumps({"type": "service_account"}))

    class Stub:
        subject = None

        def with_subject(self, who):
            self.subject = who
            return self
    seen = {}
    monkeypatch.setattr(service_account.Credentials, "from_service_account_info",
                        classmethod(lambda cls, info, scopes: seen.update(scopes=scopes) or Stub()))
    s = load_settings().with_overrides(google_auth="service_account", service_account_file=key,
                                       delegated_user="isd@example.org", credentials_file=tmp_path / "c.json",
                                       token_file=tmp_path / "t.json")
    creds = load_credentials(s)
    assert creds.subject == "isd@example.org" and seen["scopes"] == SCOPES


def test_token_from_environment_variable(tmp_path, monkeypatch):
    from isd_pipeline.auth import load_credentials
    monkeypatch.setenv("ISD_GOOGLE_TOKEN_JSON", json.dumps({
        "token": "t", "refresh_token": "r", "client_id": "c", "client_secret": "s",
        "expiry": "2099-01-01T00:00:00Z"}))
    s = load_settings().with_overrides(credentials_file=tmp_path / "c.json", token_file=tmp_path / "missing.json")
    assert load_credentials(s).token == "t"


# ---------------------------------------------------------------------------
# Power BI project
# ---------------------------------------------------------------------------
def test_powerbi_project_is_current_and_consistent():
    """The committed powerbi/ folder must match the generator (re-run `cli powerbi-project`)."""
    import re

    from isd_pipeline.powerbi_project import MEASURES, OUT_DIR, files, request_columns
    generated = files()
    for rel, content in generated.items():
        path = OUT_DIR / rel
        assert path.exists() and path.read_text() == content, f"{rel} is stale: run cli powerbi-project"
    cols = request_columns()
    assert "contact_name" not in cols and "contact_info" not in cols
    names = [m[0] for m in MEASURES]
    assert len(set(names)) == len(names) and not set(names) & {"Requests", "Holidays", "Meta", "Calendar"}
    for name, dax, _, _ in MEASURES:
        assert dax.count("(") == dax.count(")") and dax.count("{") == dax.count("}"), name
        for col in re.findall(r"Requests\[(\w+)\]", dax):
            assert col in cols, f"{name} uses unknown column {col}"
        for ref in re.findall(r"(?<!\w)\[([^\]]+)\]", dax):
            assert ref in names or ref in cols, f"{name} references [{ref}]"
    for rel, content in generated.items():
        if rel.endswith((".pbip", ".pbism", ".pbir", ".json")):
            json.loads(content)
        if rel.endswith(".tmdl"):
            assert not re.search(r"^ +\S", content, re.M), f"{rel} must indent with tabs"


def test_powerbi_measures_match_pipeline_kpis(env, storyline):
    """Evaluate each measure's logic with pandas on the pipeline's own export: same numbers as aggregate.py."""
    from isd_pipeline.ingestion.manifest import load_kpi_bundle
    from isd_pipeline.ingestion.storage_base import read_named_csv
    env.deliver_and_run(*storyline["report_days"][:5])
    req = read_named_csv(env.storage, "dashboard_exports", "requests_classified.csv")
    k = load_kpi_bundle(env.storage)["on_time_summary"].iloc[0]
    judged = req[req["is_judged"].astype(str) == "True"]
    on_time = judged["status"].isin(["on_time", "on_time_contacted"]).sum()
    assert (on_time, len(judged)) == (k["numerator"], k["denominator"])
    assert round(100 * on_time / len(judged), 1) == k["on_time_pct"]
    assert (req["status"] == "open_overdue").sum() == k["open_overdue_backlog"]
    assert (req["font_mismatch"].astype(str) == "True").sum() == k["font_mismatches"]
    # Red-font on-time % (methodology page) = judged requests never shown red / judged
    from isd_pipeline.ingestion.manifest import load_latest_dataset
    from isd_pipeline.red_font_report import build
    s, _ = build(load_latest_dataset(env.storage, "requests_classified"))
    not_red = (judged["ever_red"].astype(str) != "True").sum()
    assert not_red == s["not_red_and_on_time"] + s["not_red_but_late"]


def test_powerbi_reports_use_only_model_fields():
    """Every field a report visual uses exists in the model; no private column; two report versions."""
    from isd_pipeline import powerbi_report as rep
    from isd_pipeline.powerbi_project import CALCULATED_COLUMNS, CALENDAR_COLUMNS, MEASURES, request_columns
    from isd_pipeline.privacy import PRIVATE_FIELDS
    known = {("Requests", c) for c in request_columns()} | {("Requests", c[0]) for c in CALCULATED_COLUMNS}
    known |= {("Calendar", c[0]) for c in CALENDAR_COLUMNS}
    measures = {m[0] for m in MEASURES}

    def refs(o):
        if isinstance(o, dict):
            for kind in ("Column", "Measure"):
                if kind in o and "Entity" in o[kind]["Expression"].get("SourceRef", {}):
                    yield kind, o[kind]["Expression"]["SourceRef"]["Entity"], o[kind]["Property"]
            for v in o.values():
                yield from refs(v)
        elif isinstance(o, list):
            for v in o:
                yield from refs(v)

    for factory in rep.PRESENTATION_PAGES:
        page = factory()
        for kind, entity, prop in refs([page.visuals, page.filters]):
            assert prop not in PRIVATE_FIELDS, f"{page.title}: private field {prop}"
            if kind == "Measure":
                assert prop in measures, f"{page.title}: unknown measure {prop}"
            else:
                assert (entity, prop) in known, f"{page.title}: unknown column {entity}.{prop}"
        assert all(v["position"]["x"] + v["position"]["width"] <= rep.PAGE_W + 0.01 and
                   v["position"]["y"] + v["position"]["height"] <= rep.PAGE_H + 0.01 for v in page.visuals)
    assert rep.methodology not in rep.DEPLOYMENT_PAGES and rep.PRESENTATION_PAGES[0] is rep.methodology
    for name, dax, _ in CALCULATED_COLUMNS:
        assert dax.count("(") == dax.count(")"), name
        for c in __import__("re").findall(r"Requests\[(\w+)\]", dax):
            assert c in request_columns(), f"{name} uses unknown column {c}"
