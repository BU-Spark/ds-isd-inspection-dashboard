"""History import (City history sheets), the privacy guard, and the red-font report.

All data here is synthetic: the phone numbers and names are made up (555 numbers).
"""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import Workbook
from openpyxl.styles import Font

from isd_pipeline.history import (
    HistoryImportError, detect_division, import_history, load_history, select_history,
)
from isd_pipeline.ingestion.manifest import load_kpi_bundle, load_latest_dataset, read_manifest
from isd_pipeline.privacy import PRIVATE_FIELDS, private_data_problems, redact_text, scrub_frame

HEADER = ["Inspector", "Ward", "Call Date", "FullFilled Late ", "Ap #", "Address", "Insp Type", "Contact",
          "Contact Info", "Request Notes", "Inspector Notes"]
RED = Font(color="FFFF0000")


def history_workbook(path: Path, rows: list[dict]) -> Path:
    """A history sheet like the City's: header in row 1, a formula copy to the right, red Call Date font."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Data Results for Building"
    for c, h in enumerate(HEADER, 1):
        ws.cell(1, c, h)
        ws.cell(1, c + 12, h)            # the side-by-side de-duplicated copy
    for r, row in enumerate(rows, 2):
        vals = [row.get("inspector", "Insp A"), "05", row["call"], row.get("late", 0), row["ap"],
                row.get("address", "10 Main ST"), row.get("type", "Final"), "Jane Doe", "617-555-0101",
                "Name: Jane Doe Phone: (617) 555-0199", row.get("note", "")]
        for c, v in enumerate(vals, 1):
            ws.cell(r, c, v)
            ws.cell(r, c + 12, v)
        if row.get("late") == 1:
            ws.cell(r, 3).font = RED
    wb.save(path)
    return path


# ---------------------------------------------------------------------------
# Privacy
# ---------------------------------------------------------------------------
def test_redact_text_removes_phones_and_emails_but_not_ids():
    text, n = redact_text("Call Bob at (617) 555-0199 or 617.555.0101, bob@example.com")
    assert n == 3 and "555" not in text and "@" not in text
    for safe in ("ALT9990001", "SF9990002", "2026-10-01 09:02:39", "E9990003", "6175"):
        assert redact_text(safe) == (safe, 0)


def test_scrub_frame_drops_private_columns_and_scrubs_text():
    df = pd.DataFrame({"inspection_request_id": ["ISD-000001"], "address": ["10 Main ST call 6175550199"],
                       "contact_info": ["617-555-0101"], "request_notes": ["x"], "inspector_notes": ["y"],
                       "contact_name": ["Jane"], "source_email_id": ["19a1234567890"]})
    out, changed = scrub_frame(df)
    assert not set(PRIVATE_FIELDS) & set(out.columns)
    assert changed == 1 and "555" not in out.at[0, "address"]
    assert out.at[0, "source_email_id"] == "19a1234567890"     # identifiers are left alone
    assert private_data_problems(out) == []


def test_contact_export_setting_is_refused(tmp_path):
    import shutil

    import yaml

    from isd_pipeline import settings as settings_mod
    cfg = tmp_path / "cfg"
    shutil.copytree(settings_mod.DEFAULT_CONFIG_DIR, cfg)
    s = yaml.safe_load((cfg / "settings.yaml").read_text())
    s["exports"] = {"include_contact_fields": True}
    (cfg / "settings.yaml").write_text(yaml.safe_dump(s))
    with pytest.raises(ValueError, match="never exported"):
        settings_mod.load_settings(config_dir=cfg)


def test_exports_and_sheet_have_no_private_data(env, storyline):
    from isd_pipeline.dashboard.sheets_export import build_tabs
    env.deliver_and_run(*storyline["report_days"][:3])
    exports = {}
    for f in (env.drive / "Permit Inspection Automation" / "dashboard_exports").glob("*.csv"):
        exports[f.name] = pd.read_csv(f, dtype=str, keep_default_na=False)
    assert "requests_classified.csv" in exports
    problems = [p for name, df in exports.items() for p in private_data_problems(df, name)]
    assert problems == []
    tabs = build_tabs(exports, env.settings, batch_id="t")
    assert [p for n, df in tabs.items() for p in private_data_problems(df, n)] == []


def test_powerbi_model_has_no_private_columns():
    from isd_pipeline.powerbi_project import request_columns
    assert not set(PRIVATE_FIELDS) & set(request_columns())


# ---------------------------------------------------------------------------
# History import
# ---------------------------------------------------------------------------
def test_detect_division():
    assert detect_division("Inspection Request Data 2025-2026 (Electric) 2.0.xlsx") == "Electric"
    assert detect_division("Inspection Request Data 2025-2026 (Gas_Plumbing) 2.0.xlsx") == "Plumbing/Gas"
    assert detect_division("Building Inspection Requests - 2024-2025 Data.xlsx") == "Building"
    assert detect_division("Inspections 2025-2026 on all departments..xlsx") is None
    assert detect_division("Inspection Request Data 2025-2026 (Big File only).xlsx") is None


def _history_rows(first_email_request: dict) -> list[dict]:
    fe = first_email_request
    return [
        # A: three daily rows, flagged late on the last -> hist_late; plus a date-only copy (merged)
        {"call": datetime(2026, 9, 21, 9, 30), "ap": "SF1000001", "late": 0},
        {"call": datetime(2026, 9, 21, 9, 30), "ap": "SF1000001", "late": 0},
        {"call": datetime(2026, 9, 21, 9, 30), "ap": "SF1000001", "late": 1},
        {"call": datetime(2026, 9, 21), "ap": "SF1000001", "late": 0},
        # B: never late -> hist_on_time
        {"call": datetime(2026, 9, 22, 11, 0), "ap": "SF1000002", "late": 0},
        # C: blank flag -> hist_unknown
        {"call": datetime(2026, 9, 23, 8, 0), "ap": "SF1000003", "late": None},
        # D: called after the cutover, not in the emails -> not used
        {"call": datetime(2026, 12, 1, 8, 0), "ap": "SF1000004", "late": 0},
        # E: typo date in the future -> dropped
        {"call": datetime(2030, 9, 27), "ap": "SF1000005", "late": 0},
        # F: the same request as one in the emailed reports (date-only in the sheet) -> email wins
        {"call": pd.Timestamp(fe["call_datetime"]).normalize().to_pydatetime(), "ap": fe["ap_number"],
         "address": fe["address"], "type": fe["insp_type"], "late": 1},
    ]


@pytest.fixture
def history_env(env, storyline, tmp_path):
    env.deliver_and_run(*storyline["report_days"][:3])
    current = load_latest_dataset(env.storage, "requests_current")
    first = current[current["division"] == "Building"].iloc[0].to_dict()
    path = history_workbook(tmp_path / "Inspection Request Data 2025-2026 (Building) 2.0.xlsx", _history_rows(first))
    return env, path


def test_history_dry_run_stores_nothing(history_env, tmp_path):
    env, path = history_env
    before = read_manifest(env.storage)
    res = import_history([path], env.settings, env.storage, report_dir=tmp_path / "rep", today=date(2026, 12, 31))
    assert not res.applied and read_manifest(env.storage) == before
    f = res.files[0]
    assert (f.rows_read, f.rows_future_dated, f.date_only_merged) == (9, 1, 1)
    assert f.red_flag_disagree_rows == 0
    s = res.summary
    assert (s["kept"], s["in_email_reports"], s["after_cutover"]) == (3, 1, 1)
    assert (s["hist_late"], s["hist_on_time"], s["hist_unknown"]) == (1, 1, 1)
    readme = (res.report_path / "README.md").read_text()
    assert "Dry run" in readme and "555" not in readme and "Jane" not in readme


def test_history_apply_adds_history_without_touching_the_rule(history_env, storyline, tmp_path):
    env, path = history_env
    before = load_kpi_bundle(env.storage)["on_time_summary"].iloc[0]
    res = import_history([path], env.settings, env.storage, apply=True, report_dir=tmp_path / "rep",
                         today=date(2026, 12, 31))
    assert res.applied and "requests_history" in read_manifest(env.storage)["datasets"]

    stored = load_history(env.storage)
    assert not set(PRIVATE_FIELDS) & set(stored.columns)

    cls = load_latest_dataset(env.storage, "requests_classified")
    hist = cls[cls["record_source"] == "history_sheet"]
    assert sorted(hist["status"]) == ["hist_late", "hist_on_time", "hist_unknown"]
    assert not hist["is_judged"].any()
    a = hist[hist["ap_number"] == "SF1000001"].iloc[0]
    assert a["n_reports"] == 4 and a["status"] == "hist_late" and bool(a["ever_red"])

    after = load_kpi_bundle(env.storage)["on_time_summary"].iloc[0]
    for k in ("on_time_pct", "numerator", "denominator", "open_overdue_backlog", "unique_requests"):
        assert after[k] == before[k], k            # the pipeline's own numbers don't move
    assert after["history_requests"] == 3 and after["history_on_time_pct"] == 50.0

    exported = pd.read_csv(env.drive / "Permit Inspection Automation" / "dashboard_exports" /
                           "requests_classified.csv", dtype=str, keep_default_na=False)
    assert (exported["record_source"] == "history_sheet").sum() == 3
    assert private_data_problems(exported) == []

    # a later daily run keeps the history
    env.deliver_and_run(storyline["report_days"][3])
    assert "requests_history" in read_manifest(env.storage)["datasets"]
    cls2 = load_latest_dataset(env.storage, "requests_classified")
    assert (cls2["record_source"] == "history_sheet").sum() == 3


def test_history_reimport_is_idempotent(history_env, tmp_path):
    env, path = history_env
    kw = dict(apply=True, report_dir=tmp_path / "rep", today=date(2026, 12, 31))
    import_history([path], env.settings, env.storage, **kw)
    first = load_history(env.storage)
    import_history([path], env.settings, env.storage, **kw)
    second = load_history(env.storage)
    assert len(first) == len(second) and set(first["history_request_id"]) == set(second["history_request_id"])


def test_combined_file_is_refused(env, tmp_path):
    p = history_workbook(tmp_path / "Inspections 2025-2026 on all departments..xlsx",
                         [{"call": datetime(2026, 9, 21, 9, 30), "ap": "SF1"}])
    with pytest.raises(HistoryImportError, match="per-department"):
        import_history([p], env.settings, env.storage)


def test_select_history_email_wins_and_cutover():
    h = pd.DataFrame({"date_key": ["a", "b", "c"], "division": ["Building"] * 3,
                      "call_datetime": pd.to_datetime(["2026-09-01", "2026-09-02", "2026-10-20"])})
    out = select_history(h, {"a"}, {"Building": pd.Timestamp("2026-10-09")})
    assert list(out["use"]) == ["in_email_reports", "kept", "after_cutover"]


# ---------------------------------------------------------------------------
# Red font vs rule (presentation)
# ---------------------------------------------------------------------------
def test_red_font_report_matches_kpis(env, storyline, tmp_path):
    from isd_pipeline.red_font_report import write
    env.deliver_and_run(*storyline["report_days"])
    k = load_kpi_bundle(env.storage)
    out, s = write(load_latest_dataset(env.storage, "requests_classified"), "t", tmp_path)
    o = k["on_time_summary"].iloc[0]
    assert s["judged_requests"] == o["denominator"]
    assert s["corrected"] == o["font_mismatches"]
    rv = k["red_vs_logic"].set_index(["red_font_says", "our_logic_says"])["count"]
    assert s["red_but_on_time"] == rv[("late", "on time")] and s["not_red_but_late"] == rv[("not late", "late")]
    assert (out / "README.md").exists()
