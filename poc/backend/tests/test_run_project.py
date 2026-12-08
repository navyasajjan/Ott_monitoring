"""A run belongs to its target's project; catalogue runs (sweep-, title-, search-) to the catalogue target's (aha).
Before: title- and search- runs (Run a title from the Catalogue, Pick titles) were in no project and missing from History."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")
from api.routes.flows import _run_project  # noqa: E402
from monitor import sweep  # noqa: E402

PROJECTS = {sweep.TARGET: "aha", "apple-bipbop-16x9": "test-streams"}


@pytest.mark.parametrize("target,project", [
    ("sweep-172940", "aha"), ("title-178520", "aha"), ("search-boyfriend", "aha"), (sweep.TARGET, "aha"),
    ("lab-black", "test-streams"), ("apple-bipbop-16x9", "test-streams"), ("unknown", None)])
def test_run_project(target: str, project: str | None) -> None:
    assert _run_project(target, PROJECTS) == project
