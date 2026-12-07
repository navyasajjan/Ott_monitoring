"""Public test streams added from the dashboard (D-93), kept in Postgres (table test_streams, migration 010).

config.load_targets() adds the enabled ones to targets.yaml's targets as `source: test` (project test-streams).
Only public HLS / DASH test streams: never a platform target (Safety 3), never a query string (Safety 8), never a
private or loopback address (the dashboard fetches the URL once to check it answers)."""

from __future__ import annotations

import ipaddress
import re
import socket
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlsplit

from monitor import db

NAME = re.compile(r"[a-z0-9][a-z0-9-]{1,39}")
SIGN = {"hls": "#EXTM3U", "dash": "<MPD"}  # what the first bytes of a real manifest contain


def rows() -> list[dict[str, Any]]:
    return db.connect().execute("SELECT * FROM test_streams ORDER BY name").fetchall()


def as_targets() -> list[dict[str, Any]]:
    """The enabled streams as targets.yaml entries."""
    return [{"name": r["name"], "source": "test", "kind": r["kind"], "url": r["url"], "live": r["live"], "added": "dashboard"}
            for r in db.connect().execute("SELECT * FROM test_streams WHERE enabled ORDER BY name").fetchall()]


def check(name: str, kind: str, url: str, taken: set[str]) -> str | None:
    """The problem with this stream in plain words, before anything is fetched; None if it may be probed."""
    if not NAME.fullmatch(name):
        return "name: 2 to 40 small letters, digits or dashes, starting with a letter or digit"
    if name in taken:
        return f"{name} is already a target"
    u = urlsplit(url)
    if u.scheme != "https" or not u.hostname:
        return "the URL must start with https://"
    if u.query or u.fragment or "?" in url or "#" in url:
        return "the URL has a query string (?...): it may hold a token. Use a public stream URL without one"
    if u.username or u.password:
        return "the URL must not hold a user name or password"
    want = ".m3u8" if kind == "hls" else ".mpd"
    if not u.path.lower().endswith(want):
        return f"an {kind.upper()} URL ends with {want}"
    return None


def _public(host: str) -> bool:
    try:
        addrs = {a[4][0] for a in socket.getaddrinfo(host, 443)}
    except OSError:
        return False
    return bool(addrs) and all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addrs)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a: Any, **k: Any) -> None:  # a redirect could point inside our network
        return None


def probe(kind: str, url: str) -> str | None:
    """One GET of the manifest (5 s, 64 KB at most): None if it answers like a real HLS / DASH manifest."""
    if not _public(urlsplit(url).hostname or ""):
        return "the URL's host is not a public internet address"
    req = urllib.request.Request(url, headers={"User-Agent": "stream-monitor-check"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=5) as r:
            body = r.read(65536).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return f"the URL answered {e.code}" + (" (a redirect: give the final URL)" if 300 <= e.code < 400 else "")
    except (urllib.error.URLError, OSError) as e:
        return f"the URL did not answer: {getattr(e, 'reason', e)}"
    return None if SIGN[kind] in body else f"the URL answered, but not with an {kind.upper()} manifest"


def add(name: str, kind: str, url: str, live: bool, note: str | None, by: str | None) -> None:
    db.connect().execute("INSERT INTO test_streams (name, kind, url, live, note, created_by) VALUES (%s,%s,%s,%s,%s,%s)",
                         (name, kind, url, live, note, by))


def set_enabled(name: str, enabled: bool) -> bool:
    return db.connect().execute("UPDATE test_streams SET enabled=%s, updated_at=now() WHERE name=%s RETURNING name",
                                (enabled, name)).fetchone() is not None
