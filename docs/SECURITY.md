# Security and data summary (for City IT)

## What the pipeline can access
| System | Permission | What it allows | What it doesn't allow |
|---|---|---|---|
| Gmail | `gmail.readonly` | read messages and attachments | send, delete, label or change anything |
| Outlook (Graph) | `Mail.Read` (delegated or application) | read messages and attachments | send, delete or move. With application permission, limit it to one mailbox with an Exchange application access policy |
| Google Drive | `drive.file` | create files and folders, and read or update **only those** | see or open any other file in Drive |
| Google Sheets | (covered by `drive.file`) | update the one spreadsheet the app created | open any other spreadsheet |

No broader permission is ever requested. A service account (optional) gets the same two Google scopes, through domain-wide delegation if it reads Gmail.

## Where data goes
- **The source.** The three daily Excel reports contain request details, plus contact names and phone numbers.
- **Stored in the City Drive folder:** the raw reports (as received), daily snapshots, processed datasets and logs. Contact fields and notes are kept there for audit, so **the folder itself is never shared outside ISD**. The imported history (`requests_history`) has no contact fields or notes.
- **Dashboard exports, the Power BI sheet and the Power BI model:** contact names, contact info, request notes and inspector notes are **always** removed (there is no setting to include them), and every exported table is scrubbed for anything that looks like a phone number or email address (`isd_pipeline/privacy.py`). They include inspector names, addresses and request details. Share only these with others (for example the dashboard developer).
- **The Streamlit app** hides notes, contact details and raw invalid-row values when showing live data.
- **Local reports** (`local_reports/`, from `import-history` and `red-font-report`) contain counts only and are gitignored.
- **Alerts:** only counts, divisions, dates and file names. Never request details or contact data.
- **The code repository:** code, config and synthetic test data only (test phone numbers are fake 555 numbers). No real data, credentials or deployment files. `.gitignore` excludes `secrets/`, every deployment file except the example, `demo_data/` and any token cache.
- **The pipeline itself:** it runs on City infrastructure or a City Cloud project. It calls only Google and Microsoft APIs, plus the alert webhook.

## Secrets
| Secret | Where it lives | Never |
|---|---|---|
| Google OAuth client and token | `secrets/credentials.json`, `secrets/token.json` (file mode 600), or Secret Manager → `ISD_GOOGLE_TOKEN_JSON` | in git or in the image |
| Service-account key (optional) | `secrets/service_account.json` or `ISD_GOOGLE_SERVICE_ACCOUNT_JSON` | in git or in the image |
| Outlook client secret (app sign-in) | `ISD_OUTLOOK_CLIENT_SECRET` | in a file in the repo |
| Outlook login cache (delegated) | `secrets/outlook_token_cache.json` (mode 600) | in git |
| Alert webhook URL | `ISD_ALERT_WEBHOOK` or `secrets/alert_webhook.txt` | in the deployment YAML |

The automated tests can't reach real accounts. They use a mock copy of the config, refuse to load anything in `secrets/`, clear these environment variables, and block Outlook sign-in and webhook posts.

## Open items for the City
- **Data-sharing agreement:** covering contact data, and who may see inspector-level performance.
- **Retention period:** for raw reports and snapshots. Currently they're kept indefinitely.
- **Google data policy:** confirm with City IT that ISD data may be stored in the City's Google Workspace (the City uses Google Workspace for its files, and Power BI on its own).
