# Handoff: building the Power BI dashboard on the pipeline's data

For the teammate taking over the Power BI dashboard. The pipeline (this repo) produces the data; you build the report. You don't need to run any Python to build the report. If you want to run the pipeline yourself, see [Run your own copy](#run-your-own-copy-of-the-pipeline) at the end.

## What you get
One **Google Sheet** that the pipeline updates in place after every run. Its link never changes. (The same tables also exist as CSVs in the Drive folder `dashboard_exports/`.)

| Tab | What it is | Use it for |
|---|---|---|
| `requests_classified` | one row per inspection request, with its status, due date and lateness | almost everything: your main table |
| `on_time_summary` | one row of headline numbers | checking your cards |
| `on_time_by_division`, `_by_inspector`, `_by_call_month`, `_by_call_week`, `_by_insp_type`, `_by_ward`, `_by_inspector_month` | the same rates pre-grouped | checking your visuals, or using directly |
| `backlog` | open-overdue requests per division and inspector | the follow-up list |
| `font_mismatches`, `font_mismatch_summary` | where Power BI's red font disagrees with the rule | optional (the presentation covers this) |
| `data_quality`, `review_queue` | rows the pipeline flagged | a data-quality page, if wanted |
| `holidays`, `sla` | City closure days, business days allowed per inspection type | the calendar table |
| `meta` | when the sheet was refreshed, and each division's "data as of" date | a "last updated" card |

The column definitions are in [SCHEMA.md](SCHEMA.md) (section 3c is `requests_classified`).

## The one rule: the pipeline decides, Power BI counts
Statuses, due dates and business days late are calculated by the pipeline, with the City's holidays and the 2-business-day deadline. **Don't recalculate them in DAX.** Filter and count `status` instead. If you need something the sheet doesn't have, ask for a new column (see the end of this guide). That way the dashboard, the pipeline and the client's numbers always agree.

### Statuses (`requests_classified[status]`)
| status | meaning | counts in On-time %? |
|---|---|---|
| `on_time` | closed by its due date | yes, on time |
| `on_time_contacted` | the inspector left a note by the due date | yes, on time |
| `late` | closed after its due date | yes, late |
| `open_overdue` | still open and past due: the **backlog** | yes, late |
| `open_not_due` | still open, not due yet | no |
| `unknown_close` | closed during missing reports, can't tell when | no |
| `invalid` | no call date | no |
| `hist_on_time`, `hist_late`, `hist_unknown` | history requests (below) | **no**: they have their own rate |

**On-time % = (on_time + on_time_contacted) / (on_time + on_time_contacted + late + open_overdue).**

### Two kinds of rows: `record_source`
- `email_reports`: from the daily emailed reports, from 10/09/2026 on. Judged by the rule above.
- `history_sheet`: from the City's history sheets, before 10/09/2026 (Building from 09/2024, Electric from 05/2026, Plumbing/Gas from 04/2026). These are judged by **ISD's own red font**, because the history doesn't say when a request was closed. **History on-time % = hist_on_time / (hist_on_time + hist_late).**

Show them as **two separate series** (for example two lines on a monthly trend), never added together into one number: they're measured differently. Expect a jump at the changeover. The red font and the rule disagree on about 1 in 7 requests, mostly because the red font ignores weekends and holidays.

## The ready-made reports
`powerbi/` has two generated reports on one shared model, both connected to the sheet:
- **`ISD Permit Inspection.pbip`**, for ISD: Overview, Weekly performance, Inspectors, Inspector detail, Backlog and data quality, Long-term trend.
- **`ISD Permit Inspection - Presentation.pbip`**: the same pages, with *Methodology & validation* (red font vs the rule) first.

They replace the typed-in prototype: every number comes from the sheet and updates on refresh. You're free to restyle them or start fresh: [POWERBI_SETUP.md](POWERBI_SETUP.md) explains both routes. Lasting changes belong in `isd_pipeline/powerbi_report.py`, because `cli powerbi-project` regenerates the folder.

## Pre-built measures
The measures: Request count, Judged, On time, On-time %, Low n, Late, Open-overdue backlog, Median business days late (backlog), Open not due, Unknown (report gap), Font mismatches, Review queue, Data as of, Requests from email reports, History requests, History judged, History on time, History on-time %, On-time % (10+ judged), Sample, Median business days late (late), Red-font on-time %, Rule vs red font (pts), Data-quality flags, Data as of label.

**Low n:** with fewer than 10 judged requests, a rate is noise (one inspector with 3 requests at 33%). Grey those out or hide them, rather than ranking on them.

## Checking your numbers
Whoever runs the pipeline can print what the cards should show:
```bash
python -m isd_pipeline.cli powerbi-check
```
The `on_time_summary` and `on_time_by_*` tabs hold the same numbers. If a visual disagrees with them, the visual's filter or measure is off.

## Privacy (required by the client)
Contact names, phone numbers, emails and the notes columns **are not in the sheet**, and must not be added to the dashboard or anything handed off from it. The pipeline removes them and scrubs every table for phone numbers and emails. Inspector names, addresses and permit numbers are included. If the dashboard will be shared beyond ISD, ask the client whether inspector-level results may be shown.

You get **read-only access to the Power BI sheet** (or the `dashboard_exports/` folder), not the whole Drive folder: the rest holds the raw reports with contact details.

## Known caveats to show or footnote
- **Data as of:** each division has its own latest report date (`meta` tab, `as_of` column). If a division's email didn't arrive, its numbers stop at the previous day.
- **"(no inspector assigned)"** in the by-inspector tables: requests Power BI listed without an inspector.
- **History volumes:** the 2024–25 Building sheet has about one row per request, the 2.0 sheets about one row per day on the report, so monthly request counts before and after 10/2025 aren't directly comparable. Building has almost no history for 10–11/2025.
- **unknown_close:** requests that closed during missing reports. They disappear once the missing days are back-filled.

## Asking for changes
New columns, tables or groupings are added in the pipeline (usually `isd_pipeline/late_logic/aggregate.py` or `dashboard/exports.py`), then appear in the sheet on the next run or after `cli reclassify`. Ask the pipeline owner, or open a GitHub issue with what you need and why. Please don't rename the sheet's tabs or columns by hand: the next run puts them back, and your report would break.

## Run your own copy of the pipeline
You receive the Power BI report emails too, so you can run a complete copy on your own accounts. Nothing from anyone else's setup is needed (and nobody else's sign-in files should be shared). Allow about an hour.

On Windows, [WINDOWS_SETUP.md](WINDOWS_SETUP.md) has every step click by click, with PowerShell commands. The steps below are the short version (macOS commands).

**1. Get the code** (Python 3.11):
```bash
git clone https://github.com/BU-Spark/ds-isd-inspection-dashboard.git && cd ds-isd-inspection-dashboard
git checkout dev                         # until the project is merged into main
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

**2. Create your own Google sign-in** ([LIVE_SETUP.md](LIVE_SETUP.md) steps 3–7, about 15 minutes):
1. Create a Google Cloud project.
2. Enable the **Gmail API**, **Google Drive API** and **Google Sheets API**.
3. Set up the OAuth consent screen and add yourself as a test user.
4. Create a **Desktop app** OAuth client and save its file as `secrets/credentials.json`.

Use your own project: a `credentials.json` is a secret and isn't shared between people.

**3. Write your settings and sign in:**
```bash
python -m isd_pipeline.cli init --deployment mine   # mode live, mailbox gmail, sheet: y, alerts: none
export ISD_DEPLOYMENT=mine                           # or add --deployment mine to every command
python -m isd_pipeline.auth                          # sign in with the Gmail that receives the reports
python -m isd_pipeline.cli doctor                    # every line should PASS (WARNs explain themselves)
```
For the sender address, copy the `From:` line from one of your report emails (⋮ → **Show original**). Don't guess it.

**4. Load the emailed reports** you already have:
```bash
python -m isd_pipeline.cli backfill --start 2026-10-09 --end 2026-11-19   # use today's date as --end
```
Your first report date becomes the cutover: from then on the emailed reports are the source, and the history covers everything before.

**5. Import the history.** Ask your ISD contact to share the four per-department history sheets with you (they contain contact details, so they aren't forwarded between people). Download each as .xlsx to a folder **outside** the project, then:
```bash
# replace the paths with where you saved the 4 files (quotes needed: the names have spaces)
python -m isd_pipeline.cli import-history ~/history/"Building Inspection Requests - 2024-2025 Data.xlsx" ~/history/"Inspection Request Data 2025-2026 (Building) 2.0.xlsx" ~/history/"Inspection Request Data 2025-2026 (Electric) 2.0.xlsx" ~/history/"Inspection Request Data 2025-2026 (Gas_Plumbing) 2.0.xlsx"
# dry run: read the report in local_reports/, then run the same command again with --apply at the end
```
Use the per-department files (Building 2024-2025, Building 2.0, Electric 2.0, Gas_Plumbing 2.0). The "all departments" and "Big File" copies are refused because they don't say which division a row belongs to.

**6. Connect Power BI and schedule the runs:**
- `python -m isd_pipeline.cli reclassify` prints your sheet's link. Paste it into Power BI's `SheetUrl` parameter.
- `python -m isd_pipeline.cli schedule` prints the line that runs the pipeline every weekday at 7:45 (your computer has to be on).

**Good to know:**
- **One operator, one sheet.** Two copies running side by side make two sheets with different request ID numbers (IDs are given out in the order requests are processed). The dashboard should read from exactly one of them. Agree on who runs it, and switch the report to that sheet.
- **Sign-in expiry.** While the consent screen is in *Testing*, Google expires the sign-in about every 7 days. Run `python -m isd_pipeline.auth` again when a run says the login has expired.
- **What stays on your machine:** `secrets/`, `deployments/mine.yaml`, `local_reports/` and the downloaded history files. Git ignores all of them. Never commit them, and don't share your Drive folder: it holds the raw reports with contact details. Share only the Power BI sheet.
- **To try a change without touching real data**, use mock mode with the synthetic data. It never connects to Gmail or Drive:
  ```bash
  python demo/generate_synthetic.py --deliver-all
  python -m isd_pipeline.cli backfill --mock --start 2026-10-05 --end 2026-10-20
  ```
- [RUNBOOK.md](RUNBOOK.md) covers day-to-day running: missed days, holidays and alerts.
