#!/bin/sh
# Rebuild and restart SCDMS, reclaiming the image layers and build cache the
# rebuild makes obsolete. Every deploy once left its old layers behind with
# nothing clearing them, which ran the VM's root disk from ~50% to 81% used
# over time (2026-09 incident) before anyone noticed.
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

COMPOSE_FILES="-f docker-compose.yml"
if [ "${SCDMS_ENV:-prod}" = "prod" ]; then
  COMPOSE_FILES="$COMPOSE_FILES -f docker-compose.prod.yml"
fi

# Reclaim from an EXIT trap so it runs whether the deploy succeeded or failed.
# A failed build used to leave all its debris behind, because `set -e` meant
# the cleanup at the end was never reached: four consecutive failures on
# 2026-12-10 took the root disk from 57% to 95% with nothing clearing up
# after them.
#
# `docker image prune -f` removes dangling images, which is exactly what a
# rebuild orphans when it retags scdms-backend and friends. It deliberately
# does NOT take -a: that also deletes the tagged base images (python, node,
# nginx), and re-pulling those is the most fragile step of a deploy on this
# link — DNS hands back IPv6 addresses this host has no route to, so a pull
# fails perhaps one time in three, and a failed pull is a failed deploy.
reclaim() {
  rc=$?
  echo "Reclaiming space (deploy exit status ${rc})..."
  docker image prune -f || true
  docker builder prune -f || true
  df -h / | tail -1
  exit "$rc"
}
trap reclaim EXIT

sh scripts/sync-locale-bundles.sh

# Make sure the Quarto tarball is on disk before the build needs it. No-op
# once it is vendored; on a slow link it is far better to fail here, with the
# old containers still serving, than halfway through the image build.
sh scripts/fetch-quarto.sh

# Prune before building ONLY when the disk is genuinely tight. A build needs
# scratch space for pulled layers, and on a nearly-full disk it can fail
# before the reclaim ever runs (2026-09 incident) — but pruning on every
# deploy also throws away the cached layer holding Quarto, so each deploy had
# to re-download it. That turned any slow-link day into a failed deploy.
# Below the threshold the reclaim on exit is enough to keep the disk in check.
DISK_PCT="$(df --output=pcent / | tail -1 | tr -dc '0-9')"
PRUNE_THRESHOLD="${SCDMS_PRUNE_THRESHOLD:-75}"
if [ "${DISK_PCT:-100}" -ge "$PRUNE_THRESHOLD" ]; then
  echo "Disk at ${DISK_PCT}% (>= ${PRUNE_THRESHOLD}%) — pruning before build..."
  docker image prune -f
  docker builder prune -f
else
  echo "Disk at ${DISK_PCT}% — skipping the pre-build prune so the build cache survives."
fi

docker compose $COMPOSE_FILES build
docker compose $COMPOSE_FILES up -d

echo "Deploy complete."
docker compose $COMPOSE_FILES ps
