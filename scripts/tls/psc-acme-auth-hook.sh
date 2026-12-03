#!/usr/bin/env bash
# certbot --manual-auth-hook for scdms.psc.gov.vu using CNAME delegation.
#
# One-time DCDT setup (public psc.gov.vu zone):
#   _acme-challenge.scdms.psc.gov.vu  CNAME  scdms-psc-acme.ipdu.work
# Let's Encrypt follows the CNAME, so the challenge TXT goes in our own
# Cloudflare zone (ipdu.work) and no DCDT action is needed on renewal.
#
# Needs a Cloudflare API token limited to "Zone.DNS:Edit" on ipdu.work in
# $PSC_ACME_CF_INI (default /opt/scdms/.certbot-tmp/cf.ini, mode 600):
#   dns_cloudflare_api_token = <token>
set -euo pipefail

STATE_DIR="${PSC_ACME_STATE_DIR:-/opt/scdms/.certbot-tmp}"
CF_INI="${PSC_ACME_CF_INI:-$STATE_DIR/cf.ini}"
CF_ZONE="${PSC_ACME_CF_ZONE:-ipdu.work}"
TARGET="${PSC_ACME_TARGET:-scdms-psc-acme.ipdu.work}"
RECORDS_FILE="$STATE_DIR/cf-records.txt"
LOG="$STATE_DIR/poll.log"
API="https://api.cloudflare.com/client/v4"
DOH="https://1.1.1.1/dns-query"

log() { echo "$(date -Iseconds) [auth] $*" | tee -a "$LOG" >&2; }
die() { log "ERROR: $*"; exit 1; }

command -v jq >/dev/null 2>&1 || die "jq is required (apt-get install jq)"

: "${CERTBOT_DOMAIN:?CERTBOT_DOMAIN not set (run via certbot)}"
: "${CERTBOT_VALIDATION:?CERTBOT_VALIDATION not set (run via certbot)}"

[ -r "$CF_INI" ] || die "cannot read $CF_INI (see header for format)"
perms=$(stat -c %a "$CF_INI")
case "$perms" in
  600|400) ;;
  *) die "$CF_INI has mode $perms; run: chmod 600 $CF_INI" ;;
esac
TOKEN=$(sed -n 's/^[[:space:]]*dns_cloudflare_api_token[[:space:]]*=[[:space:]]*//p' "$CF_INI" | head -n1 | tr -d '[:space:]')
[ -n "$TOKEN" ] || die "no dns_cloudflare_api_token in $CF_INI"

cf() { # cf METHOD PATH [json-body]
  local method="$1" path="$2" body="${3:-}"
  local args=(-sS -m 30 -X "$method" -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json")
  [ -n "$body" ] && args+=(--data "$body")
  curl "${args[@]}" "$API$path"
}

# 1. Fail fast with a clear message if DCDT's CNAME is not in place yet.
cname=$(curl -sS -m 30 -H 'accept: application/dns-json' \
  "$DOH?name=_acme-challenge.${CERTBOT_DOMAIN}&type=CNAME" \
  | jq -r '[.Answer[]? | select(.type==5) | .data] | first // ""' | sed 's/\.$//')
[ "$cname" = "$TARGET" ] || die "_acme-challenge.${CERTBOT_DOMAIN} CNAME is '${cname:-<none>}', expected '$TARGET'. Ask DCDT to add the CNAME (and remove any TXT at that name)."

# 2. Create the TXT record at the delegated target.
zone_id=$(cf GET "/zones?name=$CF_ZONE" | jq -r '.result[0].id // empty')
[ -n "$zone_id" ] || die "Cloudflare zone '$CF_ZONE' not found / token lacks access"

body=$(jq -nc --arg n "$TARGET" --arg v "$CERTBOT_VALIDATION" '{type:"TXT",name:$n,content:$v,ttl:60}')
resp=$(cf POST "/zones/$zone_id/dns_records" "$body")
[ "$(echo "$resp" | jq -r '.success')" = "true" ] || die "Cloudflare create failed: $(echo "$resp" | jq -c '.errors')"
rec_id=$(echo "$resp" | jq -r '.result.id')
echo "$zone_id $rec_id" >> "$RECORDS_FILE"
log "created TXT $TARGET (record $rec_id) for $CERTBOT_DOMAIN"

# 3. Give it a moment to be visible; Let's Encrypt checks the authoritative
#    Cloudflare servers, so this is observability only and never fails.
for _ in $(seq 1 12); do
  seen=$(curl -sS -m 20 -H 'accept: application/dns-json' "$DOH?name=$TARGET&type=TXT" \
    | jq -r '.Answer[]?.data' 2>/dev/null | tr -d '"' || true)
  if echo "$seen" | grep -qxF "$CERTBOT_VALIDATION"; then log "TXT visible"; break; fi
  sleep 5
done
sleep 5
exit 0
