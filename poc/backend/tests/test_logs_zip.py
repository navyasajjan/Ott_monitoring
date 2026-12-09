"""Reports > All logs (zip): every log of the project in the chosen period, nothing else."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from monitor import config, livewatch
from api.app import app
from api.routes import reports


def test_the_zip_has_the_periods_logs_only(pg, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(config, "RUNS", tmp_path)
    (tmp_path / "20261209-100000_myplex-stag").mkdir()
    (tmp_path / "20261209-100000_myplex-stag" / "log.txt").write_text("10:00:00  open the page\n")
    (tmp_path / "20261209-100000_myplex-stag" / "clip.webm").write_bytes(b"video")  # never in the zip
    (tmp_path / "jobs").mkdir()
    (tmp_path / "jobs" / "7.log").write_text("monitor run 3: Run now\n")
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "worker-2026-12-09.log").write_text("worker ready\n")
    (tmp_path / "logs" / "worker-2026-11-01.log").write_text("old\n")  # outside the period
    runs = [{"id": "20261209-100000_myplex-stag", "started_at": "2026-12-09T10:00:00"}]
    monkeypatch.setattr(reports, "_project_runs", lambda p: runs)
    monkeypatch.setattr(reports, "_monitor_runs", lambda p, lo, hi: [{"id": 3, "job_id": 7, "name": "Run now"}])
    wid = livewatch.start("aha", "myplex-stag")
    livewatch.log_line(wid, "myplex-stag", "checking: playing fine")
    r = TestClient(app).get("/api/projects/aha/export/logs.zip", params={"start": "2026-12-09", "end": "2026-12-31"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = sorted(z.namelist())
    assert names == ["README.txt", "checks/20261209-100000_myplex-stag.log", "daily/worker-2026-12-09.log",
                     "live-run/myplex-stag.log", "monitor-runs/run-3-Run now.log"]
    assert "checking: playing fine" in z.read("live-run/myplex-stag.log").decode()
    assert TestClient(app).get("/api/projects/aha/export/logs.zip", params={"start": "2026-12-09", "end": "2026-12-01"}).status_code == 422
