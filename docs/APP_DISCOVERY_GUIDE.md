# aha staging: app discovery guide

What the aha web app (staging) does when a real viewer uses it, written so the monitor can be built without exploring it again.

- **Site:** `https://falcon-stagweb.myplex.com` (staging). Production `aha.video` was **not** touched: it has no platform OK (CLAUDE.md rule 18).
- **Explored:** 2026-11-24, real Chrome (Playwright, `channel="chrome"`), 1280×720, with the saved login `poc/secrets/state-myplex.json`. The account is on the **GOLD Annual Plan**.
- **Method:** every fact below comes from a real click, key press or page load in that session, with timings and player state read from the page. Anything not tried is in [§11 Not verified](#11-not-verified).
- **Screenshots:** [`docs/app-discovery/`](app-discovery/). The account email is blacked out.
- **Safety:** read-only. No sign-out, no profile switch, no watchlist change, no purchase, no OTP request, no coupon claim.

---

## 1. Key facts for the monitor

| # | Fact | Why it matters |
|---|---|---|
| 1 | Player = **video.js 8 + dash.js 5.1.1** for VOD (DASH), video.js HTTP streaming for live (HLS). One `<video id="falcon-ott-videojs-player_html5_api">`. | One video element, same on every page |
| 2 | dash.js instance (path in the player notes of [app_map.yaml](../poc/app_map.yaml)) | Read audio and subtitle tracks, live state and errors directly |
| 3 | Watch pages have a **stable URL**: `/player/movie/<slug>`, `/player/channel/<slug>`, `/player/webepisode/<slug>`. Opening it directly **autoplays** (no click needed). | Targets can skip the detail page and the play button |
| 4 | The detail-page button label **depends on watch history**: "Start Watching" → "Continue Watching" (+ progress bar); "Trailer" → "Start Over". | Selectors must accept both labels (`play_button` in [app_map.yaml](../poc/app_map.yaml)) |
| 5 | Every button exists **twice** (desktop and hidden mobile copy). `.first` can pick the hidden one. | Always add `>> visible=true` |
| 6 | Player controls **auto-hide** after ~3 s; then the `<video>` sits on top of them and blocks clicks. | Move the mouse over the player, then click the button's centre |
| 7 | **Advertised languages ≠ stream languages.** *Aadi Shambhala* shows Tamil / Kannada / Malayalam on the detail page; the stream has one audio track, "Telugu Stereo". | Real case for the PRD-03 language check |
| 8 | The sampled VOD titles use a shared **test sample stream** (`d16d3ol8p8ii79.cloudfront.net/sample/falcon/4k/bheemla-nayak/.../hd_stereo_master.mpd`, 15:00) with **no DRM** (`video.mediaKeys = null`). | Staging DRM was not exercised; see §11 |
| 9 | Poster images fail with **HTTP 500** from the image resizer `d367n39kratr8p.cloudfront.net/unsafe/...`, so many cards are blank. | Known staging noise, not a playback fault; ignore 500s on images |
| 10 | Logged out, the site first shows a **language picker**, and VOD plays a **pre-roll ad** ("Advertisement … Loading ..."). Logged in (GOLD), no ad was seen. | Monitor must stay logged in or handle ads |
| 11 | A **chat bot** bubble (Zoho SalesIQ, `#zs_fl_logo`, "Hey there! How can we help you?") sits bottom-right on browse pages. | Can cover cards; not shown on the player page |
| 12 | The home page once stayed **blank for 6+ s** with DNS errors (`ERR_NAME_NOT_RESOLVED`); the next load took 1.3 s. | Allow a page-load retry before calling NO_START on browse pages |

---

## 2. Site map

| Page | URL | Reached from | Notes |
|---|---|---|---|
| Language picker | `/` (logged out, first visit) | Fresh browser | 4 checkboxes + **Save Preference** ([01](app-discovery/01-home-logged-out.png)) |
| Home | `/` or `/home` | Logo, sidebar | Hero banner carousel + rows ([02](app-discovery/02-home-logged-in.png)) |
| Search | `/search` | Sidebar | Text box, live results ([18](app-discovery/18-search-chef.png)) |
| Movies | `/movies` | Sidebar | Rows took **>5 s** to appear (12 s wait showed 6 rows, 110 cards) |
| Shows | `/shows` | Sidebar | Latest Episodes, Top Shows, Latest Seasons ([05](app-discovery/05-shows.png)) |
| Watch For Free | `/watch-for-free` | Sidebar | Autoplaying muted banner video ([06](app-discovery/06-watch-for-free.png)) |
| Offers & Benefits | `/offers` | Sidebar | Coupon cards `#coupon-card-N` ([07](app-discovery/07-offers.png)) |
| My Aha | `/my-aha` | Sidebar | Profiles, plan, Continue Watching ([08](app-discovery/08-my-aha.png)) |
| Movie detail | `/movie/<slug>` | Card click | ([10](app-discovery/10-movie-detail.png)) |
| Series detail | `/webseries/<slug>` | Card click | Seasons + episodes ([17](app-discovery/17-series-detail.png)) |
| Live detail | `/live/<slug>` | Card click | Only live item: `/live/tv9-telugu` ([15](app-discovery/15-live-detail.png)) |
| Movie player | `/player/movie/<slug>` | Start/Continue Watching | ([10-controls](app-discovery/10-movie-player-controls.png)) |
| Episode player | `/player/webepisode/<slug>` | Episode click | |
| Live player | `/player/channel/<slug>` | Start/Continue Watching on live | ([16](app-discovery/16-live-player.png)) |
| Account | `/account/info` | My Aha → Settings (gear) | Has **Sign Out**: never click ([21](app-discovery/21-myaha-settings.png)) |
| Link TV | `/activate` | My Aha → Link TV | Code entry ([21-linktv](app-discovery/21-myaha-linktv.png)) |
| Footer | `/subscription/viewplans`, `/about-us`, `/faq`, `/privacy-policy`, `/tc` | Footer | Not opened |

**Catalogue** (from `poc/runs/catalog-myplex.json`, 2,320 items): 1,340 episodes, 511 movies, 198 trailers, 99 seasons, 77 series, 54 short videos, 20 promotions, 8 micro-dramas, 6 stories, 4 micro-seasons, 2 micro-series, **1 live channel**. Access field: 2,103 none, 205 `Guest`, 11 `Subscribed`, 1 `Authorized`.

Page `<title>`: browse pages = "Watch Movies, Web Series, TV Shows, Live TV Channels on aha."; player = "Aha"; account = "Account Info"; Link TV = "Activate Device - Aha".

---

## 3. Authentication

| Item | Observed |
|---|---|
| Logged-out first visit | "Create your aha experience" language picker. Checkboxes `button[role=checkbox]` (Telugu, Tamil, Kannada, Malayalam); **Save Preference** is disabled until one is ticked. Then the home page loads. |
| Logged-out playback | Live (`/player/channel/tv9-telugu`) **plays without login**. A Guest VOD title showed "Advertisement" then "Loading ..." ([25](app-discovery/25-loggedout-movie_aadi-shambhala-mv-te-2026re.png)): pre-roll ad, no login prompt. |
| Logged-in sign | My Aha shows "Active plan: …" (text the code checks: `logged_in` in [app_map.yaml](../poc/app_map.yaml)). On 2026-11-24 the plan was **GOLD Annual Plan** (logo "aha GOLD", no ads). On **2026-11-27 it is "Quarterly Mobile"** with an **UPGRADE** button and "Upgrade to GOLD": a lower plan, so ads and limits may now apply. |
| Login flow | Email + OTP (done by hand on 2026-11-23, D-26). **Not repeated** to avoid extra OTP requests. |
| Session store | Playwright storage state works across runs (all of today's runs reused it). |
| Sign out | `/account/info` → "Sign Out". Not clicked (would end the saved session). |

**Assertion for "still logged in":** on any page, `img[alt]` logo area shows GOLD, or `/my-aha` shows the `logged_in` text; logged out → `/` shows the `logged_out` text (both in [app_map.yaml](../poc/app_map.yaml)).

---

## 4. Navigation (left sidebar)

Collapsed icon bar on the left (x 0–88). Hovering it **expands** labels over the page ([03](app-discovery/03-sidebar-hover.png)).

| Item | Selector | Goes to |
|---|---|---|
| Logo | `a[href="/"]` | `/` |
| Home | `a[href="/home"]` | `/home` |
| Search | `a[href="/search"]` | `/search` |
| Movies | `a[href="/movies"]` | `/movies` |
| Shows | `a[href="/shows"]` | `/shows` |
| Watch For Free | `a[href="/watch-for-free"]` | `/watch-for-free` |
| Offers & Benefits | `a[href="/offers"]` | `/offers` |
| My Aha | `a[href="/my-aha"]` | `/my-aha` |

Active item: orange underline bar under the icon. Each click took ~0.3 s plus data loading (rows appear 1–12 s later).

---

## 5. Browse pages

### Hero banner (Home, Shows, Watch For Free)
- Title, rating chip, year · length · genre, language buttons (e.g. "Tamil (Original)", "Kannada"; class `capitalize …`).
- Thumbnails strip: `a.cursor-pointer.block[href^="/movie/"]` / `[href^="/webseries/"]`.
- Arrows: `button[aria-label="Previous banner"]`, `button[aria-label="Next banner"]`.
- Watch For Free: muted autoplay preview `<video>` + round mute button (bottom-right of banner).

### Content rows
- Row titles are `h2/h3` (e.g. Home: "Movies to Watch", "Telugu Carousel", "Top 10", "Dhoolpet Episodes").
- Card: `div.group\/cardGrp` (Playwright: `[class*="cardGrp"]`), text = title. Hover lifts the card 15 px and shows **Watch Now** + `button[aria-label="Add to Watchlist"]`.
- Row arrows: `button[aria-label="Next slide"]`.
- Cards with a broken poster show only the title on grey (image 500, §1 #9).

**Assertions:** at least one `[class*="cardGrp"]` within 12 s; no card count of 0 on `/home`.

---

## 6. Search

| Step | Selector / text | Result |
|---|---|---|
| Open | `a[href="/search"]` | Box + "Recommended for you" grid (test items like "test FHD movie", "4K Content - Dolby Atmos", "TVOD Test") |
| Type | `getByPlaceholder("Search movies, shows & more")` | Results update as you type (API `content/v2/search/`), URL stays `/search` |
| Results | "Showing Results for chef" + tabs **All / Shows** | Cards like "Chef Mantra Project K Episode 1" |
| No results | `zzqxw` | "We don’t have that. Try searching for another…" + "Trending Movies" ([18](app-discovery/18-search-zzqxw.png)) |

**Assertion:** after typing a known title, `text=Showing Results for` within 4 s.

---

## 7. Detail pages

### Movie ([10](app-discovery/10-movie-detail.png), [13 after watching](app-discovery/13-detail-after-watch.png))
| Element | Selector | Action / result |
|---|---|---|
| Badges | text `4K`, `FHD`, rating `A`/`U` | Info only |
| Language buttons | `button:has-text("Tamil (Original)")` etc. | Switches the highlighted language on the page; **does not change the stream** (see §1 #7) |
| Show More | `button:has-text("Show More")` | Expands synopsis |
| Play | `play_button` in app_map.yaml | Opens `/player/movie/<slug>`; playback started in **2.0–2.4 s** |
| Trailer | `button:has-text("Trailer")` | Only on some titles **and only before first view**; replaced by **Start Over** |
| Watchlist | `button:has(img[alt="watchlist"])` | Not clicked (changes account) |
| Share | `button:has(img[alt="share"]) >> visible=true` | Dialog: Copy link + WhatsApp / Instagram / Gmail ([19](app-discovery/19-share.png)). **Escape does not close it**; use its X. |
| Banner preview | `<video>` with `*_REEL.mp4`, `button:has(img[alt="mute toggle"])` | Muted autoplay teaser on some titles |
| Tabs | `getByRole("tab", name="More Like This" / "Cast & Crew")` (Radix, ids `radix-…-trigger-similar/cast`) | Switches the lower panel |

### Series ([17](app-discovery/17-series-detail.png))
- Extra tab **Episodes** (`radix-…-trigger-episodes`).
- Season tabs: `button.season-tab` ("Chef mantra", "Chef Mantra Season 2", … 5 seasons).
- Episode row: title "Chef mantra Episode 1", "S1 E1", "38m", synopsis. Clicking the title → `/player/webepisode/chef-mantra-episode-1-ws-te-2021`.

### Live (`/live/tv9-telugu`, [15](app-discovery/15-live-detail.png))
- Same layout; buttons "Continue Watching" + "Start Over" (account has watched it). Play → `/player/channel/tv9-telugu`, started in **3.1 s**.

---

## 8. Player

### 8.1 Structure
| Part | Selector |
|---|---|
| Container | `div.video-js#falcon-ott-videojs-player` (classes `vjs-playing`, `vjs-user-inactive` when controls hidden) |
| Video | `video#falcon-ott-videojs-player_html5_api` (`src` = `blob:`, MSE) |
| Player library, dash.js / VHS access | see the player notes in [app_map.yaml](../poc/app_map.yaml) (read only via `player_api.py`) |
| video.js tracks | `player.audioTracks()`, `textTracks()`, `qualityLevels()` return **empty**: use dash.js or `video.textTracks` instead |

### 8.2 Controls (hover the player first; [mid-video](app-discovery/12-controls-mid-video.png))
| Control | Where | Selector | Verified result |
|---|---|---|---|
| Rating notice | top-left, first ~5 s | text `Rating A` / `Rating U` + mood tags | Replaced by title bar |
| Back | top-left | `img[alt="Back"]` | Returns to the detail page |
| Title bar | top-left | title + "Action, Horror Thriller • HD • 2h 24m" / "News • Live" | Info |
| Cast | top-right | `img[alt="Cast"]` | Not tried |
| Fullscreen | top-right | `img[alt="Maximize"]` | Not clicked; `f` key does **not** go fullscreen |
| Back 10 s | centre-left (473,360) | rewind icon | −10 s |
| Play/Pause | centre | big icon; also click anywhere on video | Toggles; **Space** also toggles |
| Forward 10 s | centre-right (809,360) | forward icon | +10 s; **ArrowRight** = +10 s |
| Seek bar | bottom, x 145–1135, y 621 | orange bar, times `07:32` / `15:00` | Click jumps there (50 % → 7:33) |
| Volume | bottom-right | `button:has(img[alt="Volume"])` | Mutes; icon changes (old selector no longer matches). **`m`** toggles mute. Slider has `+` / `-` buttons |
| Quality | bottom-centre | `quality_button` in app_map.yaml | Panel "Video Quality": **Auto (Recommended), High – Up to 1080p, Medium – Up to 720p, Low – Up to 480p** ([11-quality](app-discovery/11-player-quality-menu.png)) |
| Audio & Subtitles | bottom-centre | `audio_subs_button` in app_map.yaml | Right panel ([11](app-discovery/11-player-audio-subs-menu.png)) |
| Language pill | bottom-centre | `button:has(img[alt="Volume icon"])` (text "Telugu") | Opens the same Audio & Subtitles panel |
| Go Ad-Free | bottom-left | `button[aria-label="Go Ad-Free"]` | Present for GOLD too; not clicked |
| Panel close | top-right of panel | `panel_close` in app_map.yaml | Closes the panel only, **not** the player |

Live player ([16](app-discovery/16-live-player.png)): **LIVE** badge bottom-left, no seek bar, no ±10 s, same Quality / Audio & Subtitles buttons.

### 8.3 Audio and subtitles
| Title | Detail page says | Stream has (dash.js) | Menu shows |
|---|---|---|---|
| Aadi Shambhala | Tamil (Original), Kannada, Malayalam | audio: 1 track, label "Telugu Stereo", `mp4a.40.2`, no `lang`; text: `en` (WebVTT, role subtitle) | Audio: Telugu ✓; Subtitles: Off ✓, English |
| Tv9 Telugu (live) | Telugu (Original) | no text tracks | Audio & Subtitles button present |

- Choosing **English**: `video.textTracks[0].mode` goes `disabled → showing`; cues appear on screen ([12-subs](app-discovery/12-controls-lang-pill.png): "I will break your legs!").
- Audio switching **could not be tried**: every stream seen had one audio track.
- Audio track has **no language code**, only a label, so a language check must read `labels[0]` ("Telugu Stereo").

```js
// read tracks (VOD)
const mp = document.querySelector('.video-js').player._dashPlayer;
mp.getTracksFor('audio').map(t => ({lang: t.lang, label: t.labels?.[0]?.text}));
mp.getTracksFor('text').map(t => t.lang);
```

### 8.4 Measured playback
| Content | URL | Start | Stream | Notes |
|---|---|---|---|---|
| Aadi Shambhala (VOD) | `/player/movie/aadi-shambhala-mv-te-2026re` | 2.0–2.4 s | DASH sample `…/bheemla-nayak/1/dashhd/hd_stereo_master.mpd`, 1280×720, 15:00 | No DRM; 0 dropped frames |
| Tv9 Telugu (live) | `/player/channel/tv9-telugu` | 3.1 s (monitor run: 5.5 s) | HLS `amg01106-…playout.now3.amagi.tv/…/playlist.m3u8`, 1280×720 | `duration` reports 60 s (sliding window); 10 dropped frames in 8 s; seekable end moves (monitor `live_flat_s` 5.1 s, PASS) |
| K-Ramp (VOD) | `/player/movie/k-ramp-mv-te-2025-1055` | never | none | Dialog **"This movie not released yet, please stay tuned for the updates"** + OK ([23](app-discovery/23-free-movie-player.png)) |

---

## 9. Account area (read-only)

- **My Aha** ([08](app-discovery/08-my-aha.png)): profiles `button[aria-label^="Switch to "]` (account profile, "Kids"), `button[aria-label="Add new profile"]`, `button[aria-label="Link TV"]`, `button[aria-label="Settings"]`, "Offers & Benefits". Continue Watching cards have `button[aria-label="More options"]` (clicked: no menu appeared).
- **Account** `/account/info`: left menu Account Details, Subscription, Device Management, User Profiles, Parental Controls, Account Settings, Redeem Code, **Sign Out**. Account Details: Name, Date of Birth, Email, Gender, Registered Number ("Add mobile"), **Edit Account**.
- **Link TV** `/activate`: "Enter the code displayed on your TV screen" + **Link Device**.
- **Offers**: `button#coupon-card-1..6` (Swiggy, ACT, Jio, Paytm, Zepto, Zomato) with "Claim Now ›". Not claimed.

---

## 10. Errors, pop-ups and failure signs

| Sign | Exact text / selector | Monitor meaning |
|---|---|---|
| Unreleased title | "This movie not released yet, please stay tuned for the updates" + `OK` (code matches `not_available` in app_map.yaml) | Content not playable (catalogue issue), not a player fault |
| Pre-roll ad (guest) | "Advertisement", then "Loading ..." | Not a stall; wait for the ad to end |
| Loading spinner | "Loading ..." with two orange dots | NO_START if it stays past 15 s |
| Image resizer error | HTTP 500 on `d367n39kratr8p.cloudfront.net/unsafe/` | Ignore (cosmetic) |
| DNS errors on page load | `net::ERR_NAME_NOT_RESOLVED`, blank page | Network/monitor problem; reload once |
| video.js warning | `VIDEOJS: WARN: A plugin named "eme" already exists` | Harmless, every load |
| Chat bot | `#zs-fl-tip`, `#zs_fl_logo` | Overlay on browse pages; ignore |
| Error reporting | `POST https://error.aha.video/api/12/envelope/` (Sentry) | The app reports its own errors here |

**API endpoints seen** (host `falconstag-api.myplex.com`): `content/v2/properties/…`, `content/v2/carousel/<name>`, `content/v2/contentDetail/`, `content/v2/similar/`, `content/v2/search/`, `content/v2/stream/` (returns the stream URL before playback), `user/v2/content/<id>/favorite/`.

---

## 11. Not verified

| Feature | Why |
|---|---|
| Login / OTP flow end to end | Done once on 2026-11-23 (D-26); not repeated to avoid OTP requests |
| Session expiry (401/403) behaviour | Would need an expired session; not forced |
| **DRM (Widevine) on staging** | No sampled title used DRM (`mediaKeys` null). Need a DRM title from the platform team |
| Audio language switching | Every stream seen had one audio track |
| Quality switching effect | Menu opened, no level chosen |
| Fullscreen, Cast | Not clicked (`f` key does nothing) |
| Watchlist add/remove, profile switch (Kids), Add Profile, Edit Account, Sign Out, Redeem Code, Parental Controls, Subscription, Device Management | Change account state |
| Link TV with a code, coupon "Claim Now", Share targets | Leave the app or change state |
| Ads for a logged-in non-GOLD account | Only GOLD and logged-out were tried |
| TVOD / paid ("Subscribed") titles | Purchase flow; not tried |
| Cast & Crew tab | Click was blocked by the open Share dialog |
| Footer pages, chat bot, mobile layout | Out of scope for playback monitoring |
| Production `aha.video` | No platform OK |
