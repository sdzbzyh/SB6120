#!/bin/sh
# Cross-build a freestanding BIG-ENDIAN ARM program for the SB6120 (armv6b).
#
#   ./tools/build_be.sh src/hello_be.c /tmp/hello-be
#
# Why this shape:
#   * the box is ARM **big-endian** (kernel banner "armv6b", and every binary in
#     device/bin has EI_DATA = 2). A little-endian binary gets ENOEXEC and busybox
#     ash then reports "syntax error", which looks like a source problem but is not;
#   * this CPU (ARM1176JZF-S, part 0xb76) has NO VFP, so -mfloat-abi=soft and no
#     floating point in the code;
#   * zig 0.13 cannot link armeb-linux-musleabi (its compiler_rt has no armeb
#     syscall3), so we compile with `zig cc -c` and link with `zig ld.lld`.
#     That means: no libc. Write syscalls directly (see src/hello_be.c).
#
# Requires zig (pip install ziglang) on PATH, or ZIG=/path/to/zig.
set -e
ZIG=${ZIG:-zig}
SRC=$1
OUT=$2
[ -n "$SRC" ] && [ -n "$OUT" ] || { echo "usage: $0 <src.c> <out>"; exit 2; }
TMP=$(mktemp /tmp/beXXXXXX.o)
trap 'rm -f "$TMP"' EXIT
"$ZIG" cc -target armeb-linux-musleabi -mcpu=arm1176jzf_s \
    -nostdlib -static -Os -fno-stack-protector -fno-builtin \
    -c -o "$TMP" "$SRC"
"$ZIG" ld.lld -static -e _start -o "$OUT" "$TMP"
echo "built $OUT:"
python3 - "$OUT" <<'PY'
import sys
d = open(sys.argv[1], 'rb').read()
print("  size   %d" % len(d))
print("  magic  %s  class=%d data=%d (%s)" % (d[:4].hex(), d[4], d[5], 'BE' if d[5] == 2 else 'LE'))
print("  type   %d (2=EXEC)  machine=%d (40=ARM)" % (int.from_bytes(d[16:18], 'big'),
                                                     int.from_bytes(d[18:20], 'big')))
assert d[:4] == b'\x7fELF' and d[5] == 2 and int.from_bytes(d[18:20], 'big') == 40, "not BE ARM!"
PY
