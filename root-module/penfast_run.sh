#!/system/bin/sh
# 设备端 penfast 启停脚本（由 tools/pen_fastbutton.sh 与 service.sh 调用）
# 用法: penfast_run.sh start|stop
MODDIR="${0%/*}"
SUPPID=/data/local/tmp/penfast_supervisor.pid

stop_all() {
  # 监督循环是一个 sh，pgrep 用完整命令行定位；penfast 进程的 cmdline 被 --nice-name 改成了 "penfast"，
  # /proc/pid/comm 又被 ART 改成 "main"，所以用 pidof penfast 取 pid 后逐个 kill -9。
  pkill -9 -f penfast_supervisor 2>/dev/null
  if [ -f "$SUPPID" ]; then kill -9 "$(cat "$SUPPID")" 2>/dev/null; fi
  for p in $(pidof penfast 2>/dev/null); do kill -9 "$p" 2>/dev/null; done
  rm -f "$SUPPID"
  sleep 0.2
}

case "${1:-status}" in
  start)
    stop_all
    rm -f /data/local/tmp/penfast.log
    setsid sh -c "echo \$\$ > $SUPPID; while true; do CLASSPATH=$MODDIR/penfast.jar /system/bin/app_process /system/bin --nice-name=penfast com.penfast.PenFast; sleep 1; done" >/dev/null 2>&1 </dev/null &
    sleep 1.5
    pidof penfast 2>/dev/null
    ;;
  stop)
    stop_all
    ;;
  *)
    echo "usage: $0 start|stop"
    exit 2
    ;;
esac
