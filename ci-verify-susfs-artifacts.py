#!/usr/bin/env python3
"""Fork 定制：本步骤改为运行 droidspaces/ci-verify-artifacts.py（Droidspaces 产物校验）。"""
import runpy
from pathlib import Path

HERE = Path(__file__).resolve().parent
print("[droidspaces-fork] Droidspaces 产物校验: droidspaces/ci-verify-artifacts.py", flush=True)
runpy.run_path(str(HERE / "droidspaces/ci-verify-artifacts.py"), run_name="__main__")
