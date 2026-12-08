"""Public test streams added from the dashboard (D-93), kept in Postgres (table test_streams, migration 010).

config.load_targets() adds the enabled ones to targets.yaml's targets as `source: test` (project test-streams).
Only public HLS / DASH test streams: never a platform target (Safety 3), never a query string (Safety 8), never a
private or loopback address (the dashboard fetches the URL once to check it answers)."""

from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import ssl
import time
from typing import Any
from urllib.parse import urlsplit

import psycopg
from psycopg.rows import dict_row

from monitor import config, db

NAME = re.compile(r"[a-z0-9][a-z0-9-]{1,39}")
RESERVED = ("sweep-", "title-", "search-", "lab-")  # run names of the catalogue and the fault lab (reports, access)
PLATFORM_WORDS = ("myplex", "aha", "manorama")  # a host label like these is a platform's, never a test stream (Safety 3)
SIGN = {"hls": "#EXTM3U", "dash": "<MPD"}  # what the first bytes of a real manifest contain
TTL_S, BACKOFF_S = 5, 30
_seen: dict[str, Any] = {"at": 0.0, "rows": [], "down_until": 0.0}


class NotAllowed(Exception):
    """A test target that may not be played (play_problem)."""


def rows() -> list[dict[str, Any]]:
    return db.connect().execute("SELECT * FROM test_streams ORDER BY name").fetchall()


def as_targets() -> list[dict[str, Any]]:
    """The enabled streams as targets.yaml entries. Read on a short-lived connection of its own (never inside a
    caller's transaction), kept 5 s; after a failure the database is not asked again for 30 s (load_targets is
    called many times per poll and must not wait on a database that does not answer)."""
    now = time.monotonic()
    if now - _seen["at"] < TTL_S:
        return list(_seen["rows"])
    if now < _seen["down_until"]:
        raise psycopg.OperationalError("database not answering (checked less than 30 s ago)")
    try:
        with psycopg.connect(db.url(), connect_timeout=2, autocommit=True, row_factory=dict_row) as con:
            rows = con.execute("SELECT * FROM test_streams WHERE enabled ORDER BY name").fetchall()
    except psycopg.errors.UndefinedTable:
        rows = []  # migration 010 not applied yet in this database
    except psycopg.Error:
        _seen["down_until"] = now + BACKOFF_S
        raise
    _seen.update(at=now, rows=[{"name": r["name"], "source": "test", "kind": r["kind"], "url": r["url"], "live": r["live"],
                                "added": "dashboard"} for r in rows])
    return list(_seen["rows"])


def forget() -> None:
    """Read the database again on the next call (after a change here, and between tests)."""
    _seen.update(at=0.0, rows=[], down_until=0.0)


def platform_domains() -> set[str]:
    """The last two labels of every platform target's URL and login URL in targets.yaml (PLATFORM_WORDS covers the
    commented-out ones, such as Manorama)."""
    return {".".join((urlsplit(t.get(k) or "").hostname or "").split(".")[-2:])
            for t in config.load_targets(config.ROOT / "config" / "targets.yaml") if t.get("source") not in ("test", "lab")
            for k in ("url", "login_url") if t.get(k)}


def check(name: str, kind: str, url: str, taken: set[str]) -> str | None:
    """The problem with this stream in plain words, before anything is fetched; None if it may be probed."""
    if not NAME.fullmatch(name):
        return "name: 2 to 40 small letters, digits or dashes, starting with a letter or digit"
    if name in taken:
        return f"{name} is already a target"
    if name.startswith(RESERVED):
        return f"a name may not start with {', '.join(RESERVED)} (used by catalogue and lab runs)"
    return _url_problem(url, (".m3u8",) if kind == "hls" else (".mpd",))


def _url_problem(url: str, ends: tuple[str, ...]) -> str | None:
    u = urlsplit(url)
    if u.scheme != "https" or not u.hostname:
        return "the URL must start with https://"
    if u.query or u.fragment or "?" in url or "#" in url:
        return "the URL has a query string (?...): it may hold a token. Use a public stream URL without one"
    if u.username or u.password:
        return "the URL must not hold a user name or password"
    if _platform_host(u.hostname):
        return "this looks like a platform's own stream: only public test streams here; a platform needs the written OK (Safety 3)"
    if not u.path.lower().endswith(ends):
        return f"the URL must end with {' or '.join(ends)}"
    return None


def _platform_host(host: str) -> bool:
    host = host.lower().rstrip(".")
    # "aha" only as a whole label (aha.video), the longer words also as a start (manoramamax, myplexcdn)
    words = any(label == w or (len(w) > 3 and label.startswith(w)) for label in host.split(".") for w in PLATFORM_WORDS)
    return words or any(host == d or host.endswith("." + d) for d in platform_domains())


def host_problem(host: str) -> str | None:
    """Why the browser may not fetch from this host while it plays a test stream (D-97); None if it may."""
    if _platform_host(host):
        return "a platform host (Safety 3)"
    if not _public_ip(host):
        return "not a public internet address"
    return None


def play_problem(target: dict[str, Any]) -> str | None:
    """Why this target may not be played, checked before every play on every path (check.py, worker, sweep, flows,
    D-97); None if it may. Only `source: test` targets are checked: platform targets are cleared by Safety 3, and lab
    streams are inject.py's own on this machine."""
    if target.get("source") != "test":
        return None
    if target.get("kind") not in ("hls", "dash"):
        return "a test target must be a public HLS or DASH stream (kind hls / dash)"
    for k in ("url", "license_url"):
        if target.get(k) and (why := _url_problem(target[k], (".m3u8", ".mpd") if k == "url" else ("",))):
            return f"{k}: {why}"
    host = urlsplit(target["url"]).hostname or ""
    return f"url: {host} is {why}" if (why := host_problem(host)) else None


def _public_ip(host: str) -> str | None:
    """One public address of host, or None if any of its addresses is private, loopback, link-local or reserved."""
    try:
        addrs = [a[4][0] for a in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]
    except OSError:
        return None
    ok = addrs and all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addrs)
    return addrs[0] if ok else None


class _Pinned(http.client.HTTPSConnection):
    """HTTPS to the address that was checked, with the real host name for the certificate (no second DNS lookup,
    so a host cannot answer public first and private second; no proxy)."""

    def __init__(self, host: str, ip: str) -> None:
        super().__init__(host, 443, timeout=5, context=ssl.create_default_context())
        self.ip = ip

    def connect(self) -> None:
        sock = socket.create_connection((self.ip, 443), timeout=self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)  # type: ignore[attr-defined]


def probe(kind: str, url: str) -> str | None:
    """One GET of the manifest (5 s, 64 KB at most), redirects not followed: None if it answers like a real
    HLS / DASH manifest."""
    u = urlsplit(url)
    ip = _public_ip(u.hostname or "")
    if not ip:
        return "the URL's host is not a public internet address"
    con = _Pinned(u.hostname or "", ip)
    try:
        con.request("GET", u.path or "/", headers={"User-Agent": "stream-monitor-check"})
        r = con.getresponse()
        if r.status != 200:
            return f"the URL answered {r.status}" + (" (a redirect: give the final URL)" if 300 <= r.status < 400 else "")
        body = r.read(65536).decode("utf-8", "replace")
    except (OSError, http.client.HTTPException) as e:
        return f"the URL did not answer: {e}"
    finally:
        con.close()
    return None if SIGN[kind] in body else f"the URL answered, but not with an {kind.upper()} manifest"


def add(name: str, kind: str, url: str, live: bool, note: str | None, by: str | None) -> None:
    forget()
    db.connect().execute("INSERT INTO test_streams (name, kind, url, live, note, created_by) VALUES (%s,%s,%s,%s,%s,%s)",
                         (name, kind, url, live, note, by))


def set_enabled(name: str, enabled: bool) -> bool:
    forget()
    return db.connect().execute("UPDATE test_streams SET enabled=%s, updated_at=now() WHERE name=%s RETURNING name",
                                (enabled, name)).fetchone() is not None
