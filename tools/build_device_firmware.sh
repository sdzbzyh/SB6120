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
#   /www/{climenu-*.htm,natfeat.htm,cmdmenu.htm}   CLI 菜单树（中文，31 菜单 598 条）、
#                                  原生功能清单、SSH 模式下的 DOCSIS 菜单说明
#   /etc/init.d/{telnetd,ssh,ethauto,scanstop,climap,logcap}
#                                 2323 telnet / 22 dropbear / 网口自动 DHCP / 静默扫描 /
#                                  菜单采集 / 日志上限
#   /bin/busybox-musl              r29: 自编 busybox 1.37（musl 静态，99 applet，
#                                  sed/awk/find/xargs/httpd/wget+HTTPS…）
#                                  + 原厂缺的 applet 在 /bin 补符号链接
#   /www2/, /etc/init.d/wwwflash   r29: 8080 刷写台（busybox httpd + CGI + sbflash
#                                  www 后端）—— 原厂 ti_webserver 会吞 POST body
#   /usr/sbin/dropbear             两处字符串就地改写（tools/patch_dropbear.py）：
#                                  "Smx573Bcf"->"sb6120"、"/usr/sbin/cli"->"/bin/sh"
#   /usr/sbin/dropbear-new         r34: 自编 dropbear 2026.95（静态 musl，ed25519 /
#                                  chacha20-poly1305 / rsa-sha2 / mlkem768 kex）
#                                  + /usr/bin/dropbearkey-new + /etc/init.d/sshnew
#                                  跑在 2222，主机密钥生成到 /nvram/dropbear（重启不丢）
#   /etc/init.d/ntp                r34: 一次性 NTP 对时，只有 /nvram/ntpserver 存在才跑
#   /etc/httpd-www2.conf           r34: 8080 的可选口令模板（拷到 /nvram/wwwflash.auth 生效）
#   /usr/sbin/usbgadget            r34: insmod 原厂自带的 g_ether.ko -> usb0（USB 网卡）
#   /usr/sbin/bbcheck             r35: 真机上逐项验证「自编 busybox 能不能顶掉原厂那份」
#   --bb-base / --bb-shell / --bb-all
#                                 r35: 分级把原厂 busybox 的名字改指向 busybox-musl
#                                 （默认 none = 一个都不改；每级都要先跑 bbcheck）
#   --lite                         再把 BPI*/SNMPAGENT/QOSDSXSM 五条 pcd 规则关掉并摘依赖
#
# Requirements: tools/build-mksquashfs.sh already built (see docs/tools.md §, its
# path in $MKSQUASHFS), python3, and SB6120.bin in the repo root.
set -e

WORK=${1:-/tmp/sb6120-build}
VER=${VER:-1.0.6.15}
REPO=$(cd "$(dirname "$0")/.." && pwd)
MKSQUASHFS=${MKSQUASHFS:-/tmp/sb6120-mksquashfs/src/others/squashfs-3.3-grml-lzma/squashfs3.3/squashfs-tools/mksquashfs}
OVERLAY=0
LITE=0
# ---- r35: 「把原厂 busybox 顶掉」的分级开关（默认 none：一个名字都不动）--------
#   none   什么都不改（r35 的默认）：/bin/sh、/sbin/init、cp/chmod/date… 全是原厂那份
#   base   把 30 个基础名字（30 条链接）改指向 busybox-musl（不含 sh/ash/init）
#   shell  在 base 之上，再把 /bin/sh、/bin/ash 改指向我们
#   all    在 shell 之上，再把 /sbin/init 也改指向我们（**最后一步，能开不了机**）
# 每一级都必须先在真机上用 /usr/sbin/bbcheck 验证过，再进下一级。
BB_REPOINT=none
for a in "$@"; do
    case "$a" in
        --install) OVERLAY=1 ;;
        --lite)    LITE=1 ;;      # v1：关掉 SNMP / BPI / QoS 五条规则（实验版，真机上 LAN 不通，见 §68）
        --lite2)   LITE2=1 ;;     # v2：只关 SNMP + QoS，BPI 三件保持 factory 原样
        --bb-base)  BB_REPOINT=base ;;
        --bb-shell) BB_REPOINT=shell ;;
        --bb-all)   BB_REPOINT=all ;;
        --bb-*) echo "未知的 --bb-* 选项：$a（只认 --bb-base / --bb-shell / --bb-all）" >&2; exit 1 ;;
    esac
done
[ "$LITE" = "1" ] && VER="$VER-lite"
[ "$LITE2" = "1" ] && VER="$VER-lite2"
[ "$BB_REPOINT" != "none" ] && VER="$VER-bb$BB_REPOINT"
export LITE LITE2 BB_REPOINT

cd "$REPO"
[ -x "$MKSQUASHFS" ] || { echo "missing mksquashfs: $MKSQUASHFS (run tools/build-mksquashfs.sh)" >&2; exit 1; }
BASE=${BASE:-SB6120.bin}   # 默认出厂 dump；给真机 dump 时 BASE=SB6120_r47.bin
[ -f "$BASE" ] || { echo "missing $BASE" >&2; exit 1; }

RFS="$WORK/rfs"
rm -rf "$WORK/rfs" "$WORK/rfs.sqfs"
mkdir -p "$WORK"

echo "== 1/5 root filesystem tree"
cp -a extracted/rootfs-1.0.6.14 "$RFS"
mkdir -p "$RFS/www/cgi-bin"
cp device/www/index.html        "$RFS/www/"
# CLI 菜单树数据：拆成多个小文件，网页按需 XHR 读取
# （r20 把 63KB 数据塞进 index.html，页面直接卡死——见文档 §0.28）
for f in device/www/climenu-*.htm; do
  [ -f "$f" ] && cp "$f" "$RFS/www/"
done
cp device/www/cgi-bin/api       "$RFS/www/cgi-bin/api"
cp device/www/cgi-bin/diag      "$RFS/www/cgi-bin/diag"
cp device/www/cgi-bin/sh        "$RFS/www/cgi-bin/sh"
cp device/www/cgi-bin/eth       "$RFS/www/cgi-bin/eth"
cp device/www/cgi-bin/native    "$RFS/www/cgi-bin/native"
cp device/www/cgi-bin/sbdiag    "$RFS/www/cgi-bin/sbdiag"
# r62: /cgi-bin/net —— 网口/角色/地址的机器可读视图（主页"网络 / 角色"和 relay 的 runner 都用它）
cp device/www/cgi-bin/net       "$RFS/www/cgi-bin/net"
# r74: /cgi-bin/health（一键体检）与 /cgi-bin/log（白名单日志查看）
cp device/www/cgi-bin/health    "$RFS/www/cgi-bin/health"
cp device/www/cgi-bin/log       "$RFS/www/cgi-bin/log"
cp device/www/natfeat.htm       "$RFS/www/natfeat.htm"
cp device/www/cmdmenu.htm       "$RFS/www/cmdmenu.htm"
cp device/bin/sbflash           "$RFS/usr/sbin/sbflash"
cp device/etc/init.d/websrv     "$RFS/etc/init.d/websrv"
cp device/etc/init.d/logcap     "$RFS/etc/init.d/logcap"
# r41: /var/bb 的链接层改由镜像里的脚本建（nvram 那份名单太老，`tar -c` 就是被它挡住的）
cp device/etc/init.d/bblinks    "$RFS/etc/init.d/bblinks"
# r41: DNS —— /etc/resolv.conf 是 -> /var/tmp/resolv.conf 的软链，DSDK 会往里写 198.18.*
cp device/etc/init.d/dnsfix     "$RFS/etc/init.d/dnsfix"
# r43: /etc/profile —— 交互 shell 里把 /var/bb 放到 PATH 最前面（原厂 rootfs 没有这个文件）
cp device/etc/profile           "$RFS/etc/profile"
# r45: bbpull —— 盒子自己从仓库取文件（DNS/TLS/时间三件事通了之后才成立）
cp device/usr/sbin/bbpull       "$RFS/usr/sbin/bbpull"
# r46: 账号准备（22 / 2222 共用）
# r81: 自动时区（/nvram/timezone 是 POSIX TZ 串，rcS 里 export 给所有子进程）
cp device/usr/sbin/tzauto       "$RFS/usr/sbin/tzauto"
# r81: scp 服务端（板上原本只有 dropbear，没有 scp/sftp-server；SSH 客户端拖文件
#      时会 ssh 上来执行 `scp -t/-f`，没有这个就报 "scp: command not found"）
cp device/usr/bin/scp           "$RFS/usr/bin/scp"
# r82: FTP（busybox ftpd，默认关；网页里一键开）
cp device/etc/init.d/ftpd       "$RFS/etc/init.d/ftpd"
# r84: 默认时区（自动探测失败时的兜底）：中国标准时区 CST-8，不是 UTC
cp device/etc/TZ                "$RFS/etc/TZ"
cp device/usr/sbin/sshprep      "$RFS/usr/sbin/sshprep"
cp device/etc/init.d/scanstop   "$RFS/etc/init.d/scanstop"
cp device/etc/init.d/climap     "$RFS/etc/init.d/climap"
cp device/etc/init.d/ethauto    "$RFS/etc/init.d/ethauto"
# r39: 让 `ethauto status` 能直接敲（真机上 /etc/init.d 不在 PATH 里，
# 用户敲 ethauto 得到的是 "-/bin/sh: ethauto: not found"）
ln -sf ../etc/init.d/ethauto    "$RFS/sbin/ethauto"
cp device/etc/init.d/telnetd    "$RFS/etc/init.d/telnetd"
cp device/etc/init.d/ssh        "$RFS/etc/init.d/ssh"
cp device/bin/dropbear          "$RFS/usr/sbin/dropbear-new"
# r44：不再装 dropbearkey-new（372 KB 占槽位）。需要生成主机密钥时，从 PC 传
# firmware/tests/dropbearkey-armv6 到 /var/tmp/dropbearkey，/etc/init.d/sshnew 会自动用它。
cp device/etc/init.d/sshnew     "$RFS/etc/init.d/sshnew"
cp device/etc/init.d/ntp        "$RFS/etc/init.d/ntp"
# r75: crond（busybox 自带 applet）+ /nvram/crontab
cp device/etc/init.d/crond      "$RFS/etc/init.d/crond"
cp device/etc/httpd-www2.conf   "$RFS/etc/httpd-www2.conf"
cp device/usr/sbin/usbgadget    "$RFS/usr/sbin/usbgadget"
cp device/usr/sbin/bbcheck      "$RFS/usr/sbin/bbcheck"
# r65: U-Boot 环境区的唯一入口（封装原厂 printenv/setenv，每次改动先备份）
cp device/usr/sbin/ubootenv     "$RFS/usr/sbin/ubootenv"
# ---- r29: 现代 userland -------------------------------------------------
# /bin/busybox-musl 是我们自己编的 busybox 1.37（musl、静态；r29 时 99 个 applet，
# r35 起 131 个 —— 补上了 ash/init/cp/chmod/date/mount/ifconfig… 这套基础设施）。
# **原厂 /bin/busybox 保持不动** ——
# 开机脚本还靠它（ifconfig/route/udhcpc/init 这些我们没编）。
# 缺哪个 applet，就在 /bin 里补一个指向 busybox-musl 的符号链接；
# 原厂已经有的名字一律不碰（避免行为变化）。
cp device/bin/busybox-musl      "$RFS/bin/busybox-musl"
chmod 755 "$RFS/bin/busybox-musl"
python3 - "$RFS" "$REPO/tools/busybox-armeb-applets.txt" <<'PY'
import os, sys
rfs, listfile = sys.argv[1], sys.argv[2]
dirs = ['bin', 'sbin', 'usr/bin', 'usr/sbin']
names = [l.strip() for l in open(listfile) if l.strip()]
made = skipped = 0
for n in names:
    if '/' in n or n in ('.', '..'):
        continue
    if any(os.path.lexists(os.path.join(rfs, d, n)) for d in dirs):
        skipped += 1
        continue
    os.symlink('busybox-musl', os.path.join(rfs, 'bin', n))
    made += 1
# 少数几个「原厂有、但我们这份明显更好」的 applet：强制改指向我们这份。
#   wget —— 原厂 busybox 1.15 的 wget 不支持 https；我们这份带内建 TLS。
override = ['wget']
for n in override:
    for d in dirs:
        p = os.path.join(rfs, d, n)
        if os.path.islink(p) or os.path.exists(p):
            os.remove(p)
            os.symlink('busybox-musl', p) if d == 'bin' else os.symlink('/bin/busybox-musl', p)
            print("   %s/%s -> busybox-musl（替换）" % (d, n))
            break
print("   busybox-musl: 新建 %d 个符号链接，%d 个 applet 已被原厂占用（跳过）" % (made, skipped))

# ---- r35: --bb-base / --bb-shell / --bb-all 的「改指向」-------------------------
# 只动「本来就是指向原厂 busybox 的符号链接」，绝不碰真实文件、绝不碰已经在用我们的名字。
# 相对路径按目录算：/bin -> busybox-musl，/sbin -> ../bin/busybox-musl，
# /usr/bin 和 /usr/sbin -> ../../bin/busybox-musl（这一点 r29 的 wget 那里踩过坑）。
stage = os.environ.get('BB_REPOINT', 'none')
# 30 个「基础名字」：不算 sh/ash（那是 shell），也不算 init（那是最后一步）
BASE = ['chmod', 'chroot', 'cp', 'date', 'dd', 'dmesg', 'getopt', 'ifconfig',
        'insmod', 'kill', 'ln', 'lsmod', 'mkdir', 'mknod', 'mount', 'netstat',
        'poweroff', 'pwd', 'reboot', 'renice', 'rm', 'rmmod', 'route', 'umount',
        'watchdog', '[', '[[', 'test', 'halt', 'dnsdomainname']
SHELL = ['sh', 'ash']
INITONLY = ['init']
targets = []
if stage in ('base', 'shell', 'all'):
    targets = list(BASE)
if stage in ('shell', 'all'):
    targets += SHELL
if stage == 'all':
    targets += INITONLY

REL = {'bin': 'busybox-musl', 'sbin': '../bin/busybox-musl',
       'usr/bin': '../../bin/busybox-musl', 'usr/sbin': '../../bin/busybox-musl'}
# 原厂链接的相对目标按目录不同：/bin -> 'busybox'，/sbin -> '../bin/busybox'，
# /usr/bin 和 /usr/sbin -> '../../bin/busybox'（**这一条 r35 第一次就漏了**，结果
# [ [[ chroot dnsdomainname 四个名字没被改指向，靠数「改指向 25 个」才发现）
STOCK_TARGETS = ('busybox', '/bin/busybox', '../bin/busybox', '../../bin/busybox')

changed = []
if stage != 'none':
    # 先确认要换的名字在新二进制里真的有，否则宁可不换
    have = set(l.strip() for l in open(listfile) if l.strip())
    lack = [n for n in targets if n not in have]
    if lack:
        raise SystemExit("bb-repoint: busybox-musl 里没有这些 applet，拒绝改指向：%s" % ' '.join(lack))
    for n in targets:
        for d in dirs:
            p = os.path.join(rfs, d, n)
            if not os.path.islink(p):
                continue
            if os.readlink(p) in STOCK_TARGETS:
                os.unlink(p)
                os.symlink(REL[d], p)
                changed.append('/%s/%s' % (d, n))
    marker = os.path.join(rfs, 'etc', 'bb-takeover')
    with open(marker, 'w') as f:
        f.write('# r35 的「顶掉原厂 busybox」分级记录（tools/build_device_firmware.sh 生成）\n')
        f.write('stage=%s\n' % stage)
        f.write('repointed=%d\n' % len(changed))
        f.write('names=%s\n' % ' '.join(changed))
    print("   bb-repoint=%s: 改指向 %d 条符号链接" % (stage, len(changed)))
    if stage in ('shell', 'all'):
        print("   ⚠ shell 级：/bin/sh 已换成 busybox-musl —— 工厂脚本从此跑在 1.37 ash 下，")
        print("     上真机前务必先跑过 /usr/sbin/bbcheck 的 sh/ash 两项")
    if stage == 'all':
        print("   ⚠⚠ init 级：/sbin/init 已换成 busybox-musl 的 init —— 这一级能直接开不了机，")
        print("     只能靠串口 + TFTP recovery 救回来。除非 base/shell 两级都稳稳通过，别用。")
else:
    print("   bb-repoint=none: 一个名字都没改（bbcheck 可以随便跑，因为没有任何隐含变化）")

# ---- r58: init 级接管之后，把原厂 busybox 彻底退役 ------------------------------
# 1) 凡是「还指向原厂 busybox」的名字，只要我们的 1.37 里有，就全部改指向；
# 2) ping6 是个例外：1.37 没有这个 applet（CONFIG_PING6 在 1.37 里已经并进 ping 的 -6），
#    留一个两行的包装脚本，名字继续能用；
# 3) 确认一个不留之后，删掉 /bin/busybox（145 KB）——它就是被替代掉的那一份。
if stage == 'all':
    import shutil as _sh
    repointed2 = []
    for d in dirs:
        pdir = os.path.join(rfs, d)
        if not os.path.isdir(pdir):
            continue
        for n in sorted(os.listdir(pdir)):
            fp = os.path.join(pdir, n)
            if os.path.islink(fp) and os.readlink(fp) in STOCK_TARGETS and n in have:
                os.unlink(fp)
                os.symlink(REL[d], fp)
                repointed2.append(n)
    print("   r58: 再改指向 %d 个名字（%s …）" % (len(repointed2), ' '.join(repointed2[:8])))
    p6 = os.path.join(rfs, 'bin', 'ping6')
    if os.path.islink(p6) or os.path.exists(p6):
        os.unlink(p6)
        with open(p6, 'w') as f:
            f.write('#!/bin/sh\n# r58: busybox 1.37 没有 ping6 applet，用 ping -6 顶住这一个名字\nexec /bin/busybox-musl ping -6 "$@"\n')
        os.chmod(p6, 0o755)
        print("   r58: /bin/ping6 -> 包装脚本（exec busybox-musl ping -6）")
    left = []
    for d in dirs:
        pdir = os.path.join(rfs, d)
        if not os.path.isdir(pdir):
            continue
        for n in os.listdir(pdir):
            fp = os.path.join(pdir, n)
            if os.path.islink(fp) and os.readlink(fp) in STOCK_TARGETS:
                left.append('/%s/%s -> %s' % (d, n, os.readlink(fp)))
    stock_bb = os.path.join(rfs, 'bin', 'busybox')
    if left:
        print("   r58: 还有 %d 个名字指向原厂 busybox，先不删：%s" % (len(left), ' '.join(left[:6])))
    elif os.path.exists(stock_bb):
        _sh.rmtree(os.path.join(rfs, 'mot', 'web'), ignore_errors=True)
        # r59: /mot/web 被删后可能留下空目录 /mot/web 或空 /mot，一并清掉
        for _d in (os.path.join(rfs, 'mot', 'web'), os.path.join(rfs, 'mot')):
            try:
                if os.path.isdir(_d) and not os.listdir(_d):
                    os.rmdir(_d)
                    print("   r59: 去掉空目录 %s" % _d[len(rfs):])
            except OSError:
                pass
        os.unlink(stock_bb)
        print("   r58: 删掉 /bin/busybox（145 KB）与 /mot/web（204 KB 原厂 web UI）—— 已被替代")
PY
# 8080 刷写台：busybox httpd + CGI（原厂 ti_webserver 会吞 POST body）
mkdir -p "$RFS/www2/cgi-bin"
cp device/www2/index.html       "$RFS/www2/index.html"
# r75: 8080 那台不再存一份 api 副本 —— 两份曾经完全一样，改了主站那份就会留下旧逻辑。
#      现在 8080 直接装主站同一个文件（一个源头）。
cp device/www/cgi-bin/api       "$RFS/www2/cgi-bin/api"
cp device/etc/init.d/wwwflash   "$RFS/etc/init.d/wwwflash"
chmod 755 "$RFS/www2/cgi-bin/api" "$RFS/etc/init.d/wwwflash" "$RFS/www/cgi-bin/health" "$RFS/www/cgi-bin/log"
chmod 755 "$RFS/usr/sbin/tzauto" "$RFS/usr/bin/scp" "$RFS/etc/init.d/ftpd"
chmod 644 "$RFS"/www/climenu-*.htm 2>/dev/null
chmod 755 "$RFS/www/cgi-bin/api" "$RFS/www/cgi-bin/diag" "$RFS/www/cgi-bin/sh" "$RFS/www/cgi-bin/eth" "$RFS/www/cgi-bin/native" "$RFS/www/cgi-bin/sbdiag" "$RFS/www/cgi-bin/net" \
          "$RFS/usr/sbin/sbflash" "$RFS/etc/init.d/websrv" "$RFS/etc/init.d/logcap" \
          "$RFS/etc/init.d/scanstop" "$RFS/etc/init.d/climap" \
          "$RFS/etc/init.d/telnetd" "$RFS/etc/init.d/ethauto" "$RFS/etc/init.d/ssh" \
          "$RFS/etc/init.d/bblinks" "$RFS/etc/init.d/dnsfix" "$RFS/usr/sbin/bbpull" "$RFS/usr/sbin/sshprep"
chmod 755 "$RFS/usr/sbin/dropbear-new" \
          "$RFS/etc/init.d/sshnew" "$RFS/etc/init.d/ntp" "$RFS/usr/sbin/usbgadget" \
          "$RFS/etc/init.d/crond" \
          "$RFS/usr/sbin/bbcheck"
# r80: /etc/versions 的 VERSION 改成我们这批的号（sbflash 的 `cmd=status`、网页顶部都读它）。
# 原来它一直是原厂的 1.0.6.14，刷了哪一版从设备上根本看不出来 —— 这轮 relay 就为此多跑了两趟。
if [ -f "$RFS/etc/versions" ]; then
    python3 - "$RFS/etc/versions" "$VER" <<'PYV'
import sys
p, ver = sys.argv[1], sys.argv[2]
lines = open(p).read().splitlines()
out, seen = [], False
for l in lines:
    if l.startswith("VERSION="):
        out.append("VERSION=" + ver); seen = True
    elif l.startswith("IMAGE_NAME="):
        out.append("IMAGE_NAME=sb6120-" + ver.replace(".", "_") + ".img")
    else:
        out.append(l)
if not seen:
    out.append("VERSION=" + ver)
open(p, "w").write("\n".join(out) + "\n")
print("   /etc/versions: VERSION=" + ver)
PYV
fi

chmod 644 "$RFS/etc/httpd-www2.conf"
# dropbear 的主机私钥只给 root 读（原厂是 0644）
chmod 600 "$RFS/etc/rsa_key.priv"
# r27: 原厂 dropbear 把 getpwnam 换成了读 TLV 文件的实现，内置账号 cm / "Smx573Bcf"、
#      pw_shell 硬编码 "/usr/sbin/cli"。这两处只能就地改字符串（见文档 §0.33）：
#         "Smx573Bcf"     -> "sb6120"     （cm 的口令）
#         "/usr/sbin/cli" -> "/bin/sh"    （登录直接进 root 的 shell）
python3 tools/patch_dropbear.py "$RFS/usr/sbin/dropbear"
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
# r59: 原厂 /mot/web 的 204 KB 内容在前面已经删了，这一步的“空目录骨架”会把它又建回来；
#       删掉内容之后这个空目录没有任何用处（80 端口走的是 /www），直接抹掉。
rmdir "$RFS/mot/web" 2>/dev/null && echo "   - /mot/web（空目录，原厂 web UI 已移除）"
rmdir "$RFS/mot" 2>/dev/null && echo "   - /mot（空目录）"

echo "== 2/5 rcS + docsis.pcd"
python3 - "$RFS" <<'PY'
import io, os, re, sys
rfs = sys.argv[1]

# --- rcS: start the console and its supervisor before the final exec --------
p = rfs + "/etc/init.d/rcS"
s = open(p, "rb").read()
mark = b"# If startup is disabled, run the watchdog manually"

# --- 真正的静音点：rcS 自己（它是所有 DSDK 守护进程的 stdout 祖先）-------------
# --- r6: 进度标记。串口是“网页打不开”时唯一还能用的通道，rcS 每走几步就往
# /dev/console 写一行 [rcS] N: xxx；真正的静音放在我们这一块的末尾。
block = (b"# ---- SB6120 web console (see device/README.md) ----\n"
         b"mkdir -p /var/log /var/tmp /var/run 2>/dev/null\n"
         # --- r36: 开机时间线 ----------------------------------------------------
         # r35 出事时，串口只有"websrv: started"一行，之后的顺序、耗时全靠猜。
         # bs 每次往 /var/log/boot-stamp 追加 "epoch 标签"，并且**显式**写
         # /dev/console（后面的静音是 exec >/dev/null，显式重定向不受影响），
         # 所以串口上会看到一条完整的 [rcS] 时间线。
         b"bs() { echo \"$(date +%s) $1\" >> /var/log/boot-stamp 2>/dev/null;"
         b" echo \"[rcS] $1\" > /dev/console 2>/dev/null; }\n"
         b"bs block-enter\n"
         # r85: 时区必须在**任何服务起来之前** export —— 0084 真机证明：原来放在 crond 之后
         # （rcS 227 行），而 websrv 在 183 行就起了，于是 httpd 与它派生的所有 CGI 都没有 TZ，
         # `date` 一律 UTC（体检里那行是我用 TZ= 显式算的才显示 +8，骗过了自己）。
         b"TZ=`cat /nvram/timezone 2>/dev/null`\n"
         b"[ -n \"$TZ\" ] || TZ=`cat /etc/TZ 2>/dev/null`\n"
         b"[ -n \"$TZ\" ] && export TZ\n"
         b"bs tz=$TZ\n"
         # TI logger 以 --output=/var/log/messages 启动；这个文件原来根本不存在，
         # 于是它退化成往自己 open 的 /dev/console（fd 4）狂写 —— 真机 fd 扫描抓到了
         # /proc/207/fd/4 -> /dev/console，207 就是 logger。先把这个文件建出来。
         b"[ -f /var/log/messages ] || echo \"\" > /var/log/messages 2>/dev/null\n"
         b"chmod 666 /var/log/messages 2>/dev/null\n"
         # =====================================================================
         # r37：以下三组**无条件**执行 —— 它们不是"功能"，是"能看见、能打字、
         # 能打开网页"的前提。r36 把它们一起关进了 SBSAFE 里，结果一开安全模式
         # 就回到原厂刷屏、串口打不进字、网页全灭，自己还清不掉那个文件 ——
         # 那是单向门，是设计错误。
         # =====================================================================
         # (a) 串口：停掉 DOCSIS 下行扫描（刷屏的唯一来源），25 秒后压低 printk
         b"if [ -x /etc/init.d/scanstop ]; then\n"
         b"    /etc/init.d/scanstop &\n"
         b"fi\n"
         b"( sleep 25; echo 3 > /proc/sys/kernel/printk ) >/dev/null 2>&1 &\n"
         # (b) 串口自愈：真机上 ttyS0 会在两次巡检之间被打回 raw
         #     （lflag 0x8a3b -> 0x8a30），按键不回声、但 shell 仍能收到行。
         # r94：这段每 5 秒 fork+exec 一次 sbflash，一天 1.7 万次；而 0099 在真机上量到
         # /var/log/ttyraw.log 从头到尾是 0 字节（mtime 停在开机）—— 也就是说它一次都没
         # 命中过。节拍放到 30 秒，并给日志加 64 KB 上限（真命中时也不会把 ramfs 吃穿）。
         b"( while :; do\n"
         b"    sleep 30\n"
         b"    /usr/sbin/sbflash tty set 2>&1 | grep -a \"echo=OFF\" >> /var/log/ttyraw.log\n"
         b"    if [ -s /var/log/ttyraw.log ]; then\n"
         b"        SZ=`/bin/busybox-musl stat -c %s /var/log/ttyraw.log 2>/dev/null`\n"
         b"        [ -n \"$SZ\" ] && [ \"$SZ\" -gt 65536 ] && > /var/log/ttyraw.log\n"
         b"    fi\n"
         b"  done ) >/dev/null 2>&1 &\n"
         # (c) 网页：原厂 ti_webserver 在 rcS 阶段绑 lan0/wan0 必然失败并退出，
         #     必须有 watchdog 在 DSDK 建好桥之后把它拉起来，否则 :80 永远没有。
         b"if [ -x /etc/init.d/websrv ]; then\n"
         b"    /etc/init.d/websrv start\n"
         b"    /etc/init.d/websrv watch &\n"
         b"fi\n"
         b"bs websrv-started\n"
         # r41: 重建 /var/bb 的 applet 链接层（镜像自带名单；nvram 那份先跑，缺的补上）
         b"if [ -x /etc/init.d/bblinks ]; then\n"
         b"    /etc/init.d/bblinks start\n"
         b"fi\n"
         b"bs bblinks-done\n"
         b"if [ -x /etc/init.d/dnsfix ]; then\n"
         b"    /etc/init.d/dnsfix >/dev/null 2>&1 &\n"
         b"fi\n"
         b"bs dnsfix-started\n"
         # =====================================================================
         # r37：可选服务才受 SBSAFE 管，而且 **只影响这一次开机**。
         # 串口能进 shell 时 `touch /nvram/sbsafe`（jffs2，重启不丢），下次开机
         # 跳过下面这一整段（不动网络、不加守护进程），但 (a)(b)(c) 照常，
         # 所以串口可用、网页可开，能从容地 `rm` 或改配置。
         # 读到就删 —— 安全模式是一次性的，不会把人关在里面。
         # =====================================================================
         b"if [ -f /nvram/sbsafe ]; then\n"
         b"  echo '[SBSAFE] one-shot: custom services skipped, /nvram/sbsafe removed' > /dev/console 2>/dev/null\n"
         b"  rm -f /nvram/sbsafe 2>/dev/null\n"
         b"  bs sbsafe-oneshot\n"
         b"else\n"
         b"if [ -x /etc/init.d/logcap ]; then\n"
         b"    /etc/init.d/logcap &\n"
         b"fi\n"
         # 网口自动模式：r37 起先看原厂在 lan0 上那一套是否已经好了，好了就不碰。
         # 后台跑，不阻塞启动；结果写 /var/tmp/ethmode，网页「系统」页可看/可重测。
         b"if [ -x /etc/init.d/ethauto ]; then\n"
         b"    /etc/init.d/ethauto auto &\n"
         b"fi\n"
         b"bs ethauto-started\n"
         # 远程终端：2323 端口的 telnetd（真机验证过 pty 正常）。
         b"if [ -x /etc/init.d/telnetd ]; then\n"
         b"    /etc/init.d/telnetd start >/dev/null 2>&1\n"
         b"fi\n"
         # 远程终端之二：22 端口的 dropbear（原厂就带，只是 rcS 从不启动它）。
         b"if [ -x /etc/init.d/ssh ]; then\n"
         b"    /etc/init.d/ssh start >/dev/null 2>&1\n"
         b"fi\n"
         # 8080 刷写台：**r74 起默认不再启动**。它的能力（上传/流式写槽/改 ACTIMAGE）
         # 已经并进 80 端口的主站（/cgi-bin/api 现在就是 /www2 那份带
         # REQUEST_METHOD/CONTENT_LENGTH 的版本），一个入口就够。
         # 想临时开回来：touch /nvram/wwwflash.enable 后重启。
         b"if [ -x /etc/init.d/wwwflash ] && [ -f /nvram/wwwflash.enable ]; then\n"
         b"    /etc/init.d/wwwflash start >/dev/null 2>&1\n"
         b"fi\n"
         # 第二条远程终端（2222）：自编 dropbear 2026.95。
         b"if [ -x /etc/init.d/sshnew ]; then\n"
         b"    /etc/init.d/sshnew start >/dev/null 2>&1\n"
         b"fi\n"
         b"bs sshnew-started\n"
         # 可选 NTP 对时：没有 RTC，开机就是 1970；只有 /nvram/ntpserver 存在才动作。
         b"if [ -x /etc/init.d/ntp ]; then\n"
         b"    /etc/init.d/ntp >/dev/null 2>&1 &\n"
         b"fi\n"
         # r75: 定时任务（busybox crond，配置在 /nvram/crontab）。默认表只做对时。
         # 后台起：它内部有 sleep 1 等 crond 落定，rcS 是阻塞的，不要让它拖慢开机
         b"if [ -x /etc/init.d/crond ]; then\n"
         b"    ( /etc/init.d/crond start >/dev/null 2>&1 & )\n"
         b"fi\n"
         # r81: 时区。POSIX TZ 串放 /nvram/timezone（tzauto 维护），这里先 export 出去，
         # 后面起的 httpd / DSDK / ssh 全继承；tzauto 后台再探一次（开机时 WAN 往往还没起来，
         # 探不到就保持现状，下次开机或网页点「重新自动检测」再来）。

         b"if [ -x /usr/sbin/tzauto ]; then\n"
         b"    ( /usr/sbin/tzauto -q >/dev/null 2>&1 & )\n"
         b"fi\n"
         # r82: FTP —— 只有 /nvram/ftpd.on 存在才起（默认关）
         b"if [ -x /etc/init.d/ftpd ] && [ -f /nvram/ftpd.on ]; then\n"
         b"    ( /etc/init.d/ftpd start >/dev/null 2>&1 & )\n"
         b"fi\n"
         # /dev/i2c-0：内核有 i2c-dev，但原厂 /dev 里没有节点，`sbflash i2c` 一上来就
         # cannot open。主设备号从 /proc/devices 现读，不猜。
         b"if [ ! -c /dev/i2c-0 ]; then\n"
         b"    I2CM=$(while read a b; do [ \"$b\" = i2c ] && echo \"$a\"; done < /proc/devices)\n"
         b"    [ -n \"$I2CM\" ] && mknod /dev/i2c-0 c $I2CM 0 2>/dev/null\n"
         b"    [ -c /dev/i2c-0 ] || mknod /dev/i2c-0 c 10 89 2>/dev/null\n"
         b"fi\n"
         b"fi\n"
         # 静音：/dev/null 一定自己建（r4 的教训：早起的 rcS 时代 /dev/null 可能不存在，
         # 重定向失败会让整条 inittab 项不执行 -> rcS 直接不跑，网页全灭）。
         # 从这里往下 rcS（随后被 exec $startup_file 取代）及其所有子进程的
         # stdout/stderr 都指向 /dev/null。**SBSAFE 时也照做** —— 不静音就会被
         # DSDK 的日志刷屏，串口等于不能用。
         b"if [ -c /dev/null ] || mknod /dev/null c 1 3 2>/dev/null; then\n"
         b"    echo null-ok > /var/tmp/boot-null 2>/dev/null\n"
         b"    exec >/dev/null 2>&1\n"
         b"else\n"
         b"    echo null-MISSING > /var/tmp/boot-null 2>/dev/null\n"
         b"fi\n"
         # 串口流量计量：每 30 秒把 ttyS0 的 tx/rx 计数记一行（8 个样本 = 4 分钟）。
         b"( for w in 1 2 3 4 5 6 7 8; do\n"
         b"    sleep 30\n"
         b"    echo \"$(date +%s) $(grep -a '^0:' /proc/tty/driver/serial | cut -d' ' -f8,9)\" >> /var/tmp/txlog\n"
         b"  done ) >/dev/null 2>&1 &\n"
         b"bs block-done\n\n")

if b"SB6120 web console" not in s:
    i = s.find(mark)
    if i < 0:
        raise SystemExit("rcS: anchor not found")
    s = s[:i] + block + s[i:]
    open(p, "wb").write(s)
    print("   rcS: websrv start/watch inserted")
else:
    print("   rcS: already patched")

# --- r48: 1.36 的 mount 会把 fstab 里的 `defaults` 原样丢给内核 ------------------
# r47-lite 真机事故（2026-12-12）：rcS 的 `mount /dev` 走 /etc/fstab，
# 1.36 的 mount 把选项字段 "defaults" 一字不改地交给内核，而内核的 tmpfs 解析器
# 不认识它 —— 串口上那两行就是证据：
#     tmpfs: No value for mount option 'defaults'
#     mount: mounting tmpfs on /dev failed: Invalid argument
# 原厂 1.15.2 的 mount 会把 defaults 当 no-op 吃掉（所以这行 fstab 十几年没出过事）。
# /dev 没挂上 -> /dev/null 不存在 -> 所有 `cmd 2>/dev/null` 全部失败 ->
# bblinks 自检 FAILED、登录 shell 起不来、sbflash 连 /dev/mtdblock 都没有。
# 修法两处一起做：rcS 的五个挂载点改成显式 -t（不再依赖 /etc/fstab 语义），
# 并把 fstab 里 tmpfs/devpts 两行的选项换成内核真认的。
p = rfs + "/etc/init.d/rcS"
s = open(p, "rb").read()
if b"# r48: explicit mounts" in s:
    print("   rcS: mounts already explicit")
else:
    MOUNTS = [
        (b"\nmount -n /proc\n", b"\n# r48: explicit mounts (no /etc/fstab)\nmount -t proc proc /proc\n"),
        (b"\nmount /var\n",     b"\nmount -t ramfs ramfs /var\n"),
        (b"\nmount /sys\n",     b"\nmount -t sysfs sysfs /sys\n"),
        (b"\nmount /dev\n",     b"\nmount -t tmpfs tmpfs /dev\n"),
        (b"\nmount /dev/pts\n",
         # r51：tmpfs 一挂上，镜像里那几个 dev/*.dev 描述文件就不算数了（/dev 是空的）。
         # 控制台、/dev/null、串口必须**立刻**造出来 —— 否则 init 想 respawn /dev/tts/0 时
         # 会发现设备不存在，于是 "can't open /dev/tts/0" 无限刷屏（r50 真机现场）。
         b"\nmkdir -p /dev/tts /dev/pts\n"
         b"mknod /dev/console c 5 1 2>/dev/null\n"
         b"mknod /dev/null c 1 3 2>/dev/null; chmod 666 /dev/null 2>/dev/null\n"
         b"mknod /dev/tts/0 c 4 64 2>/dev/null\n"
         b"mknod /dev/tts/1 c 4 65 2>/dev/null\n"
         b"mount -t devpts devpts /dev/pts\n"),
    ]
    for old, new in MOUNTS:
        if old not in s:
            raise SystemExit("rcS mount fix: %r not found" % old)
        s = s.replace(old, new, 1)
    open(p, "wb").write(s)
    print("   rcS: 5 个挂载点改成显式 -t（不再吃 fstab）")

# --- r56: /dev 里的"静态设备" ---------------------------------------------------
# tmpfs 上的 /dev 只会有 udev 从 /sys 认得出来的节点。/dev/tty、/dev/zero、
# /dev/full、/dev/random、/dev/urandom、/dev/ptmx 在 /sys 里没有对应条目，
# udev 永远不会造。少了 /dev/tty 的后果 r55 真机已经看到：交互式 ash 打开它来
# 建立作业控制，失败后会话立刻断掉 —— telnet 一进来打完横幅就 EOF，
# relay 收到的全是空输出。dropbear 等库同样会 open("/dev/tty")。
p = rfs + "/etc/init.d/rcS"
s = open(p, "rb").read()
if b"# r56: static device nodes" in s:
    print("   rcS: static device nodes already present")
else:
    _old = b"mount -t devpts devpts /dev/pts\n"
    if _old not in s:
        raise SystemExit("r56: devpts mount line not found in rcS")
    _new = (b"# r56: static device nodes (udev never creates these: no /sys entry)\n"
            b"mknod /dev/tty     c 5 0 2>/dev/null\n"
            b"mknod /dev/zero    c 1 5 2>/dev/null\n"
            b"mknod /dev/full    c 1 7 2>/dev/null\n"
            b"mknod /dev/random  c 1 8 2>/dev/null\n"
            b"mknod /dev/urandom c 1 9 2>/dev/null\n"
            b"mknod /dev/ptmx    c 5 2 2>/dev/null\n"
            b"chmod 666 /dev/tty /dev/zero /dev/random /dev/urandom 2>/dev/null\n"
            + _old)
    s = s.replace(_old, _new, 1)
    open(p, "wb").write(s)
    print("   rcS: /dev 静态设备节点（tty/zero/full/random/urandom/ptmx）")

# --- r58: 后台任务改成"双 fork"，让它们归 init 收尸 -----------------------------
# 真机 ps（r57）：[scanstop] [dnsfix] [ethauto] [ntp] [echo] [rcS] 全是 Z。
# 原因：rcS 里 `cmd &` 起的子进程，父进程是 rcS 这一条链（最后 exec 成 sys_startup →
# runall → pcd），它永远不会 wait()，于是退出的子进程只能躺着当僵尸。32 MB 的机器上
# 攒多了会耗尽 PID/内存。改法是把每个后台任务再套一层子 shell：
#     ( cmd & )      —— 中间那层立刻退出，cmd 被 init(PID 1) 收养，init 会收尸。
p = rfs + "/etc/init.d/rcS"
s = open(p, "rb").read()
if b"( ( sleep 25;" in s:
    print("   rcS: 后台任务已经是双 fork")
else:
    import re as _re
    t = s.decode("utf-8")
    # 1) 多行的 ( while … done ) / ( for … done ) 循环
    n_loop = 0
    def _wrap_loop(m):
        global n_loop
        n_loop += 1
        return "( " + m.group(1) + " )"
    t = _re.sub(r"^(\( (?:while|for)[\s\S]*?\n\s*done \) >/dev/null 2>&1 &)$",
                _wrap_loop, t, flags=_re.M)
    # 2) 单行的 /etc/init.d/xxx … & 与 ( sleep 25; … ) &
    n_line = 0
    def _wrap_line(m):
        global n_line
        n_line += 1
        return m.group(1) + "( " + m.group(2) + " & )"
    t = _re.sub(r"^([ \t]*)((?:/etc/init\.d/[^\n]*|\( sleep 25;[^\n]*)) &$",
                _wrap_line, t, flags=_re.M)
    open(p, "wb").write(t.encode("utf-8"))
    print("   rcS: 双 fork 了 %d 个循环 + %d 个单行后台任务（僵尸归 init 收）" % (n_loop, n_line))

p = rfs + "/etc/fstab"
if os.path.exists(p):
    s = open(p, "rb").read()
    # 用正则，不靠空格数量（原厂 fstab 的列宽不统一，第一次就是这里没匹配上）
    s2 = re.sub(br"(?m)^(tmpfs\s+/dev\s+tmpfs\s+)defaults", br"\1mode=0755", s)
    s2 = re.sub(br"(?m)^(devpts\s+/dev/pts\s+devpts\s+)defaults", br"\1mode=0620", s2)
    if s2 != s:
        open(p, "wb").write(s2)
        print("   fstab: tmpfs/devpts 的 defaults -> mode=…")
    else:
        print("   fstab: 无需修改")

# --- r53: 1.37 的 ash **没有 `source` 内建**（CONFIG_ASH_BASH_COMPAT 没开）--------
# 真机 r52 日志：`/etc/init.d/rcS: line 77: source: not found`。
# 而 rcS 第 76-77 行正是 `if test -f /nvram/0/sys_setup.sh; then source ...`：
# source 失败 → 这一支什么也没干；可是 else 分支（原厂默认启动，pcd/docsis 那一堆）
# 也不会再跑 —— 等于整个 DSDK 栈被静默跳过。换成 POSIX 的 `. `，语义完全一样。
for _rel in ("/etc/init.d/rcS", "/etc/scripts/sys_startup_ErDis.sh",
             "/etc/scripts/sys_startup_ErEn.sh"):
    _p = rfs + _rel
    if not os.path.exists(_p):
        continue
    _s = open(_p, "rb").read()
    _s2 = _s.replace(b"source /", b". /")
    if _s2 != _s:
        open(_p, "wb").write(_s2)
        print("   %s: source -> ." % _rel)

# --- r54: 15 秒重启循环的根 —— ICC 没起来，nvread 读不到 NVRAM ----------------
# rcS 收尾是：`if [ -z $startup_file ]; then exec watchdog_rt -t 15 /dev/watchdog`
# 而 startup_file 来自 `nvread 0.0.1 str`。nvread 调 libticc 的 NVM_get_directly(),
# 依赖 `iccctl start` 建出来的 ICC 共享内存段（/var/tmp/icc_handle）。
# 共享内存不在 -> nvread 空 -> startup_file 空 -> 收尾去 exec watchdog_rt -t 15
# -> 15 秒一复位，DSDK 永远起不来（串口上就是本回合看到的"循环重启"）。
# 原厂把 `iccctl start` 放在 else(默认启动) 分支里；我们 r38 起用 /nvram/0/sys_setup.sh
# 顶替那一支，于是 ICC 就只剩钩子这一条命 —— 钩子挂掉(比如 r52 的 source 失效)，
# 整机就进重启循环。改成：进分支之前无条件拉一次 ICC（幂等），日志留痕。
_rcs = rfs + "/etc/init.d/rcS"
_s = open(_rcs, "rb").read()

_mnt = b"""if [ ! -z $nvrammtd ]; then
    mount -t jffs2 /dev/mtdblock$nvrammtd /nvram
fi"""
_mnt2 = _mnt + b"""
# r54: record whether /nvram really got mounted.
# /var is ramfs (lost on reset), so the important lines also go to /nvram
# (jffs2, survives the reboot loop) -- that is how we see WHY it reset.
mkdir -p /var/log /var/tmp 2>/dev/null
bsn() {
    echo "$1" >> /var/log/boot-stamp 2>/dev/null
    if grep -q " /nvram " /proc/mounts 2>/dev/null; then
        echo "$1" >> /nvram/bootlog.txt 2>/dev/null
        tail -n 40 /nvram/bootlog.txt > /var/tmp/bl.$$ 2>/dev/null && mv /var/tmp/bl.$$ /nvram/bootlog.txt 2>/dev/null
    fi
}
if grep -q " /nvram " /proc/mounts; then
    bsn "$(date +%s) nvram-ok mtd=$nvrammtd"
else
    bsn "$(date +%s) nvram-MISSING mtd=[$nvrammtd]"
fi"""
assert _mnt in _s
_s = _s.replace(_mnt, _mnt2, 1)

_hook = b"if test -f /nvram/0/sys_setup.sh"
assert _hook in _s
_s = _s.replace(_hook, b"""# r54: bring ICC up first (nvread reads NVRAM through it), in every branch
if test -x /usr/sbin/iccctl; then
    /usr/sbin/iccctl start >/dev/null 2>&1
    bsn "$(date +%s) icc-start rc=$?"
fi

""" + _hook, 1)

_tail = b"# If startup is disabled, run the watchdog manually"
assert _tail in _s
_s = _s.replace(_tail, b"""# r54: log the startup decision; if NVRAM is unreadable fall back to the
#      factory default startup instead of silently arming a 15s watchdog loop.
if [ -z "$startup_file" ] || [ ! -f "$startup_file" ]; then
    if [ -z "$enable_startup" ] && test -x /etc/scripts/sys_startup.sh; then
        startup_file=/etc/scripts/sys_startup.sh
        bsn "$(date +%s) startup-fallback nvram-unreadable"
    fi
fi
bsn "$(date +%s) startup enable=[$enable_startup] file=[$startup_file]"

""" + _tail, 1)
open(_rcs, "wb").write(_s)
print("   rcS: icc-start + nvram/startup 留痕 + 回退")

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
# r8: 暂时保持原厂的 askfirst（r3 只用原厂 inittab 就一切正常；respawn 会抢在 rcS
# 前面把 tts/0 变成前台进程组，rcS 之后的写控制台有可能被 SIGTTOU 停住）。
if d in s and c not in s:
    s = s.replace(d, c)
    print("   inittab: respawn -> 恢复 askfirst:-/bin/sh")
elif c in s:
    print("   inittab: askfirst 保持原样")
else:
    raise SystemExit("inittab: console shell line not found")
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

# --- --lite: 关掉 SNMP / BPI / QoS 三组非核心守护进程 -----------------------
# 这五个规则自己的 ACTIVE 改成 NO，同时把它们从别人的 START_COND 里摘掉 ——
# 否则 pcd 会等一个永远不会完成的规则（实测工厂配置里没有任何 ACTIVE=NO 的规则
# 被 ACTIVE=YES 的规则依赖，所以这一步必须自己做）。
import os
LITE_MODE = "1" if os.environ.get("LITE") == "1" else ("2" if os.environ.get("LITE2") == "1" else "")
if LITE_MODE:
    p = rfs + "/etc/scripts/docsis.pcd"
    s = open(p, "rb").read()
    n_before = s.count(b"RULE = ")
    if LITE_MODE == "2":
        # --- lite2（r87）：只关 SNMP + QoS，合计约 3.2 MB -------------------
        # r86-lite 的真机结果：eth0 RX 614 帧、br0/lan0 RX 0（§68.4）—— 桥没把物理口收进来。
        # 五个被关的守护里，只有 bpi_auth 调用 Dbridge_SetDbrige_Mode（strings 证据；
        # 另三个调用者是 dbridge_init / dispatcher / docsis_mac_manager，lite 里都还在跑）。
        # 所以 bpi_auth 最可能就是"把 LAN 口接进桥"的那一步 —— lite2 把它和 BPI 另外两件留下。
        # 关哪几条可以用 LITE2_RULES 覆盖（逗号分隔的规则名），默认 SNMP + QoS = ~3.2 MB。
        #   LITE2_RULES=DOCSIS_SNMPAGENT                  只关 SNMP（~2.0 MB，最小改动）
        #   LITE2_RULES=DOCSIS_SNMPAGENT,DOCSIS_QOSDSXSM  默认
        names = os.environ.get("LITE2_RULES", "DOCSIS_SNMPAGENT,DOCSIS_QOSDSXSM").split(",")
        kill = [n.strip().encode() for n in names if n.strip()]
    else:
        kill = [b"DOCSIS_BPIAUTH", b"DOCSIS_BPITEK", b"DOCSIS_BPISAMAP",
                b"DOCSIS_SNMPAGENT", b"DOCSIS_QOSDSXSM"]
    for name in kill:
        i = s.find(b"RULE = " + name)
        if i < 0:
            raise SystemExit("lite: rule %s not found" % name.decode())
        j = s.find(b"ACTIVE = YES", i)
        if j < 0 or j - i > 3000:
            raise SystemExit("lite: ACTIVE line of %s not found" % name.decode())
        s = s[:j] + b"ACTIVE = NO  " + s[j + len(b"ACTIVE = YES"):]
    # r86：这里原来把行尾的 \\r 一起丢掉了 —— split(b",") 之后最后一个字段带着 \\r，
    # 它被 kill 掉，整行就不再以 CRLF 结尾，join 之后 docsis.pcd 里出现 **裸 LF**，
    # 而且那个孤零零的 \\r 会跑到下一行开头（0089 之后复现：BPITEK / BPISAMAP / 另一条
    # 共 3 处，形如 "START_COND = RULE_COMPLETED\\n\\r"）。
    # 这台机器的 pcd 配置是 CRLF 的，格式一坏 pcd 就可能整套规则都不跑 —— 而 lan0/br0 正是
    # pcd 建的，于是"刷 lite 之后网口完全起不来"。修法：行尾的 CR 先摘下来，改完再装回去。
    changed = 0
    out = []
    for line in s.split(b"\n"):
        cr = b"\r" if line.endswith(b"\r") else b""
        body = line[:-1] if cr else line
        if body.startswith(b"START_COND"):
            parts = body.split(b",")
            keep = [x for x in parts if x.strip() not in kill]
            if len(keep) != len(parts):
                changed += 1
                # r89 真机定案（pcd_error_log.txt）：摘完只剩一个光秃秃的 `RULE_COMPLETED`
                # 是**非法**的 —— pcd 报 "Invalid or missing start condition token for NONE"
                # → "Unable to parse RULE_COMPLETED" → "premature termination"，
                # 然后**整份文件从这一行起后面的规则全部不加载**。r86-lite/r87-lite2 网口不通
                # 就是这个：EVENTMNGR 在第 851 行被摘成裸 RULE_COMPLETED，于是它后面的
                # DISPATCHER / MACDRIVER / MACMANAGER / 各 manager 全没了，桥自然接不上。
                # 合法写法：补一个"一定会完成、而且很早完成"的规则名。
                # 注意 keep[0] 带着 "START_COND = " 前缀，别跟裸关键字比
                if len(keep) == 1 and keep[0].rstrip().endswith(b"RULE_COMPLETED"):
                    body = keep[0].rstrip() + b",DOCSIS_HALREADY"
                else:
                    body = b",".join(keep)
        out.append(body + cr)
    joined = b"\n".join(out)
    # 后置断言 2（r89）：任何 START_COND 都不许只剩一个裸 RULE_COMPLETED —— 那会让 pcd
    # 从这一行起放弃整份文件（见上）。同时规则总数必须与 factory 一致（不许丢规则）。
    bare = [ln for ln in joined.split(b"\n")
            if ln.rstrip(b"\r").strip() == b"START_COND = RULE_COMPLETED"]
    if bare:
        raise SystemExit("lite: %d 行 START_COND 只剩裸 RULE_COMPLETED（pcd 会中止解析）" % len(bare))
    if joined.count(b"RULE = ") != n_before:
        raise SystemExit("lite: 规则数从 %d 变成 %d —— 不许丢规则" % (n_before, joined.count(b"RULE = ")))
    # 后置断言 3：整份文件必须仍然只有 CRLF（每个 \\n 前面都得是 \\r）
    bad = [i for i, ch in enumerate(joined) if ch == 0x0A and (i == 0 or joined[i - 1] != 0x0D)]
    if bad:
        raise SystemExit("lite: docsis.pcd 里 %d 处裸 LF（首个在 %d）" % (len(bad), bad[0]))
    if joined.count(b"ACTIVE = YES") + joined.count(b"ACTIVE = NO") < 1:
        raise SystemExit("lite: docsis.pcd 里 ACTIVE 行不见了")
    open(p, "wb").write(joined)
    print("   docsis.pcd: lite%s -> %s = NO，%d 行 START_COND 已摘除依赖"
          % (LITE_MODE, "/".join(x.decode() for x in kill), changed))

    # r75：规则关掉之后，SNMP 那套文件在 lite 里就是死重量 —— 一并摘掉。
    # 证据：`readelf -d` 扫遍整棵 rootfs，没有任何二进制的 DT_NEEDED 里有 libsnmp.so
    #      （只有 snmp_agent_cm 自己用）；除 pcd 外只有 productionmode / runmotodebug
    #      两个**工厂脚本**按名字提到 snmp_agent_cm / snmpcmd，正常开机不会碰。
    # bpi_* / qos_dsx_sm 只有七十来 KB，留着不删（万一有脚本按名字找它们）。
    freed = 0
    do_snmp = b"DOCSIS_SNMPAGENT" in kill
    # r86：库的真名是 lib/libusnmp.so（多一个 u）。原来写 lib/libsnmp.so，
    # os.path.exists 为假，于是 322 KB 的那份库一直躺在 lite 里 —— 而它唯一的
    # 使用者 snmp_agent_cm 已经被删掉了（grep -rl "libusnmp.so" 只命中那一个二进制）。
    for rel in (("lib/libusnmp.so", "lib/libsnmp.so", "usr/sbin/snmp_agent_cm", "usr/sbin/snmpcmd")
                if do_snmp else ()):
        f = os.path.join(rfs, rel)
        if os.path.exists(f):
            freed += os.path.getsize(f)
            os.unlink(f)
    print("   lite: 删掉 SNMP 三件（libsnmp/snmp_agent_cm/snmpcmd），省 %d KB" % (freed // 1024))
    # 留个标记文件：网页「系统 → 一键体检」会据此说明这是 lite
    with open(os.path.join(rfs, "etc/sb6120-lite"), "w") as fh:
        off = " ".join(x.decode().replace("DOCSIS_", "") for x in kill)
        fh.write("lite%s：关闭 %s\n"
                 "      其余 docsis.pcd 规则与 factory 一致；%s\n"
                 % (LITE_MODE, off,
                    "libusnmp.so / snmp_agent_cm / snmpcmd 已移除。" if do_snmp
                    else "文件一个没删（只关规则）。"))

    # 网页「原生功能」页同步标成"关"，别让页面和实际对不上
    p = rfs + "/www/natfeat.htm"
    lines = open(p, "rb").read().split(b"\n")
    hit = 0
    RMAP = {b"DOCSIS_SNMPAGENT": b"snmp_agent_cm", b"DOCSIS_QOSDSXSM": b"qos_dsx_sm",
            b"DOCSIS_BPIAUTH": b"bpi_auth", b"DOCSIS_BPITEK": b"bpi_tek",
            b"DOCSIS_BPISAMAP": b"bpi_sa_map"}
    target = tuple(RMAP[k] for k in kill)
    for k, line in enumerate(lines):
        f = line.split(b"|")
        # 首行是 "# group|name|cfg|proc|desc" 表头，数据行没有 '#' 前缀
        if len(f) >= 5 and f[3] in target:
            f[2] = b"0"
            lines[k] = b"|".join(f)
            hit += 1
    open(p, "wb").write(b"\n".join(lines))
    print("   natfeat.htm: %d 行标记为 关" % hit)
PY

# 可复现构建：把整棵树的时间戳钉死，否则每次构建 mtime 不同 -> squashfs 哈希不同。
# （r28 及以前的产物都是"当时的时间戳"，重新构建哈希必然不同；从 r29 起可复现。）
FIXED_TS=${SOURCE_DATE_EPOCH:-1600000000}
find "$RFS" -exec touch -h -d "@$FIXED_TS" {} + 2>/dev/null || true

echo "== 3/5 squashfs"
python3 tools/build_rootfs_sqfs.py "$RFS" "$WORK/rfs.sqfs" --mksquashfs "$MKSQUASHFS"

echo "== 4/5 image (UBFI + full flash) + bootcmd hook"
python3 tools/make_image.py \
    --base "$BASE" \
    --rootfs-sqfs "$WORK/rfs.sqfs" \
    --script extracted/ubfi1/script.txt \
    --zImage extracted/ubfi1/zImage \
    --slot 1 --actimage 1 --env bootdelay=5 \
    --env ubootpartsize=0x20000 --env envpartsize=0x10000 --env evalval=0x3f0f18 \
    --out "$WORK/sb6120-web-$VER.bin" | tail -16
# ★ 这三个变量不是"可选冗余"：槽里那份启动脚本用 eval 做算术、用 envpartsize/ubootpartsize
#   算分区偏移，缺了 mtdparts 的长度就是空的 -> 内核 VFS panic（见 docs §39）。
#   所以不论 --base 是原厂 dump 还是真机 dump（哪怕 base 里已经被删掉），这里都强制写回。
python3 tools/patch_bootcmd_hook.py "$WORK/sb6120-web-$VER.bin" | sed 's/^/   /'
echo "== 4.5/5 env 必需变量复核"
python3 tools/env_check.py --image "$WORK/sb6120-web-$VER.bin" | sed 's/^/   /'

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
