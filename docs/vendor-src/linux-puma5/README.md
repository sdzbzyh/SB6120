# Puma5 / Avalanche 内核 BSP（来自 ARRIS TG862 的 GPL 发布）

本目录是 **TI Puma5（Avalanche）板级支持**的内核侧源码副本，用于回答"SB6120 能不能自编内核"。

## 来源

| 项目 | 值 |
|---|---|
| 仓库 | `https://github.com/Fran2789/TG862_9.1.93D`（ARRIS/CommScope TG862 DOCSIS 3.0 网关，同为 Puma5） |
| commit | `98924bbd815da958fda7a531b755e3238f5ed4d2`（2025-05-02） |
| 原始路径 | `sourcecode/ti_linux/linux-2.6.39.3/src/arch/arm/{mach-avalanche,configs/avalanche/puma5}` |
| 许可 | GPL-2.0（文件头保留 TI/ARRIS 版权声明） |

只取了与本机相关的两个目录（约 1.5 MB / 95 个文件），**没有**把 2.8 万个文件的内核整棵树拖进来。
需要完整树时：

```bash
git clone --filter=blob:none --sparse --depth 1 https://github.com/Fran2789/TG862_9.1.93D /tmp/tg
cd /tmp/tg
git sparse-checkout set sourcecode/ti_linux/linux-2.6.39.3/src
```

## 内容

```
arch/arm/mach-avalanche/
├── Kconfig  Makefile  Makefile.boot  clock.c  clock.h  arris_symbols.c
├── include/                 mach-avalanche 头文件（memory.h、uncompress.h、hardware.h、pal*.h …）
├── ti_puma5/                ← Puma5 板级/SoC 支持（我们这颗 SoC）
│   ├── puma5_board_setup.c  puma5_board_led.c   puma5_core.c  puma5_cppi.c
│   ├── puma5_spi.c          puma5_intd.c        puma5_pp.c    puma5_clk_cntl.c
│   └── pal_sys{GpioCtrl,Hw,PowerCtrl,Psc,PscResetCtrl,ResetCtrl,WakeupCtrl}.c
├── ti_generic/
└── puma6/
arch/arm/configs/avalanche/puma5/
├── defconfig-puma5-puma5evm-BE-psp-uboot-squashfs           (828 行)
├── defconfig-puma5-puma5evm-BE-psp-uboot-usbhost-squashfs   ★ 带 USB 主机 + U 盘
├── defconfig-puma5-volcano-BE-psp-uboot-squashfs
├── defconfig-puma5-volcano-BE-psp-adam2-squashfs
└── defconfig-puma5-volcano-BE-psp-adam2-nfs
```

## 关键事实（已核对）

**`puma5evm-BE-psp-uboot-squashfs`（最贴近 SB6120 的配置）**

```
CONFIG_ARCH_AVALANCHE=y          CONFIG_MACH_PUMA5=y        CONFIG_MACH_PUMA5EVM=y
CONFIG_CPU_BIG_ENDIAN=y          ← 大端，和 SB6120 的 ARM1176JZ BE 一致
CONFIG_MTD_SFL=y                 ← SPI serial flash（SB6120 的 S25FL064A 走这个驱动）
CONFIG_SQUASHFS=y  CONFIG_SQUASHFS_EMBEDDED=y  CONFIG_SQUASHFS_MAX_BLOCK_SIZE=1048576
                                 ← 就是"每块带 13 字节 LZMA 头"的私有 squashfs
CONFIG_SERIAL_8250=y CONFIG_SERIAL_8250_NR_UARTS=2   ← 和本机两个 UART 对应
CONFIG_USB_MUSB_HDRC=y 但 # CONFIG_USB is not set    ← 只有 gadget（g_ether）
```

**`...-usbhost-squashfs` 与它的差异（这才是重点）**

```
+ CONFIG_USB=y                 + CONFIG_USB_MUSB_HOST=y      + CONFIG_USB_MUSB_HDRC_HCD=y
+ CONFIG_USB_STORAGE=y         + CONFIG_SCSI=y               + CONFIG_BLK_DEV_SD=y
+ CONFIG_FAT_FS=y CONFIG_VFAT_FS=y CONFIG_NLS_CODEPAGE_437=y  ← U 盘直接能挂
+ CONFIG_ARM_AVALANCHE_PPD=y   + CONFIG_ARM_AVALANCHE_VLYNQ=y ← Puma5 的 PPD/VLYNQ 总线
- CONFIG_USB_GADGET_* / CONFIG_USB_ETH（gadget 网络被换掉）
```

也就是说：**"USB 主机 + U 盘/SCSI 存储"这套配置是现成的**，不用自己从零加选项。
而且 `ti_puma5/puma5_board_setup.c` 里有 `CONFIG_PUMA5_USBPHY_BYPASS_POR`（USB PHY 上电旁路），
说明 Puma5 的 USB PHY 在板级代码里是**被认真支持过的**。剩下的问题只是：
SB6120 的 PCB 上有没有把 USB 的 D+/D-、VBUS 引出来（本机没有 USB 口，需要实测引脚）。

## 编译（在 TG862 完整树里）

```bash
# 工具链：Intel-Puma-Toolchain_03（buildroot 2013.08.1, gcc 4.7.3, uClibc 0.9.33.2, armeb）
cd sourcecode/ti_linux/linux-2.6.39.3/src
make ARCH=arm CROSS_COMPILE=armeb-linux-uclibc- \
     avalanche/puma5/defconfig-puma5-puma5evm-BE-psp-uboot-squashfs   # 或直接 cp 到 .config
make ARCH=arm CROSS_COMPILE=armeb-linux-uclibc- uImage
```

产物是标准 ARM **zImage**（`arch/arm/boot/zImage`），SB6120 的 UBFI 里放的就是 zImage
（magic `0x016f2818` 在偏移 0x24，已在本机镜像里验证过）。

## 从 EVM 到 SB6120 需要改什么

| 差异 | 位置 | 要做什么 |
|---|---|---|
| flash 型号 | `drivers/mtd/devices/sflash/`（`sfl` 驱动）的 ID 表 | 确认含 Spansion **S25FL064A**（8 MB）；不在就加一行 |
| 以太网 PHY | 板文件里的 PHY 地址/初始化 | SB6120 是 **LSI ET1011C2-C** 单口（EVM 是 Marvell 88E1119 + 交换机），要改 PHY addr 与复位 GPIO |
| LED / GPIO | `puma5_board_led.c` | 按 SB6120 的 4 个 LED 改 GPIO 号 |
| 交换机 / MoCA / 语音 | `ti_puma5/` 板初始化 | EVM 有、SB6120 没有，要关掉，避免探测卡死 |
| 启动参数 | U-Boot → `boot_params` / `ATAG` | 布局必须与 PSPU-Boot 1.0.0.4m1 一致（RAM 大小、命令行） |
| 体积 | `.config` | 现内核槽 815,336 B；2.6.39 会更大 → 用 `tools/ubfi_tool.py` 重新分配槽内空间（总 ≤ 3,866,624 B） |

结论：**源码、配置、工具链方案都在，缺的是板级 bring-up（需要串口日志反复试）**。
