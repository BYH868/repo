#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_repo.py —— 自动为 Sileo 源生成索引

放在仓库根目录的 scripts/ 下，由 GitHub Actions 自动调用。
也可以在本机手动运行：python3 scripts/build_repo.py

做三件事：
1. 把中文/非 ASCII 文件名规范成 包名_版本_架构.deb（中文名 URL 编码易导致 Sileo 下载失败）
2. 纯资源包（内部没有可执行文件）若架构是 iphoneos-arm / iphoneos-arm64，
   自动改成 iphoneos-arm64e（roothide 环境要求），避免 Sileo 判定不兼容
3. 重建 Packages / Packages.bz2 / Packages.gz / Release（含 MD5 与 SHA256）
"""
import os
import re
import io
import sys
import shutil
import hashlib
import bz2
import gzip
import tarfile
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEBS = os.path.join(ROOT, "debs")

ORIGIN = "堆堆 的源"
DESCRIPTION = "堆堆 的个人 Sileo 源"
ARCHITECTURES = "iphoneos-arm iphoneos-arm64 iphoneos-arm64e"
TARGET_ARCH = "iphoneos-arm64e"

log = lambda *a: print(*a, flush=True)


def run(args, **kw):
    return subprocess.check_output(args, **kw)


def read_control(path):
    """读取 deb 的 control。

    有些包（如 byg.iosios.net 系列）在归档里把 control 的权限设成 000，
    ``dpkg-deb -I`` 在普通用户下会 Permission denied（GitHub Actions 即如此）。
    这里直接从 control.tar.* 里按成员名读取内容，不经过文件系统权限，更稳。
    """
    try:
        ctrl_tar = run(["dpkg-deb", "--ctrl-tarfile", path])
        with tarfile.open(fileobj=io.BytesIO(ctrl_tar), mode="r:*") as tf:
            for member in tf.getmembers():
                base = os.path.basename(member.name)
                if base == "control" and member.isfile():
                    f = tf.extractfile(member)
                    return f.read().decode("utf-8", "replace") if f else ""
    except Exception:
        pass
    # 兜底：仍尝试 dpkg-deb
    return run(["dpkg-deb", "-I", path, "control"]).decode("utf-8", "replace")


def field(control, name):
    m = re.search(r"(?m)^%s:\s*(.+)$" % re.escape(name), control)
    return m.group(1).strip() if m else ""


def has_executable(path):
    out = run(["dpkg-deb", "-c", path]).decode("utf-8", "replace")
    return any(l.startswith("-rwx") for l in out.split("\n"))


def repack_with_arch(path, new_arch):
    tmp = tempfile.mkdtemp(prefix="repack-")
    try:
        run(["dpkg-deb", "-R", path, tmp])
        ctrl = os.path.join(tmp, "DEBIAN", "control")
        s = open(ctrl, encoding="utf-8").read()
        s2 = re.sub(r"(?m)^Architecture:.*$", "Architecture: " + new_arch, s)
        if s2 == s:
            s2 = s.rstrip("\n") + "\nArchitecture: " + new_arch + "\n"
        open(ctrl, "w", encoding="utf-8").write(s2)
        os.remove(path)
        run(["dpkg-deb", "--root-owner-group", "-Z", "gzip", "-b", tmp, path])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def safe_filename(pkg, ver, arch):
    def clean(x):
        x = re.sub(r"[^A-Za-z0-9.+~_-]", "_", x)
        return x or "pkg"
    return "%s_%s_%s.deb" % (clean(pkg), clean(ver), clean(arch))


def normalize_debs():
    """规范文件名 + 修正纯资源包的架构"""
    for fn in sorted(os.listdir(DEBS)):
        if not fn.endswith(".deb"):
            continue
        path = os.path.join(DEBS, fn)
        ctrl = read_control(path)
        pkg, ver, arch = field(ctrl, "Package"), field(ctrl, "Version"), field(ctrl, "Architecture")

        if arch in ("iphoneos-arm", "iphoneos-arm64") and not has_executable(path):
            log("  架构修正: %s  %s -> %s（纯资源包）" % (fn, arch, TARGET_ARCH))
            repack_with_arch(path, TARGET_ARCH)
            ctrl = read_control(path)
            arch = field(ctrl, "Architecture")

        if not fn.isascii():
            new_fn = safe_filename(pkg, ver, arch)
            new_path = os.path.join(DEBS, new_fn)
            if os.path.abspath(new_path) != os.path.abspath(path):
                log("  重命名: %s -> %s" % (fn, new_fn))
                if os.path.exists(new_path):
                    os.remove(path)
                else:
                    os.rename(path, new_path)


def build_index():
    entries = []
    for fn in sorted(os.listdir(DEBS)):
        if not fn.endswith(".deb"):
            continue
        path = os.path.join(DEBS, fn)
        ctrl = read_control(path)
        lines = [l.rstrip("\r") for l in ctrl.split("\n")]
        while lines and not lines[-1].strip():
            lines.pop()
        raw = open(path, "rb").read()
        lines += [
            "Filename: debs/" + fn,
            "Size: %d" % len(raw),
            "MD5sum: " + hashlib.md5(raw).hexdigest(),
            "SHA1: " + hashlib.sha1(raw).hexdigest(),
            "SHA256: " + hashlib.sha256(raw).hexdigest(),
        ]
        entries.append("\n".join(lines))
        log("  收录: %-34s %-8s %-18s %d B" % (
            field(ctrl, "Package"), field(ctrl, "Version"), field(ctrl, "Architecture"), len(raw)))

    if not entries:
        log("  debs/ 里没有 .deb，索引将为空")

    text = "\n\n".join(entries) + "\n"
    blob = text.encode("utf-8")
    open(os.path.join(ROOT, "Packages"), "wb").write(blob)
    open(os.path.join(ROOT, "Packages.bz2"), "wb").write(bz2.compress(blob, 9))
    open(os.path.join(ROOT, "Packages.gz"), "wb").write(gzip.compress(blob, 9, mtime=0))

    rel = [
        "Origin: " + ORIGIN,
        "Label: " + ORIGIN,
        "Suite: stable",
        "Version: 1.0",
        "Codename: ios",
        "Architectures: " + ARCHITECTURES,
        "Components: main",
        "Description: " + DESCRIPTION,
        "MD5Sum:",
    ]
    names = ("Packages", "Packages.bz2", "Packages.gz")
    for n in names:
        d = open(os.path.join(ROOT, n), "rb").read()
        rel.append(" %s %d %s" % (hashlib.md5(d).hexdigest(), len(d), n))
    rel.append("SHA256:")
    for n in names:
        d = open(os.path.join(ROOT, n), "rb").read()
        rel.append(" %s %d %s" % (hashlib.sha256(d).hexdigest(), len(d), n))
    open(os.path.join(ROOT, "Release"), "wb").write(("\n".join(rel) + "\n").encode("utf-8"))
    log("索引完成，共 %d 个包" % len(entries))


def main():
    if not os.path.isdir(DEBS):
        log("错误：找不到 debs 目录 %s" % DEBS)
        return 1
    log("== 规范化 ==")
    normalize_debs()
    log("== 生成索引 ==")
    build_index()
    return 0


if __name__ == "__main__":
    sys.exit(main())
