# OTT monitor in ONE image (D-117): Postgres, the API, the worker (Chrome with Widevine on Xvfb, PulseAudio, ffmpeg)
# and the UI (nginx on :3000, /api and /evidence forwarded to the API on :5000). The three-container setup
# (backend/docker-compose.yml, D-99) stays as it is; this is the one-file way to hand it over.
# Build from poc/:  docker build -f allinone/Dockerfile -t ott-monitor-all .
# Run: see README "Commands" (env file, ports, volumes).

# ---- UI: build the React app once
FROM node:22.11.0-slim AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- everything else
FROM mcr.microsoft.com/playwright/python:v1.49.1-noble

RUN apt-get update \
 && apt-get install -y --no-install-recommends xvfb pulseaudio ffmpeg postgresql nginx \
 && rm -rf /var/lib/apt/lists/* /etc/nginx/sites-enabled/default

WORKDIR /app
COPY backend/requirements.txt backend/requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt
# Google Chrome stable, not the bundled Chromium: Chromium has no Widevine, so DRM streams fail.
RUN python -m playwright install chrome

COPY backend/entrypoint.sh ./
COPY backend/config ./config
COPY backend/monitor ./monitor
COPY backend/api ./api
COPY backend/migrations ./migrations
COPY backend/tests ./tests
COPY --from=ui /ui/dist /app/ui
COPY allinone/nginx.conf /etc/nginx/nginx.conf
COPY allinone/start.sh /start.sh
# Windows checkouts may carry CRLF line endings: a shell script with them does not start.
RUN sed -i 's/\r$//' /start.sh entrypoint.sh \
 && chmod 755 /start.sh entrypoint.sh \
 && mkdir -p runs secrets && chown -R pwuser:pwuser /app

EXPOSE 3000 5000
# Database, run evidence and login sessions live outside the image (CLAUDE.md Safety 8): mount a volume on each.
VOLUME ["/var/lib/postgresql/data", "/app/runs", "/app/secrets"]
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/healthz', timeout=5)"
CMD ["/start.sh"]
