#!/usr/bin/env python3
"""
用一台机器的整片 dump 当底子，拼出可烧的 8 MB 成品镜像。

设计原则（对齐项目的 fail-safe 要求）：
  * U-Boot 区原样保留，并在构建后逐字节校验 —— 这一轮不碰 bootloader；
  * nvram 区原样保留 —— 证书、配置全部继承，不重来；
  * 两个 UBFI 槽都写满（主 + 备用），任一槽坏了 bootcmd 会自动切另一个；
  * env 两份都按同样的值重写并重算 CRC，U-Boot 的 fallback 副本保持有效；
  * 构建完做一次完整自检，任何一条不过就失败退出。

用法：
    ./build_fullflash.py --dump SB6120_r36.bin \
        --slot1 firmware/puma5_ubfi-1.0.6.15-r37.bin \
        --slot2 firmware/puma5_ubfi-1.0.6.15-r35.bin \
        --env ACTIMAGE=1 --env FORCE_RECOVERY=0 \
        -o firmware/sb6120-full-r38.bin
"""
import argparse
import hashlib
import os
import struct
import sys
import zlib

SIZE = 0x800000
UBOOT = (0x000000, 0x020000)
ENV = ((0x020000, 0x030000), (0x030000, 0x040000))
SLOT1 = (0x040000, 0x3F0000)
SLOT2 = (0x3F0000, 0x7A0000)
NVRAM = (0x7B0000, 0x800000)

ENV_SIZE = 0x10000
ENV_HDR = 5
UBOOT_MAGIC = 0x27051956


def die(msg):
    print("FAIL: " + msg, file=sys.stderr)
    sys.exit(1)


def env_crc(blk):
    return zlib.crc32(blk[ENV_HDR:ENV_SIZE]) & 0xFFFFFFFF


def env_parse(blk):
    if struct.unpack(">I", blk[0:4])[0] != env_crc(blk):
        die("env 区 CRC 不对，dump 可能不完整")
    end = blk.find(b"\x00\x00", ENV_HDR)
    body = blk[ENV_HDR:end if end > 0 else ENV_SIZE]
    out = {}
    for item in body.split(b"\x00"):
        if item:
            k, _, v = item.partition(b"=")
            out[k.decode("latin1")] = v.decode("latin1")
    return out


def env_build(vars_, flags, old_blk):
    """保持原有键顺序，新键追加，然后重算 CRC。"""
    body = bytearray()
    for k, v in vars_.items():
        body += k.encode("latin1") + b"=" + v.encode("latin1") + b"\x00"
    body += b"\x00"
    if ENV_HDR + len(body) > ENV_SIZE:
        die("env 装不下了")
    blk = bytearray(ENV_SIZE)
    blk[:] = old_blk[:]          # 继承 flags 等头部细节
    blk[ENV_HDR:] = b"\x00" * (ENV_SIZE - ENV_HDR)
    blk[ENV_HDR:ENV_HDR + len(body)] = body
    struct.pack_into(">I", blk, 0, env_crc(blk))
    return blk


def check_ubfi(path, slot):
    data = open(path, "rb").read()
    if len(data) < 64 or struct.unpack(">I", data[0:4])[0] != UBOOT_MAGIC:
        die(f"{path} 不是合法 U-Boot 镜像（magic 不对）")
    if len(data) > slot[1] - slot[0]:
        die(f"{path} 有 {len(data):,} B，超过槽容量 {slot[1]-slot[0]:,} B")
    return data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", required=True)
    ap.add_argument("--slot1")
    ap.add_argument("--slot2")
    ap.add_argument("--keep-slot1", action="store_true",
                    help="不动槽1（配合 --slot1 缺省使用）")
    ap.add_argument("--env", action="append", default=[])
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--keep-env", action="store_true", help="不重写 env，只换 UBFI")
    a = ap.parse_args()

    img = bytearray(open(a.dump, "rb").read())
    if len(img) != SIZE:
        die(f"dump 大小是 {len(img):,}，不是 {SIZE:,}")

    orig_uboot = bytes(img[UBOOT[0]:UBOOT[1]])
    orig_nvram = bytes(img[NVRAM[0]:NVRAM[1]])

    # ---- env ----
    flags = [bytes(img[s:s + 1])[0] for s, _ in ENV]
    env = env_parse(bytes(img[ENV[0][0]:ENV[0][1]]))
    if not a.keep_env:
        for kv in a.env:
            k, _, v = kv.partition("=")
            env[k] = v
        for (s, e), fl in zip(ENV, flags):
            img[s:e] = env_build(env, fl, bytes(img[s:e]))

    # ---- 两个 UBFI 槽 ----
    for slot, path in ((SLOT1, a.slot1), (SLOT2, a.slot2)):
        if not path:
            continue
        data = check_ubfi(path, slot)
        img[slot[0]:slot[1]] = b"\xff" * (slot[1] - slot[0])
        img[slot[0]:slot[0] + len(data)] = data

    # ---- 自检 ----
    if bytes(img[UBOOT[0]:UBOOT[1]]) != orig_uboot:
        die("U-Boot 区被改动了（不应该）")
    if bytes(img[NVRAM[0]:NVRAM[1]]) != orig_nvram:
        die("nvram 区被改动了（不应该）")
    for (s, e) in ENV:
        blk = bytes(img[s:e])
        if struct.unpack(">I", blk[0:4])[0] != env_crc(blk):
            die(f"env@0x{s:x} CRC 校验失败")
    for slot, path in ((SLOT1, a.slot1), (SLOT2, a.slot2)):
        if not path:
            continue
        data = open(path, "rb").read()
        if bytes(img[slot[0]:slot[0] + len(data)]) != data:
            die(f"{path} 写入后回读不一致")

    out = bytes(img)
    open(a.out, "wb").write(out)
    h = hashlib.sha256(out).hexdigest()

    print(f"输出      {a.out}")
    print(f"大小      {len(out):,} B")
    print(f"sha256    {h}")
    print(f"U-Boot    0x000000-0x020000  原厂原样保留 ✓")
    print(f"env1/2    ACTIMAGE={env.get('ACTIMAGE')}  FORCE_RECOVERY={env.get('FORCE_RECOVERY')}  CRC ✓")
    if a.slot1:
        print(f"UBFI1     {os.path.basename(a.slot1)}  {os.path.getsize(a.slot1):,} B")
    else:
        print(f"UBFI1     原样保留（未改动）")
    if a.slot2:
        print(f"UBFI2     {os.path.basename(a.slot2)}  {os.path.getsize(a.slot2):,} B")
    else:
        print(f"UBFI2     原样保留（未改动）")
    print(f"nvram     0x7B0000-0x800000  {sum(1 for x in orig_nvram if x != 0xff):,} 个有效字节，原样保留 ✓")


if __name__ == "__main__":
    main()
