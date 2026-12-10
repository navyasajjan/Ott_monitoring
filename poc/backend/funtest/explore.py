"""What is on a page (D-134, D-137): its links, buttons, inputs, forms, search box, video, heading, menu, images and
unnamed controls (COLLECT_JS), plus browser errors and failed requests while it is open (watch). The recursive
explorer that visits the pages is crawl.py (D-138)."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

from funtest import platforms

COLLECT_JS = r"""() => {
  const vis = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const name = (e) => (e.getAttribute('aria-label') || e.innerText || e.value || e.title || e.getAttribute('placeholder') || '').trim().replace(/\s+/g, ' ').slice(0, 80);
  const links = [...document.querySelectorAll('a[href]')].filter(vis).map((a) => ({ name: name(a), href: a.href }));
  const buttons = [...document.querySelectorAll('button, [role=button], input[type=button], input[type=submit]')].filter(vis)
    .map((b) => ({ name: name(b), in_form: !!b.closest('form'), submit: b.type === 'submit', in_nav: !!b.closest('header, nav, footer') }));
  const inputs = [...document.querySelectorAll('input:not([type=hidden]), textarea, select')].filter(vis)
    .map((i) => ({ name: i.getAttribute('aria-label') || i.placeholder || i.name || '', type: i.type || i.tagName.toLowerCase(), required: !!i.required }));
  const forms = [...document.querySelectorAll('form')].filter(vis).map((f, k) => ({ index: k, role: f.getAttribute('role') || '', fields: f.querySelectorAll('input, textarea, select').length }));
  const imgs = [...document.images];
  const labelled = (i) => i.getAttribute('aria-label') || i.getAttribute('aria-labelledby') || i.placeholder || i.title || (i.id && document.querySelector('label[for="' + i.id + '"]')) || i.closest('label');
  const h1 = document.querySelector('h1');
  return { title: document.title, links, buttons, inputs, forms, h1: h1 ? h1.innerText.trim().slice(0, 120) : '',
           menu: [...new Set([...document.querySelectorAll('header a[href], nav a[href]')].filter(vis).map(name).filter(Boolean))],
           broken_images: imgs.filter((i) => i.complete && i.naturalWidth === 0 && (i.currentSrc || i.src)).map((i) => (i.currentSrc || i.src).slice(0, 120)).slice(0, 10),
           no_alt: imgs.filter(vis).filter((i) => !i.hasAttribute('alt')).length,
           unnamed: [...document.querySelectorAll('button, [role=button], a[href]')].filter(vis).filter((b) => !name(b) && !b.querySelector('img[alt]:not([alt=""])')).length,
           unlabeled: [...document.querySelectorAll('input:not([type=hidden]):not([type=submit]):not([type=button]), textarea, select')].filter(vis).filter((i) => !labelled(i)).length,
           search: !!document.querySelector('input[type=search], [role=search] input'), video: !!document.querySelector('video'),
           text: (document.body ? document.body.innerText : '').slice(0, 2000) };
}"""


def watch(page: Any, p: dict[str, Any]) -> dict[str, list[str]]:
    """Browser errors and the platform's own failed requests on this page, collected while it is open."""
    seen: dict[str, list[str]] = {"js_errors": [], "bad_requests": []}
    short = lambda u: urlsplit(u).path[-80:] or u[:80]  # noqa: E731
    page.on("pageerror", lambda e: seen["js_errors"].append(str(e).splitlines()[0][:160]))
    page.on("response", lambda r: seen["bad_requests"].append(f"{r.status} {short(r.url)}")
            if r.status >= 400 and platforms.own(p, r.url) and not r.request.is_navigation_request() else None)  # the page's own status: Page opens
    page.on("requestfailed", lambda r: seen["bad_requests"].append(f"failed {short(r.url)}")
            if platforms.own(p, r.url) and r.resource_type in ("document", "script", "stylesheet", "xhr", "fetch", "image")
            and not re.search(r"ABORTED|BLOCKED", r.failure or "") else None)
    return seen


def norm(url: str) -> str:
    """One page = its path and query; the #part and a trailing slash do not make another page."""
    u = urlsplit(url)
    return f"{u.scheme}://{u.netloc}{u.path.rstrip('/') or '/'}" + (f"?{u.query}" if u.query else "")


async def page_facts(page: Any, p: dict[str, Any]) -> dict[str, Any]:
    data = await page.evaluate(COLLECT_JS)
    data["error"] = bool(re.search(p["error_text"], f"{data['title']} {data['text'][:400]}", re.I))
    return data
