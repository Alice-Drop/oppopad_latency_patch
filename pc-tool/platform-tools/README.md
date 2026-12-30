# Bundled Android platform-tools (adb)

本目录是从 Google 官方下载的 Android SDK Platform-Tools（版本 37.0.3）中提取的 `adb` 可执行文件，用于让电脑端工具解压即用，用户无需另行安装 adb。

- 来源：`https://dl.google.com/android/repository/platform-tools-latest-{darwin,windows,linux}.zip`
- `adb` 源码属于 Android Open Source Project（AOSP），以 Apache License 2.0 发布。
- 各子目录保留原包中的 `NOTICE.txt`；请一并遵守其中的许可条款。
- 仅保留运行 `adb` 必需的文件：
  - `darwin/adb`（x86_64 + arm64 通用二进制）
  - `windows/adb.exe`、`AdbWinApi.dll`、`AdbWinUsbApi.dll`
  - `linux/adb`（x86-64）
