"""Microsoft 365 OneDrive cloud-backup: the Graph upload/prune/delete calls
(requests mocked, no real tenant needed), the connect/callback/disconnect
endpoints, and the push task's token refresh and reconnect handling."""

import os
from datetime import datetime, timedelta, timezone as dt_tz
from unittest import mock

from cryptography.fernet import Fernet
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from tracker import crypto_utils, onedrive_backup
from tracker.models import CloudBackupConnection, Profile, Role

_KEY = Fernet.generate_key().decode()
_ENV = {
    "BACKUP_CLOUD_ENCRYPTION_KEY": _KEY,
    "MS365_TENANT_ID": "tenant-123",
    "MS365_CLIENT_ID": "client-abc",
    "MS365_CLIENT_SECRET": "secret",
    "MS365_REDIRECT_URI": "https://scdms.example/api/backup/cloud/onedrive/callback/",
}


def _resp(status=200, json=None, headers=None):
    r = mock.Mock(status_code=status, headers=headers or {})
    r.json.return_value = json or {}

    def raise_for_status():
        if status >= 400:
            import requests
            raise requests.exceptions.HTTPError(f"{status}", response=r)
    r.raise_for_status.side_effect = raise_for_status
    return r


class OneDriveClientTests(TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ, _ENV)
        p.start()
        self.addCleanup(p.stop)

    def test_auth_url_is_tenant_restricted_and_asks_for_offline_access(self):
        url = onedrive_backup.build_auth_url("st")
        self.assertTrue(url.startswith("https://login.microsoftonline.com/tenant-123/oauth2/v2.0/authorize"))
        self.assertIn("offline_access", url)
        self.assertIn("state=st", url)

    def test_not_configured_raises(self):
        with mock.patch.dict(os.environ, {"MS365_TENANT_ID": ""}):
            self.assertFalse(onedrive_backup.is_configured())
            with self.assertRaises(onedrive_backup.OneDriveConfigError):
                onedrive_backup.build_auth_url("st")

    def test_refresh_keeps_the_rotated_refresh_token(self):
        with mock.patch("tracker.onedrive_backup.requests.post",
                        return_value=_resp(json={"access_token": "a2", "refresh_token": "r2", "expires_in": 3599})):
            out = onedrive_backup.refresh_access_token("r1")
        self.assertEqual(out, {"access_token": "a2", "refresh_token": "r2", "expires_in": 3599})

    def test_refresh_failure_is_an_auth_error(self):
        with mock.patch("tracker.onedrive_backup.requests.post",
                        return_value=_resp(400, json={"error": "invalid_grant", "error_description": "expired"})):
            with self.assertRaises(onedrive_backup.OneDriveAuthError):
                onedrive_backup.refresh_access_token("r1")

    def test_upload_creates_session_and_sends_chunks_without_auth_header(self):
        content = b"x" * (onedrive_backup._CHUNK_SIZE + 10)
        puts = []
        with mock.patch("tracker.onedrive_backup.requests.get", return_value=_resp(200)), \
                mock.patch("tracker.onedrive_backup.requests.post",
                           return_value=_resp(200, json={"uploadUrl": "https://upload.example/s"})) as post, \
                mock.patch("tracker.onedrive_backup.requests.put",
                           side_effect=lambda url, headers, data, timeout: puts.append(headers) or _resp(202)):
            onedrive_backup.upload_backup_file("tok", "scdms_backup_1.zip.enc", content)
        self.assertIn("SCDMS%20Backups/scdms_backup_1.zip.enc:/createUploadSession", post.call_args.args[0])
        self.assertEqual(len(puts), 2)
        self.assertEqual(puts[0]["Content-Range"], f"bytes 0-{onedrive_backup._CHUNK_SIZE - 1}/{len(content)}")
        self.assertTrue(all("Authorization" not in h for h in puts))

    def test_upload_creates_the_folder_when_missing(self):
        posts = []

        def fake_post(url, **kw):
            posts.append(url)
            return _resp(201, json={"uploadUrl": "https://upload.example/s"})
        with mock.patch("tracker.onedrive_backup.requests.get", return_value=_resp(404)), \
                mock.patch("tracker.onedrive_backup.requests.post", side_effect=fake_post), \
                mock.patch("tracker.onedrive_backup.requests.put", return_value=_resp(201)):
            onedrive_backup.upload_backup_file("tok", "f.zip.enc", b"abc")
        self.assertTrue(posts[0].endswith("/me/drive/root/children"))

    def test_prune_deletes_only_old_files(self):
        old = (datetime.now(dt_tz.utc) - timedelta(days=40)).strftime("%Y-%m-%dT%H:%M:%SZ")
        new = (datetime.now(dt_tz.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        listing = {"value": [{"id": "old1", "name": "a", "createdDateTime": old},
                             {"id": "new1", "name": "b", "createdDateTime": new}]}
        with mock.patch("tracker.onedrive_backup.requests.get", return_value=_resp(200, json=listing)), \
                mock.patch("tracker.onedrive_backup.requests.delete", return_value=_resp(204)) as delete:
            removed = onedrive_backup.delete_old_backups("tok", 30)
        self.assertEqual(removed, 1)
        self.assertTrue(delete.call_args.args[0].endswith("/me/drive/items/old1"))

    def test_delete_missing_file_returns_false(self):
        with mock.patch("tracker.onedrive_backup.requests.delete", return_value=_resp(404)):
            self.assertFalse(onedrive_backup.delete_backup_file("tok", "gone.zip.enc"))


class OneDriveEndpointTests(TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ, _ENV)
        p.start()
        self.addCleanup(p.stop)
        self.client = APIClient()
        self.admin = User.objects.create_user(username="od_admin", password="pass")
        Profile.objects.create(user=self.admin, role=Role.PSC_ADMIN)
        self.client.force_authenticate(user=self.admin)

    def test_status_reports_onedrive_and_configuration(self):
        res = self.client.get("/api/backup/cloud/status/")
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.data["onedrive"]["connected"])
        self.assertTrue(res.data["onedrive_configured"])
        self.assertNotIn("mega", res.data)

    def test_connect_returns_microsoft_url_and_stashes_state(self):
        res = self.client.get("/api/backup/cloud/onedrive/connect/")
        self.assertEqual(res.status_code, 200)
        self.assertIn("login.microsoftonline.com/tenant-123", res.data["auth_url"])
        self.assertIsNotNone(self.client.session.get("onedrive_oauth_state"))

    def test_non_admin_cannot_connect(self):
        officer = User.objects.create_user(username="od_officer", password="pass")
        Profile.objects.create(user=officer, role=Role.PSC_OFFICER)
        self.client.force_authenticate(user=officer)
        self.assertEqual(self.client.get("/api/backup/cloud/onedrive/connect/").status_code, 403)

    def test_callback_rejects_mismatched_state(self):
        session = self.client.session
        session["onedrive_oauth_state"] = "real"
        session["onedrive_oauth_user_id"] = self.admin.id
        session.save()
        res = self.client.get("/api/backup/cloud/onedrive/callback/", {"state": "forged", "code": "c"})
        self.assertEqual(res.status_code, 302)
        self.assertIn("onedrive=error", res.url)
        self.assertFalse(CloudBackupConnection.objects.exists())

    def test_callback_success_stores_encrypted_tokens(self):
        session = self.client.session
        session["onedrive_oauth_state"] = "ok"
        session["onedrive_oauth_user_id"] = self.admin.id
        session.save()
        with mock.patch.object(onedrive_backup, "exchange_code_for_tokens", return_value={
            "access_token": "at", "refresh_token": "rt", "expires_in": 3600, "email": "scdms-backup@psc.gov.vu",
        }):
            res = self.client.get("/api/backup/cloud/onedrive/callback/", {"state": "ok", "code": "c"})
        self.assertIn("onedrive=connected", res.url)
        conn = CloudBackupConnection.objects.get(provider=CloudBackupConnection.Provider.ONEDRIVE)
        self.assertEqual(conn.connected_email, "scdms-backup@psc.gov.vu")
        self.assertNotEqual(conn.refresh_token_encrypted, "rt")
        self.assertEqual(crypto_utils.decrypt(conn.refresh_token_encrypted), "rt")

    def test_disconnect_clears_tokens(self):
        CloudBackupConnection.objects.create(
            provider=CloudBackupConnection.Provider.ONEDRIVE, status=CloudBackupConnection.Status.CONNECTED,
            connected_email="scdms-backup@psc.gov.vu",
            access_token_encrypted=crypto_utils.encrypt("at"), refresh_token_encrypted=crypto_utils.encrypt("rt"))
        res = self.client.post("/api/backup/cloud/onedrive/disconnect/")
        self.assertEqual(res.status_code, 200)
        conn = CloudBackupConnection.objects.get(provider=CloudBackupConnection.Provider.ONEDRIVE)
        self.assertEqual(conn.status, CloudBackupConnection.Status.DISCONNECTED)
        self.assertEqual(conn.refresh_token_encrypted, "")


class OneDrivePushTaskTests(TestCase):
    def setUp(self):
        import tempfile
        self.dir = tempfile.mkdtemp()
        self.name = "scdms_backup_20261206_120000.zip"
        with open(os.path.join(self.dir, self.name), "wb") as f:
            f.write(b"backup bytes")
        p = mock.patch.dict(os.environ, {**_ENV, "BACKUP_DIR": self.dir,
                                         "BACKUP_ENCRYPTION_KEY": Fernet.generate_key().decode()})
        p.start()
        self.addCleanup(p.stop)
        self.conn = CloudBackupConnection.objects.create(
            provider=CloudBackupConnection.Provider.ONEDRIVE, status=CloudBackupConnection.Status.CONNECTED,
            connected_email="scdms-backup@psc.gov.vu",
            access_token_encrypted=crypto_utils.encrypt("old-at"),
            refresh_token_encrypted=crypto_utils.encrypt("old-rt"),
            token_expires_at=timezone.now() - timedelta(minutes=1),
        )

    def test_expired_token_is_refreshed_and_rotated_refresh_token_saved(self):
        from tracker.tasks import push_backup_to_onedrive
        with mock.patch.object(onedrive_backup, "refresh_access_token",
                               return_value={"access_token": "new-at", "refresh_token": "new-rt", "expires_in": 3600}), \
                mock.patch.object(onedrive_backup, "upload_backup_file") as up, \
                mock.patch.object(onedrive_backup, "delete_old_backups", return_value=0):
            push_backup_to_onedrive.apply(args=[self.name])
        self.assertEqual(up.call_args.args[0], "new-at")
        self.conn.refresh_from_db()
        self.assertEqual(crypto_utils.decrypt(self.conn.refresh_token_encrypted), "new-rt")
        self.assertIsNotNone(self.conn.last_pushed_at)

    def test_revoked_refresh_token_flags_needs_reconnect(self):
        from tracker.tasks import push_backup_to_onedrive
        with mock.patch.object(onedrive_backup, "refresh_access_token",
                               side_effect=onedrive_backup.OneDriveAuthError("revoked")), \
                mock.patch.object(onedrive_backup, "upload_backup_file") as up:
            push_backup_to_onedrive.apply(args=[self.name])
        up.assert_not_called()
        self.conn.refresh_from_db()
        self.assertEqual(self.conn.status, CloudBackupConnection.Status.NEEDS_RECONNECT)

    def test_google_push_does_not_touch_onedrive(self):
        from tracker.tasks import push_backup_to_cloud
        with mock.patch.object(onedrive_backup, "upload_backup_file") as up:
            push_backup_to_cloud.apply(args=[self.name])
        up.assert_not_called()
