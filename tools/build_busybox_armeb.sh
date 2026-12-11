#!/bin/sh
# 用 zig 交叉编译一份"现代 busybox"给 SB6120（ARM1176JZ-S，**大端** ARMv6TEJ，2.6.18 内核）。
#
# 为什么需要它：板子自带的 busybox 1.15.2 缺 sed / awk / find / head / tail / wc /
# xargs / nc / httpd 等一大批 applet，写脚本很难受；而本仓库所在的沙箱里没有
# armeb 工具链。zig 自带 LLVM + musl 源码，能直接产出 armeb 静态二进制。
#
# 产物：device/bin/busybox-musl（466 KB，musl 静态，raw syscall 之外不依赖任何 .so）
#
# 用法：  ./tools/build_busybox_armeb.sh /tmp/bb-build
# 依赖：  pip install ziglang   （提供 $ZIG，默认下文路径）
set -e

OUT=${1:-/tmp/bb-build}
ZIG=${ZIG:-/usr/local/lib/python3.11/dist-packages/ziglang/zig}
BB_COMMIT=371fe9f           # github.com/mirror/busybox，实测可用
CONFIG=$(cd "$(dirname "$0")" && pwd)/busybox-armeb.config

export ZIG_GLOBAL_CACHE_DIR=${ZIG_GLOBAL_CACHE_DIR:-/tmp/zigcache}
export ZIG_LOCAL_CACHE_DIR=${ZIG_LOCAL_CACHE_DIR:-/tmp/zigcache}

mkdir -p "$OUT"
cd "$OUT"
[ -d bb ] || git clone -q https://github.com/mirror/busybox bb
cd bb
git checkout -q "$BB_COMMIT" 2>/dev/null || true

# --- 三处必须打的小补丁（zig 的 lld 不认 GNU ld 的这些参数）------------------
# 1) scripts/trylink 硬编码了 -Wl,--warn-common / -Wl,-Map,xxx.map / -Wl,--verbose，
#    lld 直接报 "unsupported linker arg"。
python3 - <<'PY'
p='scripts/trylink'
s=open(p).read()
s=s.replace(' -Wl,--warn-common','').replace('-Wl,--warn-common ','')
s=s.replace('\techo "-Wl,-Map,$EXE.map -Wl,--verbose"','\techo ""')
open(p,'w').write(s)
PY
# 2) 配置文件里已经关掉了 CONFIG_SHA1_HWACCEL/SHA256_HWACCEL（x86 SHA-NI 代码在
#    交叉编译时会引用未定义的 sha1_process_block64_shaNI）和 CONFIG_TC（musl 头里
#    没有 CBQ 常量），不需要额外处理。

cp "$CONFIG" .config
yes "" | make ARCH=arm oldconfig >/dev/null 2>&1

# 3) SKIP_STRIP=y：宿主的 strip 不认识 ARM 大端 ELF，直接跳过（产物 466 KB 未压缩，
#    进 squashfs 后约 259 KB）。
make -j"$(nproc)" ARCH=arm HOSTCC=gcc SKIP_STRIP=y \
     CC="$ZIG cc -target armeb-linux-musleabi -mcpu=arm1176jz_s -Os -static" \
     busybox

cp busybox "$OUT/busybox-musl"
echo "== 产物"
ls -l "$OUT/busybox-musl"
gzip -9 -c "$OUT/busybox-musl" | wc -c | awk '{print "  gzip-9 ≈ "$1" B"}'
echo "== applet 数"
strings -n 2 "$OUT/busybox-musl" | grep -cE '^(sed|awk|find|head|tail|wc|nc|httpd|crond)$' || true
