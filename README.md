# Sandook for Windows

Sandook (formerly PhotoBridge) keeps your iPhone photos on your own PC and passes your own camera photos on to a Pixel, which uploads them to Google Photos. Everything stays on your home network. The iPhone app is in `ios/`, the Android app in `android/`.

The name changed in version 0.8. Folders, the program file, pairing codes and settings still use the old name inside, so nothing has to be set up again.

- **Install:** download the newest installer from this repository's Releases page. After that, use Settings → Updates.
- **Set up:** in Settings, choose the library folder. In Devices, turn on "Connect to my phones" and pair each phone.
- **What goes to Google Photos:** only photos and videos from cameras you turn on in Settings. Everything else waits under Photos → PC only.

The sections below describe earlier versions and the inner workings.

## Earlier: v0.2.0

A private, local desktop archive for your iPhone's Resilio camera backup. No Google account credentials are requested; no cloud server or Android connection is opened by this version.

## Install on Windows 11

1. Extract the **entire ZIP** to a normal folder (do not run from inside the ZIP).
2. Double-click **Install PhotoBridge.cmd**.
3. Allow a few minutes. The installer uses the Microsoft Windows Package Manager (winget) to install Python 3.12 if necessary, downloads the required build libraries from PyPI, and builds a desktop EXE on your own Windows PC. It installs in your user profile and makes Start menu and desktop shortcuts. Internet is required for this one-time build; no developer account or manual Python setup is required. If Windows asks for permission to run an unsigned app, inspect the included source and proceed only if you trust it.
4. The app should open when the install completes. Search for PhotoBridge in Start afterward. Once installed, it works offline and does not need the ZIP or Python to run the packaged EXE.

This is a **local build installer**, not a precompiled or signed Windows installer. Windows WebView2 GUI, update swapping, and installation have not yet been run on a real Windows PC. If setup fails, keep the terminal error and send it to me. The engine's tests were run on Linux.

## Start with your existing backups first

1. Open **Settings → Choose master folder**. Create an empty folder on the drive that will hold your permanent library, e.g. `D:\PhotoBridge\Library`.
2. Open **Library → Import library** and select your existing backup through August. Choose **Yes** to hold these historical files from future Pixel delivery. Choose **No** only if you actively want them queued. Both choices copy the original files, not move or delete them.
3. Don't mark historical files as backed up in Google Photos unless you have personally checked. You can select them in Library → Cloud status and record user confirmation separately.
4. Configure Resilio after the import finishes so exact duplicates arriving later don't get queued again.

## Configure Resilio (only iPhone → PC)

- Install [Resilio Sync for Windows](https://www.resilio.com/sync/) and the Resilio Sync iPhone app.
- Enable Camera Backup in the iOS app and connect its camera-backup sharing link to **only your Windows PC**. Do not share this folder with the Pixel.
- In Resilio for Windows choose/open the camera backup folder (e.g. `D:\PhotoBridge\Incoming`). Let it finish a few files.
- In PhotoBridge Settings → Choose incoming folder, select the exact Resilio camera backup folder. It must be separate from the permanent master library (neither may contain the other).
- Keep Resilio open on the iPhone when you want it to send photos; Apple's background limits can delay transfers. PhotoBridge doesn't control Resilio or detect iPhone connection state directly.
- PhotoBridge polls every ~15 seconds and waits for observed file size and modified time to remain stable for at least 30 seconds; allow about a minute after files arrive. Temporary .!sync files, .sync folders, hidden files and junctions/symlinks are ignored.
- You can click Scan now; it still obeys the stability guard. Close the window to keep the monitor in the system tray. Use the tray's Exit command to stop the monitor. Settings can start it after Windows sign-in.

Official Resilio camera backup guide: https://help.resilio.com/hc/en-us/articles/205506809-How-to-use-Camera-Backup-all-mobiles

## What's implemented

- Light, Dark and System themes with the transparent Golden Gate painting icon, bundled Figtree font, rounded controls, and a WebView2 HTML/CSS desktop interface.
- Real live local metrics and Resilio folder monitoring, plus a permanent independent archive.
- Exact SHA-256 deduplication, staged copies, verification before indexing, no overwriting originals, no deletion of source or master files.
- SQLite database in `%LOCALAPPDATA%\PhotoBridge\library.sqlite3`, with persisted queue, source observations, integrity and activity records.
- Year/month organization using embedded EXIF capture date when readable; otherwise file modified date (including many videos and HEIC). Original filenames remain in the index. Archived filenames include a hash to prevent collisions. File content and embedded metadata remain unchanged. All supported video formats are copied as binary data regardless of size.
- Local media detail/preview when Pillow can decode the format; native opening available for other file formats.
- Import historical library by copy, hold or queue, user-confirmed cloud status, manual integrity scans, activity logs and storage information.
- Queue entries survive restarts. No network API, Android gateway, Pixel pairing, Android delivery, Google Photos automation, cloud verification, or remote device telemetry is implemented yet. The next phase will add those. Sidecars (.AAE/.XMP) are archived but not sent. Live Photo components are stored independently; their relationship and Google Photos compatibility require later testing.

## Important safety and limitations

PhotoBridge's permanent archive is independent of Resilio and the Pixel. It never deletes master copies, automatically cleans cloud media, or writes to the iPhone folder. The incoming and master copies use separate disk space; 32 GB incoming may require another 32 GB for the master archive. A PC drive is not itself protection against drive failure: keep a separate copy. The stability check is a conservative local heuristic, not Resilio's internal completion API. If you change the master folder in Settings, previous indexed files stay in their existing locations. Copying existing historical backups is implemented; indexing in place is deliberately not yet provided.

The app keeps its settings and DB in `%LOCALAPPDATA%\PhotoBridge`; back up this folder when the app is fully exited to preserve index/queue history. Don't remove the master library when updating the software. If an interrupted OS shutdown leaves a hidden `.photobridge-*.part` file in the archive, no partial file is queued/indexed; after the app is stopped, inspect it and remove only that clearly identified incomplete staging file if desired.

## Source / tests

- app.py — Windows WebView2 desktop, tray, automation. UI lives in ui/.
- core.py — local archive, SQLite, queue/integrity API.
- tests/test_core.py — repeatable engine and updater tests.
- Install.ps1 — user-local Windows setup and packaging script.
- assets — transparent selected icon, Windows icon derivatives and bundled Figtree fonts.

Developers with Python 3.12: `python -m unittest discover -s tests -v` runs the archive tests. For source launch, install Pillow, pystray and pywebview and then `python app.py`. The install script makes an independent EXE for normal use.

## Updates
See RELEASES.md for one-time GitHub publication and future automatic Windows releases. The repository field in Settings accepts your public owner/repository URL. This update requires one final installer run to replace v0.1.

WebView2 is required on Windows. Windows 11 normally has it; if the app reports that Edge Runtime is missing, install Microsoft Edge WebView2 Evergreen Runtime from Microsoft and retry. The native Windows installation and in-place update still require a real Windows test; the source-level UI smoke test is not a browser screenshot test.

## Windows 0.3.0 / Android gateway 0.1.0
Exit the existing PhotoBridge from its system tray and install this version using Install PhotoBridge.cmd. Existing user data and archive are retained.
Connect the PC and Pixel to the same private Wi-Fi/LAN. In Windows open Devices → Start server, choose the PC's LAN IPv4, then Pair Pixel. Allow Windows Firewall on private networks only. Scan this QR from the Android app. On the Pixel, choose Receive one file to test. Windows Transfers → Delivered records a checksummed copy on the Pixel, not Google Photos confirmation. Verify the file in Google Photos separately. See android/README.md. The first release is a manual foreground connectivity test, not an unattended service.

## Windows 0.4.0 — Apple Shortcuts incremental pilot
PhotoBridge now offers an opt-in Apple Shortcuts backup index in Settings. Configure the existing SMB incoming folder, then enable monitoring and the index. The central index contains verified archive hashes, not unverified arrivals. For checksum-verified uploads, the Shortcuts client saves bytes to PhotoBridge-Uploads/<sha256>-<attempt>/original-file. Generic incoming files remain supported; managed upload subfolders are excluded from generic scans. The Android 0.1.0 gateway protocol is unchanged. See SHORTCUTS.md for the exact three-item test prompt, configuration, and limitations.

## Windows 0.5.0 — GitHub build installer updater
The release workflow now builds every main push (newer pushes supersede in-progress jobs), publishes build-N installers and embeds the Actions run number. Exit the old tray app and install the first GitHub release installer once, then use Settings → Software updates. The installer uses the same application directory and preserves external archive and app data. See RELEASES.md for the publishing process and log paths. PhotoBridge's Windows uninstaller is now registered in Installed apps by the NSIS release installer.
