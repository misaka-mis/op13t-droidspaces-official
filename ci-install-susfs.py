#!/usr/bin/env python3
"""Fork 定制：本步骤改为运行 droidspaces/ci-install.py（安装 Droidspaces 补丁与配置）。"""
import runpy
from pathlib import Path

HERE = Path(__file__).resolve().parent
print("[droidspaces-fork] 安装 Droidspaces 补丁与配置: droidspaces/ci-install.py", flush=True)
runpy.run_path(str(HERE / "droidspaces/ci-install.py"), run_name="__main__")
