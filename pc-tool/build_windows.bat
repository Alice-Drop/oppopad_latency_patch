@echo off
rem 在 Windows 上用 PyInstaller 打包单文件 PenFast.exe（内置 Python 运行时 + adb + APK + 模块文件）
rem 依赖: Python 3.x (含 tkinter) 且已安装 pyinstaller:  py -3 -m pip install pyinstaller
chcp 65001 >nul
setlocal
cd /d "%~dp0\.."
for /f "delims=" %%f in ('dir /b /o-n dist\PenFast-noroot-v*.apk') do (set APK=%%f & goto :found)
:found
py -3 -m PyInstaller --noconfirm --clean --onefile --windowed --name PenFast ^
  --distpath build\win --workpath build\win_work --specpath build\win_spec ^
  --add-data "%CD%\root-module;root-module" ^
  --add-data "%CD%\dist\%APK%;dist" ^
  --add-data "%CD%\pc-tool\platform-tools\windows;pc-tool\platform-tools\windows" ^
  pc-tool\PenFast.py
echo built: build\win\PenFast.exe
endlocal
