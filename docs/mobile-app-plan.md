# Mobile app monitoring (Android first, iOS later)

Status, **2026-12-09:** Android works on one emulator with Google's demo player (M1, M2, M3, M4 done). Waiting for the aha APK (M5). Decisions: D-126 (aha's OK), D-127 (Android checks), D-128 (staging / production), D-129 (Live Run sound).

**2026-12-10, Functional Tests for apps (D-144):** besides playback checks, an app can now be explored and tested like the web site (Functional Tests, `device: android` in `config/platforms/`): every screen, button, tab, card, Back, rotation, start time, player, accessibility, user journeys, on one or more emulators. Proven on the Media3 demo app; aha's app waits for its staging APK and the user's OK (aha-android.yaml is locked).

## How it works

A target with `device: android` and `app: <key>` plays on an emulator or phone instead of Chrome. Everything after the reading is the web check's own: the same `decide()`, thresholds, results, incidents, Slack, History and Devices page.

| Step | Web | Android |
|---|---|---|
| Open | Chrome opens the site | adb opens the app on the stream, or Appium taps like a viewer (`open_steps`) |
| Read every second | video clock, frames shown, ready state | media session (position, playing / buffering / error) and frames shown (SurfaceFlinger, the video's BLAST layer) |
| Black / frozen | ffmpeg on the clip, video area only | ffmpeg on `adb screenrecord`, video layer's area only |
| Sound | decoded audio (Docker: ffmpeg silence) | not checked yet (the recorder has no audio) |
| Judge | `decide()` | the same `decide()` |

Code: `poc/backend/monitor/devices/` (android.py, readings.py, adb.py, appium.py). Screen names: `poc/backend/config/app_map.android.yaml`. Fault table: `python -m monitor.cli.inject_android`. Commands: README → Commands → Android.

## What was proven on the emulator (Pixel_9a AVD, Android 17, Widevine L3)

- Clear and Widevine (DRM) test videos play and PASS; **DRM video is not black** in the emulator's screen recording.
- Android fault table: block_playlist, delay_segments, live_stalled, video_gap, black_video and audio_only CAUGHT; live_none, dark_scene and static_scene PASS.
- Appium opens the demo player's list and taps through to a video, the path the aha app will use.

## Limits and what to do about them

| Limit | What to do |
|---|---|
| Emulator DRM is the basic level (L3) | Ask aha to allow L3 (software DRM, usually SD) for the monitor's staging account |
| The aha app may block emulators | Ask aha for a staging build without the emulator / root block |
| The app may block screen recording | Ask aha for a staging build that allows it; frames and player state work either way |
| Sound not checked on Android | Next: record the emulator's sound on this PC |
| One emulator = one stream at a time | More emulators (about 4 on this PC) or a Linux server; then a device table |
| iOS Simulator cannot play DRM | A Mac, an iPhone and a signed test build |

**Emulator only (user's choice, 2026-12-09): no real phone.** Everything above is solved on aha's side, so the request to
aha is: (1) the **staging** APK, (2) runs on an emulator, (3) L3 / software DRM allowed for the monitor account,
(4) screen recording allowed.

## Next (M5): the aha app

1. The aha team sends the **staging APK** (the 4 points above); the user puts the file on this PC and gives its path; Claude installs it on the emulator and checks: does it start, does Tv9 play.
2. Log in once on the emulator (the user types the OTP, Safety 7).
3. Fill in `app_map.android.yaml` for aha: package, the steps to a title, the play button, the logged-out sign.
4. One live channel, then movies, shows, trailers and shorts, staging first.
5. Production only after a non-personal production account exists, at 1 stream (D-126, D-128).
