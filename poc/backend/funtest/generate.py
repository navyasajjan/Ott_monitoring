"""Write test cases (D-134) from what Discover found and from the platform's settings. Each test has a stable key
(same platform, kind and target = same key), so results line up run after run and old tests can be retired.

Kinds: page (opens, no error text), health (no browser errors, failed requests or broken images; opens in time), template
(a page has what most pages of its type have: same buttons, heading, video), menu (the site menu is on every page type),
mobile (fits a phone screen), a11y (images, buttons and fields are named), link (leads to a working page and Back
returns), button (pressing it visibly changes something), search (titles found on the platform itself, plus the
settings' and the catalogue's), redirect, form (refuses empty required input), player and flow (journeys from the
settings). Nothing here knows a platform: everything comes from what Discover saw and the platform's YAML."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from typing import Any
from urllib.parse import urlsplit

from funtest import platforms
from funtest.actions import label, page_name, says
from funtest.explore import norm

MAX_LINKS = 150  # per Discover: the most link tests (each a page load)
MAX_BUTTONS = 100


def key(platform: str, kind: str, spec: dict[str, Any]) -> str:
    return hashlib.sha1(f"{platform}|{kind}|{json.dumps(spec, sort_keys=True)}".encode()).hexdigest()[:16]


def _path(url: str) -> str:
    u = urlsplit(url)
    return (u.path or "/") + (f"?{u.query}" if u.query else "")


def catalogue_queries(p: dict[str, Any], n: int) -> list[dict[str, Any]]:
    """n titles of the project's catalogue to search for (movies first): each must come back in the results."""
    if not n:
        return []
    try:
        from monitor import titles
        items = titles.load(p["project"]).get("items") or []
    except Exception:  # noqa: BLE001  # no catalogue: no catalogue searches
        return []
    movies = [i for i in items if i.get("type") == "movie" and i.get("title")]
    return [{"q": i["title"], "expect": i["title"]} for i in movies[:n]]


KIND_OF = {"button": "button", "tab": "tab", "menuitem": "menu_item", "combobox": "filter", "search": "search", "card": "card"}


def generate(p: dict[str, Any], pages: list[dict[str, Any]], actions: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    tests: list[dict[str, Any]] = []
    name = p["name"]

    def add(kind: str, title: str, spec: dict[str, Any]) -> None:
        k = key(name, kind, spec)
        if all(t["key"] != k for t in tests):  # the same check from two sources is one test
            tests.append({"key": k, "platform": name, "kind": kind, "name": title, "spec": spec})

    ok_pages = [pg for pg in pages if not pg.get("open_error")]
    good = [pg for pg in ok_pages if not pg.get("error")]
    chk = p["checks"]
    for pg in pages:
        add("page", f"Page opens: {_path(pg['url'])}", {"url": _path(pg["url"])})
    if chk["health"]:
        for pg in ok_pages:
            add("health", f"Page health: {_path(pg['url'])} (no browser errors, failed requests or broken images; opens under {p['slow_s']} s)",
                {"url": _path(pg["url"])})
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for pg in ok_pages:
        groups[pg.get("template") or platforms.template(pg["url"])].append(pg)
    first = {tpl: grp[0] for tpl, grp in groups.items()}  # one page per type for the per-type checks
    if chk["template"]:
        for tpl, grp in groups.items():
            ok = [g for g in grp if not g.get("error")]
            if len(ok) < 2:
                continue
            seen = Counter(n for g in ok for n in {b["name"] for b in g["buttons"] if b["name"]})
            common = sorted(n for n, c in seen.items() if c >= 0.8 * len(ok))[:15]
            need = {"names": common, "h1": all(g.get("h1") for g in ok), "video": all(g.get("video") for g in ok)}
            if not (common or need["h1"] or need["video"]):
                continue
            what = ", ".join([*(f'"{n}"' for n in common[:4]), *(["a heading"] if need["h1"] else []), *(["a video"] if need["video"] else [])])
            for g in grp:
                add("template", f"{_path(g['url'])} has what every {tpl} page has ({what})", {"url": _path(g["url"]), "template": tpl, **need})
    menu_seen = Counter(n for pg in good for n in set(pg.get("menu") or []))
    menu = sorted(n for n, c in menu_seen.items() if c >= 0.8 * len(good))[:20] if len(good) >= 3 else []
    for tpl, pg in first.items():
        if chk["menu"] and len(menu) >= 2:
            add("menu", f"Site menu on {tpl} pages ({', '.join(menu[:5])}{'…' if len(menu) > 5 else ''})", {"url": _path(pg["url"]), "names": menu})
        if chk["mobile"]:
            add("mobile", f"Fits a phone screen: {tpl} pages ({_path(pg['url'])})", {"url": _path(pg["url"])})
        if chk["a11y"]:
            add("a11y", f"Accessibility basics: {tpl} pages ({_path(pg['url'])}): images, buttons and fields have names", {"url": _path(pg["url"])})
    seen_href: set[str] = set()
    for pg in ok_pages:
        for ln in pg["links"]:
            href = _path(ln["href"])
            if (urlsplit(ln["href"]).netloc != urlsplit(p["base_url"]).netloc or href in seen_href or not ln["name"]
                    or platforms.blocked(p, ln["name"]) or platforms.blocked_url(p, href) or len(seen_href) >= MAX_LINKS):
                continue
            seen_href.add(href)
            add("link", f"Link \"{ln['name']}\" leads to a working page" + (" and Back returns" if chk["back"] else ""),
                {"from": _path(pg["url"]), "name": ln["name"], "href": href, "back": chk["back"]})
    seen_btn: set[Any] = set()
    for pg in ok_pages if actions is None else []:  # without a screen map (old Discover): one test per button
        for b in pg["buttons"]:
            # a header / menu button is the same everywhere: one test; other buttons once per page type
            k = b["name"] if b.get("in_nav") else (pg.get("template") or platforms.template(pg["url"]), b["name"])
            if (not b["name"] or b["in_form"] or k in seen_btn or platforms.blocked(p, b["name"]) or platforms.skipped(p, b["name"])
                    or len(seen_btn) >= MAX_BUTTONS):
                continue
            seen_btn.add(k)
            add("button", f"Button \"{b['name']}\" does something ({_path(pg['url'])})", {"url": _path(pg["url"]), "name": b["name"]})
    for pg in ok_pages:
        if p["forms"] == "validate":
            for f in pg["forms"]:
                if f["role"] != "search" and f["fields"]:
                    add("form", f"Form {f['index'] + 1} on {_path(pg['url'])} refuses empty required fields", {"url": _path(pg["url"]), "index": f["index"]})
    s = dict(p.get("search") or {})
    box_page = next((pg for pg in good if pg.get("search")), None)
    if box_page and not s.get("url"):  # no search settings: use the search box Discover found
        s.update(url=_path(box_page["url"]), input="input[type=search], [role=search] input, input[placeholder*='earch' i]")
    found = [] if not s.get("url") else [  # titles of detail pages (page types with several pages) seen on the platform
        {"q": h, "expect": h} for h in dict.fromkeys(g["h1"] for tpl, grp in groups.items() if len(grp) >= 2 for g in grp
                                                    if g.get("h1") and not g.get("error") and 2 < len(g["h1"]) < 60)
    ][:int(s.get("from_pages", 5))]
    for q in [*(s.get("queries") or []), *catalogue_queries(p, int(s.get("from_catalogue") or 0)), *found]:
        what = "finds nothing" if q.get("expect_none") else f"finds \"{q['expect']}\""
        add("search", f"Search \"{q['q']}\" {what}", {"url": s.get("url") or "/", "input": s.get("input") or "input[type=search]",
                                                        "q": q["q"], "expect": q.get("expect"), "expect_none": bool(q.get("expect_none"))})
    for r in p.get("redirects") or []:
        add("redirect", f"{r['from']} goes to {r['to']}", {"from": r["from"], "to": r["to"]})
    pl = p.get("player") or {}
    if p["allow_playback"]:
        play = pl.get("play_button") or (_app_map()[pl["app_map_key"]] if pl.get("app_map_key") else "button:has-text('Play')")
        urls = [pl["page"]] if pl.get("page") else [  # or pages of a type Discover found (e.g. /movie/*), without errors
            _path(g["url"]) for g in good if (g.get("template") or platforms.template(g["url"])) == pl.get("page_type")][:int(pl.get("pages", 1))]
        for u in urls:
            add("player", f"Player on {u}: plays, pauses, resumes, mutes", {"url": u, "play": play, "start_s": int(pl.get("start_s", 20))})
    for f in p.get("flows") or []:
        add("flow", f"Journey: {f['name']}", {"steps": f["steps"]})
    for j in journeys(p, pages, actions or []):  # Home -> every page type (D-140)
        add("flow", j["name"], j["spec"])
    for a in actions or []:  # the screen map (D-138): each control, with what Discover saw it do
        if a["status"] not in ("done", "blocked", "failed"):
            continue  # 'budget': not tried, shown as a coverage gap
        kind = KIND_OF.get(a["action"]["role"], "button")
        where = a["template"] + "".join(f" > {lb}" for lb in _labels(a["path"]))
        spec = {"url": _path(a["url"]), "path": a["path"], "action": a["action"], "screen": where}
        if a["status"] == "blocked":
            add(kind, f"{where}: {a['label']} (never pressed: {a['reason']})", {**spec, "blocked": a["reason"]})
        elif a["status"] == "failed":  # it broke while exploring: the test expects it at least to respond
            add(kind, f"{where}: {a['label']} responds", {**spec, "expect": {"kind": "any"}})
        else:
            o = a["outcome"]
            exp = {"kind": "any"} if o["kind"] == "none" else o  # a control that did nothing is expected to do something
            what = "does something" if o["kind"] == "none" else says(o)
            add(kind, f"{where}: {a['label']} {what}", {**spec, "expect": {k: exp[k] for k in ("kind", "to") if k in exp}})
    return tests


def user_journey(platform: str, j: dict[str, Any]) -> dict[str, Any]:
    """A journey a person wrote on the dashboard (D-140): its test key follows its id, so edits keep its history."""
    return {"key": key(platform, "flow", {"jid": j["id"]}), "platform": platform, "kind": "flow", "name": f"Journey: {j['name']}",
            "spec": {"steps": j["steps"], "source": "user", "jid": j["id"]}}


def journeys(p: dict[str, Any], pages: list[dict[str, Any]], actions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The shortest way a viewer gets from the first start page to every page type Discover saw (D-140), as journey
    steps: open the start page, then per hop the link, card or controls Discover used, each hop ending with "be on a
    page of that type (no error page)". Built only from what Discover recorded; nothing is guessed."""
    host = urlsplit(p["base_url"]).netloc
    start = platforms.template(p["base_url"] + (p["start"][0] if p["start"] else "/"))
    cards = {(a["template"], a["action"]["to"]) for a in actions if a["action"]["role"] == "card"}
    edges: dict[str, dict[str, list[dict[str, Any]]]] = {}  # from type -> to type -> steps
    lands = {norm(pg["url"]): platforms.template(pg.get("final_url") or pg["url"]) for pg in pages}  # a redirect lands elsewhere
    for pg in pages:
        if pg.get("open_error") or pg.get("error"):
            continue
        here = pg.get("template") or platforms.template(pg["url"])
        for ln in pg.get("links") or []:
            to = lands.get(norm(ln["href"]), platforms.template(ln["href"]))
            if (to == here or urlsplit(ln["href"]).netloc != host or not ln.get("name") or platforms.blocked(p, ln["name"])
                    or platforms.blocked_url(p, ln["href"]) or to in edges.get(here, {})):
                continue
            step = {"click_card": to} if (here, to) in cards else {"do": {"role": "link", "name": ln["name"]}}
            edges.setdefault(here, {})[to] = [step]
    for a in actions:  # pages reached only through controls (a menu item behind a button, a card behind a tab, ...)
        if a["action"]["role"] == "card" and a["status"] == "done" and a["action"]["to"] != a["template"]:
            edges.setdefault(a["template"], {}).setdefault(a["action"]["to"], [*({"do": x} for x in a["path"]), {"click_card": a["action"]["to"]}])
            continue
        o = a.get("outcome") or {}
        if a["status"] == "done" and o.get("kind") == "navigates" and a["action"]["role"] != "card" and o["to"] != a["template"]:
            edges.setdefault(a["template"], {}).setdefault(o["to"], [{"do": x} for x in [*a["path"], a["action"]]])
    seen, queue, route = {start}, [start], {start: []}
    while queue:  # breadth first: the fewest hops
        here = queue.pop(0)
        for to, steps in sorted(edges.get(here, {}).items()):
            if to not in seen:
                seen.add(to)
                route[to] = [*route[here], (to, steps)]
                queue.append(to)
    out = []
    for to, hops in route.items():
        if not hops:
            continue
        steps: list[dict[str, Any]] = [{"goto": p["start"][0] if p["start"] else "/"}]
        names = [page_name(start)]
        for tpl, hop in hops:
            steps += [*hop, {"expect_page": tpl}]
            names += [_hop_name(h) for h in hop]
        names[-1:] = [f"{names[-1]} → {page_name(to)} page"] if len(names) > 1 else names
        out.append({"name": "Journey: " + " → ".join(names), "spec": {"steps": steps, "source": "auto", "to": to}})
    return out


def _hop_name(h: dict[str, Any]) -> str:
    if "click_card" in h:
        return f"a {page_name(h['click_card'])} card"
    a = h["do"]
    return f"{a['name']}: {a.get('label') or a['value']}" if a["role"] == "combobox" else a["name"]


def _app_map() -> dict[str, Any]:
    """The monitor's selectors (app_map.yaml, rule 11): a platform's player tests can reuse its play button."""
    from monitor.playback.player_api import load_app_map
    return load_app_map()


def _labels(path: list[dict[str, Any]]) -> list[str]:
    return [label(a) for a in path]
