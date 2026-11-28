# Testing the production setup with your own accounts

This walks through the full production flow with **your** Gmail, Drive and (optionally) Outlook, Google Cloud and Power BI, before ISD sets up theirs. Each part says what it proves.

Keep the test separate from the demo. Use its own deployment and its own Drive folder name.

> **Data rule:** your Gmail already receives the real Power BI emails. That's fine for your own account. But only put **synthetic** data in a City Drive folder or anywhere others can see, until the data-sharing agreement is settled. The synthetic reports are in `demo_data/scripted_inbox/<date>/*.xlsx` (run `python demo/generate_synthetic.py` if the folder is empty).

## 0. Make a test deployment
```bash
source .venv/bin/activate
python -m isd_pipeline.cli init --deployment test
```
Suggested answers:
- **Mode:** `live`
- **Mailbox type:** `gmail`
- **Sender address:** the real Power BI address
- **Drive folder name:** `Permit Inspection Automation (test)`
- **Publish a Google Sheet for Power BI:** `y`
- **Alerts channel:** `google_chat`, or `none` for now

Then `export ISD_DEPLOYMENT=test`, so you can leave out `--deployment test` below.

## 1. The setup checker and Drive
```bash
python -m isd_pipeline.auth            # only if secrets/token.json is missing or expired
python -m isd_pipeline.cli doctor
```
This proves the deployment file loads, the sign-in works, the reports are found, and the new folder is created and writable.

To check the error messages: change `email_rules.sender.address` in `deployments/test.yaml` to a wrong address and run `doctor` again. You should get a clear WARN for each division. Then put it back.

## 2. A real run and the Power BI sheet
The Google Sheets API must be enabled in your Cloud project (Console → APIs & Services → Library).
```bash
python -m isd_pipeline.cli run --date 2026-11-02
```
The last lines print the sheet's URL. Open it. You should see the tabs `requests_classified`, `on_time_summary`, `holidays`, `meta` and the rest, with no contact columns.

Run the same command again: it reports "Nothing new", and the sheet keeps the same URL. Then run `cli backfill --start 2026-10-19 --end 2026-10-30` for more history.

This proves the sheet updates in place, and that re-running is safe.

## 3. Moving the folder into another Drive (the City Drive scenario)
1. In the Drive web UI, move `Permit Inspection Automation (test)` into another folder, ideally the City Drive folder you have access to. **Do this with a synthetic-only test deployment** (step 5 shows how), not with real data.
2. Run `cli doctor` again. **Drive folder** should still PASS, with the same folder.

This proves the "create, then move" setup ISD will use.

## 4. Alerts
1. In Google Chat, open a space → **Apps & integrations** → **Webhooks** → add one and copy its URL.
2. Save it with `echo "<url>" > secrets/alert_webhook.txt`, and set `alerts.kind: google_chat` in `deployments/test.yaml`.
3. Run `cli doctor --send-test-alert`. The test message should appear in the space.
4. To see a real alert: run a date with no reports, such as a Saturday: `cli run --date 2026-11-07`. You should get a "MISSING" alert.

This proves alerts reach the channel, and that they contain no personal data.

## 5. Outlook (optional, with a free Outlook.com account)
1. Create an Outlook.com account. Email it the three synthetic files from `demo_data/scripted_inbox/2026-10-19/`, one email per division, with the exact subjects from `isd_pipeline/config/email_rules.yaml`.
2. Register an app at <https://entra.microsoft.com> (a personal Microsoft account works):
   1. **App registrations** → **New registration**. Choose *Personal Microsoft accounts only*.
   2. Go to **Authentication** and turn on **Allow public client flows**.
   3. Go to **API permissions** and add **Microsoft Graph** → **Delegated** → **Mail.Read**.
3. Run `cli init --deployment outlook-test`:
   - **Mailbox type:** `outlook`
   - **Sender:** the address you sent from
   - **Client ID:** the app's client ID
   - **Tenant:** `consumers`
   - **Drive folder name:** `Permit Inspection Automation (outlook test)`
4. Sign in and run:
   ```bash
   python -m isd_pipeline.outlook_auth --deployment outlook-test
   python -m isd_pipeline.cli doctor --deployment outlook-test
   python -m isd_pipeline.cli run --deployment outlook-test --date 2026-11-19   # the day you sent them
   ```

This proves the Outlook adapter works, in case ISD's mailbox is Exchange.

## 6. Google Cloud Run (optional, needs `gcloud` and billing on a project)
```bash
PROJECT=my-gcp-project DEPLOYMENT=test ./deploy/cloudrun/deploy.sh   # your Cloud project ID
gcloud run jobs execute isd-pipeline --region us-east1 --wait
```
This proves the unattended run works with secrets from Secret Manager. The daily scheduler job is created too. Pause it in Cloud Scheduler when you're done.

The deploy script hasn't been run yet (it was written without `gcloud` available), so expect possible fixes.

## 7. Power BI (needs Windows for Power BI Desktop)
Follow [POWERBI_SETUP.md](POWERBI_SETUP.md) A, with your test sheet's URL. Then compare the cards with:
```bash
python -m isd_pipeline.cli powerbi-check
```
The numbers should match exactly.

Publishing works and the report displays in the Power BI service. Set up a scheduled refresh (POWERBI_SETUP C) and check its refresh history for a few days: a scheduled refresh over several days is the one piece not confirmed yet.

This proves the Power BI model reads the sheet and reproduces the pipeline's numbers.

## When you're done
- Delete or pause the test pieces you don't need: the Cloud Scheduler job, and the test Drive folders.
- `deployments/test.yaml` stays on your machine, because it's gitignored.
