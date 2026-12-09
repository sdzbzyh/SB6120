#!/usr/bin/env python3
"""
U-Boot environment editor for the SB6120 flash layout.

On this board each env partition is 64 KB:

    u32 crc (big endian) | u8 flags | "k=v\\0k=v\\0...\\0" + zero padding

and crc = crc32(bytes[5 .. 0x10000]) -- verified against both factory copies
in SB6120.bin.  The flags byte differs per copy (env1 = 0, env2 = 1) and is
preserved.

    ./env_tool.py list <flash.bin>
    ./env_tool.py get  <flash.bin> ACTIMAGE
    ./env_tool.py set  <flash.bin> ACTIMAGE 1
    ./env_tool.py set  <flash.bin> ACTIMAGE 1 -o out.bin

Both copies are rewritten (unless --one), so U-Boot's fallback stays valid.
"""
import argparse
import shutil
import struct
import sys
import zlib

ENV_SIZE = 0x10000
HDR = 5
PARTS = (0x20000, 0x30000)          # env1, env2


def crc_of(blk):
    return zlib.crc32(blk[HDR:ENV_SIZE]) & 0xFFFFFFFF


def check(blk):
    return struct.unpack(">I", blk[0:4])[0] == crc_of(blk)


def parse(blk):
    end = blk.find(b"\x00\x00", HDR)
    body = blk[HDR:end if end > 0 else ENV_SIZE]
    out = {}
    for item in body.split(b"\x00"):
        if not item:
            continue
        k, _, v = item.partition(b"=")
        out[k.decode("latin1")] = v.decode("latin1")
    return out


def build(vars_, flags):
    body = bytearray()
    for k, v in vars_.items():
        body += k.encode("latin1") + b"=" + v.encode("latin1") + b"\x00"
    body += b"\x00"
    blk = bytearray(ENV_SIZE)
    blk[4] = flags
    blk[HDR:HDR + len(body)] = body
    struct.pack_into(">I", blk, 0, crc_of(blk))
    return blk


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "get", "set", "unset"])
    ap.add_argument("image")
    ap.add_argument("key", nargs="?")
    ap.add_argument("value", nargs="?")
    ap.add_argument("-o", "--out")
    ap.add_argument("--one", action="store_true", help="only rewrite env1")
    a = ap.parse_args()

    img = bytearray(open(a.image, "rb").read())
    blocks = []
    for off in PARTS:
        blk = bytearray(img[off:off + ENV_SIZE])
        if len(blk) != ENV_SIZE:
            sys.exit("image too small for env at %#x" % off)
        blocks.append(blk)

    ok = [check(b) for b in blocks]
    print("env1 crc %s, env2 crc %s" % ("ok" if ok[0] else "BAD",
                                        "ok" if ok[1] else "BAD"),
          file=sys.stderr)

    variables = parse(blocks[0])

    if a.cmd == "list":
        for k, v in variables.items():
            print("%s=%s" % (k, v))
        return
    if a.cmd == "get":
        print(variables.get(a.key, ""))
        return
    if a.cmd == "set":
        if a.value is None:
            sys.exit("set needs <key> <value>")
        variables[a.key] = a.value
    else:
        variables.pop(a.key, None)

    targets = 1 if a.one else len(PARTS)
    for i in range(targets):
        flags = blocks[i][4]                     # keep each copy's flag byte
        new = build(variables, flags)
        img[PARTS[i]:PARTS[i] + ENV_SIZE] = new
        print("wrote env%d at %#x (flags=%d, crc=%08x)"
              % (i + 1, PARTS[i], flags, struct.unpack(">I", new[0:4])[0]),
              file=sys.stderr)

    out = a.out or a.image
    if out == a.image:
        shutil.copyfile(a.image, a.image + ".bak")
    open(out, "wb").write(img)
    print("saved %s" % out, file=sys.stderr)


if __name__ == "__main__":
    main()
