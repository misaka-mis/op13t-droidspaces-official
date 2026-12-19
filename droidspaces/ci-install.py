#!/usr/bin/env python3
"""把 Droidspaces 的 kABI 补丁与 GKI 配置装进官方 35 依赖装配树。

只做三件事（不安装 root 方案）：
  1. 对 common 与 msm-kernel 两棵树应用 001/007/008 补丁（零 fuzz、零拒绝）；
  2. 在两棵树的 gki_defconfig 中按 Kleaf savedefconfig 的规范顺序开启 Droidspaces 选项；
  3. 保留 CONFIG_MODULE_SIG_PROTECT=y / MODVERSIONS=y，并把原厂模块签名证书加入
     CONFIG_SYSTEM_TRUSTED_KEYS，使原厂 system_dlkm 签名模块继续通过验签。

说明：CONFIG_PID_NS、CONFIG_IPC_NS、CONFIG_TMPFS_XATTR 在依赖满足后默认即为 y，
Kleaf 的 savedefconfig 检查要求 defconfig 中不出现这三行；最终 .config 由配置门禁核对。
另把 skip-16k 补丁装到 msm-kernel/build_with_bazel.py（省约 25–40 分钟）。
"""
import os
import re
import shutil
import subprocess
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
# 依赖满足后 Kconfig 默认即为 y、不能写进 defconfig 的选项
DEFAULT_Y = {"IPC_NS", "PID_NS", "TMPFS_XATTR"}
# 按 Kleaf 生成 defconfig 的规范顺序插入（锚点行 -> 紧随其后插入的行）
INSERT_AFTER = [
    ('CONFIG_LOCALVERSION="-4k"', ["CONFIG_SYSVIPC=y", "CONFIG_POSIX_MQUEUE=y"]),
    ("CONFIG_NAMESPACES=y", ["CONFIG_USER_NS=y"]),
    ("CONFIG_NETFILTER_XTABLES_COMPAT=y", ["CONFIG_NETFILTER_XT_SET=y"]),
    ("CONFIG_NETFILTER_XT_TARGET_IDLETIMER=y", ["CONFIG_NETFILTER_XT_TARGET_LOG=y"]),
    ("CONFIG_NETFILTER_XT_TARGET_TCPMSS=y", ["CONFIG_NETFILTER_XT_MATCH_ADDRTYPE=y"]),
    ("CONFIG_NETFILTER_XT_MATCH_QUOTA2_LOG=y", ["CONFIG_NETFILTER_XT_MATCH_RECENT=y"]),
    ("CONFIG_NETFILTER_XT_MATCH_U32=y", ["CONFIG_IP_SET=y", "CONFIG_IP_SET_HASH_IP=y", "CONFIG_IP_SET_HASH_NET=y"]),
    ("CONFIG_IP6_NF_RAW=y", ["CONFIG_IP6_NF_NAT=y", "CONFIG_IP6_NF_TARGET_MASQUERADE=y"]),
    ("CONFIG_PCI_ENDPOINT=y", ["CONFIG_DEVTMPFS=y"]),
    ("CONFIG_IFB=y", ["CONFIG_MACVLAN=y"]),
    ("CONFIG_TMPFS=y", ["CONFIG_TMPFS_POSIX_ACL=y"]),
    ("CONFIG_CRYPTO_AES_ARM64_CE_BLK=y", [KEY_LINE]),
]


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

    for drop in ("# CONFIG_PID_NS is not set", "# CONFIG_IPC_NS is not set", "# CONFIG_TMPFS_XATTR is not set"):
        lines = [l for l in lines if l != drop]

    for anchor, additions in INSERT_AFTER:
        hits = [i for i, l in enumerate(lines) if l == anchor]
        if len(hits) != 1:
            raise RuntimeError(f"{tree.name}: 锚点 {anchor} 出现 {len(hits)} 次")
        i = hits[0]
        if any(a in lines for a in additions):
            continue
        lines[i + 1:i + 1] = additions

    for bad in ("CFS_BANDWIDTH", "CGROUP_PIDS"):
        if f"CONFIG_{bad}=y" in lines:
            raise RuntimeError(f"{tree.name}: {bad} 不应开启")
    if "CONFIG_MODULE_SIG_PROTECT=y" not in lines:
        raise RuntimeError(f"{tree.name}: MODULE_SIG_PROTECT 必须是 y")
    if "CONFIG_MODVERSIONS=y" not in lines:
        raise RuntimeError(f"{tree.name}: MODVERSIONS 必须是 y")
    if KEY_LINE not in lines:
        raise RuntimeError(f"{tree.name}: SYSTEM_TRUSTED_KEYS 未写入")

    # 写入后的 defconfig 必须与 Kleaf savedefconfig 的预期一致：
    # 17 个非默认选项显式列出，3 个默认 y 选项不得出现。
    final = lines
    missing = [o for o, _ in opts if o not in DEFAULT_Y and f"CONFIG_{o}=y" not in final]
    if missing:
        raise RuntimeError(f"{tree.name}: defconfig 缺少 {missing}")
    for o in DEFAULT_Y:
        if any(l.startswith(f"CONFIG_{o}=") for l in final):
            raise RuntimeError(f"{tree.name}: {o} 应保持默认 y，不应写进 defconfig")
    if any(l.startswith("CONFIG_SYSTEM_TRUSTED_KEYS=") and l != KEY_LINE for l in final):
        raise RuntimeError(f"{tree.name}: SYSTEM_TRUSTED_KEYS 已有其它值")

    p.write_text("\n".join(final) + "\n", encoding="utf-8")
    shutil.copy2(p, REPORT / f"{tree.name}-gki_defconfig")
    print(f"  {tree.name} gki_defconfig 已按规范顺序写入（{len(final)} 行）", flush=True)

    cert_dst = tree / CERT_REL
    cert_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(BASELINE / "stock_module_signing.pem", cert_dst)
    print(f"  {tree.name} 原厂证书已放入 {CERT_REL}", flush=True)


KMI_SYMBOLS = ("from_kuid", "from_kuid_munged")


def add_kmi_symbols(tree: Path):
    """把 USER_NS 新增导出符号加入 OnePlus 专属 KMI 白名单，供未签名模块使用。"""
    p = tree / "android/abi_gki_aarch64_oplus"
    if not p.is_file():
        raise RuntimeError("找不到 KMI 符号列表: " + str(p))
    lines = p.read_text(encoding="utf-8").splitlines()
    present = {l.strip() for l in lines}
    added = [s for s in KMI_SYMBOLS if s not in present]
    for s in added:
        lines.append("  " + s)
    if added:
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    shutil.copy2(p, REPORT / f"{tree.name}-abi_gki_aarch64_oplus")
    print(f"  {tree.name} KMI 符号列表追加: {added or '无需变更'}", flush=True)


for name, tree in TREES.items():
    print(f"== 处理 {name} 树", flush=True)
    for patch_file in sorted(PATCH_DIR.glob("*.patch")):
        if patch_file.name == "skip-16k.patch":
            continue
        apply_patch(tree, patch_file, f"{name}-{patch_file.name}.log")
    edit_defconfig(tree)
    add_kmi_symbols(tree)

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
