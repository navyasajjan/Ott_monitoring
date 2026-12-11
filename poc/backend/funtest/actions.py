"""What a user can do on a screen, doing one thing, and what it changed (D-138). Shared by the explorer (crawl.py) and
the test runner (execute.py), so a test repeats exactly the action Discover did.

A *screen* is a page plus what is open on it (a dialog, a menu, a tab, a filter). Its fingerprint ignores content
(titles, posters), so every movie page with the same controls is one kind of screen and is explored once."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
from typing import Any
from urllib.parse import urlsplit

from funtest import platforms

ACT_TIMEOUT_MS = 10_000
SETTLE_MS = 1_200

# every control a user could use now, with what it is (button, tab, menu item, filter, search, link / content card)
ACTIONS_JS = r"""() => {
  const vis = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const name = (e) => (e.getAttribute('aria-label') || e.innerText || e.value || e.title || e.getAttribute('placeholder') || '').trim().replace(/\s+/g, ' ').slice(0, 80);
  const where = (e) => ({ in_nav: !!e.closest('header, nav, footer'), in_form: !!e.closest('form:not([role=search])'), in_dialog: !!e.closest('[role=dialog], dialog') });
  const out = [];
  for (const e of document.querySelectorAll('button, [role=button], input[type=button], [role=tab], [role=menuitem], summary')) {
    if (!vis(e) || e.disabled || e.getAttribute('aria-selected') === 'true') continue;  // the tab already open: nothing to try
    const role = e.getAttribute('role') === 'tab' ? 'tab' : e.getAttribute('role') === 'menuitem' ? 'menuitem' : 'button';
    out.push({ role, name: name(e), ...where(e) });
  }
  for (const e of document.querySelectorAll('select')) {
    if (!vis(e) || e.disabled) continue;
    const opts = [...e.options].filter((o) => !o.disabled && o.value !== e.value).slice(0, 3);
    for (const o of opts) out.push({ role: 'combobox', name: e.getAttribute('aria-label') || e.name || name(e), value: o.value, label: o.text.trim(), ...where(e) });
  }
  for (const a of document.querySelectorAll('a[href]')) {
    if (!vis(a)) continue;
    const box = a.closest('li, article, [role=listitem]');
    const card = !a.closest('header, nav, footer') && (!!a.querySelector('img') || (!!box && box.parentElement && box.parentElement.children.length >= 3));
    out.push({ role: 'link', name: name(a), href: a.href, card, ...where(a) });
  }
  return out.filter((x) => x.name);
}"""

# the parts of a screen that say "something happened" (url, text, open sections, dialogs, tabs, filters, video)
SNAP_JS = r"""() => {
  const vis = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const name = (e) => (e.getAttribute('aria-label') || e.innerText || e.value || '').trim().replace(/\s+/g, ' ').slice(0, 60);
  return {
    url: location.href,
    title: document.title,
    text: (document.body ? document.body.innerText : '').slice(0, 6000),
    links: document.querySelectorAll('a[href]').length,
    expanded: [...document.querySelectorAll('[aria-expanded]')].map((e) => e.getAttribute('aria-expanded')).join(','),
    hidden: [...document.querySelectorAll('[hidden]')].length,
    dialogs: [...document.querySelectorAll('[role=dialog], dialog[open], [aria-modal=true]')].filter(vis).length,
    selected: [...document.querySelectorAll('[role=tab][aria-selected=true]')].map(name).join('|'),
    selects: [...document.querySelectorAll('select')].map((s) => s.value).join('|'),
    videos: [...document.querySelectorAll('video')].map((v) => [v.paused, v.muted].join('/')).join(','),
    controls: [...document.querySelectorAll('button, [role=button], [role=tab], [role=menuitem], select')].filter(vis).map(name).filter(Boolean).sort().slice(0, 80),
  };
}"""


# the first visible content card (a link with a picture, or one of a list) that opens a page of the given type
CARD_JS = r"""(to) => {
  const vis = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const tpl = (u) => { const p = new URL(u).pathname.split('/').filter(Boolean); return p.length ? '/' + [p[0], ...p.slice(1).map(() => '*')].join('/') : '/'; };
  const all = [...document.querySelectorAll('a[href]')];
  return all.findIndex((a) => { const box = a.closest('li, article, [role=listitem]');
    const card = !a.closest('header, nav, footer') && (!!a.querySelector('img') || (!!box && box.parentElement && box.parentElement.children.length >= 3));
    return card && vis(a) && tpl(a.href) === to; });
}"""


def fingerprint(snap: dict[str, Any]) -> str:
    """Same page type + same open parts + same controls = the same screen (content such as titles is ignored)."""
    parts = [platforms.template(snap["url"]), snap["dialogs"], snap["expanded"], snap["selected"], snap["selects"], snap["controls"]]
    return hashlib.sha1(json.dumps(parts).encode()).hexdigest()[:12]


def page_name(tpl: str) -> str:
    """"/browse.html" -> "Browse", "/" -> "Home", "/movie/*" -> "Movie" (same as the dashboard's pageName)."""
    first = next((x for x in tpl.split("?")[0].split("/") if x), "")
    if not first:
        return "Home"
    w = first.rsplit(".htm", 1)[0].replace("-", " ").replace("_", " ")
    return w[:1].upper() + w[1:]


def label(a: dict[str, Any]) -> str:
    what = {"button": "press", "tab": "open tab", "menuitem": "choose menu item", "combobox": "set filter", "search": "search",
            "link": "open card" if a.get("card") else "click link"}.get(a["role"], a["role"])
    return f"{what} \"{a['name']}\"" + (f" = \"{a.get('label') or a['value']}\"" if a["role"] in ("combobox", "search") else "")


def key(a: dict[str, Any]) -> dict[str, Any]:
    """What identifies an action when it is stored or replayed (no screen-specific details)."""
    if a["role"] == "card":  # any card of that type: titles change, the kind of card does not
        return {"role": "card", "name": a["name"], "to": a["to"]}
    return {k: a[k] for k in ("role", "name", "value", "label", "selector") if a.get(k) is not None}


def call(a: dict[str, Any]) -> str:
    """The Playwright call act() makes for this action (shown with each step)."""
    if a["role"] == "card":
        return f'page.locator("a[href]").nth(first card opening a {a["to"]} page).click()'
    if a["role"] == "search":
        return f'page.locator("{a["selector"]}").fill("{a["value"]}"); .press("Enter")'
    if a["role"] == "combobox":
        return f'page.get_by_role("combobox", name="{a["name"]}").select_option("{a["value"]}")'
    return f'page.get_by_role("{a["role"]}", name="{a["name"]}", exact=True).click()'


def json_key(path: list[dict[str, Any]]) -> str:
    return json.dumps(path, sort_keys=True)


def from_json_key(k: str) -> list[dict[str, Any]]:
    return json.loads(k)


READY_JS = "() => !!document.body && document.body.innerText.trim().length >= 40"


async def ready(page: Any, seconds: float = 15) -> None:
    """Wait until the page shows real content (many OTT sites draw it a few seconds after loading); give up quietly."""
    with contextlib.suppress(Exception):
        await page.wait_for_function(READY_JS, timeout=seconds * 1000)


async def snap(page: Any) -> dict[str, Any]:
    return await asyncio.wait_for(page.evaluate(SNAP_JS), 10)


async def act(page: Any, a: dict[str, Any], timeout: int = ACT_TIMEOUT_MS) -> None:
    """Do one action the way a user would; raises when the control is not there or does not respond."""
    if a["role"] == "card":
        i = await page.evaluate(CARD_JS, a["to"])
        if i < 0:
            raise LookupError(f"no content card that opens a {a['to']} page is on the screen")
        await page.locator("a[href]").nth(i).click(timeout=timeout)
        return
    if a["role"] == "search":
        box = page.locator(a["selector"]).and_(page.locator(":visible")).first
        await box.fill(str(a["value"]), timeout=timeout)
        await box.press("Enter", timeout=timeout)
        return
    if a["role"] == "combobox":
        loc = page.get_by_role("combobox", name=a["name"], exact=True).and_(page.locator(":visible"))
        if not await loc.count():
            loc = page.locator(f"select[name=\"{a['name']}\"]:visible")
        await loc.first.select_option(a["value"], timeout=timeout)
        return
    loc = page.get_by_role(a["role"], name=a["name"], exact=True).and_(page.locator(":visible"))
    if not await loc.count():
        loc = page.get_by_text(a["name"], exact=True).and_(page.locator(":visible"))
    if not await loc.count():
        raise LookupError(f"\"{a['name']}\" ({a['role']}) is not on the screen")
    await loc.first.click(timeout=timeout)


def outcome(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """What the action changed, most telling first: another page, a dialog, a section, the content, the video, nothing."""
    b, a = urlsplit(before["url"]), urlsplit(after["url"])
    if (b.netloc, b.path, b.query) != (a.netloc, a.path, a.query):
        return {"kind": "navigates", "to": platforms.template(after["url"]), "to_url": a.path + (f"?{a.query}" if a.query else "")}
    if after["dialogs"] > before["dialogs"]:
        return {"kind": "dialog"}
    if after["dialogs"] < before["dialogs"]:
        return {"kind": "closes"}
    if before["expanded"] != after["expanded"] or before["hidden"] != after["hidden"]:
        return {"kind": "expands"}
    if before["selected"] != after["selected"] or before["selects"] != after["selects"] or before["text"] != after["text"] or before["links"] != after["links"]:
        return {"kind": "content"}
    if before["videos"] != after["videos"]:
        return {"kind": "video"}
    return {"kind": "none"}


WORDS = {"navigates": "opens a {to} page", "dialog": "opens a dialog", "closes": "closes the dialog", "expands": "opens / closes a section",
         "content": "changes what is shown", "video": "changes the video", "none": "does nothing visible",
         "leaves": "opens another app ({to})", "crash": "closes the app"}  # Android only (D-144)


def says(o: dict[str, Any]) -> str:
    return WORDS[o["kind"]].format(to=o.get("to", ""))
