# 把 `uboot-qsdk12.5-build` 的 Web 界面搬到 SB6120：可行性分析

> 目标仓库：`https://github.com/sdzbzyh/uboot-qsdk12.5-build`
> 分析基准：同名上游公开仓库 `chenxin527/uboot-qsdk12.5-build`（uBootKit，IPQ 平台 U-Boot）。
> ✅ 你的仓库已公开，我已 `git clone` 逐目录核对：`u-boot-2016/failsafe/` 与上游
> `chenxin527/uboot-qsdk12.5-build` 的 `failsafe/` **逐字节一致**（`diff -rq` 无输出），
> 也就是说控件/接口就是**原版 uBootKit**（Qualcomm IPQ 的 U-Boot httpd/tcp/dhcpd/telnetd +
> `fsdata/` 前端 + `modules/` 的 Qualcomm 专用实现，含 Qualcomm 才有的 `mibib.c`）。
> 你的仓库额外带了 `pa220-spi-normal.img`、`pa220-uboot-region.bin`、`pa220-uboot-disassembly.txt`、
> `stage1/stage2.dts`、`build.sh` —— 都是 IPQ/PA220 相关，与 Puma5 无关。
>
> 结论不变：**这套东西不能跑在 SB6120 的 U-Boot 里**（原因见 §2），
> 但它的**界面和功能集合**已经在 Linux 侧实现了一份可直接用的版本：见 [`device/`](../device/README.md)。

---

## 0. 实施状态（截至当前提交）

| 方案 | 状态 |
|---|---|
| **U-Boot 里跑 uBootKit（带 web 的 U-Boot）** | ❌ **没有实现，也不建议按原样做**（原因见 §2：1.2.0 无 TCP、分区只剩 21 KiB） |
| **Linux 侧等价物（`ti_webserver` + CGI + `sbflash`）** | ✅ **已实现**，并已打进编程器固件（[`docs/固件说明-编程器版.md`](固件说明-编程器版.md)），代码在 [`device/`](../device/README.md) |
| **重建一个"带 TCP/HTTP"的 U-Boot** | ⏳ 未开始；所有前置材料已收齐（见下） |

重建 U-Boot 现在**有据可依**了：ARRIS TG862 的 PSP U-Boot 1.2.0 里就有
`board/tnetc550/`（SB6120 的板级目录）、`cpu/arm1176/puma5/`、
`include/configs/tnetc550.h`（767 行，`CFG_FLASH1_BASE=0x48000000` 正是本机 SPI flash 窗口），
已归档到 [`docs/vendor-src/uboot-pspu-1.2.0/`](vendor-src/uboot-pspu-1.2.0/README.md)。
但它的 `net/` 里**只有 bootp/tftp/nfs/rarp/sntp，没有 TCP，更没有 httpd**
——要在 U-Boot 里提供网页，得从零写 TCP + HTTP 服务器，并同时裁掉别的功能腾出空间。

### 如果一定要做，三档方案

| 档 | 做什么 | 工作量 | 风险 |
|---|---|---|---|
| **L1** | 不改 U-Boot：Linux 里跑网页（**已交付**），U-Boot 挂了靠 UBFI2 回滚 + 编程器 | 0 | 无 |
| **L2** | 用 `tnetc550` 源码重建一个 U-Boot（先不加网页），验证它能启动、能跑 `run update1`；体积量准后再决定加什么 | 3–5 天（含反复上板） | 中：刷 mtd0 失败只能编程器救 |
| **L3** | 在 L2 基础上写最小 TCP（单连接、无拥塞控制）+ HTTP/1.0 + 上传/刷机接口，裁掉 bootp/rarp/nfs/sntp 腾空间 | 2–4 周 | 高：内存/栈约束、无 RTOS、调试只能靠串口 |

## 1. 那个 Web 页面到底是什么

`uBootKit` = **跑在 U-Boot 里的 HTTP 服务器 + 前端页面**（`failsafe/` 目录），
后端是 MediaTek 2019 年放进 U-Boot 的 GPL httpd（`net/httpd.c` + `net/tcp.c`），
on top 加了这套"救援 UI"。它**不是** Linux 里的网页。

前端（`failsafe/fsdata/`，共 12 个文件，未压缩 **404 KB**）：

| 文件 | 大小 | 作用 |
<p></p>
|---|---|---|
| `index.html` | 1 KB | 主页壳 |
| `main.js` | **283 KB** | 打包后的前端逻辑（Argon 风格 UI，fetch 调用后端 API） |
| `style.css` | **87 KB** | 样式 |
| `backup.html` | 5.5 KB | 备份/恢复（下载整片 flash、按分区备份） |
| `env.html` | 4 KB | U-Boot 环境变量增删改 |
| `mac.html` | 3.2 KB | MAC 地址读写 |
| `network.html` | 3.9 KB | IP/掩码/网关/DHCP |
| `settings.html` | 4 KB | 各种开关（telnet、httpd 调试、自动升级…） |
| `syslog.html` | 2.5 KB | 串口日志 |
| `webterm.html` | 3.5 KB | 网页里的 shell（通过 HTTP 执行命令） |
| `reboot.html` / `404.html` | 1.3 / 1 KB | 重启、错误页 |

后端（`failsafe/*.c` + `modules/`，约 100 KB C 代码）提供的接口：

```
GET  /version  /sysinfo
GET  /env/list            POST /env/set /env/unset /env/restore /env/reset/{single,all}
GET  /backup              （下载 flash/分区）
POST 升级                 （上传固件 → 写 flash → 切 A/B → 重启；upgrade.c）
GET  /mac/info            POST /mac/set
GET  /network/info        POST /network/set /network/reset
GET  /syslog
GET  /webterm/cmdlist     POST /webterm/exec /webterm/upload
GET  /mibib  /cdt  /art  /ptable  /simg      ← 高通专有
```

它依赖的 U-Boot 能力：`net/tcp.c`（TCP 协议栈）、`net/httpd.c`、`net/dhcpd.c`（自带 DHCP 服务器）、
`net/telnetd.c`、`upload_data`（上传到内存）、`boot_from_mem()`、env 读写、LED 状态机、
以及高通的 `smem/partition table`（mibib/cdt/art/simg 那几个页面）。

---

## 2. 直接刷到 SB6120 的 U-Boot 里？——**不可能**

| 依赖 | IPQ 版 uBootKit | SB6120 (U-Boot 1.2.0 / PSPU 1.0.0.4m1) |
|---|---|---|
| TCP 协议栈 | U-Boot 2016 `net/tcp.c` | ❌ 1.2.0 的网络栈只有 **UDP**（tftp/bootp），**没有 TCP** |
| HTTP 服务器 | `net/httpd.c` | ❌ 无 |
| DHCP **服务器** | `net/dhcpd.c` | ❌ 无（只有 DHCP 客户端） |
| telnetd | `net/telnetd.c` | ❌ 无 |
| 分区表/升级引擎 | 高通 SMEM + `upgrade.c` | ❌ TI 用的是自己那套 UBFI/双镜像（我们的 `ubfi_tool.py` 已完全掌握） |
| 空间 | IPQ 的 U-Boot 分区 1–2 MB | **128 KB 分区，当前镜像 109,092 B（0x1AA24），只剩 ~21 KB** |
| LZMA/gzip 解压 | 有 | gzip 有，LZMA 无（我们的前端如果压过就解不了） |
| 代码基线 | U-Boot 2016.01 | U-Boot **1.2.0**（2008 年，TI 深度 fork，`net.c` 是单一主循环模型） |

**估算**：要在 1.2.0 里补一个可用的 TCP + httpd + 上传/写 flash 逻辑，还得塞进 128 KB
（现在只剩 21 KB），基本等于重写 U-Boot 的网络层；工作量 1–2 人月起步，且**每次刷 U-Boot
都是一次变砖风险**（必须靠 SPI 编程器兜底）。**不建议做。**

> 顺带说明：SB6120 的 U-Boot 里倒是有现成的 `httpd` 概念吗？没有。TI 版只加了
> `autoscr`、`imi`、`ubfi` 相关命令和 PSPU 相关的 flash 函数。

---

## 3. 正确做法：**同一套前端，后端搬到 Linux（"Linux 版 failsafe"）**

### 3.1 关键发现：板子自带的 Web 服务器就支持 CGI，而且根目录可指定

工厂启动命令（在 `etc/scripts/docsis.pcd` 里，明文）：

```
/usr/sbin/ti_webserver -plugin libhttp_plugin.so -d /mot/web -c cgi-bin
```

* `-d <dir>`：**文档根目录**
* `-c <pattern>`：**CGI 目录/匹配模式**（`ti_webserver` 里有完整 CGI 实现：
  `GATEWAY_INTERFACE=CGI/1.1`、`SERVER_PORT=%d`、`Authorization:`、CGI 头解析、输入/输出重定向子进程）
* 服务器不认识 `.php`/`lua`，但 **任何可执行文件都能当 CGI**（uClibc 下用官方工具链编一个静态 ELF，
  或者干脆用 `/bin/sh` 脚本）。

于是可以**不动 rootfs**，直接在可写的 `/nvram` 里跑一套自己的站点：

```
/nvram/www/            ← 前端（index.html、app.js、style.css …）
/nvram/www/cgi-bin/    ← CGI 脚本/二进制（busybox sh 脚本即可）
启动： /usr/sbin/ti_webserver -d /nvram/www -c cgi-bin &    （建议换个端口，避开 DOCSIS 应用的 80）
```

> 注意：`/nvram` 分区只有 320 KB，装不下 404 KB 的原始前端。
> 两个选择：**(a)** 精简前端（去掉 Argon 的大块 CSS、只保留你要的页面）→ 100 KB 以内即可；
> **(b)** 把站点打进 rootfs（UBFI 槽位还有 ~730 KB 空间，需要重打包 squashfs，见 `analysis/` 报告）。

### 3.2 接口 → SB6120 上的实现对照表

| uBootKit 接口 | SB6120 上怎么做 | 难度 |
|---|---|---|
| `GET /version` `/sysinfo` | `cat /proc/version /proc/cpuinfo /proc/mtd`、`uname -a`、读 `/etc/versions` | ★ |
| `GET /env/list` | rootfs 里**已经有** `/usr/sbin/printenv`、`/usr/sbin/setenv`（Motorola 的 fw_env 工具，直接读写 U-Boot 环境区 mtd1/mtd2） | ★ |
| `POST /env/set` `/env/unset` `/env/restore` | `setenv KEY VALUE; setenv -f`（同上）；`restore` = 写回出厂 env 备份 | ★★（写 env 有 CRC/双备份风险，需 `saveenv` 语义正确） |
| `GET /backup`（下载整片/分区） | `dd if=/dev/mtd0 …` 逐分区 dump（8 MB 全片 → 32 MB RAM 够；建议 gzip 流式） | ★★ |
| **固件上传 + 刷写 + A/B 切换** | CGI 收 multipart → 存 `/tmp`（tmpfs）→ 校验 uImage CRC（可用 `tools/ubfi_tool.py` 的算法）→ 打开 `/dev/mtd3`(UBFI1) 或 `/dev/mtd4`(UBFI2) 做 `MEMERASE`+写 → `setenv ACTIMAGE 1/2` → `reboot` | ★★★（这是整套的核心价值） |
| `GET /mac/info` `/mac/set` | MAC/序列号在 `/nvram/1/1`（PlatformDb TLV 结构，见 `extracted/nvram/README.md`）：读容易，**写需要还原 TLV 结构**；⚠️ **改 MAC 用于上网属违法，建议只读展示** | ★★★ |
| `GET /network/info` `POST /network/set` | `ifconfig eth0 …`、`udhcpc`、`route` | ★★ |
| `POST /reboot` | `reboot` | ★ |
| `GET /syslog` | `dmesg`、`cat /proc/kmsg`（配合前端轮询） | ★★ |
| `GET /webterm/*` | 网页终端 = CGI + pty 长连接；实现成本高，可用现成的 `utelnetd`（rootfs 里就有）替代 | ★★★★ |
| `/mibib` `/cdt` `/art` `/ptable` `/simg` | 高通专有，**删掉**；`ptable` 改成显示我们的 mtd 分区表 | ★ |

### 3.3 与 SB6120 现有启动机制的对接（很重要）

SB6120 的双镜像机制和 IPQ 的 A/B 是**同类但不同实现**：

```
U-Boot bootcmd：读 ACTIMAGE → autoscr UBFIx 里的脚本 → bootm
                 失败则自动切另一份镜像 + saveenv（自带回滚！）
网页刷机应做的事：
  1) 校验上传镜像（uImage magic/CRC、UBFI 长度表、SquashFS magic 'qshs'）
  2) 写"不是当前运行的那一份"：运行在 UBFI2 → 写 UBFI1(/dev/mtd3)，反之写 /dev/mtd4
  3) setenv ACTIMAGE <新的那份>; reboot
  4) 若新镜像起不来，U-Boot 会自动回退到旧镜像 —— 这就是"网页刷机 + 救砖"的等价物
```

> 因此做这个 Web UI **不需要**碰 U-Boot；它只是把现在串口里手动敲的
> `tftpboot + erase + cp.b + setenv ACTIMAGE + boot` 变成网页按钮。

### 3.4 需要新写的两小块 C 程序（都可以在这台机器上编）

1. **`mtdwrite`**：用 `/dev/mtdN` 的 `MEMGETINFO / MEMERASE` + `write()` 完成"擦+写+校验"，
   比 `dd` 到 `/dev/mtdblock` 可靠（后者不擦除）。~150 行。
2. **`ubfi_verify`**：校验 uImage 头 CRC/数据 CRC + UBFI 长度表（可直接照搬
   `tools/ubfi_tool.py` 的逻辑翻成 C）。~120 行。

（其余全部用 `sh` + busybox 就能实现。）

---

## 4. 工作量与风险

| 阶段 | 内容 | 估计 |
|---|---|---|
| P0 | 串口 shell + 手工验证 `printenv/setenv`、`/dev/mtdN`、`ti_webserver -d` 可行性 | 半天 |
| P1 | 极简版页面：状态 / env / 备份下载 / 上传刷机 / 重启（不含 webterm） | 2–4 天 |
| P2 | 前端替换成你仓库里的 `fsdata`（或精简版），接同一套 CGI | 2–3 天 |
| P3 | 打磨：进度条、日志、失败回滚提示、只读模式 | 2–3 天 |

风险点：
* **写 flash 中断电** → 只影响被写入的那一份镜像，另一份仍可启动；写 U-Boot 区则需编程器（本 UI 不提供写 U-Boot）。
* **32 MB RAM**：上传 3.9 MB 镜像到 tmpfs 没问题，但不要同时缓存整个 8 MB flash + 镜像。
* **rootfs 只读**：所有可写内容放 `/nvram` 或 `/var`（tmpfs），别指望 `-d /usr/www` 能写。
* **DOCSIS 应用占着 80 端口**：自己的实例用 8080，或者干脆把 `docsis.pcd` 里的启动项替换掉（需重打包 rootfs）。

---

## 5. 结论（一句话）

* **U-Boot 内的 Web UI：不可行**（没有 TCP 协议栈，128 KB 只剩 21 KB）。
* **Linux 内的"同款" Web UI：完全可行**，而且板子自带的 `ti_webserver` 就是现成的 CGI 容器，
  站点可以整个放在可写的 `/nvram`；核心功能（状态 / env / 备份 / 上传刷机 / A/B 切换 / 重启）
  与 `uboot-qsdk12.5-build` 的 `failsafe` 一一对应。
* 需要你配合的只有一件事：**把 `uboot-qsdk12.5-build` 设为 public**（或给我 `failsafe/` 目录的打包），
  这样我按你的实际前端字段/接口来写 CGI，而不是按上游猜。
