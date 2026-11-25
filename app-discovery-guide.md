# App Discovery Guide: mapping the staging app for the monitor

**Goal:** in about 1–2 hours, learn exactly how the staging app behaves and write it down in `docs/app-map.md`, so the monitor can log in, play, switch audio/subtitles and recognise errors without guessing.

**App:** `https://falcon-stagweb.myplex.com/` · sign-in via `id.manoramaonline.com` (email + OTP)

**You need:** desktop Google Chrome, the POC project, `state.json` from `python check.py --login`, and a folder `docs/app-map/screens/`.

---

## Ground rules
- Staging only. Don't touch production with this account.
- Request an OTP only when you need one. Many OTP requests in a short time can lock the account.
- `state.json` and `.env` stay on your machine. Don't paste their contents anywhere.
- Write down **exact** on-screen texts (error messages, button labels). The monitor matches on them.
- Take a screenshot of every state you discover (save to `docs/app-map/screens/`).

---

## Step 1: Login behaviour 

1. Open the app in a normal Chrome window (not logged in). Note:
   - Does the home page load without login, or does it redirect straight to `id.manoramaonline.com`?
   - Which page shows the **Sign in** button? Exact label?
2. Log in with the email + OTP. Note:
   - How long until the OTP email arrives?
   - Where do you land after login (home? the page you came from?)
   - **Logged-in sign:** what proves you're logged in (profile icon, your name, "My account")? Record its selector (step 6).
3. Close and reopen Chrome later (next day if possible). Are you still logged in? That's your **session lifetime**.
4. Screenshots: `login.png`, `home-logged-in.png`.

---

## Step 2: Choose your targets

. Aim for:

| Type | How many | Notes |
|---|---|---|
| Live channel | 2–3 | Different channels; at least one with multiple audio languages |
| Movie (VOD) | 2 | One with subtitles and multiple audio tracks |
| Sports / event | 1 (if available) | Note whether it's live now or a replay |

For each, copy the **direct URL** of the player page. Then test it:
- Paste the URL in a new tab. Does it open the player directly? Does it **autoplay**?
- Name each target: `live-<slug>`, `vod-<slug>`, `sports-<slug>` (e.g. `live-manorama-news`).

**Prefer direct URLs over clicking through menus.** Menus change; URLs rarely do.

---

## Step 3: Inspect playback with DevTools (20 min)

Open a target, start playback, press **F12**, go to **Console**, and paste each snippet.

**3a. Which player library?**
```js
({shaka:!!window.shaka, hlsjs:!!window.Hls, videojs:!!window.videojs, dashjs:!!window.dashjs,
  bitmovin:!!window.bitmovin, jwplayer:!!window.jwplayer, theo:!!window.THEOplayer})
```

**3b. Is there a normal `<video>` element, and what's its state?**
```js
(() => { const v = document.querySelector('video'); if (!v) return 'NO <video> found: check iframes / shadow DOM';
  return { src: v.currentSrc, time: v.currentTime.toFixed(1), paused: v.paused, readyState: v.readyState,
    size: v.videoWidth + 'x' + v.videoHeight, drm: !!v.mediaKeys,
    textTracks: [...v.textTracks].map(t => ({kind: t.kind, lang: t.language, label: t.label, mode: t.mode})) }; })()
```
- `drm: true` → the video is DRM-protected (Encrypted Media Extensions in use).
- `NO <video> found` → run `document.querySelectorAll('iframe').length`. If > 0, the player is inside an iframe; note its `src`.

**3c. Stream type and URLs**
```js
performance.getEntriesByType('resource').map(e => e.name).filter(u => /\.m3u8|\.mpd/.test(u))
```
- `.m3u8` = HLS, `.mpd` = DASH. Note the URL **pattern** (not full tokens), e.g. `https://<cdn>/live/<channel>/master.m3u8?token=…`.

**3d. DRM licence URL**: in the **Network** tab, filter for `license|widevine|drm|wv|lic`. Note the URL pattern and status code.

**3e. Are frames really presenting?** (what the monitor will use for FROZEN)
```js
(() => { const v = document.querySelector('video'); let n = 0;
  const f = (_, m) => { n = m.presentedFrames; v.requestVideoFrameCallback(f); }; v.requestVideoFrameCallback(f);
  setTimeout(() => console.log('frames presented in 5 s:', n), 5000); })()
```
Expect roughly 120–150 for 25–30 fps. `0` while playing → tell Claude Code (rVFC may not work with this player).

**3f. Stable selector hooks**
```js
[...document.querySelectorAll('[data-testid],[data-test],[aria-label]')].slice(0, 60)
  .map(e => `${e.tagName.toLowerCase()} testid=${e.dataset.testid || e.dataset.test || ''} aria="${e.getAttribute('aria-label') || ''}"`)
```
If the app has `data-testid` attributes, use them first. They're the most stable selectors.

Record all answers in the app map (template below).

---

## Step 4: Record the flows with Playwright codegen (30 min)

From the POC folder:
```bash
playwright codegen --channel=chrome --load-storage=state.json https://falcon-stagweb.myplex.com/
```
A browser and a code window open. Record **one flow at a time**, then copy the code into `docs/app-map/flows/<flow>.py`:

| Flow | What to do while recording |
|---|---|
| `open_and_play` | Open a target URL → dismiss any popup → press Play (if not autoplay) |
| `dismiss_popups` | Every popup you meet: cookie banner, "continue watching?", app-install prompt, ad skip |
| `audio_switch` | Open player settings → audio → select each language |
| `subs_switch` | Open settings → subtitles → select a language → turn off |
| `search` | Search a known title → open the result |
| `navigation` | Click each top-nav item (Home, Live TV, Movies, Sports…) |
| `logout_state` | (optional) Log out → note what the page looks like |

**Tips**
- Hover over the player first: controls often hide until you move the mouse. The monitor must do the same (`page.mouse.move`).
- If codegen picks a long CSS path like `div:nth-child(3) > div > span`, try selecting by role or text instead in the code window's locator picker.
- Exact text of buttons (e.g. "Audio", "Subtitles", "Skip Ad") goes in the app map.

---

## Step 5: Learn the app's error states (20 min)

Break things **in your own browser only**, so you know what failures look like in this app.

| Simulate | How (DevTools) | Record |
|---|---|---|
| Stream fails to load | Network → right-click the `.m3u8`/`.mpd` request → **Block request URL** → reload | Exact error message + screenshot `error-stream.png` |
| DRM licence fails | Block the licence URL → reload | Message + `error-drm.png` |
| Slow network / buffering | Network → throttling **Slow 3G** | What the buffering spinner looks like (selector) + `buffering.png` |
| Offline | Network → **Offline** | Message + `error-offline.png` |
| Content doesn't exist | Change a digit in a movie URL | Message (404 page?) + `error-notfound.png` |
| Logged out | Open the app in an Incognito window and go to a player URL | Where it redirects + `logged-out.png` |
| Too many devices | Only if it happens naturally: don't trigger it on purpose | Exact message |

Remove all blocks and throttling afterwards (**Network → clear**).

These messages become detection rules ("if this text appears → `LICENSE_FAIL`") and give exact wording for runbooks.

---

## Step 6: Fill in `docs/app-map.md`

Copy this template and fill every field. Write **"unknown"** rather than leaving a field blank.

```markdown
# App map: <client> staging · falcon-stagweb.myplex.com
Last verified: <date> by <name>

## Login
- Home without login: loads / redirects to id.manoramaonline.com
- Sign-in button text + selector:
- Logged-in sign + selector:
- Logged-out sign (URL or element):
- OTP arrives in: <seconds>
- Session lifetime observed: <hours/days>

## Targets
| id | type | URL | autoplay | audio languages | subtitles | notes |
|---|---|---|---|---|---|---|
| live-... | live | | yes/no | | | |
| vod-... | vod | | | | | |
| sports-... | sports | | | | | |

## Player
- Library: shaka / hls.js / video.js / dash.js / other / unknown
- <video> element: direct / inside iframe (<src>) / shadow DOM
- Stream type: HLS / DASH · URL pattern:
- DRM: yes/no · licence URL pattern:
- Frames presented in 5 s (rVFC test):
- Controls hidden until mouse move: yes/no

## Selectors (from codegen; most stable first)
| Element | Selector | Fallback |
|---|---|---|
| Play button | | |
| Player settings / gear | | |
| Audio menu item | | |
| Subtitle menu item | | |
| Buffering spinner | | |
| Error overlay | | |
| Profile / logged-in sign | | |

## Popups to dismiss
| Popup | When it appears | Selector to close |
|---|---|---|

## Error messages (exact text → meaning)
| Text on screen | Meaning | Screenshot |
|---|---|---|

## Navigation (for app health later)
- Top-nav items:
- Home rails:
- Search box selector:

-
```

---

## Step 7: Hand over to Claude Code

When `docs/app-map.md`, `docs/app-map/flows/*.py` and `docs/app-map/screens/*.png` exist, paste:

> I've mapped the staging app: see `docs/app-map.md`, recorded flows in `docs/app-map/flows/`, screenshots in `docs/app-map/screens/`.
> 1. Build `pages.py` from the app map: `is_logged_in`, `open_target`, `dismiss_popups`, `play` (with mouse-move to reveal controls), `select_audio(lang)`, `select_subs(lang)`, `read_error_overlay`. Each selector gets a fallback chain (testid → role/name → text → CSS). A missing selector on a healthy page raises `SelectorMissing` → `SELECTOR_BROKEN`.
> 2. Map the recorded error texts to result codes (e.g. licence error text → `LICENSE_FAIL`, offline/stream text → `NO_START`, redirect to the sign-in domain → `SESSION_EXPIRED`).
> 3. If the player is in an iframe, use `frame_locator` for all player actions and probes.
> 4. Add the app-map targets to `targets.yaml` (`env: staging`, `auth: required`, no retries).
> 5. Run one headed check per target and show me the results table.

---

## Done when
- [ ] Every target URL opens the player directly and plays (or the Play selector is known)
- [ ] Player library, stream type, DRM and `<video>` location are known
- [ ] Logged-in and logged-out signs are recorded
- [ ] Every popup you met has a close selector
- [ ] At least 4 error states have exact text + screenshot
- [ ] Audio and subtitle switching flows are recorded (if the content has them)

Keep the app map up to date. When the app's UI changes (a `SELECTOR_BROKEN` alert), re-record the affected flow and update the map first, then the code.
