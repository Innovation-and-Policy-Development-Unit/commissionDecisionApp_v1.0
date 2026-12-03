# Production TLS / HTTPS

The default `docker compose up` stack serves **HTTP only** on port 80 (via the `web` Nginx container). For production you **must** terminate TLS before traffic reaches users.

Choose one approach:

## Option A — External reverse proxy (recommended)

Run **Caddy**, **Nginx**, or a cloud load balancer in front of Docker. The proxy handles Let's Encrypt and forwards to the app.

| Proxy | TLS | Upstream |
|-------|-----|----------|
| Caddy | Automatic HTTPS | `http://127.0.0.1:8080` (or `WEB_PORT`) |
| Nginx on host | Certbot on host | `http://127.0.0.1:8080` |
| AWS ALB / Azure App Gateway | Managed certs | Target group → `web:80` |

**Example Caddyfile** (host install, app on `localhost:8080`):

```caddy
scdms.psc.gov.vu {
    reverse_proxy localhost:8080
}
```

Set in `.env`:

```env
DJANGO_ALLOWED_HOSTS=scdms.psc.gov.vu
CORS_ALLOWED_ORIGINS=https://scdms.psc.gov.vu
SECURE_SSL_REDIRECT=true
SESSION_COOKIE_SECURE=true
CSRF_COOKIE_SECURE=true
```

The proxy must send `X-Forwarded-Proto: https` (Caddy and Nginx do this by default). Django uses this for secure cookies and redirects.

## Option B — Certbot sidecar (Docker Compose overlay)

Use the production overlay when the public hostname points at this server:

```bash
# 1. Set domain and email in .env
DOMAIN=scdms.psc.gov.vu
CERTBOT_EMAIL=admin@psc.gov.vu

# 2. First certificate (interactive, once)
docker compose -f docker-compose.yml -f docker-compose.prod.yml run --rm certbot certonly \
  --webroot -w /var/www/certbot \
  -d "$DOMAIN" \
  --email "$CERTBOT_EMAIL" \
  --agree-tos --no-eff-email

# 3. Start stack with TLS
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d
```

Files:

- `docker-compose.prod.yml` — Certbot renewal sidecar + TLS volume mounts on `web`
- `frontend/nginx-docker-ssl.conf` — Nginx listens on 443 with certificates under `/etc/letsencrypt`

Renewal runs automatically in the `certbot` service (every 12 hours, renew when due).

## What we do **not** do in dev

- Do not expose PostgreSQL or Redis ports publicly.
- Do not commit `.env`, certificates, or `email_*.txt` drafts.
- Local development stays on `http://localhost:8080` without TLS.

## Verify HTTPS

```bash
curl -I https://your-domain/
```

Confirm `Strict-Transport-Security` after enabling TLS in Nginx (`nginx-docker-ssl.conf` uncomments the HSTS header).

## scdms.psc.gov.vu — automated renewal via CNAME delegation

The production cert for `scdms.psc.gov.vu` lives in `/opt/scdms/.certbot-tmp/config` (mounted into `web` at `/etc/letsencrypt-psc`). The public `psc.gov.vu` zone is run by DCDT, so we cannot automate TXT records there directly. Instead DCDT adds **one permanent CNAME**, and the challenge TXT is written to our own Cloudflare zone:

```
_acme-challenge.scdms.psc.gov.vu   CNAME   scdms-psc-acme.ipdu.work
```

A CNAME cannot coexist with other records at the same name, so any old TXT at `_acme-challenge.scdms.psc.gov.vu` must be deleted first.

**Why a dedicated target name:** `_acme-challenge.scdms.ipdu.work` is already used by the ipdu.work cert's Cloudflare automation; sharing it would let the two renewals collide.

The hooks need `curl` and `jq` on the host (`apt-get install jq`).

**Files** (`scripts/tls/`):

| File | Role |
|------|------|
| `psc-acme-auth-hook.sh` | Checks the CNAME is live, then creates the TXT at the target via the Cloudflare API. Fails fast with a clear message if the CNAME is missing. |
| `psc-acme-cleanup-hook.sh` | Deletes the TXT records the auth hook created (best effort). |
| `renew-psc-cert.sh` | Runs `certbot renew` with those hooks, reports expiry, and flags when nginx is serving an older cert than the one on disk. |
| `test-psc-acme-hooks.sh` | Offline test (stubbed `curl`); run it after any change. |

**One-time setup**

1. DCDT deletes the TXT and adds the CNAME above (verify: `dig +short CNAME _acme-challenge.scdms.psc.gov.vu`).
2. Create a Cloudflare API token with **Zone → DNS → Edit on `ipdu.work` only**, and store it as the file below. Never commit it or paste it into chat.
   ```bash
   install -m 600 /dev/null /opt/scdms/.certbot-tmp/cf.ini
   printf 'dns_cloudflare_api_token = <token>\n' > /opt/scdms/.certbot-tmp/cf.ini
   ```
3. Test the full flow against Let's Encrypt staging (issues nothing real):
   ```bash
   certbot renew --cert-name scdms.psc.gov.vu --dry-run \
     --config-dir /opt/scdms/.certbot-tmp/config --work-dir /opt/scdms/.certbot-tmp/work \
     --logs-dir /opt/scdms/.certbot-tmp/logs \
     --manual-auth-hook /opt/scdms/scripts/tls/psc-acme-auth-hook.sh \
     --manual-cleanup-hook /opt/scdms/scripts/tls/psc-acme-cleanup-hook.sh
   ```
4. Schedule it. The VM's egress is unreliable between about 5pm and 8am Efate, so run midday Efate (01:00 UTC). It is a no-op until the cert is within 30 days of expiry.
   ```
   0 1 * * * /opt/scdms/scripts/tls/renew-psc-cert.sh >> /home/administrator/logs/psc_cert_renew.log 2>&1
   ```

**After a renewal** nginx must reload to serve the new cert. By default the script only prints the exact `docker exec ... nginx -s reload` command (on every run until done). Set `PSC_RELOAD_NGINX=1` in the cron line to let it reload itself (`nginx -t` runs first).

**Alerting:** `renew-psc-cert.sh` exits non-zero if renewal fails or fewer than 14 days remain; check `psc_cert_renew.log` periodically.
