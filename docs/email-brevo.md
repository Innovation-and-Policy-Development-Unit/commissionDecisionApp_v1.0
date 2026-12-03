# Email with Brevo (SMTP)

SCDMS sends all email — notifications, one-time login codes, DG approval links,
temporary passwords — over plain SMTP through `DynamicEmailBackend`. Production
relays through [Brevo](https://www.brevo.com). There is no vendor SDK and no
API key in `.env`: the relay credentials live in **Administration → System
config → Email Server (SMTP)** and are stored in the database.

Brevo's free plan allows 300 emails a day. Check
[their pricing page](https://www.brevo.com/pricing/) for the current limit.

## 1. Set up Brevo

1. Create an account. Under **Settings → SMTP & API**, note the **SMTP login**
   (your account email, or an `…@smtp-brevo.com` address, depending on when the
   account was created) and generate an **SMTP key**. The key is the password;
   an API key or your account password will not work.
2. **Authenticate the sending domain** (Settings → Senders & IPs → Domains).
   Brevo shows the DNS records to publish: SPF/DKIM and a verification record.
   `psc.gov.vu` is managed by DCDT, so they have to add them. Until the domain
   is authenticated, mail from it is likely to be rejected or sent to spam.
3. Add the From address (for example `no-reply@scdms.psc.gov.vu`) under
   Settings → Senders & IPs → Senders.

## 2. Enter it in SCDMS

Administration → System config → Email Server (SMTP):

| Field | Value |
|---|---|
| SMTP Host | `smtp-relay.brevo.com` (port 2525 if 587 is blocked) |
| SMTP Port | `587` |
| SMTP User | the SMTP login Brevo shows |
| SMTP Password | the SMTP key |
| Use TLS | on (STARTTLS) |
| Use SSL | off |
| Default From Email | `SCDMS <no-reply@scdms.psc.gov.vu>` |

Send a test email from the same screen. Once an SMTP password is saved there,
those settings win over any `SMTP_*` variables in `.env`.

Or from the server:

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml exec backend \
  python manage.py send_test_email you@example.com
```

## Things to know

- **Mailpit is not a relay.** The compose default `SMTP_HOST=mailpit` is a dev
  mail catcher: mail sent there is never delivered. If production points at it,
  the backend logs `EMAIL_GOES_NOWHERE` and the diagnostics report
  `mail_goes_nowhere: true`. Enter the real relay before relying on email.
- **The 300/day cap counts every email**, including login codes. If the limit is
  reached, mail stops until the next day — see the Brevo dashboard for the day's
  count.
- **What Brevo sees:** recipient addresses, names, submission titles and
  reference numbers in status emails, one-time codes and approval links.
