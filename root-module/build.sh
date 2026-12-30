#!/usr/bin/env bash
# 编译 root-module（PenFast 守护进程 jar + KernelSU/Magisk 模块 zip）。
# 用法: root-module/build.sh
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
SDK="${ANDROID_HOME:-/opt/homebrew/share/android-commandlinetools}"
ANDROID_JAR="${ANDROID_JAR:-$(ls "$SDK"/platforms/android-*/android.jar 2>/dev/null | sort -V | tail -1)}"
D8="${D8:-$(command -v d8)}"
[ -f "$ANDROID_JAR" ] || { echo "android.jar not found (set ANDROID_JAR)"; exit 1; }
BUILD="$HERE/build"
rm -rf "$BUILD"; mkdir -p "$BUILD/classes" "$BUILD/dex"
javac -source 8 -target 8 -nowarn -cp "$ANDROID_JAR" -d "$BUILD/classes" "$HERE/src/com/penfast/PenFast.java"
"$D8" --min-api 26 --lib "$ANDROID_JAR" --output "$BUILD/dex" "$BUILD/classes"/com/penfast/*.class
rm -f "$HERE/penfast.jar"
(cd "$BUILD/dex" && jar cf "$HERE/penfast.jar" classes.dex)
chmod 644 "$HERE/penfast.jar" "$HERE/module.prop" "$HERE/penfast_action"
chmod 755 "$HERE/service.sh" "$HERE/penfast_run.sh"
mkdir -p "$ROOT/dist"
ZIP="$ROOT/dist/oppopad_pen_lowlatency-v1.2.zip"
rm -f "$ZIP"
(cd "$HERE" && zip -q "$ZIP" module.prop service.sh penfast_run.sh penfast.jar penfast_action)
echo "built $HERE/penfast.jar"
echo "built $ZIP"
