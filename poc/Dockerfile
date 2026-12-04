# OTT monitor POC: Chrome (with Widevine DRM) on Xvfb, PulseAudio null sink, ffmpeg.
# Build:  docker build -t ott-monitor-poc .
# Run:    see CLAUDE.md "Commands" (needs --shm-size=1g and the runs/ + secrets/ volumes)
FROM mcr.microsoft.com/playwright/python:v1.49.1-noble

RUN apt-get update \
 && apt-get install -y --no-install-recommends xvfb pulseaudio ffmpeg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Google Chrome stable, not the bundled Chromium: Chromium has no Widevine, so DRM streams fail.
# The base image has no playwright command; it comes with the pip install above.
RUN python -m playwright install chrome
COPY check.py sweep.py inject.py targets.yaml app_map.yaml entrypoint.sh ./
COPY monitor ./monitor
RUN chmod 755 entrypoint.sh && mkdir -p runs secrets && chown -R pwuser:pwuser /app

USER pwuser
ENTRYPOINT ["./entrypoint.sh"]
CMD ["python", "check.py"]
