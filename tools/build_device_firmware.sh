#!/bin/sh
# Build the SB6120 device firmware from the factory tree + this repo's overlay.
#
#   ./tools/build_device_firmware.sh [workdir]          # default /tmp/sb6120-build
#
# Output (in the workdir, plus copies into firmware/ if --install is given):
#   rfs.sqfs                       root filesystem (SquashFS 3.1 big-endian LZMA)
#   sb6120-web-<ver>.bin           full 8 MB programmer image (slot 1 + env hook)
#   puma5_ubfi-<ver>.bin           slot-1 slice for `run update1` over TFTP
#
# What it changes relative to the factory 1.0.6.14 rootfs (everything else is
# byte-identical to extracted/rootfs-1.0.6.14):
#
#   /usr/sbin/sbflash              static ARM big-endian tool (device/bin/sbflash)
#   /www/index.html, /www/cgi-bin/{api,diag,sh}    our web console + diagnostics
#   /etc/init.d/websrv             start/stop/watch the console on port 80
#   /etc/init.d/rcS                start it (and its watchdog) before the final exec
#   /etc/scripts/system.pcd        TI logger --output=/var/log/messages
#                                  (default is /dev/console = serial flood)
#   /etc/scripts/docsis.pcd        RULE = MOTO_WEB -> ACTIVE = NO
#                                  (pcd starts the Motorola UI on :80 *after* rcS
#                                   and respawns it, so we must disable the rule
#                                   rather than race it; found on hardware)
#
# Requirements: tools/build-mksquashfs.sh already built (see docs/tools.md §, its
# path in $MKSQUASHFS), python3, and SB6120.bin in the repo root.
set -e

WORK=${1:-/tmp/sb6120-build}
VER=${VER:-1.0.6.15}
REPO=$(cd "$(dirname "$0")/.." && pwd)
MKSQUASHFS=${MKSQUASHFS:-/tmp/sb6120-mksquashfs/src/others/squashfs-3.3-grml-lzma/squashfs3.3/squashfs-tools/mksquashfs}
OVERLAY=0
[ "$2" = "--install" ] && OVERLAY=1

cd "$REPO"
[ -x "$MKSQUASHFS" ] || { echo "missing mksquashfs: $MKSQUASHFS (run tools/build-mksquashfs.sh)" >&2; exit 1; }
[ -f SB6120.bin ] || { echo "missing SB6120.bin" >&2; exit 1; }

RFS="$WORK/rfs"
rm -rf "$WORK/rfs" "$WORK/rfs.sqfs"
mkdir -p "$WORK"

echo "== 1/5 root filesystem tree"
cp -a extracted/rootfs-1.0.6.14 "$RFS"
mkdir -p "$RFS/www/cgi-bin"
cp device/www/index.html        "$RFS/www/"
cp device/www/cgi-bin/api       "$RFS/www/cgi-bin/api"
cp device/www/cgi-bin/diag      "$RFS/www/cgi-bin/diag"
cp device/www/cgi-bin/sh        "$RFS/www/cgi-bin/sh"
cp device/bin/sbflash           "$RFS/usr/sbin/sbflash"
cp device/etc/init.d/websrv     "$RFS/etc/init.d/websrv"
cp device/etc/init.d/logcap     "$RFS/etc/init.d/logcap"
chmod 755 "$RFS/www/cgi-bin/api" "$RFS/www/cgi-bin/diag" "$RFS/www/cgi-bin/sh" \
          "$RFS/usr/sbin/sbflash" "$RFS/etc/init.d/websrv" "$RFS/etc/init.d/logcap"
# ti_webserver 的默认文档是 index.htm（原厂 /mot/web 里就是它），两个名字都给
cp "$RFS/www/index.html" "$RFS/www/index.htm"

echo "== 1.5/5 空目录骨架（git 不保存空目录，从原厂镜像里补回来）"
# /nvram、/proc、/sys、/var、/usr/www* 这些目录在树里是空的，git 不会保存它们；
# 缺了 /nvram 会导致 rcS 的 mount 失败（DOCSIS 证书就读不到），缺了 /proc 更严重。
rm -rf "$WORK/factory" "$WORK/factory_tree"
python3 tools/ubfi_tool.py unpack SB6120.bin 0x40000 "$WORK/factory" >/dev/null
python3 tools/sqfs3_extract.py "$WORK/factory/rootfs.sqfs" 0 \
    "$(stat -c%s "$WORK/factory/rootfs.sqfs")" "$WORK/factory_tree" >/dev/null
missing=0
( cd "$WORK/factory_tree" && find . -type d ) | while read -r d; do
    [ "$d" = "." ] && continue
    if [ ! -d "$RFS/$d" ]; then
        mkdir -p "$RFS/$d"
        echo "   + $d"
    fi
done
echo "   目录数：原厂 $(find "$WORK/factory_tree" -type d | wc -l) / 新树 $(find "$RFS" -type d | wc -l)"

echo "== 2/5 rcS + docsis.pcd"
python3 - "$RFS" <<'PY'
import io, re, sys
rfs = sys.argv[1]

# --- rcS: start the console and its supervisor before the final exec --------
p = rfs + "/etc/init.d/rcS"
s = open(p, "rb").read()
mark = b"# If startup is disabled, run the watchdog manually"

# --- 真正的静音点：rcS 自己（它是所有 DSDK 守护进程的 stdout 祖先）-------------
# --- r6: 进度标记。串口是“网页打不开”时唯一还能用的通道，rcS 每走几步就往
# /dev/console 写一行 [rcS] N: xxx；真正的静音放在我们这一块的末尾。
marks = [
    (b'mount -n /proc\n',
     b'mount -n /proc\necho "[rcS] 1: /proc mounted" > /dev/console\n'),
    (b'(cd /; tar xf var.tar)\n',
     b'(cd /; tar xf var.tar)\necho "[rcS] 2: /dev,/var mounted + var.tar unpacked" > /dev/console\n'),
    (b'udevstart\n',
     b'udevstart\necho "[rcS] 3: udevstart done" > /dev/console\n'),
    (b"# Setup hostname\n",
     b'echo "[rcS] 4: nvram + hostname done" > /dev/console\n# Setup hostname\n'),
]
if b"[rcS] 1:" not in s:
    for _a, _b in marks:
        if _a not in s:
            raise SystemExit("rcS: marker anchor not found: %r" % _a)
        s = s.replace(_a, _b, 1)
    open(p, "wb").write(s)
    print("   rcS: 进度标记 1..4 已插入")
else:
    print("   rcS: markers already present")

block = (b"# ---- SB6120 web console (see device/README.md) ----\n"
         b"echo \"[rcS] 5: our block start\" > /dev/console\n"
         b"mkdir -p /var/log /var/tmp /var/run 2>/dev/null\n"
         b"[ -f /var/log/messages ] || : > /var/log/messages\n"
         # udev of this rootfs only renames ttys; the mtd char nodes never appear,
         # so sbflash (env/backup/flash) had nothing to open.  MTD char = 90,2N;
         # mtdblock = 31,N.
         b"i=0; while [ $i -le 7 ]; do\n"
         b"  [ -e /dev/mtd$i ] || mknod /dev/mtd$i c 90 $((i*2))\n"
         b"  [ -e /dev/mtdblock$i ] || mknod /dev/mtdblock$i b 31 $i\n"
         b"  i=$((i+1))\n"
         b"done\n"
         b"echo \"[rcS] 6: mtd nodes ok\" > /dev/console\n"
         b"if [ -x /etc/init.d/websrv ]; then\n"
         b"    /etc/init.d/websrv start\n"
         b"    /etc/init.d/websrv watch &\n"
         b"fi\n"
         b"echo \"[rcS] 7: websrv started\" > /dev/console\n"
         b"if [ -x /etc/init.d/logcap ]; then\n"
         b"    /etc/init.d/logcap &\n"
         b"fi\n"
         # 串口终端模式（echo + canonical + ICRNL）。timeout 兜底：万一 open() 卡住等载波，
         # 也不能把 rcS 拖死（rcS 死 = 没人喂看门狗 = 42 秒复位）。
         b"if [ -x /usr/sbin/sbflash ]; then\n"
         b"    echo \"[rcS] 8: tty setup ...\" > /dev/console\n"
         b"    timeout 3 /usr/sbin/sbflash tty set > /dev/console 2>&1\n"
         b"    echo \"[rcS] 9: tty setup done\" > /dev/console\n"
         b"fi\n"
         b"( sleep 45; echo 4 > /proc/sys/kernel/printk ) &\n"
         # 最后才静音：此后 rcS -> runall -> pcd -> DSDK 守护进程全写 /dev/null
         b"echo \"[rcS] 10: daemons silenced, console quiet from here\" > /dev/console\n"
         b"exec >/dev/null 2>&1\n\n")
if b"SB6120 web console" not in s:
    i = s.find(mark)
    if i < 0:
        raise SystemExit("rcS: anchor not found")
    s = s[:i] + block + s[i:]
    open(p, "wb").write(s)
    print("   rcS: websrv start/watch inserted")
else:
    print("   rcS: already patched")

# --- inittab: 串口刷屏与串口 shell -----------------------------------------
# 原厂:  tts/0::sysinit:/etc/init.d/rcS > /dev/console 2> /dev/console
#        之后 rcS 会 exec sys_startup.sh -> pcd -> 所有 DSDK 守护进程,
#        stdout/stderr 全是继承来的 /dev/console = 串口, 于是一刻不停地刷屏,
#        把 shell 的提示符和回显全冲掉 (真机 rx:18 说明输入其实是通的).
# r4:   rcS 的输出全部丢进 /dev/null, 守护进程不再写串口;
#        askfirst 改成 respawn, 开机直接在 tts/0 上起 shell, 不需要按 Enter。
p = rfs + "/etc/inittab"
s = open(p, "rb").read()
a = b"tts/0::sysinit:/etc/init.d/rcS > /dev/console 2> /dev/console"
bad = b"tts/0::sysinit:/etc/init.d/rcS > /dev/null 2> /dev/null"
c = b"tts/0::askfirst:-/bin/sh"
d = b"tts/0::respawn:-/bin/sh"
if bad in s:
    # r4 的做法是错的：init 拉起 rcS 时 /dev/null 还不存在（/dev 是空的 tmpfs，
    # 节点由 rcS 里的 udev 才创建），重定向失败 -> rcS 根本没跑 -> 无守护进程、
    # 无网页、42 秒后被看门狗复位。恢复原厂写法，改在 rcS 内部静音。
    s = s.replace(bad, a)
    print("   inittab: sysinit 行恢复 /dev/console（r4 的 /dev/null 导致 rcS 没启动）")
if c in s:
    s = s.replace(c, d)
    print("   inittab: askfirst -> respawn:-/bin/sh")
if d not in s:
    raise SystemExit("inittab: respawn line not found")
open(p, "wb").write(s)

# --- system.pcd: TI logger 默认把日志写到 /dev/console（串口刷屏源头）------
p = rfs + "/etc/scripts/system.pcd"
s = open(p, "rb").read()
old_cmd = b"COMMAND = /usr/sbin/logger --no-fork"
new_cmd = b"COMMAND = /usr/sbin/logger --no-fork --output=/var/log/messages"
if old_cmd in s:
    s = s.replace(old_cmd, new_cmd, 1)
    open(p, "wb").write(s)
    print("   system.pcd: logger -> /var/log/messages")
elif new_cmd in s:
    print("   system.pcd: logger already redirected")
else:
    raise SystemExit("system.pcd: logger COMMAND line not found")

# --- docsis.pcd: RULE = MOTO_WEB -> ACTIVE = NO ----------------------------
p = rfs + "/etc/scripts/docsis.pcd"
s = open(p, "rb").read()
i = s.find(b"RULE = MOTO_WEB")
if i < 0:
    raise SystemExit("docsis.pcd: MOTO_WEB rule not found")
j = s.find(b"ACTIVE = YES", i)
if j < 0 or j - i > 3000:
    if s.find(b"ACTIVE = NO", i) != -1 and s.find(b"ACTIVE = NO", i) - i < 3000:
        print("   docsis.pcd: MOTO_WEB already disabled")
    else:
        raise SystemExit("docsis.pcd: ACTIVE line of MOTO_WEB not found")
else:
    s = s[:j] + b"ACTIVE = NO  " + s[j + len(b"ACTIVE = YES"):]
    open(p, "wb").write(s)
    print("   docsis.pcd: MOTO_WEB -> ACTIVE = NO")
PY

echo "== 3/5 squashfs"
python3 tools/build_rootfs_sqfs.py "$RFS" "$WORK/rfs.sqfs" --mksquashfs "$MKSQUASHFS"

echo "== 4/5 image (UBFI + full flash) + bootcmd hook"
python3 tools/make_image.py \
    --base SB6120.bin \
    --rootfs-sqfs "$WORK/rfs.sqfs" \
    --script extracted/ubfi1/script.txt \
    --zImage extracted/ubfi1/zImage \
    --slot 1 --actimage 1 --env bootdelay=5 \
    --out "$WORK/sb6120-web-$VER.bin" | tail -16
python3 tools/patch_bootcmd_hook.py "$WORK/sb6120-web-$VER.bin" | sed 's/^/   /'

echo "== 5/5 slot-1 slice"
# 切片长度必须从 UBFI 长度表算出来，不能写死（rootfs 一变大就截断了）
python3 - "$WORK/sb6120-web-$VER.bin" "$WORK/puma5_ubfi-$VER.bin" <<'PY'
import sys, zlib
sys.path.insert(0, "tools")
from ubfi_tool import parse
img = open(sys.argv[1], "rb").read()
i = parse(img, 0x40000)
end = i["foff"] + i["fsize"]
sl = img[0x40000:end]
open(sys.argv[2], "wb").write(sl)
assert sl == img[0x40000:0x40000 + len(sl)], "slice mismatch"
print("   slice %d bytes (0x%x), crc32 %#010x, 尾部 4KB 对齐: %s"
      % (len(sl), len(sl), zlib.crc32(sl) & 0xFFFFFFFF,
         "yes" if len(sl) % 4096 == 0 else "NO"))
PY

if [ "$OVERLAY" = 1 ]; then
    cp "$WORK/sb6120-web-$VER.bin"    firmware/
    cp "$WORK/puma5_ubfi-$VER.bin"    firmware/
    ( cd firmware && sha256sum "sb6120-web-$VER.bin" > "sb6120-web-$VER.bin.sha256" \
                             && sha256sum "puma5_ubfi-$VER.bin" > "puma5_ubfi-$VER.bin.sha256" )
    echo "== installed into firmware/"
fi

echo
echo "== hashes"
( cd "$WORK" && sha256sum "sb6120-web-$VER.bin" "puma5_ubfi-$VER.bin" "rfs.sqfs" )
