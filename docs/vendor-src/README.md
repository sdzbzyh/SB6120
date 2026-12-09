# 厂商 GPL 源码副本（仅作分析依据）

这些文件是 **GPL-2.0** 的 TI / Motorola(ARRIS) U-Boot 源码，用来回答"这台机器能改到什么程度"。
**不是**本仓库作者的作品，版权归原厂所有，随原始发布保留 GPL-2.0 许可。

## 来源

* `uboot-tnetc550/`：来自 GitHub 上 ARRIS **TG862** 的完整源码发布
  <https://github.com/Fran2789/TG862_9.1.93D>，
  路径 `sourcecode/ti_psp_uboot/psp_uboot/src/u-boot-1.2.0/`。
* 同一套 `tnetc550` 板级代码也出现在 Motorola 官方 SourceForge 发布
  `SB_KOMODO-UBOOT-1.0.7.13m2.tar.bz2`（SB6120 现用版本）里；SB6120 只是其中一个 boardtype。

## 文件

| 文件 | 为什么收进来 |
|---|---|
| `include/configs/tnetc550.h` → 本目录 `tnetc550.h` | 板级配置 + **改动历史 changelog**（flash 型号支持、16 MB 支持、双 flash、RAM 检测 workaround、GPIO/LED 变更、串口/波特率） |
| `board/tnetc550/tnetc550.c` | 板初始化、PHY 复位 GPIO、电源 LED（GPIO0）、看门狗 |
| `board/tnetc550/flash.c` | **`sf_info[]` 支持的 SPI flash 型号表**（JEDEC ID / 容量 / 扇区 / 保护掩码）、擦写实现 |
| `board/tnetc550/init_emif.S` | **DDR2 EMIF 初始化 + 容量自检 + 256Mb/512Mb/1Gb 三套时序**（内存升级的关键证据） |
| `board/tnetc550/lowlevel_init.S` | 早期初始化（时钟/GPIO 块解锁等） |
| `board/tnetc550/lava_nogig.c` | 非千兆 PHY 变体（另一块板） |
| `cpu-puma5/serial_flash.h` | flash 型号 ID 宏定义、`sf_info_t` 结构 |
| `cpu-puma5/spi_sfi.c` `.h` | Avalanche SPI/SFI 控制器驱动（多 CS 支持） |
| `cpu-puma5/puma5.h` | SoC 寄存器基址（EMIF、GPIO、UART、SPI…） |
| `cpu-puma5/eth_cppi41.c`、`cppemacphy.c/.h`、`mdio_reg.h` | CPMAC/CPPI41 以太网 + PHY（88E1119/ET1011）驱动，PHY 地址与复位 |

## 注意

* 这些是 **TG862 那台机器**的发布版本（U-Boot 1.2.1.x/2.2.0.1 后期修订），
  与 SB6120 的 `1.0.7.13m2` 二进制**不是逐字节同源**；但 `tnetc550` 目标、flash 型号表、
  EMIF 时序表、双镜像/UBFI 逻辑完全一致，作为"这台机器怎么工作"的依据是可靠的。
* 需要和 SB6120 二进制完全对应的源码时，用 SourceForge 的
  `SB_KOMODO-UBOOT-1.0.7.13m2.tar.bz2`。
