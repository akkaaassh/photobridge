#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${ANDROID_JAR:?Set path to SDK platform android.jar}"
: "${BUILD_TOOLS:?Set path to SDK build-tools directory}"
: "${ZXING_JAR:?Set path to ZXing core 3.5.3 JAR}"
: "${KEYSTORE:?Set path to private release keystore}"
: "${KEYSTORE_PASSWORD:?Set password}"
: "${KEY_ALIAS:=photobridge}"
export KEYSTORE_PASSWORD
rm -rf build; mkdir -p build/{classes,gen,dex}
"$BUILD_TOOLS/aapt2" compile --dir src/main/res -o build/res.zip
"$BUILD_TOOLS/aapt2" link -I "$ANDROID_JAR" --manifest src/main/AndroidManifest.xml --java build/gen -A src/main/assets -o build/resources.apk build/res.zip
if [ -n "${ECJ_JAR:-}" ]; then
 java -jar "$ECJ_JAR" -source 8 -target 8 -classpath "$ANDROID_JAR:$ZXING_JAR" -d build/classes $(find src/main/java build/gen -name '*.java')
else
 javac -source 8 -target 8 -classpath "$ANDROID_JAR:$ZXING_JAR" -d build/classes $(find src/main/java build/gen -name '*.java')
fi
python3 - <<'PY'
import zipfile,pathlib
with zipfile.ZipFile("build/classes.jar","w") as z:
 for f in pathlib.Path("build/classes").rglob("*.class"): z.write(f,f.relative_to("build/classes"))
PY
"$BUILD_TOOLS/d8" --lib "$ANDROID_JAR" --min-api 24 --output build/dex build/classes.jar "$ZXING_JAR"
cp build/resources.apk build/unsigned.apk
python3 - <<'PY'
import zipfile,pathlib
with zipfile.ZipFile("build/unsigned.apk","a",zipfile.ZIP_DEFLATED) as z:
 for f in pathlib.Path("build/dex").glob("*.dex"): z.write(f,f.name)
PY
"$BUILD_TOOLS/zipalign" -f 4 build/unsigned.apk build/aligned.apk
"$BUILD_TOOLS/apksigner" sign --ks "$KEYSTORE" --ks-key-alias "$KEY_ALIAS" --ks-pass env:KEYSTORE_PASSWORD --key-pass env:KEYSTORE_PASSWORD --out build/PhotoBridge-Android.apk build/aligned.apk
"$BUILD_TOOLS/apksigner" verify --verbose --print-certs build/PhotoBridge-Android.apk
