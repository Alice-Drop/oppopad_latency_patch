#!/system/bin/sh
# 设备端 stylus 锁点补丁守护脚本（由 service.sh / PC 工具调用）
# 用法: penpatch_run.sh start|apply|stop
#   start : 后台守护：发现 HAL 进程（vendor-oplus-hardware-touch-V2-hbp5-service）启动或重启后，
#           自动调用 PenPatch 给 libafepanel 的“首点死区锁点”打补丁（幂等，已在补丁态不重复写）。
#   apply : 只对当前 HAL 进程执行一次（前台）。
#   stop  : 停掉守护进程（不恢复已打的补丁；恢复请重启 HAL 或重启设备）。
MODDIR="${0%/*}"
SUPPID=/data/local/tmp/penpatch_supervisor.pid
HAL=vendor-oplus-hardware-touch-V2-hbp5-service

start_sup() {
  stop_sup
  setsid sh -c '
    SUPPID=$1; MODDIR=$2; HAL=$3
    echo $$ > "$SUPPID"
    last=""
    while true; do
      pids=$(pidof "$HAL" 2>/dev/null)
      pid=${pids%% *}
      if [ -n "$pid" ] && [ "$pid" != "$last" ]; then
        CLASSPATH=$MODDIR/penfast.jar /system/bin/app_process /system/bin --nice-name=penpatch com.penfast.PenPatch "$pid" >/dev/null 2>&1
        if [ $? -eq 0 ]; then last="$pid"; fi
      fi
      sleep 2
    done
  ' sh "$SUPPID" "$MODDIR" "$HAL" >/dev/null 2>&1 </dev/null &
}

stop_sup() {
  pkill -9 -f penpatch_supervisor 2>/dev/null
  if [ -f "$SUPPID" ]; then kill -9 "$(cat "$SUPPID")" 2>/dev/null; fi
  for p in $(pidof penpatch 2>/dev/null); do kill -9 "$p" 2>/dev/null; done
  rm -f "$SUPPID"
  sleep 0.2
}

case "${1:-apply}" in
  start)
    start_sup
    sleep 1.5
    if [ -f "$SUPPID" ]; then echo "penpatch supervisor pid $(cat "$SUPPID")"; else echo "penpatch supervisor failed"; fi
    ;;
  apply)
    pids=$(pidof "$HAL" 2>/dev/null)
    pid=${pids%% *}
    if [ -z "$pid" ]; then echo "HAL not running"; exit 2; fi
    CLASSPATH=$MODDIR/penfast.jar /system/bin/app_process /system/bin --nice-name=penpatch com.penfast.PenPatch "$pid"
    ;;
  stop)
    stop_sup
    ;;
  status)
    if [ -f "$SUPPID" ] && kill -0 "$(cat "$SUPPID")" 2>/dev/null; then
      echo "supervisor running pid $(cat "$SUPPID")"
    else
      echo "supervisor not running"
    fi
    tail -n 3 /data/local/tmp/penpatch.log 2>/dev/null
    ;;
  *)
    echo "usage: $0 start|apply|stop|status"
    exit 2
    ;;
esac
