"""Microsoft 365 OneDrive OAuth + upload for the cloud-backup feature.

Backups go to the OneDrive of a Microsoft 365 account in the government's own
tenant (e.g. a dedicated backup mailbox), so the copy sits under government
control rather than in a personal or consumer account. Same shape as
google_drive_backup.py: a confidential client (secret held server-side), the
authorization-code flow, CSRF via `state` tied to the admin's session, and a
single "SCDMS Backups" folder created on first upload. Every file is encrypted
on the server before upload (backup_crypto.py), so OneDrive only holds
ciphertext.

Sign-in is restricted to one tenant (MS365_TENANT_ID), so only accounts from
that organisation can be connected. Scopes are delegated: the app acts as the
connected account and can only reach that account's own OneDrive.

Environment:
  MS365_TENANT_ID      the directory (tenant) ID of the government tenant
  MS365_CLIENT_ID      the app registration's application (client) ID
  MS365_CLIENT_SECRET  a client secret for that app registration
  MS365_REDIRECT_URI   https://<host>/api/backup/cloud/onedrive/callback/
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import requests

SCOPES = ["offline_access", "User.Read", "Files.ReadWrite"]
LOGIN_BASE = "https://login.microsoftonline.com"
GRAPH = "https://graph.microsoft.com/v1.0"
BACKUP_FOLDER_NAME = "SCDMS Backups"
# Graph requires upload chunks in multiples of 320 KiB; 16 x 320 KiB = 5 MiB.
_CHUNK_SIZE = 16 * 320 * 1024


class OneDriveConfigError(RuntimeError):
    """MS365_* settings are not configured on the server."""


class OneDriveAuthError(RuntimeError):
    """Token exchange/refresh failed: the connection needs to be redone."""


# Lets tasks.py treat the OAuth providers the same way.
AuthError = OneDriveAuthError


def _require_env(name: str) -> str:
    val = os.getenv(name)
    if not val:
        raise OneDriveConfigError(f"{name} is not set — see the Microsoft 365 app registration setup.")
    return val


def is_configured() -> bool:
    return all(os.getenv(n) for n in ("MS365_TENANT_ID", "MS365_CLIENT_ID", "MS365_CLIENT_SECRET", "MS365_REDIRECT_URI"))


def _token_url() -> str:
    return f"{LOGIN_BASE}/{_require_env('MS365_TENANT_ID')}/oauth2/v2.0/token"


def build_auth_url(state: str) -> str:
    params = {
        "client_id": _require_env("MS365_CLIENT_ID"),
        "redirect_uri": _require_env("MS365_REDIRECT_URI"),
        "response_type": "code",
        "response_mode": "query",
        "scope": " ".join(SCOPES),
        "state": state,
        # Always ask which account, so an admin signed in to their own
        # mailbox can pick the dedicated backup account instead.
        "prompt": "select_account",
    }
    url = f"{LOGIN_BASE}/{_require_env('MS365_TENANT_ID')}/oauth2/v2.0/authorize"
    return requests.Request("GET", url, params=params).prepare().url


def _token_request(data: dict) -> dict:
    resp = requests.post(_token_url(), data={
        "client_id": _require_env("MS365_CLIENT_ID"),
        "client_secret": _require_env("MS365_CLIENT_SECRET"),
        "scope": " ".join(SCOPES),
        **data,
    }, timeout=15)
    try:
        result = resp.json()
    except ValueError:
        result = {}
    if resp.status_code != 200 or "access_token" not in result:
        raise OneDriveAuthError(result.get("error_description") or result.get("error") or "Microsoft sign-in failed.")
    return result


def exchange_code_for_tokens(code: str) -> dict:
    """Returns {access_token, refresh_token, expires_in, email} or raises OneDriveAuthError."""
    result = _token_request({
        "code": code,
        "redirect_uri": _require_env("MS365_REDIRECT_URI"),
        "grant_type": "authorization_code",
    })
    if not result.get("refresh_token"):
        raise OneDriveAuthError("Microsoft did not return a refresh token — check the app registration allows offline_access.")
    return {
        "access_token": result["access_token"],
        "refresh_token": result["refresh_token"],
        "expires_in": int(result.get("expires_in", 3600)),
        "email": _fetch_email(result["access_token"]),
    }


def refresh_access_token(refresh_token: str) -> dict:
    """Returns {access_token, refresh_token, expires_in} or raises OneDriveAuthError.

    Microsoft rotates refresh tokens, so the new one must be stored each time;
    daily backups keep it well inside its sliding lifetime."""
    result = _token_request({"refresh_token": refresh_token, "grant_type": "refresh_token"})
    return {
        "access_token": result["access_token"],
        "refresh_token": result.get("refresh_token") or refresh_token,
        "expires_in": int(result.get("expires_in", 3600)),
    }


def _fetch_email(access_token: str) -> str:
    resp = requests.get(
        f"{GRAPH}/me", headers={"Authorization": f"Bearer {access_token}"},
        params={"$select": "mail,userPrincipalName"}, timeout=15,
    )
    resp.raise_for_status()
    me = resp.json()
    return me.get("mail") or me.get("userPrincipalName") or ""


def _folder_path() -> str:
    return quote(BACKUP_FOLDER_NAME)


def _item_path(filename: str) -> str:
    return f"{GRAPH}/me/drive/root:/{_folder_path()}/{quote(filename)}"


def _ensure_backup_folder(access_token: str) -> None:
    headers = {"Authorization": f"Bearer {access_token}"}
    resp = requests.get(f"{GRAPH}/me/drive/root:/{_folder_path()}", headers=headers, timeout=15)
    if resp.status_code == 200:
        return
    if resp.status_code != 404:
        resp.raise_for_status()
    resp = requests.post(
        f"{GRAPH}/me/drive/root/children", headers=headers, timeout=15,
        json={"name": BACKUP_FOLDER_NAME, "folder": {}, "@microsoft.graph.conflictBehavior": "fail"},
    )
    # 409: created in the meantime by another push — fine.
    if resp.status_code not in (200, 201, 409):
        resp.raise_for_status()


def upload_backup_file(access_token: str, filename: str, content: bytes) -> None:
    """Upload to the "SCDMS Backups" folder through a Graph upload session,
    replacing any file of the same name. Used for every size: backups with
    attachments are routinely far over the 4 MB simple-upload limit."""
    _ensure_backup_folder(access_token)
    session = requests.post(
        f"{_item_path(filename)}:/createUploadSession",
        headers={"Authorization": f"Bearer {access_token}"},
        json={"item": {"@microsoft.graph.conflictBehavior": "replace"}},
        timeout=30,
    )
    session.raise_for_status()
    upload_url = session.json()["uploadUrl"]

    total = len(content)
    if total == 0:
        raise ValueError("Refusing to upload an empty backup file.")
    for start in range(0, total, _CHUNK_SIZE):
        end = min(start + _CHUNK_SIZE, total)
        chunk = content[start:end]
        # The upload URL is pre-authenticated: Graph rejects an Authorization header here.
        resp = requests.put(
            upload_url,
            headers={"Content-Length": str(len(chunk)), "Content-Range": f"bytes {start}-{end - 1}/{total}"},
            data=chunk, timeout=120,
        )
        if resp.status_code not in (200, 201, 202):
            resp.raise_for_status()


def delete_backup_file(access_token: str, filename: str) -> bool:
    """Delete filename from the "SCDMS Backups" folder. False if it was not there."""
    resp = requests.delete(_item_path(filename), headers={"Authorization": f"Bearer {access_token}"}, timeout=15)
    if resp.status_code == 404:
        return False
    resp.raise_for_status()
    return True


def delete_old_backups(access_token: str, retention_days: int) -> int:
    """Delete files in "SCDMS Backups" older than retention_days, so the local
    retention window also governs the OneDrive copy. Returns the number removed."""
    headers = {"Authorization": f"Bearer {access_token}"}
    url = f"{GRAPH}/me/drive/root:/{_folder_path()}:/children"
    params = {"$select": "id,name,createdDateTime", "$top": "200"}
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    removed = 0
    while url:
        resp = requests.get(url, headers=headers, params=params, timeout=15)
        if resp.status_code == 404:
            return removed
        resp.raise_for_status()
        data = resp.json()
        for item in data.get("value", []):
            created = datetime.fromisoformat(item["createdDateTime"].replace("Z", "+00:00"))
            if created < cutoff:
                d = requests.delete(f"{GRAPH}/me/drive/items/{item['id']}", headers=headers, timeout=15)
                if d.status_code not in (204, 404):
                    d.raise_for_status()
                removed += 1
        url = data.get("@odata.nextLink")
        params = None  # the next link already carries the query
    return removed
