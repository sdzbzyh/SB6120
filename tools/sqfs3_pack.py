#!/usr/bin/env python3
"""
SquashFS 3.1 (big-endian, per-block LZMA) **packer** for the SB6120 rootfs.

    *** DO NOT USE THIS TO PRODUCE SHIPPED IMAGES ***

    Images built with this packer are self-consistent (tools/sqfs3_extract.py
    reads them back perfectly) but the stock 2.6.18_pro500 kernel refused to
    mount one: "No filesystem could mount root, tried: squashfs" ->
    "Kernel panic - not syncing: VFS: Unable to mount root fs on
    unknown-block(31,6)", without printing a single SQUASHFS error.
    Released images are therefore packed with the reference implementation the
    kernel itself is built from (squashfs 3.3 + sqlzma LZMA, big endian):
    see tools/build-mksquashfs.sh and tools/build_rootfs_sqfs.py.
    Kept for round-trip tooling and format experiments.

Inverse of tools/sqfs3_extract.py; produces an image the stock SB6120 kernel
(Linux 2.6.18_pro500, CONFIG_SQUASHFS_EMBEDDED + LZMA) can mount:

  * big-endian, magic renamed to 'qshs';
  * every data block and every metadata block is prefixed with a 13-byte
    .lzma ("LZMA_alone") header: props 0x5d (lc=3 lp=0 pb=2), dict 128 KiB,
    u64 little-endian uncompressed size;
  * metadata blocks are prefixed with a 16-bit BE size word (bit15 = stored).

File layout (same as the factory image):
    superblock (119 B) | data blocks | inode table | directory table |
    uid table | guid table

`.dev` placeholder files written by sqfs3_extract.py
("type=chr|blk mode=<oct> rdev=<hex>") are packed back into device inodes.

Usage:
    sqfs3_pack.py <dir> <out.sqfs> [--mkfs-time SEC] [--quiet]
"""
import lzma, os, stat, struct, sys, time

BLOCK = 1 << 17                      # 128 KiB, matches the factory image
DICT = 1 << 17
LC, LP, PB = 3, 0, 2
PROPS = (PB * 5 + LP) * 9 + LC       # 0x5d
MAX_META = 8192

T_DIR, T_FILE, T_SYMLINK, T_BLK, T_CHR, T_FIFO, T_SOCK = 1, 2, 3, 4, 5, 6, 7
DIRENT_TYPE = {T_DIR: 1, T_FILE: 2, T_SYMLINK: 3, T_BLK: 4, T_CHR: 5,
               T_FIFO: 6, T_SOCK: 7}


def lzma_block(data):
    """Compress one block and prepend the 13-byte LZMA_alone header."""
    filters = [{"id": lzma.FILTER_LZMA1, "lc": LC, "lp": LP, "pb": PB,
                "dict_size": DICT}]
    body = lzma.compress(bytes(data), format=lzma.FORMAT_RAW, filters=filters)
    return (bytes([PROPS]) + struct.pack("<I", DICT)
            + struct.pack("<Q", len(data)) + body)


class MetaOut:
    """Metadata table writer.

    A "reference" into a squashfs metadata table is
    (compressed offset of the metadata block, offset inside that block).
    Because blocks are only ever appended, the compressed offset of the open
    block is simply the size of all closed blocks, so refs can be handed out
    while writing.
    """

    def __init__(self):
        self.blocks = []                 # compressed block bodies
        self.closed = 0                  # compressed bytes of closed blocks
        self.cur = bytearray()

    def add(self, data):
        if len(self.cur) + len(data) > MAX_META:
            self._close()
        off = len(self.cur)
        self.cur += data
        return self.closed, off

    def _close(self):
        if not self.cur:
            return
        blob = lzma_block(self.cur)
        if len(blob) > 0x7FFF:
            raise SystemExit("metadata block >= 32K after compression")
        self.blocks.append(blob)
        self.closed += 2 + len(blob)
        self.cur = bytearray()

    def finish(self):
        self._close()
        return b"".join(struct.pack(">H", len(b)) + b for b in self.blocks)


class Node:
    def __init__(self, name, kind, mode=0, mtime=0):
        self.name = name
        self.kind = kind
        self.mode = mode
        self.mtime = mtime
        self.size = 0
        self.target = ""
        self.rdev = 0
        self.children = []
        self.inode_no = 0
        self.data_off = 0
        self.blocks = []


def read_dev_placeholder(path):
    try:
        kv = dict(x.split("=") for x in open(path).read().split())
        if kv.get("type") in ("chr", "blk") and "rdev" in kv:
            return (T_CHR if kv["type"] == "chr" else T_BLK), int(kv["rdev"], 16)
    except Exception:
        pass
    return None


def scan(path, name=""):
    st = os.lstat(path)
    mode, mtime = stat.S_IMODE(st.st_mode), int(st.st_mtime)
    if stat.S_ISDIR(st.st_mode):
        n = Node(name, T_DIR, mode, mtime)
        n.children = [scan(os.path.join(path, c), c) for c in sorted(os.listdir(path))]
        return n
    if stat.S_ISLNK(st.st_mode):
        n = Node(name, T_SYMLINK, mode, mtime)
        n.target = os.readlink(path)
        n.size = len(n.target)
        return n
    if stat.S_ISCHR(st.st_mode) or stat.S_ISBLK(st.st_mode):
        n = Node(name, T_CHR if stat.S_ISCHR(st.st_mode) else T_BLK, mode, mtime)
        n.rdev = st.st_rdev
        return n
    if stat.S_ISFIFO(st.st_mode):
        return Node(name, T_FIFO, mode, mtime)
    if name.endswith(".dev"):
        dev = read_dev_placeholder(path)
        if dev:
            kind, rdev = dev
            n = Node(name[:-4], kind, mode, mtime)
            n.rdev = rdev
            return n
    n = Node(name, T_FILE, mode, mtime)
    n.size = st.st_size
    return n


class Packer:
    def __init__(self, block_size=BLOCK):
        self.block_size = block_size
        self.data = bytearray()
        self.inodes = MetaOut()
        self.dirs = MetaOut()
        self.next_ino = 1
        self.ninodes = 0
        self.nfiles = 0
        self.ndirs = 0

    def _base(self, node, itype):
        node.inode_no = self.next_ino
        self.next_ino += 1
        self.ninodes += 1
        return struct.pack(">HBBII", (itype << 12) | (node.mode & 0xFFF),
                           0, 0, node.mtime & 0xFFFFFFFF, node.inode_no)

    def emit(self, node, path):
        """Post-order walk; returns the inode reference (block, offset)."""
        if node.kind == T_DIR:
            ents = bytearray()
            subdirs = 0
            for ch in node.children:
                cblk, coff = self.emit(ch, os.path.join(path, ch.name))
                name = ch.name.encode("latin1")
                if not name or len(name) > 256:
                    raise SystemExit("bad name %r" % ch.name)
                ents += struct.pack(">BI", 0, cblk)          # count=0 (1 entry)
                ents += struct.pack(">I", ch.inode_no)       # base inode number
                w = (((coff & 0x1FFF) << 27)
                     | ((DIRENT_TYPE[ch.kind] & 0x7) << 24)
                     | (((len(name) - 1) & 0xFF) << 16))     # inode delta = 0
                ents += w.to_bytes(5, "big") + name
                if ch.kind == T_DIR:
                    subdirs += 1
            dblk, doff = self.dirs.add(bytes(ents))
            body = self._base(node, T_DIR)
            body += struct.pack(">IIII",
                                2 + subdirs,                       # nlink
                                ((len(ents) & 0x7FFFF) << 13) | (doff & 0x1FFF),
                                dblk,                              # dir table block
                                node.inode_no)                     # parent (root=self)
            self.ndirs += 1
            return self.inodes.add(body)

        if node.kind == T_FILE:
            self.nfiles += 1
            with open(path, "rb") as f:
                payload = f.read()
            node.size = len(payload)
            if payload:
                node.data_off = 0x77 + len(self.data)
                for pos in range(0, len(payload), self.block_size):
                    blob = lzma_block(payload[pos:pos + self.block_size])
                    node.blocks.append(len(blob))
                    self.data += blob
            body = self._base(node, T_FILE)
            body += struct.pack(">QII", node.data_off, 0xFFFFFFFF, 0)
            body += struct.pack(">I", node.size)
            for sz in node.blocks:
                body += struct.pack(">I", sz)
            return self.inodes.add(body)

        if node.kind == T_SYMLINK:
            body = self._base(node, T_SYMLINK)
            tgt = node.target.encode("latin1")
            body += struct.pack(">IH", 1, len(tgt)) + tgt
            return self.inodes.add(body)

        if node.kind in (T_BLK, T_CHR):
            body = self._base(node, node.kind)
            body += struct.pack(">IH", 1, node.rdev & 0xFFFF)
            return self.inodes.add(body)

        body = self._base(node, node.kind)          # fifo / socket
        body += struct.pack(">I", 1)
        return self.inodes.add(body)


def pack(src, dst, mkfs_time=None, block_size=BLOCK, quiet=False):
    root = scan(src)
    p = Packer(block_size)
    root_ref = p.emit(root, src)
    inode_tab = p.inodes.finish()
    dir_tab = p.dirs.finish()
    data = bytes(p.data)

    inode_start = 0x77 + len(data)
    dir_start = inode_start + len(inode_tab)
    uid_start = dir_start + len(dir_tab)
    guid_start = uid_start + 4
    bytes_used = guid_start + 4

    sb = bytearray(0x77)
    struct.pack_into(">I", sb, 0x00, 0x71736873)              # 'qshs'
    struct.pack_into(">I", sb, 0x04, p.ninodes)
    struct.pack_into(">I", sb, 0x08, 0)                       # legacy fields
    struct.pack_into(">I", sb, 0x0c, 0)
    struct.pack_into(">I", sb, 0x10, 0)
    struct.pack_into(">I", sb, 0x14, 0)
    struct.pack_into(">I", sb, 0x18, 0)
    struct.pack_into(">HH", sb, 0x1c, 3, 1)                   # version 3.1
    struct.pack_into(">H", sb, 0x20, (block_size >> 16) & 0xFFFF)
    struct.pack_into(">H", sb, 0x22, block_size.bit_length() - 1)
    sb[0x24] = 0x00            # flags: compressed, no fragments, no export
    sb[0x25] = 1               # no_uids
    sb[0x26] = 1               # no_guids
    struct.pack_into(">I", sb, 0x27,
                     (mkfs_time if mkfs_time is not None else int(time.time())) & 0xFFFFFFFF)
    struct.pack_into(">Q", sb, 0x2b, (root_ref[0] << 16) | root_ref[1])
    struct.pack_into(">I", sb, 0x33, block_size)
    struct.pack_into(">I", sb, 0x37, 0)                       # fragments
    struct.pack_into(">Q", sb, 0x3f, bytes_used)
    struct.pack_into(">Q", sb, 0x47, uid_start)
    struct.pack_into(">Q", sb, 0x4f, guid_start)
    struct.pack_into(">Q", sb, 0x57, inode_start)
    struct.pack_into(">Q", sb, 0x5f, dir_start)
    struct.pack_into(">Q", sb, 0x67, 0)                       # fragment table
    struct.pack_into(">Q", sb, 0x6f, 0)                       # lookup table

    img = bytes(sb) + data + inode_tab + dir_tab + b"\0\0\0\0" + b"\0\0\0\0"
    with open(dst, "wb") as f:
        f.write(img)
    if not quiet:
        print("packed %s: %d inodes (%d files, %d dirs), %d bytes "
              "[data %d, inodes %d, dirs %d]"
              % (dst, p.ninodes, p.nfiles, p.ndirs, len(img), len(data),
                 len(inode_tab), len(dir_tab)))
    return len(img)


def main():
    argv = sys.argv[1:]
    if len([a for a in argv if not a.startswith("--")]) < 2:
        raise SystemExit(__doc__)
    pos = [a for a in argv if not a.startswith("--")]
    src, dst = pos[0], pos[1]
    mkfs_time = None
    block_size = BLOCK
    for i, a in enumerate(argv):
        if a == "--mkfs-time":
            mkfs_time = int(argv[i + 1], 0)
        elif a == "--block-size":
            block_size = int(argv[i + 1], 0)
    pack(src, dst, mkfs_time, block_size, quiet="--quiet" in argv)


if __name__ == "__main__":
    main()
