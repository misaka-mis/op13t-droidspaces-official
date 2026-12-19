#!/usr/bin/env python3
"""把 Droidspaces 的 kABI 补丁与 GKI 配置装进官方 35 依赖装配树。

只做三件事（不安装 root 方案）：
  1. 对 common 与 msm-kernel 两棵树应用 001/007/008 补丁（零 fuzz、零拒绝）；
  2. 在两棵树的 gki_defconfig 中开启 Droidspaces 官方 GKI 清单的 6 必需 + 14 推荐选项；
  3. 保留 CONFIG_MODULE_SIG_PROTECT=y / MODVERSIONS=y，并把原厂模块签名证书加入
     CONFIG_SYSTEM_TRUSTED_KEYS，使原厂 system_dlkm 签名模块继续通过验签。

另把 TanCan 仓库的 skip-16k 补丁装到 msm-kernel/build_with_bazel.py（省约 25–40 分钟）。
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ["TREE_ROOT"]).resolve() / "kernel_platform"
if os.name != "posix" or not str(ROOT).startswith("/mnt/work/"):
    raise RuntimeError("此脚本只允许在云端 /mnt/work 一次性构建树运行")

TREES = {"common": ROOT / "common", "msm-kernel": ROOT / "msm-kernel"}
PATCH_DIR = HERE / "patches"
BASELINE = HERE / "baseline"
CONFIG_LIST = HERE / "config" / "droidspaces_options.txt"
REPORT = Path("/mnt/work/susfs-install-report")
REPORT.mkdir(exist_ok=False)

opts = []
for line in CONFIG_LIST.read_text(encoding="utf-8").splitlines():
    line = line.split("#", 1)[0].split()
    if line:
        if len(line) != 2 or line[1] not in ("required", "recommended"):
            raise RuntimeError("选项清单格式不对: " + line.__repr__())
        opts.append((line[0], line[1]))

CERT_REL = "certs/stock_module_signing.pem"
KEY_LINE = 'CONFIG_SYSTEM_TRUSTED_KEYS="certs/stock_module_signing.pem"'


def apply_patch(tree: Path, patch_file: Path, log_name: str):
    with patch_file.open("rb") as stream:
        p = subprocess.run(
            ["patch", "--batch", "--forward", "--fuzz=0", "-p1"],
            cwd=tree, stdin=stream, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
    out = p.stdout.decode("utf-8", "replace")
    (REPORT / log_name).write_text(out, encoding="utf-8")
    if p.returncode or re.search(r"fuzz|FAILED|malformed", out, re.I):
        raise RuntimeError(f"补丁应用失败（{log_name}）:\n{out[-2000:]}")
    print(f"  应用 {patch_file.name} -> {tree.name} 成功", flush=True)


def edit_defconfig(tree: Path):
    p = tree / "arch/arm64/configs/gki_defconfig"
    if not p.is_file():
        raise RuntimeError("找不到 gki_defconfig: " + str(p))
    lines = p.read_text(encoding="utf-8").splitlines()
    changed = []
    for opt, _category in opts:
        on, off = f"CONFIG_{opt}=y", f"# CONFIG_{opt} is not set"
        if on in lines:
            continue
        if off in lines:
            lines = [on if l == off else l for l in lines]
            changed.append("enable  " + opt)
        elif any(l.startswith(f"CONFIG_{opt}=") for l in lines):
            raise RuntimeError(f"{tree.name}: CONFIG_{opt} 已有非 y 值，拒绝覆盖")
        else:
            lines.append(on)
            changed.append("append  " + opt)

    existing = [l for l in lines if l.startswith("CONFIG_SYSTEM_TRUSTED_KEYS=")]
    if existing:
        if existing != [KEY_LINE]:
            raise RuntimeError(f"{tree.name}: SYSTEM_TRUSTED_KEYS 已有其它值: {existing}")
    else:
        lines.append(KEY_LINE)
        changed.append("append  SYSTEM_TRUSTED_KEYS")

    for bad in ("CFS_BANDWIDTH", "CGROUP_PIDS"):
        if f"CONFIG_{bad}=y" in lines:
            raise RuntimeError(f"{tree.name}: {bad} 不应开启")
    if "CONFIG_MODULE_SIG_PROTECT=y" not in lines:
        raise RuntimeError(f"{tree.name}: MODULE_SIG_PROTECT 必须是 y")
    if "CONFIG_MODVERSIONS=y" not in lines:
        raise RuntimeError(f"{tree.name}: MODVERSIONS 必须是 y")

    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    final = p.read_text(encoding="utf-8").splitlines()
    missing = [o for o, _ in opts if f"CONFIG_{o}=y" not in final]
    if missing:
        raise RuntimeError(f"{tree.name}: 写入后仍缺少 {missing}")
    shutil.copy2(p, REPORT / f"{tree.name}-gki_defconfig")
    print(f"  {tree.name} gki_defconfig: {len(changed)} 项变更", flush=True)
    for c in changed:
        print("    " + c, flush=True)

    cert_dst = tree / CERT_REL
    cert_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(BASELINE / "stock_module_signing.pem", cert_dst)
    print(f"  {tree.name} 原厂证书已放入 {CERT_REL}", flush=True)


for name, tree in TREES.items():
    print(f"== 处理 {name} 树", flush=True)
    for patch_file in sorted(PATCH_DIR.glob("*.patch")):
        if patch_file.name == "skip-16k.patch":
            continue
        apply_patch(tree, patch_file, f"{name}-{patch_file.name}.log")
    edit_defconfig(tree)

# 跳过 16K 主内核目标：仅改目标枚举，不碰内核配置（KSU_SKIP_16K=1 才生效）
skip = PATCH_DIR / "skip-16k.patch"
with skip.open("rb") as stream:
    proc = subprocess.run(["patch", "--batch", "--forward", "--fuzz=0", "-p1"], cwd=ROOT,
                          stdin=stream, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
out = proc.stdout.decode("utf-8", "replace")
(REPORT / "skip-16k-apply.log").write_text(out, encoding="utf-8")
if proc.returncode or re.search(r"fuzz|FAILED|malformed", out, re.I):
    raise RuntimeError("skip-16k 补丁应用失败: " + out[-1000:])
bz = ROOT / "msm-kernel/build_with_bazel.py"
if "KSU_SKIP_16K" not in bz.read_text(encoding="utf-8"):
    raise RuntimeError("skip-16k 未生效")
print("skip-16k 补丁已安装", flush=True)
print("Droidspaces 补丁、配置与证书信任安装完成", flush=True)
