# Sandook for the Pixel, Android 0.8.0
Requires Android 7.0 or later; made for the original Pixel on Android 10. The package name (`com.photobridge.gateway`), saved pairing, receipts and update provider are unchanged, so it installs over PhotoBridge Gateway 0.1.0 when it is signed with the same key.

On the PC, open Devices, then Pair Pixel. On the Pixel, scan the code or paste it. **Photos** shows what waits on the PC and what this app saved. Tap the bar at the top, then **Get photos now** (up to 50 files or 5 GiB at a time) or **Get just one to test**. **Stop** keeps what has arrived; a partly received file continues next time.

A tick means this Pixel saved the file in DCIM/Camera and its checksum matched. It does not mean the file is in Google Photos; check there. Nothing is ever deleted or changed. The app keeps 5 GiB free. Photos arrive only while the app is open.

## Build
Install Android SDK platform 35 and build-tools 35.0.0, JDK 17+, Python 3, and ZXing core 3.5.3. Set ANDROID_JAR, BUILD_TOOLS, ZXING_JAR, KEYSTORE, KEYSTORE_PASSWORD and optional KEY_ALIAS (default photobridge); run `bash android/build.sh`. For ECJ, set ECJ_JAR. The signing key is private: never commit or distribute it with the source. Updates must use the same signing key and higher versionCode.

## Updates
Settings accepts a public GitHub owner/repository. Stable releases tagged android-vX.Y.Z must include PhotoBridge-Android-X.Y.Z.apk with a SHA-256 digest in GitHub's API. Update checks/downloads are HTTPS and the APK must have the same package/signing certificate and a higher versionCode. Android shows its own installer confirmation.
