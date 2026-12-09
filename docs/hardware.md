# SB6120 / TNETC4830 (Puma 5) 硬件资料汇编

> 本文把三类信息放在一起：**(A)** 本机备份能直接证明的（有仓库内文件为证）；
> **(B)** 公开社区资料（附来源链接，标注「社区」）；**(C)** 从官方 GPL 源码里读出来的
> （源码副本在 `docs/vendor-src/`，标注「源码」）。凡是我推断的都写「推测」。
>
> 硬件改造（换内存/换 flash/加外设）在第 4、5、6 章。

---

## 1. 整机与主要器件

| 项目 | 值 | 来源 |
|---|---|---|
| 型号 | Motorola SURFboard **SB6120**（内部代号 **SB_KOMODO**），DOCSIS 3.0 电缆调制解调器，4×4 | 本机 `/etc/config` `CONFIG_VENDOR_MODEL="SB_KOMODO"`；TI 产品手册 |
| 主板丝印 | `120N6423-02R 5-2`，P/N **541663-004 REV:1**，`MADE IN TAIWAN`，date code 0935 | 社区（TechInfoDepot/wikidevi 拆机照） |
| SoC | **TI TNETC4830ZDWG** = **Puma 5**（TI 内部代号 **Avalanche**），ARM1176JZ-S，**ARMv6TEJ**，**大端**，**400 MHz**，单核 | 本机内核 `CONFIG_ARCH_AVALANCHE/CPU_V6/CPU_BIG_ENDIAN/CPU_FREQUENCY_AVALANCHE=400`；芯片丝印 `P5M TNETC4830ZDWG`（社区） |
| DOCSIS 能力 | 4 下行 × 4 上行；TI 手册称可扩展到 **4×8**（TNETC4840 才是原生 8 下行） | TI 产品手册 SPAT181 |
| 内存 | **32 MB DDR2**，**Micron MT47H16M16BG-37E**（256 Mb ×16，84-ball FBGA），**1 个 bank** | 社区（TechInfoDepot）；`CONFIG_NR_DRAM_BANKS=1`（源码） |
| SPI Flash | **8 MB**，SB6120 用 **Spansion FL064AIF**（S25FL064A 家族，64 KB 扇区）；SB6121 用 Macronix MX25L6445E | 社区；`sf_info[]` 表（源码） |
| 以太网 | SoC 内 CPMAC/CPPI41 + 单口 GbE PHY：SB6120 用 **LSI ET1011C2-C**，SB6121 用 Marvell 88E1119R | 社区；`eth_cppi41.c` / `cpemacphy.c`（源码） |
| 调谐器/放大 | **Microtune MT2170**（+ SB6120 的 ANADIGICS **ARA2017** 可编程增益放大；SB6121 为 MT1570） | 社区 |
| 串口 | 2×UART（16550 兼容），**控制台在 UART1，基址 `0x08610F00`**（UART0 = `0x08610E00`） | 源码 `tnetc550.h` `CONFIG_CONS_INDEX=1`、`CFG_NS16550_COM1=AVALANCHE_UART1_REGS_BASE` |
| 电源 | 12 V / 0.75 A 圆孔 | 社区 |
| 扩展接口 | 官方无（无 USB 口、无卡槽、无 PCIe/SATA/MMC — 内核里这些全未编） | 本机 `etc/config` |

### 1.1 板上其它有意思的东西（源码里挖出来的）

* **ASCII 显示**：`ASCII_DISP_BASE`（EMIF 异步 CS3 bank），工厂用一个字符显示屏打调试码。
* **电源 LED = GPIO0**；另有 downstream/upstream/online/link LED 由应用态驱动
  （U-Boot 里 `board_gateway_init()` 会配置一批 GPIO，TG862 那套是 4 个 RJ45 link LED + WIFI LED）。
* **看门狗**：`set_watchdog_disable_reg()`，内核里 `CONFIG_WATCHDOG_NOWAYOUT=y`（一旦打开就关不掉）。
* **两个外部 PHY 复位 GPIO**（按 `boardtype` 环境变量选）：tnetc550/950/958/552 各不同，默认 GPIO14。
* **双 flash 支持**：U-Boot 支持"两个 SPI flash 器件"（另一颗挂在别的 CS 上），
  changelog 12/9/09 明确写了"two flash parts"时 UBFI2 基址要多偏 3 个 64 KB 扇区。
  → 理论上可以**再加一颗 SPI flash 扩容**（前提是 SoC 的第二路 CS 有引出到焊盘，需实测）。

---

## 2. 引脚 / 测试点（社区实测，唯一公开来源）

### 2.1 串口（UART）—— 改造的第一道门

* 位置：PCB **背面**靠近串口焊盘处，4 个焊盘（丝印无标注，社区照片标注为
  `1=RX 2=TX 3=GND 4=GND`，另说 `RX TX GND GND`；用万用表对地确认再接线）。
* **新批次板子缺 R271、R272 两颗 0 Ω 电阻**（串在 TX/RX 上），必须用焊锡/0 Ω 短接，否则完全没有波形。
  老批次板子已焊好，直接可用。
* 电平：**3.3 V TTL**（社区按 USB-TTL 直连成功；若用 1.8 V 逻辑的适配器请加电平转换）。
* 参数：**115200 8N1，无流控**（工厂 env 里 `baudrate=115200`）。
  注意 U-Boot 源码默认 `CONFIG_BAUDRATE=115200`，但二进制里还留着 `baudrate=38400` 的默认串，
  若 115200 全是乱码，换 38400 再试。
* 功能：`tts/0::askfirst:-/bin/sh`（root、**无密码**）+ U-Boot `bootdelay=3`。

### 2.2 SPI Flash 引脚 / ISP 点（用编程器或 USBJTAG NT 时的关键）

板上 flash 是 **16 脚 SO 封装**（S25FL064A 系列；SOP16 间距 1.27 mm）。社区给出的对应关系：

| USBJTAG NT 14 针 | u-Link NT 排针 | **Flash 引脚** | 信号 |
|---|---|---|---|
| Pin 1 (TRST) | Pin 1 (3.3 V) | 背面 **R362** 焊盘（ISP 点） | 让 SoC 放弃总线（拉低/接 TRST） |
| Pin 3 (TDI) | Pin 10 (IO0) | **Pin 15** | SI / IO0 |
| Pin 5 (TDO) | Pin 8 (IO1) | **Pin 8** | SO / IO1 |
| Pin 9 (TCK) | Pin 6 (IO2) | **Pin 16** | SCLK |
| Pin 11 (RESET) | Pin 4 (IO3) | **Pin 7** | /CS |
| Pin 2 (GND) | Pin 2 (GND) | **Pin 10** | GND |

配套 XML：`TSB6120.xml`；命令：

```
flshdct 0                 # 已实测识别为 25FL064A
getram 0 800000           # 整片 8 MB 读进内存（务必先备份）
save 0 800000
erase 0 800000
ldram 0
sprogram 0 800000
cmpram 0 800000
```

* 也可以用 **SOIC-16 测试夹 + CH341A/flashrom**（不拆焊），但必须同样处理 ISP 点，
  否则 SoC 抢总线导致读不出/读错。
* 更省事的路线：**只焊串口**，用 U-Boot + TFTP 刷机；编程器只在"变砖"时用。

### 2.3 JTAG

* 板上**没有**引出标准 JTAG 排针；社区试过 JTAG 后转向 SPI ISP。
* SoC 本身是 ARM1176JZ，带 EJTAG/ETM 逻辑，但引脚定义未公开：
  Intel 社区答复 Puma4 用 EST VisionProbe、**Puma5 主要用 Lauterbach Trace32**（另有回答者称
  J-Link 可用），都需要 NDA 文档（[Intel 社区帖](https://community.intel.com/t5/Software-Archive/JTAG-Debugging-of-TNETC4830/m-p/956874)）。
* 结论：**不要指望 JTAG**；这台机器的"救命绳"是 SPI 编程器 + 串口。

---

## 3. 内存与地址空间

| 区域 | 地址 | 说明 |
|---|---|---|
| DRAM | `0x80000000` 起，32 MB | U-Boot 载入地址 `0x80000100`（TFTP）、`LOADADDR=0x483f0ecc` 是**flash 映射**地址 |
| Flash（内存映射） | `0x48000000` 起 8 MB | U-Boot/PSPU 把 SPI flash 映射到 `0x48000000`，所以 `cp.b ${fileaddr} 0x48040000` 是"写 flash 映射区" |
| EMIF 控制 | `0x20000000`（PUT 映射）/`0x08613000`（旧） | `SDRAM_EMIF_CTL_BASE` |
| UART0/1 | `0x08610E00` / `0x08610F00` | 16550，寄存器步长 4 |
| EMIF 异步 CS3/4/5 | — | ASCII 显示、EEPROM、PHY 控制 |

---

## 4. 内存升级（32 MB → 64/128 MB）：**可行，且很可能不用改 U-Boot**

这是本次最有价值的发现。TI/ARRIS 的 U-Boot 里 `board/tnetc550/init_emif.S`（完整源码已收进
`docs/vendor-src/uboot-tnetc550/init_emif.S`）包含：

1. `GetSdramSize`：靠地址回卷（wrap）测试**运行时探测**列数/内部 bank 数/外部 bank 数 → 得出容量；
2. **按容量自动选时序**：

```c
  CMP   r0, #0x02000000      /* 32MB  -> 256Mb 器件时序 */
  LDR   r6, =CFG_SDRAM_256M_TIMING1   /* 0x1C9242C9 */
  ...
  CMP   r0, #0x04000000      /* 64MB  -> 512Mb 器件时序 */
  LDR   r6, =CFG_SDRAM_512M_TIMING1   /* 0x28923A89 */
  ...
  /* 其它 -> 1Gb 器件时序（最慢、最保守） */
  LDR   r6, =CFG_SDRAM_1G_TIMING1     /* 0x32923A89 */
```

3. `#define EMIF_SDRAM_MAXSZ (128*1024*1024)` —— EMIF 上限 **128 MB**；
4. `(C) ARRIS workaround for improper DDR size detection`：探测失败时默认按 **64 MB** 处理
   （changelog：现场确实同时存在 32 MB 和 64 MB 的机器，后期还有 128 MB 的网关机型）。

**结论**：把 256 Mb ×16（32 MB）的 DDR2 换成 **512 Mb ×16（64 MB）** 或 **1 Gb ×16（128 MB）**
的 x16 DDR2（84-ball FBGA 同族，如 Micron MT47H32M16 / MT47H64M16、南亚/华邦同规格），
U-Boot 的现有二进制**会自己认出容量并套用对应时序**，不需要重编 bootloader。
（注意：不能换成 x8 器件——那是另一种 ballout/位宽；必须 x16、DDR2、≥400 MHz 速度等级。）

**必须自己验证的风险点**（PCB 层面，无法从备份判断）：
* 大容量器件多用到的 **A13/A14 地址线**在板上是否真接到 SoC（很多"低配版"只布到 A12）——
  用万用表/放大镜量通断即可确认；
* 器件 `VREF`/`ODT` 引脚接法是否一致（x16 DDR2 84-ball 通常一致）；
* 换完先用串口看 U-Boot 打印的 `DRAM:  xx MB`；若打印 64 MB 即成功；
* 内核侧无需改动：内存大小从 U-Boot 的 boot params 传给内核。

> 做不到的：改 DRAM 位宽（16→32 bit）、加第二个 rank —— 那要改 EMIF 配置甚至 PCB。

---

## 5. Flash 升级（8 MB → 16 MB / 32 MB）：**可行，但要换"U-Boot 认识的型号"**

`board/tnetc550/flash.c` 的 `sf_info[]` 表（源码见 `docs/vendor-src/uboot-tnetc550/flash.c`）列出了
**这个 U-Boot 二进制认识的全部 flash 型号**（JEDEC ID 必须完全命中，否则启动时报
`Unknown Serial Flash` 直接不干活）：

| 型号 | 厂商 ID | 容量 | 扇区 | 备注 |
|---|---|---|---|---|
| S25FL004A/008A/016A/032A/064A | 01 02 xx | 0.5–8 MB | 64 KB | **本机就是 064A（dens 0x16）** |
| **S25FL128P** | 01 20 18 (ext 03 00) | **16 MB** | 256 KB×64 | 与 064A 同族，**首选** |
| S25FL128P | 01 20 18 (ext 03 01) | 16 MB | 64 KB×256 | 4 K/64 K 变体 |
| S25FL256S | 01 02 19 | 32 MB | 64 KB | **需要 `CONFIG_EXTENDED_FLASH`**（现成二进制里没开） |
| M25P128 | 20 20 18 | 16 MB | 256 KB | Numonyx |
| M25P64 | 20 20 17 | 8 MB | 64 KB | |
| N25Q128 | 20 BA 18 (ext 10 01) | 16 MB | 64 KB | |
| N25Q256 | 20 BA 19 | 32 MB | 64 KB | 需 `CONFIG_EXTENDED_FLASH` |
| MX25L6405D | C2 20 17 | 8 MB | **4 KB**×2048 | SB6121 用的就是 Macronix |
| **MX25L12805D** | C2 20 18 | **16 MB** | 4 KB×4096 | 现代 MX25L12833F/35F 同 ID，可能被识别成它 |
| **W25Q128BV** | EF 40 18 | **16 MB** | 4 KB×4096 | 支持 80 MHz |
| W25Q64BV / SST25VF064C | EF 40 17 / BF 25 4B | 8 MB | 4 KB | |

要点：

* **不能随便买"任意 16 MB SOP16"**。例如 **S25FL127S**（很多路由器用的 16 MB）在这张表里**没有**，
  换上去会认不出；要么选表里有的（S25FL128P / MX25L12805D / W25Q128BV / N25Q128 / M25P128），
  要么自己重编 U-Boot 加一行表项（U-Boot 源码是公开的，见第 7 章）。
* 换芯片后**分区偏移必须调整**：现在 `mtdparts` / `UBFIADDR1/2` / `bootargs` 全是按 8 MB 写死的
  （`0x40000`、`0x3F0000`、`0x7B0000`）。16 MB 时有两种用法：
  1. **保守**：保持 0–8 MB 布局不变，把新增的 8 MB 当作第 3 个"用户区"（不碰启动流程）；
  2. **激进**：重写 env（`mtdparts`、`UBFIADDR1/2`、`bootargs`），给 UBFI 槽位各 6–7 MB，
     UBFI 镜像可以做到 ~6 MB（现在只有 3.9 MB），能塞下更大的 rootfs。
  无论哪种，都要先确认 `CFG_FLASH_SECT_RESRV`/`CFG_UBOOT_SECT_SIZE` 那套"按 flash 型号算分区"的
  逻辑（flash.c 里 `DETECTED_SFL_DEVICES`、`FLASHMFG` 环境变量）与新芯片扇区大小兼容。
* **4 KB 扇区器件（MX/W25Q）** 在这套代码里有专门的 4 K 命令表和 `SECT_PER_BLOCK(16)`，
  擦除/保护逻辑与 64 K 器件不同，换型号后**务必先在串口试 `flinfo`、`erase`、`cp.b` 各一次**。
* 还有一条**不动主板的路**：U-Boot 支持双 flash 器件，如果 SoC 的第二路 SPI CS 有引出，
  可以再焊一颗同型号 flash 作为"数据/备份盘"（需实测 CS 是否连通）。
* `CONFIG_ENABLE_SPI_CLOCK_BOOST`（80 MHz，W25Q128BV 支持）在当前二进制里是**关闭**的。

---

## 6. 加外设：能做到什么程度

先给结论表（全部基于本机 `etc/config` 的实际内核配置，**内核不可重编**）：

| 想要的 | 结论 | 依据 |
|---|---|---|
| USB 主机（U 盘、USB 网卡、USB 转串口） | ⚠️ 原厂内核**不行**，自编内核**可行** | 现用内核 `# CONFIG_USB is not set`，只有 gadget（`g_ether`）。SoC 的 MUSB 控制器支持 OTG，TG862 的 BSP 里就有现成配置 `defconfig-puma5-puma5evm-BE-psp-uboot-usbhost-squashfs`（`CONFIG_USB=y` + `USB_MUSB_HOST` + `USB_STORAGE` + `SCSI/blk_dev_sd` + `VFAT_FS`）。障碍只有硬件：本机无 USB 口，需把 D+/D- 与 VBUS 引出来（实测 SoC 对应引脚）。见 `docs/kernel.md` 与 `docs/vendor-src/linux-puma5/` |
| SATA / MMC / SD / PCIe 设备 | ❌ | `# CONFIG_SCSI / MMC / ATA ... is not set`，硬件也没有 |
| **I²C 从设备**（温度、EEPROM、RTC、OLED） | ✅ **可以** | `CONFIG_I2C=y`、`I2C_CHARDEV=y`、`I2C_AVALANCHE_CLOCK=400000`；用户态走 `/dev/i2c-N` + ioctl（自己用工具链编个 i2c-tools） |
| **第二路串口**（RS232/RS485 转接） | ✅ **很可能** | `CONFIG_AVALANCHE_NUM_SER_PORTS=2`，控制台占 UART1，**UART0 (`0x08610E00`) 可能空闲**，需在板上找焊盘 |
| GPIO（继电器、传感器、按钮） | ⚠️ 有限 | `CONFIG_AVALANCHE_GENERIC_GPIO=y`（TI 自家 generic gpio，非 sysfs）；`# CONFIG_NEW_LEDS is not set`，没有 sysfs GPIO；要用 TI 的 ioctl 接口（`/dev/avalanche_gpio` 之类，需实测设备节点） |
| SPI 外设（ADC、无线） | ⚠️ 很难 | `CONFIG_SPI_TI_CODEC=y` 是给调谐器用的，`# CONFIG_SPI_SPIDEV is not set`，用户态无通用 SPI |
| 板载 LED 直接控制 | ⚠️ | `CONFIG_ARM_AVALANCHE_COLORED_LED=y`，但无 sysfs LED 类；只能借用应用态现有接口或 GPIO |
| 千兆网口 | 只有 1 个 | 无 switch 芯片（TG862 那种网关机型才有） |

**所以"加外设"的现实最优解是**：**I²C + 第二串口 + GPIO（若有可用 ioctl 接口）**，
外接 OLED/温湿度/RTC/继电器都行。
存储类扩展（U 盘/SD/SATA）在**原厂内核**下无解；自编内核时可打开 USB host（前提是引出 USB 引脚），
但 SATA/PCIe/MMC 是**芯片本身没有**，任何内核都变不出来。

---

## 7. 官方/社区源码与资料

### 7.1 官方开源（GPL 强制开源部分）

| 内容 | 位置 |
|---|---|
| 应用层开源包（含 **squashfs-3.3**、uClibc 0.9.29、udev、`fw_env`、DHCPv6、hal 驱动、**puma5 工具链**） | SourceForge `sb6120.arris` → `SB_KOMODO-1.0.6.x-SCMxx.tar.bz2` |
| **U-Boot 1.2.0** 三个版本 | 同站 `U-Boot/`：`1.0.7.13m2`（SB6120 现用）、`1.0.12.18m2/m3`（SB6121/6141，25 MHz 时钟 / 支持 S25FL064P） |
| 编译方式 | `make CROSS_COMPILE=armeb-linux-uclibceabi- tnetc550_config`（SB6121/6141 加 `CONFIG_MOTO_PSPUBOOT_25_MHZ_CLK_ENABLE=1`） |
| 工具链 | `armeb-linux-uclibceabi-gcc 4.2.0 TI-Puma5`（buildroot 2009.02 + gcc 4.2.0，`--with-arch=armv6z --with-tune=arm1176jz-s --with-float=soft --with-abi=aapcs-linux`） |
| **本仓库可以直接读的同源源码副本** | `docs/vendor-src/uboot-tnetc550/`（来自 GitHub 上 ARRIS **TG862** 的完整源码发布 `Fran2789/TG862_9.1.93D` 的 `ti_psp_uboot`，与 SB6120 同一套 `tnetc550` 目标） |

> 为什么用 TG862 的源码？因为 Motorola/ARRIS 的 `tnetc550` U-Boot 是**同一棵代码树**，
> SB6120 只是其中一个 boardtype；而 SourceForge 的 tarball 需要浏览器/镜像才能下载，
> TG862 的源码在 GitHub 上可直接读（GPL-2.0，已注明出处）。

### 7.2 社区资料

| 主题 | 链接 / 要点 |
|---|---|
| 芯片/器件清单、拆机照 | <https://en.techinfodepot.shoutwiki.com/wiki/Motorola_SURFboard_SB6120>、<https://techinfodepot.shoutwiki.com/wiki/Motorola_SURFboard_SB6121>（同 SoC 的 SB6121 也有完整 BOM） |
| SPI 引脚 / ISP 点 / 编程命令 | <https://www.usbjtag.com/jtagnt/sb6120.php>（含正反面照片、R362、引脚表、`TSB6120.xml`） |
| 串口 R271/R272 短接、115200、TFTP 刷机步骤 | forocable/foroalejandria 帖（USBJTAG NT 刷 SB6120）；usbjtag 论坛帖同样提到"新版缺 R271/R272" |
| 黑猫 USB JTAG 视频（前 5 秒给引脚） | <https://www.youtube.com/watch?v=vDa9HKYVG6U> |
| Bootloader 升级/救砖的现实情况 | <https://docsis.org/forums/docsis-chat/how-upgrade-bootloader-motorola-sb6120>（厂商只在实验室做过 bootloader 升级；现场变砖就靠 SPI） |
| 同平台（Puma5）网关逆向全过程 | <https://embed-me.com/arris-tg862s-reverse-engineering/>（115200 串口、SPI flashrom、`init=/bin/bash`、看门狗 ~40 s 复位、`bootargs` 例子） |
| Puma5 家族定位/规格 | TI 产品手册 SPAT181（TNETC4800/4810/4820/**4830**/4840） |
| JTAG 工具选择 | Intel 社区帖：Puma5 → Lauterbach Trace32 / (J-Link)，无公开 pinout |
| OpenWrt | 2014 年只有 RFC 邮件，**从未有移植**；Puma5 至今无主线支持 |

### 7.3 本仓库内的分析产物

| 文件 | 内容 |
|---|---|
| `extracted/rootfs-1.0.6.14/`、`extracted/rootfs-1.0.6.12/` | 两份完整根文件系统（含 `/etc/config` 完整 buildroot+kernel 配置） |
| `extracted/vmlinux-1.0.6.14.bin`、`...12.bin` | 解压后的内核镜像 |
| `extracted/uboot-0x000000.bin` | U-Boot 分区原始 128 KB |
| `extracted/uboot-strings.txt` | U-Boot 全部字符串（含出厂默认 env、flash 型号表、错误信息） |
| `extracted/env1.txt`、`env2.txt` | 两份 U-Boot 环境变量 |
| `extracted/nvram/` | `/nvram` JFFS2 解包内容（**已剔除证书与私钥**，见该目录 README） |
| `docs/vendor-src/uboot-tnetc550/` | `tnetc550.h`（板级配置）、`tnetc550.c`、`flash.c`（含 `sf_info[]`）、`init_emif.S`（DDR 时序）、`lowlevel_init.S`、`cpu-puma5/`（SPI flash、CPMAC、PHY） |
| `docs/webui-ubootkit/` | 参考的 U-Boot 内置 Web UI 源码（前端 + 后端），见 `docs/webui-port.md` |

---

## 8. 改造建议（按"性价比"排序）

1. **只焊串口**（R271/R272 + 4 pin）→ root shell，零风险，先把机器摸熟。
2. **换内存到 64 MB 或 128 MB**：最划算的硬件升级，U-Boot 自适应；
   代价是 BGA 返修，风险中等（有编程器+完整备份兜底）。
3. **换 16 MB flash**（选表里有的型号）→ UBFI 镜像空间翻倍，可以塞更大的 rootfs；
   需要同步改 env 分区参数。
4. **加 I²C 外设 / 第二路串口** → 让它变成"带壳的 Linux 采集器"，不需要动 flash。
5. **不要**指望 SATA、无线网卡、OpenWrt；USB 主机在原厂内核下不可用，自编内核 + 引线才有可能（`docs/kernel.md`）。

### 8.1 采购/备料清单

只列**与本机脚位兼容**、且在第 4/5/6 章验证过的方向。具体批次参数（速度等级、温度等级）
请对着厂商手册再核一次——下表只保证"型号族 + 封装/引脚数"对得上。

| 用途 | 型号（族） | 封装 | 替换目标 | 备注 |
|---|---|---|---|---|
| 串口 | 3.3 V USB-TTL（CP2102/CH340，**必须 3.3 V**） | — | 调试口 | 加 2 颗 0 Ω 或直接短接 R271/R272 |
| 内存 64 MB | **MT47H32M16**（512 Mb，x16 DDR2） | 84-ball FBGA | MT47H16M16BG-37E | 同族同脚位；速度等级不低于 −37E（DDR2-533 CL4），如 −25E/−3 |
| 内存 128 MB | **MT47H64M16**（1 Gb，x16 DDR2） | 84-ball FBGA | 同上 | U-Boot 里有 1 Gb 的 EMIF 时序（第 4 章），但需实测 |
| Flash 16 MB（首选） | **S25FL128P**（JEDEC 01 20 18） | SOIC-16 300 mil | S25FL064AIF | U-Boot `sf_info[]` 里就有，256 KB×64 扇区变体 |
| Flash 16 MB（备选） | MX25L12805D / W25Q128BV / N25Q128 / M25P128 | SOIC-16 / WSON | 同上 | 都在 `sf_info[]` 表内（`docs/hardware.md` 第 5 章） |
| 编程器 | CH341A + SOP8/SOP16 夹子，或 USBJTAG NT（`TSB6120.xml`） | — | 救砖 | 先确认 flash 是 SOP8 还是 SOP16 封装 |
| 串行 flash 第二颗（可选） | 任意 `sf_info[]` 内型号 | — | 扩容 | 前提：SoC 第二路 CS 引到了焊盘（第 1.1 节） |

不自备的：**SATA/PCIe/MMC/无线** —— 芯片本身没有这些控制器，任何零件都装不出来。

---

## 9. 参考：本机实测参数（可复现）

```
SoC        : TI TNETC4830 (Puma5/Avalanche), ARM1176JZ, ARMv6TEJ, BE, 400 MHz
Kernel     : Linux 2.6.18_pro500, gcc 4.2.0 TI-Puma5, PREEMPT_RT,
             built 2014-03-06 by harshi1@zin23sbv6xbld01
Rootfs     : SquashFS 3.1 (BE, LZMA per-block, magic 'qshs'), 402 inodes, 6.65 MB
Flash map  : U-Boot 0x0 (128K) | env1 0x20000 | env2 0x30000 |
             UBFI1 0x40000 (1.0.6.14) | UBFI2 0x3F0000 (1.0.6.12) | nvram 0x7B0000 (320K)
U-Boot env : ACTIMAGE=2, baudrate=115200, ipaddr=192.168.100.1, serverip=192.168.100.2
```
