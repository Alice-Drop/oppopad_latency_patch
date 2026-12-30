#!/usr/bin/env bash
# 用 Android SDK build-tools 直接构建免 root APK（无需 Gradle）。
# 依赖：javac / keytool / d8 / aapt2 / zipalign / apksigner / android.jar
# 可用环境变量 ANDROID_HOME 指定 SDK 根目录。
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
SDK="${ANDROID_HOME:-/opt/homebrew/share/android-commandlinetools}"
BT="${BUILD_TOOLS:-$(ls -d "$SDK"/build-tools/* 2>/dev/null | sort -V | tail -1)}"
ANDROID_JAR="${ANDROID_JAR:-$(ls "$SDK"/platforms/android-*/android.jar 2>/dev/null | sort -V | tail -1)}"
[ -f "$ANDROID_JAR" ] || { echo "android.jar not found"; exit 1; }
AAPT2="$BT/aapt2"; ZIPALIGN="$BT/zipalign"; APKSIGNER="$BT/apksigner"
D8="${D8:-$(command -v d8)}"
OUT="$ROOT/dist/PenFast-noroot-v1.2.apk"
BUILD="$HERE/build"
KS="$HERE/keystore/penfast.jks"

rm -rf "$BUILD"; mkdir -p "$BUILD/gen" "$BUILD/classes" "$BUILD/dex"
"$AAPT2" compile --dir "$HERE/res" -o "$BUILD/res.zip"
"$AAPT2" link -o "$BUILD/unsigned.apk" -I "$ANDROID_JAR" \
  --manifest "$HERE/AndroidManifest.xml" -R "$BUILD/res.zip" \
  --java "$BUILD/gen" --min-sdk-version 26 --target-sdk-version 34 --auto-add-overlay
find "$HERE/src" "$BUILD/gen" -name '*.java' > "$BUILD/sources.txt"
javac -source 8 -target 8 -nowarn -cp "$ANDROID_JAR" -d "$BUILD/classes" @"$BUILD/sources.txt"
find "$BUILD/classes" -name '*.class' > "$BUILD/classes.txt"
"$D8" --min-api 26 --lib "$ANDROID_JAR" --output "$BUILD/dex" @"$BUILD/classes.txt"
(cd "$BUILD/dex" && zip -q "$BUILD/unsigned.apk" classes.dex)
"$ZIPALIGN" -f 4 "$BUILD/unsigned.apk" "$BUILD/aligned.apk"
if [ ! -f "$KS" ]; then
  mkdir -p "$(dirname "$KS")"
  keytool -genkeypair -keystore "$KS" -alias penfast -keyalg RSA -keysize 2048 \
    -validity 10000 -storepass penfast123 -keypass penfast123 \
    -dname "CN=PenFast, OU=OpenSource, O=PenFast, C=CN" >/dev/null 2>&1
fi
"$APKSIGNER" sign --ks "$KS" --ks-pass pass:penfast123 --key-pass pass:penfast123 \
  --out "$OUT" "$BUILD/aligned.apk"
mkdir -p "$ROOT/dist"
echo "built: $OUT"
ls -l "$OUT"
