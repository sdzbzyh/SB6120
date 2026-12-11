#!/bin/sh
# 用 zig 交叉编译一份"现代 busybox"给 SB6120。
#
#   目标：TI TNETC4830（Puma 5 / Avalanche），ARM1176JZ-S，ARMv6TEJ，**大端**，
#         内核 2.6.18，用户态是 **BE32**（不是 BE8！），见下文。
#
# 为什么需要它：板子自带的 busybox 1.15.2 缺 sed / awk / find / head / tail / wc /
# xargs / nc / httpd 等一大批 applet，写脚本很难受；而本仓库所在的沙箱里没有
# armeb 工具链。zig 自带 LLVM + musl 源码，能直接产出 armeb 静态二进制。
#
# ★★ 关键坑：zig 链接 armeb-linux-* 时会给 ELF 打 EF_ARM_BE8 标记并**把指令流
#    改成小端存放**（BE8）。这台机器的内核是 BE32（指令也按大端存放，工厂二进制
#    的 e_flags=0x04000002、.text 开头是 `e9 2d 40 10` 就是证据）。BE8 二进制在
#    BE32 内核上第一条指令就 SIGILL —— 真机实测 `Illegal instruction`。
#    解决办法：编译仍然用 `zig cc`（目标文件里的指令本来就是 BE32），但**最后一步
#    链接改用 `zig ld.lld`，且不加 --be8**。本脚本就是这么做的（见 cc.sh）。
#
# 用法：  ./tools/build_busybox_armeb.sh /tmp/bb-build
# 依赖：  pip install ziglang     （提供 zig，默认路径见下）
set -e

OUT=${1:-/tmp/bb-build}
ZIG=${ZIG:-/usr/local/lib/python3.11/dist-packages/ziglang/zig}
BB_COMMIT=371fe9f                       # github.com/mirror/busybox，实测可用
HERE=$(cd "$(dirname "$0")" && pwd)
CONFIG=$HERE/busybox-armeb.config
TARGET=armeb-linux-musleabi

export ZIG_GLOBAL_CACHE_DIR=${ZIG_GLOBAL_CACHE_DIR:-/tmp/zigcache}
export ZIG_LOCAL_CACHE_DIR=${ZIG_LOCAL_CACHE_DIR:-/tmp/zigcache}
mkdir -p "$OUT"

# --- 0. 先用 zig 正常编译一个 hello，把 musl 的 crt1.o / libc.a / libzigc.a 落到缓存里
cat > "$OUT/_probe.c" <<'EOF'
#include <stdio.h>
int main(void){puts("probe");return 0;}
EOF
"$ZIG" cc -target $TARGET -static -Os "$OUT/_probe.c" -o "$OUT/_probe"

# 在缓存里挑出 **ARM 大端** 的那几份（缓存里还有别的架构的产物）
pick() {                       # $1=文件名  $2=取最新(1)还是最旧(0)
    ls -t /tmp/zigcache/o/*/"$1" 2>/dev/null > "$OUT/_list" || true
    while read -r f; do
        python3 - "$f" <<'PY' && { echo "$f"; break; }
import sys,struct
d=open(sys.argv[1],'rb').read()
i=d.find(b'\x7fELF')
if i<0: sys.exit(1)
h=d[i:i+52]
sys.exit(0 if struct.unpack('>H',h[18:20])[0]==40 and h[5]==2 else 1)
PY
    done < "$OUT/_list"
}
CRT1=$(pick crt1.o); LIBC=$(pick libc.a); RT=$(pick libcompiler_rt.a); ZIGC=$(pick libzigc.a)
for v in CRT1 LIBC RT ZIGC; do eval "x=\$$v"; [ -n "$x" ] || { echo "error: 找不到 $v" >&2; exit 1; }; done
echo "== 运行时库"; echo "  crt1: $CRT1"; echo "  libc: $LIBC"

# --- 1. BE32 链接包装器
cat > "$OUT/cc.sh" <<EOF
#!/bin/sh
ZIG=$ZIG
CRT1=$CRT1
LIBC=$LIBC
RT=$RT
ZIGC=$ZIGC
for a in "\$@"; do
  [ "\$a" = "-c" ] && exec "\$ZIG" cc -target $TARGET -mcpu=arm1136j_s -Os "\$@"
done
out=""; objs=""; prev=""; reloc=0
for a in "\$@"; do
  if [ "\$prev" = "o" ]; then out=\$a; prev=""; continue; fi
  case "\$a" in
    -o) prev=o ;;
    -r) reloc=1 ;;
    *.o|*.a) objs="\$objs \$a" ;;
  esac
done
[ -n "\$out" ] || { echo "cc.sh: no -o" >&2; exit 1; }
[ "\$reloc" = 1 ] && exec "\$ZIG" ld.lld -r -o "\$out" \$objs
exec "\$ZIG" ld.lld -static --gc-sections -o "\$out" "\$CRT1" \\
     --start-group \$objs "\$LIBC" "\$RT" "\$ZIGC" --end-group -e _start
EOF
chmod +x "$OUT/cc.sh"

# --- 2. 取源码 + 打 lld 兼容补丁 + 用上面的配置
cd "$OUT"
[ -d bb ] || git clone -q https://github.com/mirror/busybox bb
cd bb
git checkout -q "$BB_COMMIT" 2>/dev/null || true
python3 - <<'PY'
p='scripts/trylink'
s=open(p).read()
s=s.replace(' -Wl,--warn-common','').replace('-Wl,--warn-common ','')
s=s.replace('\techo "-Wl,-Map,$EXE.map -Wl,--verbose"','\techo ""')
open(p,'w').write(s)
PY
cp "$CONFIG" .config
yes "" | make ARCH=arm oldconfig >/dev/null 2>&1
make clean >/dev/null 2>&1 || true
# SKIP_STRIP=y：宿主 strip 不认 ARM 大端 ELF
make -j"$(nproc)" ARCH=arm HOSTCC=gcc SKIP_STRIP=y CC="$OUT/cc.sh" busybox

cp busybox "$OUT/busybox-musl"

# --- 3. 自检：必须是 BE32（e_flags 里没有 0x00800000 = EF_ARM_BE8）
echo "== 自检"
python3 - "$OUT/busybox-musl" <<'PY'
import struct,sys
d=open(sys.argv[1],'rb').read()
flags=struct.unpack('>I',d[36:40])[0]
assert struct.unpack('>H',d[18:20])[0]==40, "不是 ARM"
assert d[5]==2, "不是大端"
assert not (flags & 0x00800000), "这是 BE8！会 SIGILL"
print("  架构 ARM 大端, e_flags=0x%08x (BE32)" % flags)
print("  大小 %d B" % len(d))
PY
ls -l "$OUT/busybox-musl"
gzip -9 -c "$OUT/busybox-musl" | wc -c | awk '{print "  gzip-9 ≈ "$1" B"}'
