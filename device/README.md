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
