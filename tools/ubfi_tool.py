#!/usr/bin/env python3
"""
TI "UBFI" / Motorola SB6120 firmware image tool.

A SB6120 flash image (and every official .bin firmware) is:

  uImage("Boot Script File", type=script, OS=Linux, ARM, no compression)
      -> plain-text U-Boot script (autoscr)
  uImage("Multi Image File", type=multi, load 0x80A00000, no compression)
      -> TI UBFI payload:
           u32 kern_size | u32 fs_size | u32 0        (big-endian, 12 bytes)
           kernel   (LZMA-compressed ARM zImage, kern_size bytes)
           rootfs   (SquashFS 3.1 / LZMA,        fs_size bytes)

Two such images live in flash: UBFI1 @0x40000 and UBFI2 @0x3F0000,
each inside a 0x3B0000 partition; U-Boot boots the one ACTIMAGE points at.

  ./ubfi_tool.py info   SB6120.bin 0x3f0000
  ./ubfi_tool.py unpack SB6120.bin 0x3f0000 out/
  ./ubfi_tool.py pack   out/script.txt out/zImage out/rootfs.sqfs puma5_ubfi
"""
import os, struct, sys

def u32(b, o): return struct.unpack(">I", b[o:o + 4])[0]

class UImage:
    def __init__(self, data, off):
        h = data[off:off + 64]
        (self.magic, self.hcrc, self.time, self.size, self.load, self.entry,
         self.dcrc, self.os, self.arch, self.type, self.comp) = \
            struct.unpack(">7I4B", h[:32])
        self.name = h[32:64].split(b"\0")[0].decode("latin1")
        self.data_off = off + 64
        self.payload = data[self.data_off:self.data_off + self.size]
        self.total = 64 + self.size

    def __str__(self):
        return ("uImage @%#x  name=%-18r size=%d load=%#x entry=%#x "
                "os=%d arch=%d type=%d comp=%d" %
                (self.data_off - 64, self.name, self.size, self.load,
                 self.entry, self.os, self.arch, self.type, self.comp))


def parse(data, off):
    script = UImage(data, off)
    multi = UImage(data, off + script.total)
    p = multi.data_off
    ksize, fsize, zero = struct.unpack(">III", data[p:p + 12])
    info = dict(script=script, multi=multi, off=off,
                koff=p + 12, ksize=ksize, foff=p + 12 + ksize, fsize=fsize)
    return info


def main():
    cmd = sys.argv[1]
    if cmd == "info":
        data = open(sys.argv[2], "rb").read()
        for a in sys.argv[3:]:
            off = int(a, 0)
            i = parse(data, off)
            print("=== UBFI @ %#x ===" % off)
            print(" ", i["script"])
            print(" ", i["multi"])
            print("   kernel @%#x size %d (%#x)" % (i["koff"], i["ksize"], i["ksize"]))
            print("   rootfs @%#x size %d (%#x)" % (i["foff"], i["fsize"], i["fsize"]))
            print("   end    @%#x ; image total %d bytes"
                  % (i["foff"] + i["fsize"], i["foff"] + i["fsize"] - off))
            t = i["script"].payload.decode("latin1")
            print("   boot script: %d bytes, first line: %r"
                  % (len(t), t.splitlines()[0] if t else ""))
    elif cmd == "unpack":
        data = open(sys.argv[2], "rb").read()
        off, out = int(sys.argv[3], 0), sys.argv[4]
        i = parse(data, off)
        os.makedirs(out, exist_ok=True)
        raw = i["script"].payload
        if raw[:2] == b"\x00\x00" and struct.unpack(">H", raw[2:4])[0] == len(raw) - 8:
            raw = raw[8:]          # PSPU-Boot script prefix
        open(os.path.join(out, "script.txt"), "wb").write(raw)
        open(os.path.join(out, "zImage"), "wb").write(
            data[i["koff"]:i["koff"] + i["ksize"]])
        open(os.path.join(out, "rootfs.sqfs"), "wb").write(
            data[i["foff"]:i["foff"] + i["fsize"]])
        print("unpacked %s: script.txt, zImage, rootfs.sqfs" % out)
    elif cmd == "pack":
        script, kimg, fsimg, out = sys.argv[2:6]
        stamp = int(sys.argv[6], 0) if len(sys.argv) > 6 else 0   # uImage time field
        s = open(script, "rb").read()
        # PSPU-Boot script prefix: u16 0, u16 len(text), u32 0
        if not (s[:2] == b"\x00\x00" and len(s) > 8
                and struct.unpack(">H", s[2:4])[0] == len(s) - 8):
            s = struct.pack(">HHI", 0, len(s), 0) + s
        k = open(kimg, "rb").read()
        f = open(fsimg, "rb").read()
        import zlib
        img = bytearray()
        # layout copied from the factory images:
        #   script: load=0 ep=0 arch=7 ; multi: load=ep=0x80A00000 arch=2
        for name, typ, arch, addr, data in (
                (b"Boot Script File", 6, 7, 0, s),
                (b"Multi Image File", 4, 2, 0x80A00000,
                 struct.pack(">III", len(k), len(f), 0) + k + f)):
            hdr = bytearray(64)
            struct.pack_into(">7I4B", hdr, 0, 0x27051956, 0, stamp, len(data),
                             addr, addr, zlib.crc32(data) & 0xFFFFFFFF,
                             5, arch, typ, 0)
            hdr[32:32 + len(name)] = name
            hcrc = zlib.crc32(bytes(hdr[:4]) + b"\0\0\0\0" + bytes(hdr[8:])) & 0xFFFFFFFF
            struct.pack_into(">I", hdr, 4, hcrc)
            img += hdr + data
        if len(k) > 0xC70E8:
            sys.stderr.write("warning: kernel %d bytes > kernel slot 0xC70E8\n" % len(k))
        if len(img) > 0x3B0000:
            sys.stderr.write("warning: image %d bytes > UBFI slot 0x3B0000\n" % len(img))
        open(out, "wb").write(img)
        print("wrote %s (%d bytes)" % (out, len(img)))
    elif cmd == "kerneldec":
        import lzma
        z = open(sys.argv[2], "rb").read()
        sys.stderr.write("zImage %d bytes\n" % len(z))

        def dec(buf, dic):
            d = lzma.LZMADecompressor(
                format=lzma.FORMAT_RAW,
                filters=[{"id": lzma.FILTER_LZMA1, "lc": 3, "lp": 0,
                          "pb": 2, "dict_size": dic}])
            out = bytearray()
            buf = bytes(buf)
            try:
                while len(out) < (1 << 23):
                    chunk = d.decompress(buf, max_length=1 << 18)
                    if not chunk:
                        break
                    out += chunk
                    buf = b""
            except Exception:
                pass
            return bytes(out)

        for off in range(0x100, min(len(z), 0x20000)):
            for dic in (1 << 17, 1 << 23):
                try:
                    out = dec(z[off:], dic)
                except Exception:
                    continue
                if len(out) > 1 << 16:
                    sys.stderr.write("LZMA payload @%#x (dict %#x) -> %d bytes\n"
                                     % (off, dic, len(out)))
                    open(sys.argv[3], "wb").write(out)
                    sys.stderr.write("wrote %s\n" % sys.argv[3])
                    return
        sys.stderr.write("no LZMA payload found\n")
    else:
        print(__doc__)

if __name__ == "__main__":
    main()
