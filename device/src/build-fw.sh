#!/bin/sh
# 用 zig 编 device/bin/sbflash（freestanding、raw syscall、无 libc）。
#
#   ./device/src/build-fw.sh            # 就地更新 device/bin/sbflash
#
# 产物必须是 ARM 大端 **BE32**（e_flags=0x05000200）；zig 默认会打成 BE8，
# 所以编译和链接分开：zig cc 出 .o（指令已经是 BE32），再 zig ld.lld 链接，
# 且不加 --be8。详见 docs/tools.md 的「坑 1」。
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
ZIG=${ZIG:-/usr/local/lib/python3.11/dist-packages/ziglang/zig}
export ZIG_GLOBAL_CACHE_DIR=${ZIG_GLOBAL_CACHE_DIR:-/tmp/zigcache}
export ZIG_LOCAL_CACHE_DIR=${ZIG_LOCAL_CACHE_DIR:-/tmp/zigcache}
OUT=${1:-$HERE/../bin/sbflash}

"$ZIG" cc -target armeb-linux-musleabi -mcpu=arm926ej_s -Os -ffreestanding -fno-builtin \
    -c "$HERE/sbflash-fw.c" -o "$OUT.o"
"$ZIG" ld.lld -static --strip-all -o "$OUT" "$OUT.o" -e _start
rm -f "$OUT.o"

python3 - "$OUT" <<'PY'
import struct, sys
d = open(sys.argv[1], 'rb').read()
flags = struct.unpack('>I', d[36:40])[0]
assert struct.unpack('>H', d[18:20])[0] == 40, "不是 ARM"
assert d[5] == 2, "不是大端"
assert not (flags & 0x00800000), "这是 BE8！会 SIGILL"
print("  ok: ARM 大端 BE32, e_flags=0x%08x, %d B" % (flags, len(d)))
PY
