# PhotoBridge Windows release and in-app updates

Public repository: https://github.com/akkaaassh/photobridge
Windows release: https://github.com/akkaaassh/photobridge/releases/latest
Actions: https://github.com/akkaaassh/photobridge/actions

## First installation using the new updater

The older source-build ZIP has no GitHub build number. Install a new Windows installer from the repository's Releases page once (exit the tray app first). The installer migrates the executable to the same per-user directory, registers PhotoBridge in Windows Settings → Apps → Installed apps and retains the app data, SQLite library, preferences, pairing credentials and photo archive. Legacy program directories without a verified install manifest are retained separately rather than blindly deleted. The installer refuses to modify a program directory that overlaps a configured backup folder.

After installation, PhotoBridge checks GitHub approximately 20 seconds after launch and whenever you click Check for updates. It shows the release notes and an Install button if a higher build number exists. Clicking Install rechecks release metadata and downloads to a unique temp directory. The file must match GitHub's SHA-256 and size (minimum 100 KiB), have an MZ header, and come from the expected repo/tag/asset URL, following HTTPS redirects only to GitHub's approved asset hosts. No update installs without a click and confirmation. A detached hidden PowerShell process waits for the old instance, rechecks SHA-256, runs the NSIS installer /S, checks its exit and build, then starts PhotoBridge again. Logs: %TEMP%\PhotoBridge-update.log and %TEMP%\PhotoBridge-install.log. The EXE is not Authenticode-signed unless you configure signing separately; Windows SmartScreen may warn on first download.

## Publishing

Push to main. GitHub Actions embeds github.run_number as BUILD (bundled release_config.json), runs tests, builds a PyInstaller one-folder Windows x64 executable, wraps it in a per-user NSIS installer, runs an install/reinstall/uninstall test protecting an app-data sentinel and publishes build-N with PhotoBridge-Windows-Setup-build-N.exe using softprops/action-gh-release. GitHub sets the installer SHA-256 digest in release asset metadata. Rapid consecutive pushes supersede earlier in-progress runs so the latest commit wins. Wait for the workflow to complete before checking the updater.
If the repository is still empty, use Publish to GitHub.cmd from the extracted ZIP. It requires Git and GitHub CLI, login as akkaaassh, and explicit PUBLISH confirmation. It will not overwrite a nonempty repository. If already published, clone the existing repository, copy only approved source files from the new release ZIP into your checkout, review git diff, commit and push to main. Never commit user databases, archives, credentials, signing keys, private backup files, build output or personal settings. If the first push fails after initializing, open the same checkout, inspect git status and git remote -v, then git push -u origin main.
The local Install PhotoBridge.cmd is a fallback source build at build 0 (not a GitHub release); it is not required once a release installer exists.

## Android
Android uses separate android-vX.Y.Z tags and does not mark its releases latest. Continue using the same private signing keystore and set GitHub Actions secrets ANDROID_KEYSTORE_BASE64 and ANDROID_KEYSTORE_PASSWORD. Never put them in source. Android updater is unchanged.
