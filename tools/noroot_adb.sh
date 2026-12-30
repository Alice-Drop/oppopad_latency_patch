#!/usr/bin/env bash
# 免 root 版（无障碍服务）命令行助手（不依赖 root，也不需要 pm grant）。
# 用法: tools/noroot_adb.sh install|on|off|status
# 原理: 电脑 adb shell 直接写 Settings.Global（adb shell 自带 WRITE_SECURE_SETTINGS 能力）：
#         penfast_action = 原单击动作编号（默认 1）
#         ipe_pencil_single_click = 0   # 关掉系统 200ms 延迟单击路径
#       再开启无障碍服务，由 APK 在按下 KEY_F21 时发 PENCIL_SINGLE_CLICK 广播。
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ADB="${ADB:-adb}"
PKG=com.penfast.noroot
SVC="$PKG/$PKG.PenKeyService"
APK="${APK:-$(ls -t "$ROOT"/dist/PenFast-noroot-v*.apk 2>/dev/null | head -1)}"

orig_action() {
  local v
  v="$("$ADB" shell 'settings get global penfast_action' 2>/dev/null | tr -d '\r')"
  case "$v" in ''|*[!0-9]*|0) ;; *) echo "$v"; return;; esac
  v="$("$ADB" shell 'su -c "cat /data/local/tmp/pen_button_backup 2>/dev/null"' 2>/dev/null | tr -d '\r')"
  case "$v" in ''|*[!0-9]*|0) ;; *) echo "$v"; return;; esac
  echo 1
}

on() {
  local orig; orig="$(orig_action)"
  "$ADB" shell "settings put global penfast_action $orig" >/dev/null
  "$ADB" shell 'settings put global ipe_pencil_single_click 0' >/dev/null
  "$ADB" shell "settings put secure enabled_accessibility_services $SVC" >/dev/null
  sleep 0.4
  "$ADB" shell 'settings put secure accessibility_enabled 1' >/dev/null
  sleep 1.2
  status
}

off() {
  local orig; orig="$(orig_action)"
  "$ADB" shell 'settings put secure enabled_accessibility_services null; settings put secure accessibility_enabled 0' >/dev/null
  "$ADB" shell "settings put global ipe_pencil_single_click $orig" >/dev/null
  status
}

install_apk() {
  [ -f "$APK" ] || { echo "[!] 找不到 APK: $APK"; exit 1; }
  "$ADB" install -r "$APK" | tail -1
  echo "[*] 已安装（无需授予任何权限）。执行: $0 on"
}

status() {
  echo "--- 安装 ---"
  "$ADB" shell "pm path $PKG 2>/dev/null | head -1" | tr -d '\r' | sed 's/^$/  (未安装)/'
  echo "--- 无障碍服务 ---"
  echo "  enabled=$("$ADB" shell 'settings get secure enabled_accessibility_services' | tr -d '\r')"
  echo "--- 设置 ---"
  echo "  ipe_pencil_single_click = $("$ADB" shell 'settings get global ipe_pencil_single_click' | tr -d '\r')"
  echo "  penfast_action          = $("$ADB" shell 'settings get global penfast_action' | tr -d '\r')"
  echo "--- PenFast logcat (tail) ---"
  "$ADB" shell 'logcat -d -t 400 | grep "PenFast :" | tail -n 5' | tr -d '\r' | sed 's/^/  /'
}

case "${1:-status}" in
  install) install_apk ;;
  on) on ;;
  off) off ;;
  status) status ;;
  *) echo "用法: $0 install|on|off|status"; exit 2 ;;
esac
