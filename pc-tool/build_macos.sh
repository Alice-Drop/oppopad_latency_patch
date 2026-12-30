#!/usr/bin/env bash
# 在 macOS 上用 PyInstaller 构建独立 PenFast.app（内置 Python 运行时 + adb + APK + 模块文件，无需系统 Python）。
# 产物: dist/PenFast-Desktop-macos.zip
# 依赖: python3 + pyinstaller（python3 -m pip install pyinstaller）
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
PY="${PY:-/Library/Frameworks/Python.framework/Versions/3.13/bin/python3}"
APK="$(ls -t "$ROOT"/dist/PenFast-noroot-v*.apk | head -1)"
BUILD="$ROOT/pc-tool/build"
rm -rf "$BUILD"; mkdir -p "$BUILD"
cd "$ROOT"
"$PY" -m PyInstaller --noconfirm --clean --onefile --windowed --name PenFast \
  --distpath "$BUILD/mac_dist" --workpath "$BUILD/mac_work" --specpath "$BUILD/mac_spec" \
  --osx-bundle-identifier com.penfast.desktop \
  --add-data "$ROOT/root-module:root-module" \
  --add-data "$APK:dist" \
  --add-data "$ROOT/pc-tool/platform-tools/darwin:pc-tool/platform-tools/darwin" \
  pc-tool/PenFast.py
rm -f "$ROOT/dist/PenFast-Desktop-macos.zip"
ditto -c -k --keepParent "$BUILD/mac_dist/PenFast.app" "$ROOT/dist/PenFast-Desktop-macos.zip"
ls -lh "$ROOT/dist/PenFast-Desktop-macos.zip"
