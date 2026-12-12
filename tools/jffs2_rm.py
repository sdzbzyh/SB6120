#!/usr/bin/env python3
"""
从 jffs2 镜像里"删掉"一个名字 —— 只往擦除块的空白（0xFF）处追加一个
ino=0 的删除型 dirent 节点，**不改动任何已有字节**。这正是内核
jffs2_do_unlink() 的做法（version+1，ino=0）。

    ./jffs2_rm.py <jffs2.bin> <name> [--dry-run]

安全性：
  * 只写入原本是 0xFF 的空白；
  * 追加点就是扫描时遇到的第一个 0xFF，jffs2 重挂载时按顺序扫过去一定能看到；
  * 万一节点写坏了，jffs2 会在那里停下、保留它之前的所有内容 —— 等于没删，
    不会破坏已有的文件数据。
"""
import argparse
import struct
import sys
import zlib

JFFS2_MAGIC = 0x1985
JFFS2_DIRENT = 0xE001
JFFS2_ERASEBLOCK = 0x10000   # S25FL064A 的扇区大小（0x2003 cleanmarker 就在 0x10000 处）


def crc32(b):
    return zlib.crc32(b) & 0xFFFFFFFF


def pad4(n):
    return (n + 3) & ~3


def walk(blk, base=0):
    """按顺序走这个擦除块里的节点，返回 (节点列表, 第一个 0xFF 偏移)。"""
    nodes = []
    off = 0
    if blk[0:2] != b"\x19\x85":          # 全空块
        return nodes, 0
    while off + 12 <= len(blk):
        magic, nodetype, totlen, hcrc = struct.unpack(">HHII", blk[off:off + 12])
        if magic != JFFS2_MAGIC:
            break
        if totlen <= 0 or off + totlen > len(blk):
            break
        nodes.append((off, nodetype, totlen))
        off += pad4(totlen)
    return nodes, off


def find_name(img, name):
    """返回最后一个 (节点起点, version, ino) 以及所在擦除块。"""
    best = None
    for eb in range(len(img) // JFFS2_ERASEBLOCK):
        blk = img[eb * JFFS2_ERASEBLOCK:(eb + 1) * JFFS2_ERASEBLOCK]
        nodes, _ = walk(blk)
        for off, nodetype, totlen in nodes:
            if nodetype != JFFS2_DIRENT or totlen < 40:
                continue
            nsize = blk[off + 28]
            if blk[off + 40:off + 40 + nsize] != name:
                continue
            ver, ino = struct.unpack(">II", blk[off + 16:off + 24])
            if best is None or ver > best[1]:
                best = (eb * JFFS2_ERASEBLOCK + off, ver, ino, eb)
    return best


def build_delete_dirent(pino, version, nsize, typ, name, mctime=0):
    totlen = 40 + nsize
    padded = bytearray(pad4(totlen))
    struct.pack_into(">HHI", padded, 0, JFFS2_MAGIC, JFFS2_DIRENT, totlen)
    struct.pack_into(">I", padded, 12, pino)
    struct.pack_into(">I", padded, 16, version)
    struct.pack_into(">I", padded, 20, 0)          # ino = 0 → 删除
    struct.pack_into(">I", padded, 24, mctime)
    padded[28] = nsize
    padded[29] = typ
    padded[40:40 + nsize] = name
    struct.pack_into(">I", padded, 32, crc32(bytes(padded[12:40])))   # node_crc
    struct.pack_into(">I", padded, 36, crc32(name))                   # name_crc
    struct.pack_into(">I", padded, 8, crc32(bytes(padded[0:8])))      # hdr_crc
    return bytes(padded)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("name")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    img = bytearray(open(a.image, "rb").read())
    name = a.name.encode()

    hit = find_name(img, name)
    if not hit:
        print(f"没找到 {a.name} —— 不用删")
        return
    off, ver, ino, eb = hit
    if ino == 0:
        print(f"{a.name} 已经是删除状态（version {ver}）")
        return
    print(f"找到 {a.name}: 节点 0x{off:x}, version={ver}, ino={ino}, 在擦除块 #{eb}")

    eb_start = eb * JFFS2_ERASEBLOCK
    blk = img[eb_start:eb_start + JFFS2_ERASEBLOCK]
    _, free = walk(blk)
    if set(blk[free:]) != {0xFF}:
        print(f"擦除块 #{eb} 偏移 0x{free:x} 之后不是干净的 0xFF，放弃", file=sys.stderr)
        sys.exit(1)

    node = build_delete_dirent(
        pino=struct.unpack(">I", blk[(off - eb_start) + 12:(off - eb_start) + 16])[0],
        version=ver + 1,
        nsize=len(name),
        typ=blk[(off - eb_start) + 29],
        name=name,
    )
    if free + len(node) > JFFS2_ERASEBLOCK:
        print("擦除块放不下了", file=sys.stderr)
        sys.exit(1)
    print(f"追加删除节点 {len(node)} B 到 0x{eb_start + free:x}（块内 0x{free:x}）")
    if a.dry_run:
        return
    img[eb_start + free:eb_start + free + len(node)] = node
    open(a.image, "wb").write(img)

    # 回读自检：重新扫一遍，确认这个名字的最新记录已是 ino=0
    chk = bytearray(open(a.image, "rb").read())
    off2, ver2, ino2, eb2 = find_name(chk, name)
    print(f"回读: version={ver2} ino={ino2}  ->  {'删除生效 ✓' if ino2 == 0 else '失败 ✗'}")


if __name__ == "__main__":
    main()
