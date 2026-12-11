#!/bin/sh
# 在 PC 上验证 sbflash 的 check / recv 逻辑（不用真机、不碰 flash）。
#
#   ./tools/test_sbflash_host.sh firmware/puma5_ubfi-1.0.6.15-r30.bin
#
# 原理：sbflash-fw.c 是 freestanding 的（只有 raw syscall），这里把它的 sc4()
# 和 _start() 剥掉，换成一套「把 /dev/mtd3 映射成普通文件」的宿主实现，然后直接
# 调用里面的 do_check()/do_recv()。这样 CRC、uImage 头解析、UBFI 长度表、squashfs
# 魔数、读回比对这些逻辑都能在 x86 上过一遍 —— 真机上只剩 erase/write 那一小段
# 没被覆盖（而它和 do_write 是同一套 ioctl 用法）。
set -e
IMG=${1:?usage: $0 <puma5_ubfi.bin>}
REPO=$(cd "$(dirname "$0")/.." && pwd)
T=${TMPDIR:-/tmp}/sbflash-host-test
mkdir -p "$T"

python3 - "$REPO/device/src/sbflash-fw.c" "$T/sbflash_host.c" <<'PY'
import sys
s = open(sys.argv[1]).read()
i = s.index('static long sc4(long n, long a, long b, long c, long d)')
j = s.index('}', s.index('return r0;', i)) + 1
s = s[:i] + s[j:]
i = s.index('__attribute__((naked)) void _start(void)')
j = s.index('\n}\n', i) + 3
s = s[:i] + s[j:]
open(sys.argv[2], 'w').write(s)
PY

gcc -O1 -w -DHOST_SRC="\"$T/sbflash_host.c\"" -o "$T/check" "$REPO/device/src/host/check_main.c"
gcc -O1 -w -DHOST_SRC="\"$T/sbflash_host.c\"" -o "$T/recv"  "$REPO/device/src/host/recv_main.c"

SZ=$(wc -c < "$IMG")
echo "== 1) check：对 $IMG（$SZ B）做只读校验"
"$T/check" "$IMG"

echo "== 2) recv：流式写入 3.8 MB 的假 partition，再和原文件逐字节比对"
rm -f "$T/mtd3.img"
"$T/recv" "$T/mtd3.img" "$IMG" < "$IMG" > "$T/recv.log" 2>&1 || { cat "$T/recv.log"; exit 1; }
sed -n '1,20p' "$T/recv.log"
cmp -n "$SZ" "$T/mtd3.img" "$IMG" && echo "   逐字节一致 ✓"

echo "== 3) recv 负例：载荷翻一个字节"
python3 - "$IMG" "$T/bad.bin" <<'PY'
import sys
d = bytearray(open(sys.argv[1], 'rb').read())
d[len(d) // 2] ^= 0xFF
open(sys.argv[2], 'wb').write(d)
PY
rm -f "$T/mtd3.img"
"$T/recv" "$T/mtd3.img" "$SZ" < "$T/bad.bin" > "$T/recv-bad.log" 2>&1 && RC=0 || RC=$?
tail -3 "$T/recv-bad.log"
[ "$RC" = "1" ] && echo "   已正确拒绝（exit=1）✓" || { echo "   期望 exit=1，实际 $RC"; exit 1; }

echo "== 4) recv 负例：少传 100 字节"
rm -f "$T/mtd3.img"
head -c $((SZ - 100)) "$IMG" | "$T/recv" "$T/mtd3.img" "$SZ" > "$T/recv-short.log" 2>&1 && RC=0 || RC=$?
tail -2 "$T/recv-short.log"
[ "$RC" = "1" ] && echo "   已正确拒绝（exit=1）✓" || { echo "   期望 exit=1，实际 $RC"; exit 1; }

echo
echo "全部通过 ✓"
