#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mkrepo.py —— 在 iPad 上为 Sileo 源生成索引
用法：把本脚本放在源根目录（与 debs/ 同级），debs/ 里放 .deb，然后运行
      python3 mkrepo.py
会生成：Packages、Packages.bz2、Packages.gz、Release
"""
import os, io, bz2, gzip, hashlib, tarfile

ROOT = os.path.dirname(os.path.abspath(__file__))
DEB_DIR = os.path.join(ROOT, "debs")

# ====== 这里改成你自己的信息 ======
INFO = {
    "Origin": "My Repo",
    "Label": "My Repo",
    "Suite": "stable",
    "Version": "1.0",
    "Codename": "ios",
    "Architectures": "iphoneos-arm iphoneos-arm64 iphoneos-arm64e",
    "Components": "main",
    "Description": "My personal Sileo repo",
}


def ar_members(path):
    """解析 .deb 的 ar 归档，逐个吐出 (成员名, 内容)"""
    with open(path, "rb") as f:
        if f.read(8) != b"!<arch>\n":
            return
        while True:
            hdr = f.read(60)
            if len(hdr) < 60:
                return
            name = hdr[:16].decode("utf-8", "replace").strip()
            size = int(hdr[48:58].decode("utf-8", "replace").strip())
            body = f.read(size)
            if size % 2 == 1:
                f.read(1)
            yield name.rstrip("/"), body


def control_of(path):
    """从 deb 里取出 DEBIAN/control 文本"""
    for name, body in ar_members(path):
        if name.startswith("control.tar"):
            try:
                with tarfile.open(fileobj=io.BytesIO(body), mode="r:*") as tf:
                    for m in tf.getmembers():
                        if m.name.lstrip("./") == "control":
                            return tf.extractfile(m).read().decode("utf-8", "replace")
            except Exception as e:
                print("  ! 无法解压 %s : %s" % (name, e))
    return None


def entry_of(path, rel):
    ctrl = control_of(path)
    if not ctrl:
        return None
    lines = [l.rstrip("\r") for l in ctrl.split("\n")]
    out = [l for l in lines if l.strip() and not l.lstrip().startswith("#")]
    raw = open(path, "rb").read()
    out.append("Filename: " + rel)
    out.append("Size: %d" % len(raw))
    out.append("MD5sum: " + hashlib.md5(raw).hexdigest())
    out.append("SHA256: " + hashlib.sha256(raw).hexdigest())
    return "\n".join(out)


def main():
    if not os.path.isdir(DEB_DIR):
        print("找不到 debs 目录，请先创建：mkdir debs")
        return
    entries = []
    for fn in sorted(os.listdir(DEB_DIR)):
        if not fn.lower().endswith(".deb"):
            continue
        e = entry_of(os.path.join(DEB_DIR, fn), "debs/" + fn)
        if e:
            entries.append(e)
            print("  + " + fn)
        else:
            print("  - 跳过（读不到 control）" + fn)
    text = "\n\n".join(entries) + ("\n" if entries else "")
    blob = text.encode("utf-8")

    with open(os.path.join(ROOT, "Packages"), "wb") as f:
        f.write(blob)
    with open(os.path.join(ROOT, "Packages.bz2"), "wb") as f:
        f.write(bz2.compress(blob, 9))
    with open(os.path.join(ROOT, "Packages.gz"), "wb") as f:
        f.write(gzip.compress(blob, 9, mtime=0))

    sums = []
    for name in ("Packages", "Packages.bz2", "Packages.gz"):
        p = os.path.join(ROOT, name)
        d = open(p, "rb").read()
        sums.append(" %s %d %s" % (hashlib.md5(d).hexdigest(), len(d), name))

    rel = []
    for k, v in INFO.items():
        rel.append("%s: %s" % (k, v))
    rel.append("MD5Sum:")
    rel.extend(sums)
    with open(os.path.join(ROOT, "Release"), "wb") as f:
        f.write(("\n".join(rel) + "\n").encode("utf-8"))

    print("完成：%d 个包，已生成 Packages / Packages.bz2 / Packages.gz / Release" % len(entries))


if __name__ == "__main__":
    main()
