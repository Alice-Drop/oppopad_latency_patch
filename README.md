# PenFast —— OPPO / 一加平板手写笔低延迟优化

适用于 ColorOS / OxygenOS 平板（OPPO Pad 系列、一加平板等）与 OPPO Pencil / 一加 Stylo 系列手写笔。
**已在 OPPO Pad Mini（OPD2515）＋ OPPO Pencil 3 ＋ ColorOS 17.0.0.103（Android 17 / SDK 37，内核 6.12.69）上实测验证。**

> **English summary** — Two hidden latency sources on OPPO/OnePlus tablets:
> (1) the Goodix HBP touch driver ships with `debug_level=4`, logging every pen frame via `printk`; setting it to `1` removes that overhead (root).
> (2) `OplusExSystemService`'s `EventManager` waits for the pen-button key-up **plus a 200 ms double-click window** before broadcasting `PENCIL_SINGLE_CLICK`. PenFast broadcasts on key-down instead.
> (3) **Writing itself** (root): the Goodix stylus algorithm in `libafepanel_gt9966.so` (`AppStylusCoorOpt`) applies a "first-point dead zone": after pen-down the output coordinate is frozen for a median of 15 frames (41.7 ms) while the pen is already moving, then only catches up partially — short strokes get swallowed. PenPatch clears the dead-zone config (`gstStylusFilterCfg`) and patches two instructions so the output follows the candidate coordinate 1:1 every frame: freeze drops to a median of 1 frame, zero swallowed strokes.
> Two selectable, coexisting modes: **Root mode** (KernelSU/Magisk module: writing-side fixes + key daemon, install once → auto-applies every boot) and **No-root mode** (zero-permission AccessibilityService APK, button fix only). The no-root APK works **entirely on the tablet** (set system "single click" to Off + enable the Accessibility service — no root, no PC, no adb), or can be applied in one click from a desktop GUI that ships as a **standalone single Windows .exe / macOS .app** (Python runtime + adb embedded — no Python or adb installation needed).

## 下载
平板有root的直接下载自己电脑对应的版本（[Windows](https://github.com/Alice-Drop/oppopad_latency_patch/releases/download/v1.3.0/PenFast-windows.exe)、[macOS](https://github.com/Alice-Drop/oppopad_latency_patch/releases/download/v1.3.0/PenFast-Desktop-macos.zip)、[Linux](https://github.com/Alice-Drop/oppopad_latency_patch/releases/download/v1.3.0/PenFast-Desktop-linux.tar.gz)），然后把平板连接到电脑上用电脑端工具修复即可。直接修复所有问题。

没有root的就下载[apk](https://github.com/Alice-Drop/oppopad_latency_patch/releases/download/v1.3.0/PenFast-noroot-v1.2.apk)，不过只能修复按键的延迟的46%。

---

## 1. 问题现象

在 OPPO Pad Mini + OPPO Pencil 3 上：

- **书写**：字会“飘”、自动连笔、部分笔画被吃掉，静置一会儿再写更明显；
- **按键**：按笔身按键切换橡皮延迟极高。按下按键后马上下笔去擦，笔记应用还来不及切换，结果没有变成橡皮，反而又添了几笔。

## 2. 优化思路与发现过程

### 第 1 阶段：系统“忘了关”的调试日志 —— 书写从不可用变为可用

逆向触控链路（Goodix GT9966 触控 IC → HBP SPI 中断 → `oplus_hbp_core` → 用户态 HAL/笔迹算法 → `/dev/input/event4`）时发现：

- HBP 驱动在 `debug_level=4`（info）下，**每一帧笔数据都走 `_printk`**；笔以约 360 Hz 上报，相当于每 2.7 ms 就往内核日志打一行，还有大量 `invalid frame_head` 日志。
- 这是 OPPO 默认开启、普通用户无从关闭的调试日志开销。把它降到 `1`（fatal）：

  ```sh
  echo 1 > /sys/devices/platform/soc/soc:hbp@0/debug_level
  ```

- 同时关闭 OPPO 蓝牙笔的休眠省电状态（原默认 `true`）：

  ```sh
  setprop persist.bluetooth.stylus_sleep_state_enabled false
  ```

**效果**：用户随后做的两次实测抓取（`session_20261231_005528` / `_005656`）显示，书写链路有效报告率稳定在 **360 Hz**（帧间隔中位 2.77 ms），压力归零、抬笔残留、疑似连线、>8px 跳变**全部为 0**。主观上“写出来的字基本上和其他品牌平板差别不大了”。

> 这两项都需要 root（sysfs 节点 / persist 属性）。它们就是 **Root 方案**里的前两项改动。

### 第 2 阶段：剩下的约 0.4 秒，是系统在等“是不是双击”

书写正常后，唯一明显剩下的问题是**笔身按键 → 笔记应用切换橡皮太慢**。第二轮实测（107 秒，29 次按键）配合反编译系统包 `OplusExSystemService` 查清了链路：

| 阶段（29 次按键实测） | 中位 | 范围 |
|---|---|---|
| evdev `KEY_F21` 按下 → `EventManager` 收到 | 73.1 ms | 22.5–89.4 ms |
| evdev 抬起 → `EventManager` 收到 | 42.2 ms | −16.8–62.5 ms |
| 抬起 → 发出 `PENCIL_SINGLE_CLICK` 广播 | 321.7 ms | 278–348 ms |
| **evdev 按下 → 广播发出** | **434.6 ms** | **375.9–472.1 ms** |

原因在 `com.oplus.exsystemservice` 的 `EventManager`（反编译为 `e8.a`）：按下记时间并安排 500 ms 长按检查；抬起后如果按压 <500 ms，执行 `sendEmptyMessageDelayed(1, 200L)` —— **先等 200 ms 看是不是双击**，之后才发送 `com.oplus.ipemanager.action.PENCIL_SINGLE_CLICK`。而广播 1 ms 就送到应用，应用空闲时 0–3 ms 完成切换。

也就是说：**435 ms 里有约 430 ms 都是系统的等待逻辑**，不是蓝牙，也不是应用慢。

**思路**：不等系统那条路 —— 在按键**按下**的瞬间（连抬起都不等）直接发出同一个 `PENCIL_SINGLE_CLICK` 广播，并把 `Settings.Global ipe_pencil_single_click` 置 `0`，让 `EventManager` 走到 `singleClick close` 直接返回（否则一次按键会被系统再切一次）。长按、双击分支保持原样（Pencil 3 在本机 `ipe_pencil_long_click=0`、`ipe_pencil_double_click=4`，本来就没有动作）。

同一思路的两种实现（可共存于一个工具中，按键加速**二选一**）：

| | **Root 方案（推荐 · 满血）** | **免 root 方案（仅按键）** |
|---|---|---|
| 拿到“按下”事件的方式 | `penfast` 守护进程直接读 `/dev/input/eventN` 的 `KEY_F21` | 无障碍服务 `onKeyEvent`（scanCode 191） |
| 能修什么 | 书写（HBP 日志 + 蓝牙笔休眠 + 算法首点死区锁点）＋ 按键切换 | 仅按键切换 |
| 实测延迟 | 按键：evdev 按下→广播 1–5 ms（首按冷启 11 ms） | 按键：`evt_age_ms` 3 ms、`send_ms` 1 ms |
| 需要什么 | 解锁 BL + **持久 root**（KernelSU / Magisk / APatch） | 什么都不用：不 root、不授权限、**不需要电脑/adb**（纯平板两步） |
| 持久性 | 模块装一次，**每次开机自动生效**（长期） | 两个系统设置跨重启有效；应用保持开启即可（长期） |
| 主要缺点 | 需要 root；系统“单击动作”设置会显示关闭 | 不含书写侧优化；需要用户在系统手写笔设置里把“单击按键”改成“关闭” |
| 适合谁 | 已 root / 能刷 KernelSU 的用户 | 不想 root、只烦按键慢的用户 |

### 第 3 阶段：书写本身 —— Goodix 手写笔算法的“首点死区锁点”

前两阶段后按键已到毫秒级，但**书写仍然吞笔画**：写“两个”时“两”里人字的两撇、“个”上面人字的左撇大半被吞掉（系统便签同样复现，属系统性问题）。用 root 下内核 tracefs 的 uprobe 对 HAL 的笔迹算法库 `libafepanel_gt9966.so` 做逐帧打点（`AppStylusProc` / `AppStylusCoorOpt` 输入输出 / 原始坐标 / 状态计数），逐笔对比三层数据：

| 层 | 落笔后是否逐帧变化 | 结论 |
|---|---|---|
| 原始坐标（`AppStylusCoorSrc` 从传感器通道数据算出的 X/Y） | 第 0 帧起每帧都变，0 笔被吞 | 固件 / IC 无问题 |
| 坐标源 `gsiCoordXsrc/Ysrc` | 每帧更新 | 无问题 |
| `AppStylusCoorOpt` 输出 | **落笔后冻结中位 15 帧（41.7 ms）**，整笔被吞 6/201 | 锁点在算法内 |

反汇编 `AppStylusCoorOpt` 后定位到一段“死区 + 比例回拉”滤波：记上一帧输出为 `P`、本帧候选坐标为 `C`，阈值为 `w25`：

```
若 |C-P| ≤ w25:  输出 = P                              （坐标被按住 → 锁点）
否则:            输出 = P + (C-P) × (|C-P| - w25) / |C-P| （只追回超过阈值的部分）
```

`w25` 每帧现算：基础 60 + 来自 BSS 配置结构 `gstStylusFilterCfg` 的加成（默认 `cfg[4]=50`、`cfg[5]=80`、`cfg[8]=32`、`cfg[9..10]=50`、`cfg[11..12]=100`），且落笔后前 32 帧再叠加“首点加成”100 → 落笔瞬间 `w25 ≈ 160–200` 单位，笔在 40 ms 内移动的距离追不过它，于是首点被钉住；短笔画整笔被吞。阈值里还有自适应状态（`gstStylusCoordGbl+0x16f/0x171`），只改配置最低只能降到 15。

顺带排除的候选原因：OPPO 场景配置 `sys_touch_scene_config.xml` 里给笔记/绘图 App 设的 `pen_sensitive_level=3`（注释即“手写笔锁点参数”），实测改为 254（该值必须非 255 才会真正下发触控固件命令 0x56）后锁点帧数完全不变（15 帧 / 41.7 ms），因此不是它。

**修复（PenPatch，v1.3 新增）**：root 身份改 HAL 进程内存（写时复制，不改分区文件）：

1. `gstStylusFilterCfg` 死区相关字段清零（`cfg[4]/[5]/[8]/[9..10]/[11..12]`）；`guwStylusFirstFilter=0`；`gubJitterMode=0`；
2. 两条 `.text` 指令（0xbf60c `b.le` → `nop`，0xbf630 `sub w14,w0,w25` → `add w14,w0,#0`）：永不进入“保持”分支，且回拉系数 `(|d|-w25)/|d|` 变为 `1`，输出每帧等于候选坐标（等价无死区、无回拉）。

`penpatch_run.sh` 守护进程发现 HAL 进程（`vendor-oplus-hardware-touch-V2-hbp5-service`）启动/重启即自动重打补丁（幂等，带特征字节校验，固件布局不符则跳过不写）。写入前校验 `gstStylusFilterCfg` 特征字节与两处指令原码。

| 指标（笔迹逐笔统计） | 补丁前 | 仅清配置 | 清配置 + 指令补丁（v1.3） |
|---|---|---|---|
| 落笔坐标冻结帧数（中位） | 15 帧（41.7 ms） | 3 帧（8.3 ms） | **1 帧（2.8 ms）** |
| 冻结帧数 p90 / 最大 | 22 / 31 | 8 / 20 | **3 / 8** |
| 整笔被吞（全程零位移） | 6 / 201 笔 | 0 / 173 笔 | **0 / 222 笔** |
| 输出相对原始坐标的最佳滞后（中位） | 3 帧（最长 7） | 2 帧 | **1 帧（众数 0）** |
| 输出-原始中位偏差（残差） | 19.5 | 9.0 | **5.5** |

### 最终结果

- 端到端“按键按下 → 应用切换工具”：**约 435 ms → 约 5–10 ms**，之后只受 120 Hz 屏幕一帧（8.3 ms）限制；
- 按下按键紧接着下笔，应用已经在橡皮模式，不会再“来不及切换”；
- 真实笔按键日志（8 次）：`wake_delay_us` 1.2–11.2 ms、`send_us` 1.5–11.5 ms（含冷启动首按 11 ms）。

详细原理见 [docs/how-it-works.md](docs/how-it-works.md)，完整数据见 [docs/measurements.md](docs/measurements.md)，机型适配见 [docs/compatibility.md](docs/compatibility.md)。

---

## 3. 适用范围

满足以下特征即可尝试（`tools/check_device.sh` 或电脑端工具的状态栏可一键检查）：

1. 系统里有 `com.oplus.exsystemservice` 与 `com.oplus.ipemanager`（ColorOS / OxygenOS 平板标配）；
2. 手写笔设备在 `getevent -pl` 中带 `KEY_F21`（OPPO Pencil / 一加 Stylo 系列笔身按键）；
3. `Settings.Global` 里有 `ipe_pencil_single_click`（默认 `1`）。

**已实测**：OPPO Pad Mini（OPD2515）+ OPPO Pencil 3 + ColorOS 17.0.0.103。
**理论适用**：其他使用 OPPO Pencil / 一加 Stylo 的 ColorOS/OxygenOS 平板（OPPO Pad 2/3/4 Pro、一加平板等）。PenFast 不依赖系统 Java 类名/方法签名，只依赖广播 action、`ipe_pencil_single_click` 设置名和笔设备的 `KEY_F21`，适配成本很低；**未在其它机型逐一验证，欢迎实测反馈**。详见 [docs/compatibility.md](docs/compatibility.md)。

---

## 4. 三种使用入口（按“想不想用电脑”选）

| 入口 | 适合 | 是否需要电脑 | 效果 |
|---|---|---|---|
| **A. 纯平板 APK（免 root · 免电脑 · 免 adb）** | 只想按两下、不想折腾 | 不需要 | 仅按键切换（约 10 ms） |
| **B. 电脑端工具 · 免 root 方案** | 愿意连一次电脑、想少点几下 | 需要（工具已内置 adb） | 仅按键切换（约 10 ms） |
| **C. 电脑端工具 · Root 方案（推荐）** | 已解锁 BL / 有 KernelSU、Magisk、APatch | 需要（工具已内置 adb） | **满血**：书写 + 按键 |

### A. 纯平板 APK（免 root、免电脑、免 adb）

下载 [`dist/PenFast-noroot-v1.2.apk`](dist/PenFast-noroot-v1.2.apk) 安装后，打开「PenFast 笔键快切」，按界面两步操作：

1. **第 1 步按钮** → 进入系统「手写笔」页面 → 点「单击按键」→ 选择「关闭」（这一步会关闭系统原本等 200ms 的单击广播，对应 `ipe_pencil_single_click=0`）→ 返回；
2. **第 2 步按钮** → 系统无障碍设置 → 开启「PenFast 笔键快切」。

应用状态页显示两项都 ✓ 即生效：按下笔身按键的瞬间，无障碍服务直接补发切换广播，不等抬起、不等 200ms。**全程不 root、不申请任何权限、不需要电脑或 adb、不联网、不读屏幕**，重启后仍然有效。

想恢复系统原状：在手写笔设置里把「单击按键」改回原来的选项，并关闭无障碍服务即可（app 不会与系统重复触发：它只在系统单击动作=关闭时才工作）。

### B/C. 电脑端工具（两个按钮；Windows 单文件 exe / macOS 独立 app / Linux 免编译运行包）

发布包由 PyInstaller 把 **Python 运行时（含 tkinter）+ 官方 adb（platform-tools 37.0.3）+ 免 root APK + root 模块文件** 全部打进单文件，**用户电脑不需要安装 Python，也不需要安装 adb**，下载双击即用：

| 系统 | 发布包 | 说明 |
|---|---|---|
| Windows（x64） | [`PenFast-windows.exe`](https://github.com/Alice-Drop/oppopad_latency_patch/releases/latest)（Release 附件）（单文件 exe，16.5 MB）<br>或压缩包 [`PenFast-Desktop-windows.zip`](https://github.com/Alice-Drop/oppopad_latency_patch/releases/latest)（exe + README） | 双击运行。未做代码签名，SmartScreen 提示时点“更多信息 → 仍要运行”。在真实 Windows 11（10.0.26200）+ Python 3.12 上用 PyInstaller 6.22.3 构建 |
| macOS（Intel + Apple Silicon） | [`PenFast-Desktop-macos.zip`](https://github.com/Alice-Drop/oppopad_latency_patch/releases/latest)（`PenFast.app`，13.5 MB） | 解压后双击 `PenFast.app`；首次打开如被 Gatekeeper 拦，右键 → 打开。PyInstaller 6.22.3 构建 |
| Linux（x86_64） | [`PenFast-Desktop-linux.tar.gz`](https://github.com/Alice-Drop/oppopad_latency_patch/releases/latest)（Release 附件，4.6 MB） | **免编译、免 pip**：解压后 `cd PenFast && ./run-linux.sh`。只需系统自带的 python3（图形界面另需 python3-tk）；官方 linux 版 adb、v1.3 模块文件、免 root APK 均已内置 |

**Linux 一键运行（无需编译）：**

```bash
tar -xzf PenFast-Desktop-linux.tar.gz
cd PenFast
./run-linux.sh                 # 图形界面（需要 python3 + tkinter）
./run-linux.sh --status        # 或直接命令行：查看设备与当前方案
./run-linux.sh --root          # 一键应用 Root 方案（满血：按键 + 书写锁点补丁）
./run-linux.sh --noroot        # 一键应用免 root 方案（仅按键）
./run-linux.sh --restore       # 恢复原状
```

- 图形界面依赖 `python3-tk`：Debian/Ubuntu `sudo apt install python3-tk`；Fedora/RHEL `sudo dnf install python3-tkinter`；Arch `sudo pacman -S tk`；openSUSE `sudo zypper install python3-tk`。没装也可以用上面的 `--status/--root/...` 命令行模式，不依赖 tkinter。
- 自带 adb 是 Google 官方 `platform-tools` linux x86_64 版；**aarch64 Linux（如树莓派/ARM 服务器）** 会自动改用系统 adb（`sudo apt install android-tools-adb`）。
- 若 `adb devices` 显示 `no permissions`：运行 `./run-linux.sh --setup-udev`（写入 OPPO 厂商 ID `22d9` 的 udev 规则，需 sudo），再重新插拔数据线。
- 脚本同时兼容仓库源码目录（`pc-tool/run-linux.sh`）。

> 发布包内嵌的 adb 来自 Google 官方 Android platform-tools（Windows 含 `AdbWinApi.dll`、`AdbWinUsbApi.dll`；adb 源码属于 AOSP，Apache-2.0 许可，`NOTICE-adb.txt` 已随发布包附带，仓库见 `pc-tool/platform-tools/NOTICE.txt`）。仓库源码检出后也可直接运行 `python3 pc-tool/PenFast.py`（需自装 pyinstaller 仅用于重新打包；运行时可用系统 `pc-tool/platform-tools/` 里的 adb）。

界面包括：

- **状态卡片**：机型/系统、是否满足适用条件、当前 `ipe_pencil_single_click`、root 状态（持久 root 类型）、penfast 进程、模块、免 root 应用与无障碍服务状态，以及“当前生效方案”；
- **两个大按钮**（互斥切换，点一个会自动关掉另一个避免双切）：
  1. **Root 方案（推荐）**：部署/更新模块文件到 `/data/adb/modules/oppopad_pen_lowlatency/` → 立即应用 HBP `debug_level=1` 与休眠开关 → 启动 `penfast` → 关闭系统旧单击路径 → 备份原值 → 校验；检测到 KernelSU/Magisk/APatch 时提示“开机自动生效”；
  2. **免 root 方案**：停止 penfast（若在跑）→ 安装 `PenFast-noroot-v1.2.apk` → 用 `adb shell settings put` 写入 `penfast_action` 与 `ipe_pencil_single_click=0` → 开启无障碍服务 → 校验服务已连接；
- **次级按钮**：`刷新状态`、`临时 root（仅本次书写优化）`、`恢复原状 / 卸载优化`；
- **日志框**：实时显示每一步结果。

命令行等价（适合脚本/无界面环境）：

```bash
python3 pc-tool/PenFast.py --status
python3 pc-tool/PenFast.py --root        # Root 方案（满血）
python3 pc-tool/PenFast.py --noroot      # 免 root 方案（仅按键）
python3 pc-tool/PenFast.py --temp-root   # 临时 root：仅本次书写优化
python3 pc-tool/PenFast.py --restore     # 恢复原状并移除模块/卸载应用
```

### 关于“Root 方案是不是只跑一次就行？”

分两种情况：

- **持久 root（KernelSU / Magisk / APatch）**：是的，**装一次，长期有效**。模块文件放在 `/data/adb/modules/oppopad_pen_lowlatency/`，每次开机 `service.sh` 自动重做：`debug_level=1`、关闭笔休眠、启动 `penfast`、关闭旧单击路径。用电脑工具点一次「Root 方案」等价于部署模块并立即生效，重启后由 root 管理器自动接管。
- **临时 root（重启即失效）**：**不是一次就永久**。重启后：
  - `debug_level` 会回到系统默认的 `4`（sysfs 不持久）；
  - `penfast` 进程不会自启（模块脚本没有 root 无法执行）；
  - `persist.bluetooth.stylus_sleep_state_enabled=false` 是 persist 属性，**会保留**；
  - 危险点：`ipe_pencil_single_click` 已被置 `0` 且**留在设置数据库里**，重启后没有 `penfast` 发广播、系统旧路径又被关掉 → 笔键失效。
  
  因此**不建议**用临时 root 单独跑一键 Root 方案。低版本系统或不想刷持久 root 的用户，推荐这个组合：
  1. **纯平板 APK / 免 root 方案**（负责按键，配置一次跨重启有效）；
  2. 每次重启后（或需要时）点一次 **「临时 root（仅本次书写优化）」**（只改 `debug_level=1` 与休眠属性，**不碰按键设置**）。
  电脑工具里的这个次级按钮就是为此设计的；完整 Root 方案只建议在持久 root 设备上使用。

---

## 5. 安装与使用

### 方式 A：Root 方案（满血，推荐）

最简单：运行电脑端工具 → 点 **「Root 方案（推荐）」**。

手动安装：

1. 下载并刷入 [`dist/oppopad_pen_lowlatency-v1.3.zip`](dist/oppopad_pen_lowlatency-v1.3.zip)（KernelSU / Magisk / APatch），重启；
2. 或电脑命令行：`tools/pen_fastbutton.sh on`（部署并立即生效，无需重启）；
3. 验证：`tools/pen_fastbutton.sh status`、`tools/check_device.sh`，按一下笔键后看 `adb shell su -c 'tail -n 5 /data/local/tmp/penfast.log'`。

**说明与注意**

- 安装后系统“手写笔 → 单击动作”会显示关闭（值为 0），这是预期：PenFast 接管了单击动作。
- 如果系统原本的单击动作不是 1（1 = 切换笔/橡皮），把模块目录下 `penfast_action` 改为原编号并重启。
- 与免 root 方案**不要同时启用**（会切换两次）；电脑端工具会自动切换。

**回滚**：电脑端工具「恢复原状 / 卸载优化」，或 `tools/pen_fastbutton.sh off`，或 `python3 pc-tool/PenFast.py --restore`。

### 方式 B：免 root 方案（仅按键）—— 纯平板或电脑均可

**下载**：[`dist/PenFast-noroot-v1.2.apk`](dist/PenFast-noroot-v1.2.apk)

- **纯平板（推荐，无需电脑/adb）**：安装后按 4.A 的两步走（系统手写笔设置里把「单击按键」设为「关闭」+ 开启无障碍服务）。
- **电脑一键**：电脑端工具点 **「免 root 方案」**（自动安装 APK、写两个系统设置、开启无障碍服务、校验）。
- **手动 adb 命令**（全程**不需要 root，也不需要 `pm grant` 任何权限**）：

```bash
adb install -r dist/PenFast-noroot-v1.2.apk
adb shell settings put global penfast_action 1          # 原单击动作编号，默认 1
adb shell settings put global ipe_pencil_single_click 0 # 关闭系统 200ms 旧单击路径
adb shell settings put secure enabled_accessibility_services com.penfast.noroot/com.penfast.noroot.PenKeyService
adb shell settings put secure accessibility_enabled 1
```

或 `tools/noroot_adb.sh install && tools/noroot_adb.sh on`。

**说明**

- 应用只监听硬件按键 `KEY_F21`（读取 `ipe_pencil_single_click` 是否被置 0 来决定是否工作），**不读屏幕、不联网、不申请任何系统权限**。
- 应用本身不写设置；用纯平板方式时是你在系统设置里改成「关闭」，用电脑方式时是工具写 `settings put`。恢复原状：把「单击按键」改回原选项（或 `adb shell settings put global ipe_pencil_single_click 1` / `tools/noroot_adb.sh off`）并关闭无障碍服务。
- 它只修按键，不含书写侧优化（改不了 sysfs / persist 属性）。

---

## 6. 实测数据摘要

| 项目 | 优化后 |
|---|---|
| 书写有效报告率 | 360 Hz（帧间隔 p50 2.77–2.78 ms，p95 3.3–3.4 ms，p99 3.85–4.40 ms） |
| 压力归零 / 抬笔残留 / 疑似连线 / >8 px 跳变 | 0 / 0 / 0 / 0 |
| 落笔坐标冻结帧数（中位，360 Hz） | 15 帧（41.7 ms）→ **1 帧（2.8 ms）**（v1.3，见第 3 阶段） |
| 整笔被吞（全程零位移） | 6 / 201 → **0 / 222** |
| 笔画数（两轮） | 63 / 96，全部正常 |
| 系统原路径按键：evdev 按下 → 广播 | 中位 434.6 ms（376–472 ms） |
| PenFast Root 路径：evdev 按下 → 广播 | 实测 1–5 ms（首按冷启动 11 ms） |
| PenFast 免 root 路径：onKeyEvent → 广播 | 实测 `evt_age_ms=3`、`send_ms=1` |
| 应用收到广播 → 切换工具 | 空闲时 0–3 ms（应用主线程忙时会被排队） |

完整表格与方法见 [docs/measurements.md](docs/measurements.md)。

---

## 7. 目录结构

```
oppo-pen-lowlatency/
├── README.md
├── LICENSE
├── docs/
│   ├── how-it-works.md        # 链路逆向、EventManager 逻辑、penfast / 无障碍版设计
│   ├── measurements.md        # 实测方法、数据表、验证记录、物理下限
│   └── compatibility.md       # 适用机型判断、新机型验证步骤、适配方法
├── pc-tool/                   # 电脑端工具（源码；发布包由 PyInstaller 打成单文件）
│   ├── PenFast.py             # tkinter 图形界面 + 命令行（--status/--root/--noroot/--temp-root/--restore/--self-test）
│   ├── penfast_core.py        # adb 封装与操作逻辑（仅标准库，冻结/源码两种模式通用）
│   ├── build_macos.sh         # macOS: PyInstaller 打包 PenFast.app → dist/PenFast-Desktop-macos.zip
│   ├── build_windows.bat      # Windows: PyInstaller 打包单文件 PenFast.exe
│   ├── build_linux.sh         # Linux: 免编译运行包 → dist/PenFast-Desktop-linux.tar.gz
│   ├── run-linux.sh           # Linux 一键运行脚本（GUI/CLI、--setup-udev、缺 tkinter 提示）
│   ├── run-macos.command / PenFast.bat   # 源码直接运行用
│   └── platform-tools/        # 官方 adb（darwin / windows / linux + NOTICE.txt），打包时内嵌
├── root-module/               # Root 方案：KernelSU / Magisk 模块源码与产物
│   ├── module.prop
│   ├── service.sh             # 开机脚本（通用 HBP 路径探测）
│   ├── penfast_run.sh         # 启停 + 监督重启
│   ├── penpatch_run.sh        # 书写锁点补丁守护（发现/重启 HAL 即自动重打）
│   ├── src/com/penfast/PenPatch.java  # 锁点补丁（清 gstStylusFilterCfg + 两条指令）
│   ├── penfast.jar            # PenFast 守护进程（app_process 运行）
│   ├── penfast_action         # 单击动作编号（默认 1）
│   ├── src/com/penfast/PenFast.java
│   └── build.sh
├── no-root-app/               # 免 root 方案：无障碍应用源码与构建脚本（零权限）
│   ├── AndroidManifest.xml
│   ├── res/…
│   ├── src/com/penfast/noroot/{MainActivity,PenKeyService}.java
│   ├── keystore/penfast.jks   # 公开的调试签名（口令 penfast123）
│   └── build.sh
├── tools/
│   ├── pen_fastbutton.sh      # Root 方案部署/开关/状态（命令行）
│   ├── noroot_adb.sh          # 免 root 方案安装/开关/状态（命令行）
│   ├── check_device.sh        # 机型与手写笔兼容性检查
│   ├── pen_capture.sh         # 书写/按键事件采集
│   ├── analyze_pen_events.py  # 事件流量化分析
│   └── pen_tune.sh            # 旧版运行时开关（debug_level / prop）
└── dist/                                       # 发布产物（小文件随仓库；大文件在 GitHub Releases）
    ├── oppopad_pen_lowlatency-v1.3.zip          # Root 方案模块（KernelSU/Magisk，含 PenPatch）
    ├── oppopad_pen_lowlatency-v1.2.zip          # 旧版模块（无书写锁点补丁）
    ├── PenFast-noroot-v1.2.apk                  # 纯平板免 root APK
    ├── PenFast-windows.exe                      # Windows 单文件 exe（Release 附件，gitignore）
    ├── PenFast-Desktop-windows.zip              # exe + README（Release 附件）
    ├── PenFast-Desktop-macos.zip                # macOS PenFast.app（Release 附件）
    └── PenFast-Desktop-linux.tar.gz             # Linux 免编译运行包（Release 附件，gitignore）
```

> 仓库不直接存放体积较大的二进制（adb、exe、app）；打包前运行 `pc-tool/fetch_platform_tools.sh` 重新下载官方 adb 到 `pc-tool/platform-tools/`，产物通过 GitHub Releases 分发。

## 8. 自己构建

需要 JDK（javac/keytool）与 Android SDK build-tools（`d8`、`aapt2`、`zipalign`、`apksigner`）以及任一 `android.jar`。

```bash
root-module/build.sh       # 编译 penfast.jar（PenFast+PenPatch）并打包 dist/oppopad_pen_lowlatency-v1.3.zip
no-root-app/build.sh       # 构建 dist/PenFast-noroot-v1.2.apk
python3 -m pip install pyinstaller   # 仅打包电脑端单文件时需要（终端用户不需要）
pc-tool/build_macos.sh     # macOS 上打包 PenFast.app → dist/PenFast-Desktop-macos.zip
pc-tool/build_windows.bat  # Windows 上打包 build/win/PenFast.exe（PyInstaller onefile + windowed）
pc-tool/build_linux.sh     # 打包 dist/PenFast-Desktop-linux.tar.gz（纯拷贝打包，无需编译）
```

`PenFast-windows.exe` 由 `pc-tool/build_windows.bat` 在 Windows 11 + Python 3.12 + PyInstaller 6.22.3 上构建；`PenFast.app` 由 `pc-tool/build_macos.sh` 在 macOS 上用同一套源码打包。两者都带 `--self-test` 参数，可用于发布前自检（内嵌资源、adb、tkinter、设备连接）。

## 9. 免责声明与许可

- 本项目为个人研究产物，与 OPPO / 一加 / Goodix 无关，未使用任何厂商私有源码或密钥。
- Root 模块只写运行时 sysfs / 系统属性 / `Settings.Global`，不修改分区、不替换系统库或内核模块；但仍请在了解风险的前提下使用。
- 免 root 版 APK 使用仓库内公开的调试签名（`no-root-app/keystore/penfast.jks`，口令 `penfast123`），可自行重新构建签名。
- 电脑端发布包内嵌的 `adb` 来自 Google 官方 Android platform-tools（adb 源码属于 AOSP，Apache-2.0；各目录保留原 `NOTICE.txt`），仅用于与 Android 设备通信。
- 电脑端 exe / app 为 PyInstaller 打包的未签名可执行文件（内嵌 Python 运行时与脚本），部分安全软件可能提示，可自行用仓库脚本重新构建。
- 代码以 [MIT License](LICENSE) 发布。
