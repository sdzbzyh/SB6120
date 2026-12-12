#!/usr/bin/env python3
"""
把一段文本打包成 U-Boot 能 autoscr 的脚本镜像（legacy 64 字节头）。

本机没有 mkimage，所以按 U-Boot 1.2.0 的格式自己拼：
  0x00 magic 0x27051956 | 0x04 hcrc | 0x08 time | 0x0c size
  0x10 load | 0x14 ep | 0x18 dcrc | 0x1c os/arch/type/comp
  0x20 name[32]
hcrc 用「hcrc 字段置 0」后的 64 字节头计算，dcrc 对脚本正文计算；
正文必须以 NUL 结尾（autoscr 会检查）。

    ./mkscript.py recovery.txt -o firmware/recovery.scr
"""
import argparse
import struct
import time
import zlib

IH_MAGIC = 0x27051956
IH_OS_LINUX = 5
IH_ARCH_ARM = 2
IH_TYPE_SCRIPT = 6
IH_COMP_NONE = 0


def crc32(b):
    return zlib.crc32(b) & 0xFFFFFFFF


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("text")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("-n", "--name", default="recovery.scr")
    a = ap.parse_args()

    data = open(a.text, "rb").read()
    if not data.endswith(b"\x00"):
        data += b"\x00"

    hdr = struct.pack(
        ">7I4B32s",
        IH_MAGIC, 0, int(time.time()), len(data),
        0, 0, crc32(data),
        IH_OS_LINUX, IH_ARCH_ARM, IH_TYPE_SCRIPT, IH_COMP_NONE,
        a.name.encode()[:32].ljust(32, b"\x00"),
    )
    assert len(hdr) == 64
    hdr = hdr[:4] + struct.pack(">I", crc32(hdr)) + hdr[8:]

    out = hdr + data
    open(a.out, "wb").write(out)
    print(f"{a.out}: {len(out):,} B (头 64 + 正文 {len(data):,})  sha256={__import__('hashlib').sha256(out).hexdigest()[:16]}…")


if __name__ == "__main__":
    main()
