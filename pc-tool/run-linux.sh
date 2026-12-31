#!/usr/bin/env bash
# PenFast 电脑端工具 · Linux 一键运行脚本（无需编译、无需 pip 安装任何包）
#
# 用法：
#   ./run-linux.sh                 启动图形界面（需要 python3 + tkinter）
#   ./run-linux.sh --status        命令行：查看设备与当前生效方案
#   ./run-linux.sh --root          应用 Root 方案（满血：按键 + 书写锁点补丁）
#   ./run-linux.sh --noroot        应用免 root 方案（仅按键）
#   ./run-linux.sh --temp-root     临时 root：仅本次书写优化（不改按键设置）
#   ./run-linux.sh --restore       恢复原状（并卸载模块/APK）
#   ./run-linux.sh --restore-keep  恢复设置与进程，保留模块文件与已装应用
#   ./run-linux.sh --self-test     自检（资源是否齐全、内置 adb 是否可用、设备是否连接）
#   ./run-linux.sh --setup-udev    安装 OPPO(22d9) 的 udev 规则（adb 报 no permissions 时用，需要 sudo）
#
# 说明：
#   - 脚本同时兼容“发布压缩包”布局（解压后 run-linux.sh 在顶层）和仓库源码布局（pc-tool/run-linux.sh）。
#   - adb：优先用压缩包内置的 platform-tools/linux/adb；没有则用系统 PATH 里的 adb，或环境变量 ADB=/path/to/adb。
#   - 可用环境变量 PYTHON=/path/to/python3 指定解释器。
set -u

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$HERE/PenFast.py" ]; then
  APP_DIR="$HERE"
elif [ -f "$HERE/pc-tool/PenFast.py" ]; then
  APP_DIR="$HERE/pc-tool"
else
  echo "[!] 找不到 PenFast.py（请确认是在解压后的 PenFast 目录里运行本脚本）" >&2
  exit 1
fi
ROOT_DIR="$(cd "$APP_DIR/.." && pwd)"
PY="${PYTHON:-python3}"

setup_udev() {
  local rule='SUBSYSTEM=="usb", ATTR{idVendor}=="22d9", MODE="0666", GROUP="plugdev"'
  local dst=/etc/udev/rules.d/51-oppo-penfast.rules
  echo "[*] 写入 udev 规则: $dst"
  echo "    $rule"
  printf '%s\n' "$rule" | sudo tee "$dst" >/dev/null || { echo "[!] 写入失败（需要 sudo）"; exit 1; }
  sudo udevadm control --reload-rules 2>/dev/null || true
  sudo udevadm trigger 2>/dev/null || true
  echo "[√] 完成。请重新插拔数据线，然后运行: ./run-linux.sh --status"
}

if [ "${1:-}" = "--setup-udev" ]; then
  setup_udev
  exit $?
fi

# ---- 1) 找 Python 3 ----
if ! command -v "$PY" >/dev/null 2>&1; then
  echo "[!] 找不到 $PY。请先安装 Python 3（Debian/Ubuntu: sudo apt install python3；Fedora: sudo dnf install python3；Arch: sudo pacman -S python）" >&2
  exit 1
fi
if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then
  echo "[!] 需要 Python 3.8 及以上版本，当前: $("$PY" --version 2>&1)" >&2
  exit 1
fi

# ---- 2) 准备内置 adb（若存在则确保可执行）----
ADB_CAND=""
case "$(uname -s)-$(uname -m)" in
  Linux-x86_64|Linux-amd64) ADB_CAND="$APP_DIR/platform-tools/linux/adb" ;;
  Darwin-*)                 ADB_CAND="$APP_DIR/platform-tools/darwin/adb" ;;
  # 其它架构（如 Linux aarch64）内置 adb 为 x86_64 不可用，改用系统 adb
esac
if [ -n "$ADB_CAND" ] && [ -f "$ADB_CAND" ]; then
  chmod +x "$ADB_CAND" 2>/dev/null || true
  export ADB="${ADB:-$ADB_CAND}"
fi
if [ -z "${ADB:-}" ] && ! command -v adb >/dev/null 2>&1; then
  echo "[!] 未找到 adb（x86_64 Linux 压缩包内应带 platform-tools/linux/adb；其它架构请安装系统 adb）。" >&2
  echo "    Debian/Ubuntu: sudo apt install android-tools-adb；Fedora: sudo dnf install android-tools" >&2
  echo "    或把 adb 加入 PATH / 设置 ADB=/path/to/adb。" >&2
  exit 1
fi
export PYTHONUNBUFFERED=1

# ---- 3) 无参数 = 图形界面；带参数 = 命令行 ----
if [ $# -eq 0 ]; then
  if ! "$PY" -c 'import tkinter' >/dev/null 2>&1; then
    echo "[!] 当前 Python 缺少 tkinter（图形界面需要）。安装方法："
    echo "      Debian/Ubuntu : sudo apt install python3-tk"
    echo "      Fedora/RHEL   : sudo dnf install python3-tkinter"
    echo "      Arch/Manjaro  : sudo pacman -S tk"
    echo "      openSUSE      : sudo zypper install python3-tk"
    echo "    不想装 tkinter 也可以直接用命令行模式："
    echo "      ./run-linux.sh --status    # 查看状态"
    echo "      ./run-linux.sh --root      # 应用 Root 方案（满血，推荐）"
    echo "      ./run-linux.sh --noroot    # 应用免 root 方案（仅按键）"
    echo "      ./run-linux.sh --restore   # 恢复原状"
    exit 1
  fi
  exec "$PY" "$APP_DIR/PenFast.py"
fi

"$PY" "$APP_DIR/PenFast.py" "$@"
rc=$?
if [ $rc -ne 0 ]; then
  echo
  echo "[i] 若提示找不到设备 / no permissions / unauthorized，请检查："
  echo "    1) 平板已开启“开发者选项 → USB 调试”，并在弹窗中允许本电脑调试；"
  echo "    2) 换一根支持数据传输的 USB 线（不要用纯充电线）；"
  echo "    3) Linux 下若 adb devices 显示 no permissions：运行 ./run-linux.sh --setup-udev 后重新插拔。"
fi
exit $rc
