#!/bin/sh
# Build the reference SquashFS 3.3 / LZMA (sqlzma, "grml" flavour) tools used to
# create the root filesystem of the released SB6120 images.
#
#   ./tools/build-mksquashfs.sh [workdir]
#
# Output: <workdir>/squashfs3.3/squashfs-tools/mksquashfs (and unsquashfs).
#
# Why this exact source: the SB6120 kernel (2.6.18_pro500) contains
#   "squashfs: version 3.3 (2007/10/31) Phillip Lougher"
#   "LZMA suppport for slax.org by jro"
# i.e. SquashFS 3.3 with Junjiro Okajima's sqlzma LZMA patch, magic 'qshs'.
# tools/sqfs3_pack.py reproduces that layout but its output was rejected by the
# stock kernel ("No filesystem could mount root"), so released images are packed
# with this reference implementation instead.
#
# Build deps: gcc, g++, make, git, and zlib headers (zlib1g-dev).  Set ZINC to a
# directory that holds zlib.h + zconf.h if they are not in /usr/include.
set -e

WORK=${1:-/tmp/sb6120-mksquashfs}
ZINC=${ZINC:-}
REPO=https://github.com/mirror/firmware-mod-kit
SUB=src/others/squashfs-3.3-grml-lzma

command -v gcc >/dev/null || { echo "need gcc/g++/make" >&2; exit 1; }

if [ ! -d "$WORK/$SUB" ]; then
    mkdir -p "$WORK"
    git clone --filter=blob:none --sparse --depth 1 "$REPO" "$WORK" 2>/dev/null ||
        git clone --filter=blob:none --sparse "$REPO" "$WORK"
    ( cd "$WORK" && git sparse-checkout set "$SUB" )
fi

# zlib 头文件：容器里常常只装了 libz.so.1，没有 zlib.h。这时直接从源码编一份
# （github.com/madler/zlib），既不依赖 root，也不用装 -dev 包。
ZLIB_LIB="$ZL"
if [ -z "$ZINC" ] && [ ! -e /usr/include/zlib.h ]; then
    if [ ! -e "$WORK/zlib-src/zlib.h" ]; then
        echo "zlib.h 不存在，从源码编一份到 $WORK/zlib-prefix"
        git clone --depth 1 -q https://github.com/madler/zlib "$WORK/zlib-src" ||
            { echo "cannot fetch zlib" >&2; exit 1; }
        ( cd "$WORK/zlib-src" && ./configure --prefix="$WORK/zlib-prefix" >/dev/null &&
          make -s -j4 >/dev/null && make -s install >/dev/null ) || exit 1
    fi
    ZINC="$WORK/zlib-prefix/include"
    ZLIB_LIB="-L$WORK/zlib-prefix/lib"
fi

CC_EXTRA="-fcommon -include sys/sysmacros.h"
if [ -n "$ZINC" ]; then
    CC_EXTRA="$CC_EXTRA -I$ZINC"
fi

SRC=$WORK/$SUB
export Sqlzma=$SRC
export LzmaC=$SRC/lzma/C/Compress/Lzma
export LzmaAlone=$SRC/lzma/CPP/7zip/Compress/LZMA_Alone

# zlib: when only the runtime library is installed, link it directly
LZ="$ZLIB_LIB"
if [ -z "$LZ" ] && [ ! -e /usr/lib/x86_64-linux-gnu/libz.so ] && [ -e /usr/lib/x86_64-linux-gnu/libz.so.1 ]; then
    mkdir -p "$WORK/zlib"
    ln -sf /usr/lib/x86_64-linux-gnu/libz.so.1 "$WORK/zlib/libz.so"
    LZ="-L$WORK/zlib"
fi

make -C "$SRC" CC="gcc $CC_EXTRA" CXX="g++ $CC_EXTRA" LDFLAGS="$LZ" 2>&1 |
    tail -3

TOOLS=$SRC/squashfs3.3/squashfs-tools
# the tools sub-make needs Sqlzma in its own environment
( cd "$TOOLS" && make CC="gcc $CC_EXTRA" CXX="g++ $CC_EXTRA" LDFLAGS="$LZ" 2>&1 | tail -3 )

echo
echo "built: $TOOLS/mksquashfs"
"$TOOLS/mksquashfs" 2>&1 | head -3 || true
