"""Typed settings loaded from isd_pipeline/config/*.yaml.

Everything configurable lives in the YAML/CSV files; this module only turns them into
dataclasses so the rest of the code gets autocomplete and type checking.
"""
from __future__ import annotations

import copy
import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import yaml

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parent
DEFAULT_CONFIG_DIR = PACKAGE_DIR / "config"
DEPLOYMENTS_DIR = PROJECT_ROOT / "deployments"

DIVISIONS: tuple[str, ...] = ("Building", "Electric", "Plumbing/Gas")
DIVISION_SLUGS: dict[str, str] = {
    "Building": "building",
    "Electric": "electric",
    "Plumbing/Gas": "plumbing_gas",
}


def division_slug(division: str) -> str:
    """'Plumbing/Gas' -> 'plumbing_gas' (used in file and folder names)."""
    return DIVISION_SLUGS[division]


@dataclass(frozen=True)
class EmailRules:
    sender_display_name: str
    sender_address: str | None
    subjects: dict[str, str]  # exact subject -> division
    has_attachment: bool = True
    allowed_extensions: tuple[str, ...] = (".xlsx", ".xlsm")
    label: str | None = None
    search_padding_days: int = 1

    def division_for_subject(self, subject: str) -> str | None:
        return self.subjects.get((subject or "").strip())

    def subject_for_division(self, division: str) -> str:
        for subj, div in self.subjects.items():
            if div == division:
                return subj
        raise KeyError(f"No subject configured for division {division!r}")


@dataclass(frozen=True)
class OutlookSettings:
    """Microsoft Graph mailbox (mailbox.provider: outlook)."""
    client_id: str | None = None
    tenant: str = "common"            # "common"/"consumers" for personal accounts, or the City tenant id
    auth: str = "delegated"           # delegated (device-code sign-in) | app (client secret, unattended)
    mailbox: str | None = None        # app auth: the shared mailbox address to read
    mail_folder: str | None = None    # optional folder name, like a Gmail label
    token_cache_file: Path = PROJECT_ROOT / "secrets" / "outlook_token_cache.json"
    client_secret_env: str = "ISD_OUTLOOK_CLIENT_SECRET"


@dataclass(frozen=True)
class AlertSettings:
    kind: str = "none"                # none | teams | google_chat | slack | generic
    webhook_env: str = "ISD_ALERT_WEBHOOK"
    webhook_file: Path = PROJECT_ROOT / "secrets" / "alert_webhook.txt"
    row_drop_pct: float = 50.0        # alert when a division's rows fall by more than this vs its last report
    expect_reports_on_holidays: bool = True
    on_success: bool = False          # also post a short note after every successful run

    def webhook_url(self) -> str | None:
        """The webhook URL is a secret: read it from the environment or a gitignored file, never the YAML."""
        url = os.environ.get(self.webhook_env, "").strip()
        if not url and self.webhook_file.exists():
            url = self.webhook_file.read_text(encoding="utf-8").strip()
        return url or None


@dataclass(frozen=True)
class Settings:
    mode: str
    timezone: str
    root_folder_name: str
    mock_drive_dir: Path
    mock_inbox_dir: Path
    credentials_file: Path
    token_file: Path
    run_time: str
    header_scan_rows: int
    min_header_matches: int
    strict_holidays: bool
    long_open_business_days: int
    low_n_threshold: int
    retry_attempts: int
    retry_base_delay: float
    address_abbreviations: dict[str, str]
    email_rules: EmailRules
    report_schema: dict[str, Any] = field(repr=False)
    config_dir: Path = DEFAULT_CONFIG_DIR
    # --- deployment (production) settings; defaults keep the demo behaviour ---
    deployment: str = "default"
    mailbox_provider: str = "gmail"           # gmail | outlook (live mode)
    google_auth: str = "oauth_user"           # oauth_user | service_account
    service_account_file: Path | None = None
    delegated_user: str | None = None         # service account acting as this Workspace user
    drive_parent_folder_id: str | None = None # create the root folder inside this folder (e.g. a City shared drive)
    drive_root_folder_id: str | None = None   # or use this existing app-created root folder directly
    sheets_enabled: bool = False
    sheets_title: str = "ISD Permit Inspection - Power BI"
    outlook: OutlookSettings = field(default_factory=OutlookSettings)
    alerts: AlertSettings = field(default_factory=AlertSettings)

    @property
    def is_mock(self) -> bool:
        return self.mode == "mock"

    def with_overrides(self, **kwargs: Any) -> "Settings":
        return replace(self, **kwargs)


def _resolve(p: str | Path) -> Path:
    path = Path(p)
    return path if path.is_absolute() else PROJECT_ROOT / path


def _read_yaml(path: Path) -> dict[str, Any]:
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def _deep_merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def deployment_path(name_or_path: str) -> Path:
    """'test' -> deployments/test.yaml; a path ending in .yaml is used as given."""
    p = Path(name_or_path)
    if p.suffix in (".yaml", ".yml"):
        return p if p.is_absolute() else (Path.cwd() / p if (Path.cwd() / p).exists() else _resolve(p))
    return DEPLOYMENTS_DIR / f"{name_or_path}.yaml"


def _email_rules_from(raw: dict) -> EmailRules:
    sender = raw.get("sender", {}) or {}
    return EmailRules(
        sender_display_name=str(sender.get("display_name") or "Microsoft Power BI"),
        sender_address=(sender.get("address") or None),
        subjects={str(k).strip(): str(v) for k, v in (raw.get("subjects") or {}).items()},
        has_attachment=bool(raw.get("has_attachment", True)),
        allowed_extensions=tuple(x.lower() for x in raw.get("allowed_extensions", [".xlsx", ".xlsm"])),
        label=raw.get("label") or None,
        search_padding_days=int(raw.get("search_padding_days", 1)),
    )


def load_email_rules(config_dir: Path | None = None) -> EmailRules:
    return _email_rules_from(_read_yaml((config_dir or DEFAULT_CONFIG_DIR) / "email_rules.yaml"))


def load_settings(config_dir: Path | str | None = None, deployment: str | None = None,
                  **overrides: Any) -> Settings:
    """Load settings from YAML. Keyword overrides replace fields (e.g. mode='live').

    deployment: a deployment file (deployments/<name>.yaml) whose values override the base
    config, so one copy of the code can serve the demo, a personal test and ISD's own setup.
    Defaults to the ISD_DEPLOYMENT environment variable; none = base config only.
    """
    cdir = Path(config_dir) if config_dir else DEFAULT_CONFIG_DIR
    raw = _read_yaml(cdir / "settings.yaml")
    rules_raw = _read_yaml(cdir / "email_rules.yaml")
    dep_name = deployment if deployment is not None else os.environ.get("ISD_DEPLOYMENT") or None
    if dep_name:
        dpath = deployment_path(dep_name)
        if not dpath.exists():
            raise FileNotFoundError(f"Deployment file not found: {dpath}. Create it with: "
                                    f"python -m isd_pipeline.cli init --deployment {dep_name}")
        dep = _read_yaml(dpath)
        rules_raw = _deep_merge(rules_raw, dep.pop("email_rules", {}) or {})
        raw = _deep_merge(raw, dep)
    g = lambda section, key, default: (raw.get(section) or {}).get(key, default)  # noqa: E731
    if g("exports", "include_contact_fields", False):
        raise ValueError("exports.include_contact_fields is no longer supported: contact details and notes are never "
                         "exported (see docs/SECURITY.md). Remove the setting.")
    mailbox = raw.get("mailbox") or {}
    google = raw.get("google") or {}
    out = raw.get("outlook") or {}
    al = raw.get("alerts") or {}
    sheets = raw.get("sheets") or {}
    settings = Settings(
        mode=str(raw.get("mode", "mock")).lower(),
        timezone=str(raw.get("timezone", "America/New_York")),
        root_folder_name=str(g("storage", "root_folder_name", "Permit Inspection Automation")),
        mock_drive_dir=_resolve(g("storage", "mock_drive_dir", "demo_data/mock_drive")),
        mock_inbox_dir=_resolve(g("email", "mock_inbox_dir", "demo_data/mock_inbox")),
        credentials_file=_resolve(g("live", "credentials_file", "secrets/credentials.json")),
        token_file=_resolve(g("live", "token_file", "secrets/token.json")),
        run_time=str(g("schedule", "run_time", "07:45")),
        header_scan_rows=int(g("parser", "header_scan_rows", 30)),
        min_header_matches=int(g("parser", "min_header_matches", 4)),
        strict_holidays=bool(g("late_logic", "strict_holidays", True)),
        long_open_business_days=int(g("late_logic", "long_open_business_days", 30)),
        low_n_threshold=int(g("aggregation", "low_n_threshold", 10)),
        retry_attempts=int(g("retry", "max_attempts", 4)),
        retry_base_delay=float(g("retry", "base_delay_seconds", 1.0)),
        address_abbreviations={
            str(k).upper(): str(v).upper()
            for k, v in (g("dedupe", "address_abbreviations", {}) or {}).items()
        },
        email_rules=_email_rules_from(rules_raw),
        report_schema=_read_yaml(cdir / "report_schema.yaml"),
        config_dir=cdir,
        deployment=str(dep_name or "default"),
        mailbox_provider=str(mailbox.get("provider", "gmail")).lower(),
        google_auth=str(google.get("auth", "oauth_user")).lower(),
        service_account_file=_resolve(google["service_account_file"]) if google.get("service_account_file") else None,
        delegated_user=google.get("delegated_user") or None,
        drive_parent_folder_id=g("storage", "parent_folder_id", None) or None,
        drive_root_folder_id=g("storage", "root_folder_id", None) or None,
        sheets_enabled=bool(sheets.get("enabled", False)),
        sheets_title=str(sheets.get("title", "ISD Permit Inspection - Power BI")),
        outlook=OutlookSettings(
            client_id=out.get("client_id") or None,
            tenant=str(out.get("tenant", "common")),
            auth=str(out.get("auth", "delegated")).lower(),
            mailbox=out.get("mailbox") or None,
            mail_folder=out.get("mail_folder") or None,
            token_cache_file=_resolve(out.get("token_cache_file", "secrets/outlook_token_cache.json")),
            client_secret_env=str(out.get("client_secret_env", "ISD_OUTLOOK_CLIENT_SECRET")),
        ),
        alerts=AlertSettings(
            kind=str(al.get("kind", "none")).lower(),
            webhook_env=str(al.get("webhook_env", "ISD_ALERT_WEBHOOK")),
            webhook_file=_resolve(al.get("webhook_file", "secrets/alert_webhook.txt")),
            row_drop_pct=float(al.get("row_drop_pct", 50.0)),
            expect_reports_on_holidays=bool(al.get("expect_reports_on_holidays", True)),
            on_success=bool(al.get("on_success", False)),
        ),
    )
    for key in ("mock_drive_dir", "mock_inbox_dir", "credentials_file", "token_file"):
        if key in overrides and overrides[key] is not None:
            overrides[key] = _resolve(overrides[key])
    if "mode" in overrides and overrides["mode"]:
        overrides["mode"] = str(overrides["mode"]).lower()
    overrides = {k: v for k, v in overrides.items() if v is not None}
    settings = replace(settings, **overrides)
    if settings.mode not in ("mock", "live"):
        raise ValueError(f"settings.mode must be 'mock' or 'live', got {settings.mode!r}")
    if settings.mailbox_provider not in ("gmail", "outlook"):
        raise ValueError(f"mailbox.provider must be 'gmail' or 'outlook', got {settings.mailbox_provider!r}")
    if settings.google_auth not in ("oauth_user", "service_account"):
        raise ValueError(f"google.auth must be 'oauth_user' or 'service_account', got {settings.google_auth!r}")
    if settings.alerts.kind not in ("none", "teams", "google_chat", "slack", "generic"):
        raise ValueError(f"alerts.kind must be none/teams/google_chat/slack/generic, got {settings.alerts.kind!r}")
    return settings


def division_schema(report_schema: dict[str, Any], division: str) -> dict[str, Any]:
    """Merge the per-division overrides into the base report schema."""
    merged = copy.deepcopy(report_schema)
    override = (report_schema.get("division_overrides") or {}).get(division) or {}
    for key, value in override.items():
        if key == "aliases":
            for canon, extra in (value or {}).items():
                merged.setdefault("aliases", {}).setdefault(canon, [])
                merged["aliases"][canon] = list(merged["aliases"][canon]) + list(extra)
        else:
            merged[key] = value
    merged.pop("division_overrides", None)
    return merged
