"""Run alerts to a chat channel (alerts.kind: teams | google_chat | slack | generic).

What triggers an alert (checked after every run):
  * the run failed, or a division's report is missing / invalid / not Excel
  * a division's row count dropped sharply vs its previous report (alerts.row_drop_pct)
  * the Power BI sheet could not be updated
  * a setup problem stopped the run (expired login, missing permission, ...)
A day on which every report is missing is not alerted when it is a City holiday and
alerts.expect_reports_on_holidays is false.

Alerts carry counts, divisions, dates and file names only, never contact names or numbers.
The webhook URL is a secret: ISD_ALERT_WEBHOOK (or secrets/alert_webhook.txt), never YAML.
"""
from __future__ import annotations

import json
import logging
import urllib.request
from dataclasses import dataclass, field
from datetime import date
from typing import Callable

import pandas as pd

from isd_pipeline.settings import DIVISIONS, Settings

log = logging.getLogger(__name__)

OK_STATUSES = ("PROCESSED", "ALREADY_PROCESSED")


@dataclass
class Alert:
    level: str                    # error | warning | info
    title: str
    lines: list[str] = field(default_factory=list)


def _is_holiday(settings: Settings, d: date) -> bool:
    try:
        hol = pd.read_csv(settings.config_dir / "holidays.csv", dtype=str)
        return d.isoformat() in set(hol.iloc[:, 0].str.strip())
    except Exception:  # noqa: BLE001
        return False


def previous_rows(ingestion_log: pd.DataFrame, division: str, report_date: date, batch_id: str) -> int | None:
    """Rows in the division's most recent earlier report (from pipeline_logs/ingestion_log.csv)."""
    if ingestion_log is None or not len(ingestion_log):
        return None
    d = ingestion_log[(ingestion_log["division"] == division) & (ingestion_log["status"] == "PROCESSED")
                      & (ingestion_log["report_date"] < report_date.isoformat())
                      & (ingestion_log["ingestion_batch_id"] != batch_id)]
    if not len(d):
        return None
    last = d.sort_values(["report_date", "run_started_at"]).iloc[-1]
    try:
        return int(float(last["rows_extracted"]))
    except (TypeError, ValueError):
        return None


def build_run_alert(settings: Settings, res, ingestion_log: pd.DataFrame | None = None) -> Alert | None:
    """Decide whether this run needs an alert. `res` is a pipeline RunResult."""
    lines: list[str] = []
    level = "info"
    day = res.report_date
    problems = [d for d in DIVISIONS if d in res.divisions and res.divisions[d].status not in OK_STATUSES]
    all_missing = problems and all(res.divisions[d].status == "MISSING" for d in DIVISIONS if d in res.divisions) \
        and len(problems) == len(DIVISIONS)
    if all_missing and not settings.alerts.expect_reports_on_holidays and _is_holiday(settings, day):
        problems = []      # no reports expected today
    for d in problems:
        r = res.divisions[d]
        lines.append(f"{d}: {r.status} - {r.message}".rstrip(" -"))
        level = "error" if r.status in ("ERROR", "INVALID") or res.status == "FAILURE" else "warning"
    for d in DIVISIONS:
        r = res.divisions.get(d)
        if r is None or r.status != "PROCESSED":
            continue
        prev = previous_rows(ingestion_log, d, day, res.batch_id)
        if prev and r.rows < prev * (1 - settings.alerts.row_drop_pct / 100):
            lines.append(f"{d}: only {r.rows} rows, down from {prev} on the previous report. Check that the "
                         "report wasn't cut off or filtered.")
            level = "error" if level == "error" else "warning"
    for e in res.errors:
        lines.append(f"Error: {e}")
        level = "error"
    if res.publish_error:
        lines.append(f"Power BI sheet not updated: {res.publish_error}. Re-run: python -m isd_pipeline.cli reclassify")
        level = "error" if level == "error" else "warning"
    if lines:
        status = res.status.replace("_", " ").lower()
        lines.append("Fix and re-run: python -m isd_pipeline.cli run --date " + day.isoformat())
        return Alert(level, f"ISD pipeline {day:%a %m/%d}: {status}", lines)
    if settings.alerts.on_success:
        k = res.kpis or {}
        msg = "nothing new" if res.nothing_new else (f"on-time {k.get('on_time_pct')}%, open-overdue backlog "
                                                     f"{k.get('open_overdue_backlog')}")
        return Alert("info", f"ISD pipeline {day:%a %m/%d}: success", [msg])
    return None


def setup_error_alert(settings: Settings, exc: Exception, what: str = "run") -> Alert:
    return Alert("error", f"ISD pipeline {what} stopped: setup problem",
                 [str(exc), f"Check the setup: python -m isd_pipeline.cli doctor --deployment {settings.deployment}"])


def payload(kind: str, alert: Alert, deployment: str) -> dict:
    icon = {"error": "🔴", "warning": "🟠", "info": "🟢"}.get(alert.level, "")
    title = f"{icon} {alert.title} [{deployment}]".strip()
    if kind == "teams":   # Teams "Workflows" webhook: an Adaptive Card message
        body = [{"type": "TextBlock", "text": title, "weight": "Bolder", "wrap": True}]
        body += [{"type": "TextBlock", "text": line, "wrap": True, "spacing": "Small"} for line in alert.lines]
        return {"type": "message", "attachments": [{
            "contentType": "application/vnd.microsoft.card.adaptive",
            "content": {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard",
                        "version": "1.4", "body": body}}]}
    text = title + "\n" + "\n".join(f"• {line}" for line in alert.lines)
    if kind in ("google_chat", "slack"):
        return {"text": text}
    return {"title": alert.title, "level": alert.level, "deployment": deployment, "lines": alert.lines, "text": text}


def _post(url: str, body: dict) -> None:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json; charset=UTF-8"})
    with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310 - URL comes from the operator's secret
        if resp.status >= 300:
            raise RuntimeError(f"webhook returned HTTP {resp.status}")


def send(settings: Settings, alert: Alert | None, post: Callable[[str, dict], None] | None = None) -> bool:
    """Post the alert. Never raises: a broken webhook must not break the run (it is logged)."""
    if alert is None or settings.alerts.kind == "none":
        return False
    url = settings.alerts.webhook_url()
    if not url:
        log.warning("Alert not sent: alerts.kind is %s but no webhook URL is set (%s)",
                    settings.alerts.kind, settings.alerts.webhook_env)
        return False
    try:
        (post or _post)(url, payload(settings.alerts.kind, alert, settings.deployment))
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("Alert not sent: %s", exc)
        return False


def notify_run(settings: Settings, res, storage=None, post=None) -> bool:
    log_df = None
    if storage is not None:
        try:
            from isd_pipeline.ingestion.ingestion_log import read_log
            log_df = read_log(storage, "ingestion_log.csv")
        except Exception:  # noqa: BLE001
            log_df = None
    return send(settings, build_run_alert(settings, res, log_df), post=post)
