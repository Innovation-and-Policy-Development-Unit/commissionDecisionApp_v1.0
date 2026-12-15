#!/bin/sh
# Fetch the Quarto release tarball into backend/vendor/ so image builds don't
# depend on GitHub being fast. Resumable and idempotent: a complete, valid
# file is left alone and a partial one is continued.
#
# Why this exists: backend/Dockerfile needs a ~128 MB Quarto release asset.
# On this server GitHub's release CDN drops to a few kB/s for much of the day
# (measured 6 kB/s against 380 kB/s from deb.debian.org), where `wget` gives
# up with exit 4 and takes the whole deploy down with it — while the Debian
# packages in the same layer download fine. Pulling it once, out of band and
# resumably, takes it off the deploy's critical path.
#
# Keep QUARTO_VERSION in step with backend/Dockerfile.
set -e

QUARTO_VERSION="${QUARTO_VERSION:-1.6.42}"
ATTEMPTS="${ATTEMPTS:-40}"
RETRY_WAIT="${RETRY_WAIT:-30}"

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST_DIR="$ROOT/backend/vendor"
TARBALL="quarto-${QUARTO_VERSION}-linux-amd64.tar.gz"
DEST="$DEST_DIR/$TARBALL"
URL="https://github.com/quarto-dev/quarto-cli/releases/download/v${QUARTO_VERSION}/${TARBALL}"

# A truncated download is worse than none: the build would untar garbage.
# Listing the archive is the cheapest end-to-end integrity check we have.
valid() {
    [ -s "$1" ] && tar -tzf "$1" >/dev/null 2>&1
}

mkdir -p "$DEST_DIR"

if valid "$DEST"; then
    echo "Quarto ${QUARTO_VERSION} already vendored: $DEST ($(du -h "$DEST" | cut -f1))"
    exit 0
fi

echo "Fetching Quarto ${QUARTO_VERSION}"
echo "  from $URL"
echo "  to   $DEST"
echo "This link is often very slow; the download resumes, so interruptions are not wasted."

attempt=1
while [ "$attempt" -le "$ATTEMPTS" ]; do
    # -C - resumes from whatever is already in the .part file.
    # --speed-time/--speed-limit abort a stalled transfer rather than hanging
    # forever, which is exactly where wget failed inside the build.
    if curl -fL \
            --retry 5 --retry-all-errors \
            --connect-timeout 30 \
            --speed-time 120 --speed-limit 1024 \
            -C - -o "$DEST.part" "$URL"; then
        mv "$DEST.part" "$DEST"
        break
    fi
    got=0
    [ -f "$DEST.part" ] && got=$(wc -c < "$DEST.part")
    echo "  attempt ${attempt}/${ATTEMPTS} stalled at ${got} bytes; retrying in ${RETRY_WAIT}s"
    attempt=$((attempt + 1))
    sleep "$RETRY_WAIT"
done

if ! valid "$DEST"; then
    echo "Could not download a complete Quarto tarball." >&2
    echo "Re-run this script when the link is better; it resumes where it stopped." >&2
    exit 1
fi

echo "Vendored Quarto ${QUARTO_VERSION}: $DEST ($(du -h "$DEST" | cut -f1))"
