# PRD-15 · Remaining Validations — Test Suite

**OTT Viewer-Side Monitor · YuppTV** · v1.0 · 26 Nov 2026
**Extends:** PRD v2.0 (PRD-01 Auth, PRD-02 Playback, PRD-03 Audio/Subtitles, PRD-04 Content, PRD-05 Sweep, PRD-07 Eval, PRD-10 Tiered probing)
**Builds on:** the working POC (`poc/check.py`, `sweep.py`, `inject.py`, dashboard, 129 tests)

---

## 1. Purpose

The POC already checks that playback **starts, keeps playing, doesn't buffer, freeze, go black or stall on live**, and the sweep plays every catalogue title once. This PRD covers the requirement items the POC **does not test yet**:

| Requirement area | Item | POC today | This PRD |
|---|---|---|---|
| Authentication | Session valid | ✅ basic | TC-A1 (expiry test on platform) |
| | Logout works | ❌ | TC-A2 |
| | Session lifetime | ❌ | TC-A3 |
| | Subscription / entitlement | ❌ | TC-A4, TC-A5 |
| | Login + OTP | ⛔ blocked (OTP) | TC-A6 |
| Playback | Missing / unavailable content classified correctly | 🟡 partial (NOT_AVAILABLE) | TC-B1, TC-B2 |
| | Video quality / resolution / ABR | 🟡 BR-209 only | TC-C1, TC-C2 |
| | Playback controls (pause, seek) | ❌ | TC-C3 |
| | Stream check without a browser | ❌ | TC-C4 (playlist probe) |
| | Audio–video sync | ❌ | TC-C5 (deferred) |
| Content validation | Right title / metadata | ❌ | TC-D1 |
| | Right length (not truncated / wrong file) | ❌ | TC-D2 |
| | Audio tracks present + switching | ❌ | TC-E1, TC-E2 |
| | Spoken language matches label | ❌ | TC-E3 (AI, Phase 4) |
| | Subtitles present, load, show, turn off | ❌ | TC-F1 – TC-F4 |
| Lab proof | Network-level faults | 🟡 inject.py only | TC-G1 (chaos proxy) |

**Out of scope (needs platform ownership or permission):** load/stress tests, penetration tests, API tests against the platform, geo/VPN-detection tests, DRM licence-server testing.

---

## 2. Phase 0 — Prerequisites (do first)

| # | Item | Why | Owner |
|---|---|---|---|
| P0-1 | Fix false failures: slow start counted as `BUFFERING` (5/100) | Every new test sits on top of the playback check | Claude Code |
| P0-2 | Play-button wait → 20 s | Removes late-button `ERROR`s in the sweep | Claude Code |
| P0-3 | `inject.py` refuses any platform target | No fault injection on aha/Manorama, ever | Claude Code |
| P0-4 | Identify aha's player library (Shaka / hls.js / other) and its API object | Track lists and quality come from the player API | Claude Code + DevTools |
| P0-5 | From Tech Ops: 2–3 **multi-audio** titles, 2–3 **subtitle** titles, 1 **premium** title, expected tracks for each | aha staging has none today — blocks E and F | You → Tech Ops |
| P0-6 | Optional: 1 **free (unsubscribed)** account | Only way to test the paywall (TC-A5) | You → Tech Ops |
| P0-7 | Optional: monitoring account with **fixed OTP** | Unblocks TC-A2 and TC-A6 | You → Tech Ops |
| P0-8 | Docker/Linux run (Xvfb + PulseAudio) | Audio recording → silence and language checks | Admin/VM |

Tests that depend on a missing prerequisite report **`BLOCKED`** with the reason. They never report `FAIL`.

---

## 3. Shared rules

- **BR-1501 Viewer-level only.** Everything is done through the app UI, the player in our own browser, and the network requests the app makes itself. No modified URLs, no token reuse outside the app's own validity window, no bypass of DRM, Akamai, geo or paywall.
- **BR-1502 Platform safety.** One playback at a time, no automatic retries on platform targets (BR-001), kill switch respected, Tech Ops OK for batches.
- **BR-1503 Lab before alert.** A new test runs in **shadow mode** (recorded and shown on the dashboard, no alerts) until its lab case passes: catch rate ≥ 95% and ≤ 1 false fail per 100 clean runs (PRD-07, BR-007).
- **BR-1504 Unknown ≠ fail.** If a selector, menu or player API is missing, report `SELECTOR_BROKEN` / `INCONCLUSIVE` with a screenshot. Only report `FAIL` when the evidence is positive.
- **BR-1505 Restore state.** After switching audio, subtitles or quality, put the defaults back (BR-305), so the next check starts clean.
- **BR-1506 Evidence.** Every result writes the step log, screenshot(s), the relevant player readings and the network lines (tokens stripped) into the run folder. The dashboard shows them under the right **Source** label.
- **BR-1507 Expected values come from config.** `targets.yaml` / `catalogue.yaml` hold `expected.audio`, `expected.subs`, `expected.duration_min`, `expected.title`, `tier` (free/premium). If none is configured, read it from the detail page (and say so in the result).

Result statuses: `PASS · FAIL · WARN · BLOCKED · NOT_AVAILABLE · INCONCLUSIVE · ERROR · MONITOR_ERROR` (unchanged).

---

## 4. Test cases

Format per test: **What → How → Pass → Fail codes → Edge cases → Lab proof → Schedule.**

### A · Account & access

#### TC-A1 Session expiry detection
- **What:** the monitor notices when the saved login stops working, and stops content checks.
- **How:** load home with `state.json` → check the profile element is visible and there's no login redirect.
- **Pass:** logged in. **Fail:** `SESSION_EXPIRED` (P1). All content checks pause (BR-003) and the dashboard shows them as `BLOCKED: session`.
- **Edge:** a 401/403 during playback → run TC-A1 first; if the session is fine, the failure belongs to the title, not the session.
- **Lab:** a copy of `state.json` with the auth cookies removed → expect `SESSION_EXPIRED` 10/10, and zero content `FAIL`s in that cycle.
- **Schedule:** start of every cycle (already planned, ~free).

#### TC-A2 Logout
- **What:** logout really ends the session.
- **How:** in a **separate browser context from a fresh login** (never the shared `state.json` session, or logout would kill the monitor's own session) → click Logout → check the login page shows → open a protected page directly → expect a redirect to login → press Back → no playable content.
- **Pass:** all three. **Fail:** `LOGOUT_BROKEN` (P2): the session survives logout.
- **Edge:** without a fixed-OTP monitoring account a fresh login isn't possible → `BLOCKED: needs monitoring account`. Manual "Run now" only.
- **Lab:** local test app with a fake login (cookie set/clear) to check that the steps detect a session that survives logout.
- **Schedule:** 1×/day, monitoring account only.

#### TC-A3 Session lifetime
- **What:** catch a sudden change in how long a login lasts (e.g. a config bug logging everyone out after 1 h).
- **How:** passive. Store `logged_in_at` next to `state.json`. When TC-A1 first finds it expired, record `lifetime = expired_at − logged_in_at`.
- **Pass:** lifetime ≥ 50% of the 7-day median. **Warn:** `SESSION_LIFETIME_DROP`.
- **Edge:** fewer than 3 data points → `INCONCLUSIVE` (no baseline yet). A manual logout doesn't count.
- **Lab:** unit test on the lifetime/median rule with synthetic timestamps.
- **Schedule:** no extra load (piggybacks on TC-A1).

#### TC-A4 Subscription / entitlement (subscribed account)
- **What:** a paying user can still watch premium content.
- **How:** (1) account/plan page → plan name shown, status active, expiry date read. (2) open the configured **premium title** → a **Play** button shows (not Subscribe/Upgrade) → press Play → playback starts (reuses PRD-02).
- **Pass:** both. **Fail:** `ENTITLEMENT_BROKEN` (P1): premium title shows Subscribe or refuses playback (403 on licence/playlist) while the plan is active. **Warn:** `PLAN_EXPIRING` (expiry < 7 days), so the monitor's own account doesn't lapse silently.
- **Edge:** plan page layout changed → `SELECTOR_BROKEN`, not FAIL. Plan actually expired → `BLOCKED: account expired` + maintainer alert (it's our problem, not the platform's).
- **Lab:** local test page with a "Subscribe" state → expect `ENTITLEMENT_BROKEN`.
- **Schedule:** 2×/day.

#### TC-A5 Paywall holds (free account)
- **What:** a non-paying user can't watch premium content (revenue leak).
- **How:** free account → premium title → expect Subscribe/lock, no playback. If a Play button exists, press it and expect refusal within 15 s.
- **Pass:** locked. **Fail:** `PAYWALL_OPEN` (P1): premium content plays for a free user.
- **Edge:** no free account → `BLOCKED`. Free preview/trailer playing is not a leak: configure `expected.preview_allowed`.
- **Schedule:** 1×/day.

#### TC-A6 Full login + OTP
As PRD-01. Stays **`BLOCKED`** until a monitoring account with a fixed OTP (or an approved OTP inbox) exists. **Never** read OTPs from a personal phone or inbox.

---

### B · Availability

#### TC-B1 Missing vs. unavailable classification
- **What:** tell "broken" apart from "not meant to play yet".
- **How:** on the detail page, classify using text patterns from the app map (`app_map.yaml → unavailable_patterns`):

| What the page shows | Result |
|---|---|
| "Coming soon" / future release date | `NOT_AVAILABLE: not_released` |
| Region/geo message | `NOT_AVAILABLE: geo` |
| Detail page 404, or title absent from 2 catalogue crawls | `NOT_AVAILABLE: retired` (BR-503) |
| Listed, no Play button, no explanation | **FAIL `PLAY_MISSING`** |
| Play button present but playback refused | Normal playback rules (PRD-02) |
| Unknown message | `INCONCLUSIVE` + screenshot, so a pattern can be added |

- **Edge:** live channel off-air per EPG → `NOT_AVAILABLE: off_air`, not a failure.
- **Lab:** saved HTML snapshots of each page type → classifier unit tests (no network).
- **Schedule:** part of every sweep/check (free).

#### TC-B2 App error messages
- **What:** capture the app's own error dialog instead of just "didn't start".
- **How:** during the start window, watch for the error overlay/dialog selector; read its text and error code.
- **Fail:** `APP_ERROR:<code>` with the message text in the result. The reason shown on the dashboard becomes the app's own words.
- **Lab:** local player page that shows a fake error dialog.

---

### C · Playback quality & controls

#### TC-C1 Video quality / ABR
- **What:** the picture is actually HD, isn't stuck at low quality, and isn't dropping frames.
- **How:** over the playback window, sample every 1 s: `videoWidth/videoHeight`, `getVideoPlaybackQuality()` (dropped/total frames), and the player API's variant list + active variant (P0-4).
- **Rules:**

| Rule | Condition | Result |
|---|---|---|
| Low resolution | height < 360 for the whole window (BR-209) | WARN `LOW_RES` |
| Stuck low | after 20 s still at the lowest variant while ≥ 2 higher variants exist and no stalls | WARN `ABR_STUCK_LOW` |
| Dropped frames | dropped / total > 10% | WARN `DROPPED_FRAMES` |
| Top quality missing | highest variant < `expected.max_height` (e.g. 1080) | WARN `TOP_QUALITY_MISSING` |

- **Edge:** our own machine can cause drops and low quality (slow CPU, Xvfb, network). If the public control stream shows the same in the same cycle → `MONITOR_ERROR`, not a platform warning (BR-004).
- **Lab:** chaos-proxy `throttle` → expect `ABR_STUCK_LOW`; clean stream → no warning.
- **Schedule:** every playback check (readings only, no extra load).

#### TC-C2 Manual quality switch
- **What:** the quality menu works.
- **How:** open the quality menu → pick the highest and the lowest option → within 10 s `videoHeight` changes accordingly and playback continues (no stall > 3 s) → restore Auto.
- **Fail:** `QUALITY_SWITCH_BROKEN`. No quality menu in the app → `NOT_AVAILABLE`.
- **Schedule:** 1×/day per priority channel and 1 VOD title.

#### TC-C3 Playback controls
- **What:** pause, resume and seek work.
- **How (VOD):** pause → `paused=true` and frames stop for 3 s → resume → frames move within 3 s → seek to 50% (via the progress bar or player API) → `currentTime` within ±5 s of the target and frames moving within 8 s.
- **How (live):** pause → resume → playback continues (allow "jump to live").
- **Fail:** `PAUSE_BROKEN` / `RESUME_BROKEN` / `SEEK_BROKEN`.
- **Edge:** seek lands on an ad break → allow up to 30 s before deciding; channel without DVR → seek skipped.
- **Lab:** local player + chaos-proxy `statusCode 404` on the segment at 50% → expect `SEEK_BROKEN`.
- **Schedule:** 1×/day per priority target; one random VOD title per sweep batch.

#### TC-C4 Playlist-only probe (T0, no browser)
- **What:** a cheap check between full playbacks (PRD-10).
- **How:** use only the **master playlist URL the app itself requested in the last full check**, within its validity, with the same headers. Fetch master → parse variants → fetch one media playlist → `HEAD`/small GET of the newest segment. Live: media sequence must advance between two fetches one target-duration apart.
- **Pass:** all 200, parse OK, segment > 0 bytes, live sequence advancing. **Fail:** `PLAYLIST_ERROR` / `SEGMENT_ERROR` / `LIVE_STALLED`.
- **Rules:** never edit or extend tokens. A 401/403 (expired URL) → **not a failure**; schedule a full T1 check instead. No licence requests. Only with Tech Ops OK on the request rate (PRD-10 budget).
- **Lab:** chaos-proxy playlist 404, segment 404, frozen live playlist → each detected; clean → PASS.
- **Schedule:** priority live channels every 5 min between T1 checks (after approval).

#### TC-C5 Audio–video sync — **deferred**
Possible only with known cues (flash + beep). Lab method: an ffmpeg test stream with a flash/beep every 2 s → measure the offset in the recording. On the platform it needs a canary title from the platform team. Not built now.

---

### D · Content correctness

#### TC-D1 Right title / metadata
- **What:** clicking a title plays that title.
- **How:** (L1) if the content ID is visible in the playlist URL or page data → it must equal the expected ID. (L2) player overlay title vs detail-page title vs `expected.title`, fuzzy match ≥ 0.85.
- **Fail:** `WRONG_CONTENT` only on a **positive** mismatch (L1 different ID, or L2 a different title on 2 reads). No title visible → `INCONCLUSIVE`.
- **Lab:** local player page that shows a different title → `WRONG_CONTENT`; matching → PASS.
- **Schedule:** every check (free).

#### TC-D2 Right length
- **What:** catch truncated files, trailers played instead of movies, wrong episodes.
- **How:** read `video.duration` after metadata loads → compare with the catalogue duration.
- **Rules:** VOD: |difference| > max(2 min, 3%) → FAIL `DURATION_MISMATCH`. A movie under 10 min when the catalogue says > 60 → FAIL `DURATION_MISMATCH: likely trailer`. Live: duration must be `Infinity` or growing → otherwise WARN `LIVE_NOT_LIVE`.
- **Edge:** catalogue without a duration → record it only (baseline), no verdict. Ads stitched into the stream add length → per-platform tolerance in config.
- **Lab:** local test VOD with the wrong length in config → FAIL.
- **Schedule:** every check (free).

#### TC-D3 Live channel identity (logo/OCR)
As PRD-04 L2.5/L2.6. **Shadow mode** until a golden set exists. Not part of this build.

---

### E · Audio

#### TC-E1 Audio tracks present
- **What:** every advertised language exists.
- **How:** read tracks from the player API (`shaka.getAudioLanguages()` / `hls.audioTracks`); fallback: the UI audio menu. Compare with `expected.audio` (or the languages shown on the detail page).
- **Fail:** `TRACK_MISSING:<lang>`. **Fail:** `TRACK_MENU_MISMATCH`: the menu shows a language the player doesn't have (or the reverse).
- **Edge:** `video.audioTracks` is off by default in Chrome → never rely on it. Language codes differ (`tel`/`te`/"Telugu") → normalise with a code map.
- **Lab:** local multi-audio HLS (ffmpeg, 2 audio renditions, different tones) → remove one in config → `TRACK_MISSING`.

#### TC-E2 Audio switching
- **What:** selecting a language actually changes the audio.
- **How:** per track: select it in the UI → within 5 s check (1) the player API reports it active, (2) the network shows a new audio playlist/segment request for that rendition, (3) playback continues (no stall > 3 s), (4) on Linux/Docker: record 8 s → `silencedetect` → not silent (BR-301). Restore the default.
- **Fail:** `AUDIO_SWITCH_FAILED` (1 or 2 false), `AUDIO_SWITCH_STALL` (3), `AUDIO_SILENT:<lang>` (4).
- **Edge:** Windows/no PulseAudio → step 4 = `INCONCLUSIVE: no audio capture`; steps 1–3 still decide. Quiet scene → re-sample 60 s later before `AUDIO_SILENT` (BR-303).
- **Lab:** local multi-audio stream with one rendition silent → `AUDIO_SILENT` 10/10; a broken rendition URL via chaos proxy → `AUDIO_SWITCH_FAILED`.
- **Schedule:** multi-audio titles 1×/day; priority channels every 6 h.

#### TC-E3 Spoken language — **Phase 4, AI**
- **What:** the "Telugu" track is actually Telugu.
- **How:** after TC-E2 step 4, run **faster-whisper** (`small`, `vad_filter=True`, CPU) language ID on 2 samples × 10 s at different offsets.
- **Rules:** BR-302: different top language with p ≥ 0.7 on both samples → FAIL `AUDIO_WRONG_LANG`; p < 0.7 → `INCONCLUSIVE`; no speech → re-sample (BR-303). Code-mixed titles use `allowed_langs`.
- **Shadow mode per language** until the golden set shows ≥ 95% accuracy for that language. Weak languages (measure Telugu, Kannada, Malayalam first) stay shadow or move to `medium`.
- **Schedule:** same as TC-E2, only on tracks that passed TC-E2.

---

### F · Subtitles

#### TC-F1 Subtitle tracks present
- **How:** player API text tracks (`getTextTracks()` / `hls.subtitleTracks`) + `video.textTracks` + the UI menu, vs `expected.subs`.
- **Fail:** `SUBS_MISSING:<lang>`, `SUBS_MENU_MISMATCH`.

#### TC-F2 Subtitles load
- **How:** select the track → expect a subtitle request (VTT/TTML/SRT file or subtitle segments) within 10 s → 200 and non-empty → parse (`webvtt-py` for WebVTT; simple XML parse for TTML) → ≥ 1 cue, cue times inside the duration.
- **Fail:** `SUBS_NOT_REQUESTED` (nothing fetched), `SUBS_NOT_LOADING` (4xx/5xx), `SUBS_EMPTY` (0 cues), `SUBS_BAD_TIMING` (cues outside the duration).

#### TC-F3 Subtitles show on screen
- **How:** pick a moment with dialogue **from the cue file itself** (seek to just before a cue), then for 20 s check: `activeCues` changes ≥ 1 time **and** the subtitle overlay (native cue box or the app's own subtitle element) is visible with non-empty text.
- **Fail:** `SUBS_NOT_RENDERED` (cue active, nothing on screen), `SUBS_FROZEN` (video moves, cue text doesn't change for > 2 cue lengths), `SUBS_OUT_OF_SYNC` (shown text ≠ the cue for the current time, ±1 s).
- **Edge:** image-based subtitles → `INCONCLUSIVE` (OCR later, EasyOCR). App renders subtitles itself → read its element; selector from the app map.

#### TC-F4 Subtitles off & seek
- **How:** turn off → overlay empty within 3 s → turn on → seek +60 s → the shown cue matches the new time.
- **Fail:** `SUBS_STUCK_ON`, `SUBS_STUCK_AFTER_SEEK`. Restore the default.

- **Lab (F1–F4):** local HLS with WebVTT (ffmpeg + a generated `.vtt`): remove the file (chaos proxy 404) → `SUBS_NOT_LOADING`; empty VTT → `SUBS_EMPTY`; shifted cue times → `SUBS_BAD_TIMING`; clean → PASS.
- **Schedule:** subtitle titles 1×/day; priority channels with subtitles every 6 h.

---

### G · Lab

#### TC-G1 Chaos-proxy fault matrix
Self-hosted `eyevinn/chaos-stream-proxy` (Docker), **lab targets only**. The fault matrix covers playback (timeout, 404 playlist/segment, delay, throttle) plus the new cases above (audio rendition 404, subtitle 404, frozen live playlist). Each fault runs N times (5 by default, 60 for the confidence report) and records the catch rate and false alarms. Runs in CI (N=3) on every PR.

---

## 5. New result codes

| Code | Status | Priority |
|---|---|---|
| `LOGOUT_BROKEN` | FAIL | P2 |
| `SESSION_LIFETIME_DROP` | WARN | P3 |
| `ENTITLEMENT_BROKEN` | FAIL | P1 |
| `PLAN_EXPIRING` | WARN | P3 (maintainer) |
| `PAYWALL_OPEN` | FAIL | P1 |
| `PLAY_MISSING` | FAIL | P2 |
| `APP_ERROR:<code>` | FAIL | P2 |
| `LOW_RES`, `ABR_STUCK_LOW`, `DROPPED_FRAMES`, `TOP_QUALITY_MISSING` | WARN | P3 |
| `QUALITY_SWITCH_BROKEN` | FAIL | P3 |
| `PAUSE_BROKEN`, `RESUME_BROKEN`, `SEEK_BROKEN` | FAIL | P2 |
| `PLAYLIST_ERROR`, `SEGMENT_ERROR` | FAIL | P1 (live) / P2 |
| `WRONG_CONTENT` | FAIL | P1 |
| `DURATION_MISMATCH`, `LIVE_NOT_LIVE` | FAIL / WARN | P2 |
| `TRACK_MISSING`, `TRACK_MENU_MISMATCH` | FAIL | P2 |
| `AUDIO_SWITCH_FAILED`, `AUDIO_SWITCH_STALL`, `AUDIO_SILENT` | FAIL | P2 |
| `AUDIO_WRONG_LANG` | FAIL | P2 |
| `SUBS_MISSING`, `SUBS_MENU_MISMATCH`, `SUBS_NOT_REQUESTED`, `SUBS_NOT_LOADING`, `SUBS_EMPTY`, `SUBS_BAD_TIMING`, `SUBS_NOT_RENDERED`, `SUBS_FROZEN`, `SUBS_OUT_OF_SYNC`, `SUBS_STUCK_ON`, `SUBS_STUCK_AFTER_SEEK` | FAIL | P3 |

Alerting stays as today: 2 consecutive fails → incident; Slack when it's enabled.

---

## 6. Load budget (per day, aha staging)

| Test | Extra playbacks/day |
|---|---|
| A1, A3, B1, B2, C1, D1, D2 | 0 (run inside existing checks) |
| A2 + A4 + A5 | ~4 |
| C2 + C3 | ~6 + 1 per sweep batch |
| E1–E3 | ~(multi-audio titles × tracks) ≈ 10 |
| F1–F4 | ~(subtitle titles × tracks) ≈ 6 |
| C4 playlist probe | 0 playbacks, ~12 small requests/hour/channel (after Tech Ops OK) |

Total **≈ 30 extra playbacks/day**: within the current one-at-a-time budget.

---

## 7. Build plan

| Phase | Tests | New dependencies | Done when |
|---|---|---|---|
| **0** | P0-1 … P0-4, ask Tech Ops for P0-5 … P0-7 | none | False fails ≤ 1/100; player library known; titles requested |
| **1** | A1 (platform test), A3, A4, B1, B2, D1, D2, C3 | none | Lab cases pass; 3 days in shadow with no false fails |
| **2** | C1, C2, TC-G1 chaos lab | Docker image `eyevinn/chaos-stream-proxy` | Fault matrix ≥ 95% catch, clean runs PASS |
| **3** | E1, E2, F1–F4 | `webvtt-py` | Needs P0-5 titles; lab + platform titles pass |
| **4** | E3 spoken language | `faster-whisper` | Golden set ≥ 95% per language; needs P0-8 |
| **5** | C4 playlist probe, A2, A5, A6 | none | Needs Tech Ops OK / monitoring + free accounts |

After each phase: update `decisions.md`, the worklog and the dashboard (new check types visible, with their source labels), and send a 3-line manager update.

---

## 8. Code layout

```
poc/
  checks/
    account.py       # A1–A6
    availability.py  # B1–B2
    quality.py       # C1–C3
    playlist.py      # C4
    content.py       # D1–D2
    audio.py         # E1–E3
    subtitles.py     # F1–F4
  player_api.py      # one place that talks to Shaka / hls.js / UI fallback
  decide.py          # all verdict rules stay pure functions (BR-701)
lab/
  chaos.py           # proxy URL builder + fault matrix
  media/             # ffmpeg-made multi-audio + VTT test streams
tests/
  test_<area>.py     # one file per area: decide() rules + saved-HTML classifiers
```

Keep it lean: no new framework, no database. Each check returns the same `result.json` shape as today, plus `check_type`.

---

## 9. Acceptance (whole PRD)

- Every test in sections A–F either runs or reports `BLOCKED` with a reason. None is silently skipped.
- Every test has a lab case; catch rate ≥ 95% and ≤ 1 false fail per 100 clean runs before alerts are switched on.
- No test touches a platform target with injected faults, modified URLs or retries.
- No credential, OTP or token in any log, screenshot or result (CI grep check).
- The dashboard shows each new check type, its status, its reason and its evidence.

---

## 10. Paste for Claude Code

```
Read docs/PRD-15-validations.md. Start with Phase 0 only:
1. Fix slow-start being counted as BUFFERING; re-run the 100-run false-fail test.
2. Play-button wait to 20 s.
3. inject.py: refuse any platform target (aha/Manorama), with a test.
4. Find aha's player library and how to reach its API from page JS
   (audio tracks, text tracks, variants). Write it into the app map.
No new checks yet. Show me the results and the player-API findings first.
```