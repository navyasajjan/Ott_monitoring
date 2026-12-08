# Mobile app monitoring plan (Android first, iOS later)

Status: **suggestion only, 2026-12-08.** Nothing is built or installed. It waits for the aha team's written OK, a staging APK and one Android phone.

## The idea in one line

Use **Appium**, a free tool that drives Android and iOS apps from one codebase, the way Playwright drives Chrome. Android comes first; iOS later reuses the same code with a different driver.

## How it works from the web dashboard

| Part | What changes |
|---|---|
| Dashboard | The device dropdown in the top bar already lists Web, Android and iOS ([labels.ts](../poc/frontend/src/constants/labels.ts) `DEVICES`); only Web is on today. Picking Android sends checks to the phone. |
| Jobs | Each job gets a device field: `web`, `android` or `ios`. |
| Workers | The Chrome worker keeps taking web jobs. A new **phone worker** runs on the PC the phone is plugged into (USB) and takes only Android jobs. Later, a Mac with an iPhone does the same for iOS. |
| Screen names | One screen list per device: `app_map.yaml` stays for web; new `app_map.android.yaml` and `app_map.ios.yaml` hold the app's own button names. |
| Detection rules | Unchanged: won't start, buffering, freeze, black, silent. Only the way we collect video and sound changes. |
| New "Devices" page | Lists the connected phones, their battery, the app version and a live screenshot. |

## The big risk: check it first

On a phone, DRM-protected video usually shows as **black** in screenshots and screen recordings. If that happens, we can't use the picture to spot freeze or black screen. Three ways around it:

1. **Player events from the phone's log** (buffering, error, playing). Needs a staging app build that writes them.
2. **A test build that allows screen capture**, asked from the aha team.
3. **An HDMI capture card** that records the real picture the way a TV receives it.

So the first step is a **1-day test with one real Android phone**: open the app, play one channel, and see whether the video can be read at all.

## Order of work

1. **Ask the aha platform team** (CLAUDE.md Safety 3, as with web):
   - written OK for testing the app on staging;
   - a staging APK, ideally one that writes player logs;
   - confirmation that our monitor account works in the app.
2. **Prepare the phone.** Use a real Android phone, not an emulator: emulators usually fail DRM, and many apps block them. Install the Android tools (`adb`) and Appium on this PC, only after asking (Safety 1).
3. **1-day test.** Log in (the user types the OTP on the phone, Safety 7), play one channel, and check whether the video is readable.
4. **Connect it.** Add the phone worker and the device field on jobs, then switch Android on in the dashboard.
5. **iOS later.** Needs a Mac, an iPhone and a signed test build of the app. The Appium code, the dashboard and the rules carry over.

## Limits to keep

- One phone plays one stream at a time.
- No automatic retries on aha (BR-001).
- With more phones, the project's **Streams at once** limit (aha: 4, D-109) counts all devices together, not each one.

## Next step

Ask the aha team for the written OK for app testing on staging and a staging APK, and get one Android phone. Then plan the 1-day test.
