#!/usr/bin/env python3
"""
SquashFS 3.1 (big-endian, LZMA) extractor.

Target: the root-filesystem inside a Motorola SB6120 (TI Puma5 / TNETC4830)
programmer dump.  That image is a stock SquashFS 3.1 fs, but:
  * the 32-bit magic was renamed from 'sqhs' (0x73717368 BE) to 'qshs'
    (0x71736873) -- 16-bit halves swapped;
  * everything is big-endian (ARM BE kernel);
  * every data block AND every metadata block is prefixed with a 13-byte
    .lzma ("LZMA_alone") header: props 0x5d, dict 0x00020000, u64 out-size;
  * metadata blocks are additionally prefixed with a 16-bit BE size word
    (bit15 = "stored uncompressed").

Layout reference: squashfs-tools 3.1  kernel/include/linux/squashfs_fs.h

Usage: sqfs3_extract.py <dump.bin> <fs_offset> <fs_size> <outdir>
"""
import lzma, os, struct, sys

BLOCK = 1 << 17
DICT = 1 << 17

T_DIR, T_FILE, T_SYMLINK, T_BLK, T_CHR, T_FIFO, T_SOCK, T_LDIR, T_LREG = range(1, 10)


def lz_raw(buf, usize, dict_size=DICT, lc=3, lp=0, pb=2):
    f = [{"id": lzma.FILTER_LZMA1, "lc": lc, "lp": lp, "pb": pb,
          "dict_size": dict_size}]
    d = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=f)
    out = bytearray(); buf = bytes(buf)
    while len(out) < usize:
        c = d.decompress(buf, max_length=usize - len(out))
        if not c:
            break
        out.extend(c); buf = b""
    return bytes(out)


def lz_block(blob, usize=None):
    """Decode a block that starts with a 13-byte LZMA_alone header."""
    if len(blob) < 14:
        return b""
    props = blob[0]
    dic = struct.unpack("<I", blob[1:5])[0]
    usz = struct.unpack("<Q", blob[5:13])[0]
    if usize is not None and usz != usize:
        pass
    lc = props % 9
    rest = props // 9
    lp = rest % 5
    pb = rest // 5
    if lc > 8 or lp > 4 or pb > 4 or not (1 << 12) <= dic <= (1 << 28):
        return b""
    return lz_raw(blob[13:], usz or (usize or 0), dic, lc, lp, pb)


class MetaStream:
    """A squashfs metadata table: decompressed bytes + comp-offset->buf map."""

    def __init__(self, fs, start, end=None):
        self.start = start
        self.buf = bytearray()
        self.blocks = []          # (comp_off, comp_len, buf_off, usize)
        off = start
        while end is None or off < end:
            if off + 2 > len(fs):
                break
            h = struct.unpack(">H", fs[off:off + 2])[0]
            sz = h & 0x7FFF
            if sz == 0 or off + 2 + sz > len(fs):
                break
            body = fs[off + 2:off + 2 + sz]
            if h & 0x8000:
                d = body
            else:
                d = lz_block(body)
                if not d:
                    break
            self.blocks.append((off, sz, len(self.buf), len(d)))
            self.buf += d
            off += 2 + sz
        self.end = off

    def pos(self, rel_off):
        comp_off = self.start + rel_off
        for coff, clen, boff, usize in self.blocks:
            if coff <= comp_off < coff + clen:
                return boff + (comp_off - coff)
        raise ValueError("offset %#x outside metadata stream (%#x..%#x)"
                         % (comp_off, self.blocks[0][0], self.end))


class Sqfs3:
    def __init__(self, fs):
        self.fs = fs
        self.parse_super()

    def parse_super(self):
        fs = self.fs
        u16 = lambda o: struct.unpack(">H", fs[o:o + 2])[0]
        u32 = lambda o: struct.unpack(">I", fs[o:o + 4])[0]
        u64 = lambda o: struct.unpack(">Q", fs[o:o + 8])[0]
        self.magic = fs[0:4]
        self.inodes = u32(0x04)
        self.s_major, self.s_minor = u16(0x1c), u16(0x1e)
        self.block_log = u16(0x22)
        self.flags = fs[0x24]
        self.no_uids, self.no_guids = fs[0x25], fs[0x26]
        self.mkfs_time = u32(0x27)
        self.root_inode = u64(0x2b)
        self.block_size = u32(0x33)
        self.fragments = u32(0x37)
        self.bytes_used = u64(0x3f)
        self.uid_start = u64(0x47)
        self.guid_start = u64(0x4f)
        self.inode_table_start = u64(0x57)
        self.directory_table_start = u64(0x5f)
        self.fragment_table_start = u64(0x67)
        self.lookup_table_start = u64(0x6f)
        self.itable = MetaStream(fs, self.inode_table_start,
                                 self.directory_table_start)

    # ---- fragments ----------------------------------------------------
    def read_fragments(self):
        fs = self.fs
        out = []
        if not self.fragment_table_start:
            return out
        p = self.fragment_table_start
        nblock = (self.fragments * 16 + 8191) // 8192
        for _ in range(nblock):
            if p + 8 > len(fs):
                break
            blk = struct.unpack(">Q", fs[p:p + 8])[0]
            if not blk or blk >= len(fs):
                break
            ms = MetaStream(fs, blk)
            for i in range(0, len(ms.buf) - 15, 16):
                start, size = struct.unpack(">QII", ms.buf[i:i + 16])[:2]
                out.append((start, size))
            p += 8
        return out

    # ---- inodes -------------------------------------------------------
    def inode_pos(self, ref):
        return self.itable.pos(ref >> 16) + (ref & 0xFFFF)

    def read_inode_at(self, off):
        b = self.itable.buf
        hdr = struct.unpack(">H", b[off:off + 2])[0]
        itype, mode = hdr >> 12, hdr & 0xFFF
        uid, guid = b[off + 2], b[off + 3]
        mtime, number = struct.unpack(">II", b[off + 4:off + 12])
        ino = dict(type=itype, mode=mode, uid=uid, guid=guid, mtime=mtime,
                   number=number, off=off, blocks=[])
        u32 = lambda o: struct.unpack(">I", b[o:o + 4])[0]
        u64 = lambda o: struct.unpack(">Q", b[o:o + 8])[0]
        if itype == T_DIR:
            w = u32(off + 16)
            ino.update(nlink=u32(off + 12), size=w >> 13,
                       offset=w & 0x1FFF, start=u32(off + 20),
                       parent=u32(off + 24), end=off + 28)
        elif itype == T_LDIR:
            w = int.from_bytes(b[off + 16:off + 21], "big")
            icount = struct.unpack(">H", b[off + 25:off + 27])[0]
            ino.update(nlink=u32(off + 12), size=w >> 13,
                       offset=w & 0x1FFF, start=u32(off + 21),
                       parent=u32(off + 27), icount=icount,
                       end=off + 31 + 8 * icount)
        elif itype in (T_FILE, T_LREG):
            if itype == T_FILE:
                start, frag, foff, fsize = (u64(off + 12), u32(off + 20),
                                            u32(off + 24), u32(off + 28))
                p = off + 32
            else:
                start, frag, foff = u64(off + 16), u32(off + 24), u32(off + 28)
                fsize = u64(off + 32)
                p = off + 40
            nblk = fsize // BLOCK if frag != 0xFFFFFFFF else (fsize + BLOCK - 1) // BLOCK
            sizes = list(struct.unpack(">%dI" % nblk, b[p:p + 4 * nblk]))
            ino.update(start=start, frag=frag, frag_offset=foff, size=fsize,
                       blocks=sizes, end=p + 4 * nblk)
        elif itype == T_SYMLINK:
            nlink, ssize = struct.unpack(">IH", b[off + 12:off + 18])
            ino.update(nlink=nlink, size=ssize,
                       target=b[off + 18:off + 18 + ssize].decode("latin1"),
                       end=off + 18 + ssize)
        elif itype in (T_BLK, T_CHR):
            ino.update(nlink=u32(off + 12),
                       rdev=struct.unpack(">H", b[off + 16:off + 18])[0],
                       size=0, end=off + 18)
        elif itype in (T_FIFO, T_SOCK):
            ino.update(nlink=u32(off + 12), size=0, end=off + 16)
        return ino

    # ---- directories --------------------------------------------------
    def read_dir(self, ino):
        # when there are no fragments makefragment_table_start is 0
        end = self.fragment_table_start or self.bytes_used or None
        dt = MetaStream(self.fs, self.directory_table_start, end)
        base = dt.pos(ino["start"]) + ino["offset"]
        buf = dt.buf
        end = min(base + ino["size"], len(buf))
        entries = []
        p = base
        while p + 9 <= end:
            count = buf[p]
            start_block = struct.unpack(">I", buf[p + 1:p + 5])[0]
            p += 9
            for _ in range(count + 1):
                if p + 5 > len(buf):
                    return entries
                w = int.from_bytes(buf[p:p + 5], "big")
                offset = w >> 27
                etype = (w >> 24) & 0x7
                size = (w >> 16) & 0xFF
                p += 5
                name = buf[p:p + size + 1].decode("latin1")
                p += size + 1
                entries.append(dict(name=name, type=etype, offset=offset,
                                    start_block=start_block))
        return entries

    # ---- file data ----------------------------------------------------
    def read_file(self, ino, frags):
        fs = self.fs
        out = bytearray()
        pos = ino["start"]
        remaining = ino["size"]
        for sz in ino["blocks"]:
            want = min(BLOCK, remaining)
            if sz == 0:
                out += b"\0" * want
                remaining -= want
                continue
            data = lz_block(fs[pos:pos + sz], want)
            if not data:
                break
            out += data[:want]
            remaining -= want
            pos += sz
        if ino.get("frag", 0xFFFFFFFF) != 0xFFFFFFFF and remaining > 0:
            fstart, fsize = frags[ino["frag"]]
            data = lz_block(fs[fstart:fstart + fsize])
            off = ino["frag_offset"]
            out += data[off:off + remaining]
        return bytes(out[:ino["size"]])


def walk(sq, ref, outdir, frags, stats, depth=0):
    ino = sq.read_inode_at(sq.inode_pos(ref))
    if ino["type"] in (T_DIR, T_LDIR):
        os.makedirs(outdir, exist_ok=True)
        for e in sq.read_dir(ino):
            if e["name"] in (".", ".."):
                continue
            cref = (e["start_block"] << 16) | e["offset"]
            try:
                child = sq.read_inode_at(sq.inode_pos(cref))
            except Exception as exc:
                print("  ! %s: %s" % (e["name"], exc))
                continue
            path = os.path.join(outdir, e["name"])
            t = child["type"]
            if t in (T_DIR, T_LDIR):
                walk(sq, cref, path, frags, stats, depth + 1)
            elif t == T_SYMLINK:
                try:
                    os.symlink(child["target"], path)
                except OSError:
                    pass
                stats["symlink"] += 1
            elif t in (T_BLK, T_CHR):
                stats["dev"] += 1
                with open(path + ".dev", "w") as f:
                    f.write("type=%s mode=%04o rdev=%#x\n"
                            % ("blk" if t == T_BLK else "chr",
                               child["mode"], child["rdev"]))
            elif t in (T_FIFO, T_SOCK):
                stats["fifo"] += 1
            else:
                data = sq.read_file(child, frags)
                with open(path, "wb") as f:
                    f.write(data)
                os.chmod(path, child["mode"])
                os.utime(path, (child["mtime"], child["mtime"]))
                stats["file"] += 1
                stats["bytes"] += len(data)
    return ino


if __name__ == "__main__":
    dump, off, size, outdir = (sys.argv[1], int(sys.argv[2], 0),
                               int(sys.argv[3], 0), sys.argv[4])
    fs = open(dump, "rb").read()[off:off + size]
    sq = Sqfs3(fs)
    print("magic %r  squashfs %d.%d  inodes %d  block_log %d  flags %#x"
          % (sq.magic, sq.s_major, sq.s_minor, sq.inodes, sq.block_log, sq.flags))
    print("mkfs_time %d  root_inode %#x  bytes_used %#x"
          % (sq.mkfs_time, sq.root_inode, sq.bytes_used))
    print("inode_table %#x  dir_table %#x  frag_table %#x  lookup %#x"
          % (sq.inode_table_start, sq.directory_table_start,
             sq.fragment_table_start, sq.lookup_table_start))
    print("inode table %d bytes, %d blocks" % (len(sq.itable.buf), len(sq.itable.blocks)))
    frags = sq.read_fragments()
    print("fragments:", len(frags))
    stats = dict(file=0, symlink=0, dev=0, fifo=0, bytes=0)
    root = walk(sq, sq.root_inode, outdir, frags, stats)
    print("root:", {k: root[k] for k in ("type", "mode", "number", "size", "offset", "start")})
    print("extracted:", stats)
