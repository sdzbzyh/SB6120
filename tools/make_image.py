#!/usr/bin/env python3
"""
Build a complete 8 MB SB6120 flash image (for a SPI programmer) out of
a factory dump plus a modified root filesystem.

    python3 tools/make_image.py \
        --base SB6120.bin \
        --rootfs /tmp/rfs \
        --script extracted/ubfi1/script.txt \
        --zImage extracted/ubfi1/zImage \
        --slot 1 --actimage 1 \
        --out firmware/sb6120-web-1.0.6.14.bin

A ready-made SquashFS image can be spliced in instead of packing a directory
(--rootfs-sqfs).  That is what the released images do: they use the reference
mksquashfs 3.3 (sqlzma/grml LZMA) in big-endian mode, see
tools/build-mksquashfs.sh.

What it does:

  1. packs <rootfs> into a SquashFS 3.1 image (tools/sqfs3_pack.py), or takes
     <rootfs-sqfs> as-is
  2. wraps kernel + rootfs into a UBFI (tools/ubfi_tool.py)
  3. copies <base>, writes the UBFI into UBFI1/UBFI2 (0x40000 / 0x3F0000),
     0xFF-pads the rest of that slot and leaves every other region byte-for-byte
     identical (U-Boot, nvram, the other slot, unused space)
  4. sets ACTIMAGE in both env copies with a correct CRC (tools/env_tool.py)
  5. verifies the result (slot size, env CRC, UBFI header CRCs, untouched areas)

Nothing outside the target slot and the two env copies is modified.
"""
import argparse
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import env_tool  # noqa: E402

SLOTS = {1: (0x040000, 0x3B0000), 2: (0x3F0000, 0x3B0000)}
FLASH = 0x800000


def run(cmd):
    sys.stderr.write("+ %s\n" % " ".join(cmd))
    subprocess.run(cmd, check=True)


def uimage_crcs(blob, off):
    """return (hcrc_ok, dcrc_ok, size) for the uImage at blob[off:]"""
    h = bytearray(blob[off:off + 64])
    if len(h) < 64 or struct.unpack(">I", h[0:4])[0] != 0x27051956:
        return False, False, 0
    hcrc = struct.unpack(">I", h[4:8])[0]
    size = struct.unpack(">I", h[12:16])[0]
    dcrc = struct.unpack(">I", h[24:28])[0]
    h[4:8] = b"\0\0\0\0"
    ok_h = (zlib.crc32(bytes(h)) & 0xFFFFFFFF) == hcrc
    ok_d = (zlib.crc32(blob[off + 64:off + 64 + size]) & 0xFFFFFFFF) == dcrc
    return ok_h, ok_d, size


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True, help="factory 8 MB dump (skeleton)")
    ap.add_argument("--rootfs", help="root filesystem directory to pack")
    ap.add_argument("--rootfs-sqfs",
                    help="prebuilt SquashFS 3.1 image (overrides --rootfs)")
    ap.add_argument("--script", required=True, help="boot script (from the slot)")
    ap.add_argument("--zImage", required=True, help="kernel zImage (from the slot)")
    ap.add_argument("--slot", type=int, default=1, choices=[1, 2])
    ap.add_argument("--actimage", type=int, default=None,
                    help="ACTIMAGE to store (default: same as --slot)")
    ap.add_argument("--mkfs-time", type=int, default=1394099822,
                    help="squashfs timestamp (default: factory value)")
    ap.add_argument("--env", action="append", default=[],
                    help="extra KEY=VALUE to store in env (repeatable)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    if not a.rootfs and not a.rootfs_sqfs:
        ap.error("one of --rootfs / --rootfs-sqfs is required")

    act = a.slot if a.actimage is None else a.actimage
    slot_off, slot_size = SLOTS[a.slot]

    tmp = tempfile.mkdtemp(prefix="sb6120img-")
    sqfs = os.path.join(tmp, "rootfs.sqfs")
    ubfi_path = os.path.join(tmp, "puma5_ubfi")

    # 1. squashfs
    if a.rootfs_sqfs:
        shutil.copyfile(a.rootfs_sqfs, sqfs)
        sys.stderr.write("+ use prebuilt squashfs %s\n" % a.rootfs_sqfs)
    else:
        run([sys.executable, os.path.join(HERE, "sqfs3_pack.py"), a.rootfs,
             sqfs, "--mkfs-time", str(a.mkfs_time)])
    fs_size = os.path.getsize(sqfs)

    # 2. UBFI
    run([sys.executable, os.path.join(HERE, "ubfi_tool.py"), "pack",
         a.script, a.zImage, sqfs, ubfi_path, str(a.mkfs_time)])
    ubfi = open(ubfi_path, "rb").read()
    if len(ubfi) > slot_size:
        sys.exit("UBFI is %d bytes, slot holds %d" % (len(ubfi), slot_size))

    # 3. splice into the base dump
    img = bytearray(open(a.base, "rb").read())
    if len(img) != FLASH:
        sys.exit("base image is %d bytes, expected %d (8 MB)" % (len(img), FLASH))
    before = bytes(img)
    img[slot_off:slot_off + slot_size] = b"\xff" * slot_size
    img[slot_off:slot_off + len(ubfi)] = ubfi

    # 4. env
    env_blocks = []
    for off in env_tool.PARTS:
        blk = bytearray(img[off:off + env_tool.ENV_SIZE])
        ok = env_tool.check(blk)
        variables = env_tool.parse(blk)
        if not ok:
            sys.stderr.write("warning: env at %#x had a bad CRC\n" % off)
        variables["ACTIMAGE"] = str(act)
        for kv in a.env:
            k, _, v = kv.partition("=")
            variables[k] = v
        new = env_tool.build(variables, blk[4])
        img[off:off + env_tool.ENV_SIZE] = new
        env_blocks.append((off, blk[4], struct.unpack(">I", new[0:4])[0]))

    # 5. verify
    checks = []
    ok_h, ok_d, size = uimage_crcs(img, slot_off)
    checks.append(("uImage#1 header CRC", ok_h))
    checks.append(("uImage#1 data CRC", ok_d))
    ok_h2, ok_d2, size2 = uimage_crcs(img, slot_off + 64 + size)
    checks.append(("uImage#2 header CRC", ok_h2))
    checks.append(("uImage#2 data CRC", ok_d2))
    k, f, z = struct.unpack(">III", img[slot_off + 64 + size + 64:
                                       slot_off + 64 + size + 64 + 12])
    checks.append(("UBFI length table", k + f + 12 == size2 and k > 0 and f > 0))
    checks.append(("kernel fits slot", 64 + size + 64 + size2 <= slot_size))
    rootfs_at = slot_off + 64 + size + 76 + k      # hdr1 + pay1 + hdr2 + table + kernel
    checks.append(("squashfs magic", bytes(img[rootfs_at:rootfs_at + 4]) == b"qshs"))
    for off, flags, crc in env_blocks:
        blk = img[off:off + env_tool.ENV_SIZE]
        checks.append(("env @%#x crc" % off,
                       struct.unpack(">I", blk[0:4])[0] ==
                       (zlib.crc32(blk[5:env_tool.ENV_SIZE]) & 0xFFFFFFFF)))
    # flags 字节跟着 base 走（原厂 dump 是 env1=0/env2=1，但真机上的 env1 可能因为
    # 被 U-Boot 重写过而是 1）。这里只要求"和 base 一致"，不能写死成 0 ——
    # 以前这条对真机 dump 是误报（docs §39：真机 dump 的 env1 flags=1）。
    checks.append(("env flags preserved",
                   all(img[off + 4] == before[off + 4] for off, _f, _c in env_blocks)))
    # untouched regions: everything except the target slot and the two env blocks
    def untouched(lo, hi):
        return bytes(img[lo:hi]) == before[lo:hi]
    other = 3 - a.slot
    checks.append(("U-Boot region untouched", untouched(0, 0x20000)))
    checks.append(("other slot untouched",
                   untouched(SLOTS[other][0], SLOTS[other][0] + SLOTS[other][1])))
    checks.append(("nvram untouched", untouched(0x7B0000, FLASH)))
    checks.append(("slot tail 0xFF", set(img[slot_off + len(ubfi):
                                             slot_off + slot_size]) <= {0xFF}))

    print("\n=== build summary ===")
    print("rootfs      %d bytes (factory 2332672)" % fs_size)
    print("UBFI        %d bytes (slot %d, %.1f%% full)"
          % (len(ubfi), slot_size, 100.0 * len(ubfi) / slot_size))
    print("kernel      %d bytes / rootfs %d bytes" % (k, f))
    print("ACTIMAGE    %d (slot %d)" % (act, a.slot))
    for off, flags, crc in env_blocks:
        print("env @%#06x   flags=%d crc=%08x" % (off, flags, crc))

    bad = 0
    for name, res in checks:
        print("  [%s] %s" % ("ok " if res else "FAIL", name))
        bad += 0 if res else 1

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    open(a.out, "wb").write(img)
    digest = hashlib.sha256(img).hexdigest()
    print("wrote %s (%d bytes)\nsha256 %s" % (a.out, len(img), digest))
    open(a.out + ".sha256", "w").write("%s  %s\n" % (digest, os.path.basename(a.out)))
    if bad:
        sys.exit("%d check(s) failed" % bad)


if __name__ == "__main__":
    main()
