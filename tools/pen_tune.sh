#!/usr/bin/env bash
# OPPO Pad Mini (OPD2515) 笔链路可逆调优开关。
# 用法: tools/pen_tune.sh status|on|off|sched_on|sched_off
set -uo pipefail
ADB="${ADB:-adb}"
HBPDBG=/sys/devices/platform/soc/soc:hbp@0/debug_level
BACKUP=/data/local/tmp/pen_tune_backup

sh_su() { "$ADB" shell "su -c '$1'"; }

status() {
  echo "--- HBP debug_level ---"
  sh_su "cat $HBPDBG 2>/dev/null | head -1"
  echo "--- props ---"
  sh_su 'getprop persist.bluetooth.stylus_sleep_state_enabled; getprop persist.sys.bluetooth.ble.hid.pen'
  echo "--- IRQ 373 affinity / thread ---"
  sh_su 'cat /proc/irq/373/smp_affinity_list 2>/dev/null'
  ps_out="$("$ADB" shell 'ps -A -o PID,NAME' 2>/dev/null)"
  echo "$ps_out" | grep -E 'irq/.*touch|vendor-oplus-hardware-touch' | head -3
  for t in 2513 2514 2515 2516; do
    "$ADB" shell "su -c 'printf \"T$t %s | \" \$(cat /proc/2106/task/$t/comm 2>/dev/null); grep -E \"^(policy|prio) *:\" /proc/2106/task/$t/sched 2>/dev/null | tr \"\\n\" \" \"; echo'" 2>/dev/null
  done
  echo "--- backup ---"
  "$ADB" shell "su -c 'cat $BACKUP 2>/dev/null || echo none'"
}

on() {
  # 保存原值（只保存一次，重复执行不覆盖）
  sh_su "if [ ! -f $BACKUP ]; then { echo \"debug_level=\$(cat $HBPDBG | awk '{print \$3}')\"; echo \"sleep_prop=\$(getprop persist.bluetooth.stylus_sleep_state_enabled)\"; } > $BACKUP; fi; cat $BACKUP"
  # 1) 关闭 HBP 驱动的每帧 info 日志（printk 开销）
  sh_su "echo 1 > $HBPDBG; cat $HBPDBG | head -1"
  # 2) 关闭 OPPO 蓝牙笔的休眠省电状态（保留连接；不改 BLE 协议参数）
  sh_su 'setprop persist.bluetooth.stylus_sleep_state_enabled false'
  echo "当前值: $(sh_su 'getprop persist.bluetooth.stylus_sleep_state_enabled' | tr -d '\r')"
}

off() {
  local dbg sp
  dbg="$("$ADB" shell "su -c 'grep -o \"debug_level=[0-9]*\" $BACKUP 2>/dev/null | cut -d= -f2'" | tr -d '\r')"
  sp="$("$ADB" shell "su -c 'grep -o \"sleep_prop=[a-z]*\" $BACKUP 2>/dev/null | cut -d= -f2'" | tr -d '\r')"
  [ -z "$dbg" ] && dbg=4
  [ -z "$sp" ] && sp=true
  sh_su "echo $dbg > $HBPDBG; cat $HBPDBG | head -1"
  sh_su "setprop persist.bluetooth.stylus_sleep_state_enabled $sp"
  echo "已回滚: persist.bluetooth.stylus_sleep_state_enabled=$sp"
}

# 以下调度实验项仅为候选假设，默认不启用；HAL 重启后需要重新应用。
sched_on() {
  echo "[实验] 扩大触控中断亲和性 0-1 -> 4-7；提高笔蓝牙/分发线程优先级..."
  sh_su 'echo 4-7 > /proc/irq/373/smp_affinity_list 2>/dev/null; cat /proc/irq/373/smp_affinity_list'
  for t in 2513 2514 2516; do
    sh_su "chrt -f -p 60 $t 2>/dev/null; chrt -p $t 2>/dev/null | head -1" || true
  done
}
sched_off() {
  echo "[实验] 还原中断亲和性到 0-1，线程还原 SCHED_OTHER..."
  sh_su 'echo 0-1 > /proc/irq/373/smp_affinity_list 2>/dev/null; cat /proc/irq/373/smp_affinity_list'
  for t in 2513 2514 2516; do
    sh_su "chrt -o -p 0 $t 2>/dev/null; chrt -p $t 2>/dev/null | head -1" || true
  done
}

case "${1:-status}" in
  status) status ;;
  on) on ;;
  off) off ;;
  sched_on) sched_on ;;
  sched_off) sched_off ;;
  *) echo "用法: $0 status|on|off|sched_on|sched_off"; exit 2 ;;
esac
