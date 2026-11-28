"""Microsoft sign-in for the Outlook mailbox adapter (mailbox.provider: outlook).

    python -m isd_pipeline.outlook_auth --deployment <name>

Two ways to sign in (outlook.auth in the deployment file):
  delegated  A person signs in once with a device code (works for personal Outlook.com
             accounts and work accounts). Permission: Mail.Read (read-only). The login is
             cached in secrets/outlook_token_cache.json and refreshed automatically.
  app        Unattended: an app registration with a client secret and the Mail.Read
             application permission, which an Entra admin should limit to the one shared
             mailbox with an application access policy. The secret comes from the
             ISD_OUTLOOK_CLIENT_SECRET environment variable, never a file in the repo.
"""
from __future__ import annotations

import argparse
import os
import sys

from isd_pipeline.errors import LiveSetupError
from isd_pipeline.settings import Settings, load_settings

DELEGATED_SCOPES = ["Mail.Read"]
APP_SCOPES = ["https://graph.microsoft.com/.default"]


def _msal():
    try:
        import msal
    except ImportError as exc:  # pragma: no cover
        raise LiveSetupError("The Microsoft sign-in library is missing: pip install -r requirements.txt") from exc
    return msal


def _authority(settings: Settings) -> str:
    return f"https://login.microsoftonline.com/{settings.outlook.tenant}"


def _need_client_id(settings: Settings) -> str:
    if not settings.outlook.client_id:
        raise LiveSetupError("outlook.client_id is not set in the deployment file. Register an app in Microsoft "
                             "Entra (docs/PRODUCTION_SETUP.md, Outlook section) and copy its Application (client) ID.")
    return settings.outlook.client_id


def _load_cache(settings: Settings):
    msal = _msal()
    cache = msal.SerializableTokenCache()
    path = settings.outlook.token_cache_file
    if path.exists():
        cache.deserialize(path.read_text(encoding="utf-8"))
    return cache


def _save_cache(settings: Settings, cache) -> None:
    if not cache.has_state_changed:
        return
    path = settings.outlook.token_cache_file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(cache.serialize(), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:  # pragma: no cover - Windows
        pass


def get_access_token(settings: Settings) -> str:
    """Return a Graph access token or raise LiveSetupError saying what to do."""
    msal = _msal()
    client_id = _need_client_id(settings)
    if settings.outlook.auth == "app":
        secret = os.environ.get(settings.outlook.client_secret_env, "").strip()
        if not secret:
            raise LiveSetupError(f"outlook.auth is 'app' but the {settings.outlook.client_secret_env} environment "
                                 "variable is empty. Put the app registration's client secret there.")
        if not settings.outlook.mailbox:
            raise LiveSetupError("outlook.auth is 'app' but outlook.mailbox (the shared mailbox address) is not set.")
        app = msal.ConfidentialClientApplication(client_id, client_credential=secret, authority=_authority(settings))
        result = app.acquire_token_for_client(scopes=APP_SCOPES)
    else:
        cache = _load_cache(settings)
        app = msal.PublicClientApplication(client_id, authority=_authority(settings), token_cache=cache)
        accounts = app.get_accounts()
        result = app.acquire_token_silent(DELEGATED_SCOPES, account=accounts[0]) if accounts else None
        _save_cache(settings, cache)
        if not result:
            raise LiveSetupError("No saved Outlook login. Run once:  python -m isd_pipeline.outlook_auth "
                                 f"--deployment {settings.deployment}")
    if "access_token" not in result:
        raise LiveSetupError(f"Microsoft sign-in failed: {result.get('error')}: {result.get('error_description')}")
    return result["access_token"]


def sign_in(settings: Settings) -> str:
    """Device-code sign-in for outlook.auth: delegated. Returns the signed-in account name."""
    msal = _msal()
    cache = _load_cache(settings)
    app = msal.PublicClientApplication(_need_client_id(settings), authority=_authority(settings), token_cache=cache)
    flow = app.initiate_device_flow(scopes=DELEGATED_SCOPES)
    if "user_code" not in flow:
        raise LiveSetupError(f"Could not start the sign-in: {flow.get('error_description', flow)}")
    print(flow["message"], flush=True)
    result = app.acquire_token_by_device_flow(flow)
    if "access_token" not in result:
        raise LiveSetupError(f"Sign-in failed: {result.get('error')}: {result.get('error_description')}")
    _save_cache(settings, cache)
    return (result.get("id_token_claims") or {}).get("preferred_username", "")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Sign in to the Outlook mailbox (read-only) for the pipeline.")
    ap.add_argument("--deployment", help="deployment file name (deployments/<name>.yaml); default: ISD_DEPLOYMENT")
    args = ap.parse_args(argv)
    try:
        settings = load_settings(deployment=args.deployment)
        if settings.outlook.auth == "app":
            get_access_token(settings)
            print("✔ App sign-in works (client secret). Nothing to save.")
            return 0
        who = sign_in(settings)
        print(f"✔ Signed in{' as ' + who if who else ''}. Login cached in {settings.outlook.token_cache_file} "
              "(keep it private; it is gitignored).")
        return 0
    except LiveSetupError as exc:
        print(f"✘ {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
