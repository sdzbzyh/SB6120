# SB6120

Motorola SURFboard **SB6120**（TI **TNETC4830ZDWG** / Puma 5 / TI Avalanche，ARM1176JZ ARMv6 **大端**）
8 MiB SPI flash 编程器备份的完整逆向、可玩性改造可行性研究，以及硬件升级（内存 / Flash / 外设）评估。

## 文档

| 文档 | 内容 |
|---|---|
| **[docs/升级后能做什么.md](docs/升级后能做什么.md)** | 换 16 MB flash / 加内存之后**能多做哪些事**：现在卡在哪（`/nvram` 只剩 44–84 KB）、两种分区方案、要一起改的 5 处工具、以及「空间换不来的能力」 |
| **[docs/接续工作.md](docs/接续工作.md)** | **中断后从这里接**：设备当前状态、串口判据表、待办优先级、常用命令、工单索引、沙箱限制 |
| **[docs/项目现状.md](docs/项目现状.md)** | **过程记录**（§1–§90，按时间追加）：每版做了什么、每个结论的真机证据。头部有 **2026-12-15 现状速览**、主题索引和"已作废的结论"清单 |
| **[analysis/SB6120-研究报告.md](analysis/SB6120-研究报告.md)** | 总报告：平台确认、flash 分区、UBFI 封装、内核、SquashFS 3.1 解包、`/nvram`、可行性与四条实操路线 |
| **[docs/hardware.md](docs/hardware.md)** | **硬件资料汇编**：BOM、串口/SPI flash 引脚与测试点、JTAG、地址空间、**内存升级（→64/128 MB）**、**Flash 升级（→16/32 MB，含 U-Boot 支持的型号表）**、外设能力边界、官方/社区资料索引 |
| **[docs/webui-port.md](docs/webui-port.md)** | 把 `uboot-qsdk12.5-build`（uBootKit）的 Web 救援界面搬到本机的可行性：U-Boot 内不可行、Linux 侧用 `ti_webserver` + CGI 完全可行，含接口对照表与工作量 |
| **[docs/固件说明-编程器版.md](docs/固件说明-编程器版.md)** | **可烧录的 8 MB 编程器固件**（**已真机启动验证**：rootfs 挂载成功、`websrv` 起来）：改了什么、怎么烧（flashrom/USBJTAG NT）、`bootcmd` 里的 TFTP 恢复钩子、失败回滚、如何自己重建 |
| **[docs/uboot-烧录步骤.md](docs/uboot-烧录步骤.md)** | **不用拆焊、不用串口输入**：U-Boot 没有中断点（反汇编证据），改用镜像里 `bootcmd` 的 TFTP 钩子（上电先试 `recovery.scr` → `run update1` 写槽 1，2.4 节是实战流程）；没钩子时用 SOIC-16 测试夹在线写 |
| **[device/README.md](device/README.md)** | Linux 侧 Web 控制台 + `sbflash`（校验/写入/备份/环境变量/网页 API）；第六节 = r2 修的"原厂 server 抢 80 端口"，第七节 = r3 的三个真机教训（`index.htm`、TI logger 写 `/dev/console`、这个 rootfs 没有 `sed/awk/tail`）；另带 `/cgi-bin/diag`、`/cgi-bin/sh`、`/cgi-bin/eth` 三个远程入口；§8 = 网页单个文件 32 KB 硬上限（r20 整页卡死的根因），§9 = 网口自动侦测（对端是 DHCP 服务器就当客户端，否则当服务器），§10 = CLI 中文菜单树（31 菜单 / 598 条，100% 译完） |
| **[docs/使用指南.md](docs/使用指南.md)** | 端到端操作手册：备份 → 解包 → 改 rootfs → 重打包 → 刷入 → 回滚 → 装 Web 控制台 |
| **[docs/tools.md](docs/tools.md)** | 工具用法、私有 squashfs 格式细节、往返验证结果 |
| **[tools/build-mksquashfs.sh](tools/build-mksquashfs.sh)** | 编译内核同款 squashfs 3.3 + sqlzma LZMA 参考实现（出正式镜像用） |
| **[tools/build_rootfs_sqfs.py](tools/build_rootfs_sqfs.py)** | 用参考实现打大端 rootfs（还原设备节点、钉死时间戳，可逐字节复现） |
| **[docs/vendor-src/uboot-pspu-1.2.0/](docs/vendor-src/uboot-pspu-1.2.0/README.md)** | TI PSP U-Boot 1.2.0 的 `board/tnetc550` + `cpu/arm1176/puma5` + 板级配置（重建 U-Boot 的依据） |
| **[tools/emu_sbflash.py](tools/emu_sbflash.py)** | 用 Unicorn 在 PC 上跑 ARM 大端二进制（无硬件也能测 `sbflash`） |
| **[docs/kernel.md](docs/kernel.md)** | 内核能不能换：为什么"只能用原厂内核"是过强的说法、TG862 提供的 Puma5 BSP、换内核的收益与代价 |
| [analysis/bootscript.txt](analysis/bootscript.txt) | UBFI 里那份 7208 字节 U-Boot 启动脚本原文 |
| [analysis/真机启动日志-1.0.6.15.txt](analysis/真机启动日志-1.0.6.15.txt) | 烧写新镜像后第一次上电的完整串口日志（含 `Link TIMEOUT.` → 挂 rootfs → `websrv: started`） |
| [analysis/rootfs-1.0.6.14-filelist.txt](analysis/rootfs-1.0.6.14-filelist.txt) | 根文件系统完整清单 |
| [analysis/rootfs-diff-1.0.6.12-vs-1.0.6.14.txt](analysis/rootfs-diff-1.0.6.12-vs-1.0.6.14.txt) | 两份固件逐文件差异（25 个文件，全是 DOCSIS 栈/CLI/SNMP） |

## 工具

```bash
# UBFI（TI 固件容器）拆包 / 打包 / 内核解压
python3 tools/ubfi_tool.py info    SB6120.bin 0x40000 0x3f0000
python3 tools/ubfi_tool.py unpack  SB6120.bin 0x3f0000 out/     # script.txt + zImage + rootfs.sqfs
python3 tools/ubfi_tool.py pack    out/script.txt out/zImage out/rootfs.sqfs puma5_ubfi [时间戳]
python3 tools/ubfi_tool.py kerneldec out/zImage vmlinux.bin     # 裸 LZMA，lc3/lp0/pb2

# SquashFS 3.1 大端 + 每块 LZMA + 私有 magic 'qshs'
python3 tools/sqfs3_extract.py out/rootfs.sqfs 0 $(stat -c%s out/rootfs.sqfs) rootfs/
python3 tools/sqfs3_pack.py    rootfs/ rootfs-new.sqfs --mkfs-time 1394099822   # 仅分析用

# 出正式镜像要用的打包器：内核同款 squashfs 3.3 + sqlzma LZMA（大端）
./tools/build-mksquashfs.sh                          # 编译参考实现（一次性）
python3 tools/build_rootfs_sqfs.py rootfs/ rootfs.sqfs   # 还原设备节点 + -be 打包 + 钉死 mkfs_time

# 环境变量（两份一起改，CRC 重算）
python3 tools/env_tool.py list SB6120.bin
python3 tools/env_tool.py set  SB6120.bin ACTIMAGE 1 -o out.bin

# bootcmd 里的 TFTP 恢复钩子（不改 U-Boot 代码，原值存进 bootcmd_normal）+ 恢复脚本镜像
python3 tools/patch_bootcmd_hook.py firmware/sb6120-web-1.0.6.15.bin
python3 tools/mk_script_image.py firmware/recovery.txt firmware/recovery.scr --text

# 合成一整片可烧录镜像（squashfs → UBFI → 拼进 dump → 改 env → 14 项自检）
python3 tools/make_image.py --base SB6120.bin --rootfs-sqfs rootfs.sqfs \
        --script extracted/ubfi1/script.txt --zImage extracted/ubfi1/zImage \
        --slot 1 --actimage 1 --env bootdelay=5 --out firmware/sb6120-web-1.0.6.15.bin
```

`ubfi_tool.py pack` 的产出与原厂镜像**逐字节一致**（uImage header/data CRC 都正确重算，`bootm` 会校验）。

`sqfs3_pack.py` 的经验教训：它能做到 **pack → extract 往返一致**（280 文件 / 80 符号链接 /
2 设备节点，内容全同，402 inode），但这只说明它和 `sqfs3_extract.py` 互相一致——**内核并不认账**
（`sb6120-web-1.0.6.14.bin` 真机 panic：`No filesystem could mount root`）。所以正式镜像改用
内核同款参考实现 `tools/build_rootfs_sqfs.py`，细节见 `docs/固件说明-编程器版.md` 第 0 节。

## 已入库的提取产物（全部由 `SB6120.bin` 生成，可复现）

```
extracted/
├── ubfi1/                    UBFI1 @0x40000 = 1.0.6.14：script.txt / zImage / rootfs.sqfs
├── ubfi2/                    UBFI2 @0x3F0000 = 1.0.6.12（当前启动镜像）
├── rootfs-1.0.6.14/          解开的根文件系统（402 条目，含 /etc/config 完整 kernel+buildroot 配置）
├── rootfs-1.0.6.12/
├── vmlinux-1.0.6.14.bin      解压后的内核（2,157,554 B）
├── vmlinux-1.0.6.12.bin
├── uboot-0x000000.bin        U-Boot 分区（镜像 109,092 B，其余 0xFF）
├── uboot-strings.txt         U-Boot 全部字符串（含出厂默认 env、flash 型号表）
├── env1.txt / env2.txt       U-Boot 环境变量（两份冗余）
├── nvram-0x7b0000.jffs2      /nvram 分区原始镜像
└── nvram/                    JFFS2 解包内容（prodset、校准数据、事件日志；**证书/私钥不纳入**，见其 README）
```

厂商 GPL 源码副本（分析依据）在 `docs/vendor-src/`——其中 **`docs/vendor-src/linux-puma5/` 是 Puma5 内核 BSP**
（`mach-avalanche` + 5 个 `avalanche/puma5` defconfig，来自 ARRIS TG862 的 GPL 发布）；参考用 Web UI 源码在 `docs/webui-ubootkit/`。

## 一句话结论

能刷自己的固件（U-Boot + TFTP/网页双镜像回滚，工具已就绪）、能解包并**重打包** rootfs、
能换内存到 64/128 MB（U-Boot 自适应）、能换 16 MB flash（限 U-Boot 识别表内的型号）、能加 I²C/第二串口外设；
原厂 2.6.18 内核不支持 USB 主机 / netfilter / initramfs —— 这些要靠自编内核，
而 Puma5 的 BSP（`arch/arm/mach-avalanche` + `puma5` defconfig + 工具链）在 ARRIS TG862 的 GPL 发布里是公开的，
所以"能编、要移植"，不是"不可能"（详见 `docs/kernel.md`）。
**不能**刷 OpenWrt（没有 Avalanche 目标），也不能靠换内核恢复 DOCSIS 猫功能。

> 说明：本项目只做分析与工具，**不包含**用于盗用有线电视网络服务（改 MAC/证书/配置）的任何内容。
> `/nvram` 中含设备 DOCSIS 证书与私钥，未纳入仓库，请勿公开。
