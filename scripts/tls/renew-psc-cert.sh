#!/usr/bin/env bash
# Unattended renewal check for the scdms.psc.gov.vu certificate. Safe to run
# daily from cron: certbot does nothing until the cert is within 30 days of
# expiry. Needs the CNAME delegation + cf.ini described in
# psc-acme-auth-hook.sh and docs/deployment-tls.md.
#
# This script NEVER touches the running stack. After a renewal, nginx must be
# reloaded to serve the new cert; by default the script only tells you so
# (and keeps telling you on every run until it's done). Set
# PSC_RELOAD_NGINX=1 to have it run `nginx -t && nginx -s reload` itself.
set -uo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STATE_DIR="${PSC_ACME_STATE_DIR:-/opt/scdms/.certbot-tmp}"
CERT_NAME="scdms.psc.gov.vu"
FULLCHAIN="$STATE_DIR/config/live/$CERT_NAME/fullchain.pem"
WEB_CONTAINER="${PSC_WEB_CONTAINER:-scdms-web-1}"
WARN_DAYS="${PSC_WARN_DAYS:-14}"

say() { echo "$(date -Iseconds) $*"; }
fp() { openssl x509 -in "$1" -noout -fingerprint -sha256 2>/dev/null; }

before=$(fp "$FULLCHAIN")
certbot renew --cert-name "$CERT_NAME" \
  --config-dir "$STATE_DIR/config" --work-dir "$STATE_DIR/work" --logs-dir "$STATE_DIR/logs" \
  --manual-auth-hook "$DIR/psc-acme-auth-hook.sh" \
  --manual-cleanup-hook "$DIR/psc-acme-cleanup-hook.sh" \
  --no-random-sleep-on-renew
rc=$?
[ $rc -eq 0 ] || say "ERROR: certbot renew exited $rc"

after=$(fp "$FULLCHAIN")
[ "$before" != "$after" ] && say "RENEWED: new certificate on disk"

# Is the cert nginx is actually serving the one on disk?
served=$(echo | openssl s_client -connect 127.0.0.1:443 -servername "$CERT_NAME" 2>/dev/null \
         | openssl x509 -noout -fingerprint -sha256 2>/dev/null)
if [ -n "$served" ] && [ "$served" != "$after" ]; then
  if [ "${PSC_RELOAD_NGINX:-0}" = "1" ]; then
    say "reloading nginx in $WEB_CONTAINER"
    docker exec "$WEB_CONTAINER" nginx -t && docker exec "$WEB_CONTAINER" nginx -s reload \
      && say "nginx reloaded" || { say "ERROR: nginx reload failed"; rc=1; }
  else
    say "ACTION NEEDED: nginx is serving an older cert. Run: docker exec $WEB_CONTAINER nginx -t && docker exec $WEB_CONTAINER nginx -s reload"
  fi
fi

end=$(openssl x509 -in "$FULLCHAIN" -noout -enddate | cut -d= -f2)
days=$(( ( $(date -d "$end" +%s) - $(date +%s) ) / 86400 ))
say "certificate expires in $days days ($end)"
[ "$days" -lt "$WARN_DAYS" ] && { say "WARNING: under $WARN_DAYS days left"; rc=1; }
exit $rc
