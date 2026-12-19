#!/usr/bin/env python3
"""Fork 定制：Droidspaces 构建不做 SUSFS 源码预检，仅创建空的证据目录。"""
import argparse
from pathlib import Path
p = argparse.ArgumentParser()
p.add_argument("--work", type=Path)
p.add_argument("--out", type=Path, default=Path("/mnt/work/susfs-source-report"))
a = p.parse_args()
a.out.mkdir(parents=True, exist_ok=True)
(a.out / "SKIPPED.txt").write_text("droidspaces official-entry build: SUSFS preflight skipped\n", encoding="utf-8")
print("[droidspaces-fork] 跳过 SUSFS 源码预检", flush=True)
