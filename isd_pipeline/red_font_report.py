"""Red font vs the pipeline's late rule, for the end-of-project presentation (not the dashboard).

    python -m isd_pipeline.cli red-font-report

Writes local_reports/red_font_vs_logic_<batch>/ (README.md + CSVs). Counts only: no names,
addresses or contact details. Uses the emailed-report requests the pipeline judged; history
requests are left out (their verdict IS the red font, so there is nothing to compare).
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from isd_pipeline.history import DEFAULT_REPORT_DIR, HISTORY_SOURCE, md_table

REASONS = {
    "calendar_adjustment": ("Red font said late, the rule says on time",
                            "The deadline moved because of a weekend or City holiday. The red font appears to count calendar "
                            "days; the rule counts business days and skips holidays."),
    "excused_by_note": ("Red font said late, the rule says on time",
                        "The inspector left a meaningful note (contacted the requester) before the due date."),
    "other_red_not_late": ("Red font said late, the rule says on time",
                           "Closed by the due date, with no weekend or holiday involved."),
    "missed_by_source": ("Red font said not late, the rule says late",
                         "Past its due date (closed late or still open), but never shown in red."),
}


def build(classified: pd.DataFrame) -> tuple[dict, dict[str, pd.DataFrame]]:
    em = classified[classified["record_source"] != HISTORY_SOURCE]
    judged = em[em["is_judged"].astype(bool)]
    red = judged["ever_red"].astype(bool)
    late = judged["is_late"].astype(bool)
    n = len(judged)
    agree = int((red == late).sum())
    summary = {
        "judged_requests": n,
        "red_and_late": int((red & late).sum()),
        "red_but_on_time": int((red & ~late).sum()),
        "not_red_but_late": int((~red & late).sum()),
        "not_red_and_on_time": int((~red & ~late).sum()),
        "agree": agree,
        "agree_pct": round(agree / n * 100, 1) if n else None,
        "corrected": n - agree,
        "corrected_pct": round((n - agree) / n * 100, 1) if n else None,
        "first_call_date": str(judged["call_date"].min().date()) if n else "",
        "last_call_date": str(judged["call_date"].max().date()) if n else "",
        "as_of": str(pd.Timestamp(judged["as_of"].max()).date()) if n else "",
    }
    mm = judged[judged["font_mismatch"].fillna(False).astype(bool)]
    reasons = pd.DataFrame([{"reason": r, "what_happened": REASONS[r][0], "requests": int((mm["mismatch_reason"] == r).sum()),
                             "explanation": REASONS[r][1]} for r in REASONS])
    rows = []
    for div, g in judged.groupby("division"):
        r, l_ = g["ever_red"].astype(bool), g["is_late"].astype(bool)
        rows.append({"division": div, "judged": len(g), "agree": int((r == l_).sum()),
                     "red_but_on_time": int((r & ~l_).sum()), "not_red_but_late": int((~r & l_).sum()),
                     "agree_pct": round(int((r == l_).sum()) / len(g) * 100, 1)})
    matrix = pd.DataFrame([
        {"red_font": "late (red)", "rule_late": summary["red_and_late"], "rule_on_time": summary["red_but_on_time"]},
        {"red_font": "not late", "rule_late": summary["not_red_but_late"], "rule_on_time": summary["not_red_and_on_time"]},
    ])
    return summary, {"matrix": matrix, "by_reason": reasons, "by_division": pd.DataFrame(rows)}


def write(classified: pd.DataFrame, batch_id: str, report_dir: Path | None = None) -> tuple[Path, dict]:
    summary, tables = build(classified)
    out = Path(report_dir or DEFAULT_REPORT_DIR) / f"red_font_vs_logic_{batch_id}"
    out.mkdir(parents=True, exist_ok=True)
    for name, t in tables.items():
        t.to_csv(out / f"{name}.csv", index=False)
    s = summary
    md = [f"# Red font vs the pipeline's late rule ({batch_id})", "",
          f"Emailed reports, requests called {s['first_call_date']} to {s['last_call_date']}, data as of {s['as_of']}. "
          f"Only judged requests (closed, or open and past due) are compared.", "",
          f"- Judged requests: **{s['judged_requests']:,}**",
          f"- Red font and the rule agree: **{s['agree']:,}** ({s['agree_pct']}%)",
          f"- **Corrected by the rule: {s['corrected']:,}** ({s['corrected_pct']}%)",
          f"  - shown red but on time: {s['red_but_on_time']:,}",
          f"  - late but never shown red: {s['not_red_but_late']:,}", "",
          "## Red font vs rule", "", md_table(tables["matrix"]), "",
          "## Why they differ", "", md_table(tables["by_reason"]), "",
          "## By division", "", md_table(tables["by_division"]), ""]
    (out / "README.md").write_text("\n".join(md))
    return out, summary
