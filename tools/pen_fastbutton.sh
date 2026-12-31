#!/usr/bin/env bash
# 按键加速（penfast）部署 / 开关 / 状态。
# 用法: tools/pen_fastbutton.sh deploy|on|off|status
# 原理: penfast 进程直接读 /dev/input/eventN 的 KEY_F21 按下事件并立即发
#       PENCIL_SINGLE_CLICK 广播；同时把 Settings.Global ipe_pencil_single_click 置 0，
#       关掉系统 EventManager “等抬起 + 200ms” 的旧单击广播，避免一次按键被切换两次。
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ADB="${ADB:-adb}"
MODDIR=/data/adb/modules/oppopad_pen_lowlatency
BACKUP=/data/local/tmp/pen_button_backup
SUPPID=/data/local/tmp/penfast_supervisor.pid
SRC="$ROOT/root-module"

sh_su() { "$ADB" shell "su -c '$1'"; }

deploy() {
  "$ADB" push "$SRC/penfast.jar" /data/local/tmp/penfast.jar >/dev/null || return 1
  "$ADB" push "$SRC/service.sh" /data/local/tmp/pf_service.sh >/dev/null || return 1
  "$ADB" push "$SRC/penfast_run.sh" /data/local/tmp/pf_run.sh >/dev/null || return 1
  "$ADB" push "$SRC/module.prop" /data/local/tmp/pf_module.prop >/dev/null || return 1
  "$ADB" push "$SRC/penfast_action" /data/local/tmp/pf_action >/dev/null || return 1
  "$ADB" push "$SRC/penpatch_run.sh" /data/local/tmp/pf_penpatch.sh >/dev/null || return 1
  sh_su "mkdir -p $MODDIR; cp /data/local/tmp/penfast.jar $MODDIR/penfast.jar; cp /data/local/tmp/pf_service.sh $MODDIR/service.sh; cp /data/local/tmp/pf_run.sh $MODDIR/penfast_run.sh; cp /data/local/tmp/pf_penpatch.sh $MODDIR/penpatch_run.sh; cp /data/local/tmp/pf_module.prop $MODDIR/module.prop; cp /data/local/tmp/pf_action $MODDIR/penfast_action; chmod 755 $MODDIR/service.sh $MODDIR/penfast_run.sh $MODDIR/penpatch_run.sh; chmod 644 $MODDIR/penfast.jar $MODDIR/module.prop $MODDIR/penfast_action; ls -l $MODDIR"
}

start_daemon() {
  sh_su "sh $MODDIR/penfast_run.sh start"
}

on() {
  deploy || return 1
  local cur orig
  cur="$(sh_su 'settings get global ipe_pencil_single_click' | tr -d '\r')"
  local has_backup
  has_backup="$(sh_su "cat $BACKUP 2>/dev/null" | tr -d '\r')"
  if [ -z "$has_backup" ]; then
    if [ -z "$cur" ] || [ "$cur" = "null" ]; then cur=1; fi
    sh_su "echo '$cur' > $BACKUP"
  fi
  local pid
  pid="$(start_daemon | tr -d '\r')"
  if [ -z "$pid" ]; then
    echo "[!] penfast 未能启动，保持系统原设置不变"
    return 1
  fi
  sh_su 'settings put global ipe_pencil_single_click 0'
  local bk
  bk="$(sh_su "cat $BACKUP" | tr -d '\r')"
  sh_su "echo '$bk' > $MODDIR/.orig_single_click"
  # 书写锁点补丁：启动守护（发现 HAL 即给 libafepanel 打补丁；HAL 重启后自动重打）
  sh_su "sh $MODDIR/penpatch_run.sh start" >/dev/null
  sleep 0.2
  status
}

off() {
  sh_su "sh $MODDIR/penpatch_run.sh stop" >/dev/null 2>&1
  echo "(注: 已写入 HAL 内存的书写补丁需重启 HAL 或设备才会还原)"
  sh_su "sh $MODDIR/penfast_run.sh stop"
  sh_su "V=\$(cat $BACKUP 2>/dev/null); if [ -z \"\$V\" ] || [ \"\$V\" = null ]; then V=\$(cat $MODDIR/.orig_single_click 2>/dev/null); fi; if [ -z \"\$V\" ] || [ \"\$V\" = null ] || [ \"\$V\" = 0 ]; then V=1; fi; settings put global ipe_pencil_single_click \$V; echo restored_single_click=\$V"
  status
}

status() {
  echo "--- Settings.Global ipe_pencil_single_click ---"
  sh_su 'settings get global ipe_pencil_single_click'
  echo "--- penfast process ---"
  sh_su 'P=$(pidof penfast 2>/dev/null); echo "pid=${P:-none} supervisor=$(cat /data/local/tmp/penfast_supervisor.pid 2>/dev/null)"'
  echo "--- penfast.log (tail) ---"
  sh_su 'tail -n 15 /data/local/tmp/penfast.log 2>/dev/null || echo "(no log)"'
  echo "--- backup ---"
  sh_su 'cat /data/local/tmp/pen_button_backup 2>/dev/null || echo none'
  echo "--- penpatch (书写锁点补丁) ---"
  sh_su 'sh /data/adb/modules/oppopad_pen_lowlatency/penpatch_run.sh status 2>/dev/null | tail -n 3'
}

case "${1:-status}" in
  deploy) deploy ;;
  on) on ;;
  off) off ;;
  status) status ;;
  *) echo "用法: $0 deploy|on|off|status"; exit 2 ;;
esac
