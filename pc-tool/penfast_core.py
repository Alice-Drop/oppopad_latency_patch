#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PenFast 电脑端工具核心逻辑（仅依赖 Python 3 标准库 + adb）。

两种互斥的按键加速方式（可切换，不能同时开启，否则一次按键会切换两次）：
  root 方案：KernelSU/Magisk/APatch 模块 + penfast 守护进程 + HBP 日志/休眠优化；
  免 root 方案：无障碍服务 APK + Settings.Global 两个值（零权限、不需 root；可纯平板操作或电脑一键）。
另提供“临时 root（仅本次书写优化）”与“恢复原状”。
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

def _bundle_root() -> Path:
    """源码运行时 = 仓库根目录；PyInstaller 冻结后 = 解包临时目录（_MEIPASS）。"""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", str(Path(sys.executable).resolve().parent)))
    return Path(__file__).resolve().parent.parent


ROOT = _bundle_root()
MODDIR = "/data/adb/modules/oppopad_pen_lowlatency"
PKG = "com.penfast.noroot"
SVC = f"{PKG}/{PKG}.PenKeyService"
SETTING = "ipe_pencil_single_click"
ACTION_SETTING = "penfast_action"
BACKUP = "/data/local/tmp/pen_button_backup"
TMP = "/data/local/tmp/pf_pc"
def _latest_apk() -> Path:
    apks = sorted((ROOT / "dist").glob("PenFast-noroot-v*.apk"))
    return apks[-1] if apks else (ROOT / "dist" / "PenFast-noroot-v1.2.apk")
APK = _latest_apk()
ROOT_FILES = [
    ("module.prop", "module.prop", "644"),
    ("service.sh", "service.sh", "755"),
    ("penfast_run.sh", "penfast_run.sh", "755"),
    ("penpatch_run.sh", "penpatch_run.sh", "755"),
    ("penfast.jar", "penfast.jar", "644"),
    ("penfast_action", "penfast_action", "644"),
]


class PenFastError(Exception):
    pass


def _bundled_adb() -> str | None:
    """pc-tool/platform-tools/<os>/adb —— 随发布包附带的官方 platform-tools。"""
    if os.name == "nt":
        plat = "windows"
    elif sys.platform == "darwin":
        plat = "darwin"
    else:
        plat = "linux"
    exe = "adb.exe" if plat == "windows" else "adb"
    p = ROOT / "pc-tool" / "platform-tools" / plat / exe
    if p.exists():
        if plat != "windows":
            try:
                os.chmod(p, 0o755)
            except OSError:
                pass
        return str(p)
    return None


def find_adb() -> str:
    b = _bundled_adb()
    if b:
        return b
    cands = []
    if os.environ.get("ADB"):
        cands.append(os.environ["ADB"])
    w = shutil.which("adb")
    if w:
        cands.append(w)
    cands += [
        str(Path.home() / "Library/Android/sdk/platform-tools/adb"),
        "/opt/homebrew/bin/adb",
        "/usr/local/bin/adb",
        str(Path.home() / "Android/Sdk/platform-tools/adb"),
        str(Path.home() / "AppData/Local/Android/Sdk/platform-tools/adb.exe"),
    ]
    for c in cands:
        if c and Path(c).exists():
            return c
    raise PenFastError(
        "找不到 adb。请使用带 platform-tools 的完整发布包，"
        "或安装 Android platform-tools 并把 adb 加入 PATH（或设置环境变量 ADB=/path/to/adb）。"
    )


def _run(cmd, timeout=40):
    try:
        return subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout, text=True, errors="replace",
        )
    except subprocess.TimeoutExpired as e:
        return subprocess.CompletedProcess(cmd, 124, (e.stdout or "") + "\n[timeout]")


class Device:
    def __init__(self, adb: str | None = None):
        self.adb = adb or find_adb()

    # ---------- low level ----------
    def list_devices(self):
        r = _run([self.adb, "devices", "-l"], timeout=15)
        out = []
        for line in r.stdout.splitlines():
            line = line.strip()
            if not line or line.startswith("List of devices") or line.startswith("*"):
                continue
            parts = line.split()
            if len(parts) >= 2 and parts[1] != "offline":
                out.append(parts)
        return out

    def connect(self):
        devs = self.list_devices()
        online = [d for d in devs if d[1] == "device"]
        if not online:
            if devs:
                raise PenFastError("设备状态为 %s，请在平板上确认 USB 调试授权弹窗。" % devs[0][1])
            raise PenFastError(
                "未发现 adb 设备。请打开平板「开发者选项 → USB 调试」，用数据线连接电脑并在平板上允许调试。"
            )
        self.serial = online[0][0]
        return self

    def shell(self, cmd: str, timeout=30):
        return _run([self.adb, "-s", self.serial, "shell", cmd], timeout=timeout)

    def sh(self, cmd: str, timeout=30) -> str:
        return self.shell(cmd, timeout=timeout).stdout.replace("\r", "").strip()

    def su_shell(self, cmd: str, timeout=60):
        return self.shell("su -c " + shlex.quote(cmd), timeout=timeout)

    def su(self, cmd: str, timeout=60) -> str:
        return self.su_shell(cmd, timeout=timeout).stdout.replace("\r", "").strip()

    def push(self, local: Path, remote: str):
        r = _run([self.adb, "-s", self.serial, "push", str(local), remote], timeout=60)
        if r.returncode != 0 and "error" in r.stdout.lower():
            raise PenFastError("adb push 失败: %s" % r.stdout.strip()[-400:])

    # ---------- queries ----------
    def prop(self, key: str) -> str:
        return self.sh("getprop " + key)

    def get_setting(self) -> str:
        return self.sh("settings get global " + SETTING)

    def root_ok(self) -> bool:
        return "uid=0" in self.su("id")

    def persistent_root(self) -> str:
        # KernelSU / Magisk / APatch 任一特征
        out = self.su(
            "for p in ksud magisk apd; do command -v $p 2>/dev/null; done; "
            "ls -d /data/adb/ksu /data/adb/magisk /data/adb/ap 2>/dev/null"
        )
        low = out.lower()
        if "ksu" in low or "ksud" in low:
            return "KernelSU"
        if "magisk" in low:
            return "Magisk"
        if "/data/adb/ap" in low or "apd" in low:
            return "APatch"
        return ""

    def penfast_pid(self) -> str:
        if not self.root_ok():
            return ""
        return self.su("pidof penfast 2>/dev/null")

    def module_installed(self) -> bool:
        if not self.root_ok():
            return False
        return self.su(f"test -f {MODDIR}/service.sh && echo yes") == "yes"

    def noroot_installed(self) -> bool:
        return self.sh(f"pm path {PKG} 2>/dev/null").startswith("package:")

    def noroot_enabled(self) -> bool:
        v = self.sh("settings get secure enabled_accessibility_services")
        return SVC in v or SVC.replace("/", "/") in v

    def pen_device(self) -> tuple[str, str]:
        out = self.sh("getevent -pl 2>/dev/null")
        cur_dev = ""
        cur_name = ""
        for line in out.splitlines():
            s = line.strip()
            if s.startswith("add device"):
                cur_dev = s
            elif s.startswith("name:"):
                cur_name = s.split(":", 1)[1].strip().strip('"')
            elif "KEY_F21" in s:
                return cur_dev, cur_name
        return "", ""

    def backup_value(self) -> str:
        def valid(v):
            return v.isdigit() and int(v) > 0
        if self.root_ok():
            for cmd in (f"cat {BACKUP} 2>/dev/null", f"cat {MODDIR}/.orig_single_click 2>/dev/null"):
                v = self.su(cmd).strip()
                if valid(v):
                    return v
        v = self.sh(f"settings get global {ACTION_SETTING}").strip()
        if valid(v):
            return v
        return "1"

    def hbp_node(self) -> str:
        if not self.root_ok():
            return ""
        return self.su(
            "ls /sys/devices/platform/soc/soc:hbp@*/debug_level "
            "/sys/devices/platform/soc/*hbp*/debug_level 2>/dev/null | head -1"
        )

    def status(self) -> dict:
        d = {
            "serial": self.serial,
            "model": self.prop("ro.product.model"),
            "rom": self.prop("ro.build.version.oplusrom"),
            "release": self.prop("ro.build.version.release"),
            "exsystem": self.sh("pm path com.oplus.exsystemservice 2>/dev/null"),
            "ipemanager": self.sh("pm path com.oplus.ipemanager 2>/dev/null"),
            "setting": self.get_setting(),
            "noroot_installed": self.noroot_installed(),
            "noroot_enabled": self.noroot_enabled(),
            "root": self.root_ok(),
        }
        d["persistent_root"] = self.persistent_root() if d["root"] else ""
        dev, name = self.pen_device()
        d["pen_dev"], d["pen_name"] = dev, name
        d["penfast_pid"] = self.penfast_pid() if d["root"] else ""
        d["module"] = self.module_installed() if d["root"] else False
        d["compatible"] = bool(d["exsystem"] and d["ipemanager"] and dev)
        return d

    # ---------- helpers ----------
    def _stop_penfast(self, log):
        if not self.root_ok():
            return
        if self.module_installed():
            self.su(f"sh {MODDIR}/penfast_run.sh stop")
        else:
            self.su("pkill -9 -f penfast_supervisor 2>/dev/null; "
                    "for p in $(pidof penfast 2>/dev/null); do kill -9 $p 2>/dev/null; done; true")
        if self.penfast_pid():
            log("[!] penfast 仍在运行，稍后重试清理")
        else:
            log("[√] 已停止 penfast 守护进程")

    def _restore_setting(self, value: str | None = None):
        v = value or self.backup_value()
        if not (v.isdigit() and int(v) > 0):
            v = "1"
        self.sh(f"settings put global {SETTING} {v}")
        return v

    def _disable_noroot_service(self, log):
        if self.noroot_enabled() or self.sh("settings get secure accessibility_enabled") == "1":
            self.sh("settings put secure enabled_accessibility_services null")
            self.sh("settings put secure accessibility_enabled 0")
            time.sleep(0.4)
            log("[√] 已关闭免 root 无障碍服务（避免与 root 方案双切）")

    def _apply_writing_tweaks(self, log):
        node = self.hbp_node()
        if node:
            self.su(f'echo 1 > "{node}"')
            val = self.su(f'cat "{node}"')
            log(f"[√] HBP debug_level 已置 1: {val}")
        else:
            log("[i] 未找到 HBP debug_level 节点（非 OPPO/一加设备或路径不同，已跳过）")
        if self.prop("persist.bluetooth.stylus_sleep_state_enabled") != "":
            self.su("setprop persist.bluetooth.stylus_sleep_state_enabled false")
            log("[√] persist.bluetooth.stylus_sleep_state_enabled = " +
                self.prop("persist.bluetooth.stylus_sleep_state_enabled"))

    # ---------- actions ----------
    def apply_root(self, log=print) -> bool:
        log("== 开始应用 Root 方案（满血） ==")
        st = self.status()
        if not st["compatible"]:
            log("[!] 警告：未完全满足适用条件（exsystemservice / ipemanager / KEY_F21 笔设备）。继续尝试…")
        if not st["root"]:
            raise PenFastError("设备没有可用的 su（root）。请先刷入 KernelSU / Magisk / APatch，或改用免 root 方案。")
        persistent = st["persistent_root"]

        self._disable_noroot_service(log)

        # 1) 备份原单击动作
        bk = self.backup_value()
        log(f"[i] 原单击动作备份值: {bk}")
        log(f"[i] 当前 {SETTING} = {self.get_setting()}")

        # 2) 推送模块文件到模块目录
        self.shell(f"rm -rf {TMP}")
        self.shell(f"mkdir -p {TMP}")
        for name, _, _ in ROOT_FILES:
            src = ROOT / "root-module" / name
            if not src.exists():
                raise PenFastError(f"缺少文件: {src}")
            self.push(src, f"{TMP}/{name}")
        cmd = f"mkdir -p {MODDIR}; cp {TMP}/* {MODDIR}/; "
        for name, _, mode in ROOT_FILES:
            cmd += f"chmod {mode} {MODDIR}/{name}; "
        cmd += f"echo {bk} > {MODDIR}/.orig_single_click; echo {bk} > {BACKUP}; "
        cmd += f"ls -l {MODDIR}"
        log(self.su(cmd))
        self.shell(f"rm -rf {TMP}")
        log(f"[√] 模块文件已部署到 {MODDIR}")

        # 3) 立即应用书写侧优化
        self._apply_writing_tweaks(log)

        # 4) 启动 penfast
        out = self.su(f"sh {MODDIR}/penfast_run.sh start")
        pid = self.penfast_pid()
        if not pid:
            raise PenFastError("penfast 启动失败。输出: " + out[-300:])
        log(f"[√] penfast 已启动 pid={pid}")

        # 5) 关闭系统 200ms 延迟单击，并写到备份
        self.sh(f"settings put global {SETTING} 0")
        time.sleep(0.2)
        now = self.get_setting()
        self.su(f"echo {bk} > {MODDIR}/.orig_single_click; echo {bk} > {BACKUP}")
        if now != "0":
            raise PenFastError(f"写入 {SETTING}=0 失败（当前 {now}）")
        log(f"[√] {SETTING} = {now}（系统旧单击路径已关闭，原值 {bk} 已备份）")

        # 6) 启动书写锁点补丁守护（去掉 Goodix 手写笔算法的首点死区锁点；HAL 重启后自动重打）
        out = self.su(f"sh {MODDIR}/penpatch_run.sh start")
        time.sleep(0.5)
        plog = self.su("tail -n 1 /data/local/tmp/penpatch.log 2>/dev/null").strip()
        log("[√] penpatch 守护已启动（书写锁点补丁）: " + (out.strip() or "ok"))
        if plog:
            log("    " + plog.split(" ", 1)[-1])
        if persistent:
            log(f"[√] 检测到持久 root: {persistent} → 模块已就位，每次开机自动生效。")
        else:
            log("[!] 未检测到 KernelSU/Magisk/APatch：这是临时 root。")
            log("    · 重启后 debug_level 会回到 4、penfast 不会自启，需要重新运行本工具；")
            log("    · 且 ipe_pencil_single_click 保持 0 会让笔键失效——临时 root 用户建议改用"
                "「免 root 方案」负责按键 +「临时 root（仅本次书写优化）」。")
        log("完成：Root 方案已生效。按一下笔身按键试试（按下即切，不要等抬起）。")
        return True

    def apply_noroot(self, log=print) -> bool:
        log("== 开始应用免 root 方案（按键加速，零权限） ==")
        if not APK.exists():
            raise PenFastError(f"缺少 APK: {APK}")
        st = self.status()
        if not st["compatible"]:
            log("[!] 警告：未完全满足适用条件（exsystemservice / ipemanager / KEY_F21 笔设备）。继续尝试…")

        # 若 root penfast 正在跑，先停掉并恢复设置，避免双切
        if st["root"] and self.penfast_pid():
            self._stop_penfast(log)
        orig = self.backup_value()

        # 安装 APK（覆盖安装）
        r = _run([self.adb, "-s", self.serial, "install", "-r", str(APK)], timeout=90)
        if "Success" not in r.stdout:
            raise PenFastError("APK 安装失败: " + r.stdout.strip()[-400:])
        log("[√] 已安装 " + APK.name + "（无需授予任何权限）")

        # 写设置：原动作编号 + 关闭系统 200ms 旧路径。这两条 adb shell 即可，无需 root
        self.sh(f"settings put global {ACTION_SETTING} {orig}")
        self.sh(f"settings put global {SETTING} 0")
        log(f"[√] {SETTING} = 0，{ACTION_SETTING} = {orig}（原单击动作已备份）")

        # 顺序打开无障碍：先写服务列表，再写 accessibility_enabled
        self.sh(f"settings put secure enabled_accessibility_services {SVC}")
        time.sleep(0.4)
        self.sh("settings put secure accessibility_enabled 1")
        ok = False
        for _ in range(30):
            time.sleep(0.3)
            bound = self.sh("dumpsys accessibility 2>/dev/null | grep -A2 'Bound services' | grep -c PenFast")
            if self.get_setting() == "0" and self.noroot_enabled() and bound.strip() not in ("", "0"):
                ok = True
                break
        if not ok:
            bound = self.sh("dumpsys accessibility 2>/dev/null | grep -A2 'Bound services' | head -3")
            log("[i] 无障碍绑定状态: " + bound.replace("\n", " "))
            raise PenFastError(
                "无障碍服务未成功连接。请打开平板上的「PenFast 笔键快切」应用，按提示在 设置→无障碍 中手动开启服务，然后再运行一次本工具。"
            )
        log("[√] 无障碍服务已连接，按下笔键即发送广播")
        log("完成：免 root 按键加速已生效（仅按键；书写侧保持系统原样）。")
        return True

    def apply_temp_root(self, log=print) -> bool:
        log("== 临时 root：仅本次书写优化（HBP 日志 + 蓝牙笔休眠） ==")
        if not self.root_ok():
            raise PenFastError("设备没有可用的 su（root）。")
        pr = self.persistent_root()
        if pr:
            log(f"[i] 你已有持久 root（{pr}），正常使用「Root 方案」即可获得完整且长期的效果。")
        self._apply_writing_tweaks(log)
        log("[i] 未修改按键切换设置（ipe_pencil_single_click 保持原值）。")
        log("    按键加速请配合「免 root 方案」使用，两个可以共存：")
        log("    · 免 root 方案负责按下瞬间切橡皮（跨重启有效，但需一次 adb 授权）；")
        log("    · 本临时 root 操作负责书写侧优化（重启后失效，需要时再点一次）。")
        return True

    def restore(self, log=print, uninstall=True) -> bool:
        log("== 恢复原状 ==")
        st = self.status()
        if st["root"]:
            self._stop_penfast(log)
            self.su("sh " + MODDIR + "/penpatch_run.sh stop 2>/dev/null; "
                    "pkill -9 -f penpatch_supervisor 2>/dev/null; true")
            log('[√] 已停止 penpatch 守护（若 HAL 内存补丁需立即还原：重启 HAL 或重启设备）')
            v = self._restore_setting()
            log(f"[√] {SETTING} 已恢复为 {v}")
            self._disable_noroot_service(log)
            if uninstall:
                # 清除 HAL 进程内的书写锁点补丁（改的是进程内存，重启 HAL 即还原）
                self.su("setprop ctl.restart vendor.touch-aidl-2")
                log("[√] 已重启 touch HAL，清除其内存中的书写补丁")
                node = self.hbp_node()
                if node:
                    self.su(f'echo 4 > "{node}"')
                    log("[√] HBP debug_level 恢复为 4（系统默认）")
                if self.prop("persist.bluetooth.stylus_sleep_state_enabled") != "":
                    self.su("setprop persist.bluetooth.stylus_sleep_state_enabled true")
                    log("[√] persist.bluetooth.stylus_sleep_state_enabled 恢复为 true")
                if self.module_installed():
                    self.su(f"rm -rf {MODDIR}")
                    log("[√] 已移除 root 模块目录（重启后不再自动加载）")
        else:
            self._disable_noroot_service(log)
            v = self._restore_setting()
            log(f"[√] {SETTING} 已恢复为 {v}")
        self.sh(f"settings delete global {ACTION_SETTING}")
        if self.noroot_installed() and uninstall:
            r = _run([self.adb, "-s", self.serial, "uninstall", PKG], timeout=60)
            log("[√] 已卸载 " + PKG if "Success" in r.stdout else "[i] 卸载返回: " + r.stdout.strip())
        log("完成：已恢复系统原始行为。")
        return True


def format_status(d: dict) -> str:
    lines = [
        f"设备: {d['model']}  (序列号 {d['serial']})",
        f"系统: ColorOS/OxygenOS {d['rom']}  Android {d['release']}",
        f"适用条件: {'✓ 满足' if d['compatible'] else '✗ 不满足'}  "
        f"[exsystemservice={'有' if d['exsystem'] else '无'}, ipemanager={'有' if d['ipemanager'] else '无'}, "
        f"笔={'有' if d['pen_dev'] else '无'}" + (f" {d['pen_name']}" if d['pen_name'] else "") + "]",
        f"设置 ipe_pencil_single_click = {d['setting']}   (0=PenFast 已接管，1=系统原始)",
        f"root: {'有 su' if d['root'] else '无'}"
        + (f" / 持久 root: {d['persistent_root'] or '未检测到（可能是临时 root）'}" if d['root'] else "")
        + (f" / penfast pid={d['penfast_pid']}" if d.get('penfast_pid') else "")
        + (" / 模块已部署" if d.get('module') else ""),
        f"免 root 应用: {'已安装' if d['noroot_installed'] else '未安装'}，"
        f"无障碍服务: {'已开启' if d['noroot_enabled'] else '未开启'}",
    ]
    # 当前生效模式判断
    if d.get("penfast_pid") and d["setting"] == "0":
        lines.append("当前生效: Root 方案（满血）" + ("" if d.get("module") else "（注意：模块文件缺失，重启后失效）"))
    elif d["noroot_enabled"] and d["setting"] == "0":
        lines.append("当前生效: 免 root 方案（仅按键加速）")
    elif d["setting"] == "0":
        lines.append("当前生效: 设置被置 0，但没有任何加速进程在运行 → 笔键可能无反应，请重新应用方案或恢复原状！")
    else:
        lines.append("当前生效: 系统原始路径（约 435 ms 按键延迟）")
    return "\n".join(lines)


def self_test(log=print) -> int:
    """打包后自检：资源是否齐全、内置 adb 能否运行、设备是否连接（不要求连接）。"""
    ok = True
    log("frozen=%s  ROOT=%s" % (getattr(sys, "frozen", False), ROOT))
    for n, _, _ in ROOT_FILES:
        p = ROOT / "root-module" / n
        log("  asset root-module/%s: %s" % (n, "ok" if p.exists() else "MISSING"))
        ok = ok and p.exists()
    log("  asset apk: %s (%s)" % (APK.name, "ok" if APK.exists() else "MISSING"))
    ok = ok and APK.exists()
    try:
        adb = find_adb()
        log("  adb: " + adb)
        r = _run([adb, "version"], timeout=15)
        first = (r.stdout or "").splitlines()[0] if r.stdout else ""
        log("  adb version: " + first)
        ok = ok and r.returncode == 0
    except Exception as e:
        log("  adb FAILED: %s" % e)
        return 1
    try:
        import tkinter
        r = tkinter.Tk()
        r.withdraw()
        ver = tkinter.TkVersion
        r.destroy()
        log("  tkinter: OK (Tk %s)" % ver)
    except Exception as e:
        log("  tkinter: FAILED: %s" % e)
        ok = False
    try:
        st = Device().connect().status()
        log("  device: " + st["model"] + " compatible=" + str(st["compatible"]))
    except PenFastError as e:
        log("  device: (not connected on this PC) " + str(e))
    log("SELFTEST " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1
