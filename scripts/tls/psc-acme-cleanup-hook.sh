#!/usr/bin/env bash
# certbot --manual-cleanup-hook: remove the TXT records the auth hook created.
# Best effort: a failed delete is logged but never fails the renewal.
set -uo pipefail

STATE_DIR="${PSC_ACME_STATE_DIR:-/opt/scdms/.certbot-tmp}"
CF_INI="${PSC_ACME_CF_INI:-$STATE_DIR/cf.ini}"
RECORDS_FILE="$STATE_DIR/cf-records.txt"
LOG="$STATE_DIR/poll.log"
API="https://api.cloudflare.com/client/v4"

log() { echo "$(date -Iseconds) [cleanup] $*" >> "$LOG"; }

[ -s "$RECORDS_FILE" ] || { log "nothing to clean up"; exit 0; }
TOKEN=$(sed -n 's/^[[:space:]]*dns_cloudflare_api_token[[:space:]]*=[[:space:]]*//p' "$CF_INI" 2>/dev/null | head -n1 | tr -d '[:space:]')
[ -n "$TOKEN" ] || { log "no token, leaving records in $RECORDS_FILE"; exit 0; }

while read -r zone_id rec_id; do
  [ -n "$zone_id" ] && [ -n "$rec_id" ] || continue
  ok=$(curl -sS -m 30 -X DELETE -H "Authorization: Bearer $TOKEN" \
        "$API/zones/$zone_id/dns_records/$rec_id" | jq -r '.success' 2>/dev/null)
  log "delete $rec_id -> ${ok:-error}"
done < "$RECORDS_FILE"
: > "$RECORDS_FILE"
exit 0
