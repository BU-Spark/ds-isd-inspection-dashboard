
<h1 align="center">
  <br>
  <a href="https://www.bu.edu/spark/" target="_blank"><img src="https://www.bu.edu/spark/files/2023/08/logo.png" alt="BUSpark" width="200"></a>
  <br>
  ISD Permit Inspection Dashboard
  <br>
</h1>

<h4 align="center">An automated pipeline and Power BI dashboard that tracks how quickly the City of Boston's Inspectional Services Department responds to permit inspection requests.</h4>

<p align="center">
  <a href="#key-features">Key Features</a> •
  <a href="#how-to-use">How To Use</a> •
  <a href="#project-description">Project Description</a> •
  <a href="#data-locations">Data Locations</a> •
  <a href="#handoff-notes">Handoff Notes</a> •
  <a href="#team">Team</a>
</p>

## Key Features

Every weekday morning, Power BI emails ISD three Excel reports of outstanding permit inspection requests (Building, Electric, Plumbing/Gas). Staff used to download, clean and analyze them by hand. This project does it automatically:

1. **Ingestion and storage:** reads the report emails, parses the Excel files (including the red Call Date font), and stores the raw files and standardized daily snapshots in Google Drive.
2. **Duplicate detection:** the same request appears on many daily reports. They are collapsed into one row per request, with a persistent ID (`ISD-000123`).
3. **Late logic:** decides whether each request was handled on time under ISD's rule (closed within 2 business days of the call, or a contact note by then; City holidays excluded), and computes the KPIs.
4. **Dashboard:** publishes one Google Sheet that a ready-made Power BI report reads, refreshed daily.

The code is organized as follows (more detail in [docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md)):

* [isd_pipeline/](isd_pipeline) - the pipeline (Python 3.11)
  - `ingestion/` reads Gmail or Outlook and parses the reports; `dedupe/` assigns the persistent IDs; `late_logic/` applies the on-time rule and computes the KPIs; `dashboard/` writes the exports and the Power BI Google Sheet
  - `cli.py` holds every command: `init`, `doctor`, `run`, `backfill`, `reclassify`, `import-history`, `schedule`, `powerbi-project`, `powerbi-check`
  - `config/` holds the business rules: holidays, the SLA, note placeholders, report layout and email rules
  - `privacy.py` keeps contact names, phone numbers, emails and free-text notes out of every export
* [powerbi/](powerbi) - the Power BI projects (`.pbip`): the ISD report, and a presentation version with a Methodology page
* [deployments/](deployments) - one settings file per installation (`example.yaml` is the template). No secrets go here
* [deploy/cloudrun/](deploy/cloudrun) and [Dockerfile](Dockerfile) - optional hosting on Google Cloud Run
* [demo/](demo) - synthetic data and a Streamlit demo app that run without any accounts (mock mode)
* [tests/](tests) - 117 automated tests (`pytest`)
* [docs/](docs) - the setup and handoff guides (see below)

## How To Use

To clone and run this application, you'll need <a href="https://git-scm.com" target="_blank">Git</a> and Python 3.11.
From your command line:

```bash
# Clone this repository
$ git clone https://github.com/BU-Spark/ds-isd-inspection-dashboard.git
$ cd ds-isd-inspection-dashboard
$ git checkout dev          # until the project is merged into main

# Install and check it works with synthetic data (no accounts needed)
$ python3.11 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
$ pip install -r requirements.txt
$ pytest
$ python demo/generate_synthetic.py --deliver-all
$ python -m isd_pipeline.cli backfill --mock --start 2026-10-05 --end 2026-10-20
$ streamlit run demo/app.py
```

To connect real accounts, follow one of the guides:

| Guide | For |
|---|---|
| [docs/WINDOWS_SETUP.md](docs/WINDOWS_SETUP.md) | setting up everything on Windows from scratch, click by click (start here) |
| [docs/PRODUCTION_SETUP.md](docs/PRODUCTION_SETUP.md) | the ISD / City admin: accounts, sign-in, Drive, Power BI, alerts, scheduling, Cloud Run |
| [docs/POWERBI_SETUP.md](docs/POWERBI_SETUP.md) | opening, publishing and refreshing the Power BI report |
| [docs/RUNBOOK.md](docs/RUNBOOK.md) | day-to-day running: alerts, missed days, holidays, rule changes |
| [docs/SECURITY.md](docs/SECURITY.md) | City IT: permissions, where data goes, secrets |
| [docs/SCHEMA.md](docs/SCHEMA.md) | every column of every table (the data dictionary) |

Sign-in files (`secrets/credentials.json`, `secrets/token.json`) and deployment files are gitignored. Never commit them.

To contribute, create a new branch from dev and add your changes on it.

You will want to look into <a href="https://git-scm.com/docs/git-branch" target="_blank">git branch</a> and <a href="https://git-scm.com/docs/git-checkout" target="_blank">git checkout</a>

```bash
# Create and checkout a new branch from dev
$ git checkout -b your-branch dev
```

Open a Pull Request to dev. Add your PM and TPM as reviewers.

At the end of the semester during project wrap up open a final Pull Request to main from dev branch.

## Project Description

The City of Boston's **Inspectional Services Department (ISD)** wants to know how quickly permit inspection requests are handled. Its target is to close a request within 2 business days of the call, or at least to record a contact note by then. The information arrives only as three daily Excel reports of *outstanding* requests, one per division, with late requests marked in red. Measuring timeliness therefore meant comparing many days of reports by hand.

This project, a Boston University DS539 capstone with BU Spark!:

* Automates the daily intake: reads the emailed reports, keeps every day's snapshot, and tracks each request across reports with a persistent ID, so a request that disappears from the reports is known to have closed.
* Applies ISD's on-time rule consistently (business days, City holidays and inspector notes), flags data-quality problems instead of guessing, and compares the result with the red font on the reports.
* Imports the City's history sheets (from 09/2024) as a separate series judged by ISD's own late flag.
* Delivers a Power BI dashboard (overview, weekly performance, inspectors, backlog and data quality, long-term trend) that refreshes every morning, without exposing contact details.
* Can be set up and run by ISD on its own accounts, through documented setup guides and a configuration file per installation.

## Data Locations

The real report data is **not** stored in this repository. It contains contact names, phone numbers and notes, and stays in the City's own accounts. See <a href="dataset-documentation">Dataset Documentation</a> ([DATASETDOC-fa26.md](dataset-documentation/DATASETDOC-fa26.md)).

* Daily Power BI report emails: the ISD mailbox that receives them (Gmail or Outlook)
  - Three Excel attachments every weekday: Building, Electric and Plumbing/Gas outstanding requests
* City Google Drive: the `Permit Inspection Automation` folder the pipeline creates
  - `raw_reports/`, `historical_snapshots/` and `processed_data/` (private; they contain contact details), plus `dashboard_exports/` and the Google Sheet **ISD Permit Inspection - Power BI** (shareable; no contact details)
* City history sheets: four per-department Google Sheets of past daily reports (calls from 09/2024), shared by ISD
  - Imported with `cli import-history`; the files themselves are kept outside the project
* Synthetic data: [demo/generate_synthetic.py](demo/generate_synthetic.py)
  - Made-up reports for testing and demos; no real people or requests

## Handoff Notes

**Status:** the project is complete and has been handed off to ISD, which runs it on its own accounts. The repo holds the pipeline ([isd_pipeline/](isd_pipeline)), the Power BI report ([powerbi/](powerbi)), setup and operations guides ([docs/](docs)), a synthetic-data demo ([demo/](demo)) and 117 tests. The dashboard is not publicly hosted: it is published in ISD's Power BI workspace, so ask ISD for access.

**Keeping it running:**
- Add each year's City holidays to [isd_pipeline/config/holidays.csv](isd_pipeline/config/holidays.csv) before January 1, then run `python -m isd_pipeline.cli reclassify`. Without them, runs stop on January 1.
- Publishing and scheduled refresh in Power BI need a Pro (or Premium Per User) license. Check the refresh history for the first week (see [docs/POWERBI_SETUP.md](docs/POWERBI_SETUP.md)).

**Where to start:** run the synthetic demo under [How To Use](#how-to-use) (no accounts needed), then follow [docs/WINDOWS_SETUP.md](docs/WINDOWS_SETUP.md). [docs/HANDOFF.md](docs/HANDOFF.md) covers the Power BI data and running your own copy; [docs/RUNBOOK.md](docs/RUNBOOK.md) covers day-to-day operations.

## Team

Ivan Wiandt, Zhao Xiaomeng, Audrey Lee and Kasvi Khanijow (Boston University DS539, Fall 2026), with BU Spark! and the City of Boston Inspectional Services Department.
