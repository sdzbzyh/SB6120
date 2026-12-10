#!/usr/bin/env python3
"""
Build a U-Boot script uImage ("recovery.scr") for the SB6120's PSPU-Boot 1.2.0.

The vendor `autoscr` command accepts the *legacy* script format, which is what
the factory boot script inside UBFI1 uses:

    u32 len(text) | u32 0 | text of `len` bytes      (repeated blocks allowed)

wrapped in a 64-byte uImage header.  The header fields are copied from the
factory boot script image (os=5, arch=7, type=6=IH_TYPE_SCRIPT, comp=0,
load=0, ep=0) so that `autoscr` accepts it without surprises.

    ./mk_script_image.py recovery.txt recovery.scr
    python3 tools/mk_script_image.py recovery.txt /tmp/recovery.scr --text

`--text` prints the parsed payload back (round-trip check).
"""
import argparse
import struct
import sys
import zlib

MAGIC = 0x27051956
IH_TYPE_SCRIPT = 6
OS_LINUX = 5                 # what the factory script image uses
ARCH = 7                     # ditto (vendor value; this is a big-endian build)
NAME = b"Boot Script File"


def payload_of(text: bytes) -> bytes:
    """Legacy U-Boot script body: u32 len, u32 0, text."""
    return struct.pack(">II", len(text), 0) + text


def mk_uimage(payload: bytes, stamp: int = 0) -> bytes:
    hdr = bytearray(64)
    struct.pack_into(">7I4B", hdr, 0, MAGIC, 0, stamp, len(payload),
                     0, 0, zlib.crc32(payload) & 0xFFFFFFFF,
                     OS_LINUX, ARCH, IH_TYPE_SCRIPT, 0)
    hdr[32:32 + len(NAME)] = NAME
    hcrc = zlib.crc32(bytes(hdr[:4]) + b"\0\0\0\0" + bytes(hdr[8:])) & 0xFFFFFFFF
    struct.pack_into(">I", hdr, 4, hcrc)
    return bytes(hdr) + payload


def parse_uimage(img: bytes):
    magic, hcrc, stamp, size, load, ep, dcrc, os_, arch, typ, comp = \
        struct.unpack_from(">7I4B", img, 0)
    if magic != MAGIC:
        raise SystemExit("bad magic %#x" % magic)
    hdr = bytearray(img[:64])
    save = hdr[4:8]
    hdr[4:8] = b"\0\0\0\0"
    if zlib.crc32(bytes(hdr)) & 0xFFFFFFFF != hcrc:
        raise SystemExit("bad header crc")
    hdr[4:8] = save
    data = img[64:64 + size]
    if zlib.crc32(data) & 0xFFFFFFFF != dcrc:
        raise SystemExit("bad data crc")
    return dict(size=size, load=load, ep=ep, os=os_, arch=arch, type=typ,
                comp=comp, data=data, name=bytes(img[32:64]).split(b"\0")[0])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("text", help="plain text script (commands, ';' or newline separated)")
    ap.add_argument("out", help="output .scr (uImage with the script inside)")
    ap.add_argument("--stamp", type=lambda x: int(x, 0), default=0,
                    help="uImage timestamp field (default 0 = reproducible)")
    ap.add_argument("--text", action="store_true", dest="show",
                    help="parse the produced image back and print the script")
    a = ap.parse_args()

    text = open(a.text, "rb").read()
    if not text.endswith(b"\n"):
        text += b"\n"
    img = mk_uimage(payload_of(text), a.stamp)
    open(a.out, "wb").write(img)

    info = parse_uimage(img)
    print("wrote %s: %d bytes (uImage %d + script %d)"
          % (a.out, len(img), 64, info["size"]))
    print("  type=%d (script) os=%d arch=%d comp=%d load=%#x ep=%#x"
          % (info["type"], info["os"], info["arch"], info["comp"],
             info["load"], info["ep"]))
    if info["type"] != IH_TYPE_SCRIPT:
        print("  !! not a script image", file=sys.stderr)
        return 1
    body = info["data"]
    ln, zero = struct.unpack_from(">II", body, 0)
    if zero != 0 or ln != len(body) - 8:
        print("  !! legacy prefix mismatch (len=%d, zero=%d, body=%d)"
              % (ln, zero, len(body)), file=sys.stderr)
        return 1
    if a.show:
        sys.stdout.write("--- script ---\n")
        sys.stdout.write(body[8:].decode("latin1"))
        sys.stdout.write("--- end ---\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
