#!/bin/bash
# 双击启动 PenFast 电脑端工具（macOS）
cd "$(dirname "$0")"
PY="/Library/Frameworks/Python.framework/Versions/3.13/bin/python3"
[ -x "$PY" ] || PY="$(command -v python3)"
exec "$PY" PenFast.py "$@"
