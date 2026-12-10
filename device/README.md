# SB6120 网页控制台 + `sbflash` 工具

Linux 用户态的一套"网页刷机 / 备份 / 环境变量"控制台，跑在板子自带的 `ti_webserver`
（CGI 容器）里，**不碰 U-Boot、不碰内核**。已预装进编程器镜像
（见 [`docs/固件说明-编程器版.md`](../docs/固件说明-编程器版.md)）。

```
device/
├── bin/sbflash               ★ 设备上真正跑的：ARM 大端、静态、无 libc、36 KB
├── src/sbflash-fw.c            上面那个二进制的源码（freestanding，raw syscalls）
├── src/sbflash.c               同样的功能但用 libc 写，方便在 PC 上编译调试
├── src/build.sh                交叉编译脚本（zig 或 TI/armeb 工具链均可）
├── www/index.html              前端（单文件，12 KB）
├── www/cgi-bin/api             3 行 shim：exec /usr/sbin/sbflash www "$QUERY_STRING" ...
├── etc/init.d/websrv           启停脚本（先停原厂 web server，再服务 /www）
└── install.sh                  手动安装到 /nvram/www（不想刷固件时用）
```

## 一、`sbflash` 命令

```
sbflash info                          # /proc/mtd 分区表
sbflash dump   <mtdnum> <outfile>     # 备份一个分区
sbflash verify <ubfi-file>            # uImage 头/数据 CRC + UBFI 长度表 + kernel/rootfs 格式
sbflash write  <mtdnum> <file>        # 擦除 → 写 → 读回比对（不自己改 ACTIMAGE）
sbflash envget                        # 打印 U-Boot 环境变量
sbflash envset <key> <value>          # 改一个变量，env1/env2 两份都写，CRC 重算
sbflash envunset <key>
sbflash www "<query>" <method> <len>  # 网页控制台用的 API（见下）
```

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
| `GET cmd=log` | `/var/log/messages` |
| `GET cmd=reboot` | `ok=1` 后重启 |

写入前会做三重校验（两层 uImage 的 header/data CRC、UBFI 长度表、kernel/rootfs 格式），
写后做读回比对；任何一步失败都不会改 `ACTIMAGE`。

## 三、编译

```bash
# 方式 A：zig（任何平台，无需 TI 工具链）
pip install ziglang
python3 -m ziglang cc -target armeb-freestanding-eabi -mcpu=arm1176jzf_s \
    -O2 -ffreestanding -fno-builtin -fno-sanitize=all -c -o fw.o src/sbflash-fw.c
python3 -m ziglang ld.lld -m armelfb -static -S -e _start --build-id=none -o bin/sbflash fw.o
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
