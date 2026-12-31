# 实测数据与方法

环境：OPPO Pad Mini（OPD2515），ColorOS 17.0.0.103 / Android 17（SDK 37），内核 6.12.69，OPPO Pencil 3。
数据采集：`tools/pen_capture.sh <秒>` 同时记录 `/dev/input/event4`（笔尖）、`/dev/input/event7`（笔键）与 logcat（HAL、IPeManager、EventManager、input），再由 `tools/analyze_pen_events.py` 量化。

## 1. 书写链路（第 1 阶段优化后，两次真实抓取）

> 抓取目录（原研究工程）：`captures/session_20261231_005528`（53.8 s 纯书写）、`captures/session_20261231_005656`（107.3 s 书写 + 29 次按键）。
> 设备端 `getevent -lt` 的格式为 `[  125736.546370] EV_ABS       ABS_X                00000b09`（无冒号）、按键值为 `DOWN/UP`、笔工具名显示为 `BTN_DIGI`，解析器已按此适配。

| 指标 | session_005528 | session_005656 |
|---|---|---|
| 总帧数 / 落笔中帧数 | 12892 / 8759 | 16266 / 9239 |
| 有效报告率（帧间隔 p50） | 359.8 Hz（2.78 ms） | 360.5 Hz（2.77 ms） |
| 帧间隔 p95 / p99 / max | 3.38 / 3.85 / 28.59 ms | 3.34 / 4.40 / 20.95 ms |
| 落笔 / 抬笔 / 笔画 | 63 / 62 / 63（末笔被录制截止） | 96 / 96 / 96 |
| `BTN_TOUCH=1` 且压力=0 的帧 | 0 | 0 |
| 单帧压力归零（两侧均有压力） | 0 | 0 |
| 抬笔帧压力残留 | 0 | 0 |
| 疑似“抬笔未识别连线” | 0 | 0 |
| 相邻帧位移 >8 px | 0（最大 4.58 px） | 0（最大 5.89 px） |
| 静止抖动 p95（dx / dy） | 0.81 / 0.75 px | 0.69 / 0.94 px |
| `KEY_F21` 按键事件 | 0 | 58（29 次按下，按压 93–157 ms） |

结论：书写链路的压力/接触异常指标全部为 0，采样稳定在 360 Hz。书写侧剩余延迟由 GT9966 的笔扫描周期（约 2.7 ms）、笔迹算法与 120 Hz 屏幕（8.3 ms/帧）决定，属于硬件/固件下限，未再改动 HAL 与算法参数。

## 2. 按键链路：系统原路径（29 次按键）

### 时钟对齐

- `getevent` 时间戳与 `MotionEvent.eventTime` 同为 `CLOCK_MONOTONIC`：某次 MotionEvent `eventTime=125738347`（µs）对应 logcat `00:57:05.184`，得到偏移。
- 用 HAL 的 `[reportPen] First pressure value received` 日志与 event4 对应落笔帧交叉验证：HAL 日志 `00:57:29.882`，event4 落笔帧（x=8440, y=20651, pressure=10）时间戳换算后为 `00:57:29.8835`，误差约 1.5 ms。

### 分解（单位 ms）

| 阶段 | 中位 | 最小 | 最大 |
|---|---|---|---|
| evdev `KEY_F21` 按下 → `EventManager.onKeyEvent` 日志 | 73.1 | 22.5 | 89.4 |
| evdev 抬起 → `EventManager.onKeyEvent` 日志 | 42.2 | −16.8* | 62.5 |
| 按住时长（DOWN→UP） | 104.1 | 93.0 | 157.1 |
| evdev 抬起 → `singleClick` 广播发出 | 321.7 | 278.3 | 348.4 |
| **evdev 按下 → `singleClick` 广播发出** | **434.6** | **375.9** | **472.1** |

\* 负值是 1–2 ms 级时间戳取整/日志写入抖动，可视为 0。

结构原因：广播在抬起后 `sendEmptyMessageDelayed(1, 200ms)` 才执行（200 ms 硬等待），其余约 80 ms 为输入分发回调延迟 + 主线程 Handler 调度；按下后的 73 ms 与“抬起后的 42 ms”同源于输入分发链路。

广播派发：`dumpsys activity broadcasts history` 显示 `PENCIL_SINGLE_CLICK` 的 `enqueueClockTime` 到 `DELIVERED` 为 +0～1 ms。

## 3. PenFast root 路径（v1.1/v1.2）

### 3.1 真实笔按键（用户物理按键 8 次，logcat 对应 `penfast.log`）

`/data/local/tmp/penfast.log` 记录“内核给该事件打时间戳 → 进程读到（wake_delay_us）→ `sendBroadcast` 返回（send_us）”（时间戳为 `CLOCK_MONOTONIC`，与 `System.nanoTime()` 同域）：

| # | wake_delay | send |
|---|---|---|
| 1（冷启动首按） | 11.2 ms | 11.5 ms |
| 2 | 1.9 ms | 2.3 ms |
| 3 | 3.1 ms | 2.0 ms |
| 4 | 4.8 ms | 4.3 ms |
| 5 | 1.8 ms | 2.1 ms |
| 6 | 4.5 ms | 5.2 ms |
| 7 | 1.6 ms | 1.9 ms |
| 8 | 1.3 ms | 1.5 ms |

稳定态 wake 中位约 2.5 ms、send 中位约 2.2 ms。

### 3.2 受控注入验证（`sendevent /dev/input/event7 1 191 1/0`）

向真实笔设备节点注入按下/抬起，完整经过 kernel evdev → penfast → 广播 → 应用：

- 注入 1：`wake_delay_us=3443 send_us=3148`，0.6 s 后截图工具栏由笔切为橡皮；
- 注入 2：`wake_delay_us=1076 send_us=1226`，截图恢复原工具（MD5 与注入前一致）；
- 同步 logcat：`EventManager: KEY_F21 First UP, waiting double click` → 约 200 ms 后 `EventManager: singleClick close`，**没有** `singleClick: keycode_F21` 广播（确认没有双切）；
- 应用（`com.onyx.galaxy.note`）侧：`Bundle: Key trigger_type expected Integer but value was a java.lang.String`（原系统同样传 String，属应用自身的兼容告警）后立刻 `ChangeShapeTypeEvent`，说明广播当毫秒被接收并执行切换。

### 3.3 端到端延迟估算

| 段 | 耗时 |
|---|---|
| evdev 时间戳 → penfast 发广播 | 1–5 ms（稳定态） |
| 广播 → 应用处理 | 0–3 ms（应用主线程空闲）；主线程忙时会被排队（实测曾见 1 次约 420 ms） |
| 应用内部状态切换 + 渲染 | 一帧 120 Hz ≈ 8.3 ms 量级 |
| **合计（典型）** | **约 5–15 ms**（原系统路径 ≥ 435 ms + 应用 + 渲染） |

残余延迟（本仓库未测量、也无法在主机侧消除）：手指按下 → 笔固件扫描/消抖 → BLE HID 上报到主机 evdev 的时间。`com.oplus.ipemanager` 对 Ivy 系列（OPPO Pencil 3）的日志显示 `updateLeParamsInUse return.no need set`（未请求 7.5 ms 连接间隔），没有 HCI snoop 日志可验证实际连接间隔，因此未尝试强行修改 BLE 参数。

## 4. 免 root 无障碍路径（APK v1.1/v1.2，零权限）

- 电脑端工具或 `tools/noroot_adb.sh on` 执行（全部只是 `adb shell`，无需 `su`、无需 `pm grant`）：
  ```
  settings put global penfast_action 1
  settings put global ipe_pencil_single_click 0
  settings put secure enabled_accessibility_services com.penfast.noroot/com.penfast.noroot.PenKeyService
  settings put secure accessibility_enabled 1
  ```
  （注意：`enabled_accessibility_services` 与 `accessibility_enabled` 分两条写、中间等约 0.4 s，否则偶发不生效。）
- 工具会把 `ipe_pencil_single_click` 置 0 并等待 `dumpsys accessibility` 的 Bound services 出现 PenFast 后报告成功。
- `sendevent /dev/input/event7 1 191 1/0` 注入一次按键的 logcat：

```
12-31 02:25:37.713  4252 22885 I EventManager: scanCode 191 action = 0
12-31 02:25:37.715 32203 32203 I PenFast : F21 down -> broadcast action=1 send_ms=1 evt_age_ms=3
12-31 02:25:37.737  4252 22885 I EventManager: KEY_PENCIL_LONG_CLICK settingValue 0
...
12-31 02:25:38.137  4252  4252 D EventManager: singleClick close
```

  `evt_age_ms=3`：`AccessibilityService.onKeyEvent` 在按键事件时间戳后 3 ms 被调用；`send_ms=1`：1 ms 内完成 `sendBroadcast` 调用。截图确认工具栏切到橡皮；第二次注入后恢复。
- v1.1（去掉 `WRITE_SECURE_SETTINGS` 依赖，改由 adb 写设置 + 应用用 ContentObserver 读取）复测：`PenFast : F21 down -> broadcast action=1 send_ms=1 evt_age_ms=3`（及 `evt_age_ms=1`），EventManager 只打 `singleClick close`。
- v1.2 纯平板方式验证：`am start -n com.penfast.noroot/.MainActivity` 状态页显示「第 1 步 ✓ / 第 2 步 ✗」；在应用内点第 1 步按钮，系统成功打开 `com.oplus.ipemanager/.btadsorb.setting.activity.PencilSettingActivity`（手写笔页「笔身操作 → 单击按键」当前显示「关闭」，即 `ipe_pencil_single_click=0`）；系统手写笔页源码资源 `array/single_click_list` 确认提供「关闭」选项。
- 结论：免 root 路径的主机侧延迟与 root 版同一量级（约 4 ms），远优于系统原路径的 430 ms；但改不了 sysfs/属性，书写侧优化仍需 root。纯平板方式无需任何电脑/adb/权限。

## 4.4 书写锁点（v1.3，2027-01-01）

方法：root 下内核 tracefs uprobe（按文件偏移打点）挂在 `libafepanel_gt9966.so`：
`AppStylusProc` 入口(0x122b1c)、`AppStylusCoorOpt` 返回后(0x1251c8)、`AppStylusCoorSrc` 调用后(0xb836c)、`guiTipCnt` 写入点(0xb8264)、死区判定点(0xbb608)；每帧读取输出坐标/压力/状态、原始坐标、阈值与中间量。
指标：每笔从落笔帧起，输出坐标第一次与首帧不同的帧数 k（锁点帧数；k=末帧即整笔被吞）；长笔画用互相关找输出相对原始坐标的最佳滞后。

| 阶段 | 笔数 | 锁点帧数中位 | p90 / max | 整笔被吞 | 最佳滞后中位 | 残差中位 |
|---|---|---|---|---|---|---|
| 原始固件（level=3） | 129 | 15（41.7 ms） | 22 / 37 | 9 | — | — |
| `pen_sensitive_level` 3→254 | 115 | 15（41.7 ms） | 21 / 34 | 2 | — | — |
| 原始，逐层打点 | 201 | 15 | 22 / 31 | 6 | 3 帧（众数 7） | 19.5 |
| 清 `gstStylusFilterCfg` 死区字段 | 173 | 3（8.3 ms） | 8 / 20 | 0 | 2 帧 | 9.0 |
| 再打两条码补丁（v1.3） | 222 | **1（2.8 ms）** | **3 / 8** | **0** | **1 帧（众数 0）** | **5.5** |

其他确认：
- 原始坐标与坐标源全程逐帧变化（0 笔被吞）→ 锁点在算法输出级；
- `pen_sensitive_level` 改 254 无效（见第 3 阶段说明）；
- HAL 重启后（新 pid、新基址）`penpatch_run.sh` 守护自动重打补丁成功（读取内存核对 cfg=`2c 01 20 0f 00 00 50 00 00 00 00 00 00 04 9c 00`，指令 `1f2003d5` / `0e000011`）。

## 5. 复现

```bash
tools/check_device.sh                 # 检查机型/笔/设置/运行状态
tools/pen_capture.sh 60               # 采集书写 + 按键（按提示操作）
tools/pen_fastbutton.sh on && tools/pen_fastbutton.sh status
# 观察真实按键：按几次笔键后
adb shell su -c 'tail -n 20 /data/local/tmp/penfast.log'
```
