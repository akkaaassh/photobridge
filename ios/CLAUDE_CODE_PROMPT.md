# Build the PhotoBridge iPhone app

You are working on Akash's Mac, with Xcode installed. Build a native iPhone app in `ios/`, install it on his connected iPhone SE (2020, iOS 26) and test it there. His main phone, an iPhone 17 Pro Max, comes later. He is not a programmer: do the work yourself, and ask only when he must tap or type something.

Read first: `docs/IPHONE_API.md` (the contract), `gateway.py`, `tests/test_iphone.py`. If he has an earlier `PhotoBridge.zip` iPhone project, ask for its location and reuse what is good, including its bundle identifier.

## Rules
1. **Never modify or delete anything in the Photos library.** The app only reads.
2. A tick means the PC replied `archived`, `on_pixel` or `confirmed`. Nothing else earns a tick.
3. Work on a branch named `ios-app`. Do not push to `main`: a push there can publish a Windows release to his PC.
4. Do not change `core.py`, `gateway.py` or the Windows app. If the contract seems wrong, explain it to him.
5. Free Apple ID only: no push notifications, iCloud or other paid capabilities.
6. Never ask for his Apple password. He signs in to Xcode himself.
7. Commit no signing files, tokens or device identifiers.

## The app
SwiftUI, Swift 6, iOS 26 minimum, no third-party packages. Apple's own components and Liquid Glass for floating controls; content stays plain. Support Dark Mode, Dynamic Type, VoiceOver and Reduce Motion. It must look right on the small SE screen.

- **Pair:** scan the QR with the camera, or paste the code. Token, device ID and certificate fingerprint live in the Keychain.
- **Home:** hub online or not, counts for waiting, sent and problems, last sync, current file with progress, a floating Sync Now button that becomes Stop.
- **Recent photos:** a grid with a mark on each: waiting, sending, on PC, on Pixel, problem. Tapping a problem shows the reason in plain words and Retry.
- **Settings:** back up everything or only photos after a date, photos and/or videos, allow mobile data (off), paired PC, unpair, days until the app expires.

## Sync engine
- Use `PHAssetResource`. For each asset send the original resources: photo, video, pairedVideo, alternatePhoto (RAW). If it is edited, also send the full-size edited resource, named the way Apple does: `IMG_1234.HEIC` becomes `IMG_E1234.HEIC`, with the edited file's real extension. Skip adjustment data.
- Stream each resource to a temporary file with network access allowed, hashing **those exact bytes** as they are written. Upload that same file. Delete the temporary file afterwards. Handle one file at a time and check free space first; a video can be many GB.
- Keep a local database: asset ID, resource, modification date, SHA-256, size, state. Skip an asset whose modification date is unchanged and whose state is confirmed by the hub. If only the modification date changed, hash again; the hub recognises identical bytes.
- After a reinstall the database may be empty. Rehash and use `/v1/check` in batches.
- Follow the error table in the contract. One bad file must never stop the rest. Resume from the hub's offset.
- With limited Photos access, say plainly that only selected photos are backed up and link to Settings.
- Start a sync when the app opens and when the library changes. Keep the screen awake during a sync while charging. Ask for background time when the app leaves the screen.
- Add an App Intent, "Sync photos", so a Shortcuts automation can start it.

Info.plist needs: photo library, camera and local network usage text, `NSBonjourServices` with `_photobridge._tcp`, and an App Transport Security exception for the self-signed hub. Prefer `NSAllowsLocalNetworking`; if the Tailscale address (100.64.0.0/10) is refused, use `NSAllowsArbitraryLoads`, which is acceptable only because every connection is pinned.

## Order of work
Show him the result of each step before the next.
1. **Compile.** Create the Xcode project so it also builds from the command line. Unit-test hashing, file naming, pairing-code parsing, certificate pinning (a wrong certificate must fail) and the error table.
2. **Simulator.** Run `python3 tools/dev_hub.py`, pair with the printed code and sync the sample photos. Compare SHA-256 of files in `dev-hub/library` with what the app recorded. Kill the hub mid-upload and confirm it resumes.
3. **iPhone SE.** He connects it by cable, taps Trust, turns on Developer Mode, and chooses his Personal Team in Xcode. Build and install with `xcodebuild` and `xcrun devicectl`. He may need to trust the developer in Settings > General > VPN & Device Management. Test against `python3 tools/dev_hub.py --lan`.
4. **Real PC.** He opens PhotoBridge on Windows (0.6 or later) > Devices > Pair iPhone. Send one photo, then 20 mixed items: normal photo, Live Photo, edited photo, screenshot, long video, two photos with the same name if he has them. Run it a second time: nothing should upload.
5. **Interruptions.** Lock the phone, turn Wi-Fi off mid-video, restart the PC app. No file may be lost, duplicated or wrongly ticked.
6. **Later, only after 1-5 pass:** try the iOS 26.1 background photo upload extension on the free account. Reports say it may not run with iCloud Photos on. Report honestly whether it works; do not claim automatic background sync until it has been seen working on his phone.

The app expires after 7 days on a free Apple ID. Reinstall over it, never delete it first. Finish by writing `ios/README.md`: how to reinstall, what was tested on the device, and what was not.
