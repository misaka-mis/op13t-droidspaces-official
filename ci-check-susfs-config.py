#!/usr/bin/env python3
"""Fork 定制：本步骤改为运行 droidspaces/ci-check-config.py（Droidspaces 配置门禁）。"""
import runpy
from pathlib import Path

HERE = Path(__file__).resolve().parent
print("[droidspaces-fork] Droidspaces 配置门禁: droidspaces/ci-check-config.py", flush=True)
runpy.run_path(str(HERE / "droidspaces/ci-check-config.py"), run_name="__main__")
