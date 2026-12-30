package com.penfast;

import android.content.Context;
import android.content.Intent;
import android.os.Looper;
import android.os.Process;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.lang.reflect.Method;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;

/**
 * PenFast: 直接读取蓝牙笔按键的 evdev 节点（/dev/input/eventN），
 * 在 KEY_F21 按下（value=1）的瞬间立即发送 OPPO 的 PENCIL_SINGLE_CLICK 广播。
 *
 * 背景：系统 com.oplus.exsystemservice 的 EventManager 为区分“单双击”，
 * 要等按键抬起后再延迟 200ms 才发送单机广播（实测从 evdev DOWN 到广播中位 435ms），
 * 再加上 InputReader/InputDispatcher 回调延迟 50~90ms，导致“按下按键立即下笔”时
 * 笔记应用还来不及切到橡皮。本进程把这段路径缩短为：evdev -> 本进程 -> 广播。
 *
 * 运行方式（root，由 KernelSU service.sh 拉起）：
 *   CLASSPATH=/data/adb/modules/oppopad_pen_lowlatency/penfast.jar \
 *     app_process /system/bin com.penfast.PenFast [测试用设备路径]
 *
 * 同时需把 Settings.Global ipe_pencil_single_click 置 0，关闭系统原本那条 200ms 延迟的广播，
 * 避免每次按键被切换两次（本进程负责发送同样的广播，extras 与原实现一致：action=1, trigger_type=0）。
 */
public final class PenFast {

    private static final String ACTION = "com.oplus.ipemanager.action.PENCIL_SINGLE_CLICK";
    private static final String PERM = "com.oplus.ipemanager.permission.receiver.DOUBLE_CLICK";
    private static final String MODDIR = "/data/adb/modules/oppopad_pen_lowlatency";
    private static final String LOG = "/data/local/tmp/penfast.log";
    private static final String OOM_ADJ = "/proc/self/oom_score_adj";

    private static final int EV_KEY = 1;
    private static final int KEY_F21 = 191;
    private static final int REC_SIZE = 24;          // struct input_event on arm64
    private static final int BUF_RECS = 64;
    private static final long DEBOUNCE_MS = 30;

    private static Context sCtx;
    private static int sAction = 1;
    private static long sLastDownMonoNs = 0;
    private static FileOutputStream sLog;

    private PenFast() {
    }

    // ---------------------------------------------------------------- logging

    private static synchronized void log(String s) {
        try {
            if (sLog == null) {
                File f = new File(LOG);
                if (f.length() > 512 * 1024) {
                    File old = new File(LOG + ".1");
                    if (old.exists()) {
                        old.delete();
                    }
                    f.renameTo(old);
                    f = new File(LOG);
                }
                sLog = new FileOutputStream(f, true);
            }
            String line = String.format("%d %s%n", System.currentTimeMillis(), s);
            sLog.write(line.getBytes(StandardCharsets.UTF_8));
            sLog.flush();
        } catch (Throwable ignored) {
        }
    }

    // ---------------------------------------------------------------- device scan

    private static boolean isPenName(String name) {
        if (name == null) {
            return false;
        }
        String n = name.trim().toLowerCase();
        if (n.startsWith("touchpanel")) {
            return false;
        }
        return n.contains("pencil") || n.contains("stylus") || n.contains("stylo")
                || n.equals("oppo pen") || n.equals("oppo pen2") || n.equals("oppo pen 2");
    }

    /** 返回匹配到的 /dev/input/eventN 路径；找不到返回 null。 */
    private static String findPenDevice() {
        File dir = new File("/sys/class/input");
        File[] list = dir.listFiles();
        if (list == null) {
            return null;
        }
        // 优先保证编号顺序稳定
        java.util.Arrays.sort(list, (a, b) -> a.getName().compareTo(b.getName()));
        for (File ev : list) {
            String n = ev.getName();
            if (!n.startsWith("event")) {
                continue;
            }
            String name = readName(new File(ev, "device/name"));
            if (isPenName(name)) {
                return "/dev/input/" + n;
            }
        }
        return null;
    }

    private static String readName(File f) {
        try (InputStream in = new FileInputStream(f)) {
            byte[] b = new byte[128];
            int n = in.read(b);
            if (n <= 0) {
                return "";
            }
            return new String(b, 0, n, StandardCharsets.UTF_8).trim();
        } catch (Throwable t) {
            return "";
        }
    }

    // ---------------------------------------------------------------- core

    private static void handleDown(long evSec, long evUsec) {
        long nowNs = System.nanoTime();
        if (sLastDownMonoNs != 0 && nowNs - sLastDownMonoNs < DEBOUNCE_MS * 1000000L) {
            return;
        }
        sLastDownMonoNs = nowNs;
        try {
            Intent i = new Intent(ACTION);
            i.putExtra("action", sAction);
            i.putExtra("trigger_type", "0");
            sCtx.sendBroadcast(i, PERM);
            long afterNs = System.nanoTime();
            long evUs = evSec * 1000000L + evUsec;
            long nowMonoUs = nowNs / 1000L;
            long nowRealUs = System.currentTimeMillis() * 1000L;
            // 真实 uhid 笔事件时间戳走 CLOCK_MONOTONIC；sendevent 注入的事件可能走 CLOCK_REALTIME，
            // 取更接近当前时刻的那个时钟域计算从内核打时间戳到本进程读到的唤醒延迟。
            long wakeUs = Math.abs(evUs - nowMonoUs) <= Math.abs(evUs - nowRealUs)
                    ? nowMonoUs - evUs : nowRealUs - evUs;
            long sendUs = afterNs / 1000L - nowMonoUs;
            log("F21 down action=" + sAction + " ev=" + evSec + "." + String.format("%06d", evUsec)
                    + " wake_delay_us=" + wakeUs + " send_us=" + sendUs);
        } catch (Throwable t) {
            log("broadcast error: " + t);
        }
    }

    private static void readLoop(String path) throws Exception {
        byte[] buf = new byte[REC_SIZE * BUF_RECS];
        ByteBuffer bb = ByteBuffer.wrap(buf).order(ByteOrder.LITTLE_ENDIAN);
        int off = 0;
        try (InputStream in = new FileInputStream(path)) {
            for (;;) {
                if (off == buf.length) {
                    // 不应发生：单次读取远小于缓冲
                    off = 0;
                }
                int n = in.read(buf, off, buf.length - off);
                if (n <= 0) {
                    throw new java.io.EOFException("eof");
                }
                off += n;
                int p = 0;
                while (p + REC_SIZE <= off) {
                    int type = bb.getShort(p + 16) & 0xffff;
                    int code = bb.getShort(p + 18) & 0xffff;
                    int value = bb.getInt(p + 20);
                    if (type == EV_KEY && code == KEY_F21 && value == 1) {
                        handleDown(bb.getLong(p), bb.getLong(p + 8));
                    }
                    p += REC_SIZE;
                }
                if (p > 0) {
                    System.arraycopy(buf, p, buf, 0, off - p);
                    off -= p;
                }
            }
        }
    }

    private static void loadConfig() {
        try {
            File f = new File(MODDIR, "penfast_action");
            if (f.exists()) {
                String s = readName(f);
                int v = Integer.parseInt(s.trim());
                if (v > 0) {
                    sAction = v;
                }
            }
        } catch (Throwable ignored) {
        }
    }

    private static void initContext() throws Exception {
        if (Looper.myLooper() == null) {
            Looper.prepareMainLooper();
        }
        Class<?> at = Class.forName("android.app.ActivityThread");
        Method systemMain = at.getDeclaredMethod("systemMain");
        systemMain.setAccessible(true);
        Object thread = systemMain.invoke(null);
        Method getSystemContext = at.getDeclaredMethod("getSystemContext");
        getSystemContext.setAccessible(true);
        sCtx = (Context) getSystemContext.invoke(thread);
        if (sCtx == null) {
            throw new IllegalStateException("system context is null");
        }
    }

    public static void main(String[] args) {
        try {
            initContext();
        } catch (Throwable t) {
            log("fatal init: " + t);
            return;
        }
        try {
            Process.setThreadPriority(-20);
        } catch (Throwable ignored) {
        }
        try (FileOutputStream o = new FileOutputStream(OOM_ADJ)) {
            o.write("-1000".getBytes(StandardCharsets.UTF_8));
        } catch (Throwable ignored) {
        }
        loadConfig();
        String forced = args != null && args.length > 0 ? args[0] : null;
        log("penfast start pid=" + Process.myPid() + " action=" + sAction
                + (forced != null ? " forced=" + forced : " (auto-scan)"));
        for (;;) {
            String path = forced != null ? forced : findPenDevice();
            if (path == null) {
                try {
                    Thread.sleep(500);
                } catch (InterruptedException ignored) {
                }
                continue;
            }
            try {
                log("open " + path);
                readLoop(path);
            } catch (Throwable t) {
                log("dev closed/err " + path + ": " + t);
                try {
                    Thread.sleep(150);
                } catch (InterruptedException ignored) {
                }
            }
        }
    }
}
