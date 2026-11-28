"""`cli doctor`: check a deployment end to end and say plainly what to fix.

Each check prints PASS / WARN / FAIL with a one-line fix. Nothing is downloaded or changed,
except one small marker file (pipeline_logs/doctor_check.txt) that proves the app can write
to Drive, and the Drive folder tree, which is created if it doesn't exist yet.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Callable
from zoneinfo import ZoneInfo

import pandas as pd

from isd_pipeline.errors import LiveSetupError
from isd_pipeline.settings import DIVISIONS, Settings


@dataclass
class Check:
    name: str
    status: str          # PASS | WARN | FAIL | INFO
    detail: str
    fix: str = ""


def _holiday_years(settings: Settings) -> set[int]:
    hol = pd.read_csv(settings.config_dir / "holidays.csv", dtype=str)
    return {int(d[:4]) for d in hol["date"].dropna()}


def run_checks(settings: Settings, *, today: date | None = None,
               make_email_source: Callable | None = None, make_storage: Callable | None = None,
               send_test_alert: bool = False, post=None, lookback_days: int = 7) -> list[Check]:
    from isd_pipeline import factory
    make_email_source = make_email_source or factory.make_email_source
    make_storage = make_storage or factory.make_storage
    today = today or datetime.now(ZoneInfo(settings.timezone)).date()
    out: list[Check] = []
    add = lambda *a: out.append(Check(*a))  # noqa: E731

    # 1. configuration
    add("Deployment", "INFO", f"{settings.deployment} · mode {settings.mode} · mailbox {settings.mailbox_provider} · "
                              f"Drive folder '{settings.root_folder_name}'")
    rules = settings.email_rules
    mapped = set(rules.subjects.values())
    if set(DIVISIONS) <= mapped:
        add("Email subjects", "PASS", f"{len(rules.subjects)} subjects map to all three divisions")
    else:
        add("Email subjects", "FAIL", f"no subject for {sorted(set(DIVISIONS) - mapped)}",
            "Copy the exact Subject: lines into email_rules.subjects in the deployment file.")
    if rules.sender_address:
        add("Sender address", "PASS", rules.sender_address)
    elif not settings.is_mock:
        add("Sender address", "FAIL", "not set", "Copy the From: address from Gmail/Outlook (Show original / "
                                                  "View message details) into email_rules.sender.address.")
    else:
        add("Sender address", "INFO", "not set (mock mode checks the display name only)")

    # 2. calendar and SLA
    try:
        years = _holiday_years(settings)
        if today.year not in years:
            add("Holidays", "FAIL", f"no holidays listed for {today.year}; runs will stop",
                "Add this year's ISD closure days to config/holidays.csv.")
        elif today.year + 1 not in years and today >= date(today.year, 10, 1):
            add("Holidays", "WARN", f"{today.year + 1} is missing; runs stop on January 1",
                f"Add the {today.year + 1} closure days to config/holidays.csv before January.")
        else:
            add("Holidays", "PASS", "covers " + ", ".join(str(y) for y in sorted(years)))
        from isd_pipeline.late_logic.calendar import load_sla
        sla, default = load_sla(settings.config_dir / "sla.csv")
        add("Deadlines (SLA)", "PASS", f"default {default} business days, {len(sla)} type-specific rule(s)")
    except Exception as exc:  # noqa: BLE001
        add("Holidays / SLA", "FAIL", str(exc), "Fix config/holidays.csv or config/sla.csv.")

    # 3. mailbox
    try:
        src = make_email_source(settings)
        add("Mailbox sign-in", "PASS", src.describe())
        from isd_pipeline.ingestion.email_base import EmailQuery
        for div in DIVISIONS:
            subj = rules.subject_for_division(div)
            msgs = src.search(EmailQuery(subject=subj, after=today - timedelta(days=lookback_days),
                                         before=today + timedelta(days=1), sender_address=rules.sender_address,
                                         label=rules.label, has_attachment=rules.has_attachment))
            msgs = [m for m in msgs if m.subject.strip() == subj]
            if msgs:
                last = max(m.received_at for m in msgs).astimezone(ZoneInfo(settings.timezone))
                add(f"Reports: {div}", "PASS", f"{len(msgs)} in the last {lookback_days} days, latest {last:%a %m/%d %H:%M}")
            else:
                add(f"Reports: {div}", "WARN", f"no '{subj}' email from {rules.sender_address or 'the sender'} in "
                                               f"the last {lookback_days} days",
                    "Check the subject and sender in the deployment file, the label/folder, and that the "
                    "subscription is sent to this mailbox.")
    except LiveSetupError as exc:
        add("Mailbox sign-in", "FAIL", str(exc).splitlines()[0], _first_fix(exc))
    except Exception as exc:  # noqa: BLE001
        add("Mailbox", "FAIL", f"{type(exc).__name__}: {exc}", "See the message; then re-run doctor.")

    # 4. storage
    storage = None
    try:
        storage = make_storage(settings)
        folders = storage.ensure_folders()
        storage.upsert_file("pipeline_logs", "doctor_check.txt",
                            f"doctor check {datetime.now(timezone.utc).isoformat(timespec='seconds')}\n".encode(),
                            "text/plain")
        where = storage.root_link() if hasattr(storage, "root_link") else storage.describe()
        add("Drive folder", "PASS", f"{len(folders)} folders, write OK · {where}")
    except LiveSetupError as exc:
        add("Drive folder", "FAIL", str(exc).splitlines()[0], _first_fix(exc))
    except Exception as exc:  # noqa: BLE001
        add("Drive folder", "FAIL", f"{type(exc).__name__}: {exc}", "See the message; then re-run doctor.")

    if storage is not None:
        try:
            from isd_pipeline.ingestion.manifest import read_manifest
            man = read_manifest(storage)
            if not man:
                add("Latest run", "INFO", "no successful run yet")
            else:
                last = date.fromisoformat(man["report_date"])
                stale = pd.bdate_range(last, today).size - 1
                add("Latest run", "PASS" if stale <= 2 else "WARN", f"report {last} (batch {man['batch_id']})",
                    "" if stale <= 2 else "Runs seem to have stopped. Check the schedule, then backfill: "
                                          f"cli backfill --start {last} --end {today}")
        except Exception as exc:  # noqa: BLE001
            add("Latest run", "WARN", f"could not read the manifest: {exc}")

    # 5. Power BI sheet
    if settings.sheets_enabled:
        if storage is None:
            add("Power BI sheet", "FAIL", "needs the Drive folder (see above)")
        elif settings.is_mock:
            add("Power BI sheet", "PASS", "mock mode writes a local .xlsx on each run")
        else:
            try:
                from isd_pipeline.dashboard.sheets_export import SHEET_FOLDER, SHEET_KIND
                found = storage.find_files(SHEET_FOLDER, app_properties=SHEET_KIND)
                if found:
                    from googleapiclient.discovery import build

                    from isd_pipeline.auth import load_credentials
                    sheets = build("sheets", "v4", credentials=load_credentials(settings), cache_discovery=False)
                    sheets.spreadsheets().get(spreadsheetId=found[-1].file_id, fields="spreadsheetId").execute()
                    add("Power BI sheet", "PASS",
                        f"https://docs.google.com/spreadsheets/d/{found[-1].file_id}/edit")
                else:
                    add("Power BI sheet", "INFO", "created on the next run (or run: cli reclassify)")
            except Exception as exc:  # noqa: BLE001
                msg = str(exc)
                fix = ("Enable the Google Sheets API: Cloud console -> APIs & Services -> Library."
                       if "Sheets API" in msg or "accessNotConfigured" in msg or "SERVICE_DISABLED" in msg
                       else "See the message; then re-run doctor.")
                add("Power BI sheet", "FAIL", msg.splitlines()[0][:300], fix)
    else:
        add("Power BI sheet", "INFO", "off (sheets.enabled: false); Power BI can read the CSVs in dashboard_exports/")

    # 6. alerts
    if settings.alerts.kind == "none":
        add("Alerts", "WARN", "off: failures only appear in the logs",
            "Set alerts.kind (teams / google_chat / slack) and put the webhook URL in "
            f"{settings.alerts.webhook_env}.")
    elif not settings.alerts.webhook_url():
        add("Alerts", "FAIL", f"alerts.kind is {settings.alerts.kind} but no webhook URL",
            f"Set the {settings.alerts.webhook_env} environment variable or write the URL to "
            f"{settings.alerts.webhook_file}.")
    elif send_test_alert:
        from isd_pipeline.alerts import Alert, send
        ok = send(settings, Alert("info", "ISD pipeline test alert", ["If you can read this, alerts work."]),
                  post=post)
        add("Alerts", "PASS" if ok else "FAIL", f"test alert {'sent' if ok else 'NOT sent'} ({settings.alerts.kind})",
            "" if ok else "Check the webhook URL; run with -v for the error.")
    else:
        add("Alerts", "PASS", f"{settings.alerts.kind} webhook configured (send one with --send-test-alert)")

    add("Schedule", "INFO", f"run daily at {settings.run_time} {settings.timezone}; see: cli schedule")
    return out


def _first_fix(exc: Exception) -> str:
    lines = str(exc).splitlines()
    return " ".join(lines[1:3]) if len(lines) > 1 else ""


def render(checks: list[Check]) -> str:
    icon = {"PASS": "✔", "WARN": "!", "FAIL": "✘", "INFO": "·"}
    rows = []
    for c in checks:
        rows.append(f" {icon[c.status]} {c.status:<4} {c.name:<22} {c.detail}")
        if c.fix and c.status in ("WARN", "FAIL"):
            rows.append(f"{'':<30}fix: {c.fix}")
    fails = sum(c.status == "FAIL" for c in checks)
    warns = sum(c.status == "WARN" for c in checks)
    rows.append("")
    rows.append("Ready to run." if not fails else f"{fails} problem(s) to fix before the pipeline can run.")
    if warns and not fails:
        rows[-1] += f" {warns} warning(s) worth a look."
    return "\n".join(rows)
