"""Generate the Power BI project (PBIP, text format) that reads the published Google Sheet.

    python -m isd_pipeline.cli powerbi-project            # (re)writes powerbi/

Output (open the .pbip in Power BI Desktop on Windows):
  powerbi/ISD Permit Inspection.pbip                  the dashboard for ISD (deployment)
  powerbi/ISD Permit Inspection - Presentation.pbip   the same pages plus "Methodology & validation"
  powerbi/ISD Permit Inspection.SemanticModel/        data model in TMDL, shared by both reports
  powerbi/<name>.Report/                              report pages (PBIR), from powerbi_report.py
  powerbi/manual/                                the same queries (.pq) and measures (.dax) as plain
                                                 text, for building the model by hand if needed

Everything is generated from isd_pipeline/schema.py, so the Power BI columns can't drift from
the pipeline's. The measures reproduce isd_pipeline/late_logic/aggregate.py:
  On-time % = (on_time + on_time_contacted) / judged, judged = on_time, on_time_contacted,
  late, open_overdue (open_not_due, unknown_close and invalid are excluded).
  History % = hist_on_time / (hist_on_time + hist_late): requests from the City's history
  sheets, judged by ISD's own red font ("FullFilled Late"), kept apart from the rule above.
No private column (contact details, notes) is ever part of the model (isd_pipeline/privacy.py).
Check the numbers with: python -m isd_pipeline.cli powerbi-check
"""
from __future__ import annotations

import json
from pathlib import Path

from isd_pipeline import powerbi_report
from isd_pipeline.privacy import PRIVATE_FIELDS
from isd_pipeline.schema import CLASSIFIED_COLUMNS
from isd_pipeline.settings import PROJECT_ROOT

NAME = "ISD Permit Inspection"
PRESENTATION_NAME = f"{NAME} - Presentation"
BASE_THEME_FILE = Path(__file__).parent / "config" / "powerbi" / f"{powerbi_report.BASE_THEME}.json"
OUT_DIR = PROJECT_ROOT / "powerbi"
PLACEHOLDER_URL = "https://docs.google.com/spreadsheets/d/PASTE-YOUR-SHEET-ID/edit"
LOW_N = 10

# schema type -> (TMDL dataType, Power Query type, format string)
TYPES = {
    "str": ("string", "type text", None),
    "date": ("dateTime", "type date", "yyyy-mm-dd"),
    "datetime": ("dateTime", "type datetime", "yyyy-mm-dd hh:nn:ss"),
    "datetime_utc": ("string", "type text", None),     # ingested_at, kept as the ISO text with its Z
    "bool": ("boolean", "type logical", None),
    "bool_or_null": ("boolean", "type logical", None),
    "int": ("int64", "Int64.Type", "0"),
    "float": ("double", "type number", None),
}

EXTRA_EXPORT_COLUMNS = {"export_batch_id": "str", "export_source_files": "str"}


def request_columns() -> dict[str, str]:
    cols = {c: t for c, t in CLASSIFIED_COLUMNS.items() if c not in PRIVATE_FIELDS}
    cols.update({c: t for c, t in EXTRA_EXPORT_COLUMNS.items() if c not in cols})
    return cols


MEASURES: list[tuple[str, str, str | None, str]] = [
    # name, DAX, format, description
    ("Request count", "COUNTROWS ( Requests )", "#,0", "All requests, any status."),
    ("Judged", "CALCULATE ( COUNTROWS ( Requests ), Requests[is_judged] = TRUE () )", "#,0",
     "Requests with a verdict: on_time, on_time_contacted, late, open_overdue."),
    ("On time", 'CALCULATE ( COUNTROWS ( Requests ), Requests[status] IN { "on_time", "on_time_contacted" } )',
     "#,0", "On time, including on time (contacted)."),
    ("On-time %", "DIVIDE ( [On time] + 0, [Judged] )", "0.0%", "On time / judged. Grey it out when Low n = 1."),
    ("Low n", f"IF ( [Judged] < {LOW_N}, 1, 0 )", "0",
     f"1 when fewer than {LOW_N} requests are judged: don't rank on these."),
    ("Late", 'CALCULATE ( COUNTROWS ( Requests ), Requests[status] IN { "late", "open_overdue" } )', "#,0",
     "Late, closed or still open."),
    ("Open-overdue backlog", 'CALCULATE ( COUNTROWS ( Requests ), Requests[status] = "open_overdue" )', "#,0",
     "Still open on the latest report and past the due date."),
    ("Median business days late (backlog)",
     'CALCULATE ( MEDIAN ( Requests[business_days_late] ), Requests[status] = "open_overdue" )', "0.0",
     "Typical lateness of the open-overdue backlog."),
    ("Open, not due", 'CALCULATE ( COUNTROWS ( Requests ), Requests[status] = "open_not_due" )', "#,0",
     "Open and not yet due: not judged."),
    ("Unknown (report gap)", 'CALCULATE ( COUNTROWS ( Requests ), Requests[status] = "unknown_close" ) + 0', "#,0",
     "Closed during missing reports past the due date: not judged."),
    ("Font mismatches", "CALCULATE ( COUNTROWS ( Requests ), Requests[font_mismatch] = TRUE () )", "#,0",
     "Red font in Power BI's report disagrees with the late rule."),
    ("Review queue", "CALCULATE ( COUNTROWS ( Requests ), Requests[review_flag] = TRUE () ) + 0", "#,0",
     "Requests the pipeline would not match automatically."),
    ("Data as of", "MAX ( Requests[as_of] )", "yyyy-mm-dd", "Latest report date in the data."),
    ("Requests from email reports",
     'CALCULATE ( COUNTROWS ( Requests ), Requests[record_source] = "email_reports" )', "#,0",
     "Requests judged by the pipeline's late rule (the daily emailed reports)."),
    ("History requests", 'CALCULATE ( COUNTROWS ( Requests ), Requests[record_source] = "history_sheet" )', "#,0",
     "Requests from the City's history sheets (before the emailed reports start)."),
    ("History judged",
     'CALCULATE ( COUNTROWS ( Requests ), Requests[status] IN { "hist_on_time", "hist_late" } )', "#,0",
     "History requests with an ISD late flag (blank flags are excluded)."),
    ("History on time", 'CALCULATE ( COUNTROWS ( Requests ), Requests[status] = "hist_on_time" )', "#,0",
     "History requests ISD did not mark late."),
    ("History on-time %", "DIVIDE ( [History on time] + 0, [History judged] )", "0.0%",
     "ISD's own red-font verdict on the history period. Not the same method as On-time %: show them "
     "as separate series, never add them together."),
    ("On-time % (10+ judged)", f"IF ( [Judged] >= {LOW_N}, [On-time %] )", "0.0%",
     f"On-time %, blank when fewer than {LOW_N} requests are judged. Use it to rank inspectors."),
    ("Sample", f'IF ( [Judged] > 0 && [Judged] < {LOW_N}, "Low n" )', None,
     f"Shows Low n when fewer than {LOW_N} requests are judged."),
    ("Median business days late (late)",
     'CALCULATE ( MEDIAN ( Requests[business_days_late] ), Requests[status] = "late" )', "0.0",
     "Typical lateness of requests closed late."),
    ("Red-font on-time %",
     "DIVIDE ( CALCULATE ( COUNTROWS ( Requests ), Requests[is_judged] = TRUE (), Requests[ever_red] = FALSE () ) + 0, "
     "[Judged] )", "0.0%",
     "Judged requests never shown in red font / judged: what the red font alone would say."),
    ("Rule vs red font (pts)", "( [On-time %] - [Red-font on-time %] ) * 100", "+0.0;-0.0;0.0",
     "How many percentage points the business-day rule moves the on-time rate."),
    ("Data-quality flags",
     'CALCULATE ( COUNTROWS ( Requests ), LEN ( Requests[dq_flags] ) > 0, Requests[record_source] = "email_reports" )',
     "#,0", "Emailed-report requests with at least one data-quality flag."),
    ("Data as of label",
     'FORMAT ( CALCULATE ( MAX ( Requests[as_of] ), Requests[record_source] = "email_reports" ), "mmm d, yyyy" )',
     None, "Latest emailed report date, as text (for the Data as of card)."),
]

# Readable versions of coded columns, for slicers, legends and tables.
CALCULATED_COLUMNS: list[tuple[str, str, str]] = [
    ("Inspector name",
     'IF ( LEN ( Requests[inspector] ) = 0, "(no inspector assigned)", Requests[inspector] )',
     "Inspector, with blanks shown as (no inspector assigned)."),
    ("Status label",
     'SWITCH ( Requests[status], "on_time", "On time", "on_time_contacted", "On time (contacted)", '
     '"late", "Late", "open_overdue", "Open & overdue", "open_not_due", "Open, not due", '
     '"unknown_close", "Unknown (report gap)", "invalid", "Invalid", "hist_on_time", "History: on time", '
     '"hist_late", "History: late", "hist_unknown", "History: no flag", Requests[status] )',
     "status in words."),
    ("Mismatch reason label",
     'SWITCH ( Requests[mismatch_reason], "calendar_adjustment", "Weekend or holiday", '
     '"excused_by_note", "Contact note by due date", "other_red_not_late", "Red, closed on time", '
     '"missed_by_source", "Late, never red", BLANK () )',
     "Why the red font and the rule disagree, in words."),
]

CALENDAR_DAX = """\
VAR FirstDay = COALESCE ( MIN ( Requests[call_date] ), DATE ( 2024, 1, 1 ) )
VAR LastDay = MAX ( COALESCE ( MAX ( Requests[as_of] ), TODAY () ), TODAY () )
RETURN
    ADDCOLUMNS (
        CALENDAR ( FirstDay, LastDay ),
        "Year", YEAR ( [Date] ),
        "Month", FORMAT ( [Date], "yyyy-MM" ),
        "Week start", [Date] - WEEKDAY ( [Date], 3 ),
        "Weekday", FORMAT ( [Date], "ddd" ),
        "Is holiday", NOT ISBLANK ( LOOKUPVALUE ( Holidays[date], Holidays[date], [Date] ) ),
        "Is business day", WEEKDAY ( [Date], 2 ) <= 5
            && ISBLANK ( LOOKUPVALUE ( Holidays[date], Holidays[date], [Date] ) )
    )"""
CALENDAR_COLUMNS = [("Date", "dateTime", "yyyy-mm-dd"), ("Year", "int64", "0"), ("Month", "string", None),
                    ("Week start", "dateTime", "yyyy-mm-dd"), ("Weekday", "string", None),
                    ("Is holiday", "boolean", None), ("Is business day", "boolean", None)]


def _q(name: str) -> str:
    """Quote a TMDL object name when needed."""
    if name.replace("_", "").isalnum() and not name[0].isdigit():
        return name
    return "'" + name.replace("'", "''") + "'"


def _m_list(items) -> str:
    return "{" + ", ".join(f'"{i}"' for i in items) + "}"


def sheet_query(tab: str, cols: dict[str, str]) -> str:
    """Power Query (M) for one tab: find it, make sure headers and every column exist, set types."""
    names = list(cols)
    non_text = [c for c, t in cols.items() if TYPES[t][1] != "type text"]
    types = ", ".join(f'{{"{c}", {TYPES[t][1]}}}' for c, t in cols.items())
    return f"""let
    // Find the tab by name (any capitalisation). Prefer a sheet over a table of the same name.
    TabName = (r) => Text.Lower(Text.Trim(Text.From(Record.FieldOrDefault(r, "Name",
        Record.FieldOrDefault(r, "name", Record.FieldOrDefault(r, "Item", "")))))),
    Matches = Table.SelectRows(SheetTabs, each TabName(_) = "{tab}"),
    Ranked = Table.Sort(Table.AddColumn(Matches, "_rank", each
        if Text.From(Record.FieldOrDefault(_, "ItemKind", "Sheet")) = "Sheet" then 0 else 1), {{"_rank"}}),
    Tab = if Table.IsEmpty(Ranked) then error Error.Record("Tab not found",
            "The sheet has no tab named {tab}. Check the SheetUrl parameter (Transform data > Edit parameters). "
            & "Tabs found: " & Text.Combine(List.Transform(Table.ToRecords(SheetTabs), each TabName(_)), ", "))
        else Ranked{{0}}[Data],
    Headers = if List.Contains(Table.ColumnNames(Tab), "{names[0]}") then Tab
        else Table.PromoteHeaders(Tab, [PromoteAllScalars = true]),
    Selected = Table.SelectColumns(Headers, {_m_list(names)}, MissingField.UseNull),
    Blanks = Table.ReplaceValue(Selected, "", null, Replacer.ReplaceValue, {_m_list(non_text)}),
    Typed = Table.TransformColumnTypes(Blanks, {{{types}}}, "en-US")
in
    Typed"""


def _indent(text: str, tabs: int) -> str:
    pad = "\t" * tabs
    return "\n".join(pad + line if line else line for line in text.splitlines())


def _table_tmdl(name: str, cols: dict[str, str], tab: str, measures: bool = False, description: str = "") -> str:
    out = []
    if description:
        out.append(f"/// {description}")
    out.append(f"table {_q(name)}")
    out.append("")
    if measures:
        for mname, dax, fmt, desc in MEASURES:
            out.append(f"\t/// {desc}")
            out.append(f"\tmeasure {_q(mname)} = {dax}")
            if fmt:
                out.append(f"\t\tformatString: {fmt}")
            out.append("")
    if measures:
        for cname, dax, desc in CALCULATED_COLUMNS:
            out.append(f"\t/// {desc}")
            out.append(f"\tcolumn {_q(cname)} = {dax}")
            out.append("\t\tdataType: string")
            out.append("\t\tsummarizeBy: none")
            out.append("")
    for col, t in cols.items():
        dtype, _, fmt = TYPES[t]
        out.append(f"\tcolumn {_q(col)}")
        out.append(f"\t\tdataType: {dtype}")
        if fmt:
            out.append(f"\t\tformatString: {fmt}")
        out.append("\t\tsummarizeBy: none")
        out.append(f"\t\tsourceColumn: {col}")
        out.append("")
    out.append(f"\tpartition {_q(name)} = m")
    out.append("\t\tmode: import")
    out.append("\t\tsource =")
    out.append(_indent(sheet_query(tab, cols), 4))
    out.append("")
    return "\n".join(out)


def _calendar_tmdl() -> str:
    out = ["/// Every day from the first call date to today, with City holidays and business days.",
           "table Calendar", "\tdataCategory: Time", ""]
    for col, dtype, fmt in CALENDAR_COLUMNS:
        out.append(f"\tcolumn {_q(col)}")
        out.append(f"\t\tdataType: {dtype}")
        if col == "Date":
            out.append("\t\tisKey")
        if fmt:
            out.append(f"\t\tformatString: {fmt}")
        out.append("\t\tsummarizeBy: none")
        out.append("\t\tisNameInferred")
        out.append(f"\t\tsourceColumn: [{col}]")
        out.append("")
    out.append("\tpartition Calendar = calculated")
    out.append("\t\tmode: import")
    out.append("\t\tsource =")
    out.append(_indent(CALENDAR_DAX, 4))
    out.append("")
    return "\n".join(out)


def files() -> dict[str, str]:
    """Relative path -> file content for the whole project."""
    sm = f"{NAME}.SemanticModel"
    holidays = {"date": "date", "name": "str"}
    meta = {"key": "str", "value": "str"}
    out = {
        f"{sm}/definition.pbism": json.dumps({"version": "4.0", "settings": {}}, indent=2) + "\n",
        f"{sm}/definition/database.tmdl": "database\n\tcompatibilityLevel: 1550\n",
        f"{sm}/definition/model.tmdl": "\n".join([
            "model Model", "\tculture: en-US", "\tdefaultPowerBIDataSourceVersion: powerBI_V3",
            "\tsourceQueryCulture: en-US", "", "ref table Requests", "ref table Holidays", "ref table Meta",
            "ref table Calendar", ""]),
        f"{sm}/definition/expressions.tmdl": "\n".join([
            "/// The Google Sheet the pipeline publishes (sheets.enabled). Paste its URL here, or in Power BI:",
            "/// Transform data > Edit parameters.",
            f'expression SheetUrl = "{PLACEHOLDER_URL}" meta [IsParameterQuery=true, Type="Text", '
            "IsParameterQueryRequired=true]", "",
            "/// All tabs of the sheet (not loaded; the tables below pick their tab from it).",
            "expression SheetTabs =", _indent("let\n    Source = GoogleSheets.Contents(SheetUrl)\nin\n    Source", 2),
            ""]),
        f"{sm}/definition/relationships.tmdl": "\n".join([
            "relationship Requests_call_date_Calendar", "\tfromColumn: Requests.call_date",
            "\ttoColumn: Calendar.Date", ""]),
        f"{sm}/definition/tables/Requests.tmdl": _table_tmdl(
            "Requests", request_columns(), "requests_classified", measures=True,
            description="One row per inspection request, as classified by the pipeline (no contact details or notes)."),
        f"{sm}/definition/tables/Holidays.tmdl": _table_tmdl(
            "Holidays", holidays, "holidays", description="ISD closure days (config/holidays.csv)."),
        f"{sm}/definition/tables/Meta.tmdl": _table_tmdl(
            "Meta", meta, "meta", description="When the sheet was refreshed, from which batch, as-of per division."),
        f"{sm}/definition/tables/Calendar.tmdl": _calendar_tmdl(),
        "manual/Requests.pq": "// Power Query for the Requests table (Home > Transform data > New source > Blank query)\n"
                              "// Needs two other queries: SheetUrl (a text parameter) and SheetTabs (see SheetTabs.pq).\n"
                              + sheet_query("requests_classified", request_columns()) + "\n",
        "manual/Holidays.pq": sheet_query("holidays", holidays) + "\n",
        "manual/SheetTabs.pq": "let\n    Source = GoogleSheets.Contents(SheetUrl)\nin\n    Source\n",
        "manual/measures.dax": "\n\n".join(f"// {d}\n{m} =\n{dax}" + (f"\n// format: {f}" if f else "")
                                           for m, dax, f, d in MEASURES) + "\n",
        "manual/Calendar.dax": "// New table (Modeling > New table)\nCalendar =\n" + CALENDAR_DAX + "\n",
        "manual/columns.dax": "// New column on Requests (Table tools > New column), one per block\n\n"
                              + "\n\n".join(f"// {d}\n{c} =\n{dax}" for c, dax, d in CALCULATED_COLUMNS) + "\n",
    }
    base_theme = BASE_THEME_FILE.read_text(encoding="utf-8")
    for name, pages in ((NAME, powerbi_report.DEPLOYMENT_PAGES), (PRESENTATION_NAME, powerbi_report.PRESENTATION_PAGES)):
        rp = f"{name}.Report"
        out[f"{name}.pbip"] = json.dumps({"version": "1.0", "artifacts": [{"report": {"path": rp}}],
                                          "settings": {"enableAutoRecovery": True}}, indent=2) + "\n"
        out.update(powerbi_report.report_files(rp, sm, pages, base_theme))
    return out


REPORT_DIRS = (f"{NAME}.Report", f"{PRESENTATION_NAME}.Report")


def write(out_dir: Path = OUT_DIR) -> list[Path]:
    import shutil
    for d in REPORT_DIRS:                 # pages are regenerated whole: drop stale ones (not .pbi/ caches)
        rd = Path(out_dir) / d
        for sub in ("definition", "StaticResources", "report.json"):
            target = rd / sub
            if target.is_dir():
                shutil.rmtree(target)
            elif target.exists():
                target.unlink()
    written = []
    for rel, content in files().items():
        path = Path(out_dir) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        written.append(path)
    return written
