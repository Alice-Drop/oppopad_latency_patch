#!/system/bin/sh
# PenFast KernelSU / Magisk 开机脚本（v1.2 通用化）
# 1) 若存在 OPPO/一加平板的 Goodix HBP sysfs，则把 debug_level 降为 1（去掉每帧 printk 开销）；
# 2) 关闭 OPPO 蓝牙笔休眠省电开关（persist.bluetooth.stylus_sleep_state_enabled）；
# 3) 启动 penfast 按键守护进程，并把系统 200ms 延迟单击路径（Settings.Global ipe_pencil_single_click）关掉。
# 只写运行时 sysfs / 属性 / 设置项，不改分区、不加载内核模块，可随时停用回滚。
MODDIR="${0%/*}"
LOG=/data/local/tmp/penfast_root.log
ORIG="$MODDIR/.orig_single_click"

(
  # ---- 1) 等 HBP 节点出现（不同 SoC/机型的路径可能不同，做多路径匹配）----
  HBPDBG=""
  i=0
  while [ "$i" -lt 60 ]; do
    for d in /sys/devices/platform/soc/soc:hbp@*/debug_level /sys/devices/platform/soc/*hbp*/debug_level /sys/devices/platform/soc/*/*hbp*/debug_level; do
      if [ -e "$d" ]; then HBPDBG="$d"; break; fi
    done
    [ -n "$HBPDBG" ] && break
    sleep 1
    i=$((i + 1))
  done
  {
    echo "time=$(date)"
    if [ -n "$HBPDBG" ]; then
      echo 1 > "$HBPDBG" 2>/dev/null
      echo "debug_level_node=$HBPDBG value=$(cat "$HBPDBG" 2>/dev/null)"
    else
      echo "hbp debug_level node not found (non-OPPO device or different layout; skipped)"
    fi
    if [ -n "$(getprop persist.bluetooth.stylus_sleep_state_enabled)" ]; then
      setprop persist.bluetooth.stylus_sleep_state_enabled false
    fi
    echo "sleep_prop=$(getprop persist.bluetooth.stylus_sleep_state_enabled)"
  } >> "$LOG" 2>&1

  # ---- 2) 等开机完成 ----
  i=0
  while [ "$(getprop sys.boot_completed)" != "1" ] && [ "$i" -lt 180 ]; do
    sleep 1
    i=$((i + 1))
  done

  # ---- 3) penfast ----
  if [ -f "$MODDIR/penfast.jar" ]; then
    # 备份系统原来的单击动作（只保存一次，且必须是 1..N；开机早期 settings 偶尔会失败返回错误文本）
    if [ ! -f "$ORIG" ] || ! grep -qE '^[0-9]+$' "$ORIG" || [ "$(cat "$ORIG")" = "0" ]; then
      V="$(settings get global ipe_pencil_single_click 2>/dev/null | tr -d '\r')"
      case "$V" in ''|*[!0-9]*) V="";; esac
      if [ -z "$V" ] || [ "$V" = "0" ]; then
        V="$(cat /data/local/tmp/pen_button_backup 2>/dev/null | tr -d '\r')"
        case "$V" in ''|*[!0-9]*) V=1;; esac
        [ "$V" = "0" ] && V=1
      fi
      echo "$V" > "$ORIG"
    fi
    PID="$(sh "$MODDIR/penfast_run.sh" start 2>/dev/null)"
    if [ -n "$PID" ]; then
      settings put global ipe_pencil_single_click 0
      echo "penfast pid=$PID single_click=$(settings get global ipe_pencil_single_click)" >> "$LOG"
    else
      echo "penfast NOT running; single_click left unchanged" >> "$LOG"
    fi
  fi

  # ---- 4) penpatch: 去掉 Goodix 手写笔算法的首点死区锁点（改 HAL 进程内存，HAL 重启自动重打）----
  if [ -f "$MODDIR/penpatch_run.sh" ] && [ -f "$MODDIR/penfast.jar" ]; then
    echo "penpatch: $(sh "$MODDIR/penpatch_run.sh" start 2>&1)" >> "$LOG"
  fi
) >/dev/null 2>&1 </dev/null &
