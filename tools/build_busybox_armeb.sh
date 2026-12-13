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
# ★★ 坑 1：zig 链接 armeb-linux-* 时会给 ELF 打 EF_ARM_BE8 标记并**把指令流改成
#    小端存放**（BE8）。这台机器的内核是 BE32（工厂二进制 e_flags=0x04000002、
#    .text 开头 `e9 2d 40 10` 就是证据）。BE8 二进制在 BE32 内核上第一条指令就
#    SIGILL —— 真机实测 `Illegal instruction`。
#    解法：编译仍用 `zig cc`（目标文件里本来就是 BE32 指令），但**链接改用
#    `zig ld.lld` 且不加 --be8**。
#
# ★★ 坑 2：这颗内核 **没有把 TLS 寄存器（TPIDRURO）交给用户态**，只在 kuser 页
#    里模拟（TLS_REG emulation）。真机 probe5 实测：
#        AT_HWCAP=0x197（bit15 HWCAP_TLS = 0，内核对 HWCAP 是**如实**上报的）
#        kuser 版本字(0xffff0ffc)=3，__kuser_get_tls(0xffff0fe0) 返回 0x31054
#        TPIDRURO 恒为 0
#    musl 对 ARMv6K/ARMv7 会把 `__get_tp()` 直接内联成 `mrc p15,0,rX,c13,c0,3`，
#    于是 errno = *(TP+off) 一律落到地址 0 → 启动几步就 SIGSEGV。
#    ★ 关键：**zig 自带的 libc.a 是按 ARMv6K+ 预编译好的**，无论我们给 busybox 加
#      什么 -mcpu，`__errno_location` 里都是写死的 inline `mrc`（实测 busybox-musl
#      0x20c3c 处就是 `mrc p15,0,r0,c13,c0,3; sub r0,r0,#0x5c`）。所以只在应用层
#      调 -mcpu、或者用链接期覆盖 `__set_thread_area`，都**治不好**。
#    解法：**自己从源码编一份 musl**，用 `-mcpu=arm926ej_s`（ARMv5TE），musl 就会
#    放弃 inline mrc、改走 `__a_gettp_ptr` 间接调用；运行期 __set_thread_area 看到
#    HWCAP_TLS=0，把 __a_gettp_ptr 钉到 kuser helper 0xffff0fe0。修完后
#    `__errno_location` = `ldr r0,[pc]; ldr r0,[r0]; blx r0; sub r0,r0,#0x5c`。
#
# 用法：  ./tools/build_busybox_armeb.sh /tmp/bb-build
#         MUSL_PREFIX=/opt/musl-armeb ./tools/build_busybox_armeb.sh /tmp/bb-build
# 依赖：  pip install ziglang     （提供 zig，默认路径见下）
#         git / make / python3
set -e

OUT=${1:-/tmp/bb-build}
ZIG=${ZIG:-/usr/local/lib/python3.11/dist-packages/ziglang/zig}
MUSL_REPO=${MUSL_REPO:-https://github.com/kraj/musl}
MUSL_COMMIT=${MUSL_COMMIT:-77eea77896d23fe8fb8455c5057d349267974a4f}   # musl 1.2.6
MUSL_PREFIX=${MUSL_PREFIX:-$OUT/musl-armeb}
BB_COMMIT=371fe9f                       # github.com/mirror/busybox，实测可用
HERE=$(cd "$(dirname "$0")" && pwd)
CONFIG=$HERE/busybox-armeb.config
TARGET=armeb-linux-musleabi

export ZIG_GLOBAL_CACHE_DIR=${ZIG_GLOBAL_CACHE_DIR:-/tmp/zigcache}
export ZIG_LOCAL_CACHE_DIR=${ZIG_LOCAL_CACHE_DIR:-/tmp/zigcache}
mkdir -p "$OUT"

# --- 0. 先用 zig 正常编译一个 hello，把 compiler-rt / libzigc 落到缓存里
#        （只取这两个，**绝不用** zig 缓存里的 crt1.o / libc.a —— 见坑 2）
cat > "$OUT/_probe.c" <<'EOF'
#include <stdio.h>
int main(void){puts("probe");return 0;}
EOF
"$ZIG" cc -target $TARGET -static -Os "$OUT/_probe.c" -o "$OUT/_probe"

pick() {                       # 在 zig 缓存里挑出 armeb 的那一份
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
RT=$(pick libcompiler_rt.a); ZIGC=$(pick libzigc.a)
# NO_RT=1：不链接 zig 缓存里那份「按 ARMv7 预编译」的 compiler_rt。
# 实测：成品里唯一残留的 1 个 movw/movt 和 5 个 sdiv，正是它被拉进来才有的
# （我们自编的那份排在前面，只有缺符号时 ld 才会去翻它）。
[ "$NO_RT" = "1" ] && RT=""
[ -n "$RT" ] && for v in RT; do eval "x=\$$v"; [ -n "$x" ] || { echo "error: 找不到 $v" >&2; exit 1; }; done
[ -n "$ZIGC" ] || { echo "error: 找不到 ZIGC" >&2; exit 1; }

# STRICT=1：链接时不加 --unresolved-symbols=ignore-all（用来验证"真的不缺符号"）
IGN="--unresolved-symbols=ignore-all"
[ "$STRICT" = "1" ] && IGN=""

# --- 0.1b 自己编一份 compiler_rt（坑 5） ------------------------------------
# zig 缓存里的 libcompiler_rt.a 是**按 ARMv7 预编译**的成品：软浮点函数
# （__aeabi_dadd/ddiv/dmul/d2iz/f2d/...）里用 movw/movt 搬常数，那是 ARMv6T2
# 才有的指令，这颗 ARM1176 执行它 = SIGILL。
# 表现：只有碰浮点的 4 个 applet 会死 —— awk、seq、hexdump/od(libbb/dump.o)、ntpd。
# 逐函数扫 .text 的 movw/movt/udiv/sdiv 就能看到：原二进制约 35 个函数命中，
# 其中整组是 compiler_rt 的浮点例程。
# 解法：用同一套 -mcpu 从 zig 的源码重编一份，链接时排在预编译那份**前面**。
CRT="$OUT/compiler_rt/libcompiler_rt.a"
if [ ! -f "$CRT" ]; then
    mkdir -p "$OUT/compiler_rt"
    ZLIB=$(dirname "$(readlink -f "$ZIG")")/lib          # zig env 在 0.17 上不保证是 JSON
    "$ZIG" build-lib -target $TARGET -mcpu=arm926ej_s -O ReleaseSmall -fPIC \
        --name compiler_rt "$ZLIB/compiler_rt.zig" -femit-bin="$CRT"
fi
# --- 0.1c __sync_* 补齐（坑 6） --------------------------------------------
# 自编 compiler_rt 的 atomics 模块会引用 30 个 __sync_*（libgcc 才提供）。
# 以前靠 --unresolved-symbols=ignore-all 把它们当 0 糊过去；现在给真实现
# （单核单线程，非原子就够），于是可以把 ignore-all 彻底去掉。
SHIM="$OUT/sync_shims.o"
if [ ! -f "$SHIM" ] || [ "$HERE/../src/armv6_sync.c" -nt "$SHIM" ]; then
    "$ZIG" cc -target $TARGET -mcpu=arm926ej_s -Os -c "$HERE/../src/armv6_sync.c" -o "$SHIM"
fi

echo "== 运行时库"; echo "  compiler_rt: $RT"; echo "  compiler_rt(自编): $CRT"; echo "  libzigc:     $ZIGC"

# --- 0.2 从源码编 musl（armeb / static / -mcpu=arm926ej_s）
if [ -f "$MUSL_PREFIX/lib/libc.a" ]; then
    echo "== musl 已存在，跳过：$MUSL_PREFIX/lib/libc.a"
else
    echo "== 从源码编译 musl -> $MUSL_PREFIX"
    [ -d "$OUT/musl-src" ] || git clone -q "$MUSL_REPO" "$OUT/musl-src"
    ( cd "$OUT/musl-src" && git fetch -q origin && git checkout -q "$MUSL_COMMIT" )
    cat > "$OUT/musl-cc.sh" <<EOF
#!/bin/sh
exec "$ZIG" cc -target $TARGET -mcpu=arm926ej_s "\$@"
EOF
    chmod +x "$OUT/musl-cc.sh"
    ( cd "$OUT/musl-src" && make distclean >/dev/null 2>&1 || true
      CC="$OUT/musl-cc.sh" AR=ar RANLIB=ranlib CFLAGS="-Os" \
        ./configure --prefix="$MUSL_PREFIX" --disable-shared --enable-static
      make -j"$(nproc)" ARCH=arm
      make install )
fi
for f in crt1.o libc.a; do
    [ -f "$MUSL_PREFIX/lib/$f" ] || { echo "error: 缺 $MUSL_PREFIX/lib/$f" >&2; exit 1; }
done
echo "== musl: $MUSL_PREFIX/lib/libc.a ($(wc -c < "$MUSL_PREFIX/lib/libc.a") B)"

# --- 1. BE32 + 自编 musl 的链接包装器
cat > "$OUT/cc.sh" <<EOF
#!/bin/sh
ZIG=$ZIG
MUSL=$MUSL_PREFIX
RT=$RT
CRT=$CRT
SHIM=$SHIM
ZIGC=$ZIGC
# 把 GCC 专有参数滤掉：busybox 的 cc-option 探测有时会误判"zig 也支持"
# （-fno-guess-branch-probability / -finline-limit=0 / -falign-*=…），
# 那些只影响优化，丢掉不影响正确性，但 clang 会直接报未知选项。
ARGS=""
for a in "\$@"; do
  case "\$a" in
    -fno-guess-branch-probability|-fno-builtin-strlen|-finline-limit=*|\
    -falign-functions=*|-falign-jumps=*|-falign-labels=*|-falign-loops=*) continue ;;
  esac
  ARGS="\$ARGS \$a"
done
for a in "\$@"; do
  [ "\$a" = "-c" ] && exec "\$ZIG" cc -target $TARGET -mcpu=arm926ej_s -Os \\
      -nostdinc -isystem "\$MUSL/include" \$ARGS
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
# --strip-all：本仓库留二进制不留符号表，省 ~1 MB（宿主 strip 不认 ARM 大端）
# --unresolved-symbols=ignore-all：现在只是兜底（strip 掉后仍缺符号时不至于链接失败）。
# __sync_* 已经有真实现（$SHIM），所以正常情况下一个未定义符号都不该有。
exec "\$ZIG" ld.lld -static --gc-sections --strip-all $IGN \\
     -o "\$out" "\$MUSL/lib/crt1.o" \\
     --start-group \$objs "\$MUSL/lib/libc.a" "\$CRT" "\$SHIM" "\$RT" "\$ZIGC" --end-group -e _start
EOF
chmod +x "$OUT/cc.sh"

# --- 2. 取源码 + 打 lld 兼容补丁 + 用上面的配置
cd "$OUT"
[ -d bb ] || git clone -q https://github.com/mirror/busybox bb
cd bb
git checkout -q "$BB_COMMIT" 2>/dev/null || true

# --- 1.5 r59: init 收尸补丁 ---------------------------------------------------
#   真机（r58，relay/out/0045.json）实测：/proc/1 的 SigBlk 是 0、SigCgt 只有 SIGTSTP，
#   僵尸的 ppid 全是 1，而且 kill -17 1 完全无效。结论：init 卡在
#   `check_delayed_sigs(NULL)` 里的 rt_sigtimedwait —— SIGCHLD 在 init 里实际上没有被
#   屏蔽（掩码为 0），所以它永远不会变成 pending，sigtimedwait 永不返回，主循环里那句
#   waitpid(-1, WNOHANG) 一辈子执行不到。收养来的孤儿退一个躺一个（21 分钟 26 个）。
#   修法：把这次无限期等待改成 1 秒超时 —— sigtimedwait 每秒返回一次（-EAGAIN），主循环
#   随之每秒跑一遍 waitpid(-1)，僵尸最多躺 1 秒。CPU 代价可以忽略。
python3 - <<'PY'
p='init/init.c'
s=open(p).read()
old='\t\tcheck_delayed_sigs(NULL); /* NULL timespec makes it wait */'
if old in s:
    s=s.replace(old,
        '\t\t{ struct timespec _ts1 = { 1, 0 }; check_delayed_sigs(&_ts1); }'
        ' /* r59: 1s timeout, see build_busybox_armeb.sh */', 1)
    open(p,'w').write(s)
    print("  init/init.c: sigtimedwait 改成 1 秒超时（收尸修复）")
elif 'r59: 1s timeout' in s:
    print("  init/init.c: 收尸补丁已打过")
else:
    raise SystemExit("  !! init/init.c 里找不到 check_delayed_sigs(NULL)，补丁失效")
PY

python3 - <<'PY'
p='scripts/trylink'
s=open(p).read()
s=s.replace(' -Wl,--warn-common','').replace('-Wl,--warn-common ','')
s=s.replace('\techo "-Wl,-Map,$EXE.map -Wl,--verbose"','\techo ""')
open(p,'w').write(s)

# ★★ 坑 4：clang + ARM 会让 busybox 的 "const 指针 hack" 乱序
#   libbb.h 把 ptr_to_globals 声明成 const，靠 not_const_pp() 里的内联汇编骗过
#   编译器再写值。clang 的 ARM 后端会把随后的 load 提到 store 之前 —— 于是
#   INIT_G() 之后第一次碰 G 的字段，用的是**旧的**（NULL）指针：
#       ldr sb,[&ptr_to_globals]   ← 先读（还是 0）
#       str r0,[&ptr_to_globals]
#       str r0,[sb,#0x84]          ← 往地址 0x84 写 → SIGSEGV
#   真机表现：awk / httpd 一进 main 就 Segmentation fault（sed 等侥幸没事）。
#   上游给的正解就是关掉这个优化：-DBB_GLOBAL_CONST=（见 libbb.h 注释），
#   顺手把 clang 分支也废掉，让代码退化成最朴素的 *(void**)pptr = v。
for p in ('include/libbb.h', 'libbb/const_hack.c'):
    s=open(p).read()
    s=s.replace('#if defined(__clang_major__) && __clang_major__ >= 9',
                '#if 0 /* SB6120: clang/ARM 在这里会乱序，见 tools/build_busybox_armeb.sh 坑 4 */')
    open(p,'w').write(s)
PY
cp "$CONFIG" .config
yes "" | make ARCH=arm oldconfig >/dev/null 2>&1
make clean >/dev/null 2>&1 || true
# SKIP_STRIP=y：宿主 strip 不认 ARM 大端 ELF（真正的裁剪在链接期 --strip-all）
make -j"$(nproc)" ARCH=arm HOSTCC=gcc SKIP_STRIP=y CC="$OUT/cc.sh" busybox

cp busybox "$OUT/busybox-musl"

# --- 3. 自检
echo "== 自检"
python3 - "$OUT/busybox-musl" <<'PY'
import struct,sys
d=open(sys.argv[1],'rb').read()
flags=struct.unpack('>I',d[36:40])[0]
assert struct.unpack('>H',d[18:20])[0]==40, "不是 ARM"
assert d[5]==2, "不是大端"
assert not (flags & 0x00800000), "这是 BE8！会 SIGILL"
# errno 必须走运行期函数指针（ldr r0,[pc]; ldr r0,[r0]; blx r0; sub r0,r0,#0x5c）
good = bytes.fromhex('e59f000ce5900000e12fff30e240005c')
assert good in d, "找不到间接 __get_tp 版 __errno_location —— musl 又内联 mrc 了？"
print("  架构 ARM 大端, e_flags=0x%08x (BE32)" % flags)
print("  __errno_location 走 __a_gettp_ptr 间接调用  ✓")
print("  大小 %d B" % len(d))
PY
ls -l "$OUT/busybox-musl"
gzip -9 -c "$OUT/busybox-musl" | wc -c | awk '{print "  gzip-9 ≈ "$1" B"}'

# --- 4. applet 清单：固件打包时靠它决定给哪些 applet 建符号链接 -------------
#      （清单来自 include/applet_tables.h —— 就是 busybox --list 的数据源）
python3 - "$OUT/bb/include/applet_tables.h" "$OUT/busybox-applets.txt" <<'PY'
import re, sys
s = open(sys.argv[1]).read()
i = s.index('applet_names[]')
parts = []
for m in re.finditer(r'"([^"]*)"', s[i:]):
    parts += m.group(1).split('\x00')
names = sorted(set(p for p in parts if p and not p.startswith('\\')))
open(sys.argv[2], 'w').write('\n'.join(names) + '\n')
print("  applet 数：%d" % len(names))
PY
if ! cmp -s "$OUT/busybox-applets.txt" "$HERE/busybox-armeb-applets.txt"; then
    echo "  ⚠ applet 清单变了 —— 请把 $OUT/busybox-applets.txt 覆盖到 tools/busybox-armeb-applets.txt"
    diff "$HERE/busybox-armeb-applets.txt" "$OUT/busybox-applets.txt" | head -20 || true
fi
