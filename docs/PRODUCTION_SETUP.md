# Production setup (for the ISD / City admin)

This sets the pipeline up on **your** accounts: your mailbox, your Google Drive folder, your Power BI. No code changes are needed. Everything account-specific goes in one **deployment file**, and secrets go in `secrets/` or environment variables.

Allow about an hour. Steps 1–4 are needed. Steps 5–7 add Power BI, alerts and unattended running.

| You need | For |
|---|---|
| The mailbox that receives the three Power BI subscription emails (Gmail or Outlook) | reading the reports (read-only) |
| A Google account with access to the City Google Drive | storing the data and the Power BI sheet |
| A Google Cloud project you can configure | the Google sign-in |
| *(Outlook only)* rights to register an app in Microsoft Entra ID | the Outlook sign-in |
| *(optional)* a Teams or Google Chat channel | alerts |

---

## 1. Install
On Windows, follow [WINDOWS_SETUP.md](WINDOWS_SETUP.md) instead: the same steps, click by click, with PowerShell commands.
```bash
git clone https://github.com/BU-Spark/ds-isd-inspection-dashboard.git && cd ds-isd-inspection-dashboard
python3.11 -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## 2. Create the deployment file
```bash
python -m isd_pipeline.cli init --deployment isd
```
Answer the questions. The answers go in `deployments/isd.yaml`. That file holds no secrets and is gitignored, so it stays on your machine. You can edit it later; [`deployments/example.yaml`](../deployments/example.yaml) explains every field.

The one answer you must get exactly right is the **sender address**. Open one of the Power BI emails:
- **Gmail:** ⋮ → **Show original**
- **Outlook:** ⋯ → **View** → **View message details**

Copy the `From:` address exactly. Don't guess it.

Use `--deployment isd` with every command from here on. Alternatively, set the `ISD_DEPLOYMENT` environment variable once: `export ISD_DEPLOYMENT=isd` (on Windows: `setx ISD_DEPLOYMENT isd`, then open a new PowerShell window; `setx` doesn't change the window it runs in).

## 3. Sign in

### Google (always needed: Drive, and Gmail if that's the mailbox)
Follow [LIVE_SETUP.md](LIVE_SETUP.md) steps 3–7, with two additions:
- In step 4, also enable the **Google Sheets API**, if you'll publish the Power BI sheet.
- A **City Google Workspace** can choose **Internal** on the consent screen. Logins then don't expire every 7 days.

Then sign in:
```bash
python -m isd_pipeline.auth --deployment isd
```
The permissions requested are `gmail.readonly` (read emails) and `drive.file` (only files the app creates). Nothing broader is requested.

**Unattended alternative: a service account.** Set `google.auth: service_account` in the deployment file and save the key as `secrets/service_account.json`.
- To read **Gmail** with it, a Workspace admin must grant it *domain-wide delegation* for the two scopes above, and you set `google.delegated_user` to the mailbox address.
- A service account has no Drive storage of its own. Use a **shared drive** (step 4).

### Outlook (only if the mailbox is Outlook / Exchange Online)
1. **Register the app.** In the Entra admin center: **App registrations** → **New registration** (name: *ISD permit pipeline*). Copy the **Application (client) ID** into `outlook.client_id`, and the **Directory (tenant) ID** into `outlook.tenant`.
2. **Choose a sign-in type:**
   - **A person signs in** (`outlook.auth: delegated`):
     1. Go to **Authentication** and turn on **Allow public client flows**.
     2. Go to **API permissions** → **Microsoft Graph** → **Delegated** and add **Mail.Read**.
     3. Run `python -m isd_pipeline.outlook_auth --deployment isd` and follow the code prompt.
   - **Unattended, shared mailbox** (`outlook.auth: app`):
     1. Go to **API permissions** → **Microsoft Graph** → **Application**, add **Mail.Read**, and grant admin consent.
     2. Create a **client secret** and put it in the `ISD_OUTLOOK_CLIENT_SECRET` environment variable.
     3. Set `outlook.mailbox` to the shared mailbox address.
     4. **Limit the app to that one mailbox** with an Exchange *application access policy* (`New-ApplicationAccessPolicy`). Without one, Mail.Read covers every mailbox in the tenant.

## 4. Choose where the data lives in Drive
The `drive.file` permission lets the app see only folders it created itself. To put its folder in the City Drive:

1. **Recommended: create, then move.** Leave `storage.parent_folder_id` empty.
   1. Run `python -m isd_pipeline.cli check-drive --deployment isd`. The app creates **Permit Inspection Automation** in the signed-in account's My Drive.
   2. In the Drive web UI, move that folder into the City folder or shared drive.

   The app finds the folder by a tag it put on it, so it keeps working after the move.
2. **Alternative: create it in place.** Set `storage.parent_folder_id` to the City folder's ID (the last part of its URL). Drive may refuse because of `drive.file`. If it does, the error tells you to use option 1.

Share the folder with the people who need it in the Drive web UI as usual.

## 5. Check everything
```bash
python -m isd_pipeline.cli doctor --deployment isd
```
Each line is PASS, WARN or FAIL, with the fix for anything that isn't PASS. When it says **Ready to run**:
```bash
python -m isd_pipeline.cli run --deployment isd                 # today's reports
python -m isd_pipeline.cli backfill --start 2026-10-09 --end 2026-11-19 --deployment isd   # every earlier report: first report date to today
```

## 6. Power BI and alerts
- **Power BI:** set `sheets.enabled: true`. Each run then updates one Google Sheet in place, at a link that never changes. `doctor` and the run summary print its URL. Then follow [POWERBI_SETUP.md](POWERBI_SETUP.md).
- **Alerts:**
  1. Set `alerts.kind` to `teams`, `google_chat` or `slack`.
  2. Create an incoming webhook in that channel:
     - **Teams:** a *Workflows* "Post to a channel when a webhook request is received" flow.
     - **Google Chat:** Apps & integrations → Webhooks.
  3. Put the webhook URL in the `ISD_ALERT_WEBHOOK` environment variable, or in `secrets/alert_webhook.txt`. It's a secret, so never put it in the YAML.
  4. Test it: `python -m isd_pipeline.cli doctor --deployment isd --send-test-alert`.

  Alerts fire on:
  - a missing or unreadable report
  - a failed run
  - a division's rows dropping by more than `alerts.row_drop_pct`
  - a failed Power BI sheet update
  - a sign-in problem

## 7. Run it every morning
Choose one:
- **A City server, VM or computer.** Run `python -m isd_pipeline.cli schedule --deployment isd` and paste the cron or Task Scheduler lines it prints.
  - **Windows:** the task runs while someone is signed in, also on battery, and a run missed while the computer was off happens as soon as it's on again. Set Windows to Eastern time: the task uses local time.
  - **macOS:** cron needs **Full Disk Access** if the project is in Desktop, Documents or Downloads (System Settings → Privacy & Security → Full Disk Access → **+** → ⌘⇧G → `/usr/sbin/cron`). cron skips runs missed while the Mac sleeps.
- **Google Cloud Run** (no machine to keep on):
  ```bash
  PROJECT=my-gcp-project DEPLOYMENT=isd ./deploy/cloudrun/deploy.sh   # your Cloud project ID
  ```
  The script needs a Bash shell with `gcloud` (macOS, Linux, or Cloud Shell in the Google Cloud console; on Windows, use Cloud Shell). It hasn't been run yet, so expect possible fixes. The script builds the container from the [`Dockerfile`](../Dockerfile). It stores the secrets from `secrets/` in Secret Manager, never in the image, and schedules the job for weekdays at 7:45 America/New_York.

  For Cloud Run, use sign-ins that don't need a person:
  - **Google:** a token (`secrets/token.json`) from an *Internal* app, or a service account.
  - **Outlook:** `outlook.auth: app`. Outlook's delegated sign-in keeps its login on local disk, which a container doesn't keep.

Day-to-day operation (missed days, holidays, rule changes) is covered in [RUNBOOK.md](RUNBOOK.md). What each permission allows and where data goes is in [SECURITY.md](SECURITY.md).
