# Set up the whole project on Windows, step by step

From a Windows computer with nothing installed, to an automatic daily run and a published Power BI dashboard. Every click and command is written out. Allow about 1.5 hours, plus the backfill.

You'll need:
- the **Gmail account that receives the three Power BI report emails**
- a **Power BI Pro** (or Premium Per User) license, to publish and schedule refresh
- for the history step, the four **City history sheets** shared with you

Commands go in **PowerShell**: Start menu → type `PowerShell` → **Windows PowerShell**. The terminal in VS Code (**Terminal → New Terminal**) is also PowerShell. Paste a command with right-click (PowerShell) or Ctrl+V (VS Code), then press Enter.

---

## 1. Install the tools

1. **Python 3.11**
   1. Go to <https://www.python.org/downloads/windows/>. Find **Python 3.11.9** and click **Download Windows installer (64-bit)**. 3.11.9 is the last 3.11 release with a Windows installer, and the project is tested on 3.11.
   2. Run the installer. On the first screen, **tick "Add python.exe to PATH"** at the bottom, then click **Install Now**.
2. **Git**
   1. Go to <https://git-scm.com/download/win>. Download **64-bit Git for Windows Setup**.
   2. Run it, accepting the defaults (click **Next** through every screen).
3. **Power BI Desktop**
   1. Open the **Microsoft Store**. Search for **Power BI Desktop** and click **Get** (or **Install**).
4. **VS Code** (optional, but easier to follow along)
   1. Install it from <https://code.visualstudio.com>.
   2. If the installer offers extra tools (for example GitHub Copilot), you can skip them. This project doesn't need them.
5. **Check:** close and reopen PowerShell, then run:
   ```powershell
   py -3.11 --version
   git --version
   ```
   You should see `Python 3.11.9` and a git version. If `py` isn't found, rerun the Python installer and choose **Modify** → tick **py launcher**.

**Set the clock to Eastern time.** The daily run uses Windows' local time. Go to **Settings → Time & language → Date & time → Time zone → (UTC-05:00) Eastern Time (US & Canada)**.

**Show file extensions.** You'll need to see them for the sign-in file. In File Explorer, click **View → Show → File name extensions**.

## 2. Get the code

Keep the project in a short path **outside** OneDrive. Windows often syncs Documents to OneDrive, and the project's `secrets` folder must not be uploaded anywhere.

```powershell
mkdir C:\Projects
cd C:\Projects
git clone https://github.com/BU-Spark/ds-isd-inspection-dashboard.git
cd ds-isd-inspection-dashboard
```
If Git asks you to sign in to GitHub, a browser window opens; sign in there. If the project isn't on `main` yet (it's merged there at the end of the semester), also run `git checkout dev`.

Create the project's own Python environment and install the packages (about 2 minutes):
```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
If PowerShell says **running scripts is disabled on this system**, run this once, answer `Y`, then run the `Activate.ps1` line again:
```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```
When the environment is active, the prompt starts with `(.venv)`. **Every new PowerShell window needs `cd C:\Projects\ds-isd-inspection-dashboard` and `.venv\Scripts\Activate.ps1` again.**

**In VS Code:** **File → Open Folder** → `C:\Projects\ds-isd-inspection-dashboard` → **Yes, I trust the authors**. Install the **Python** extension when VS Code offers it. Then press **Ctrl+Shift+P** → **Python: Select Interpreter** → choose the one in `.venv`. New terminals then activate it automatically.

## 3. Check it works, with no Google accounts (mock mode)

```powershell
python -m pytest -q
python demo/generate_synthetic.py --deliver-all
python -m isd_pipeline.cli backfill --mock --start 2026-10-05 --end 2026-10-20
python -m isd_pipeline.cli status --mock
```
- The tests should all pass.
- The backfill processes 12 days of **made-up** reports in a local fake inbox and fake Drive. It shows the pipeline working without touching any real account.
- To see the demo app: `streamlit run demo/app.py` (stop it with Ctrl+C).

## 4. Find the report emails' sender and subjects (Gmail)

1. In Gmail (in a browser), open one of the Power BI report emails.
2. Click **⋮** (More, at the top right of the message, next to the reply arrow) → **Show original**. A new tab opens.
3. Copy the address in the **From** row, exactly as shown. **Don't guess it.**
4. Note the three **Subject** lines, one per division. The defaults are `Permit Inspection Request - Building Summary`, `... - Electric Summary` and `... - Plumbing/Gas Summary`. If yours differ, write them down exactly.

**Recommended: a label, so the search is quicker and more precise.**
1. In Gmail's search bar, click the **Show search options** icon (the sliders, at the right end of the bar).
2. Fill in **From:** with the address from step 3, and **Subject:** with `Permit Inspection Request`.
3. Click **Create filter**. Tick **Apply the label** → **Choose label** → **New label** → name it `ISD-Reports` → **Create**.
4. Tick **Also apply filter to matching conversations**, then click **Create filter**.

## 5. Create the Google sign-in (Google Cloud)

Sign in at <https://console.cloud.google.com> with the **Gmail account that receives the reports**.

**5a. Create a project**
1. Click the project picker at the top left, next to the Google Cloud logo, then **New project**.
2. Name it `isd-permit-pipeline` and click **Create**.
3. When it's ready, choose it in the project picker.

**5b. Turn on the three APIs**
1. Click **☰** (top left) → **APIs & Services** → **Library**.
2. Search for **Gmail API**, open it and click **Enable**.
3. Go back to the Library and do the same for **Google Drive API** and **Google Sheets API**.

**5c. Set up the consent screen**
1. Click **☰** → **APIs & Services** → **OAuth consent screen**. This opens **Google Auth Platform**. Click **Get started**.
2. **App information:** App name `ISD Permit Pipeline`, user support email = your address → **Next**.
3. **Audience:** **External** → **Next**. A City Google Workspace account can choose **Internal**; sign-ins then don't expire every 7 days.
4. **Contact information:** your address → **Next** → tick the agreement → **Continue** → **Create**.
5. In the left menu, click **Audience** → under **Test users**, **+ Add users** → your address → **Save**. Not needed if you chose Internal.
6. In the left menu, click **Data access** → **Add or remove scopes**. In the filter box, find and tick each of these, and **nothing else**:
   - `https://www.googleapis.com/auth/gmail.readonly` (read email, nothing more)
   - `https://www.googleapis.com/auth/drive.file` (only files the app creates)

   Then click **Update** → **Save**.

**5d. Create the sign-in file**
1. In the left menu, click **Clients** → **+ Create client**.
2. Application type **Desktop app**, name `ISD pipeline` → **Create**.
3. In the dialog that appears, click **Download JSON**. Do it now: the console may not let you download the secret again later.
4. Move the file into the project and rename it. In PowerShell, from `C:\Projects\ds-isd-inspection-dashboard`:
   ```powershell
   Move-Item $HOME\Downloads\client_secret_*.json .\secrets\credentials.json
   ```
5. Check it's named exactly `credentials.json`, not `credentials.json.json`:
   ```powershell
   dir secrets
   ```

`credentials.json` is a secret. Git ignores the `secrets` folder. Never email it, upload it or show it on screen.

## 6. Write the settings and sign in

Create the deployment file, the settings for this installation:
```powershell
python -m isd_pipeline.cli init --deployment mine
```
Press Enter to accept a default shown in brackets.

| Question | Answer |
|---|---|
| Mode | `live` |
| Mailbox type | `gmail` |
| Exact sender address | the **From** address from step 4 |
| Gmail label | `ISD-Reports`, or blank to search the whole mailbox |
| Are the three subject lines different from the defaults | `n`, or `y` and type them if yours differ |
| Drive folder name the app creates | Enter (`Permit Inspection Automation`) |
| Create it inside a Drive folder ID | Enter (blank) |
| Google sign-in | Enter (`oauth_user`) |
| Publish a Google Sheet for Power BI | Enter (`y`) |
| Alerts channel | `none` for now (see the RUNBOOK to add Teams, Chat or Slack later) |
| Daily run time | Enter (`07:45`) |

This writes `deployments\mine.yaml`, which stays on this computer (git ignores it). Tell this PowerShell window which deployment to use. It lasts until you close the window:
```powershell
$env:ISD_DEPLOYMENT = "mine"
```
To set it permanently: `setx ISD_DEPLOYMENT mine`, then open a new window. Or add `--deployment mine` to every command.

Sign in to Google:
```powershell
python -m isd_pipeline.auth
```
1. A browser opens. Choose the Gmail account from step 5.
2. **"Google hasn't verified this app":** click **Continue**. It's your own app, in testing.
3. **Tick both permission boxes** (read email, and the files this app creates) → **Continue**.
4. The browser says the authentication is complete. PowerShell prints `✔ Authorized`. The sign-in is saved to `secrets\token.json` (also a secret).

Check everything:
```powershell
python -m isd_pipeline.cli doctor
```
Every line should be **PASS**. A **WARN** explains itself; for example, before about 7:00, or on a weekend, today's reports aren't in yet. Fix any **FAIL** using the message it prints. The first run of `doctor` also creates the `Permit Inspection Automation` folder in your Drive.

## 7. Load the report emails

See which emails it finds for one day, without downloading anything:
```powershell
python -m isd_pipeline.cli check-gmail --date 2026-11-13
```
Then load every report from the first one to today. Use your own first report date as `--start` and today's date as `--end`:
```powershell
python -m isd_pipeline.cli backfill --start 2026-10-09 --end 2026-11-19
```
- It runs one weekday at a time, oldest first, and prints one line per day. A month takes a few minutes.
- The Google Sheet is updated once, at the end.
- If you stop it (Ctrl+C), the finished days are saved. Run the same command again: done days are skipped.
- The first report date becomes the **cutover**: the emailed reports cover everything from that date on.

## 8. Import the history (optional)

1. Open each of the four per-department history sheets in Google Sheets, then **File → Download → Microsoft Excel (.xlsx)**:
   - `Building Inspection Requests - 2024-2025 Data`
   - `Inspection Request Data 2025-2026 (Building) 2.0`
   - `Inspection Request Data 2025-2026 (Electric) 2.0`
   - `Inspection Request Data 2025-2026 (Gas_Plumbing) 2.0`

   Don't use the "all departments" or "Big File" copies; they're refused.
2. Make a folder **outside** the project, for example `C:\ISD-history`, and move the four files there. They contain contact details, so never put them inside the project folder.
3. Dry run (stores nothing):
   ```powershell
   $h = "C:\ISD-history"
   python -m isd_pipeline.cli import-history "$h\Building Inspection Requests - 2024-2025 Data.xlsx" "$h\Inspection Request Data 2025-2026 (Building) 2.0.xlsx" "$h\Inspection Request Data 2025-2026 (Electric) 2.0.xlsx" "$h\Inspection Request Data 2025-2026 (Gas_Plumbing) 2.0.xlsx"
   ```
4. Read the report it wrote: `local_reports\history_import_...\README.md` (open it in VS Code). It has counts only.
5. If the counts look right, press the **Up arrow** to bring the command back, add ` --apply` at the end, and press Enter. This stores the history and updates the Sheet.

## 9. Connect Power BI

**9a. Get the Sheet's link**
```powershell
python -m isd_pipeline.cli reclassify
```
The last line prints the Google Sheet's URL. Copy it. It's also in Drive: `Permit Inspection Automation` → `dashboard_exports` → **ISD Permit Inspection - Power BI**.

**9b. Open the report in Power BI Desktop**
1. Copy the `powerbi` folder somewhere outside the project, for example `C:\Projects\ISD-PowerBI`. Changes you save then don't conflict with the project's own copy, which `cli powerbi-project` regenerates.
   ```powershell
   Copy-Item -Recurse .\powerbi C:\Projects\ISD-PowerBI
   ```
2. In File Explorer, open `C:\Projects\ISD-PowerBI` and double-click **`ISD Permit Inspection.pbip`** (the version for ISD), or **`ISD Permit Inspection - Presentation.pbip`** (the version with the Methodology page). Keep the `.pbip` file and its `.Report` and `.SemanticModel` folders together. If you received them as a ZIP, **Extract All** first; don't open them from inside the ZIP.
3. **Home → Transform data** (click the arrow under it) → **Edit parameters** → paste the Sheet URL into **SheetUrl** → **OK**.
4. Click **Apply changes** on the yellow bar. When asked how to connect to Google Sheets, click **Sign in**, choose the same Google account, and allow access → **Connect**.
5. Wait for the tables to load. The pages fill in.
6. **Check the numbers:** in PowerShell, run `python -m isd_pipeline.cli powerbi-check`. The Overview cards (with no filters) should show the same on-time %, judged count and backlog.
7. **File → Save.**

**9c. Publish and schedule the refresh**
1. In Desktop, click **Home → Publish**. Sign in with your Power BI account if asked. Choose a workspace, for example **My workspace** for testing, or the team or ISD workspace.
2. Go to <https://app.powerbi.com> → **Workspaces** → that workspace. Find the item of type **Semantic model** with the report's name (not the Report item). Click **⋯ → Settings**.
3. **Data source credentials → Edit credentials:** Authentication method **OAuth2**, privacy level **Organizational** → **Sign in** → the Google account that can view the Sheet.
4. **Refresh:**
   1. Turn on **Configure a refresh schedule**.
   2. Refresh frequency **Daily**; time zone **(UTC-05:00) Eastern Time**.
   3. **Add another time** → **8:30 AM**, which is after the 7:45 pipeline run.
   4. Tick **Send refresh failure notifications to the semantic model owner**.
   5. Click **Apply**.
5. Test it: go back to the workspace → the semantic model's **⋯ → Refresh now**. Then **⋯ → Settings → Refresh history** should show **Completed**.

## 10. Run it every weekday automatically

1. Print the ready-made scheduler commands:
   ```powershell
   python -m isd_pipeline.cli schedule
   ```
2. Copy the three `$a = ...`, `$t = ...` and `$o = ...` lines and the `Register-ScheduledTask ...` line from the **Windows Task Scheduler** section, paste them into PowerShell, and press Enter.
3. Check it: Start menu → **Task Scheduler** → **Task Scheduler Library** → **ISD Permit Pipeline**. Right-click → **Run** to try it now, then look at **Last Run Result**, where `(0x0)` means success. `python -m isd_pipeline.cli status` shows the latest run.

What to know:
- It runs at 7:45 on weekdays **while you're signed in to Windows**.
- If the computer was off or asleep at 7:45, it runs as soon as it's on again. It also runs on battery.
- **The Google sign-in expires about every 7 days** while the consent screen is External and in Testing. The run then fails with "login has expired". Run `python -m isd_pipeline.auth` again. An **Internal** app (City Workspace) doesn't expire like this.
- For running without anyone's computer, see Google Cloud Run in [PRODUCTION_SETUP.md](PRODUCTION_SETUP.md) step 7.

## 11. Keep private

- **Secret:** `secrets\credentials.json` and `secrets\token.json`. Never share them, commit them or show them on screen. The same goes for the client secret shown in the Cloud console.
- **Contains contact details:** the raw reports in Drive (`raw_reports`, `historical_snapshots`, `processed_data`) and the history `.xlsx` files. Don't share the Drive folder; share **only the Google Sheet** (view access) and the Power BI report.
- **Safe to share:** the Google Sheet, the Power BI report and `local_reports` (counts only). They have no names, phone numbers, emails or notes. They do show inspector names, so ask ISD before sharing the dashboard outside ISD.

## Starting over

To reset everything and set it up again from step 1, for example on new accounts:

1. **Stop the scheduled run:** `Unregister-ScheduledTask -TaskName "ISD Permit Pipeline"` (on a Mac: `crontab -e`, then delete the line). Otherwise it recreates the Drive folder the next morning.
2. **Drive:** delete the `Permit Inspection Automation` folder, which includes the Sheet, then **Trash → Empty trash**.
3. **Google access:** <https://myaccount.google.com> → **Security** → **Your connections to third-party apps & services** → **ISD Permit Pipeline** → **Delete all connections**.
4. **Google Cloud project** (optional): ☰ → **IAM & Admin** → **Settings** → **Shut down**. A shut-down project's ID can't be reused, so use a new name next time.
5. **Power BI:** in the workspace, delete the report **and** its semantic model.
6. **This computer:** delete `C:\Projects\ds-isd-inspection-dashboard` (with `secrets`, `deployments\mine.yaml`, `local_reports` and `.venv`), `C:\Projects\ISD-PowerBI` and `C:\ISD-history`.
7. Gmail label and filter (optional): Gmail → ⚙ → **See all settings** → **Filters and Blocked Addresses**.
