"""The backend serves the API only; the UI runs on its own (poc/frontend, :3000)."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from api.app import app as dash_app  # noqa: E402


def test_root_is_a_json_note_not_the_ui() -> None:
    r = TestClient(dash_app).get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/json")
    assert "<html" not in r.text.lower()


def test_unknown_paths_are_json_404_not_the_ui() -> None:
    for path in ("/runs", "/assets/index.js", "/api/no-such-thing"):
        r = TestClient(dash_app).get(path)
        assert r.status_code == 404, path
        assert r.headers["content-type"].startswith("application/json"), path
