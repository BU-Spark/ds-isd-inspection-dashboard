***Project Information***

* What is the project name?
  * ISD Permit Inspection Dashboard (ISD Permit Inspection Automation).
* What is the link to your project’s GitHub repository?
  * https://github.com/BU-Spark/ds-isd-inspection-dashboard
* What is the link to your project’s Google Drive folder? \*\**This should be a Spark\! Owned Google Drive folder \- please contact your PM if you do not have access\*\**
  * A Spark!-owned Google Drive folder. The link is not listed in this public repository; contact the Spark! PM for access.
* In your own words, what is this project about? What is the goal of this project?
  * The City of Boston's Inspectional Services Department (ISD) wants to measure how quickly permit inspection requests are handled. Its target is to close a request within 2 business days of the call, or at least to record a contact note by then. The only source is three daily Excel reports of *outstanding* requests (Building, Electric, Plumbing/Gas) that Power BI emails every weekday, with late rows marked in red. Staff analyzed them by hand.
  * The goal was to automate this: read the emails every morning, store every report, track each request across reports with a persistent ID, apply the on-time rule consistently (business days, City holidays, inspector notes), and publish the results to a Power BI dashboard that refreshes daily. ISD can set it up and run it on its own accounts, and contact details never reach the dashboard.
* Who is the client for the project?
  * City of Boston, Inspectional Services Department (ISD).
* Who are the client contacts for the project?
  * City of Boston ISD staff: the managers who receive the daily Power BI reports. Names are not listed in this public repository.
* What class was this project part of?
  * Boston University DS539 (capstone), Fall 2026, with BU Spark!.

***Dataset Information***

* What data sets did you use in your project? Please provide a link to the data sets, this could be a link to a folder in your GitHub Repo, Spark\! owned Google Drive Folder for this project, or a path on the SCC, etc.
  * **Daily Power BI report emails** (the main source): three Excel attachments every weekday, one per division, listing the outstanding permit inspection requests. They are read from the ISD mailbox that receives them. Emailed reports are used from 10/09/2026 (the *cutover*).
  * **City history sheets**: four per-department Google Sheets of past daily reports, pasted one under another, with a "FullFilled Late" column: `Building Inspection Requests - 2024-2025 Data`, `Inspection Request Data 2025-2026 (Building) 2.0`, `(Electric) 2.0` and `(Gas_Plumbing) 2.0`. Shared by ISD.
  * **Derived datasets** written by the pipeline to the City's Google Drive folder `Permit Inspection Automation`: daily snapshots, current requests, classified requests, KPI tables, and the Google Sheet **ISD Permit Inspection - Power BI** that the dashboard reads.
  * **Synthetic data** for testing and demos: [demo/generate_synthetic.py](../demo/generate_synthetic.py) (made-up names, addresses and 555 phone numbers).
  * The real data is not in the GitHub repository or the Spark! folder, because it contains contact details. It stays in the City's own mailbox and Drive. Access is through ISD.
* Please provide a link to any data dictionaries for the datasets in this project. If one does not exist, please create a data dictionary for the datasets used in this project. **(Example of data dictionary)**
  * [docs/SCHEMA.md](../docs/SCHEMA.md) describes every column of every table (snapshots, current requests, classified requests, history requests, KPI bundle, dashboard exports, logs). The code version is [isd_pipeline/schema.py](../isd_pipeline/schema.py). The source report columns are listed in [isd_pipeline/config/report_schema.yaml](../isd_pipeline/config/report_schema.yaml).
* What keywords or tags would you attach to the data set?
  * Domain(s) of Application: Other (data engineering / ETL, KPI reporting, record linkage and de-duplication, business-day SLA calculation, Anomaly Detection for data-quality flags).
  * Civic Tech, Housing, Building permits and inspections, Government operations, Service-level performance.

*The following questions pertain to the datasets you used in your project.*
*Motivation*

* For what purpose was the dataset created? Was there a specific task in mind? Was there a specific gap that needed to be filled? Please provide a description.
  * The daily reports were created by ISD (in Power BI) to tell division managers which inspection requests are still outstanding, with late ones in red. They are an operational to-do list, not a performance dataset: a request simply disappears from the report when it is closed, and nothing records when or how. The history sheets were kept by ISD staff by pasting the daily reports together.
  * The gap this project fills is a request-level history: one row per request with when it was first and last seen, whether it was closed or contacted on time, and the reasons for any disagreement with the red font. That allows on-time rates by division, week, inspector and type.

*Composition*

* What do the instances that comprise the dataset represent (e.g., documents, photos, people, countries)? Are there multiple types of instances (e.g., movies, users, and ratings; people and interactions between them; nodes and edges)? What is the format of the instances (e.g., image data, text data, tabular data, audio data, video data, time series, graph data, geospatial data, multimodal (please specify), etc.)? Please provide a description.
  * Tabular data. In the source reports, one row is one outstanding permit inspection request *on one day's report*, so the same request appears on many reports. The pipeline turns these into one row per **request** (identified by call date and time, permit number, address, inspection type and division). The reports also carry formatting the pipeline reads: the red font of the Call Date cell, and inspector names given as merged cells or group headers.
* How many instances are there in total (of each type, if appropriate)?
  * Emailed reports (from 10/09/2026, as of the 11/27/2026 report): 4,575 judged requests (on time or late), plus 170 open and overdue and 153 open and not yet due. The total grows every weekday.
  * History sheets: 25,267 requests found in about 76,000 sheet rows. 22,265 are used: called before the cutover and not already in the emailed reports. By division: Building 14,894 found (from 09/2024), Electric 6,279 (from 12/2025), Plumbing/Gas 4,094 (from 04/2026).
* Does the dataset contain all possible instances or is it a sample (not necessarily random) of instances from a larger set? If the dataset is a sample, then what is the larger set? Is the sample representative of the larger set? If so, please describe how this representativeness was validated/verified. If it is not representative of the larger set, please describe why not (e.g., to cover a more diverse range of instances, because instances were withheld or unavailable).
  * It covers the requests that appear on the three reports, not every inspection ISD performs: a request that is called and resolved before the next morning's report never appears. Days with no report (holidays, missed emails) are gaps; requests that close during a gap are flagged and not judged.
  * History coverage is uneven: Building has almost nothing for 10–11/2025, and the 2024–25 Building sheet has about one row per request while the 2.0 sheets have one row per day, so monthly volumes are not comparable across the two.
* What data does each instance consist of? “Raw” data (e.g., unprocessed text or images) or features? In either case, please provide a description.
  * Source report fields: Inspector, Ward, Call Date (date and time), Ap # (permit number), Address, Insp Type, Contact Name, Contact Info, Request Notes, Inspector Notes, and in the history sheets "FullFilled Late". Plus the red font flag.
  * Derived fields: persistent request ID, first/last seen report date, number of reports, first meaningful-note date, due date (2 business days, City holidays excluded), status (`on_time`, `on_time_contacted`, `late`, `open_overdue`, `open_not_due`, `unknown_close`, `invalid`; history: `hist_on_time`, `hist_late`, `hist_unknown`), business days late/open, font-mismatch reason and data-quality flags. See [docs/SCHEMA.md](../docs/SCHEMA.md).
* Is there any information missing from individual instances? If so, please provide a description, explaining why this information is missing (e.g., because it was unavailable). This does not include intentionally removed information, but might include redacted text.
  * The close date is never in the data: a request is assumed closed on the last report it appeared on. If reports are missing after that day, the close date is unknown and the request is marked `unknown_close` and not judged.
  * Inspector is sometimes blank (it is filled down only from merged cells or a group header, never guessed). Ward and notes are often blank. The history sheets have no report date per row, and some rows carry only the call date (no time). The "FullFilled Late" flag is blank on a few history rows (24 used requests).
* Are there recommended data splits (e.g., training, development/validation, testing)? If so, please provide a description of these splits, explaining the rationale behind them
  * No. There is no model training. The one split that matters is by source: emailed-report requests (judged by the late rule) and history requests (judged by ISD's own late flag) must be reported as separate series, never as one rate.
* Are there any errors, sources of noise, or redundancies in the dataset? If so, please provide a description.
  * Redundancy by design: each request repeats on every daily report until it closes. This is collapsed by the de-duplication step.
  * The history sheets repeat the same table side by side in some files (only the first copy is used), contain date-only duplicates of timed requests (807 merged), and a few rows dated in the future (typing errors, dropped and counted).
  * The red font and the late rule disagree on some requests, for example when an inspector note counts as a timely contact or when holidays move the due date; each disagreement gets a reason code.
  * Rows missing a key field, or conflicting with another request (same permit, type and call time but a different address), are flagged for review and never merged automatically.
* Is the dataset self-contained, or does it link to or otherwise rely on external resources (e.g., websites, tweets, other datasets)? If it links to or relies on external resources,
  * Are there guarantees that they will exist, and remain constant, over time;
  * Are there official archival versions of the complete dataset (i.e., including the external resources as they existed at the time the dataset was created)?
  * Are there any restrictions (e.g., licenses, fees) associated with any of the external resources that might apply to a dataset consumer? Please provide descriptions of all external resources and any restrictions associated with them, as well as links or other access points as appropriate.
  * It relies on ISD's Power BI report subscription (the daily emails) and on the City's Google account (mailbox, Drive and Sheets). There is no guarantee the report layout will stay the same; column names are matched through aliases in `report_schema.yaml`, and a layout change is caught by the pipeline's checks. The pipeline keeps every raw report and every daily snapshot in Drive, so the data can be rebuilt from scratch. The City holiday calendar is kept in [isd_pipeline/config/holidays.csv](../isd_pipeline/config/holidays.csv) and must be extended each year. Using the Google and Microsoft services requires the City's own accounts; publishing and scheduled refresh in Power BI need a Power BI Pro (or Premium Per User) license.
* Does the dataset contain data that might be considered confidential (e.g., data that is protected by legal privilege or by doctor-patient confidentiality, data that includes the content of individuals’ non-public communications)? If so, please provide a description.
  * Yes. Contact names, phone numbers and email addresses of applicants, and free-text request and inspector notes (which often contain contact details), are personal information. By client decision (11/06/2026) they are dropped from every export, the Power BI Google Sheet and the Power BI model, and every export is scrubbed for phone and email patterns. They remain only in the City's own Drive folder (raw reports, snapshots, current requests) for audit.
* Does the dataset contain data that, if viewed directly, might be offensive, insulting, threatening, or might otherwise cause anxiety? If so, please describe why.
  * No offensive content. The per-inspector on-time rates could be sensitive for the staff concerned, so the dashboard should stay within ISD unless ISD agrees otherwise.
* Is it possible to identify individuals (i.e., one or more natural persons), either directly or indirectly (i.e., in combination with other data) from the dataset? If so, please describe how.
  * Yes. The raw data names applicants and gives their contact details, and permit numbers with addresses can be linked to public permit records. The exported data (and the dashboard) contains no contact details or notes, but it does name inspectors (City employees) and shows property addresses and permit numbers.
* Dataset Snapshot, if there are multiple datasets please include multiple tables for each dataset.

**Emailed daily reports** (one row per request after de-duplication; as of the 11/27/2026 report)

| Size of dataset | Grows each weekday; a few MB of Excel per month |
| :---- | :---- |
| Number of instances | 4,575 judged requests, plus 170 open and overdue and 153 open and not due (requests not judged for data reasons are counted separately) |
| Number of fields  | up to 12 source columns; 22 per snapshot row, 46 per classified request |
| Labeled classes | 7 statuses: on_time, on_time_contacted, late, open_overdue, open_not_due, unknown_close, invalid |
| Number of labels  | 1 derived label per request (status, and is_late), plus the source red font flag |

**City history sheets** (one row per request)

| Size of dataset | 4 Excel files, about 76,000 rows |
| :---- | :---- |
| Number of instances | 25,267 requests found, 22,265 used |
| Number of fields  | up to 12 source columns; 17 per history request |
| Labeled classes | 3: hist_on_time, hist_late, hist_unknown |
| Number of labels  | 1 per request (ISD's "FullFilled Late" flag, which matches the red font on >99.9% of rows) |

*Collection Process*

* What mechanisms or procedures were used to collect the data (e.g., API, artificially generated, crowdsourced \- paid, crowdsourced \- volunteer, scraped or crawled, survey, forms, or polls, taken from other existing datasets, provided by the client, etc)? How were these mechanisms or procedures validated?
  * Provided by the client. The daily reports are read from the mailbox through the Gmail API (read-only scope) or Microsoft Graph, matched by exact sender address and subject line, and stored through the Google Drive API (access only to files the app creates). The history sheets were shared by ISD as Google Sheets and downloaded as Excel.
  * Validation: 117 automated tests; a `doctor` command that checks the whole setup end to end; per-run checks (expected three reports, row-count drops, unparseable rows, missing key fields) logged in Drive and optionally sent as alerts; a comparison of the late rule against the red font for every request; a `powerbi-check` command that compares the dashboard's numbers with the pipeline's.
* If the dataset is a sample from a larger set, what was the sampling strategy (e.g., deterministic, probabilistic with specific sampling probabilities)?
  * Not sampled. Every request on every report is used.
* Over what timeframe was the data collected? Does this timeframe match the creation timeframe of the data associated with the instances (e.g., recent crawl of old news articles)? If not, please describe the timeframe in which the data associated with the instances was created.
  * Emailed reports: from 10/09/2026, collected daily as they arrive (and backfilled from the mailbox for earlier days). History sheets: calls from 09/04/2024 (Building), 12/19/2025 (Electric) and 04/09/2026 (Plumbing/Gas) to the cutover. The report data is created by ISD's systems at the time of each call and report, so collection matches creation, except that the history sheets were compiled later by staff.

*Preprocessing/cleaning/labeling*

* Was any preprocessing/cleaning/labeling of the data done (e.g., discretization or bucketing, tokenization, part-of-speech tagging, SIFT feature extraction, removal of instances, processing of missing values)? If so, please provide a description. If not, you may skip the remaining questions in this section.
  * Yes. Header names are matched to canonical columns, subtotal rows removed, inspector names filled down only from merged cells or group headers, call dates parsed to full timestamps, permit numbers and wards kept as text, and the red font read from the Call Date cell. Rows with problems are kept, flagged and logged, never silently dropped (except future-dated history rows, which are counted).
  * Labeling: each request gets a status from the late rule (due date = 2 business days after the call, City holidays excluded; on time if last seen on or before the due date, or if a meaningful inspector note appeared by then). History requests take ISD's own late flag.
* Were any transformations applied to the data (e.g., cleaning mismatched values, cleaning missing values, converting data types, data aggregation, dimensionality reduction, joining input sources, redaction or anonymization, etc.)? If so, please provide a description.
  * De-duplication across daily reports into one row per request with a persistent ID; aggregation into KPI tables (by division, week, month, inspection type, inspector, ward); joining the history sheets with the emailed reports (emails win where both have a request); and redaction: contact fields and notes are removed from every export and exports are scrubbed for phone and email patterns.
* Was the “raw” data saved in addition to the preprocessed/cleaned/labeled data (e.g., to support unanticipated future uses)? If so, please provide a link or other access point to the “raw” data, this could be a link to a folder in your GitHub Repo, Spark\! owned Google Drive Folder for this project, or a path on the SCC, etc.
  * Yes. Every original Excel attachment is kept in `raw_reports/` and every daily snapshot in `historical_snapshots/`, in the City's Google Drive folder `Permit Inspection Automation`. Access is through ISD, because these files contain contact details.
* Is the code that was used to preprocess/clean the data available? If so, please provide a link to it (e.g., EDA notebook/EDA script in the GitHub repository).
  * Yes: [isd_pipeline/](../isd_pipeline) (parsing in `ingestion/`, de-duplication in `dedupe/`, the late rule and KPIs in `late_logic/`, history import in `history.py`, redaction in `privacy.py`). The red font vs late rule comparison is `cli red-font-report`.

*Uses*

* What tasks has the dataset been used for so far? Please provide a description.
  * Measuring on-time performance of permit inspection requests by division, week, inspection type and inspector; tracking the open backlog; comparing the late rule with ISD's red font; and powering the ISD Power BI dashboard.
* What (other) tasks could the dataset be used for?
  * Workload and staffing planning (requests per inspector and ward), forecasting request volumes, finding inspection types or areas that are often late, and checking the effect of process changes over time.
* Is there anything about the composition of the dataset or the way it was collected and preprocessed/cleaned/labeled that might impact future uses?
  * Close dates are inferred from the last report a request appeared on, so missing report days create uncertainty (handled as `unknown_close`). History and emailed-report requests are judged differently and should not be combined into one rate. History coverage differs by division and period. The rule (2 business days, the holiday list, what counts as a meaningful note) is configurable; changing it changes past results when the data is reclassified.
* Are there tasks for which the dataset should not be used? If so, please provide a description.
  * It should not be used to evaluate individual inspectors without context (workload, request type and data gaps all affect the rates), or to contact applicants. The contact details must not be used outside ISD's own work.

*Distribution*

* Based on discussions with the client, what access type should this dataset be given (eg., Internal (Restricted), External Open Access, Other)?
  * Internal (Restricted). The raw data stays in the City's accounts. Only the Google Sheet for Power BI and the Power BI report (no contact details) may be shared, and only within ISD unless ISD agrees otherwise.

*Maintenance*

* If others want to extend/augment/build on/contribute to the dataset, is there a mechanism for them to do so? If so, please provide a description.
  * The pipeline adds every new daily report automatically. Code changes go through a branch from `dev` and a Pull Request. Rule changes are made in `isd_pipeline/config/` (holidays, SLA, note placeholders) and applied to all past data with `cli reclassify`; see [docs/RUNBOOK.md](../docs/RUNBOOK.md). The holiday calendar must be extended each year.

*Other*

* Is there any other additional information that you would like to provide that has not already been covered in other sections?
  * Setup guides for ISD are in [docs/](../docs), starting with [docs/WINDOWS_SETUP.md](../docs/WINDOWS_SETUP.md). The pipeline needs only read-only access to the mailbox and access to the Drive files it creates. Sign-in files and deployment settings are never committed to the repository.
