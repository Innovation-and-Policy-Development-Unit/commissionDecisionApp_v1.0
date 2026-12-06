# Microsoft 365 OneDrive cloud backup push

Backups (`scdms_backup_<timestamp>.zip`) can be copied automatically to the
OneDrive of a Microsoft 365 account in the government's own tenant. The
manual "Run Backup Now" button and every scheduled backup both trigger it once
a connection is active. Each file is **encrypted on the SCDMS server first**
(`BACKUP_ENCRYPTION_KEY`, `*.zip.enc`, see `deployment-backup-encryption.md`),
so OneDrive only ever holds ciphertext, and nothing is uploaded if that key is
missing.

This replaces MEGA, and is the intended replacement for the Google Drive copy:
the backups then sit in a government-managed account instead of a Gmail one.

## One-time setup: app registration (tenant administrator)

Someone with the Application Administrator role in the government's Microsoft
Entra ID tenant does this once:

1. [Entra admin centre](https://entra.microsoft.com) → **Identity →
   Applications → App registrations → New registration**.
   - Name: `SCDMS Backup`
   - Supported account types: **Accounts in this organizational directory
     only (single tenant)**
   - Redirect URI: platform **Web**,
     `https://scdms.psc.gov.vu/api/backup/cloud/onedrive/callback/`
2. On the app's **Overview** page, note the **Application (client) ID** and
   the **Directory (tenant) ID**.
3. **Certificates & secrets → New client secret**. Note the secret **Value**
   (shown once). Record its expiry date: when it expires, backups stop
   pushing until a new secret is put in `.env`.
4. **API permissions → Add a permission → Microsoft Graph → Delegated
   permissions**: `Files.ReadWrite`, `User.Read`, `offline_access`. Then
   **Grant admin consent** for the tenant (needed where users cannot consent
   to apps themselves, which is usual in government tenants).

The permissions are delegated: SCDMS acts as the account that connects and
can only reach that account's own OneDrive, not anyone else's files.

## Backup account

Use a dedicated mailbox for backups, e.g. `scdms-backup@psc.gov.vu`, rather
than an officer's personal account. It needs a OneDrive licence. Keep its
password in the office's password vault. Multi-factor sign-in is fine: it is
only needed when connecting.

## Environment variables

Add to `.env` on the server, then restart the backend and Celery worker:

```env
MS365_TENANT_ID=<Directory (tenant) ID>
MS365_CLIENT_ID=<Application (client) ID>
MS365_CLIENT_SECRET=<client secret Value>
MS365_REDIRECT_URI=https://scdms.psc.gov.vu/api/backup/cloud/onedrive/callback/
```

The stored sign-in tokens are encrypted at rest with
`BACKUP_CLOUD_ENCRYPTION_KEY`, as for Google Drive.

## Using it

**Administration → Backup & Restore → Cloud Backup — Microsoft 365 OneDrive**
→ **Connect OneDrive**, and sign in as the backup account. From then on every
backup is copied to a "SCDMS Backups" folder in that account's OneDrive, and
files older than the backup retention period are removed there too.

Once a OneDrive backup has pushed successfully, disconnect Google Drive on the
same page so backups stop going to Gmail. Files already in Google Drive stay
there until deleted by hand.

If the connection shows **Needs reconnect** (the backup account's password was
reset, the client secret expired, or access was revoked), click Disconnect and
connect again.
