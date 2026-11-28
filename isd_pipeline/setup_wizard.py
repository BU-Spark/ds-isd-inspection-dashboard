"""`cli init`: write a deployment file (deployments/<name>.yaml) by answering a few questions.

A deployment file holds the account-specific settings (mailbox, sender, Drive folder,
Power BI sheet, alerts). It holds NO secrets: logins, keys and webhook URLs live in
secrets/ or environment variables. Deployment files are gitignored except the example.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

import yaml

from isd_pipeline.settings import DEPLOYMENTS_DIR

HEADER = """\
# ISD permit inspection pipeline - deployment "{name}"
# Values here override isd_pipeline/config/settings.yaml and email_rules.yaml.
# No secrets in this file: logins, keys and webhook URLs go in secrets/ or environment variables.
# Use it with:  ISD_DEPLOYMENT={name}  or  --deployment {name}
# Check it with:  python -m isd_pipeline.cli doctor --deployment {name}
"""


def _ask(ask: Callable[[str], str], question: str, default: str = "", choices: tuple[str, ...] = ()) -> str:
    hint = f" [{'/'.join(choices)}]" if choices else ""
    shown = f" ({default})" if default else ""
    while True:
        ans = ask(f"{question}{hint}{shown}: ").strip() or default
        if not choices or ans in choices:
            return ans
        print(f"  Please answer one of: {', '.join(choices)}")


def _yes(ask, question: str, default: bool) -> bool:
    return _ask(ask, question, "y" if default else "n", ("y", "n")) == "y"


def build_config(ask: Callable[[str], str] = input) -> dict:
    cfg: dict = {}
    cfg["mode"] = _ask(ask, "Mode", "live", ("live", "mock"))
    provider = _ask(ask, "Mailbox type", "gmail", ("gmail", "outlook"))
    cfg["mailbox"] = {"provider": provider}
    sender = _ask(ask, "Exact sender address of the Power BI emails (from 'Show original')", "")
    rules: dict = {"sender": {"display_name": "Microsoft Power BI", "address": sender or None}}
    label = _ask(ask, "Gmail label or Outlook folder to search (blank = whole mailbox)", "")
    if provider == "gmail":
        rules["label"] = label or None
    if _yes(ask, "Are the three subject lines different from the defaults ('Permit Inspection Request - <Division> "
                 "Summary')", False):
        rules["subjects"] = {
            _ask(ask, "  Subject for Building"): "Building",
            _ask(ask, "  Subject for Electric"): "Electric",
            _ask(ask, "  Subject for Plumbing/Gas"): "Plumbing/Gas",
        }
    cfg["email_rules"] = rules
    if provider == "outlook":
        auth = _ask(ask, "Outlook sign-in: delegated (a person signs in once) or app (unattended, shared mailbox)",
                    "delegated", ("delegated", "app"))
        out = {"client_id": _ask(ask, "Entra app (client) ID"),
               "tenant": _ask(ask, "Tenant ('consumers' for personal Outlook.com, or the City tenant ID)",
                              "consumers" if auth == "delegated" else ""),
               "auth": auth, "mail_folder": label or None}
        if auth == "app":
            out["mailbox"] = _ask(ask, "Shared mailbox address to read")
        cfg["outlook"] = out
    storage = {"root_folder_name": _ask(ask, "Drive folder name the app creates", "Permit Inspection Automation")}
    parent = _ask(ask, "Create it inside a Drive folder ID (blank = My Drive, then move it)", "")
    if parent:
        storage["parent_folder_id"] = parent
    cfg["storage"] = storage
    google_auth = _ask(ask, "Google sign-in", "oauth_user", ("oauth_user", "service_account"))
    if google_auth == "service_account":
        cfg["google"] = {"auth": "service_account",
                         "service_account_file": _ask(ask, "Service-account key file", "secrets/service_account.json"),
                         "delegated_user": _ask(ask, "Workspace user to act as (blank = none)", "") or None}
    cfg["sheets"] = {"enabled": _yes(ask, "Publish a Google Sheet for Power BI", True),
                     "title": "ISD Permit Inspection - Power BI"}
    kind = _ask(ask, "Alerts channel", "none", ("none", "teams", "google_chat", "slack", "generic"))
    cfg["alerts"] = {"kind": kind, "webhook_env": "ISD_ALERT_WEBHOOK",
                     "row_drop_pct": 50, "expect_reports_on_holidays": True}
    cfg["schedule"] = {"run_time": _ask(ask, "Daily run time (America/New_York)", "07:45")}
    return cfg


def write_deployment(name: str, cfg: dict, *, force: bool = False, directory: Path | None = None) -> Path:
    path = (directory or DEPLOYMENTS_DIR) / f"{name}.yaml"
    if path.exists() and not force:
        raise FileExistsError(f"{path} already exists (use --force to overwrite)")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(HEADER.format(name=name) + "\n" + yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True),
                    encoding="utf-8")
    return path


def next_steps(name: str, cfg: dict) -> str:
    steps = []
    if cfg.get("mailbox", {}).get("provider") == "outlook" and cfg.get("outlook", {}).get("auth") == "delegated":
        steps.append(f"python -m isd_pipeline.outlook_auth --deployment {name}")
    if cfg.get("google", {}).get("auth", "oauth_user") == "oauth_user":
        steps.append(f"python -m isd_pipeline.auth --deployment {name}")
    if cfg.get("alerts", {}).get("kind", "none") != "none":
        steps.append("put the webhook URL in the ISD_ALERT_WEBHOOK environment variable "
                     "(or secrets/alert_webhook.txt)")
    steps.append(f"python -m isd_pipeline.cli doctor --deployment {name}")
    steps.append(f"python -m isd_pipeline.cli run --deployment {name}")
    return "\n".join(f"  {i}. {s}" for i, s in enumerate(steps, 1))
