#!/bin/sh
# 给 SB6120（Motorola/ARRIS Puma5，ARM1176JZF-S = ARMv6 大端，无 VFP）编 dropbear。
#
#   ./tools/build_dropbear_armeb.sh [workdir]
#
# 前置：先跑过 ./tools/build_busybox_armeb.sh（默认 /tmp/bb），
#       本脚本复用它的 musl 头文件/库和自编 compiler_rt（BB=<dir> 可覆盖）。
#
# 为什么要有这个脚本：
#   仓库里原来的 device/bin/dropbear 是**别人编好的 blob**，一用就 Illegal instruction。
#   根因和 busybox 的 awk 一样 —— 预编译二进制里带着 ARMv7 指令（movw/movt/sdiv/bfi…），
#   这颗 CPU 只有 ARMv6。唯一可靠的办法是用 armeb + arm926ej_s 从头编。
#
# 产物：<workdir>/src/dropbear、<workdir>/src/dropbearkey（已 strip，静态，大端 BE32）
set -e

WORK=${1:-/tmp/sb6120-dropbear}
BB=${BB:-/tmp/bb}
REPO=${DROPBEAR_REPO:-https://github.com/mkj/dropbear}
PIN=${DROPBEAR_PIN:-30af07774f6addd195f87db13e1a009e9973d3a6}   # 2026.95
ZIG=${ZIG:-$(command -v zig || echo /usr/local/lib/python3.11/dist-packages/ziglang/zig)}

MUSL=$BB/musl-armeb
CRT=$BB/compiler_rt/libcompiler_rt.a
[ -f "$MUSL/lib/libc.a" ] || { echo "缺 $MUSL/lib/libc.a：先跑 tools/build_busybox_armeb.sh $BB" >&2; exit 1; }
[ -f "$CRT" ]             || { echo "缺 $CRT：先跑 tools/build_busybox_armeb.sh $BB" >&2; exit 1; }

# zig 缓存里那份「别人按 ARMv7 编的」compiler_rt 和 libzigc —— 只用来兜底解析符号，
# 真正的软浮点走 $CRT（排在前面）。
CACHE=$(dirname "$ZIG")/../.cache
[ -d "$CACHE" ] || CACHE=/tmp/zigcache
RT=$(ls "$CACHE"/o/*/libcompiler_rt.a 2>/dev/null | grep -v "^$CRT$" | head -1 || true)
ZIGC=$(ls "$CACHE"/o/*/libzigc.a 2>/dev/null | head -1 || true)

SRC=$WORK/src
if [ ! -d "$SRC/.git" ]; then
    mkdir -p "$WORK"
    git clone --filter=blob:none --no-checkout "$REPO" "$SRC" 2>/dev/null ||
        git clone "$REPO" "$SRC"
    ( cd "$SRC" && git checkout -q "$PIN" 2>/dev/null || true )
fi
cd "$SRC"

# ---- 本地裁剪：后量子 KEX 占了将近一半体积，这套机器上没必要 -------------------
cat > localoptions.h <<'EOF'
/* SB6120：去掉后量子 KEX（客户端仍可协商 curve25519 / ecdh / dh-group14） */
#define DROPBEAR_SNTRUP761 0
#define DROPBEAR_MLKEM768 0
EOF

# ---- 编译器包装：编译走 zig cc，链接用手写 ld.lld（要 --gc-sections + BE32 + 我们的 libc）
cat > cc-arm.sh <<EOF
#!/bin/sh
ZIG=$ZIG
MUSL=$MUSL
CRT=$CRT
RT=$RT
ZIGC=$ZIGC
T="-target armeb-linux-musleabi -mcpu=arm926ej_s -Os"
for a in "\$@"; do
  [ "\$a" = "-c" ] && exec "\$ZIG" cc \$T -nostdinc -isystem "\$MUSL/include" \\
      -Werror=implicit-function-declaration -Werror=implicit-int "\$@"
done
out=""; objs=""; prev=""; cfiles=""
for a in "\$@"; do
  if [ "\$prev" = "o" ]; then out=\$a; prev=""; continue; fi
  case "\$a" in
    -o) prev=o ;;
    *.o|*.a) objs="\$objs \$a" ;;
    *.c) cfiles="\$cfiles \$a" ;;
  esac
done
[ -n "\$out" ] || out=a.out
tmp=""
for c in \$cfiles; do
  o="/tmp/ccarm.\$\$.\$(basename "\$c" .c).o"
  "\$ZIG" cc \$T -nostdinc -isystem "\$MUSL/include" \\
      -Werror=implicit-function-declaration -Werror=implicit-int -c "\$c" -o "\$o" || exit 1
  objs="\$objs \$o"; tmp="\$tmp \$o"
done
# --unresolved-symbols=ignore-all：自编 compiler_rt 是单个大对象，会带出自己的 __sync_* 引用
"\$ZIG" ld.lld -static --gc-sections --strip-all --unresolved-symbols=ignore-all -o "\$out" \\
   "\$MUSL/lib/crt1.o" --start-group \$objs "\$MUSL/lib/libc.a" "\$MUSL/lib/libcrypt.a" \\
   "\$MUSL/lib/libm.a" "\$CRT" \$RT \$ZIGC --end-group -e _start
rc=\$?
[ -n "\$tmp" ] && rm -f \$tmp
exit \$rc
EOF
chmod +x cc-arm.sh

# ---- configure ---------------------------------------------------------------
# ac_cv_func_*=no：这几个"函数存不存在"的探测会因为链接时忽略未定义符号而假阳性
# （HAVE_MACH_ABSOLUTE_TIME / HAVE_MEMSET_S / HAVE_LOGIN 都是这么来的），
# 编出来就是 dbutil.c、loginrec.c、dbhelpers.c 里的编译错误。
rm -f config.h config.status
env CC="$SRC/cc-arm.sh" \
    ac_cv_func_mach_absolute_time=no ac_cv_func_mach_timebase_info=no \
    ac_cv_func_memset_s=no ac_cv_func_login=no ac_cv_func_logout=no \
    ac_cv_func_logwtmp=no ac_cv_func_pututline=no ac_cv_func_pututxline=no \
    ac_cv_func_updwtmp=no ac_cv_func_updwtmpx=no \
    ./configure --host=armeb-linux --enable-static --enable-bundled-libtom \
        --disable-zlib --disable-harden \
        --disable-lastlog --disable-utmp --disable-utmpx --disable-wtmp --disable-wtmpx \
    > "$WORK/configure.log" 2>&1 || { tail -20 "$WORK/configure.log"; exit 1; }

# configure 仍会把 HAVE_LOGIN 等定义进去（缓存变量对某些宏无效），直接抹掉
for h in LOGIN LOGOUT LOGWTMP UPDWTMP UPDWTMPX PUTUTLINE PUTUTXLINE; do
    sed -i "s|^#define HAVE_${h} 1|/* #undef HAVE_${h} */|" config.h
done

# ---- build -------------------------------------------------------------------
# r82: 多编一个 sftp-server —— WinSCP / FileZilla / 手机上的文件管理器默认走 SFTP，
#      板上原先只有 dropbear，缺了它就只能退到 SCP 模式。
CCARM_IGNORE=1 make -j4 PROGRAMS="dropbear dropbearkey sftp-server" > "$WORK/make.log" 2>&1 || {
    grep -m5 "error:" "$WORK/make.log"; exit 1; }

ls -l dropbear dropbearkey sftp-server 2>/dev/null || ls -l dropbear dropbearkey
python3 - "$SRC/dropbear" "$SRC/dropbearkey" "$SRC/sftp-server" <<'PY'
import struct, sys
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_BIG_ENDIAN
REAL = {'movw','movt','sdiv','udiv','bfi','bfc','ubfx','sbfx'}
md = Cs(CS_ARCH_ARM, CS_MODE_ARM | CS_MODE_BIG_ENDIAN)
bad = 0
for p in sys.argv[1:]:
    d = open(p, 'rb').read()
    b32 = lambda o: int.from_bytes(d[o:o+4], 'big'); b16 = lambda o: int.from_bytes(d[o:o+2], 'big')
    shoff, shent, shnum, shstr = b32(32), b16(46), b16(48), b16(50)
    secs = [struct.unpack_from('>10I', d, shoff + i*shent) for i in range(shnum)]
    hs = secs[shstr]
    name = lambda k: (lambda b: d[b:d.index(b'\0', b)].decode())(hs[4] + k)
    text = [s for s in secs if name(s[0]) == '.text'][0]
    hits = {}
    for i in md.disasm(d[text[4]:text[4]+text[5]], 0):
        if i.mnemonic in REAL: hits[i.mnemonic] = hits.get(i.mnemonic, 0) + 1
    ok = (d[5] == 2 and b16(18) == 40 and b32(36) == 0x05000200 and not hits)
    print("  %-12s %7d B  EI_DATA=%d mach=%d flags=0x%08x  ARMv7=%s  %s"
          % (p.split('/')[-1], len(d), d[5], b16(18), b32(36),
             hits or "无", "OK" if ok else "!!! 不合格"))
    bad += 0 if ok else 1
sys.exit(1 if bad else 0)
PY
echo "== OK：$SRC/dropbear  $SRC/dropbearkey"
