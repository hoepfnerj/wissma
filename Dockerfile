# wissma – single container (FastAPI + uvicorn, SQLite in /app/data)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    WISSMA_TZ=Europe/Berlin

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY static ./static

# Run as an unprivileged user; database + admin token live in the volume.
RUN useradd --system --uid 1000 --home /app wissma \
    && mkdir -p /app/data && chown wissma:wissma /app/data
USER wissma
VOLUME ["/app/data"]

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/', timeout=2)" || exit 1

# Exactly ONE worker: the live lesson state is kept in memory.
# --proxy-headers: correct client scheme/host when running behind Caddy.
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", \
     "--workers", "1", "--proxy-headers", "--forwarded-allow-ips", "*"]
