# Runbook

For the person who keeps the pipeline running. Every command takes `--deployment NAME` (your deployment's name), or uses the `ISD_DEPLOYMENT` environment variable. Commands are the same on Windows (PowerShell) and macOS. Run them from the project folder with its environment active (`.venv\Scripts\Activate.ps1` on Windows, `source .venv/bin/activate` on macOS).

## Every morning (automatic)
At 7:45 am (America/New_York) the pipeline reads the three Power BI emails, updates Drive, and updates the Power BI sheet. If anything goes wrong, the alert channel gets a message saying what happened and the command that fixes it. A day without an alert is a good day.

To check by hand:
```bash
python -m isd_pipeline.cli status --deployment isd     # latest run and headline numbers
python -m isd_pipeline.cli doctor --deployment isd     # full health check
```

## Alerts and what to do

| Alert says | What happened | Do this |
|---|---|---|
| `<Division>: MISSING` | That division's email didn't arrive (or not from the expected sender) | Check the mailbox. If it arrived late, re-run: `cli run --date YYYY-MM-DD`. If it never came, ask the Power BI report owner. Each missed day leaves some requests with an unknown result (status `unknown_close`) |
| `<Division>: INVALID` | The attachment couldn't be read (layout changed, wrong file) | Open the raw file in Drive `raw_reports/<division>/`. If the layout changed, update `config/report_schema.yaml` and re-run that date |
| `only N rows, down from M` | The report is much smaller than the day before | Check the Power BI subscription isn't filtered or cut off. If the drop is real, ignore it |
| `Power BI sheet not updated` | Data was saved, but publishing the sheet failed | Fix the cause (often the Sheets API isn't enabled, or a sign-in expired), then run `cli reclassify` |
| `setup problem` / `login has expired` | A sign-in expired or a permission was removed. With an External consent screen in Testing, Google expires the sign-in about every 7 days | Google: `python -m isd_pipeline.auth`. Outlook: `python -m isd_pipeline.outlook_auth`. Then `cli doctor` |
| *(no alert, the Sheet is a day old)* | The scheduled run didn't start: the computer was off or asleep, or (Windows) nobody was signed in | Check the scheduler (Windows: Task Scheduler → **ISD Permit Pipeline** → Last Run Result). Then backfill the missed day |

## Common jobs
- **Fill missed days** (after an outage or a holiday weekend). Already-processed days are skipped automatically, so it's safe to re-run a range:
  ```bash
  python -m isd_pipeline.cli backfill --start 2026-11-02 --end 2026-11-06 --deployment isd
  ```
  The Power BI sheet is updated once, after the last day, not after every day (much faster for long ranges). If a backfill stops partway, everything it finished is saved: run `cli reclassify` to update the sheet, or re-run the backfill. `--publish-every-day` restores the old behavior.
- **Add next year's holidays** (before January). Add rows to `isd_pipeline/config/holidays.csv`. `doctor` warns from October onward if next year is missing, and runs stop on January 1 without it. Then run `cli reclassify`.
- **Change a deadline.** Edit `isd_pipeline/config/sla.csv` (business days per inspection type), then `cli reclassify`.
- **A subject line or sender changed.** Update `email_rules` in the deployment file. Check with `cli check-gmail --date 2026-11-19` (use today's date), which works for Outlook too and downloads nothing.
- **Re-publish the Power BI sheet** without reading email: `cli reclassify`.
- **Check Power BI's numbers:** `cli powerbi-check` prints what the report should show.
- **Import the City's history sheets** (download each department's sheet as .xlsx first; keep the files outside the project folder). List every file, in quotes because the names have spaces:
  ```bash
  python -m isd_pipeline.cli import-history "C:\ISD-history\Inspection Request Data 2025-2026 (Building) 2.0.xlsx" "C:\ISD-history\Inspection Request Data 2025-2026 (Electric) 2.0.xlsx" --deployment isd
  ```
  That's a dry run. Run the same command again with `--apply` at the end to store it and update the sheet. On macOS, use paths like `~/history/"Inspection Request Data 2025-2026 (Building) 2.0.xlsx"`.
  The dry run writes a counts-only report to `local_reports/`. Re-importing newer copies is safe: the newer file wins per request, and anything the emailed reports cover is ignored.
- **Red font vs the late rule** (for presentations): `cli red-font-report` writes `local_reports/red_font_vs_logic_<batch>/`.

## Where things are (Drive folder "Permit Inspection Automation")
| Folder | Contents |
|---|---|
| `raw_reports/<division>/` | every original Excel attachment, as received |
| `historical_snapshots/` | one CSV per report day and division |
| `processed_data/` | versioned datasets, one set per run (never overwritten) |
| `dashboard_exports/` | the CSVs and the Power BI Google Sheet, updated in place |
| `pipeline_logs/` | `run_history.csv`, `ingestion_log.csv`, `invalid_rows.csv`, `manifest.json` |

Folder "last modified" dates in Drive don't change when files inside them do. Sort a folder by **Last modified** to see the latest files.

## Going back to the demo version
The original demo version (before the production setup) is kept in the original project repository as the tag `demo-v1`; ask the project team for it if needed.
