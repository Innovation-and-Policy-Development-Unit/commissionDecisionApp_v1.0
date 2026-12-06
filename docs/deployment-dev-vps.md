# Development copy on the GoDaddy VPS

`opsc-scdms.org` runs a development copy of SCDMS on the GoDaddy VPS
that used to host production. It holds **the system only, with seeded dummy
data**. Production runs only on the government server at
`scdms.psc.gov.vu`.

Rules:

- Never restore a production backup here, and never type real case details in.
- Every secret in `.env.dev` is new; none is shared with production.
- No cloud backup connection (Google Drive and OneDrive are switched off).
- All email goes to Mailpit, never to a real inbox.
- Every page needs the development password, and search engines are told not
  to index it.

## DNS (GoDaddy)

| Type | Name | Value |
|---|---|---|
| A | `@` | VPS public IP |
| CNAME | `www` | `opsc-scdms.org` |
| TXT | `@` | `v=spf1 -all` |
| TXT | `_dmarc` | `v=DMARC1; p=reject` |

Remove any old A, MX or DKIM records left from the production setup. The two
TXT records stop anyone sending email that claims to come from the domain.

## First start

On the VPS, from the repository checkout:

```bash
cp .env.dev.example .env.dev        # then fill in new values
docker compose run --rm --no-deps caddy caddy hash-password --plaintext '<password>'
# put the hash in .env.dev as DEV_BASIC_AUTH_HASH='...'
docker compose --env-file .env.dev -f docker-compose.yml -f docker-compose.dev-vps.yml up -d --build
```

Firewall: allow only 22 (SSH), 80 and 443 inbound.

## Mailpit inbox

Mailpit listens on the VPS's loopback only. From your computer:

```bash
ssh -L 8025:127.0.0.1:8025 <user>@<vps-ip>
```

then open http://localhost:8025.

## Updating

```bash
git pull
docker compose --env-file .env.dev -f docker-compose.yml -f docker-compose.dev-vps.yml up -d --build
```
