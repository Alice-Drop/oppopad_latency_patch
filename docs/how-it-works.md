# 原理与设计

## 1. 两条互相独立的链路

OPPO Pad Mini（OPD2515）+ OPPO Pencil 3 上，笔尖书写和笔身按键走的是两条完全不同的链路：

| | 笔尖（位置/压力/倾斜） | 笔身按键（切橡皮等） |
|---|---|---|
| 硬件入口 | Goodix GT9966 触控 IC | 笔的蓝牙 HID 报告（BLE UHID 设备 `OPPO Pencil 3`） |
| 内核/节点 | HBP SPI 中断 → `oplus_hbp_core` → 用户态 HAL/笔迹算法 → `/dev/input/event4`（`touchpanel_pen`） | `/dev/input/event7`，只上报 `KEY_F21`（scan code 191） |
| 后续 | InputReader → 应用 → 渲染 | InputReader/Dispatcher → 前台应用；`com.oplus.exsystemservice` 的 `EventManager` 旁听按键并在判定单击后发广播 |

书写侧与按键侧可以分开优化，互不影响。

## 2. 书写侧：调试日志与休眠开关

- `oplus_bsp_tp_hbp_goodix_gt99x6` / `oplus_hbp_core` 在 `/sys/devices/platform/soc/soc:hbp@N/debug_level` 为 `4`（info）时，会在中断线程里对每一帧笔数据调用 `_printk`。笔以约 360 Hz 上报，相当于每 2.7 ms 输出一条内核日志；日志本身及其唤醒、格式化、ringbuffer 写入都是实打实的延迟与抖动来源。
- 把它改成 `1`（fatal）即可。不同 SoC 的节点路径可能不同，`root-module/service.sh` 用 `soc:hbp@*/`、`*hbp*/` 多路径匹配，找不到就跳过。
- `persist.bluetooth.stylus_sleep_state_enabled` 默认 `true`，与蓝牙笔的休眠省电行为有关；改为 `false` 后静置后再写的首笔表现更稳定（主观与抓取都改善）。
- 两项都只写运行时节点/属性，不改任何分区或系统库；`tools/pen_tune.sh off` 可还原。

## 3. 按键侧：系统为什么慢 430 ms

### 3.1 `EventManager` 的单击判定（反编译 `OplusExSystemService.apk`，`e8.a`）

`com.oplus.exsystemservice` 通过 `OplusKeyEventManager.OnKeyEventObserver` 监听按键（`onKeyEvent(KeyEvent)`，只看 `getScanCode()`）：

```
scanCode == 191 (KEY_F21):
  ACTION_DOWN:
      mLastDownTime = now
      if 没有待判定的单击: sendEmptyMessageDelayed(3, 500)   // 500ms 后算长按
      else:                 removeMessages(1/3); 触发双击
  ACTION_UP:
      duration = now - mLastDownTime
      if !wasLongPress:
          removeMessages(3)
          if duration < 500:
              sendEmptyMessageDelayed(1, 200)                 // ★ 等 200ms 判双击
      else:
          长按结束
Handler.handleMessage(1):
      i12 = Settings.Global.getInt("ipe_pencil_single_click", default)
      if i12 == 0: log "singleClick close"; return          // ★ 我们用这一条关掉旧路径
      Intent("com.oplus.ipemanager.action.PENCIL_SINGLE_CLICK")
          .putExtra("action", i12).putExtra("trigger_type", "0")
      sendBroadcast(intent, "com.oplus.ipemanager.permission.receiver.DOUBLE_CLICK")
```

实测 29 次按键的分解（`docs/measurements.md`）：系统收到 `KEY_F21` 按下就已比 evdev 晚 22–89 ms（InputReader/Dispatcher 调度 + 回调），抬起后还要等 200 ms 判双击，再加上主线程 Handler 的延迟，**evdev 按下 → 广播中位 434.6 ms**。而广播发出后 `BroadcastQueue` 1 ms 就派发到应用，应用空闲时 0–3 ms 就切完工具。

所以优化只需做一件事：**在按下瞬间发出同一条广播**，并把 `ipe_pencil_single_click` 置 0，让 200 ms 后的原 Handler 走 `singleClick close` 空返回。

### 3.2 广播契约（与系统原实现保持一致）

```
action  : com.oplus.ipemanager.action.PENCIL_SINGLE_CLICK
extras  : action       = 当前单击动作编号（默认 1 = 切换笔/橡皮）
          trigger_type = "0"（字符串；系统原实现如此。接收方用 getIntExtra 读取会打印一次
                          Bundle 类型警告并回退默认 0，属正常现象）
receiverPermission : com.oplus.ipemanager.permission.receiver.DOUBLE_CLICK
```

实测任何 uid 都可以发送该广播（接收方需要持有上面的权限，OPPO 笔记等系统应用已持有），发送方不需要该权限。

## 4. 方式 A：penfast 守护进程（root）

`root-module/src/com/penfast/PenFast.java`，由 `app_process` 以 root 运行（`--nice-name=penfast`，oom_score_adj −1000，nice −20）：

1. **找设备**：遍历 `/sys/class/input/event*/device/name`，匹配名称含 `pencil` / `stylus` / `stylo` 或为 `OPPO Pen` 的设备（排除 `touchpanel*`）。设备掉线会重新扫描。
2. **读事件**：直接 `read()` 该字符设备，按 24 字节的 `struct input_event`（arm64：`long tv_sec; long tv_usec; u16 type; u16 code; s32 value;` 小端）解析。
3. **判定**：`type == EV_KEY(1) && code == KEY_F21(191) && value == 1`（**按下**，不等抬起）。30 ms 去抖。
4. **发广播**：`sendBroadcast(intent, RECEIVER_PERMISSION)`，action 与 extras 同 3.2。
5. **关闭旧路径**：`Settings.Global.putInt("ipe_pencil_single_click", 0)`（`service.sh` 在确认进程存活后执行，原值备份到模块目录 `.orig_single_click`）。
6. **开机与自愈**：`service.sh` 等 `sys.boot_completed=1` 后调用 `penfast_run.sh start`；`penfast_run.sh` 用 `setsid` 起一个监督 shell，penfast 退出 1 秒后自动重启；`stop` 时清理监督进程和所有 penfast 实例（用 `pidof penfast`，因为 ART 会把 `/proc/pid/comm` 改成 `main`）。

**为什么在“按下”而不是“抬起”触发？**
用户需要的是“按下按键 → 立刻能擦”。如果在抬起时才触发，按压持续时间（实测 93–157 ms）会直接加回延迟，按下后马上落笔仍可能来不及。代价是：用户若按住不放，也会在按下瞬间切换一次。对 Pencil 3，本机长按/双击本来就是空动作（`ipe_pencil_long_click=0`、`ipe_pencil_double_click=4`），因此没有冲突。如果将来要恢复“长按不触发”，可在 daemon 里加 500 ms 定时器做回退。

**为什么要置 `ipe_pencil_single_click=0`？**
不关的话，按下瞬间我们切一次（笔→橡皮），约 430 ms 后系统的 Handler 又切一次（橡皮→笔）。置 0 后系统那条路径只打一行 `singleClick close` 日志就返回，不再发广播。系统设置界面里“单击动作”会显示关闭，这是预期现象；需要恢复时 `tools/pen_fastbutton.sh off` 或 `settings put global ipe_pencil_single_click 1`。

## 5. 方式 B：无障碍服务（免 root，零权限）

`no-root-app/src/com/penfast/noroot/PenKeyService.java`（v1.1 起不申请任何权限、不写系统设置；v1.2 起支持纯平板操作）：

- 声明 `android:canRequestFilterKeyEvents="true"` 与 `flagRequestFilterKeyEvents`，系统把硬件按键送到 `AccessibilityService.onKeyEvent(KeyEvent)`（位于系统输入分发链路，实测 evdev 时间戳到回调约 1–3 ms）。
- 只处理 `scanCode == 191 && ACTION_DOWN`，发送与 3.2 完全相同的广播；返回 `false`（不消费按键，让它继续按系统流程分发）。
- 通过 `ContentObserver` 跟踪两个 `Settings.Global` 值：
  - `ipe_pencil_single_click`：只有等于 `0` 时才工作（避免与系统旧广播双切）；
  - `penfast_action`：单击动作编号（默认 1）。
- 两个设置有两种写入方式，都不需要 root、也不需要 `pm grant WRITE_SECURE_SETTINGS`：
  1. **纯平板操作（免电脑/免 adb）**：用户在系统手写笔设置页（IPeManager 的 `PencilSettingActivity`，可由 `com.android.settings.MANUFACTURER_APPLICATION_SETTING` + `setPackage("com.oplus.ipemanager")` 打开）把「单击按键」改为「关闭」，系统自己会把 `ipe_pencil_single_click` 写成 `0`。`MainActivity` 的第 1 步按钮就是跳转到这里。动作编号用应用内默认值 1。
  2. **电脑一键**：电脑端工具或 `tools/noroot_adb.sh on` 用 `adb shell settings put global penfast_action 1` + `ipe_pencil_single_click 0` 写入（`adb shell` 自带写 Settings 的能力；实测 ColorOS 17 上普通 shell 执行 `pm grant` 会被 `GRANT_RUNTIME_PERMISSIONS` 拒绝，而 `settings put` 正常）。
- 应用不写设置，因此关闭无障碍后不会自动恢复 `ipe_pencil_single_click`；纯平板方式把系统「单击按键」改回原选项即可，电脑方式用工具「恢复原状」或 `settings put global ipe_pencil_single_click 1`。
- `MainActivity` 是纯代码构建的引导/状态页：两步按钮（① 跳转系统手写笔设置，② 跳转无障碍设置）＋状态显示（单击按键是否已关闭、无障碍是否已开启）。

**免 root 的边界**：读不到 sysfs/属性，所以书写侧的 `debug_level` 与 `stylus_sleep_state_enabled` 改不了；它只解决按键切换延迟。

## 6. 兼容性设计

- penfast 不 hook 系统 Java 类、不依赖类名/方法签名，只依赖三个可观测事实：
  1. 笔设备是带 `KEY_F21` 的 evdev 设备（名称匹配 pencil/stylus/stylo）；
  2. 系统用 `Settings.Global` 的 `ipe_pencil_single_click` 控制单击广播是否启用；
  3. 应用监听 `com.oplus.ipemanager.action.PENCIL_SINGLE_CLICK`。
- 若其它 ColorOS/OxygenOS 机型改动了 action 名或设置名，改 `PenFast.java` 顶部常量重新 `root-module/build.sh` 即可；`docs/compatibility.md` 给出了验证与适配步骤。
- 无障碍版同理，只有 `SCANCODE_KEY_F21`、`ACTION`、`SETTING` 三个常量需要按机型核对。

## 7. 书写锁点补丁（PenPatch，v1.3）

- 链路：Goodix GT9966 → HBP → HAL `AppStylusProc` → `AppStylusCoorAngleProcPkg` → `AppStylusCoorOpt`（坐标优化/滤波/死区）→ `AppStylusCoorTrans`/后处理 → `/dev/input/event4` → 应用。
- `AppStylusCoorOpt` 末尾（0xbf608 一带）的死区逻辑：
  `|C-P| ≤ w25 → 输出 P`；否则 `输出 = P + (C-P)(|C-P|-w25)/|C-P|`。
- `w25`：基础 60（代码常量）＋ `gstStylusFilterCfg` 字段（`cfg[4]`/`[5]`/`[8]`/`[9..10]`/`[11..12]`，默认 50/80/32/50/100）＋ 落笔前 32 帧的“首点加成”（`cfg[11..12]`=100，受 `guwStylusFirstTipIncDisEn` 控制）＋ `guwStylusFirstFilter` 下限；另有自适应状态 `gstStylusCoordGbl+0x16f/0x171`（实测可降到约 15）。
- PenPatch（`root-module/src/com/penfast/PenPatch.java`，由 `penpatch_run.sh` 守护）：
  1. 清 `gstStylusFilterCfg` 死区字段、`guwStylusFirstFilter`、`gubJitterMode`；
  2. 改 `0xbf60c: b.le 0xbf680 → nop`（永不进入保持分支）与 `0xbf630: sub w14,w0,w25,uxh → add w14,w0,#0`（回拉系数变 1）。
  3. 写前校验原字节（`cfg` 原 16 字节、两条指令原码），不符则跳过；HAL 重启由守护自动重打。
- 相关但**不是**根因：`sys_touch_scene_config.xml` 的 `pen_sensitive_level`（OPPO 对笔记/绘图 App 设 3，默认 255；经 HAL `setTouchSceneHandle` → `libafe` 发触控固件命令 0x56；注意 255 在 HAL 里不会下发，需 254 之类非 255 值）。实测 3→254 锁点帧数不变。
