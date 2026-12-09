# Power BI setup

The pipeline publishes one **Google Sheet** that it updates in place after every run, so its link never changes. Power BI reads that sheet on a schedule. Nobody needs access to anyone else's Power BI: whoever owns the ISD workspace does every step below in their own account.

| Tab in the sheet | What it holds |
|---|---|
| `requests_classified` | one row per request with its status, due date and lateness (no contact fields) |
| `on_time_summary`, `on_time_by_*`, `backlog`, ... | the pipeline's own summary tables |
| `holidays`, `sla` | ISD closure days and deadlines (used by the Power BI calendar) |
| `meta` | when the sheet was refreshed, from which run, and each division's as-of date |

## What's in `powerbi/`
Two reports that share **one data model**. Both read the sheet live and refresh with it.

| Open this | For | Pages |
|---|---|---|
| **`ISD Permit Inspection.pbip`** | ISD, day to day (publish this one) | Overview · Weekly performance · Inspectors · Inspector detail · Backlog and data quality · Long-term trend |
| **`ISD Permit Inspection - Presentation.pbip`** | the end-of-project presentation | **Methodology & validation** first, then the same six pages |

- **Data model** (`ISD Permit Inspection.SemanticModel/`):
  - **Tables:** `Requests`, `Holidays`, `Meta`, and a `Calendar` that flags City holidays and business days.
  - **Relationship:** `Requests[call_date]` → `Calendar[Date]`.
  - **Measures:** on-time %, backlog, red-font comparison and others, matching the pipeline exactly.
  - **Readable columns:** `Inspector name`, `Status label`, `Mismatch reason label`.
  - **One parameter:** `SheetUrl`.
- **Theme:** colors checked for colour-blind readers. Each division keeps one color everywhere; blue is the pipeline's rule, orange is ISD's red font.
- **`manual/`:** the same queries (`.pq`) and measures (`.dax`) as plain text, in case the project won't open.

Every page except *Long-term trend* is filtered to the emailed reports. The history requests are judged by a different method, so they only appear on *Long-term trend*, as their own line.

The project is generated from the pipeline's schema (`isd_pipeline/powerbi_project.py` and `powerbi_report.py`). Regenerate it with `python -m isd_pipeline.cli powerbi-project`. Changes made by hand in Desktop are overwritten when it's regenerated, so make lasting changes in the generator, or save your own copy under another name.

> Tested: both reports open in Power BI Desktop, load the sheet, publish, and display in the Power BI service. If Desktop reports an error opening one, use the manual route in section B, and please report the error so the generator can be fixed.

**Opening tips**
- Keep the `.pbip` file next to its `.Report` and `.SemanticModel` folders. A ZIP must be extracted first (**Extract All**). Opening it from inside the ZIP gives "Required artifact is missing".
- Copy `powerbi/` somewhere outside the project before opening it. `cli powerbi-project` regenerates the project's copy, and a fresh copy has the placeholder `SheetUrl` again, so it needs step A.2 again.

## A. Open the project (Windows, Power BI Desktop)
1. Open `powerbi/ISD Permit Inspection.pbip` (or the Presentation one).
2. Go to **Transform data** → **Edit parameters** → **SheetUrl** and paste the sheet's URL. `cli doctor` prints it, as does the last line of a run.
3. When asked, sign in to **Google** with an account that can open the sheet, then **Close & Apply**. Both reports use the same model, so this is done once.
4. Check the numbers: run `python -m isd_pipeline.cli powerbi-check --deployment NAME` (your deployment's name). It prints the on-time %, backlog and per-division figures that the Overview cards should show for the same data. They should match exactly. If they don't, check that the sheet was refreshed after the last run (the `meta` tab).
5. **Publish** the ISD report to the workspace, then set the Google credential and a scheduled refresh (see the HANDOFF guide).
6. To hand off as a template: **File** → **Export** → **Power BI template (.pbit)**. Whoever opens it is asked for `SheetUrl`.

## B. Manual route (if the .pbip won't open)
1. **Get data** → **Google Sheets** → paste the URL → sign in, then **Transform data**.
2. **Manage parameters** → **New**: `SheetUrl`, of type Text, with the sheet URL as its value.
3. **New source** → **Blank query** → **Advanced editor**. Paste `manual/SheetTabs.pq` and name the query `SheetTabs`. Right-click it and untick **Enable load**.
4. Add two more blank queries: `Requests` from `manual/Requests.pq` and `Holidays` from `manual/Holidays.pq`. **Close & Apply**.
5. **Modeling** → **New table**: paste `manual/Calendar.dax`. Relate `Requests[call_date]` → `Calendar[Date]` (many-to-one).
6. **New column** on `Requests` for each block in `manual/columns.dax`, then **New measure** for each block in `manual/measures.dax`, with the format noted. Then build pages like the ones above, and continue from A.4.

## C. Publish and refresh (Power BI service)
1. **Publish** to the ISD workspace. This needs a Pro or Premium Per User license, or a Premium capacity.
2. In the workspace, open the semantic model's **Settings**:
   - **Data source credentials:** Google Sheets → **Edit credentials** → OAuth2 → sign in with the Google account that can read the sheet.
   - **Scheduled refresh:** daily, after the pipeline. For example, 8:30 am if the pipeline runs at 7:45.
3. Share the report or app with ISD staff. To limit each division manager to their own division, add row-level security on `Requests[division]` before publishing.

**Check scheduled refresh in the first week.** Google Sheets is a supported Power BI data source and needs no gateway, but a scheduled refresh over several days hasn't been confirmed for this project yet. After setup, click **Refresh now** once, then check the semantic model's **Refresh history** each morning for the first few days. If a refresh fails, the error is usually the Google credential: set it again under **Data source credentials**. Until it's fixed, the report keeps showing the last good data.

## How the measures match the pipeline
| Measure | Definition | Pipeline equivalent |
|---|---|---|
| On-time % | (on_time + on_time_contacted) / judged | `on_time_pct` in `on_time_summary` |
| Judged | status in on_time, on_time_contacted, late, open_overdue | `denominator` |
| Open-overdue backlog | status = open_overdue | `open_overdue_backlog` |
| Low n | judged < 10 | `low_n` |
| Font mismatches | font_mismatch = true | `font_mismatches` |
| History on-time % | hist_on_time / (hist_on_time + hist_late) | `history_on_time_pct` |

**History rows** (`record_source = history_sheet`) come from the City's history sheets and are judged by ISD's own red font, not by the pipeline's rule. They never count in `On-time %`. For a trend over time, plot `On-time %` and `History on-time %` as two series (they cover different periods: history before 10/09/2026, the rule after).

**No private data** is in the sheet or the model: contact details and notes are removed by the pipeline.

Statuses, due dates and business days are calculated by the pipeline, not in Power BI. Power BI only counts and filters them, so a rule change (for example a new holiday or a different deadline) is made once in the pipeline config and then picked up by Power BI on its next refresh, after `cli reclassify`.
