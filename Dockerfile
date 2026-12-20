# wissma – single container (FastAPI + uvicorn, SQLite in /app/data)

# Stage 1: bundle the TypeScript front end (web/src -> static/js)
FROM node:26-slim AS web
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web ./web
RUN npx tsc --noEmit -p web && node web/build.mjs --minify

# Stage 2: the application
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    WISSMA_TZ=Europe/Berlin

WORKDIR /app
COPY requirements.lock .
RUN pip install -r requirements.lock

COPY app ./app
COPY static ./static
COPY --from=web /build/static/js ./static/js

# Run as an unprivileged user; database + admin token live in the volume.
RUN useradd --system --uid 1000 --home /app wissma \
    && mkdir -p /app/data && chown wissma:wissma /app/data
USER wissma
VOLUME ["/app/data"]

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/', timeout=2)" || exit 1

# Exactly ONE worker: the live lesson state is kept in memory.
# --proxy-headers: client IP/scheme from Caddy, but ONLY if the connection comes
# from a trusted proxy (loopback / private Docker networks). Never "*": otherwise
# anyone could forge X-Forwarded-For and dodge the per-IP brute-force limits.
# Override with WISSMA_TRUSTED_PROXIES (comma separated IPs/CIDRs).
ENV WISSMA_TRUSTED_PROXIES="127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"
CMD exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 \
    --workers 1 --ws-max-size 65536 --ws-ping-interval 20 --ws-ping-timeout 20 \
    --proxy-headers --forwarded-allow-ips "$WISSMA_TRUSTED_PROXIES"
