# 为什么说"只能用原厂内核"？—— 更正与完整解释

你问得对，这个结论需要说清楚，而且**我上次的表述过强了**。分三层：

1. **SB6120 自己的 GPL 包里确实没有内核源码**（只有 U-Boot + 用户态），
   主线 Linux 也从来没有 Puma5/Avalanche 支持 —— 这是"只能用原厂内核"这个说法的来源。
2. **但是**：同一颗 SoC（TI Puma5 / Avalanche）的**完整内核 BSP 源码是公开的** ——
   在 ARRIS **TG862** 的 GPL 发布里（GitHub: `Fran2789/TG862_9.1.93D`），
   包含 `linux-2.6.39.3` 整棵树 + `arch/arm/mach-avalanche/ti_puma5/` +
   **`defconfig-puma5-puma5evm-BE-psp-uboot-squashfs`**（大端 + PSP-U-Boot + SquashFS，和 SB6120 的启动方式一模一样）。
   **我已经把这两个目录（1.5 MB / 95 个文件）拷进本仓库**：
   [`docs/vendor-src/linux-puma5/`](vendor-src/linux-puma5/README.md)。
3. 所以准确的说法是：**"原厂 2.6.18 内核是唯一"即插即用"的；自己编内核可行，但要板级 bring-up。"**

---

## 1. 证据

```
Fran2789/TG862_9.1.93D
├── Intel-Puma-Toolchain_03/build-toolchain-13.08.1.sh     ← buildroot, armeb, gcc 4.7.3 + uClibc 0.9.33
└── sourcecode/ti_linux/linux-2.6.39.3/src/
    ├── arch/arm/mach-avalanche/
    │   ├── ti_puma5/            ← Puma5 板级支持（我们这颗 SoC）
    │   ├── ti_generic/
    │   ├── puma6/
    │   ├── clock.c  Kconfig  Makefile.boot
    ├── arch/arm/configs/avalanche/puma5/
    │   ├── defconfig-puma5-puma5evm-BE-psp-uboot-squashfs          ← 对应我们的启动链
    │   ├── defconfig-puma5-puma5evm-BE-psp-uboot-usbhost-squashfs  ← 带 USB host
    │   ├── defconfig-puma5-volcano-BE-psp-uboot-squashfs
    │   └── ...
    └── (28,000+ 个内核源文件)
```

`defconfig-puma5-puma5evm-BE-psp-uboot-squashfs` 里的关键项和本机现用内核完全同源：

```
CONFIG_ARCH_AVALANCHE=y
CONFIG_MACH_PUMA5=y
CONFIG_MACH_PUMA5EVM=y
CONFIG_CPU_BIG_ENDIAN=y
CONFIG_MTD_SFL=y
CONFIG_SQUASHFS=y
CONFIG_SQUASHFS_EMBEDDED=y          ← 就是"每块带 lzma 头"的那套私有 squashfs
CONFIG_SQUASHFS_MAX_BLOCK_SIZE=1048576
```

也就是说：**Motorola 当年给 SB6120 用的内核，本来就是这套 BSP 的一个定制配置**；
SB6120 的开源包里没放内核，但 BSP 在另一台 Puma5 机器（TG862 网关）的 GPL 发布里。

---

## 2. 那么"换内核"到底难在哪

不是"没源码"，而是下面四件事，按难度排序：

### (a) 板级差异（最麻烦）

`mach-avalanche/ti_puma5/` 是 TI 的 Puma5 **EVM/参考设计**支持。SB6120 是同一颗 SoC 的定制板：

| 项目 | TI EVM / TG862 | SB6120 | 影响 |
|---|---|---|---|
| SPI flash | 多种（含 16 MB） | **Spansion S25FL064A** 8 MB，64 KB 扇区 | 2.6.39 的 `sfl` 驱动要认这个 ID（多半认，因为表里有 S25FL064A 家族） |
| 以太网 PHY | Marvell 88E1119 / 交换机 | **LSI ET1011C2-C**，单口 | `cpmac`/`cppi41` 驱动要能驱动这颗 PHY（TI 版有 ET1011 支持，但要在板文件里改 PHY 地址/初始化） |
| 交换芯片/MoCA/语音 | 有 | **无** | 板初始化里要关掉这些，否则可能卡在探测 |
| LED/GPIO | 网关那一套 | 电源/DS/US/Online 4 个 LED | GPIO 号要对着 SB6120 原理图改 |
| 启动参数传递 | PSPU → `boot_params` 结构 | 同 | **结构布局必须一致**，否则内核拿不到 RAM 大小/命令行 |

### (b) 体积

现内核槽位固定 `0xC70E8` = **815,336 字节**（zImage 778,052）。2.6.39 全功能编译肯定超。
但注意：**UBFI 是我们自己打的包**（`tools/ubfi_tool.py pack`），长度表是自描述的，
所以可以重新分配：内核给 1.2–1.5 MB，根文件系统给 2.2 MB，两个加起来不超过 3.87 MB（一个槽）；
或者干脆做"内核 + 小 initramfs"的极简单镜像。真正卡住的是 **zImage 压缩后要 ≤ 你分配的槽**。

### (c) DOCSIS 栈会失效

`libdocsis_*.so`、`libhal_*.so`、`docsis_mac_driver` 这些闭源组件依赖 2.6.18 的 HAL 模块 ABI
（`hal_iov`/`hal_isr`/`hal_soc_interface_driver` 只有 2.6.18 版源码）。换内核 = **放弃当猫用**，
这对我们无所谓（设备已 EOL，运营商基本不再下发配置）。

### (d) 工具链

`Intel-Puma-Toolchain_03/build-toolchain-13.08.1.sh` 是 buildroot 脚本（gcc 4.7.3 + uClibc 0.9.33，
`dl/` 里带了全部源码包，也带了 `linux-2.6.39.3.tar.xz`）。要联网或补下载几个包；
或者继续用 Motorola 那套 `armeb-linux-uclibceabi-gcc 4.2.0`（内核 2.6.39 用 gcc 4.2 也能编，但可能踩到新代码的老编译器坑）。

---

## 3. 换内核能多做什么（这才是"值不值得"的关键）

现用内核（2.6.18_pro500）里被关掉的能力：

| 能力 | 现在 | 换 2.6.39 BSP 后 |
|---|---|---|
| **USB 主机**（U 盘/网卡/串口） | ❌ `# CONFIG_USB is not set`，只有 gadget | ✅ **现成配置**：`defconfig-puma5-puma5evm-BE-psp-uboot-usbhost-squashfs` 里已经有 `CONFIG_USB=y` + `CONFIG_USB_MUSB_HOST=y` + `CONFIG_USB_STORAGE=y` + `CONFIG_SCSI/blk_dev_sd` + `CONFIG_VFAT_FS`（U 盘直接能挂）；**前提是把 USB D+/D- 引出来**（板上有无 USB 口需实测） |
| **netfilter / NAT / iptables** | ❌ 未编 | ✅ 可以当"单口防火墙/旁路由"（只有 1 个网口，做不了多口路由） |
| **EXT2/EXT4 / initramfs** | ❌ 只能 squashfs(只读)+jffs2 | ✅ 可写文件系统、initramfs、NFS 根 |
| **USB gadget 网络（g_ether）** | ✅ 现在就有 | ✅ |
| **更新的内核** | 2.6.18（2006 年） | 2.6.39（2011 年），更好一点的网络栈/驱动 |
| **GPIO/I2C 用户态接口** | 无 sysfs GPIO | 仍不保证有（2.6.39 有 gpiolib，但要 BSP 里导出） |
| DOCSIS 猫功能 | ✅ 原厂 | ❌ 放弃 |

> 更正一处：我先前说"`usbhost` defconfig 其实没打开 USB"是**看错了文件**（那个 grep 跑在了
> `...-uboot-squashfs` 上）。实际 `...-uboot-usbhost-squashfs` 里
> `CONFIG_USB=y`、`CONFIG_USB_MUSB_HOST=y`、`CONFIG_USB_STORAGE=y`、`CONFIG_SCSI=y`、
> `CONFIG_BLK_DEV_SD=y`、`CONFIG_VFAT_FS=y` 全都在 —— **USB 主机/U 盘支持是现成配置**。
> 差异清单见 [`docs/vendor-src/linux-puma5/README.md`](vendor-src/linux-puma5/README.md)。

**不换内核时，受限的其实只是"内核能力"**：
USB 主机、netfilter、initramfs、可写根文件系统、新驱动。
**用户态是完全自由的**：官方 armeb 工具链能编任何静态程序，squashfs 能重打包（`tools/sqfs3_pack.py`），
`/nvram` 可写、网页/服务/脚本随便加。所以"极其有限"这个判断对了一半：
**外设和网络功能确实有限，但"当一台 Linux 小机器用"并不受限。**

---

## 4. 建议的推进顺序

| 阶段 | 做什么 | 风险 | 产出 |
|---|---|---|---|
| **P0** | 只改用户态：串口 root、装 Web 控制台（`device/`）、备份全片 | 极低（不写 squashfs） | 一台可控的机器 |
| **P1** | 重打包 rootfs（`sqfs3_pack.py`）→ 加自己的程序/服务 → `run update1` 刷入 | 低（双镜像回滚） | 定制固件 |
| **P2** | 用 TG862 的 `defconfig-puma5-puma5evm-BE-psp-uboot-squashfs` 编 2.6.39，先只求"串口能出 log + flash 能读 + 网口能通" | 中高（板级 bring-up，要反复串口调试） | 自编内核 |
| **P3** | 在 P2 基础上打开 USB host / EXT4 / netfilter，配自己的 rootfs | 高（硬件改动：引 USB 脚、换 flash/内存） | 一台"自己的"ARM 设备 |

P2 的关键是**先拿到串口日志**：没有串口，编出来起不来就只能猜。所以第 1 步永远是焊串口。

---

## 5. 一句话回答你的疑问

> "只能用原厂内核" ≠ "什么都做不了"。

* **原厂 2.6.18 内核** = 唯一"零移植成本"的选择，它已经支持 squashfs/jffs2/I2C/串口/以太网/gadget USB，
  足够做"改文件系统 + 跑自己的程序 + 网页控制台 + 备份刷机"。
* **自编内核** = 可行（BSP 源码、defconfig、工具链都在公开的 TG862 发布里），
  但要过板级 bring-up 这道坎，收益是 USB 主机 / netfilter / initramfs / 可写根。
* 你如果愿意动手改硬件（内存 128 MB、16 MB flash、引 USB 脚），
  **P2/P3 的价值会明显上升**——那时它就真的是一台"自己定制的 ARM 大端 Linux 板"了。
