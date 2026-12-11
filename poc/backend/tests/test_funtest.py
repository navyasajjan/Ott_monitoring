"""D-134 Functional testing: platform adapters and their safety, test generation, controlled parallel lanes with
recovery and abort (scale: 500 tests), the API (approval, rerun failed, abort/cancel), and one real Chrome run on the
built-in demo site (no network): it must find the 3 planted faults and pass everything else."""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from typing import Any

import pytest

from funtest import execute, generate, platforms, session, store
from monitor import config, db

NL = chr(10)


@pytest.fixture(autouse=True)
def _own_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "RUNS", tmp_path)  # screenshots and audit.jsonl stay out of the real runs/


# ---- platform adapters and safety ------------------------------------------------------------------------------

def test_platforms_load_from_yaml_with_defaults_and_limits() -> None:
    d = platforms.load("demo")
    assert d and d["demo"] and d["parallel"] == 4 and d["project"] == "test-streams"
    a = platforms.load("aha")
    assert a and not a["demo"] and a["parallel"] == 4 and a["forms"] is False and a["allow_playback"] is True and a["player"]["max_at_once"] == 1
    assert platforms.load("../etc/passwd") is None and platforms.load("no-such") is None
    assert {p["name"] for p in platforms.all_platforms("test-streams") if p["device"] == "web"} == {"demo"}


def test_a_platform_without_the_written_ok_is_locked() -> None:
    a = platforms.load("aha")
    assert platforms.why_not(a) is None  # aha team's written OK 2026-12-09 (D-135)
    assert "not approved" in (platforms.why_not({**a, "approved": False}) or "")
    assert platforms.why_not(platforms.load("demo")) is None
    assert "https" in (platforms.why_not({**a, "base_url": "http://x"}) or "")


def test_never_click_and_never_open_words() -> None:
    a = platforms.load("aha")
    for w in ("Play", "Watch now", "Subscribe", "Log out", "Rent", "Continue Watching"):
        assert platforms.blocked(a, w), w
    assert not platforms.blocked(a, "Movies")
    assert platforms.blocked_url(a, "https://falcon-stagweb.myplex.com/logout")
    assert not platforms.blocked_url(a, "https://falcon-stagweb.myplex.com/movies")


def test_demo_site_serves_pages_and_404() -> None:
    st, html = session.demo_page("/index.html")
    assert st == 200 and "<!--NAV-->" not in html and "Like" in html
    assert session.demo_page("/missing.html")[0] == 404
    assert session.demo_page("/../platforms.py")[0] == 404


# ---- generation -----------------------------------------------------------------------------------------------

def test_generate_skips_unsafe_things_and_keys_are_stable() -> None:
    a = platforms.load("aha")
    pages = [{"url": a["base_url"] + "/", "final_url": a["base_url"] + "/", "depth": 0, "error": None, "search": None, "video": True,
              "links": [{"href": a["base_url"] + "/movies", "name": "Movies"}, {"href": a["base_url"] + "/logout", "name": "Log out"}],
              "buttons": [{"name": "Play", "in_form": False}, {"name": "Show more", "in_form": False}],
              "forms": [{"index": 0, "role": "", "fields": 2}]}]
    t1, t2 = generate.generate(a, pages), generate.generate(a, pages)
    assert [t["key"] for t in t1] == [t["key"] for t in t2]
    names = " | ".join(t["name"] for t in t1)
    kinds = {t["kind"] for t in t1}
    assert "Show more" in names and "Play" not in names and "Log out" not in names
    assert "form" not in kinds and "player" not in kinds  # aha: forms false, playback false
    assert len({t["key"] for t in t1}) == len(t1)


# ---- controlled parallel execution (scale, recovery, abort) ---------------------------------------------------

class FakeCtx:
    def __init__(self, n: dict[str, int]) -> None:
        n["contexts"] += 1

    async def close(self) -> None:
        pass


def fake_lanes(monkeypatch: pytest.MonkeyPatch, n: dict[str, int], every_error: int = 0) -> None:
    async def new_context(browser: Any, p: Any, lane: int = 1, video: Any = None) -> FakeCtx:
        return FakeCtx(n)

    async def run_one(ctx: Any, p: Any, t: dict[str, Any], shots: Path, live: Any = None) -> dict[str, Any]:
        n["now"] += 1
        n["peak"] = max(n["peak"], n["now"])
        await asyncio.sleep(0.001)
        n["now"] -= 1
        bad = every_error and t["i"] % every_error == 0
        return {"state": "error" if bad else "passed", "reason": "", "expected": "", "actual": "", "log": [], "shot": None, "seconds": 0}

    monkeypatch.setattr(session, "new_context", new_context)
    monkeypatch.setattr(execute, "run_one", run_one)


@pytest.mark.parametrize("parallel", [1, 4, 8])
def test_500_tests_each_run_once_never_more_lanes_than_allowed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, parallel: int) -> None:
    n = {"contexts": 0, "now": 0, "peak": 0}
    fake_lanes(monkeypatch, n, every_error=50)
    tests = [{"i": i, "key": f"k{i}", "name": f"t{i}", "kind": "page", "spec": {}} for i in range(500)]
    seen: list[str] = []
    t0 = time.time()
    lanes = asyncio.run(execute.execute(None, {"parallel": parallel}, tests, tmp_path, lambda t, r: seen.append(t["key"]), lambda: False))
    assert lanes == parallel and n["peak"] <= parallel
    assert sorted(seen) == sorted(t["key"] for t in tests)  # each once, none lost
    assert n["contexts"] == parallel + 10  # recovery: a fresh context after each of the 10 errors
    assert time.time() - t0 < 30


def test_abort_skips_the_rest(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    n = {"contexts": 0, "now": 0, "peak": 0}
    fake_lanes(monkeypatch, n)
    tests = [{"i": i, "key": f"k{i}", "name": f"t{i}", "kind": "page", "spec": {}} for i in range(40)]
    states: list[str] = []
    asyncio.run(execute.execute(None, {"parallel": 2}, tests, tmp_path, lambda t, r: states.append(r["state"]), lambda: len(states) >= 10))
    assert len(states) == 40 and states.count("skipped") >= 28 and set(states) == {"passed", "skipped"}


# ---- API ------------------------------------------------------------------------------------------------------

@pytest.fixture()
def client(pg: None) -> Any:
    from fastapi.testclient import TestClient

    from api.app import app
    return TestClient(app, headers={"X-Monitor-Request": "1"})


def test_api_refuses_unapproved_and_tests_before_discover(client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(platforms, "load", lambda n, real=platforms.load: {**real(n), "approved": False} if n == "aha" else real(n))
    ps = client.get("/api/projects/aha/funtest").json()["platforms"]
    aha = next(x for x in ps if x["name"] == "aha")  # the aha project also has its Android app (D-144)
    assert "not approved" in aha["why_not"] and aha["device"] == "web"
    r = client.post("/api/projects/aha/funtest/runs", json={"platform": "aha", "kind": "discover"})
    assert r.status_code == 409 and "not approved" in r.json()["detail"]
    assert client.post("/api/projects/aha/funtest/runs", json={"platform": "demo", "kind": "discover"}).status_code == 404  # other project
    r = client.post("/api/projects/test-streams/funtest/runs", json={"platform": "demo", "kind": "test"})
    assert r.status_code == 409 and "Discover" in r.json()["detail"]


def test_api_queues_one_run_at_a_time_and_cancels(client: Any) -> None:
    base = "/api/projects/test-streams/funtest"
    r = client.post(f"{base}/runs", json={"platform": "demo", "kind": "discover"}).json()
    assert r["state"] == "queued" and r["job_id"]
    job = db.connect().execute("SELECT kind, args FROM jobs WHERE id=%s", (r["job_id"],)).fetchone()
    assert job["kind"] == "funtest" and job["args"]["run"] == r["id"]
    assert client.post(f"{base}/runs", json={"platform": "demo", "kind": "discover"}).status_code == 409  # still waiting
    c = client.post(f"{base}/runs/{r['id']}/abort").json()
    assert c["state"] == "cancelled"
    assert client.post(f"{base}/runs/{r['id']}/abort").status_code == 409
    assert client.post(f"{base}/runs", json={"platform": "demo", "kind": "discover"}).status_code == 200  # free again


def test_api_rerun_failed_takes_only_the_failed_tests(client: Any) -> None:
    base = "/api/projects/test-streams/funtest"
    p = platforms.load("demo")
    ts = [{"key": f"k{i}", "kind": "page", "name": f"t{i}", "spec": {"path": f"/{i}"}} for i in range(3)]
    store.save_tests("demo", ts)
    rid = store.new_run("test-streams", "demo", "test", "t")
    for t, st in zip(ts, ("passed", "failed", "error")):
        store.add_result(rid, t, {"state": st, "reason": "", "expected": "", "actual": "", "log": [], "shot": None, "seconds": 0})
    store.update(rid, state="failed")
    r = client.post(f"{base}/runs", json={"platform": p["name"], "kind": "test", "rerun_failed_of": rid}).json()
    assert sorted(r["test_keys"]) == ["k1", "k2"] and r["parent_run"] == rid
    d = client.get(f"{base}/runs/{rid}").json()
    assert [x["state"] for x in d["results"]] == ["passed", "failed", "error"]
    assert client.get(f"{base}/results/{d['results'][1]['id']}/shot").status_code == 404  # no picture, no file outside runs/


# ---- real Chrome on the demo site (regression: the 3 planted faults, nothing else) -----------------------------

def test_demo_end_to_end_in_real_chrome(pg: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Recursive Discover on the demo (D-138), then every test: the planted faults fail, nothing else does."""
    if os.getenv("SKIP_BROWSER") == "1":
        pytest.skip("SKIP_BROWSER=1")
    from collections import Counter

    from funtest import cli

    monkeypatch.setenv("HEADLESS", "1")
    d = store.new_run("test-streams", "demo", "discover", "t")
    assert asyncio.run(cli.run(d)) == "passed"
    con = db.connect()
    pages = [r["url"].split(".local")[1] for r in con.execute("SELECT url FROM ft_pages WHERE run_id=%s", (d,))]
    assert "/deep/secret.html" in pages  # 5 steps from home, only through the More menu: recursion works
    assert {"/loop-a.html", "/loop-b.html"} <= set(pages) and len(pages) == len(set(pages))  # the loop trap ends, no page twice
    acts = con.execute("SELECT template, label, status, browser, in_nav FROM ft_actions WHERE run_id=%s", (d,)).fetchall()
    pressed = Counter((a["template"] if not a["in_nav"] else "*", a["label"]) for a in acts)
    assert max(pressed.values()) == 1  # no control tried twice, by any of the browsers
    assert {a["browser"] for a in acts} == {1, 2, 3, 4}  # the work was shared by all 4
    st = {a["label"]: a["status"] for a in acts}
    assert st['press "Log out"'] == "blocked" and st['press "Freeze"'] == "failed"  # safety; a hanging control fails alone
    assert st['choose menu item "Deep section"'] == st['set filter "Genre" = "Drama"'] == st['open tab "Shows tab"'] == "done"
    movies_tab = con.execute("SELECT path FROM ft_actions WHERE run_id=%s AND label='open tab \"Movies tab\"'", (d,)).fetchall()
    assert [[x["name"] for x in m["path"]] for m in movies_tab] == [["Shows tab"]]  # only to switch back; not while it is already open

    t = store.new_run("test-streams", "demo", "test", "t")
    assert asyncio.run(cli.run(t)) == "failed"
    bad = con.execute("SELECT name, reason, shot FROM ft_results WHERE run_id=%s AND state IN ('failed', 'error') ORDER BY name", (t,)).fetchall()
    names = " | ".join(b["name"] for b in bad)
    # exactly the planted faults: dead button, freezing button, missing poster (on /movies.html and via /old-movies),
    # broken link, 404 page, search missing Kalki
    assert len(bad) == 8, names  # + the journey Home → Broken link → Missing page (D-140)
    for want in ("Dead button", "Freeze", "Broken link", "Page opens: /missing.html", 'Search "Kalki"'):
        assert want in names, want
    assert names.count("Page health") == 2
    assert all(b["shot"] and Path(b["shot"]).is_file() for b in bad)  # a screenshot for each failure
    steps = {r["name"]: r["steps"] for r in con.execute("SELECT name, steps FROM ft_results WHERE run_id=%s", (t,))}
    dead = steps['/: press "Dead button" does something']
    assert [(s["text"], s["status"]) for s in dead] == [("open /", "passed"), ('press "Dead button"', "passed"), ("check", "failed")]  # failure point: the check
    assert dead[1]["call"] == 'page.get_by_role("button", name="Dead button", exact=True).click()' and Path(dead[1]["shot"]).is_file()
    assert dead[2]["expected"] == "responds with a visible change"
    freeze = steps['/browse.html: press "Freeze" responds']
    assert [s["status"] for s in freeze] == ["passed", "failed", "not reached"]  # failure point: the press itself
    journey = steps["Journey: Search a movie and open it"]
    assert len(journey) == 9 and all(s["status"] == "passed" for s in journey)
    deep = steps["Journey: Home → Browse → More → Deep section → Deep page"]  # found by Discover (D-140)
    assert all(s["status"] == "passed" for s in deep) and len(deep) == 7
    broken = steps["Journey: Home → Broken link → Missing page"]
    assert [s["status"] for s in broken] == ["passed", "passed", "failed", "not reached"]  # failure point: "be on a Missing page" (it is a 404)
    vids = con.execute("SELECT name, video FROM ft_results WHERE run_id=%s AND state IN ('failed', 'error')", (t,)).fetchall()
    assert all(v["video"] and Path(v["video"]).is_file() for v in vids)  # a video of every failed test
    assert con.execute("SELECT count(*) AS n FROM ft_results WHERE run_id=%s AND state='passed' AND video IS NOT NULL", (t,)).fetchone()["n"] == 0
    assert not list((config.RUNS / "funtest" / str(t) / "video").rglob("*.webm"))  # passed tests' recordings deleted
    blocked = con.execute("SELECT name FROM ft_results WHERE run_id=%s AND state='skipped'", (t,)).fetchall()
    assert [b["name"] for b in blocked] == ['/: press "Log out" (never pressed: never pressed on this platform (safety))']
    run_dir = config.RUNS / "funtest" / str(t)
    log = (run_dir / "run.log").read_text(encoding="utf-8")
    assert "[browser 1] START" in log and "press \"Dead button\"" in log and "FAILED" in log  # live step log
    assert sorted(f.name for f in run_dir.glob("live-*.jpg")) == ["live-1.jpg", "live-2.jpg", "live-3.jpg", "live-4.jpg"]  # a live screen per browser
    r = store.new_run("test-streams", "demo", "test", "t", store.failed_keys(t), t)
    assert asyncio.run(cli.run(r)) == "failed" and store.run(r)["total"] == 8  # rerun failed: only those 8
    kinds = {t["kind"] for t in store.tests("demo")}
    assert {"health", "template", "menu", "mobile", "a11y", "link", "button", "tab", "menu_item", "filter", "card", "search", "player", "flow"} <= kinds


def test_api_live_log_and_screens(client: Any) -> None:
    base = "/api/projects/test-streams/funtest"
    rid = store.new_run("test-streams", "demo", "test", "t")
    d = config.RUNS / "funtest" / str(rid)
    d.mkdir(parents=True)
    (d / "run.log").write_text("a" + NL + "b" + NL + "c" + NL, encoding="utf-8")
    (d / "live-2.jpg").write_bytes(bytes([255, 216]) + b"jpeg")
    assert client.get(f"{base}/runs/{rid}/log").json() == {"lines": ["a", "b", "c"], "next": 3}
    assert client.get(f"{base}/runs/{rid}/log?after=2").json() == {"lines": ["c"], "next": 3}
    assert [x["browser"] for x in client.get(f"{base}/runs/{rid}/live").json()] == [2]
    r = client.get(f"{base}/runs/{rid}/live/2")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert client.get(f"{base}/runs/{rid}/live/9").status_code == 404
    assert client.get(f"/api/projects/aha/funtest/runs/{rid}/log").status_code == 404  # another project's run


def test_cursor_overlay_stays_out_of_the_page_text() -> None:
    js = session.CURSOR_JS
    assert "documentElement.appendChild" in js and "pointer-events:none" in js and "document.body.append" not in js


def test_page_types_and_own_servers() -> None:
    assert platforms.template("https://x.com/movie/deewana") == "/movie/*"
    assert platforms.template("https://x.com/webseries/a/season-1") == "/webseries/*/*"
    assert platforms.template("https://x.com/") == "/" and platforms.template("https://x.com/faq") == "/faq"
    a = platforms.load("aha")
    assert platforms.own(a, "https://api.myplex.com/content") and not platforms.own(a, "https://www.google-analytics.com/x")
    assert platforms.skipped(a, "Close tooltip") and not platforms.skipped(a, "Show more")


def test_generic_checks_for_any_platform() -> None:
    """A made-up platform with nothing but a base URL gets page types, shared-parts, menu, phone, accessibility,
    health and search-from-the-site tests; header buttons are tested once, tooltips never."""
    p = {**platforms.DEFAULTS, "name": "anyott", "base_url": "https://any.example", "checks": dict(platforms.DEFAULTS["checks"])}
    nav = [{"name": "Home", "href": "https://any.example/"}, {"name": "Movies", "href": "https://any.example/movies"}]
    def pg(path: str, h1: str, buttons: list[str], search: bool = False) -> dict[str, Any]:
        return {"url": "https://any.example" + path, "depth": 1, "error": False, "h1": h1, "video": False, "search": search,
                "links": nav, "menu": ["Home", "Movies"], "forms": [], "template": platforms.template(path),
                "buttons": [{"name": "Sign in", "in_form": False, "in_nav": True}, {"name": "Close tooltip", "in_form": False}]
                + [{"name": b, "in_form": False} for b in buttons]}
    pages = [pg("/", "Welcome", [], search=True), pg("/movies", "Movies", []),
             *(pg(f"/movie/m{i}", f"Movie number {i}", ["Trailer", "Add to list"]) for i in range(3))]
    tests = generate.generate(p, pages)
    by = {k: [t for t in tests if t["kind"] == k] for k in {t["kind"] for t in tests}}
    tpl = by["template"]
    assert len(tpl) == 3 and tpl[0]["spec"]["names"] == ["Add to list", "Close tooltip", "Sign in", "Trailer"] and tpl[0]["spec"]["h1"]
    assert len(by["menu"]) == 3 and by["menu"][0]["spec"]["names"] == ["Home", "Movies"]  # one per page type
    assert len(by["mobile"]) == 3 and len(by["a11y"]) == 3 and len(by["health"]) == 5
    assert [t["spec"]["q"] for t in by["search"]] == ["Movie number 0", "Movie number 1", "Movie number 2"]
    names = [t["name"] for t in by["button"]]
    assert sum("Sign in" in n for n in names) == 1 and not any("tooltip" in n for n in names)
    assert sum("Trailer" in n for n in names) == 1  # once per page type, not once per movie
    assert all(t["spec"]["back"] for t in by["link"])
    off = generate.generate({**p, "checks": {**p["checks"], "a11y": False, "mobile": False}}, pages)
    assert not any(t["kind"] in ("a11y", "mobile") for t in off)  # a platform file can switch a check off


def test_api_regression_new_failures_and_fixed(client: Any) -> None:
    base = "/api/projects/test-streams/funtest"
    ts = [{"key": f"k{i}", "kind": "page", "name": f"t{i}", "spec": {"path": f"/{i}"}} for i in range(4)]
    store.save_tests("demo", ts)
    def run(states: dict[str, str]) -> int:
        rid = store.new_run("test-streams", "demo", "test", "t")
        for t in ts:
            if t["key"] in states:
                store.add_result(rid, t, {"state": states[t["key"]], "reason": "", "expected": "", "actual": "", "log": [], "shot": None, "seconds": 0})
        store.update(rid, state="failed")
        return rid
    first = run({"k0": "passed", "k1": "failed", "k2": "passed"})
    d = client.get(f"{base}/runs/{first}").json()
    assert d["compared_with"] is None and all(x["change"] == "" for x in d["results"])
    second = run({"k0": "failed", "k1": "passed", "k2": "error", "k3": "passed"})
    d = client.get(f"{base}/runs/{second}").json()
    assert d["compared_with"] == first
    assert {x["test_key"]: x["change"] for x in d["results"]} == {"k0": "new_failure", "k1": "fixed", "k2": "new_failure", "k3": "new_test"}
    assert d["changes"] == {"new_failure": 2, "fixed": 1, "new_test": 1}


# ---- D-138: Fill gaps, exact coverage, playback limit, scale ------------------------------------------------------

DEMO_CONTROLS = sorted([  # every control on the demo site (ground truth, from its HTML)
    'card "Aadi Shambhala"', 'card "Unstoppable"', 'choose menu item "Deep section"', 'open tab "Movies tab"', 'open tab "Shows tab"',
    'press "Close dialog"', 'press "Dead button"', 'press "Episodes"', 'press "Freeze"', 'press "Info"', 'press "Like"', 'press "Liked"',
    'press "Log out"', 'press "More"', 'press "Mute"', 'press "Pause / Resume"', 'press "Play"', 'press "Save"', 'press "Show details"',
    'press "Switch to A"', 'press "Switch to B"', 'set filter "Genre" = "All"', 'set filter "Genre" = "Comedy"', 'set filter "Genre" = "Drama"'])


def test_fill_gaps_completes_coverage_exactly(client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """A Discover that runs out of budget leaves gaps; Fill gaps tries only those; coverage then equals the full site."""
    if os.getenv("SKIP_BROWSER") == "1":
        pytest.skip("SKIP_BROWSER=1")
    from collections import Counter

    from funtest import cli

    monkeypatch.setenv("HEADLESS", "1")
    real = platforms.load
    monkeypatch.setattr(platforms, "load", lambda n: {**real(n), "max_actions": 6} if n == "demo" else real(n))
    d = store.new_run("test-streams", "demo", "discover", "t")
    assert asyncio.run(cli.run(d)) == "passed"
    base = "/api/projects/test-streams/funtest"
    before = client.get(f"{base}/coverage/map?platform=demo").json()
    assert before["counts"]["not tried"] >= 10 and len(before["gaps"]["not_tried"]) == before["counts"]["not tried"]
    monkeypatch.setattr(platforms, "load", real)
    g = store.new_run("test-streams", "demo", "gaps", "t")
    assert asyncio.run(cli.run(g)) == "failed"  # the planted dead / freezing buttons are among the gaps
    after = client.get(f"{base}/coverage/map?platform=demo").json()
    assert sorted(c["label"] for c in after["controls"]) == DEMO_CONTROLS  # exactly the site's controls, each once
    assert len({x["url"] for x in after["pages"]}) == len(after["pages"]) == 18  # every demo page once (Fill gaps adds none twice)
    gap_pages = db.connect().execute("SELECT count(*) AS n FROM ft_pages WHERE run_id=%s", (g,)).fetchone()["n"]
    assert gap_pages == 18 - len(before["pages"])  # only pages Discover had not opened
    n = after["counts"]
    assert n.get("not tried") is None and n.get("no test") is None and n["blocked"] == 1
    st = {c["label"]: c["state"] for c in after["controls"]}
    # the two broken controls fail if Fill gaps ran their tests; if a Discover browser got to them first, they wait as "not run"
    assert st['press "Dead button"'] in ("failed", "not run") and st['press "Freeze"'] in ("failed", "not run")
    assert all(v in ("passed", "not run") for k, v in st.items() if k not in ('press "Dead button"', 'press "Freeze"', 'press "Log out"'))
    assert n["passed"] + n["failed"] + n["blocked"] + n.get("not run", 0) == 24  # Discover's own tests are 'not run' until a test run
    tried = db.connect().execute("SELECT template, label FROM ft_actions WHERE run_id = ANY(%s) AND status IN ('done', 'failed')", ([d, g],)).fetchall()
    assert max(Counter((a["template"], a["label"]) for a in tried).values()) == 1  # Fill gaps never redid what Discover did
    page = next(x for x in after["pages"] if x["url"] == "/movies.html")
    assert page["bad_requests"] == 1 and page["health"]["health"] == "not run"  # the missing poster seen; its check not run yet
    assert client.get(f"{base}/runs", params={"platform": "demo"}).json()[0]["kind"] == "gaps"


def test_at_most_one_player_at_once(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    n = {"contexts": 0, "now": 0, "peak": 0}
    play = {"now": 0, "peak": 0}

    async def new_context(browser: Any, p: Any, lane: int = 1, video: Any = None) -> FakeCtx:
        return FakeCtx(n)

    async def run_one(ctx: Any, p: Any, t: dict[str, Any], shots: Path, live: Any = None) -> dict[str, Any]:
        if t["kind"] == "player":
            play["now"] += 1
            play["peak"] = max(play["peak"], play["now"])
        await asyncio.sleep(0.01)
        if t["kind"] == "player":
            play["now"] -= 1
        return {"state": "passed", "reason": "", "expected": "", "actual": "", "log": [], "steps": [], "shot": None, "seconds": 0}

    monkeypatch.setattr(session, "new_context", new_context)
    monkeypatch.setattr(execute, "run_one", run_one)
    tests = [{"key": f"k{i}", "name": f"t{i}", "kind": "player" if i % 2 else "page", "spec": {}} for i in range(40)]
    asyncio.run(execute.execute(None, {"parallel": 4, "player": {"max_at_once": 1}}, tests, tmp_path, lambda t, r: None, lambda: False))
    assert play["peak"] == 1  # streams: Live Run 1 + functional 1 stays inside the agreed 4


def test_api_test_detail_and_step_pictures(client: Any) -> None:
    base = "/api/projects/test-streams/funtest"
    store.save_tests("demo", [{"key": "kx", "kind": "button", "name": "press X", "spec": {"url": "/"}}])
    rid = store.new_run("test-streams", "demo", "test", "t")
    shot = config.RUNS / "funtest" / str(rid) / "kx" / "step-1.jpg"
    shot.parent.mkdir(parents=True)
    shot.write_bytes(bytes([255, 216]) + b"jpeg")
    steps = [{"n": 1, "text": "open /", "call": "page.goto(...)", "status": "passed", "ms": 5, "shot": str(shot)},
             {"n": 2, "text": "check", "call": "", "status": "failed", "ms": 0, "shot": None, "expected": "e", "actual": "a"}]
    store.add_result(rid, {"key": "kx", "kind": "button", "name": "press X"},
                     {"state": "failed", "reason": "r", "expected": "e", "actual": "a", "log": [], "shot": None, "seconds": 1, "steps": steps})
    d = client.get(f"{base}/tests/kx", params={"platform": "demo"}).json()
    assert d["name"] == "press X" and d["last"]["state"] == "failed" and [s["has_shot"] for s in d["last"]["steps"]] == [True, False]
    assert "shot" not in d["last"]["steps"][0]  # no file paths leave the server
    res_id = d["last"]["id"]
    assert client.get(f"{base}/results/{res_id}/steps/1").status_code == 200
    assert client.get(f"{base}/results/{res_id}/steps/2").status_code == 404
    assert client.get(f"{base}/tests/nope", params={"platform": "demo"}).status_code == 404
    assert client.post(f"{base}/runs", json={"platform": "demo", "kind": "gaps"}).status_code == 409  # no Discover yet


def _site(types: int, buttons: int):  # a generated site: home -> types x 5 pages, each with `buttons` controls
    def page(path: str) -> tuple[int, str]:
        head = '<!doctype html><html><head><title>Scale</title></head><body><nav><a href="/">Home</a></nav>'
        if path in ("", "/"):
            return 200, head + "<h1>Home</h1>" + "".join(f'<a href="/t{i}/p0.html">Type {i}</a> ' for i in range(types)) + "</body></html>"
        parts = path.strip("/").split("/")
        if len(parts) != 2 or not parts[0].startswith("t"):
            return 404, head + "<h1>Not found</h1></body></html>"
        i, j = parts[0][1:], int(parts[1][1:].split(".")[0])
        nxt = f'<a href="/t{i}/p{j + 1}.html">Next</a>' if j < 4 else ""
        btns = "".join(f'<button aria-expanded="false" onclick="this.setAttribute(\'aria-expanded\', this.getAttribute(\'aria-expanded\') === \'true\' ? \'false\' : \'true\')">'
                       f"Option {k} of type {i}</button>" for k in range(buttons))
        return 200, head + f"<h1>Type {i} page {j}</h1><p>Generated page for the scale test.</p>{nxt}{btns}</body></html>"
    return page


def test_scale_generated_site_exact_and_no_repeats(pg: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """20 page types x 5 pages, 3 controls per type, 4 browsers: every page and control found once, nothing repeated."""
    if os.getenv("SKIP_BROWSER") == "1":
        pytest.skip("SKIP_BROWSER=1")
    import time
    from collections import Counter

    from playwright.async_api import async_playwright

    from funtest import actions as A
    from funtest import crawl
    from monitor.playback.browser import launch

    monkeypatch.setenv("HEADLESS", "1")
    monkeypatch.setattr(session, "demo_page", _site(20, 3))
    monkeypatch.setattr(A, "SETTLE_MS", 150)
    p = {**platforms.load("demo"), "start": ["/"], "max_pages": 500, "max_actions": 500, "per_template": 5, "max_depth": 8}

    async def go() -> Any:
        async with async_playwright() as pw:
            b = await launch(pw)
            try:
                return await crawl.crawl(b, p, tmp_path, lambda m: None)
            finally:
                await b.close()
    t0 = time.time()
    c = asyncio.run(go())
    took = time.time() - t0
    assert len(c.pages) == 1 + 20 * 5 and len({x["url"] for x in c.pages}) == len(c.pages)
    done = [a for a in c.actions if a["status"] == "done"]
    assert len(done) == 20 * 3 and max(Counter((a["template"], a["label"]) for a in done).values()) == 1
    assert {a["browser"] for a in done} == {1, 2, 3, 4}
    assert took < 240, took


# ---- D-140: journeys (Home -> every page type, your own), failure videos, live stream ------------------------------

def test_journeys_shortest_way_home_to_every_page_type() -> None:
    p = {**platforms.DEFAULTS, "name": "anyott", "base_url": "https://any.example", "start": ["/"], "checks": dict(platforms.DEFAULTS["checks"])}
    B = "https://any.example"
    pages = [
        {"url": B + "/", "final_url": B + "/", "template": "/", "links": [{"name": "Movies", "href": B + "/movies"}, {"name": "Old", "href": B + "/old"}]},
        {"url": B + "/movies", "final_url": B + "/movies", "template": "/movies", "links": [{"name": "Kalki", "href": B + "/movie/kalki"}]},
        {"url": B + "/old", "final_url": B + "/movies", "template": "/old", "links": []},  # a redirect: lands on /movies
        {"url": B + "/movie/kalki", "final_url": B + "/movie/kalki", "template": "/movie/*", "links": []},
    ]
    acts = [{"template": "/movies", "path": [], "action": {"role": "card", "name": "Kalki", "to": "/movie/*"}, "status": "done", "outcome": None},
            {"template": "/movies", "path": [{"role": "tab", "name": "Shows"}], "action": {"role": "card", "name": "X", "to": "/show/*"}, "status": "done", "outcome": None},
            {"template": "/", "path": [{"role": "button", "name": "More"}], "action": {"role": "menuitem", "name": "Help"}, "status": "done",
             "outcome": {"kind": "navigates", "to": "/help"}}]
    js = {j["spec"]["to"]: j for j in generate.journeys(p, pages, acts)}
    assert set(js) == {"/movies", "/movie/*", "/show/*", "/help"}  # /old is not a type of its own: it lands on /movies
    assert js["/movie/*"]["spec"]["steps"] == [{"goto": "/"}, {"do": {"role": "link", "name": "Movies"}}, {"expect_page": "/movies"},
                                               {"click_card": "/movie/*"}, {"expect_page": "/movie/*"}]
    assert js["/show/*"]["spec"]["steps"][-3:] == [{"do": {"role": "tab", "name": "Shows"}}, {"click_card": "/show/*"}, {"expect_page": "/show/*"}]
    assert js["/help"]["name"] == "Journey: Home → More → Help → Help page" and js["/help"]["spec"]["source"] == "auto"


def test_api_user_journeys_add_check_edit_delete(client: Any) -> None:
    base = "/api/projects/test-streams/funtest"
    good = {"platform": "demo", "name": "Open Browse", "steps": [{"goto": "/"}, {"click": "Browse"}, {"expect_page": "/browse.html"}]}
    for bad, why in ((dict(good, steps=[{"click": "Browse"}]), "starts by opening"), (dict(good, steps=[{"goto": "https://evil.example/"}]), "by its path"),
                     (dict(good, steps=[{"goto": "/logout"}]), "never-open"), (dict(good, steps=[{"goto": "/"}, {"jump": "x"}]), "one of"),
                     (dict(good, steps=[{"goto": "/"}, {"fill": "Search"}]), "what to type")):
        r = client.post(f"{base}/journeys", json=bad)
        assert r.status_code == 422 and why in r.json()["detail"], (bad, r.json())
    j = client.post(f"{base}/journeys", json=good).json()
    assert j["kind"] == "flow" and j["name"] == "Journey: Open Browse" and j["spec"]["source"] == "user"
    assert [t["key"] for t in store.tests("demo")] == [j["key"]]
    e = client.put(f"{base}/journeys/{j['id']}", json=dict(good, name="Open Browse page")).json()
    assert e["key"] == j["key"] and store.tests("demo")[0]["name"] == "Journey: Open Browse page"  # same test: history kept
    from funtest import generate as g
    store.save_tests("demo", [{"key": "other", "kind": "page", "name": "x", "spec": {}}])  # a Discover that does not know the journey...
    store.save_tests("demo", [{"key": "other", "kind": "page", "name": "x", "spec": {}}, *(g.user_journey("demo", r) for r in store.user_journeys("demo"))])
    assert j["key"] in {t["key"] for t in store.tests("demo")}  # ...still keeps it (the worker adds user journeys to every Discover)
    assert client.delete(f"{base}/journeys/{j['id']}", params={"platform": "demo"}).json() == {"deleted": j["id"]}
    assert j["key"] not in {t["key"] for t in store.tests("demo")} and client.delete(f"{base}/journeys/{j['id']}", params={"platform": "demo"}).status_code == 404


def test_api_live_stream_sends_whole_frames(client: Any) -> None:
    base = "/api/projects/test-streams/funtest"
    rid = store.new_run("test-streams", "demo", "test", "t")
    store.update(rid, state="passed")  # an ended run: the stream sends the last frame and stops
    d = config.RUNS / "funtest" / str(rid)
    d.mkdir(parents=True)
    frame = bytes([0xFF, 0xD8]) + b"picture" + bytes([0xFF, 0xD9])
    (d / "live-1.jpg").write_bytes(frame)
    r = client.get(f"{base}/runs/{rid}/live/1/stream")
    assert r.status_code == 200 and r.headers["content-type"].startswith("multipart/x-mixed-replace")
    assert r.content.count(b"--frame") == 1 and frame in r.content
    assert (d / "watching").is_file()  # tells the worker someone is watching


def test_a_tab_that_never_opens_does_not_hang_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """Chrome once never answered 'open a tab' and a Discover waited forever (2026-12-10): now it gives up."""
    class Stuck:
        async def new_page(self) -> Any:
            await asyncio.sleep(3600)

        async def close(self) -> None:
            await asyncio.sleep(3600)
    monkeypatch.setattr(session, "NEW_PAGE_S", 0.2)
    with pytest.raises(RuntimeError, match="did not open a new tab"):
        asyncio.run(session.new_page(Stuck()))
    asyncio.run(asyncio.wait_for(session.close(Stuck()), 15))  # gives up after 10 s, never hangs
