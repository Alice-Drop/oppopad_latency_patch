#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PenFast 电脑端工具：图形界面（默认）或命令行。

命令行（可用于脚本/自动化测试）：
  python3 PenFast.py --status      查看设备与当前生效方案
  python3 PenFast.py --root        应用 Root 方案（满血，推荐）
  python3 PenFast.py --noroot      应用免 root 方案（仅按键）
  python3 PenFast.py --temp-root   临时 root：仅本次书写优化（配合免 root 方案）
  python3 PenFast.py --restore     恢复原状（并移除模块/卸载应用）
  python3 PenFast.py --restore-keep  恢复设置与进程，但保留模块文件和已装应用
"""
from __future__ import annotations

import argparse
import queue
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from penfast_core import Device, PenFastError, format_status, self_test  # noqa: E402


def run_cli(args) -> int:
    if getattr(args, "self_test", False):
        return self_test()
    try:
        dev = Device().connect()
    except PenFastError as e:
        print("[!]", e)
        return 1
    log = lambda s: print(s, flush=True)
    try:
        if args.status:
            print(format_status(dev.status()))
        elif args.root:
            dev.apply_root(log)
        elif args.noroot:
            dev.apply_noroot(log)
        elif args.temp_root:
            dev.apply_temp_root(log)
        elif args.restore or args.restore_keep:
            dev.restore(log, uninstall=not args.restore_keep)
        else:
            print(format_status(dev.status()))
        return 0
    except PenFastError as e:
        print("[!]", e)
        return 1


def run_gui():
    import tkinter as tk
    from tkinter import messagebox, scrolledtext, ttk

    BG = "#f5f7fb"
    CARD = "#ffffff"
    ACCENT = "#2854e8"
    GREEN = "#1b8f4d"

    root = tk.Tk()
    root.title("PenFast · OPPO/一加平板手写笔低延迟工具")
    root.geometry("880x680")
    root.minsize(780, 600)
    root.configure(bg=BG)

    state = {"dev": None, "busy": False}
    logq: "queue.Queue[str]" = queue.Queue()

    title = tk.Label(root, text="PenFast 手写笔低延迟 · 电脑端工具",
                     font=("PingFang SC", 20, "bold"), bg=BG, fg="#121826")
    title.pack(pady=(16, 2))
    sub = tk.Label(root, text="OPPO / 一加平板（ColorOS / OxygenOS）· 用户可自行选择 Root 方案或免 root 方案",
                   font=("PingFang SC", 11), bg=BG, fg="#5b6475")
    sub.pack(pady=(0, 10))

    # 状态卡片
    status_frame = tk.LabelFrame(root, text=" 设备与兼容性状态 ", font=("PingFang SC", 11, "bold"),
                                 bg=CARD, fg="#121826", bd=1, relief="solid")
    status_frame.pack(fill="x", padx=16, pady=(0, 10))
    status_var = tk.StringVar(value="正在检测设备…")
    status_lbl = tk.Label(status_frame, textvariable=status_var, justify="left", anchor="w",
                          font=("Menlo", 11), bg=CARD, fg="#1f2937")
    status_lbl.pack(fill="x", padx=10, pady=8)

    # 两个主按钮
    btns = tk.Frame(root, bg=BG)
    btns.pack(fill="x", padx=16, pady=(0, 6))
    btns.columnconfigure(0, weight=1)
    btns.columnconfigure(1, weight=1)

    def make_big(parent, col, heading, lines, subnote, color, command):
        f = tk.Frame(parent, bg=CARD, highlightbackground=color, highlightthickness=2)
        f.grid(row=0, column=col, sticky="nsew", padx=(0, 6) if col == 0 else (6, 0))
        tk.Label(f, text=heading, font=("PingFang SC", 16, "bold"), bg=CARD, fg=color).pack(pady=(14, 4))
        tk.Label(f, text=lines, font=("PingFang SC", 11), bg=CARD, fg="#374151", justify="left").pack(padx=12)
        tk.Label(f, text=subnote, font=("PingFang SC", 9), bg=CARD, fg="#6b7280", justify="left",
                 wraplength=380).pack(padx=12, pady=(4, 8))
        btn = tk.Button(f, text=heading, font=("PingFang SC", 14, "bold"), bg=color, fg="#ffffff",
                        activebackground=color, activeforeground="#ffffff", relief="flat",
                        cursor="hand2", command=command, padx=18, pady=9)
        btn.pack(pady=(2, 14))
        return btn

    def guarded(fn, name):
        def _do():
            if state["busy"]:
                return
            dev = state["dev"]
            if dev is None:
                messagebox.showwarning("未连接设备", "请先连接平板并开启 USB 调试，然后点「刷新状态」。")
                return
            state["busy"] = True
            set_buttons(False)
            log(f"\n===== {name} =====")

            def worker():
                try:
                    fn(dev)
                except PenFastError as e:
                    log("[!] " + str(e))
                except Exception as e:  # noqa
                    log("[!] 异常: %s" % e)
                finally:
                    def done():
                        state["busy"] = False
                        set_buttons(True)
                        refresh()
                    root.after(0, done)
            threading.Thread(target=worker, daemon=True).start()
        return _do

    def do_refresh():
        if state["busy"]:
            return
        state["busy"] = True
        set_buttons(False)
        def worker():
            try:
                dev = Device().connect()
                state["dev"] = dev
                st = dev.status()
                txt = format_status(st)
            except PenFastError as e:
                txt = "[!] " + str(e)
            def done():
                status_var.set(txt)
                state["busy"] = False
                set_buttons(True)
            root.after(0, done)
        threading.Thread(target=worker, daemon=True).start()

    b_root = make_big(
        btns, 0, "Root 方案（推荐）",
        "· 满血修复：修复书写（关闭 HBP 每帧调试日志\n  + 关闭蓝牙笔休眠省电）\n· 按键按下瞬间切换橡皮\n"
        "· 自动开机生效（KernelSU / Magisk / APatch）",
        "优点：效果最完整，安装一次后每次开机自动生效。\n缺点：需要已解锁 BL 并刷入持久 root。",
        ACCENT, None)
    b_noroot = make_big(
        btns, 1, "免 root 方案",
        "· 只修按键切换（约 435ms → 约 10ms）\n· 无障碍服务监听笔键，按下即发广播\n· 不需要刷机 / root",
        "优点：免 root，重启后仍有效。\n缺点：仅按键；需电脑执行一次 adb 授权（重装应用需重做）；不含书写侧优化。",
        GREEN, None)

    b_root.configure(command=guarded(lambda d: d.apply_root(log), "应用 Root 方案（满血）"))
    b_noroot.configure(command=guarded(lambda d: d.apply_noroot(log), "应用免 root 方案（仅按键）"))

    # 次级按钮行
    row2 = tk.Frame(root, bg=BG)
    row2.pack(fill="x", padx=16, pady=(2, 6))

    def small(text, cmd):
        b = tk.Button(row2, text=text, font=("PingFang SC", 10), bg="#e8ecf5", fg="#1f2937",
                      relief="flat", cursor="hand2", command=cmd, padx=10, pady=5)
        b.pack(side="left", padx=(0, 8))
        return b
    def on_restore_click():
        if state["busy"]:
            return
        if state["dev"] is None:
            messagebox.showwarning("未连接设备", "请先连接平板并点「刷新状态」。")
            return
        ok = messagebox.askyesno(
            "恢复原状",
            "将停止 penfast、关闭免 root 无障碍服务、恢复 ipe_pencil_single_click 为原值、\n"
            "移除 root 模块目录并卸载免 root 应用、debug_level 恢复为 4、休眠开关恢复为 true。\n\n"
            "确定恢复？")
        if ok:
            guarded(lambda d: d.restore(log, uninstall=True), "恢复原状")()

    small_buttons = [
        small("刷新状态", do_refresh),
        small("临时 root（仅本次书写优化）", guarded(lambda d: d.apply_temp_root(log), "临时 root（仅本次书写优化）")),
        small("恢复原状 / 卸载优化", on_restore_click),
    ]

    def set_buttons(enabled: bool):
        st = "normal" if enabled else "disabled"
        for b in [b_root, b_noroot] + small_buttons:
            try:
                b.configure(state=st)
            except Exception:
                pass

    # 说明
    note = tk.Label(
        root, bg=BG, fg="#4b5563", justify="left", font=("PingFang SC", 10),
        text="说明：Root 方案与免 root 方案不要同时开启（会切换两次），在两者间切换时本工具会自动关闭另一方案。\n"
             "「Root 方案」是一次安装、每次开机自动生效（KernelSU/Magisk 模块）；若只有临时 root，重启后书写优化会失效，"
             "建议用「免 root 方案 + 临时 root」组合：免 root 负责按键（跨重启），临时 root 负责本次开机的书写优化。")
    note.pack(fill="x", padx=20, pady=(2, 8))

    # 日志框
    logbox = scrolledtext.ScrolledText(root, height=12, font=("Menlo", 10), bg="#0f172a", fg="#d1e7ff",
                                       insertbackground="#d1e7ff", relief="flat")
    logbox.pack(fill="both", expand=True, padx=16, pady=(0, 12))

    def log(msg):
        logq.put(str(msg))

    def pump():
        try:
            while True:
                line = logq.get_nowait()
                logbox.insert("end", line + "\n")
                logbox.see("end")
        except queue.Empty:
            pass
        root.after(80, pump)
    pump()
    root.after(150, do_refresh)
    root.mainloop()


def main():
    ap = argparse.ArgumentParser(description="PenFast 电脑端工具（默认打开图形界面）")
    ap.add_argument("--status", action="store_true", help="打印设备与当前状态")
    ap.add_argument("--root", action="store_true", help="应用 Root 方案（满血，推荐）")
    ap.add_argument("--noroot", action="store_true", help="应用免 root 方案（仅按键）")
    ap.add_argument("--temp-root", dest="temp_root", action="store_true", help="临时 root：仅本次书写优化")
    ap.add_argument("--restore", action="store_true", help="恢复原状并移除模块/卸载应用")
    ap.add_argument("--restore-keep", dest="restore_keep", action="store_true", help="恢复原状但保留模块/应用")
    ap.add_argument("--self-test", dest="self_test", action="store_true", help="自检打包资源与内置 adb")
    args = ap.parse_args()
    if any([args.status, args.root, args.noroot, args.temp_root, args.restore, args.restore_keep, args.self_test]):
        sys.exit(run_cli(args))
    run_gui()


if __name__ == "__main__":
    main()
