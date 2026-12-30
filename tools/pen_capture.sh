#!/usr/bin/env bash
# 采集一段真实的 OPPO Pencil 3 书写/按键数据并分析。
# 用法: tools/pen_capture.sh [秒数=60] [输出目录]
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ADB="${ADB:-adb}"
SECS="${1:-60}"
OUT="${2:-$ROOT/captures/session_$(date +%Y%m%d_%H%M%S)}"
mkdir -p "$OUT"

echo "[*] 输出目录: $OUT"
"$ADB" get-state >/dev/null || { echo "[!] adb 设备不在线"; exit 1; }

# 采集前快照
{
  echo "== date"; "$ADB" shell 'date'
  echo "== props"; "$ADB" shell 'getprop persist.bluetooth.stylus_sleep_state_enabled; getprop persist.sys.bluetooth.ble.hid.pen; getprop ro.oplus.vrr.pencil.support'
  echo "== pen single click setting / penfast"; "$ADB" shell 'su -c "settings get global ipe_pencil_single_click; pidof penfast; tail -n 3 /data/local/tmp/penfast.log 2>/dev/null"'
  echo "== hbp debug"; "$ADB" shell 'su -c "cat /sys/devices/platform/soc/soc:hbp@0/debug_level; cat /sys/devices/platform/soc/soc:hbp@0/state"'
  echo "== irq"; "$ADB" shell 'su -c "cat /proc/interrupts | grep -E \"touch-00|touch-01\""'
  echo "== input devices"; "$ADB" shell 'su -c "getevent -pl 2>/dev/null | grep -E \"add device|name:\""'
} > "$OUT/snapshot_before.txt" 2>&1

echo "[*] 开始抓取 ${SECS}s。请在平板上用笔："
echo "    1) 先静置 10 秒，再写“题”字若干遍；"
echo "    2) 在同一位置缓慢画直线和画圈；"
echo "    3) 连写多个带提笔的短笔画（例如“二”“川”）；"
echo "    4) 按笔身按键切换到橡皮再写两笔。"

# 事件流在设备端落盘（getevent 对文件是 4KB 块缓冲；每满 4KB 即 flush，
# 长时间书写不会丢数据，只有停止时尾部不足 4KB 的部分可能未刷出）。
DEVP4=/data/local/tmp/pen_cap_ev4.log
DEVP7=/data/local/tmp/pen_cap_ev7.log
"$ADB" shell "su -c 'pkill -x getevent 2>/dev/null; rm -f $DEVP4 $DEVP7'" >/dev/null 2>&1
"$ADB" shell "su -c 'nohup getevent -lt /dev/input/event4 > $DEVP4 2>&1 & nohup getevent -lt /dev/input/event7 > $DEVP7 2>&1 &'" >/dev/null 2>&1

# HAL / 笔管理 / 输入框架相关日志（持续过滤）
"$ADB" logcat -b all -v threadtime 2>/dev/null |
  grep --line-buffered -iE 'touch-afe|gdix|touch-main|Pen Down|Pen Up|pencil|stylus|TouchPen|MotionEvent|OplusLog_IPe|PencilBle|onIPEPencil|input_interaction|InputDispatcher.*Motion|EventManager|penfast' \
  > "$OUT/logcat_pen.log" 2>&1 &
PIDL=$!

sleep "$SECS"

# 收尾：停止 logcat 客户端与设备端 getevent，拉回设备端事件文件
kill "$PIDL" 2>/dev/null
sleep 1
"$ADB" shell "su -c 'pkill -x getevent 2>/dev/null'" >/dev/null 2>&1
sleep 1
"$ADB" shell "su -c 'chmod 644 $DEVP4 $DEVP7 2>/dev/null'" >/dev/null 2>&1
"$ADB" pull "$DEVP4" "$OUT/event4_pen.log" >/dev/null 2>&1 || : > "$OUT/event4_pen.log"
"$ADB" pull "$DEVP7" "$OUT/event7_button.log" >/dev/null 2>&1 || : > "$OUT/event7_button.log"

# 采后快照
{
  echo "== irq"; "$ADB" shell 'su -c "cat /proc/interrupts | grep -E \"touch-00|touch-01\""'
  echo "== dmesg touch/pen"; "$ADB" shell 'su -c "dmesg | grep -iE \"touch-krn|pen_suspend|pen_resume|invalid frame|touch-afe\" | tail -400"'
  echo "== props"; "$ADB" shell 'getprop persist.bluetooth.stylus_sleep_state_enabled'
} > "$OUT/snapshot_after.txt" 2>&1

echo "[*] 分析..."
python3 "$ROOT/tools/analyze_pen_events.py" --json "$OUT/report.json" \
  "$OUT/event4_pen.log" "$OUT/event7_button.log" > "$OUT/report.txt" 2> "$OUT/analyze_err.txt"

python3 - "$OUT" <<'PY'
import json,sys,pathlib
out=pathlib.Path(sys.argv[1]); r=json.loads((out/'report.json').read_text())
for f,info in r['files'].items():
    n=pathlib.Path(f).name
    print(f"--- {n}")
    if 'frames' in info:
        print(f"  帧数={info['frames']}  有效报告率(p50)={info.get('effective_report_hz_p50','?')}Hz  "
              f"帧间隔 p50/p95/p99/max={info.get('active_dt_ms',{}).get('p50')}/"
              f"{info.get('active_dt_ms',{}).get('p95')}/{info.get('active_dt_ms',{}).get('p99')}/"
              f"{info.get('active_dt_ms',{}).get('max')} ms")
        print(f"  落笔/抬笔={info.get('touch_downs')}/{info.get('touch_ups')}  笔画={info.get('strokes')}  "
              f"单帧压力归零={info.get('pressure_single_frame_dropouts')}  "
              f"BTN_TOUCH=1且压力0帧={info.get('btn1_press0_frames')}  "
              f"疑似连线={info.get('suspect_auto_connect_count')}  "
              f">8px跳变帧={info.get('frame_displacement_gt8px_count')}")
    if 'key_events' in info:
        print(f"  按键事件={info['key_events']}  codes={info.get('key_codes')}")
print(f"\n完整报告: {out/'report.json'}")
PY
echo "[*] 完成。原始事件在 $OUT/event4_pen.log、$OUT/event7_button.log，日志在 $OUT/logcat_pen.log"
