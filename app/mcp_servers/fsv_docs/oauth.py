"""
Per-user OAuth for Google Drive.

Per IMPLEMENTATION_PLAN §4.1 (v1) the server uses **per-user OAuth** with offline
access, NOT a service account. Tokens live in the OS keychain (macOS Keychain /
libsecret / Windows Credential Manager) via `keyring`.

The MCP server only sees what the local user is allowed to see in Drive.
Run `python -m app.mcp_servers.fsv_docs.oauth` once interactively to mint
and store the refresh token; subsequent server runs read it from the keychain.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import keyring
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

log = logging.getLogger(__name__)

DRIVE_SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]

KEYRING_SERVICE = "fsv-context.gdrive"
KEYRING_USER_KEY = "refresh_token_json"


def _load_from_keyring() -> Credentials | None:
    raw = keyring.get_password(KEYRING_SERVICE, KEYRING_USER_KEY)
    if not raw:
        return None
    data = json.loads(raw)
    return Credentials.from_authorized_user_info(data, scopes=DRIVE_SCOPES)


def _save_to_keyring(creds: Credentials) -> None:
    keyring.set_password(KEYRING_SERVICE, KEYRING_USER_KEY, creds.to_json())


def get_user_credentials(client_secrets_path: str | Path) -> Credentials:
    """Return valid Drive credentials, refreshing or re-authorizing if needed.

    On first run this opens a browser for OAuth consent. The refresh token is
    persisted to the OS keychain; subsequent calls are silent.
    """
    creds = _load_from_keyring()

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        _save_to_keyring(creds)
        return creds

    log.info("No valid Drive credentials in keychain — starting OAuth consent flow")
    flow = InstalledAppFlow.from_client_secrets_file(str(client_secrets_path), DRIVE_SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    _save_to_keyring(creds)
    log.info("Stored Drive refresh token in OS keychain")
    return creds


if __name__ == "__main__":
    # One-shot: mint a refresh token for the current OS user
    from app.config import get_settings
    from app.mcp_servers.fsv_docs.observability import configure_stderr_logging

    configure_stderr_logging("INFO")
    settings = get_settings()
    get_user_credentials(settings.GOOGLE_CLIENT_SECRETS_PATH)
    print("OAuth complete — refresh token stored in OS keychain.", flush=True)
