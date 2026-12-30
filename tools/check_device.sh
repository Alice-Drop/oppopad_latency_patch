#!/usr/bin/env bash
# 检查一台 Android 设备是否适用 PenFast（OPPO/一加平板 + OPPO/一加手写笔）。
# 用法: tools/check_device.sh
set -uo pipefail
ADB="${ADB:-adb}"
"$ADB" get-state >/dev/null 2>&1 || { echo "[!] adb 设备不在线"; exit 1; }

echo "== 设备 =="
"$ADB" shell 'echo model=$(getprop ro.product.model); echo product=$(getprop ro.product.name); echo oplus_rom=$(getprop ro.build.version.oplusrom); echo coloros=$(getprop ro.build.version.oplusrom.display); echo android=$(getprop ro.build.version.release)' | tr -d '\r'

echo
echo "== 关键包 =="
for p in com.oplus.exsystemservice com.oplus.ipemanager com.oplus.healthservice; do
  out="$("$ADB" shell "pm path $p 2>/dev/null | head -1" | tr -d '\r')"
  if [ -n "$out" ]; then echo "  [有] $p  $out"; else echo "  [无] $p"; fi
done

echo
echo "== 手写笔输入设备（需要 KEY_F21） =="
"$ADB" shell 'getevent -pl 2>/dev/null' | awk '
  /^add device/ {dev=$0}
  /name:/ {name=$0}
  /KEY_F21/ {print "  " dev; print "  " name; print "  " $0; found=1}
  END { if (!found) print "  (未发现含 KEY_F21 的设备；笔可能未连接)" }'

echo
echo "== 单击动作设置 ipe_pencil_single_click =="
echo "  当前值: $("$ADB" shell 'settings get global ipe_pencil_single_click' | tr -d '\r')  (1=系统的单击动作；0=已被 PenFast 关闭)"

echo
echo "== PenFast 运行状态 =="
"$ADB" shell 'command -v su >/dev/null 2>&1 && su -c "pidof penfast" 2>/dev/null || true' | tr -d '\r' | sed 's/^/  penfast pid: /'
echo "  root module dir: $("$ADB" shell 'su -c "ls -d /data/adb/modules/oppopad_pen_lowlatency 2>/dev/null"' | tr -d '\r' | sed 's/^$/none/')"
echo
echo "结论：若关键包存在且笔设备包含 KEY_F21，则该机大概率适用（OPPO Pencil 系列在 ColorOS/OxygenOS 上共用"
echo "OplusExSystemService EventManager 与 PENCIL_SINGLE_CLICK 广播）；其他机型请先按下文方法实测验证。"
