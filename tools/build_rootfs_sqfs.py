#!/usr/bin/env python3
"""
Pack a root filesystem tree into the big-endian SquashFS 3.1 + LZMA image that
the stock SB6120 kernel (2.6.18_pro500, squashfs 3.3 + sqlzma) mounts.

    python3 tools/build_rootfs_sqfs.py <tree> <out.sqfs> \
        [--mksquashfs PATH] [--mkfs-time SEC] [--keep-tmp]

The packer is the reference implementation (mksquashfs 3.3, sqlzma/grml LZMA,
see tools/build-mksquashfs.sh), run with `-be -all-root -b 131072`.  Everything
that is still derived from the SB6120 image of the current working tree is done
here, so the result is exactly what the board expects:

  * big endian, magic 'qshs' (SQUASHFS_MAGIC_LZMA), 128 KiB blocks, LZMA alone
    framed blocks (13-byte header), fragments, exportable (flags 0x80; the
    factory image sets 0xc0 because it also dropped duplicate files - the kernel
    ignores that bit);
  * device nodes: tools/sqfs3_extract.py writes unprivileged-safe placeholders
    ("type=chr mode=0644 rdev=0x501" in a file called console.dev), which are
    turned back into real character/block devices before packing (needs root or
    sudo for mknod);
  * mksquashfs runs single threaded with -no-duplicates and mkfs_time is forced
    to a fixed value (default: the factory image's 1394099822) by patching the
    4-byte field at offset 0x27; two runs on the same tree are then
    byte-identical.
"""
import argparse
import hashlib
import os
import shutil
import stat
import struct
import subprocess
import sys
import tempfile

MAGIC = 0x71736873          # 'qshs' == SQUASHFS_MAGIC_LZMA
MKFS_TIME_OFF = 0x27
FACTORY_MKFS_TIME = 1394099822


def is_placeholder(path):
    if not path.endswith(".dev"):
        return None
    try:
        kv = dict(x.split("=", 1) for x in open(path).read().split())
    except Exception:
        return None
    if kv.get("type") not in ("chr", "blk") or "rdev" not in kv:
        return None
    return kv


def makedev(rdev):
    # squashfs stores the old 16 bit dev_t: major<<8 | minor
    return (rdev >> 8) & 0xFF, rdev & 0xFF


def materialise_devices(tree):
    """Replace *.dev placeholders by real device nodes (needs privilege)."""
    done = 0
    for root, _dirs, files in os.walk(tree):
        for name in files:
            path = os.path.join(root, name)
            kv = is_placeholder(path)
            if not kv:
                continue
            target = path[:-4]
            major, minor = makedev(int(kv["rdev"], 0))
            mode = int(kv.get("mode", "0644"), 8)
            kind = "c" if kv["type"] == "chr" else "b"
            itype = stat.S_IFCHR if kind == "c" else stat.S_IFBLK
            # mknod() stamps the new node with the current time; carry the
            # placeholder's timestamp over so the build stays reproducible
            ts = os.stat(path).st_mtime
            os.unlink(path)
            try:
                os.mknod(target, itype | mode, os.makedev(major, minor))
            except PermissionError:
                # unprivileged: ask sudo for the one operation that needs it
                subprocess.run(["sudo", "mknod", "-m", "%04o" % mode, target,
                                kind, str(major), str(minor)], check=True)
            try:
                os.utime(target, (ts, ts))
            except PermissionError:
                subprocess.run(["sudo", "touch", "-d", "@%d" % int(ts), target],
                               check=True)
            done += 1
    return done


def restore_dir_times(src, work):
    """Give every directory the timestamp of its counterpart in the source.

    Creating device nodes touches the mtime of their parent directories, which
    would otherwise leak the build time into two directory inodes.
    """
    for root, _dirs, _files in os.walk(work):
        rel = os.path.relpath(root, work)
        ref = src if rel == "." else os.path.join(src, rel)
        st = os.stat(ref)
        os.utime(root, (st.st_atime, st.st_mtime))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tree")
    ap.add_argument("out")
    ap.add_argument("--mksquashfs", default=os.environ.get("MKSQUASHFS",
                                                           "mksquashfs"))
    ap.add_argument("--mkfs-time", type=int, default=FACTORY_MKFS_TIME)
    ap.add_argument("--keep-tmp", action="store_true")
    a = ap.parse_args()

    tmp = tempfile.mkdtemp(prefix="sb6120-rfs-")
    work = os.path.join(tmp, "rootfs")
    shutil.copytree(a.tree, work, symlinks=True)

    ndev = materialise_devices(work)
    restore_dir_times(a.tree, work)

    # -no-duplicates keeps the build byte-reproducible: with duplicate
    # detection on, which of two identical files owns the shared inode depends
    # on hash iteration order.  The kernel never looks at SQUASHFS_DUPLICATE,
    # so the only difference is the flags bit (0x80 instead of 0xc0).
    cmd = [a.mksquashfs, work, a.out, "-b", "131072", "-noappend",
           "-all-root", "-be", "-processors", "1", "-no-duplicates"]
    sys.stderr.write("+ %s\n" % " ".join(cmd))
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)

    with open(a.out, "r+b") as f:
        f.seek(MKFS_TIME_OFF)
        f.write(struct.pack(">I", a.mkfs_time & 0xFFFFFFFF))

    data = open(a.out, "rb").read(0x77)
    magic = struct.unpack_from(">I", data, 0)[0]
    if magic != MAGIC:
        sys.exit("bad magic %#x in %s" % (magic, a.out))
    bytes_used = struct.unpack_from(">Q", data, 0x3F)[0]
    fragments = struct.unpack_from(">I", data, 0x37)[0]
    inodes = struct.unpack_from(">I", data, 4)[0]

    size = os.path.getsize(a.out)
    print("packed %s: %d bytes, %d inodes, %d fragments, bytes_used %#x, "
          "%d device node(s)" % (a.out, size, inodes, fragments, bytes_used,
                                 ndev))
    print("sha256 %s" % hashlib.sha256(open(a.out, "rb").read()).hexdigest())

    if not a.keep_tmp:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
