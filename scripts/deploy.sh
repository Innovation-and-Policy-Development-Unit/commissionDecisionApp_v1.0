#!/bin/sh
# Rebuild and restart SCDMS, with enough disk left to finish.
#
# Every deploy once left its old layers behind with nothing clearing them,
# which ran the VM's root disk from ~50% to 81% used over time (2026-09
# incident). The reclaim below fixed that. What it did not fix was a deploy
# that cannot possibly fit, and on 2026-12-16 that filled the root disk to
# 100% three times in one day — the last of them with PostgreSQL live on the
# same disk. See the pre-flight check for what the arithmetic actually is.
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

COMPOSE_FILES="-f docker-compose.yml"
if [ "${SCDMS_ENV:-prod}" = "prod" ]; then
  COMPOSE_FILES="$COMPOSE_FILES -f docker-compose.prod.yml"
fi

# Which services to build. Default is everything, but a tight disk only ever
# needs the backend: celery_worker and celery_beat build the same ./backend
# context into two more copies of the same ~3.2 GB image, and the API, the
# masking and the lodge reader all live in `backend`. Example:
#
#   SCDMS_BUILD_SERVICES=backend ./scripts/deploy.sh
#
BUILD_SERVICES="${SCDMS_BUILD_SERVICES:-}"

free_gb() { df -BG --output=avail / | tail -1 | tr -dc '0-9'; }
disk_pct() { df --output=pcent / | tail -1 | tr -dc '0-9'; }

# ── Pre-flight: refuse a deploy that cannot fit ────────────────────────────
# The old check looked at percent used and pruned if it was high. Percent says
# nothing about whether a build fits: on 2026-12-16 the disk was at 94%, the
# threshold fired, the prune freed 419 MB, and the build then ran the disk to
# zero anyway. What matters is gigabytes free against gigabytes needed.
#
# backend, celery_worker and celery_beat are ~3.2 GB each and the running
# containers keep the OLD copies pinned until `up -d` swaps them, so both
# generations are on disk at once. web is small. 2 GB of scratch on top for
# pulled layers and the export step.
BIG_GB="${SCDMS_IMAGE_GB:-3.2}"
SCRATCH_GB="${SCDMS_SCRATCH_GB:-2}"

needed_gb() {
  services="$1"
  [ -n "$services" ] || services="backend celery_worker celery_beat web"
  total=0
  for svc in $services; do
    case "$svc" in
      backend|celery_worker|celery_beat) each="$BIG_GB" ;;
      *) each="0.3" ;;
    esac
    total=$(awk -v t="$total" -v e="$each" 'BEGIN{printf "%.1f", t + e}')
  done
  awk -v t="$total" -v s="$SCRATCH_GB" 'BEGIN{printf "%.0f", t + s + 0.5}'
}

FREE_GB="$(free_gb)"
NEED_GB="$(needed_gb "$BUILD_SERVICES")"
echo "Disk: ${FREE_GB}G free, $(disk_pct)% used. This build needs about ${NEED_GB}G."

if [ "${FREE_GB:-0}" -lt "$NEED_GB" ]; then
  cat >&2 <<MSG

REFUSING TO BUILD: ${FREE_GB}G free, about ${NEED_GB}G needed.

Starting anyway would fill the root disk, which PostgreSQL also lives on.
Nothing has been changed and the site is still running.

To free space, most reclaimable first:

  docker builder prune -af     # all unused build cache. The -a matters:
                               # without it only dangling cache goes, which
                               # on 2026-12-16 was 419 MB of 13.65 GB.
  docker image prune -f        # dangling images
  sudo journalctl --vacuum-size=200M
  docker volume prune -f       # ONLY volumes no container uses

Or build just the backend, which needs far less:

  SCDMS_BUILD_SERVICES=backend $0

MSG
  exit 1
fi

sh scripts/sync-locale-bundles.sh

# Make sure the Quarto tarball is on disk before the build needs it. No-op
# once it is vendored; on a slow link it is far better to fail here, with the
# old containers still serving, than halfway through the image build.
sh scripts/fetch-quarto.sh

# Reclaim from an EXIT trap so it runs whether the deploy succeeded or failed.
# A failed build used to leave all its debris behind, because `set -e` meant
# the cleanup at the end was never reached: four consecutive failures on
# 2026-12-10 took the root disk from 57% to 95% with nothing clearing up.
#
# `docker image prune -f` removes dangling images, which is exactly what a
# rebuild orphans when it retags scdms-backend and friends. It deliberately
# does NOT take -a: that also deletes the tagged base images (python, node,
# nginx), and re-pulling those is the most fragile step of a deploy on this
# link — DNS hands back IPv6 addresses this host has no route to, so a pull
# fails perhaps one time in three, and a failed pull is a failed deploy.
#
# The build cache is deliberately NOT pruned after a failure. It is what makes
# the retry quick, and throwing it away turned each of 2026-12-16's failures
# into a cold rebuild of pip and apt.
reclaim() {
  rc=$?
  echo "Reclaiming space (deploy exit status ${rc})..."
  docker image prune -f || true
  if [ "$rc" -eq 0 ]; then
    echo "Deploy succeeded — keeping the build cache for the next one."
  else
    cat >&2 <<MSG

Deploy FAILED (status ${rc}). The build cache has been kept, so a retry is warm.
The old containers are still serving unless 'up -d' had already run.

If this was a disk failure, recover in stages rather than re-running deploy.sh:

  docker builder prune -af
  df -h /
  cd $ROOT && docker compose $COMPOSE_FILES build backend
  cd $ROOT && docker compose $COMPOSE_FILES up -d

MSG
  fi
  df -h / | tail -1
  exit "$rc"
}
trap reclaim EXIT

# shellcheck disable=SC2086
docker compose $COMPOSE_FILES build $BUILD_SERVICES
# shellcheck disable=SC2086
docker compose $COMPOSE_FILES up -d

# ── Did the containers actually swap? ──────────────────────────────────────
# `up -d` only recreates a container whose image changed. Build one service
# and the others keep running their old image, which on 2026-12-16 left the
# new frontend talking to a four-hour-old backend: the lodge form offered to
# read a scan through an endpoint that did not exist yet. Say so plainly
# rather than printing "Deploy complete" over it.
stale=""
for svc in backend celery_worker celery_beat web; do
  running="$(docker compose $COMPOSE_FILES ps -q "$svc" 2>/dev/null | head -1)"
  [ -n "$running" ] || continue
  running_img="$(docker inspect -f '{{.Image}}' "$running" 2>/dev/null)"
  latest_img="$(docker image inspect -f '{{.Id}}' "scdms-${svc}:latest" 2>/dev/null || true)"
  if [ -n "$latest_img" ] && [ "$running_img" != "$latest_img" ]; then
    stale="$stale $svc"
  fi
done

if [ -n "$stale" ]; then
  echo
  echo "WARNING: still running an older image:${stale}"
  echo "The deploy is PARTIAL — these services did not swap."
  echo "  cd $ROOT && docker compose $COMPOSE_FILES build${stale}"
  echo "  cd $ROOT && docker compose $COMPOSE_FILES up -d"
else
  echo "Deploy complete — every service is on its newest image."
fi

docker compose $COMPOSE_FILES ps
