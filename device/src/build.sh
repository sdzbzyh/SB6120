#!/bin/sh
# Cross-compile sbflash for the SB6120 (ARM1176, big-endian, uClibc 0.9.29).
#
# Toolchain: the TI Puma5 one published by Motorola/ARRIS
#   armeb-linux-uclibc-gcc 4.2.0 (TI-Puma5)     e.g. /opt/armeb-linux/ti-puma5/usr/bin
# Set CROSS_COMPILE to the prefix, or put the compiler in PATH.
set -e
CC=${CROSS_COMPILE:-armeb-linux-uclibceabi-}gcc
command -v "$CC" >/dev/null 2>&1 || {
    echo "error: $CC not found." >&2
    echo "  install the TI Puma5 toolchain from SB_KOMODO-1.0.6.x-SCMxx.tar.bz2" >&2
    echo "  (puma5_toolchain), then:  export PATH=/opt/armeb-linux/ti-puma5/usr/bin:\$PATH" >&2
    exit 1
}
"$CC" -v 2>&1 | grep -q "TI-Puma5" && echo "using TI Puma5 toolchain: $CC"
$CC -Os -s -static -o sbflash sbflash.c
ls -l sbflash
file sbflash 2>/dev/null || true
