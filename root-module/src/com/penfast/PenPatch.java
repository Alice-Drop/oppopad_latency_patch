package com.penfast;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.RandomAccessFile;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;

/**
 * PenPatch: 去掉 Goodix 手写笔算法库 libafepanel_gt9966.so 的“首点死区锁点”。
 *
 * 背景（2026-12-31 实测 + 反汇编结论）：
 *   libafepanel_gt9966.so 的 AppStylusCoorOpt() 末尾有一段“死区 + 比例回拉”滤波：
 *     若 |候选坐标 - 上一输出| <= 阈值 w25: 输出 = 上一输出（坐标被按住不动）
 *     否则: 输出 = 上一输出 + (候选 - 上一输出) * (|d| - w25) / |d|
 *   阈值 w25 = 基础值 60 + 若干来自配置 gstStylusFilterCfg 的加成（默认 100/80/50...），
 *   落笔后前 32 帧叠加“首点加成”100，导致每次落笔坐标被冻结约 40ms（中位 15 帧），
 *   短笔画整笔被吞、长笔画起笔缺一截。
 *
 * 本程序以 root 身份改 HAL 进程（vendor-oplus-hardware-touch-V2-hbp5-service）的私有内存：
 *   1) gstStylusFilterCfg（BSS 0x1e7e50）：把死区相关字段清零（cfg[4]/[5]/[8]/[9..10]/[11..12]）
 *   2) guwStylusFirstFilter（0x1e7e4e）= 0；gubJitterMode（0x1e7d00）= 0
 *   3) 两处代码指令（.text 私有副本，写时复制，不改磁盘文件）：
 *        0xbf60c  b.le 0xbf680   -> nop              （永不进入“保持上一输出”分支）
 *        0xbf630  sub w14,w0,w25 -> add w14,w0,#0    （回拉系数 (d-w25)/d -> d/d = 1，全量跟随）
 *   合起来：输出坐标每帧等于候选坐标（等价无死区、无回拉平滑）。
 *
 * 写入前会校验特征字节（不同固件版本若布局不同则跳过，避免写坏内存）；重复执行为幂等。
 *
 * 运行方式（root；由 penpatch_run.sh 守护，HAL 重启后自动重打）：
 *   CLASSPATH=/data/adb/modules/oppopad_pen_lowlatency/penfast.jar \
 *     app_process /system/bin --nice-name=penpatch com.penfast.PenPatch [pid]
 */
public final class PenPatch {

    private static final String HAL_NAME = "vendor-oplus-hardware-touch-V2-hbp5-service";
    private static final String LIB_NAME = "libafepanel_gt9966.so";
    private static final String LOG = "/data/local/tmp/penpatch.log";

    // 以下地址基于 OPD2515 ColorOS 17 / Android 17 的 libafepanel_gt9966.so（2026-10 版本）。
    // 若库版本不同，会因特征字节不匹配而跳过相应改动。
    private static final long OFF_CFG = 0x1e7e50L;            // gstStylusFilterCfg (16 字节)
    private static final long OFF_FIRST_FILTER = 0x1e7e4eL;   // guwStylusFirstFilter (u8)
    private static final long OFF_JITTER_MODE = 0x1e7d00L;    // gubJitterMode (u8)
    private static final long OFF_CODE1 = 0xbf60cL;           // b.le hold-branch
    private static final long OFF_CODE2 = 0xbf630L;           // sub w14,w0,w25,uxth

    private static final byte[] CFG_ORIG = {
            0x2c, 0x01, 0x20, 0x0f, 0x32, 0x50, 0x50, 0x00,
            0x20, 0x32, 0x00, 0x64, 0x00, 0x04, (byte) 0x9c, 0x00 };
    private static final byte[] CFG_WANT = {
            0x2c, 0x01, 0x20, 0x0f, 0x00, 0x00, 0x50, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x04, (byte) 0x9c, 0x00 };
    private static final byte[] CODE1_ORIG = { (byte) 0xad, 0x03, 0x00, 0x54 };
    private static final byte[] CODE1_WANT = { 0x1f, 0x20, 0x03, (byte) 0xd5 }; // nop
    private static final byte[] CODE2_ORIG = { 0x0e, 0x20, 0x39, 0x4b };
    private static final byte[] CODE2_WANT = { 0x0e, 0x00, 0x00, 0x11 };        // add w14,w0,#0

    private static FileOutputStream sLog;

    private PenPatch() {
    }

    private static synchronized void log(String s) {
        try {
            if (sLog == null) {
                File f = new File(LOG);
                if (f.length() > 256 * 1024) {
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
        System.out.println("PenPatch: " + s);
    }

    private static String hex(byte[] b, int n) {
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < n && i < b.length; i++) {
            sb.append(String.format("%02x", b[i] & 0xff));
        }
        return sb.toString();
    }

    private static byte[] readFile(String path) {
        try {
            FileInputStream in = new FileInputStream(path);
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int r;
            while ((r = in.read(buf)) > 0) {
                bos.write(buf, 0, r);
            }
            in.close();
            return bos.toByteArray();
        } catch (Throwable t) {
            return null;
        }
    }

    private static String findPid() {
        File[] ps = new File("/proc").listFiles();
        if (ps == null) {
            return null;
        }
        for (File f : ps) {
            String name = f.getName();
            if (!name.matches("[0-9]+")) {
                continue;
            }
            byte[] cmd = readFile("/proc/" + name + "/cmdline");
            if (cmd == null) {
                continue;
            }
            String s = new String(cmd, StandardCharsets.UTF_8);
            if (s.contains(HAL_NAME)) {
                return name;
            }
        }
        return null;
    }

    // 用 maps 中 libafepanel 第一条映射的起始地址作为库的基址（vaddr 0 对齐，首段 r--p offset 0）。
    private static long findBase(String pid) {
        byte[] maps = readFile("/proc/" + pid + "/maps");
        if (maps == null) {
            return -1;
        }
        String text = new String(maps, StandardCharsets.UTF_8);
        for (String line : text.split("\n")) {
            if (line.contains(LIB_NAME)) {
                int dash = line.indexOf('-');
                if (dash <= 0) {
                    continue;
                }
                try {
                    return Long.parseLong(line.substring(0, dash), 16);
                } catch (NumberFormatException ignored) {
                    return -1;
                }
            }
        }
        return -1;
    }

    private static byte[] readMem(RandomAccessFile raf, long addr, int n) throws Exception {
        byte[] b = new byte[n];
        raf.seek(addr);
        raf.readFully(b);
        return b;
    }

    private static void writeMem(RandomAccessFile raf, long addr, byte[] b) throws Exception {
        raf.seek(addr);
        raf.write(b);
    }

    private static int run(String[] args) {
        String pid = (args != null && args.length > 0) ? args[0] : findPid();
        if (pid == null || pid.isEmpty()) {
            log("HAL process not found (" + HAL_NAME + ")");
            return 2;
        }
        long base = findBase(pid);
        if (base <= 0) {
            log("pid=" + pid + " libafepanel not mapped yet");
            return 3;
        }
        RandomAccessFile raf = null;
        try {
            raf = new RandomAccessFile("/proc/" + pid + "/mem", "rw");
            StringBuilder res = new StringBuilder();
            boolean ok = true;

            // 1) gstStylusFilterCfg
            byte[] cfg = readMem(raf, base + OFF_CFG, CFG_ORIG.length);
            if (Arrays.equals(cfg, CFG_WANT)) {
                res.append("cfg=already ");
            } else if (Arrays.equals(cfg, CFG_ORIG)) {
                writeMem(raf, base + OFF_CFG, CFG_WANT);
                res.append("cfg=patched ");
            } else {
                res.append("cfg=mismatch(").append(hex(cfg, 16)).append(") ");
                ok = false;
            }

            // 2) first filter / jitter mode
            byte[] ff = readMem(raf, base + OFF_FIRST_FILTER, 1);
            if (ff[0] != 0) {
                writeMem(raf, base + OFF_FIRST_FILTER, new byte[]{ 0 });
                res.append("firstFilter=").append(ff[0] & 0xff).append("->0 ");
            } else {
                res.append("firstFilter=0 ");
            }
            byte[] jm = readMem(raf, base + OFF_JITTER_MODE, 1);
            if (jm[0] != 0) {
                writeMem(raf, base + OFF_JITTER_MODE, new byte[]{ 0 });
                res.append("jitterMode=1->0 ");
            }

            // 3) code patches
            byte[] c1 = readMem(raf, base + OFF_CODE1, 4);
            if (Arrays.equals(c1, CODE1_WANT)) {
                res.append("code1=already ");
            } else if (Arrays.equals(c1, CODE1_ORIG)) {
                writeMem(raf, base + OFF_CODE1, CODE1_WANT);
                res.append("code1=patched ");
            } else {
                res.append("code1=mismatch(").append(hex(c1, 4)).append(") ");
                ok = false;
            }
            byte[] c2 = readMem(raf, base + OFF_CODE2, 4);
            if (Arrays.equals(c2, CODE2_WANT)) {
                res.append("code2=already ");
            } else if (Arrays.equals(c2, CODE2_ORIG)) {
                writeMem(raf, base + OFF_CODE2, CODE2_WANT);
                res.append("code2=patched ");
            } else {
                res.append("code2=mismatch(").append(hex(c2, 4)).append(") ");
                ok = false;
            }

            log("pid=" + pid + " base=0x" + Long.toHexString(base) + " " + res + (ok ? "OK" : "PARTIAL"));
            return ok ? 0 : 4;
        } catch (Throwable t) {
            log("pid=" + pid + " base=0x" + Long.toHexString(base) + " error: " + t);
            return 5;
        } finally {
            try {
                if (raf != null) {
                    raf.close();
                }
            } catch (Throwable ignored) {
            }
        }
    }

    public static void main(String[] args) {
        int rc;
        try {
            rc = run(args);
        } catch (Throwable t) {
            log("fatal: " + t);
            rc = 9;
        }
        System.exit(rc);
    }
}
