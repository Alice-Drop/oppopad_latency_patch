# 兼容性与机型适配

## 1. 适用条件

PenFast 依赖的是 ColorOS / OxygenOS 平板触控与笔按键栈里的三个公开可观测事实，而不是某个机型的私有接口：

1. 系统包 `com.oplus.exsystemservice`（内含 `EventManager` 单击广播逻辑）与 `com.oplus.ipemanager` 存在；
2. 手写笔在 `getevent -pl` 中是一个独立输入设备，按键能力里含 `KEY_F21`（Linux scan code 191）；
3. `Settings.Global` 中存在 `ipe_pencil_single_click`（系统默认值 `1`）。

用 `tools/check_device.sh` 可以一次打印以上全部信息。

## 2. 已实测

| 机型 | 系统 | 手写笔 | 结果 |
|---|---|---|---|
| OPPO Pad Mini（OPD2515） | ColorOS 17.0.0.103 / Android 17（SDK 37）/ 内核 6.12.69 | OPPO Pencil 3 | 两项根因均复现并修复；书写 360 Hz 无异常；按键 evdev→广播 1–5 ms；root 与免 root 两条路径均验证通过 |

## 3. 预期适用（未逐一验证）

所有仍在使用 `OplusExSystemService` + `IPeManager` 架构的 OPPO / 一加 / realme 平板，例如：

- OPPO Pad 2 / Pad 3 / Pad 4 Pro、OPPO Pad Air 系列（ColorOS 14–17）；
- 一加平板 / 一加平板 Pro（OxygenOS，国内 ColorOS 平板版）；
- 搭配 OPPO Pencil / 一加 Stylo 系列手写笔。

旧版系统（ColorOS 12 及更早）EventManager 的类名、设置名或广播 action 可能不同，不一定直接可用，但大概率只需改常量。

## 4. 新机型验证步骤（root 版）

```bash
tools/check_device.sh          # 确认三个条件
tools/pen_fastbutton.sh on     # 部署并立即生效（也可安装模块后重启；或直接点电脑端工具的 Root 方案按钮）
# 按几下笔身按键，然后：
adb shell su -c 'tail -n 20 /data/local/tmp/penfast.log'
adb shell su -c 'logcat -d -t 300 | grep -E "EventManager|PENCIL_SINGLE"'
```

**成功标志**

- `penfast.log` 出现 `open /dev/input/event7` 一类记录（说明扫描到了笔设备），以及每次按键一行 `F21 down action=1 ... wake_delay_us=... send_us=...`；
- logcat 中 `EventManager` 在 200 ms 后打印 `singleClick close` 或不再出现 `singleClick: keycode_F21`；
- 笔记应用中按一次键只切换一次工具（不会切两次）。

**失败时的排查顺序**

| 现象 | 可能原因 | 处理 |
|---|---|---|
| penfast.log 没有 `open ...` | 笔设备名称不含 pencil/stylus/stylo/oppo pen | 用 `getevent -pl` 看实际 `name:`，在 `PenFast.java` 的 `isPenName()` 增加匹配；或启动守护进程时把设备路径作为参数传入 |
| 有线/无按键日志、笔按键无反应 | 按键不是 `KEY_F21`（scan code 不是 191） | `getevent -l /dev/input/eventN` 按一下看实际 `EV_KEY` 的 code；改 `KEY_F21` 常量并重编译。免 root 版改 `PenKeyService.SCANCODE_KEY_F21` |
| 按一次切了两次（切过去又切回来） | 该机型的 `ipe_pencil_single_click` 设置名不同，旧广播没被关掉 | 反编译 `/system_ext/priv-app/OplusExSystemService/OplusExSystemService.apk` 搜 `PENCIL_SINGLE_CLICK` 前后的 `Settings.Global.getInt` 键名；改 `SETTING` 常量（`PenFast.java` 中只用于备份/不涉及写入；root 版的关闭动作在 `service.sh` 与 `pen_fastbutton.sh` 里） |
| 广播发出但应用无反应 | 该机型应用不监听此 action，或 action 名称不同 | 检查 `dumpsys activity broadcasts history | grep -i pencil`；或换用系统自带“笔记/全局批注”再测 |
| 免 root 版：无障碍已开但按键无反应 | `ipe_pencil_single_click` 不是 0（应用只在值为 0 时工作） | 纯平板：在系统手写笔设置把「单击按键」设为「关闭」；或重跑电脑端工具「免 root 方案」/ `adb shell settings put global ipe_pencil_single_click 0`；打开应用状态页确认两步都是 ✓ |
| 重启后失效 | 模块未生效（KernelSU 模块目录、Magisk 安装状态），或属性被系统重置 | 看 `/data/local/tmp/penfast_root.log`（v1.2）与 `tools/pen_fastbutton.sh status` |

## 5. 反馈新机型结果时请附上

- `ro.product.model`、`ro.build.version.oplusrom`、`ro.build.version.release`；
- `tools/check_device.sh` 输出；
- 上述 penfast.log 与 logcat 片段。
