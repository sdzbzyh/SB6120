# SB6120 网页控制台 + `sbflash` 工具

Linux 用户态的一套"网页刷机 / 备份 / 环境变量"控制台，跑在板子自带的 `ti_webserver`
（CGI 容器）里，**不碰 U-Boot、不碰内核**。已预装进编程器镜像
（见 [`docs/固件说明-编程器版.md`](../docs/固件说明-编程器版.md)）。

```
device/
├── bin/sbflash               ★ 设备上真正跑的：ARM 大端、静态、无 libc、24 KB
├── src/sbflash-fw.c            上面那个二进制的源码（freestanding，raw syscalls）
├── src/sbflash.c               同样的功能但用 libc 写，方便在 PC 上编译调试
├── src/build.sh                交叉编译脚本（zig 或 TI/armeb 工具链均可）
├── www/index.html              前端主页面（26 KB，见 §8 的 32 KB 上限）
├── www/climenu-*.htm           CLI 中文菜单树数据（meta + 6 块，每块 ≤ 5.4 KB）
├── www/cgi-bin/api             CGI shim：exec /usr/sbin/sbflash www "$QUERY_STRING" ...
├── www/cgi-bin/sh              网页上的"真机 shell"通道
├── www/cgi-bin/diag            串口/终端状态诊断
├── www/cgi-bin/eth             网口自动模式（shell CGI，查询/切换 DHCP 客户端/服务器）
├── etc/init.d/websrv           启停脚本（先停原厂 web server，再服务 /www）
├── etc/init.d/climap           CLI 菜单树采集器（递归喂 help，写 /var/tmp/climap.txt）
├── etc/init.d/ethauto          网口自动侦测：对端是 DHCP 服务器就当客户端，否则当服务器
├── etc/init.d/{scanstop,logcap} 开机 scan 0 / 日志截断
├── etc/init.d/telnetd          2323 端口的 telnet（真 pty，top/Ctrl-C 正常）
├── etc/init.d/ssh              22 端口的 dropbear 0.50（用原厂 /etc/rsa_key.priv，root/sb6120）
├── etc/init.d/sshnew           ★ r34：2222 端口跑自编 dropbear 2026.95（ed25519/chacha20/rsa-sha2）
├── etc/init.d/ntp              ★ r34：一次性 NTP 校时（只有 /nvram/ntpserver 存在才跑）
├── etc/httpd-www2.conf         ★ r34：8080 口令模板（拷到 /nvram/wwwflash.auth 才生效）
├── usr/sbin/usbgadget          ★ r34：insmod 原厂 g_ether.ko → usb0（USB 网卡）
├── usr/sbin/bbcheck            ★ r35：真机上验证"自编 busybox 能不能顶掉原厂那份"
├── www/cgi-bin/sbdiag          预置诊断 + telnet/ssh 开关 + U-Boot TFTP 恢复开关（短 URL）
├── www/natfeat.htm             原生功能清单（56 项，开/关/自动三态，tools/gen_native_features.py 生成）
├── tools/gen_cli_tree.py   →   采集原文 + 翻译表 → climenu-*.htm（在仓库 tools/ 下）
└── install.sh                  手动安装到 /nvram/www（不想刷固件时用）
```

## 一、`sbflash` 命令

```
sbflash info                          # /proc/mtd 分区表
sbflash dump   <mtdnum> <outfile>     # 备份一个分区
sbflash verify <ubfi-file>            # uImage 头/数据 CRC + UBFI 长度表 + kernel/rootfs 格式
sbflash write  <mtdnum> <file>        # 擦除 → 写 → 读回比对（不自己改 ACTIMAGE）
sbflash recv   <mtdnum> < image       # 流式写：stdin 边收边写，内存只占 96 KB
sbflash check  <mtdnum>               # 只读校验已有镜像（和 recv 同一套校验）
sbflash settime <epoch>               # 设时间（没有 RTC；网页会自动设）
sbflash envget                        # 打印 U-Boot 环境变量
sbflash envset <key> <value>          # 改一个变量，env1/env2 两份都写，CRC 重算
sbflash envunset <key>
sbflash www "<query>" <method> <len>  # 网页控制台用的 API（见下）
sbflash i2c    <bus> scan             # r34: I²C 扫描 0x08..0x77（谁 ACK 谁在）
sbflash i2c    <bus> get <addr> [reg] # r34: 读 1 字节（给 reg 就先写寄存器指针）
sbflash i2c    <bus> set <addr> <reg> <val>   # r34: 写 1 字节
```

`bbcheck`（r35）不是刷写工具，是**判断"能不能换掉原厂 busybox"**的脚本：

```sh
bbcheck                # 全跑：清单 / shell 等价性 / 30 个基础命令 / tar 交叉兼容
bbcheck --quick        # 只跑清单 + shell 等价性
bbcheck --list         # 只看谁指向谁（改指向之后用）
```

它不碰 flash、不改网络、不改时钟、**不 open /dev/watchdog**（`NOWAYOUT=y`，一开就关不掉）。
判定标准：`FAIL=0` 才考虑用 `tools/build_device_firmware.sh --bb-base` 出下一级镜像。

`sbflash i2c` 依赖 `/dev/i2c-N`。原厂 `/dev` 里没有这个节点，rcS 会按 `/proc/devices` 里
的 `i2c` 主设备号现建（2.6.18 是 `c 89 0`）；手动建也一样：
`mknod /dev/i2c-0 c 89 0`。参数都吃 `0x50` 和 `80` 两种写法。

例：

```sh
sbflash verify /var/tmp/puma5_ubfi
sbflash write 3 /var/tmp/puma5_ubfi && sbflash envset ACTIMAGE 1 && reboot
```

## 二、网页 API（`/cgi-bin/api?cmd=...`）

| 请求 | 返回 |
|---|---|
| `GET cmd=status` | `version=` `kernel=` `uptime=` `mem=` `ip=` `actimage=` `mtd=` |
| `GET cmd=parts` | 每行 `编号\|名字\|大小` |
| `GET cmd=env` | 环境变量，一行一个 `KEY=VALUE` |
| `GET cmd=envset&k=K&v=V` | `ok=1` |
| `GET cmd=backup&part=3` | 二进制流（分区原始内容） |
| `POST cmd=upload` | 请求体 = 固件；返回 `ok=1 size=N status=valid` |
| `GET cmd=flash&slot=1` | 校验 + 写入非运行槽 + 改 `ACTIMAGE`；返回 `ok=1` |
| `POST cmd=recv&slot=1` | 请求体直接流式写进槽（不落 /var），完成后校验再改 `ACTIMAGE` |
| `GET cmd=check&slot=1\|part=N` | 只读校验 |
| `GET cmd=settime&t=<epoch>` | 设系统时间 |
| `GET cmd=log` | `/var/log/messages` |
| `GET cmd=reboot` | `ok=1` 后重启 |

写入前会做三重校验（两层 uImage 的 header/data CRC、UBFI 长度表、kernel/rootfs 格式），
写后做读回比对；任何一步失败都不会改 `ACTIMAGE`。

## 三、编译

```bash
# 方式 A：zig（任何平台，无需 TI 工具链）
./src/build-fw.sh                       # -> bin/sbflash，末尾自检 BE32 / e_flags
# ★ 必须用 ld.lld 直接链接：zig 的 cc 默认产出 BE8（指令小端），而本机内核跑 BE32
#   （原厂 busybox 的 e_flags=0x4000002，没有 EF_ARM_BE8）。链接后检查：
#   e_flags 不能有 0x800000，代码里 'svc #0' 的字节应是 ef 00 00 00

# 方式 B：原厂工具链
CROSS_COMPILE=armeb-linux-uclibceabi- ./build.sh    # 编 libc 版 sbflash.c（PC 上也能用）
```

## 四、测试（没有硬件也能跑）

`tools/emu_sbflash.py` 用 Unicorn 直接跑这个 ARM 大端二进制，把 open/read/write/ioctl
映射到 Python 对象上，flash 是一个 8 MB 的 bytearray（擦除=写 0xFF）：

```bash
python3 tools/emu_sbflash.py device/bin/sbflash verify /tmp/puma5_ubfi
python3 tools/emu_sbflash.py device/bin/sbflash info
python3 tools/emu_sbflash.py device/bin/sbflash envget --dump SB6120.bin
python3 tools/emu_sbflash.py device/bin/sbflash envset ACTIMAGE 1 --dump SB6120.bin
python3 tools/emu_sbflash.py device/bin/sbflash www "cmd=status" --dump SB6120.bin
python3 tools/emu_sbflash.py device/bin/sbflash check 3 --dump SB6120.bin
python3 tools/emu_sbflash.py device/bin/sbflash recv 3 /tmp/puma5_ubfi
python3 tools/emu_sbflash.py device/bin/sbflash www "cmd=upload" --method POST \
        --stdin-file /tmp/puma5_ubfi --dump SB6120.bin
```

本次交付前跑过的验证：`verify` 对真实 UBFI 返回 `status=valid`、`write` 写完后 flash
内容与镜像逐字节相同且尾部仍是 0xFF、`envset` 后两份 env 的 CRC 都能被重新解析、
`upload`+`flash` 全流程走通（含 ACTIMAGE 改写）。

## 五、手动安装（不刷固件时）

```bash
scp -r device root@192.168.100.1:/nvram/
cd /nvram/device && ./install.sh --replace
```

## 六、真机教训：原厂 web server 会抢 80 端口（r2 修复）

第一版上机后浏览器打开 `192.168.100.1` 得到的是**摩托罗拉原厂界面**（SURFboard Cable Modem
Status），不是我们的控制台。原因不在我们的脚本，而在 pcd：

```
extracted/rootfs-1.0.6.14/etc/scripts/docsis.pcd

RULE = MOTO_WEB
START_COND = RULE_COMPLETED,DOCSIS_MACMANAGER     ← 等 DOCSIS_MACMANAGER 跑完才启动
COMMAND = /usr/sbin/ti_webserver -plugin libhttp_plugin.so -d /mot/web -c cgi-bin
DAEMON = YES                                      ← 被杀了 pcd 还会拉起来
```

它在 `rcS`（我们启动 websrv 的地方）**之后**才起来，而且有守护重启，所以
"杀掉它、起我们的" 是必输的竞态。**r2 的做法是把这条规则设成 `ACTIVE = NO`**
（`tools/build_device_firmware.sh` 自动改），工厂界面让位，`/www` 从开机就占着 80 端口；
`/etc/init.d/websrv` 另外还有 `watch` 守护循环，进程意外死掉 30 秒内会自己回来。

### 6.1 额外的两个 CGI（远程诊断用）

| URL | 作用 |
|---|---|
| `/cgi-bin/diag` | 纯文本诊断：`/proc/cmdline`、**`/proc/tty/driver/serial`（串口 rx/tx 计数）**、`/proc/interrupts`、`ps`、`/proc/net/tcp`、`/proc/mtd`、`free`、websrv 日志尾部 |
| `/cgi-bin/sh?c=<命令，空格写 +>` | 最小命令通道（`POST` 时请求体就是命令），只接受 `192.168.*`/`10.*`/`127.*` 来源；用法：`curl 'http://192.168.100.1/cgi-bin/sh?c=ls+-l+/'` |

**串口"能看不能输"怎么判定**：开着 `/cgi-bin/diag` 页面，在终端里敲任意键再刷新——
`serial` 那节里 ttyS0 的 `rx:` 计数如果**不涨**，就是板子根本没收到（USB-TTL 的 TX→板子 RX
那一路、共地、或 `docs/hardware.md` 2.1 里新批次板缺失的 **R271/R272** 0 Ω 电阻），与固件无关；
如果 `rx:` 在涨但拿不到 shell，那才是 getty/输入缓冲的问题。

---

## 七、真机教训（r3）：这个 rootfs 里没有 `sed/awk/tail/wc/tr/mv`

写设备端脚本时**只能用**：

```
sh(ash) 内建 + cat chmod cp rm mkdir sleep ps grep cut kill date ls stat mount free
ifconfig route dd sync tar readlink hexdump timeout test echo usleep top uname
mknod chroot vi reboot poweroff halt init login insmod rmmod lsmod wget
```

（`/bin/busybox` 编译进去的 applet 就这些，`/usr/bin` 里另有 `cut free wget`。）
**没有** `sed awk tail head wc tr mv sort killall printf ip df du mdev expr find xargs`。
两个典型的坑：

1. `alive()` 原来写 `$(tr '\0' ' ' < /proc/$p/cmdline)` 再 `case ... *-d /www*`：
   `tr` 不存在，而且 **shell 命令替换遇到 NUL 就截断**，拿到的只是 `argv[0]`，
   于是"我们的 server 明明在跑"也被判成 `dead`，watchdog 每 30 秒白重启一次。
   现在一律用 `grep -qa ti_webserver /proc/$p/cmdline`（二进制安全）。
2. `diag` 里 `tail -n 40 /var/tmp/websrv.log || echo "(no ...)"`：
   文件其实存在，是 `tail` 不存在（127）才走了 fallback。先用 `test -f`，再 `cat`。

另外 `ps` 按 **79 列**截断命令行，所以 `-d /www -c cgi-bin` 在 `ps` 里只显示成 `-d /`——
不要据此判断 docroot。

r3 还顺手治了两件事：**默认文档名是 `index.htm`**（原厂 `/mot/web/index.htm`，我们以前只放了
`index.html`，`/` 因此 404；现在两个名字都有），**TI logger 默认写 `/dev/console`**
（`system.pcd` 里改成 `--output=/var/log/messages`，串口才安静下来，日志页也才有内容）。

### 7.1 r4 追加

- **串口刷屏的真凶是 rcS 的 stdout**：`inittab` 里 `tts/0::sysinit:…rcS > /dev/console 2> /dev/console`，
  rcS 最后 `exec runall` → `pcd` → 所有守护进程继承这个 fd。改成 `> /dev/null` 后串口只剩 shell 和内核。
  同时把 `askfirst` 换成 `respawn`，开机直接出 `#`，不用按 Enter。
  另外 `rm -f /dev/console; mknod /dev/console c 1 3`：全 rootfs 里按路径打开 `/dev/console` 的只有
  `logger`，把节点指到 null 就断了它退回控制台的路。
- **这个 rootfs 的 udev 不创建 `/dev/mtdN`**（只把 ttyS 改名成 tts/），于是 `sbflash` 报
  `cannot read env`、备份也打不开设备。rcS 里补 `mknod /dev/mtdN c 90 2N`、`/dev/mtdblockN b 31 N`，
  `sbflash` 的 `mtd_open()` 再对 `/dev/mtdblockN` 兜底。
- **`index.html` 里 `f.length<4` 是错的**：`/cgi-bin/api?cmd=parts` 每行是 `num|name|size` 三段。
- `/cgi-bin/diag` 现在会做 5 秒 `write_bytes` 采样，直接点名「谁在往 console 写」。

### 7.2 r5 追加（r4 的翻车 与 串口终端模式）

- **绝不能在 inittab 里把 rcS 重定向到 `/dev/null`**：init 执行 sysinit 的那一刻 `/dev` 还是空 tmpfs
  （空目录 + `console.dev`/`tts/0.dev` 两个描述文件），`/dev/null` 不存在 → `sh -c "... > /dev/null"`
  直接失败 → rcS 一行都没跑 → 没有 pcd/DSDK/网页，42 秒后被 Avalanche 看门狗复位。
  静音要写在 rcS 内部（`mount /dev/pts` 之后先 `mknod /dev/null c 1 3`，再 `exec >/dev/null 2>&1`）。
- **`/dev/console` 在 init 阶段是可用的**（内核按 `console.dev` 建节点），`/dev/null` 不是。
- `sbflash tty [set]`：读写 `/dev/tts/0` 的 termios。raw 模式下串口"能看不能输"（不回显、不成行），
  rcS 和 websrv 的 30 秒循环都会 `sbflash tty set` 把它修回来；`/cgi-bin/diag` 会打印当前
  `echo=/icanon=/icrnl=`，用来区分"终端模式问题"和"RX 线没接"。

### 7.3 r7 追加（最重要的一条 shell 教训）

- **`:` / `exec` 这类 special builtin 的重定向失败，会让非交互 shell 直接退出**，几乎没有输出。
  `[ -f x ] || : > x` 看起来无害，失败时却是"静默自杀"。实测：`dash -c ': > /nonexistent/x; echo alive'`
  连 `alive` 都不会打印。设备端脚本要么用 `echo … >`（普通内建，失败不致命），要么整条丢进 `( … ) &`。
- **rcS 死在半路 = 看门狗 42 秒复位 + 网页打不开**。所以 rcS 关键路径上只能放已验证的东西，
  其余（mknod、建日志文件、termios…）一律后台执行或加 `timeout`。
- `/dev/console` 在 init 阶段可用（内核按 `console.dev` 建节点），`/dev/null` 只有等 rcS 里
  `udevstart` 之后才有 —— 所以 `exec >/dev/null` 之前必须 `[ -c /dev/null ]`。

## 八、网页体积的硬上限：单个文件 32 KB

`ti_webserver` 只有 `text/html` / `image/gif` 两种 MIME，静态文件走 `sendfile`。
r20 把 63 KB 的菜单数据内嵌进 `index.html`（整页 81 KB），结果**浏览器拿到的 `<script>` 被截断**，
未闭合的脚本整块被丢弃 —— 页面照常显示上半截，但状态永远「读取中」、所有标签点不动。

| 版本 | index.html | 结果 |
| --- | --- | --- |
| r17 | 21 KB | 正常 |
| r18 | 23 KB | 正常 |
| r20 | 81 KB | **整页 JS 不执行** |
| r21/r22 | 26 KB | 正常（数据拆成 6 块异步读） |

规矩：**`index.html` 超过 32 KB 就得往外拆**，新数据一律走 `climenu-*.htm` 这种小文件 + XHR。

## 九、网口自动模式（`/etc/init.d/ethauto`）

> **r36 起因 r35 的一次真机事故重写：LAN 的地址不能配在 `eth0` 上。**
> `ls /sys/class/net/br0/brif/` → `eth0  lbr0`，也就是说 `eth0` 只是 `br0` 的一个端口；
> 网线上的帧由内核交给 **`lan0`** 的 IP 栈处理（`/proc/net/arp` 里 PC 的记录就挂在 `lan0` 上）。
> 把 `192.168.100.1` 配在 `eth0` 上的后果是：`eth0` RX 一直在涨、
> TX 一个字节不发、`Udp OutDatagrams=0`、`NoPorts=0` —— 收得到、回不出去，PC 拿不到地址。
> 所以设备选择顺序是 **`lan0` → `br0` → `eth0`**，`eth0` 上不再留地址；
> r28~r35 里的 `clear_lan0`（"lan0 后面没接东西"那个判断）**是错的，已删除**。
> 细节见 [`docs/固件说明-编程器版.md`](../docs/固件说明-编程器版.md) §0.41。

开机（rcS 后台）和网页「系统 → 网口自动配置」都会调用它：

0. 先挑设备：`lan0` 存在就用它，否则 `br0`，都没有才退回 `eth0`；
   启动时 `lan0` 往往还没被 pcd 建出来，所以先在 `eth0` 上起来，后台每 10 秒巡一次，
   `lan0` 一出现就**迁移**过去（只会往更好的设备迁，不会来回抖）；
1. `/sbin/udhcpc -n -q -f` 在选中的设备上试探一次（`-n` = 拿不到租约立刻失败）；
2. 拿到 → **客户端模式**：按租约配地址，若网段不是 `192.168.100.x`，
   再给同一块网卡挂一个 `192.168.100.1` 别名（`${if}:0`），保证网页永远不会失联；
3. 拿不到 → **服务器模式**：`192.168.100.1/24` + `/sbin/udhcpd`，给电脑发
   `192.168.100.10-50`（刻意避开 `.1`–`.9`，用静态 `.2` 的电脑不会冲突）。

```
ethauto auto      # 侦测并自动切换（默认）
ethauto client    # 强制客户端（失败回落服务器）
ethauto server    # 强制作服务器
ethauto static    # 固定 192.168.100.1，不起 DHCP
ethauto status    # 打印 /var/tmp/ethmode
```

状态文件 `/var/tmp/ethmode` 形如 `mode=server ip=192.168.100.1 pool=192.168.100.10-192.168.100.50 if=lan0 peer=dhcp-client`
（r36 起多了 `if=`，一眼看出用的是哪块网卡）。
网页侧 `GET /cgi-bin/eth?auto|client|server|static` 都是**丢后台执行**再轮询 ——
改地址会让当前 TCP 连接断掉，不能同步等。

> 这两个二进制不是 busybox 小程序，是 `/sbin/udhcpc` 与 `/sbin/udhcpd`；
> 客户端的 `-x` 是 `--noroute`，**不是重试参数** —— 这份 0.9.7 的 `strings` 里只有
> `-b -c -H -f -i -n -p -q -r -s -v -x`，**没有 `-t/-T`**；加了 `-t` 会打 usage 直接退出，
> 于是每一次探测都会被误判成"对端没有 DHCP 服务器"。探测因此固定要等约 14 秒。
>
> 另外 `udhcpd` daemon 化之后 `/proc/N/cmdline` 只剩光秃秃的 `udhcpd`，
> 所以 `stop_dhcp()` 按**进程身份**匹配（`udhcpd*` / `*/sbin/udhcpd*` / `*/sbin/udhcpc*`），
> 不再按 `/var/tmp/udhcpd.conf` 这条路径 —— 后者杀不掉 daemon 化出来的那个实例。

## 十、CLI 中文菜单树

设备上的 `climap` 逐层走进 Motorola CLI 的每个菜单执行 `help`，把原文写到
`/var/tmp/climap.txt`（31 个菜单 / 628 条）。仓库里 `evidence/cli-menu-map-1.0.6.15-r19.txt`
就是一次完整采集，`tools/gen_cli_tree.py` 把它 + 翻译表（`MENU_ZH` / `CMD_ZH` / `COMMON_ZH`）
生成成 `www/climenu-*.htm`，网页「CLI 诊断」按块读取后渲染成可点的中文树。

补翻译只改 `tools/gen_cli_tree.py` 再跑一次，不用碰页面。
