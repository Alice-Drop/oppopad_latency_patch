#!/usr/bin/env bash
# 打包 Linux 免编译运行包 → dist/PenFast-Desktop-linux.tar.gz
# 内容：run-linux.sh（一键脚本）+ pc-tool（PenFast.py / penfast_core.py / 内置官方 adb）
#      + root-module（v1.3 模块文件）+ dist/PenFast-noroot-v1.2.apk + README/LICENSE
# 说明：纯 Python 标准库 + tkinter + 自带 adb，不需要编译、不需要 pip。
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
APK="$(ls -t "$ROOT"/dist/PenFast-noroot-v*.apk | head -1)"
STAGE="$(mktemp -d)"; trap 'rm -rf "$STAGE"' EXIT
P="$STAGE/PenFast"
mkdir -p "$P/pc-tool/platform-tools/linux" "$P/root-module" "$P/dist"
cp "$HERE/PenFast.py" "$HERE/penfast_core.py" "$P/pc-tool/"
cp "$HERE/platform-tools/linux/adb" "$HERE/platform-tools/linux/NOTICE.txt" "$P/pc-tool/platform-tools/linux/"
cp "$HERE/run-linux.sh" "$P/run-linux.sh"
cp "$ROOT/README.md" "$ROOT/LICENSE" "$P/"
for f in module.prop service.sh penfast_run.sh penpatch_run.sh penfast.jar penfast_action; do
  cp "$ROOT/root-module/$f" "$P/root-module/$f"
done
cp "$APK" "$P/dist/"
chmod 755 "$P/run-linux.sh" "$P/pc-tool/platform-tools/linux/adb" "$P/pc-tool/PenFast.py" "$P/root-module/service.sh" "$P/root-module/penfast_run.sh" "$P/root-module/penpatch_run.sh"
rm -f "$ROOT/dist/PenFast-Desktop-linux.tar.gz"
tar -czf "$ROOT/dist/PenFast-Desktop-linux.tar.gz" -C "$STAGE" PenFast
ls -lh "$ROOT/dist/PenFast-Desktop-linux.tar.gz"
