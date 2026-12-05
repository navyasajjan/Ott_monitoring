"""Audit #28 and #36: refused form values are explained in plain words; the catalogue page shows the real window."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from monitor.dashboard.app import app as dash_app  # noqa: E402
from tests.test_security import UI, env  # noqa: E402,F401  (same fixture: own runs/, test targets)



def test_a_refused_value_is_explained_in_plain_words(env: Path) -> None:
    c = TestClient(dash_app, headers=UI)
    r = c.put("/api/projects/test-streams/settings", json={"min_interval_min": 4})
    assert r.status_code == 422 and r.json()["detail"] == "Minimum interval (minutes) must be at least 5"
    r = c.put("/api/projects/test-streams/settings", json={})
    assert r.json()["detail"] == "Minimum interval (minutes) is required"


def test_the_catalogue_page_gets_the_real_play_window(env: Path) -> None:
    from monitor import sweep
    assert TestClient(dash_app).get("/api/sweep").json()["window_s"] == sweep.WINDOW_S
