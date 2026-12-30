#!/usr/bin/env bash
# 重新下载 Google 官方 platform-tools 到 pc-tool/platform-tools/<os>/（打包电脑端单文件时需要；
# 仓库不直接存放二进制文件，运行时发布包已内嵌 adb，终端用户不需要执行本脚本）。
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST="$HERE/platform-tools"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
fetch() {
  local os="$1"
  echo "[*] downloading platform-tools (${os}) ..."
  curl -fsSL --retry 3 -o "$TMP/$os.zip" "https://dl.google.com/android/repository/platform-tools-latest-${os}.zip"
  mkdir -p "$TMP/$os" "$DEST/$os"
  unzip -q -o "$TMP/$os.zip" -d "$TMP/$os"
  local src="$TMP/$os/platform-tools"
  case "$os" in
    darwin) cp "$src/adb" "$src/NOTICE.txt" "$DEST/darwin/"; chmod +x "$DEST/darwin/adb" ;;
    linux)  cp "$src/adb" "$src/NOTICE.txt" "$DEST/linux/"; chmod +x "$DEST/linux/adb" ;;
    windows) cp "$src/adb.exe" "$src/AdbWinApi.dll" "$src/AdbWinUsbApi.dll" "$src/NOTICE.txt" "$DEST/windows/" ;;
  esac
  echo "    done: $DEST/$os"
}
fetch darwin
fetch windows
fetch linux
echo "All platform-tools fetched."
