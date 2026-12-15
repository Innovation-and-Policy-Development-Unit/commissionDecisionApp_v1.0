FROM python:3.12-slim-bookworm AS builder

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

FROM python:3.12-slim-bookworm

WORKDIR /app

RUN groupadd -r scdms --gid=1001 && \
    useradd -r -g scdms --uid=1001 --no-create-home scdms && \
    mkdir -p /var/log/scdms /var/backups/scdms /var/scdms/media /app/logs /home/scdms/.cache && \
    chown -R scdms:scdms /var/log/scdms /var/backups/scdms /var/scdms/media /app/logs /home/scdms

USER root

# Quarto ships as a ~128 MB GitHub release asset. Prefer a copy vendored into
# backend/vendor/ by scripts/fetch-quarto.sh, and fall back to downloading it
# so a fresh clone still builds. On this server GitHub's release CDN drops to
# a few kB/s for much of the day, where the download times out and fails the
# whole deploy — the vendored copy takes that off the critical path. The
# version here must match scripts/fetch-quarto.sh.
ARG QUARTO_VERSION=1.6.42
# vendor/ holds a .gitkeep, so this COPY works even with no tarball present.
COPY vendor/ /tmp/quarto-vendor/
RUN apt-get update && apt-get install -y --no-install-recommends \
    wget ca-certificates \
    procps \
    tesseract-ocr \
    libmagic1 \
    fonts-crosextra-carlito \
    fonts-texgyre \
    && TARBALL="/tmp/quarto-vendor/quarto-${QUARTO_VERSION}-linux-amd64.tar.gz" \
    && if [ -s "$TARBALL" ]; then \
         echo "Quarto ${QUARTO_VERSION}: using vendored tarball"; \
       else \
         echo "Quarto ${QUARTO_VERSION}: no vendored tarball, downloading from GitHub"; \
         wget -q "https://github.com/quarto-dev/quarto-cli/releases/download/v${QUARTO_VERSION}/quarto-${QUARTO_VERSION}-linux-amd64.tar.gz" -O /tmp/quarto.tar.gz; \
         TARBALL=/tmp/quarto.tar.gz; \
       fi \
    && mkdir -p /opt/quarto \
    && tar -xzf "$TARBALL" -C /opt/quarto --strip-components=1 \
    && ln -sf /opt/quarto/bin/quarto /usr/local/bin/quarto \
    && ln -sf /opt/quarto/bin/tools/x86_64/typst /usr/local/bin/typst \
    && rm -rf /tmp/quarto.tar.gz /tmp/quarto-vendor \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

COPY --from=builder /usr/local /usr/local

# The copy above merges the builder's upgraded pip into the base image's older one and leaves the old
# pip-*.dist-info behind, so vulnerability scans report the old version (a false positive). Keep only
# the metadata that matches the pip actually installed.
RUN python -c "import glob,shutil,pip; keep='pip-%s.dist-info' % pip.__version__; [shutil.rmtree(d) for d in glob.glob('/usr/local/lib/python3.12/site-packages/pip-*.dist-info') if not d.endswith(keep)]"

# Verify Quarto can discover the Python (Jupyter) kernel used by Smart Reports.
# Non-fatal: a failure here only means Python-executed reports need attention.
RUN quarto check jupyter || echo "WARN: 'quarto check jupyter' failed — Smart Report rendering may need attention"

COPY . .
RUN sed -i 's/\r$//' docker-entrypoint.sh && chmod +x docker-entrypoint.sh && \
    chown -R scdms:scdms /app

EXPOSE 8000
# Quarto (Deno) writes its cache to $HOME/.cache/quarto — give the non-root user a writable home.
ENV HOME=/home/scdms
USER scdms
ENTRYPOINT ["sh", "./docker-entrypoint.sh"]
