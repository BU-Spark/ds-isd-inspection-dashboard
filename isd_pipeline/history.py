"""Import the City's history sheets (requests from before the emailed reports start).

The history sheets ("Inspection Request Data 2025-2026 (Building) 2.0", "Building Inspection
Requests - 2024-2025 Data", ...) are the daily Power BI reports pasted one under another, with a
0/1 "FullFilled Late" column copied from the red font. They have no report date per row, so the
pipeline's late rule (which needs the day a request left the report) can't run on them. Instead:

* each request is collapsed to one row (same match key as the daily pipeline),
* its verdict is ISD's own flag: hist_late if any row was flagged late, hist_on_time if all rows
  were 0, hist_unknown if the flag was always blank. These statuses are never judged by the
  pipeline rule and have their own rate (history_on_time_pct).

Email wins: a history request is used only if (a) no request in the emailed reports has the same
permit, address, type, division and call DATE, and (b) its call date is before the first emailed
report of its division (the cutover). Everything after the cutover comes from the emails.

Privacy: contact fields and notes are dropped as soon as a file is read, and the stored history
dataset never contains them. The import report contains counts only.

    python -m isd_pipeline.cli import-history FILE [FILE ...]            # dry run: report only
    python -m isd_pipeline.cli import-history FILE [FILE ...] --apply    # store, then reclassify
"""
from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable, Mapping, Sequence

import numpy as np
import pandas as pd

from isd_pipeline.dedupe.matching import key_parts, missing_key_fields
from isd_pipeline.ingestion.excel_parser import process_excel_report
from isd_pipeline.ingestion.manifest import (
    DatasetNotFound, file_entry, load_latest_dataset, read_manifest, write_manifest,
)
from isd_pipeline.ingestion.storage_base import StorageBackend, save_dataframe
from isd_pipeline.late_logic.rules import LateLogicConfig
from isd_pipeline.privacy import PRIVATE_FIELDS
from isd_pipeline.schema import CLASSIFIED_COLUMNS, HISTORY_COLUMNS, coerce
from isd_pipeline.settings import DIVISIONS, PROJECT_ROOT, Settings

log = logging.getLogger(__name__)

HISTORY_SOURCE = "history_sheet"
DEFAULT_REPORT_DIR = PROJECT_ROOT / "local_reports"
# Filename / tab words -> division. Combined files ("all departments", "Big File") don't say which
# division a row belongs to, so they are refused: import the per-department files instead.
_DIVISION_WORDS = (("electric", "Electric"), ("gas", "Plumbing/Gas"), ("plumb", "Plumbing/Gas"),
                   ("building", "Building"))
_COMBINED_WORDS = ("all dep", "all_dep", "big file", "big_file")


class HistoryImportError(ValueError):
    pass


def detect_division(path: str | Path) -> str | None:
    name = Path(path).name.lower()
    if any(w in name for w in _COMBINED_WORDS):
        return None
    for word, division in _DIVISION_WORDS:
        if word in name:
            return division
    return None


def _date_key(parts: Mapping[str, str]) -> str:
    return "|".join([parts["call_datetime"][:10], parts["ap_number"], parts["address"], parts["insp_type"],
                     parts["work_group"]])


def history_id(match_key: str) -> str:
    return "H-" + hashlib.sha1(match_key.encode()).hexdigest()[:12]


def _flag(v: str) -> str:
    t = str(v or "").strip().lower()
    if t in ("1", "1.0", "true", "yes", "y"):
        return "1"
    if t in ("0", "0.0", "false", "no", "n"):
        return "0"
    return ""


# ---------------------------------------------------------------------------
# Reading one file
# ---------------------------------------------------------------------------
@dataclass
class FileReport:
    file: str
    division: str
    sha256: str = ""
    sheet: str = ""
    rows_read: int = 0
    rows_missing_key: int = 0
    rows_future_dated: int = 0
    requests: int = 0
    red_rows: int = 0
    flag_late_rows: int = 0
    flag_not_late_rows: int = 0
    flag_blank_rows: int = 0
    red_flag_disagree_rows: int = 0
    first_call_date: str = ""
    last_call_date: str = ""
    same_day_time_variants: int = 0     # after merging: same permit/address/type/day, different times
    date_only_merged: int = 0           # date-only (00:00) entries merged into a timed entry of the same day
    warnings: list[str] = field(default_factory=list)


def read_history_file(path: str | Path, division: str, settings: Settings, *, batch_id: str,
                      imported_at: datetime, today: date) -> tuple[pd.DataFrame, FileReport]:
    """One history workbook -> one row per request (HISTORY_COLUMNS) + what was found."""
    path = Path(path)
    data = path.read_bytes()
    rep = FileReport(file=path.name, division=division, sha256=hashlib.sha256(data).hexdigest())
    df, vr = process_excel_report(data, division, today, source={"filename": path.name}, batch_id=batch_id,
                                  schema=settings.report_schema, scan_rows=settings.header_scan_rows,
                                  min_header_matches=settings.min_header_matches, ingested_at=imported_at)
    if not vr.is_valid:
        raise HistoryImportError(f"{path.name}: {'; '.join(vr.errors)}")
    if "fulfilled_late" not in vr.header_map:
        raise HistoryImportError(f"{path.name}: no 'FullFilled Late' column, so this doesn't look like a history "
                                 f"sheet (columns found: {', '.join(vr.header_map)})")
    rep.sheet = vr.sheet_name
    rep.warnings = [w for w in vr.warnings if "Unrecognised column" not in w]
    df = df.drop(columns=[c for c in PRIVATE_FIELDS if c in df.columns])   # never kept, not even in memory
    rep.rows_read = len(df)

    recs = df.to_dict("records")
    missing = np.array([bool(missing_key_fields(r)) for r in recs], dtype=bool)
    rep.rows_missing_key = int(missing.sum())
    future = (df["call_datetime"].dt.normalize() > pd.Timestamp(today)).fillna(False).to_numpy()
    rep.rows_future_dated = int((future & ~missing).sum())
    keep = ~missing & ~future
    df = df[keep].reset_index(drop=True)
    recs = [r for r, k in zip(recs, keep) if k]

    abbr = settings.address_abbreviations
    parts = [key_parts(r, abbr) for r in recs]
    df["match_key"] = ["|".join(p[f] for f in ("call_datetime", "ap_number", "address", "insp_type", "work_group"))
                       for p in parts]
    df["date_key"] = [_date_key(p) for p in parts]
    df["flag"] = df["fulfilled_late"].map(_flag)
    rep.red_rows = int(df["is_red"].sum())
    rep.flag_late_rows = int((df["flag"] == "1").sum())
    rep.flag_not_late_rows = int((df["flag"] == "0").sum())
    rep.flag_blank_rows = int((df["flag"] == "").sum())
    flagged = df["flag"] != ""
    rep.red_flag_disagree_rows = int((flagged & (df["is_red"] != (df["flag"] == "1"))).sum())
    if len(df):
        rep.first_call_date = str(df["call_datetime"].min().date())
        rep.last_call_date = str(df["call_datetime"].max().date())

    def last_nonblank(s: pd.Series) -> str:
        vals = [v for v in s if str(v).strip()]
        return vals[-1] if vals else ""

    def combine_flag(s: pd.Series) -> str:
        vals = set(s)
        return "1" if "1" in vals else ("0" if "0" in vals else "")

    out = df.groupby("match_key", sort=False).agg(
        date_key=("date_key", "first"),
        inspector=("inspector", last_nonblank),
        ward=("ward", last_nonblank),
        call_datetime=("call_datetime", "first"),
        ap_number=("ap_number", "first"),
        address=("address", "first"),
        insp_type=("insp_type", "first"),
        late_flag=("flag", combine_flag),
        ever_red=("is_red", "any"),
        sheet_rows=("flag", "size"),
    ).reset_index()
    out["division"] = division
    out, rep.date_only_merged = _merge_date_only(out)
    out["history_request_id"] = out["match_key"].map(history_id)
    out["source_file"] = path.name
    out["source_sha256"] = rep.sha256
    out["import_batch_id"] = batch_id
    out["imported_at"] = imported_at
    rep.requests = len(out)
    rep.same_day_time_variants = int((out.groupby("date_key").size() > 1).sum())
    return coerce(out, HISTORY_COLUMNS), rep


def _merge_date_only(out: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Some history rows carry only the call DATE (00:00) for a request that other rows show with
    its full time. Merge each date-only entry into the earliest timed entry of the same permit,
    address, type, division and day. Timed entries are never merged with each other (same rule as
    the daily pipeline: a different call time is a different request)."""
    t = out["call_datetime"]
    midnight = (t == t.dt.normalize()).to_numpy()
    timed = out[~midnight].sort_values("call_datetime").drop_duplicates("date_key")
    target = dict(zip(timed["date_key"], timed["match_key"]))
    into = [target.get(dk, mk) if m else mk for dk, mk, m in zip(out["date_key"], out["match_key"], midnight)]
    merged = int(sum(1 for a, b in zip(into, out["match_key"]) if a != b))
    if not merged:
        return out, 0
    o = out.assign(_into=into, _timed=~midnight).sort_values("_timed", ascending=False, kind="stable")

    def combine_flag(s: pd.Series) -> str:
        vals = set(s)
        return "1" if "1" in vals else ("0" if "0" in vals else "")

    res = o.groupby("_into", sort=False).agg(
        date_key=("date_key", "first"), inspector=("inspector", "first"), ward=("ward", "first"),
        call_datetime=("call_datetime", "first"), ap_number=("ap_number", "first"), address=("address", "first"),
        insp_type=("insp_type", "first"), late_flag=("late_flag", combine_flag), ever_red=("ever_red", "any"),
        sheet_rows=("sheet_rows", "sum"), division=("division", "first"),
    ).reset_index().rename(columns={"_into": "match_key"})
    return res, merged


def merge_history(existing: pd.DataFrame | None, new: pd.DataFrame) -> pd.DataFrame:
    """Union by match_key; the newer import wins (the sheets keep being updated)."""
    frames = [f for f in (existing, new) if f is not None and len(f)]
    if not frames:
        return coerce(pd.DataFrame(), HISTORY_COLUMNS)
    both = pd.concat([coerce(f, HISTORY_COLUMNS) for f in frames], ignore_index=True)
    return both.drop_duplicates("match_key", keep="last").reset_index(drop=True)


# ---------------------------------------------------------------------------
# Email wins
# ---------------------------------------------------------------------------
def cutover_dates(report_dates_by_division: Mapping[str, Sequence[date]]) -> dict[str, pd.Timestamp]:
    """First emailed report per division. History is used only for calls before it."""
    return {div: pd.Timestamp(min(ds)) for div, ds in report_dates_by_division.items() if ds}


def email_date_keys(requests_current: pd.DataFrame | None, abbreviations: Mapping[str, str]) -> set[str]:
    if requests_current is None or not len(requests_current):
        return set()
    out = set()
    for r in requests_current.to_dict("records"):
        if str(r.get("match_key", "")).startswith("UNMATCHED"):
            continue
        out.add(_date_key(key_parts(r, abbreviations)))
    return out


def select_history(history: pd.DataFrame, email_keys: set[str],
                   cutovers: Mapping[str, pd.Timestamp]) -> pd.DataFrame:
    """history + a `use` column: kept | in_email_reports | after_cutover."""
    h = history.copy()
    cut = pd.to_datetime(h["division"].map(cutovers)).astype("datetime64[ns]")
    covered = h["date_key"].isin(email_keys).to_numpy()
    after = (h["call_datetime"].dt.normalize() >= cut).fillna(False).to_numpy()
    h["use"] = np.select([covered, after], ["in_email_reports", "after_cutover"], default="kept")
    return h


def classify_history(kept: pd.DataFrame, cfg: LateLogicConfig) -> pd.DataFrame:
    """History requests -> CLASSIFIED_COLUMNS rows (record_source = history_sheet)."""
    if not len(kept):
        return coerce(pd.DataFrame(), CLASSIFIED_COLUMNS)
    h = kept.reset_index(drop=True)
    cal = cfg.calendar
    call_date = h["call_datetime"].dt.normalize()
    sla = np.array([cfg.sla_for(t) for t in h["insp_type"]], dtype="int64")
    due = pd.to_datetime(pd.Series(cal.due_dates(call_date, sla))).astype("datetime64[ns]")
    missing_years = cal.check_years(pd.concat([call_date, due]), strict=cfg.strict_holidays)
    flag = h["late_flag"]
    status = np.select([flag == "1", flag == "0"], ["hist_late", "hist_on_time"], default="hist_unknown")
    ever_red = h["ever_red"].to_numpy(dtype=bool)
    flags = []
    for i in range(len(h)):
        f = []
        if flag.iat[i] == "":
            f.append("late_flag_blank")
        elif ever_red[i] != (flag.iat[i] == "1"):
            f.append("red_font_disagrees_with_flag")
        if missing_years and (call_date.iat[i].year in missing_years or due.iat[i].year in missing_years):
            f.append("holiday_year_missing")
        flags.append(";".join(f))
    out = pd.DataFrame({
        "inspection_request_id": h["history_request_id"], "match_key": h["match_key"],
        "inspector": h["inspector"], "ward": h["ward"], "call_datetime": h["call_datetime"],
        "ap_number": h["ap_number"], "address": h["address"], "insp_type": h["insp_type"], "work_group": "",
        "fulfilled_late": flag, "is_red": ever_red, "division": h["division"],
        "source_filename": h["source_file"], "ingested_at": h["imported_at"], "ingestion_batch_id": h["import_batch_id"],
        "n_reports": h["sheet_rows"], "ever_red": ever_red, "dedupe_mark": "", "review_flag": False,
        "call_date": call_date, "sla_business_days": sla, "due_date": due, "is_open": False,
        "status": status, "is_late": status == "hist_late", "is_judged": False,
        "business_days_late": 0, "business_days_open": 0, "font_mismatch": None, "mismatch_reason": "",
        "dq_flags": flags, "record_source": HISTORY_SOURCE,
    })
    return coerce(out, CLASSIFIED_COLUMNS)


def load_history(storage: StorageBackend) -> pd.DataFrame | None:
    if "requests_history" not in read_manifest(storage).get("datasets", {}):
        return None
    try:
        return load_latest_dataset(storage, "requests_history")
    except DatasetNotFound:
        return None


def with_history(classified: pd.DataFrame, history: pd.DataFrame | None, requests_current: pd.DataFrame | None,
                 report_dates_by_division: Mapping[str, Sequence[date]], cfg: LateLogicConfig,
                 abbreviations: Mapping[str, str]) -> pd.DataFrame:
    """The classified email requests plus the history requests that the emails don't cover."""
    if history is None or not len(history):
        return classified
    sel = select_history(history, email_date_keys(requests_current, abbreviations),
                         cutover_dates(report_dates_by_division))
    hist = classify_history(sel[sel["use"] == "kept"], cfg)
    if not len(hist):
        return classified
    return coerce(pd.concat([classified, hist], ignore_index=True), CLASSIFIED_COLUMNS)


# ---------------------------------------------------------------------------
# Import (dry run or apply) + reconciliation report
# ---------------------------------------------------------------------------
@dataclass
class ImportResult:
    batch_id: str
    applied: bool
    files: list[FileReport]
    report_path: Path
    summary: dict
    reclassify: dict | None = None

    def text(self) -> str:
        s = self.summary
        lines = [f"History import {self.batch_id} ({'APPLIED' if self.applied else 'DRY RUN - nothing stored'})"]
        for f in self.files:
            lines.append(f"  {f.file}: {f.division}, {f.rows_read:,} rows -> {f.requests:,} requests "
                         f"(calls {f.first_call_date}..{f.last_call_date})")
        lines.append(f"  History requests: {s['history_requests']:,}; used {s['kept']:,}; "
                     f"covered by emailed reports {s['in_email_reports']:,}; after the cutover {s['after_cutover']:,}")
        if s.get("history_on_time_pct") is not None:
            lines.append(f"  History on-time (ISD red font): {s['history_on_time_pct']}% "
                         f"({s['hist_on_time']:,}/{s['hist_on_time'] + s['hist_late']:,})")
        if s.get("overlap_requests"):
            lines.append(f"  Overlap check: {s['overlap_requests']:,} requests in both; history flag agrees with the "
                         f"emailed red font for {s['overlap_flag_matches_red_pct']}%")
        lines.append(f"  Report: {self.report_path}")
        if self.reclassify:
            r = self.reclassify
            lines.append(f"  Reclassified {r['batch_id']}: on-time {r['on_time_pct']}% "
                         f"({r['numerator']}/{r['denominator']})" + (f"; published {r['published_to']}"
                                                                    if r.get("published_to") else ""))
            if r.get("publish_error"):
                lines.append(f"  Power BI sheet NOT updated (the data was saved): {r['publish_error']}")
        return "\n".join(lines)


def md_table(df: pd.DataFrame) -> str:
    """A plain Markdown table (no extra dependency)."""
    if df is None or not len(df):
        return "(none)"
    cols = [str(c) for c in df.columns]
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for row in df.itertuples(index=False):
        lines.append("| " + " | ".join("" if (isinstance(v, float) and np.isnan(v)) else str(v) for v in row) + " |")
    return "\n".join(lines)


def _pct(n: int, d: int) -> float | None:
    return round(n / d * 100, 1) if d else None


def overlap_check(selected: pd.DataFrame, email_classified: pd.DataFrame | None,
                  abbreviations: Mapping[str, str]) -> pd.DataFrame:
    """History requests that are also in the emailed reports: their ISD flag next to the emailed
    red font and the pipeline's verdict. Counts only (one row per combination)."""
    cols = ["history_flag", "emailed_red_font", "pipeline_verdict", "requests"]
    if email_classified is None or not len(email_classified):
        return pd.DataFrame(columns=cols)
    em = email_classified[email_classified["record_source"] != HISTORY_SOURCE]
    em = em[~em["match_key"].str.startswith("UNMATCHED")]
    em = em.assign(date_key=[_date_key(key_parts(r, abbreviations)) for r in em.to_dict("records")])
    em = em.drop_duplicates("date_key")
    both = selected[selected["use"] == "in_email_reports"].merge(
        em[["date_key", "ever_red", "status", "is_judged", "is_late"]], on="date_key", how="inner",
        suffixes=("", "_email"))
    if not len(both):
        return pd.DataFrame(columns=cols)
    both["history_flag"] = both["late_flag"].map({"1": "late", "0": "not late"}).fillna("blank")
    both["emailed_red_font"] = np.where(both["ever_red_email"], "red", "not red")
    both["pipeline_verdict"] = np.where(~both["is_judged"], "not judged (" + both["status"] + ")",
                                        np.where(both["is_late"], "late", "on time"))
    return both.groupby(["history_flag", "emailed_red_font", "pipeline_verdict"]).size() \
        .reset_index(name="requests").sort_values("requests", ascending=False)


def build_report(files: list[FileReport], selected: pd.DataFrame, cutovers: Mapping[str, pd.Timestamp],
                 overlap: pd.DataFrame) -> tuple[dict, dict[str, pd.DataFrame]]:
    use = selected["use"].value_counts()
    kept = selected[selected["use"] == "kept"]
    hl, ho = int((kept["late_flag"] == "1").sum()), int((kept["late_flag"] == "0").sum())
    summary = {
        "history_requests": len(selected), "kept": int(use.get("kept", 0)),
        "in_email_reports": int(use.get("in_email_reports", 0)), "after_cutover": int(use.get("after_cutover", 0)),
        "hist_late": hl, "hist_on_time": ho, "hist_unknown": int((kept["late_flag"] == "").sum()),
        "history_on_time_pct": _pct(ho, ho + hl),
        "cutover": {d: str(t.date()) for d, t in cutovers.items()},
    }
    if len(overlap):
        agree = overlap[((overlap["history_flag"] == "late") & (overlap["emailed_red_font"] == "red")) |
                        ((overlap["history_flag"] == "not late") & (overlap["emailed_red_font"] == "not red"))]
        flagged = overlap[overlap["history_flag"] != "blank"]
        summary["overlap_requests"] = int(overlap["requests"].sum())
        summary["overlap_flag_matches_red_pct"] = _pct(int(agree["requests"].sum()), int(flagged["requests"].sum()))

    tables: dict[str, pd.DataFrame] = {"files": pd.DataFrame([{k: v for k, v in asdict(f).items() if k != "warnings"}
                                                               for f in files])}
    by_div = []
    for div in DIVISIONS:
        s = selected[selected["division"] == div]
        k = s[s["use"] == "kept"]
        l_, o_ = int((k["late_flag"] == "1").sum()), int((k["late_flag"] == "0").sum())
        by_div.append({"division": div, "cutover_first_emailed_report": summary["cutover"].get(div, "(none)"),
                       "history_requests": len(s), "used": len(k),
                       "covered_by_emails": int((s["use"] == "in_email_reports").sum()),
                       "after_cutover": int((s["use"] == "after_cutover").sum()),
                       "first_call": str(k["call_datetime"].min().date()) if len(k) else "",
                       "last_call": str(k["call_datetime"].max().date()) if len(k) else "",
                       "hist_on_time": o_, "hist_late": l_, "hist_unknown": int((k["late_flag"] == "").sum()),
                       "history_on_time_pct": _pct(o_, o_ + l_)})
    tables["by_division"] = pd.DataFrame(by_div)
    k = kept.assign(month=kept["call_datetime"].dt.strftime("%Y-%m"))
    tables["by_division_month"] = (k.groupby(["division", "month"])
                                   .apply(lambda g: pd.Series({
                                       "requests": len(g), "hist_on_time": int((g["late_flag"] == "0").sum()),
                                       "hist_late": int((g["late_flag"] == "1").sum()),
                                       "history_on_time_pct": _pct(int((g["late_flag"] == "0").sum()),
                                                                   int((g["late_flag"] != "").sum()))}),
                                          include_groups=False)
                                   .reset_index()) if len(k) else pd.DataFrame()
    tables["overlap_check"] = overlap
    return summary, tables


def write_report(report_dir: Path, batch_id: str, applied: bool, summary: dict, tables: dict[str, pd.DataFrame],
                 files: list[FileReport]) -> Path:
    """A local, counts-only report (no names, addresses or contact data). Not exported anywhere."""
    out = Path(report_dir) / f"history_import_{batch_id}"
    out.mkdir(parents=True, exist_ok=True)
    for name, t in tables.items():
        t.to_csv(out / f"{name}.csv", index=False)
    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
    md = [f"# History import {batch_id}", "",
          "**Applied** (stored, then reclassified)." if applied else
          "**Dry run.** Nothing was stored. Re-run with `--apply` to store it.", "",
          f"- History requests found: **{summary['history_requests']:,}**",
          f"- Used (before the cutover, not in the emailed reports): **{summary['kept']:,}**",
          f"- Already in the emailed reports (email wins): {summary['in_email_reports']:,}",
          f"- Called on/after the cutover but not in the emailed reports: {summary['after_cutover']:,}",
          f"- History on-time % (ISD red font, used requests): **{summary['history_on_time_pct']}%** "
          f"({summary['hist_on_time']:,} on time, {summary['hist_late']:,} late, "
          f"{summary['hist_unknown']:,} blank flag)", ""]
    if summary.get("overlap_requests"):
        md += [f"**Overlap check:** {summary['overlap_requests']:,} requests appear in both the history and the "
               f"emailed reports. The history's late flag matches the emailed red font for "
               f"**{summary['overlap_flag_matches_red_pct']}%** of them.", ""]
    md += ["## By division", "", md_table(tables["by_division"]), "",
           "## Files", "", md_table(tables["files"]), ""]
    if len(tables["overlap_check"]):
        md += ["## Overlap: history flag vs emailed red font vs pipeline verdict", "",
               md_table(tables["overlap_check"]), ""]
    warn = [f"- {f.file}: {w}" for f in files for w in f.warnings]
    if warn:
        md += ["## Parser notes", "", *warn, ""]
    md += ["`by_division_month.csv` has the monthly history on-time % per division.", ""]
    (out / "README.md").write_text("\n".join(md))
    return out


def import_history(
    paths: Sequence[str | Path],
    settings: Settings,
    storage: StorageBackend,
    *,
    apply: bool = False,
    division: str | None = None,
    report_dir: Path | None = None,
    today: date | None = None,
    strict_holidays: bool | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> ImportResult:
    from isd_pipeline.ingestion.snapshots import report_dates_by_division
    from isd_pipeline.late_logic.rules import default_config
    from isd_pipeline.pipeline import reclassify

    say = on_progress or (lambda m: log.info(m))
    if not paths:
        raise HistoryImportError("Give at least one history file.")
    if division and division not in DIVISIONS:
        raise HistoryImportError(f"--division must be one of {', '.join(DIVISIONS)}")
    if division and len(paths) > 1:
        raise HistoryImportError("--division can only be used with a single file.")
    plan = []
    for p in paths:
        div = division or detect_division(p)
        if div is None:
            raise HistoryImportError(
                f"{Path(p).name}: can't tell which division this file is. Combined files ('all departments', "
                f"'Big File') have no division column - import the per-department files instead, or pass "
                f"--division for a single-department file.")
        plan.append((Path(p), div))

    imported_at = datetime.now(timezone.utc)
    today = today or date.today()
    batch_id = f"H{imported_at:%Y%m%d-%H%M%S}"
    cfg = default_config(settings, strict_holidays=strict_holidays)

    reports: list[FileReport] = []
    new = None
    for p, div in plan:
        say(f"Reading {p.name} ({div}) ...")
        h, rep = read_history_file(p, div, settings, batch_id=batch_id, imported_at=imported_at, today=today)
        reports.append(rep)
        new = merge_history(new, h)

    manifest = read_manifest(storage)
    if apply and not manifest:
        raise HistoryImportError("No pipeline data yet: run the daily pipeline (or a backfill) at least once "
                                 "before importing history, so the emailed reports can take precedence.")
    existing = load_history(storage) if manifest else None
    combined = merge_history(existing, new)
    current = load_latest_dataset(storage, "requests_current") if manifest else None
    email_classified = load_latest_dataset(storage, "requests_classified") if manifest else None
    dates = report_dates_by_division(storage)
    cut = cutover_dates(dates)
    selected = select_history(combined, email_date_keys(current, settings.address_abbreviations), cut)
    classify_history(selected[selected["use"] == "kept"], cfg)   # fail early (e.g. missing holiday year)
    overlap = overlap_check(selected, email_classified, settings.address_abbreviations)
    summary, tables = build_report(reports, selected, cut, overlap)

    result = ImportResult(batch_id=batch_id, applied=apply, files=reports,
                          report_path=Path(report_dir or DEFAULT_REPORT_DIR), summary=summary)
    if apply:
        say("Storing the history dataset ...")
        f = save_dataframe(storage, "processed_data", f"requests_history__{batch_id}.csv", combined, HISTORY_COLUMNS,
                           {"kind": "dataset", "batch_id": batch_id, "dataset": "requests_history"})
        manifest = read_manifest(storage)
        manifest.setdefault("datasets", {})["requests_history"] = file_entry(
            f, rows=len(combined), files=[r.file for r in reports])
        write_manifest(storage, manifest)
        say("Re-running the late logic and exports with the history ...")
        result.reclassify = reclassify(settings=settings, storage=storage, strict_holidays=strict_holidays)
    result.report_path = write_report(result.report_path, batch_id, apply, summary, tables, reports)
    return result
