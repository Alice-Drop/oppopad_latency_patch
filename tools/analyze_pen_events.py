#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
分析 Android `getevent -lt` 抓到的 OPPO Pencil 3 事件流。

设计目标：不依赖物理测量设备，仅凭内核 evdev 事件时间戳与状态机，
把用户描述的“飘 / 连笔 / 吞笔画”转成可复现、可对比的量化指标。

用法:
    python3 tools/analyze_pen_events.py work/live_event4.txt work/live_event7.txt
    python3 tools/analyze_pen_events.py --json report.json ev4.log ev7.log

输入来自 /dev/input/event4 (touchpanel_pen) 与 /dev/input/event7 (OPPO Pencil 3)。
每帧以 SYN_REPORT 结束，时间戳单位为内核 monotonic seconds。
ABS_X 范围 0..26879 -> 1680px 逻辑宽度；ABS_Y 0..40319 -> 2520px 逻辑高度。
即两个轴都是 1 逻辑像素 = 16 个原始单位。
"""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

# 设备端 `getevent -lt` 实测格式（Android 16/17 toybox getevent，无冒号）：
#   [  125750.035483] EV_KEY       KEY_F21              DOWN
#   [  125750.035483] EV_KEY       KEY_F21              UP
#   [  125736.546370] EV_ABS       ABS_X                00000b09
#   [  125736.546370] EV_SYN       SYN_REPORT           00000000
# 也兼容带冒号、值为十六进制/十进制的其他 getevent 输出。
LINE_RE = re.compile(
    r"^\[\s*(\d+\.\d+)\]\s+(EV_[A-Z]+)\s+([A-Z0-9_]+)\s*:?\s*(\S+)\s*$"
)
KEYWORD_VALUES = {"DOWN": 1, "UP": 0, "REPEAT": 2}

UNITS_PER_PX = 16.0
PRESS_MIN = 0
PRESS_MAX = 16383


@dataclass
class Frame:
    t: float
    state: Dict[str, int] = field(default_factory=dict)

    @property
    def btn(self) -> int:
        return self.state.get("BTN_TOUCH", 0)

    @property
    def press(self) -> int:
        return self.state.get("ABS_PRESSURE", 0)

    @property
    def tool(self) -> int:
        # getevent -l 会把 BTN_TOOL_PEN 显示成 BTN_DIGI
        return self.state.get("BTN_DIGI", self.state.get("BTN_TOOL_PEN", 0))

    @property
    def x(self) -> Optional[int]:
        return self.state.get("ABS_X")

    @property
    def y(self) -> Optional[int]:
        return self.state.get("ABS_Y")

    @property
    def tilt_x(self) -> int:
        return self.state.get("ABS_TILT_X", 0)

    @property
    def tilt_y(self) -> int:
        return self.state.get("ABS_TILT_Y", 0)

    @property
    def distance(self) -> int:
        return self.state.get("ABS_DISTANCE", 0)


def pct(values: List[float], p: float) -> Optional[float]:
    if not values:
        return None
    s = sorted(values)
    k = max(0, min(len(s) - 1, int(round((len(s) - 1) * p))))
    return s[k]


def dist_px(a: Frame, b: Frame) -> float:
    if None in (a.x, a.y, b.x, b.y):
        return 0.0
    dx = (b.x - a.x) / UNITS_PER_PX
    dy = (b.y - a.y) / UNITS_PER_PX
    return math.hypot(dx, dy)


def parse_file(path: Path):
    frames: List[Frame] = []
    key_events: List[dict] = []
    state: Dict[str, int] = {}
    pending_t: Optional[float] = None
    syn_count = 0
    bad_lines = 0
    for raw in path.read_text(errors="replace").splitlines():
        m = LINE_RE.search(raw.strip())
        if not m:
            # getevent 在 PTY 下会输出 CR 与 ANSI 控制序列，不匹配的行忽略
            if raw.startswith("[") and "EV_" in raw:
                bad_lines += 1
            continue
        t = float(m.group(1))
        etype, code, rawval = m.group(2), m.group(3), m.group(4)
        if rawval in KEYWORD_VALUES:
            val = KEYWORD_VALUES[rawval]
        else:
            try:
                val = int(rawval, 16)
            except ValueError:
                continue
        if pending_t is None:
            pending_t = t
        state[code] = val
        if etype == "EV_SYN" and code == "SYN_REPORT":
            frames.append(Frame(t, dict(state)))
            syn_count += 1
        if etype == "EV_KEY" and code in ("KEY_F21", "BTN_STYLUS", "BTN_STYLUS2"):
            key_events.append({"t": t, "code": code, "value": val})
    return frames, key_events, bad_lines


def analyze_pen(frames: List[Frame]) -> dict:
    out: dict = {}
    if not frames:
        return out
    n = len(frames)
    out["frames"] = n
    out["duration_s"] = round(frames[-1].t - frames[0].t, 3)

    active = [f for f in frames if f.btn == 1]
    out["active_frames"] = len(active)

    # ---- 帧间隔 / 实际报告率 -------------------------------------------------
    active_dt = []
    for a, b in zip(frames, frames[1:]):
        if a.btn == 1 and b.btn == 1:
            dt = (b.t - a.t) * 1000.0
            if dt > 0:
                active_dt.append(dt)
    if active_dt:
        out["active_dt_ms"] = {
            "count": len(active_dt),
            "min": round(min(active_dt), 2),
            "p50": round(pct(active_dt, 0.50), 2),
            "p95": round(pct(active_dt, 0.95), 2),
            "p99": round(pct(active_dt, 0.99), 2),
            "max": round(max(active_dt), 2),
        }
        p50 = pct(active_dt, 0.50)
        out["effective_report_hz_p50"] = round(1000.0 / p50, 1) if p50 else 0
        out["gaps_gt_50ms"] = sum(1 for d in active_dt if d > 50)
        out["gaps_gt_100ms"] = sum(1 for d in active_dt if d > 100)

    # ---- 压感 / BTN_TOUCH 状态机 --------------------------------------------
    downs, ups = [], []
    for i in range(n):
        prev_btn = frames[i - 1].btn if i > 0 else 0
        if frames[i].btn == 1 and prev_btn == 0:
            downs.append(i)
        if frames[i].btn == 0 and prev_btn == 1:
            ups.append(i)
    out["touch_downs"] = len(downs)
    out["touch_ups"] = len(ups)

    btn1_press0 = [i for i, f in enumerate(frames) if f.btn == 1 and f.press == 0]
    btn0_pressPos = [i for i, f in enumerate(frames) if f.btn == 0 and f.press > 0]
    out["btn1_press0_frames"] = len(btn1_press0)
    out["btn0_press_positive_frames"] = len(btn0_pressPos)
    out["btn1_press0_ms"] = round(
        sum(
            (frames[min(i + 1, n - 1)].t - frames[i].t) * 1000.0
            for i in btn1_press0
        ),
        1,
    )

    # 帧间隔内的压力突然归零（前后都有压力、且当前仍处于触控）：典型“压力掉坑”
    dropouts = []
    for i in range(1, n - 1):
        a, b, c = frames[i - 1], frames[i], frames[i + 1]
        if a.press > 0 and b.press == 0 and c.press > 0 and b.btn == 1:
            dropouts.append(i)
    out["pressure_single_frame_dropouts"] = len(dropouts)
    out["pressure_dropout_times_s"] = [
        round(frames[i].t - frames[0].t, 3) for i in dropouts[:30]
    ]

    # 压感掉坑时的位移：判断是笔正常抬起还是书写中被切断
    dropout_motion = []
    for i in dropouts:
        a, c = frames[max(0, i - 3)], frames[min(n - 1, i + 3)]
        dropout_motion.append(round(dist_px(a, c), 2))
    out["pressure_dropout_motion_px"] = dropout_motion[:30]

    # 抬笔瞬间压力残留：抬起帧中压力仍 > 0
    up_residual = [frames[i].press for i in ups if frames[i].press > 0]
    if ups:
        out["up_frames_with_positive_pressure"] = len(up_residual)
        out["up_residual_pressure_values"] = up_residual[:30]
    down_pressure = [frames[i].press for i in downs]
    if down_pressure:
        out["down_first_pressure_values"] = down_pressure[:30]

    # ---- 笔画分段统计 ---------------------------------------------------------
    # 把 btn==1 的连续区间定义为一笔（只看 BTN_TOUCH，正对应应用收到 DOWN..UP）
    strokes = []
    i = 0
    while i < n:
        if frames[i].btn != 1:
            i += 1
            continue
        j = i
        while j + 1 < n and frames[j + 1].btn == 1:
            j += 1
        length_px = sum(dist_px(frames[k], frames[k + 1]) for k in range(i, j))
        strokes.append(
            {
                "start_idx": i,
                "end_idx": j,
                "t_down": round(frames[i].t - frames[0].t, 3),
                "duration_ms": round((frames[j].t - frames[i].t) * 1000.0, 1),
                "frames": j - i + 1,
                "length_px": round(length_px, 2),
                "max_pressure": max((frames[k].press for k in range(i, j + 1)), default=0),
            }
        )
        i = j + 1
    out["strokes"] = len(strokes)
    if strokes:
        out["stroke_duration_ms_p50"] = round(
            pct([s["duration_ms"] for s in strokes], 0.5), 1
        )
        out["very_short_strokes_lt35ms"] = sum(
            1 for s in strokes if s["duration_ms"] < 35
        )
        out["short_but_moving_strokes"] = [
            s
            for s in strokes
            if s["duration_ms"] < 35 and s["length_px"] > 2.0
        ][:20]
        # 正常抬笔后再落笔的时间间隔，可暴露漏掉 UP 后又被合并的段
        gaps = []
        for a, b in zip(strokes, strokes[1:]):
            gaps.append(round(b["t_down"] - (a["t_down"] + a["duration_ms"] / 1000.0), 3))
        out["inter_stroke_gaps_s"] = gaps[:30]

    # ---- 坐标抖动 / 静止漂移代理 ---------------------------------------------
    jitter_x, jitter_y = [], []
    for a, b in zip(frames, frames[1:]):
        if a.btn == 1 and b.btn == 1 and None not in (a.x, a.y, b.x, b.y):
            dx = abs(b.x - a.x) / UNITS_PER_PX
            dy = abs(b.y - a.y) / UNITS_PER_PX
            # 只统计“基本没动”的帧对，衡量静止时的抖动幅度
            if dx <= 1.0 and dy <= 1.0:
                jitter_x.append(dx)
                jitter_y.append(dy)
    if jitter_x:
        out["near_static_frame_pairs"] = len(jitter_x)
        out["near_static_dx_px_p50"] = round(pct(jitter_x, 0.50), 3)
        out["near_static_dx_px_p95"] = round(pct(jitter_x, 0.95), 3)
        out["near_static_dy_px_p50"] = round(pct(jitter_y, 0.50), 3)
        out["near_static_dy_px_p95"] = round(pct(jitter_y, 0.95), 3)

    # 在定义的窗口内找静止段：连续 >= 100ms 位移 < 0.6px 后突然跳跃 > 4px，
    # 但 BTN_TOUCH 始终为 1 —— 疑似“抬笔未被识别，两个笔画连起来”。
    suspect_connects = []
    i = 0
    while i < n:
        if frames[i].btn != 1:
            i += 1
            continue
        j = i
        while j + 1 < n and frames[j + 1].btn == 1:
            j += 1
        # 在该笔画内部扫描：长时间几乎静止 -> 突然跳变
        k = i
        while k <= j:
            # 找静止窗口
            m = k
            while m + 1 <= j and dist_px(frames[m], frames[m + 1]) < 0.6:
                m += 1
            stationary_ms = (frames[m].t - frames[k].t) * 1000.0
            if stationary_ms >= 100 and m + 1 <= j:
                jump = dist_px(frames[m], frames[m + 1])
                if jump > 4.0:
                    suspect_connects.append(
                        {
                            "t_s": round(frames[m].t - frames[0].t, 3),
                            "stationary_ms": round(stationary_ms, 1),
                            "jump_px": round(jump, 1),
                        }
                    )
                    k = m + 1
                    continue
            k = max(k + 1, m if m > k else k + 1)
        i = j + 1
    out["suspect_auto_connect_events"] = suspect_connects[:30]
    out["suspect_auto_connect_count"] = len(suspect_connects)

    # 移动时相邻帧的坐标跳变尖峰（> 8px 且压力不变）——滤除/预测造成的过冲或毛刺
    spikes = 0
    for a, b in zip(frames, frames[1:]):
        if a.btn == 1 and b.btn == 1 and None not in (a.x, a.y, b.x, b.y):
            if dist_px(a, b) > 8.0:
                spikes += 1
    out["frame_displacement_gt8px_count"] = spikes
    out["max_frame_displacement_px"] = round(
        max(
            (
                dist_px(a, b)
                for a, b in zip(frames, frames[1:])
                if a.btn == 1 and b.btn == 1
            ),
            default=0.0,
        ),
        2,
    )

    # 悬停帧（BTN_TOOL_PEN=1, BTN_TOUCH=0）与距离轴
    hover = [f for f in frames if f.tool == 1 and f.btn == 0]
    out["hover_frames"] = len(hover)
    out["distance_values"] = sorted(set(f.distance for f in frames))

    return out


def analyze_keys(keys: List[dict], frames: List[Frame]) -> dict:
    if not keys:
        return {}
    events = []
    down_t = None
    for k in keys:
        if k["value"] == 1:
            down_t = k["t"]
            events.append({"type": "down", "t_rel_s": round(k["t"] - frames[0].t, 3) if frames else k["t"]})
        elif k["value"] == 0 and down_t is not None:
            events.append(
                {
                    "type": "up",
                    "t_rel_s": round(k["t"] - frames[0].t, 3) if frames else k["t"],
                    "hold_ms": round((k["t"] - down_t) * 1000.0, 1),
                }
            )
            down_t = None
    return {
        "key_events": len(events),
        "keys": events[:100],
        "key_codes": sorted(set(k["code"] for k in keys)),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()
    report: dict = {"files": {}}
    for p in args.files:
        frames, keys, bad = parse_file(p)
        info: dict = {"parsed_frames": len(frames), "bad_ev_lines": bad}
        has_pen = any("ABS_PRESSURE" in f.state or "ABS_X" in f.state for f in frames)
        has_btn = any("BTN_TOUCH" in f.state for f in frames)
        if has_pen and has_btn:
            info.update(analyze_pen(frames))
        if keys:
            info.update(analyze_keys(keys, frames))
        report["files"][str(p)] = info
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.json:
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
