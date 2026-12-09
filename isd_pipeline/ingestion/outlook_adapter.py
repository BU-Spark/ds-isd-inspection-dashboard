"""Live Outlook / Exchange Online adapter (Microsoft Graph, read-only: Mail.Read).

Implements the same two methods as the Gmail adapter, so everything about which emails
count (exact subject, sender address, report day in America/New_York, duplicates) still
happens in find_daily_reports().

Search: Graph is filtered on the received-time window and hasAttachments only. Combining a
sender filter with a date filter often fails with "InefficientFilter", so the sender and
the exact subject are checked in code (find_daily_reports re-checks both anyway).
Attachment ids from Graph are stable for a message, so they are used as attachment_id.
"""
from __future__ import annotations

import base64
from datetime import datetime, time, timezone
from typing import Any, Callable
from urllib.parse import quote

from isd_pipeline.errors import LiveSetupError
from isd_pipeline.ingestion.email_base import AttachmentMeta, EmailMessage, EmailQuery, EmailSource
from isd_pipeline.retry import call_with_retry
from isd_pipeline.settings import Settings

GRAPH = "https://graph.microsoft.com/v1.0"
RETRIABLE = {408, 429, 500, 502, 503, 504}


class GraphError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(f"Microsoft Graph {status}: {message}")
        self.status = status


def _is_retriable(exc: Exception) -> bool:
    if isinstance(exc, LiveSetupError):
        return False
    if isinstance(exc, GraphError):
        return exc.status in RETRIABLE
    return isinstance(exc, (ConnectionError, TimeoutError, OSError))


class OutlookGraphAdapter(EmailSource):
    mode = "live"

    def __init__(self, http_get: Callable[[str, dict | None], Any], *, mailbox: str | None = None,
                 mail_folder: str | None = None, retry_attempts: int = 4, retry_base_delay: float = 1.0):
        """http_get(url, params) -> response with .status_code and .json() (requests-compatible)."""
        self.http_get = http_get
        self.base = f"{GRAPH}/users/{quote(mailbox)}" if mailbox else f"{GRAPH}/me"
        self.mailbox = mailbox
        self.mail_folder = mail_folder
        self.retry_attempts = retry_attempts
        self.retry_base_delay = retry_base_delay
        self._folder_id: str | None = None

    @classmethod
    def from_settings(cls, settings: Settings) -> "OutlookGraphAdapter":
        import requests

        from isd_pipeline.outlook_auth import get_access_token
        session = requests.Session()
        session.headers["Authorization"] = f"Bearer {get_access_token(settings)}"
        mailbox = settings.outlook.mailbox if settings.outlook.auth == "app" else None
        return cls(lambda url, params=None: session.get(url, params=params, timeout=60), mailbox=mailbox,
                   mail_folder=settings.outlook.mail_folder, retry_attempts=settings.retry_attempts,
                   retry_base_delay=settings.retry_base_delay)

    # ------------------------------------------------------------------
    def _get(self, url: str, params: dict | None = None, what: str = "Graph request") -> dict:
        def go():
            resp = self.http_get(url, params)
            if resp.status_code == 401:
                raise LiveSetupError("Microsoft rejected the Outlook login (401). Sign in again: "
                                     "python -m isd_pipeline.outlook_auth")
            if resp.status_code == 403:
                raise LiveSetupError("The Outlook login lacks permission to read this mailbox (403). It needs "
                                     "Mail.Read (and, for a shared mailbox with app sign-in, an access policy that "
                                     f"includes it). Details: {_message(resp)}")
            if resp.status_code == 404 and self.mailbox:
                raise LiveSetupError(f"Mailbox {self.mailbox} was not found or isn't visible to the app (404).")
            if resp.status_code >= 400:
                raise GraphError(resp.status_code, _message(resp))
            return resp.json()
        return call_with_retry(go, attempts=self.retry_attempts, base_delay=self.retry_base_delay, what=what,
                               is_retriable=_is_retriable)

    def _messages_url(self) -> str:
        if not self.mail_folder:
            return f"{self.base}/messages"
        if self._folder_id is None:
            name = self.mail_folder.replace("'", "''")
            found = self._get(f"{self.base}/mailFolders", {"$filter": f"displayName eq '{name}'"},
                              "Outlook find folder").get("value", [])
            if not found:
                raise LiveSetupError(f"Outlook folder '{self.mail_folder}' not found (outlook.mail_folder). "
                                     "Folder names are matched exactly; only top-level folders are searched.")
            self._folder_id = found[0]["id"]
        return f"{self.base}/mailFolders/{self._folder_id}/messages"

    def search(self, query: EmailQuery) -> list[EmailMessage]:
        start = datetime.combine(query.after, time.min, tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        end = datetime.combine(query.before, time.min, tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        flt = f"receivedDateTime ge {start} and receivedDateTime lt {end}"
        if query.has_attachment:
            flt += " and hasAttachments eq true"
        params = {"$filter": flt, "$top": "50",
                  "$select": "id,conversationId,subject,from,receivedDateTime,bodyPreview,hasAttachments"}
        url, out = self._messages_url(), []
        while url:
            page = self._get(url, params, "Outlook search")
            for m in page.get("value", []):
                if (m.get("subject") or "").strip() != query.subject.strip():
                    continue
                sender = (m.get("from") or {}).get("emailAddress") or {}
                if query.sender_address and (sender.get("address") or "").lower() != query.sender_address.lower():
                    continue
                out.append(self._to_message(m))
            url, params = page.get("@odata.nextLink"), None
        return out

    def _to_message(self, m: dict) -> EmailMessage:
        atts = self._get(f"{self.base}/messages/{m['id']}/attachments",
                         {"$select": "id,name,contentType,size"}, "Outlook list attachments").get("value", [])
        sender = (m.get("from") or {}).get("emailAddress") or {}
        received = datetime.fromisoformat(m["receivedDateTime"].replace("Z", "+00:00"))
        return EmailMessage(
            email_id=m["id"], thread_id=m.get("conversationId", ""), sender_name=sender.get("name", ""),
            sender_address=sender.get("address", ""), subject=m.get("subject", ""), received_at=received,
            snippet=m.get("bodyPreview", ""),
            attachments=tuple(AttachmentMeta(attachment_id=a["id"], filename=a.get("name", ""),
                                             mime_type=a.get("contentType", ""), size=int(a.get("size", 0) or 0))
                              for a in atts if a.get("@odata.type", "#microsoft.graph.fileAttachment")
                              == "#microsoft.graph.fileAttachment"))

    def download_attachment(self, email_id: str, attachment: AttachmentMeta) -> bytes:
        a = self._get(f"{self.base}/messages/{email_id}/attachments/{attachment.attachment_id}", None,
                      "Outlook download attachment")
        return base64.b64decode(a["contentBytes"])

    def describe(self) -> str:
        who = self.mailbox or "signed-in user"
        return f"live Outlook via Microsoft Graph (Mail.Read) / {who}"


def _message(resp) -> str:
    try:
        return resp.json().get("error", {}).get("message", "") or str(resp.status_code)
    except Exception:  # noqa: BLE001
        return str(resp.status_code)
