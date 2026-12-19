#!/usr/bin/env python3
"""校验官方入口 Droidspaces 构建产物：boot 结构、版本串、证书、3907 符号 CRC、保护表。"""
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
from pathlib import Path

import sys as _sys
HERE = Path(__file__).resolve().parent
_sys.path.insert(0, str(HERE / "tools"))
import kabi  # noqa: E402

root = Path(os.environ["TREE_ROOT"])
dist = root / "kernel_platform/out/msm-kernel-sun-perf/dist"
out = Path("/mnt/work/susfs-build-verification")
out.mkdir(exist_ok=False)

image = (dist / "Image").read_bytes()
boot = (dist / "boot.img").read_bytes()

if boot[:8] != b"ANDROID!" or len(boot) != 100663296:
    raise RuntimeError("boot 格式或 OnePlus 13T 分区尺寸不符")
kernel_size, ramdisk_size = struct.unpack_from("<II", boot, 8)
header_version = struct.unpack_from("<I", boot, 40)[0]
if header_version != 4 or ramdisk_size != 0 or kernel_size != len(image):
    raise RuntimeError(f"boot v4 信息不符: header={header_version} ramdisk={ramdisk_size} ksize={kernel_size} img={len(image)}")
if boot[4096:4096 + len(image)] != image:
    raise RuntimeError("boot 内嵌内核与 Image 不一致")
print(f"boot: 100663296 B, header v4, ramdisk=0, kernel={kernel_size} B, 内嵌 Image 一致", flush=True)

stock_release = (HERE / "baseline/uname.txt").read_text(encoding="utf-8").strip()
m = re.search(rb"Linux version [^\x00\n]+", image)
if not m:
    raise RuntimeError("Image 内找不到 Linux version 字符串")
version_line = m.group(0).decode("utf-8", "replace")
if not version_line.startswith("Linux version 6.6.118-") or "(kleaf@build-host)" not in version_line:
    raise RuntimeError(f"版本串不符合预期: {version_line[:160]}")
if version_line.startswith("Linux version " + stock_release + " "):
    print("版本串: 与原厂逐字一致", flush=True)
else:
    print(f"版本串: 官方入口发布串（与原厂 {stock_release} 不同，按设计接受）: {version_line[:140]}", flush=True)

stock_der = kabi.pem_to_der(str(HERE / "baseline/stock_module_signing.pem"))
certs = [der for _, der in kabi.find_der_certs(image)]
if stock_der not in certs:
    raise RuntimeError(f"Image 未包含原厂模块签名证书（共 {len(certs)} 张）")
print(f"证书: Image 内置 {len(certs)} 张，原厂证书已包含", flush=True)

symvers = kabi.load_symvers(str(dist / "vmlinux.symvers"))
mods = kabi.load_modversions(str(HERE / "baseline/device_modversions.tsv"))
vmlinux = {s: v for s, v in mods.items() if v[1] == "-"}
bad = sorted(s for s in vmlinux if s in symvers and symvers[s][0] != vmlinux[s][0])
gone = sorted(s for s in vmlinux if s not in symvers)
print(f"手机模块依赖的 vmlinux 符号: 检查 {len(vmlinux)}，CRC 不一致 {len(bad)}，不存在 {len(gone)}", flush=True)
if bad or gone:
    raise RuntimeError("模块依赖符号不符: " + ", ".join((bad + gone)[:12]))

subprocess.run([sys.executable, str(HERE / "tools/gkilists.py"), str(dist / "Image"), str(out / "gki_lists")], check=True)
unp_path, pro_path = out / "gki_lists/unprotected.txt", out / "gki_lists/protected_exports.txt"
if not unp_path.is_file() or not pro_path.is_file():
    raise RuntimeError("保护表解析失败（gki_unprotected_symbols / protected_exports 缺失）")
unprotected = set(unp_path.read_text(encoding="utf-8").split())
protected = set(pro_path.read_text(encoding="utf-8").split())
signed = set((HERE / "baseline/signed_modules.txt").read_text(encoding="utf-8").split())
need = {s for s, (crc, provider, users) in mods.items()
        if (provider == "-" or provider in signed) and (users - signed)}
blocked = sorted(need - unprotected)
print(f"保护表: 非保护符号 {len(unprotected)}，受保护导出 {len(protected)}，未签名模块需要 {len(need)}，会被拒绝 {len(blocked)}", flush=True)
if not unprotected or not protected:
    raise RuntimeError("保护表为空：MODULE_SIG_PROTECT 实际未生效")
if blocked:
    raise RuntimeError(f"{len(blocked)} 个未签名模块需要的符号会被拒绝: " + ", ".join(blocked[:12]))

record = {
    "verdict": "PASS",
    "workflow_commit": os.environ.get("GITHUB_SHA"),
    "image_bytes": len(image),
    "boot_bytes": len(boot),
    "stock_cert_included": True,
    "cert_count": len(certs),
    "module_vmlinux_symbols": len(vmlinux),
    "crc_mismatch": len(bad),
    "missing": len(gone),
    "unprotected": len(unprotected),
    "protected": len(protected),
    "blocked": 0,
    "files": {},
}
for name in ("Image", "boot.img", "System.map", "vmlinux.symvers", "Module.symvers"):
    p = dist / name
    if p.is_file():
        record["files"][name] = {"bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
(out / "result.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(record["files"], ensure_ascii=False, indent=2), flush=True)
print("PASS: 官方入口 Droidspaces 构建产物通过全部产物级门禁", flush=True)
