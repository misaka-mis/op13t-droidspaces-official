#!/usr/bin/env python3
"""核验 common 与 sun_perf 的实际生成配置是否满足 Droidspaces 与原厂证书信任要求。"""
import os
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
platform = Path(os.environ["TREE_ROOT"]) / "kernel_platform"
targets = {
    "common": platform / "bazel-bin/common/kernel_aarch64_config/out_dir/.config",
    "msm-kernel": platform / "bazel-bin/msm-kernel/sun_perf_config/out_dir/.config",
}

opts = []
for line in (HERE / "config/droidspaces_options.txt").read_text(encoding="utf-8").splitlines():
    line = line.split("#", 1)[0].split()
    if line:
        opts.append(line[0])
required = [f"CONFIG_{o}=y" for o in opts]
must = ["CONFIG_MODULE_SIG_PROTECT=y", "CONFIG_MODVERSIONS=y"]

for name, path in targets.items():
    if not path.is_file():
        raise RuntimeError("没有找到指定目标配置：" + str(path))
    lines = set(path.read_text(encoding="utf-8").splitlines())
    missing = [k for k in required + must if k not in lines]
    if missing:
        raise RuntimeError(name + " 未满足配置：" + ", ".join(missing))
    for bad in ("CFS_BANDWIDTH", "CGROUP_PIDS"):
        if f"CONFIG_{bad}=y" in lines:
            raise RuntimeError(name + " 不应开启 " + bad)
    if 'CONFIG_SYSTEM_TRUSTED_KEYS="certs/stock_module_signing.pem"' not in lines:
        raise RuntimeError(name + " 未设置原厂证书信任 SYSTEM_TRUSTED_KEYS")
    for k in ("SYSTEM_TRUSTED_KEYS", "MODULE_SIG_PROTECT", "MODVERSIONS", "SYSVIPC", "PID_NS", "IPC_NS", "USER_NS"):
        hit = [l for l in lines if l.startswith("CONFIG_" + k + "=")]
        print(name, k, "=>", hit[0] if hit else "(absent)", flush=True)
    shutil.copy2(path, "/mnt/work/config-" + name + ".txt")
    print(name, f"配置门禁通过：{len(opts)} 项 Droidspaces 选项 + 保护/版本 + 原厂证书", flush=True)
