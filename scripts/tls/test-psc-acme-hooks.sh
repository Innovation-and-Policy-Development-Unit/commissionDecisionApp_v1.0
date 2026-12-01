#!/usr/bin/env bash
# Offline test for the PSC ACME hooks: stubs curl, so no network or real token.
set -uo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
mkdir -p "$T/bin" "$T/state"
fail=0; ok() { echo "PASS $1"; }; bad() { echo "FAIL $1"; fail=1; }

# Stub curl: behaviour driven by $STUB_CNAME / $STUB_CF_OK; logs every call.
cat > "$T/bin/curl" <<'STUB'
#!/usr/bin/env bash
args="$*"; echo "$args" >> "$STUB_LOG"
case "$args" in
  *"type=CNAME"*) [ -n "${STUB_CNAME:-}" ] && echo "{\"Answer\":[{\"type\":5,\"data\":\"$STUB_CNAME.\"}]}" || echo '{}' ;;
  *"type=TXT"*)   echo "{\"Answer\":[{\"type\":16,\"data\":\"\\\"$CERTBOT_VALIDATION\\\"\"}]}" ;;
  *"/zones?name="*) echo '{"result":[{"id":"zone123"}]}' ;;
  *"-X POST"*"/dns_records"*) [ "${STUB_CF_OK:-1}" = 1 ] && echo '{"success":true,"result":{"id":"rec456"}}' || echo '{"success":false,"errors":[{"code":9109}]}' ;;
  *"-X DELETE"*) echo '{"success":true}' ;;
esac
STUB
chmod +x "$T/bin/curl"
export PATH="$T/bin:$PATH" STUB_LOG="$T/calls.log"
export PSC_ACME_STATE_DIR="$T/state" CERTBOT_DOMAIN=scdms.psc.gov.vu CERTBOT_VALIDATION=abc_123
printf 'dns_cloudflare_api_token = tok_secret\n' > "$T/state/cf.ini"; chmod 600 "$T/state/cf.ini"

# 1. happy path
STUB_CNAME=scdms-psc-acme.ipdu.work bash "$DIR/psc-acme-auth-hook.sh" 2>/dev/null \
  && grep -q '^zone123 rec456$' "$T/state/cf-records.txt" && ok "auth creates TXT, records id" || bad "auth happy path"
grep -q 'Authorization: Bearer tok_secret' "$T/calls.log" && ok "token sent as bearer" || bad "token header"
grep -q '"name":"scdms-psc-acme.ipdu.work"' "$T/calls.log" && grep -q '"content":"abc_123"' "$T/calls.log" \
  && ok "TXT name/content correct" || bad "TXT payload"

# 2. cleanup deletes and empties state
bash "$DIR/psc-acme-cleanup-hook.sh"
grep -q 'DELETE.*zones/zone123/dns_records/rec456' "$T/calls.log" && [ ! -s "$T/state/cf-records.txt" ] \
  && ok "cleanup deletes and clears state" || bad "cleanup"

# 3. CNAME missing -> fails fast, creates nothing
: > "$T/calls.log"
STUB_CNAME= bash "$DIR/psc-acme-auth-hook.sh" 2>/dev/null && bad "should fail without CNAME" || ok "fails without CNAME"
grep -q 'POST' "$T/calls.log" && bad "created record despite no CNAME" || ok "no record created without CNAME"

# 4. wrong CNAME target
STUB_CNAME=evil.example.com bash "$DIR/psc-acme-auth-hook.sh" 2>/dev/null && bad "wrong CNAME accepted" || ok "wrong CNAME rejected"

# 5. Cloudflare API error
STUB_CNAME=scdms-psc-acme.ipdu.work STUB_CF_OK=0 bash "$DIR/psc-acme-auth-hook.sh" 2>/dev/null && bad "API error ignored" || ok "Cloudflare error fails"

# 6. insecure token file perms
chmod 644 "$T/state/cf.ini"
STUB_CNAME=scdms-psc-acme.ipdu.work bash "$DIR/psc-acme-auth-hook.sh" 2>/dev/null && bad "loose perms accepted" || ok "loose cf.ini perms rejected"

# 7. cleanup with no state is a harmless no-op
rm -f "$T/state/cf-records.txt"; bash "$DIR/psc-acme-cleanup-hook.sh" && ok "cleanup no-op" || bad "cleanup no-op"

# the token must never be written to the log
grep -q tok_secret "$T/state/poll.log" 2>/dev/null && bad "token leaked to log" || ok "token not logged"
exit $fail
