# PhotoBridge for iPhone

Sends the original photos and videos from an iPhone to the PhotoBridge app on a PC.
It only reads the photo library. A green tick means the PC has confirmed that file.

Needs iOS 26 or later, and PhotoBridge 0.6 or later on the PC. With 0.7 on both, the app also tells the PC whether each item came from the camera, is a screen capture, or was added later (AirDrop, downloads), so only your own captures go on to Google Photos.

## Reinstall (every 7 days)

With a free Apple ID the app stops opening after 7 days. Settings in the app shows when.

**Install over the old app. Do not delete it first:** deleting it removes the pairing and the record of what was sent.

1. Connect the iPhone to the Mac and unlock it.
2. In `ios/App.xcconfig`, raise `CURRENT_PROJECT_VERSION` by 1.
3. Open `ios/PhotoBridge.xcodeproj` in Xcode.
4. Choose the iPhone at the top, then Product > Run.

Before the first install on a new Mac, create `ios/Signing.xcconfig` with one line, `DEVELOPMENT_TEAM = <your team ID>`. Git ignores this file. If Xcode writes the team into `project.pbxproj`, do not commit that change.

The first time on a new iPhone:

1. Turn on Developer Mode (Settings > Privacy & Security).
2. After installing, trust the developer (Settings > General > VPN & Device Management).
3. On the PC, open PhotoBridge > Devices > Start server > Pair iPhone, and scan the code.

## Start it automatically

The app syncs every time it opens. In the Shortcuts app, make an automation (for example, when the charger is connected) with the action Open App > PhotoBridge.

The app also contains a "Sync photos" action, but it did not appear in Shortcuts on the test iPhone. The cause is not known.

## Good to know

- iOS pauses sending when the phone is locked. It continues when you unlock it and open the app.
- A Live Photo is two files, HEIC and MOV. Keep both: the motion is only in the MOV.
- Photos in the Hidden album are not included, because iOS does not show them to apps. Every photo in a burst is included.
- Pairing with a different PC clears the ticks, so everything in the chosen range is checked against that PC and sent if needed.

## What was tested (22-23 December 2026)

**Automated:** 31 core tests against the real `gateway.py`, all passing. Run them from `ios/Core` with `swift test`; set `PHOTOBRIDGE_PYTHON` to a Python that has the hub's packages.

**iPhone SE (2nd generation), iOS 27.4, with `tools/dev_hub.py --lan` on a Mac:**

- Pairing by QR code, and reconnecting after the hub restarts.
- 13 items (18 files): Live Photos, a normal photo, an edited photo, screenshots and videos up to 147 MB. Every SHA-256 matched and there were no duplicates.
- A second sync sent nothing.
- Hub killed during a 127 MB video: it continued from the same byte and matched.
- Wi-Fi turned off, and the phone locked, during a video: both continued later and matched.
- Offline status, app expiry date, and the main screen in Dark Mode.

**iPhone 18 Pro simulator, iOS 27.3, with `tools/dev_hub.py`:**

- Pairing by typed code.
- 9 items (10 files), every SHA-256 matched. Files already on the hub were not sent again.
- Hub killed during a 127 MB video: it continued from the same byte and matched.
- A second sync sent nothing.
- Main screen and Settings in light mode; main screen in Dark Mode; both at the largest text size.

**Real Windows PC:** the owner reported that the tests with the iPhone SE worked. The owner also closed the Windows app completely during an upload: sending paused, continued from the same place after the app was opened again, and finished. File hashes on the PC were not compared separately.

## What was not tested

- Originals that are only in iCloud, limited photo access, and mobile data.
- Two different photos with the same name, and RAW photos, on a device.
- The PC changing its network address, and connecting through Tailscale.
- The problem and Retry screens on a device.
- VoiceOver and Reduce Motion in use.
- iPhone 17 Pro Max.
- The iOS background photo upload extension. It is not built. **There is no automatic background sync.**
