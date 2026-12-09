# TI PSP U-Boot 1.2.0 —— tnetc550 / Puma5 板级源码

为什么放在这里：**SB6120 的 U-Boot（`PSPU-Boot 1.0.0.4m1`）就是这套代码的 Motorola 定制版**。
有了这套源码，"自己重建一个 U-Boot"（比如为了在里面塞一个网页）才从"不可能"变成"要做工程"。

## 来源

| 项目 | 值 |
|---|---|
| 仓库 | `https://github.com/Fran2789/TG862_9.1.93D`（ARRIS TG862，同为 Puma5） |
| 路径 | `sourcecode/ti_psp_uboot/psp_uboot/src/u-boot-1.2.0/` |
| commit | `98924bbd815da958fda7a531b755e3238f5ed4d2` |
| 许可 | GPL-2.0 |

只取了与本板相关的部分（480 KB / 35 个文件），完整树用 sparse-checkout 取：

```bash
git clone --filter=blob:none --sparse --depth 1 https://github.com/Fran2789/TG862_9.1.93D /tmp/ub
cd /tmp/ub && git sparse-checkout set sourcecode/ti_psp_uboot/psp_uboot/src/u-boot-1.2.0
```

## 内容

```
board_tnetc550/            ← 就是 SB6120 的板级目录（tnetc550 是 Puma5 的 SoC 代号）
├── tnetc550.c  tnetc550.h?  flash.c  lava_nogig.c
├── init_emif.S  lowlevel_init.S   ← DDR2 初始化 + DRAM 容量自检（和原厂镜像里那几套 EMIF 时序对应）
└── u-boot.lds  Makefile  config.mk
cpu/arm1176/puma5/         ← Puma5 CPU/中断/定时器/CACHE 支持
include/configs/tnetc550.h ← 767 行板级配置（CFG_FLASH1_BASE=0x48000000 就是本机的 SPI flash 窗口）
net/                       ← 协议栈：bootp.c eth.c net.c nfs.c rarp.c sntp.c tftp.c（**没有 TCP**）
```

## 对本机最重要的几条事实

1. **`net/` 里没有任何 TCP 实现**，只有 ARP/IP/UDP 之上的 bootp / tftp / nfs / rarp / sntp。
   `NetLoop()` 是"发一个请求、等一个响应"的框架，不是服务器。
2. U-Boot 1.2.0 里也**没有 httpd**（httpd 是 MediaTek 2019 年才进 U-Boot 的，属于 IPQ 那套）。
3. 现用 U-Boot 分区：128 KiB，镜像 109,092 B（0x1AA24），**剩余 21 KiB（0x55DC）**。
4. `include/configs/tnetc550.h` 里已经有裁剪开关：
   `CONFIG_COMMANDS = CONFIG_CMD_DFL & ~CFG_CMD_NFS & ~CFG_CMD_NET & ~CFG_CMD_FLASH & ~CFG_CMD_IMLS`
   —— 也就是说"关掉哪些功能"是配置项，不需要改代码。
5. 板级差异仍然存在：TG862 的 `tnetc550.h` 目标 Puma6 rev 2.2.0.1 的一些改动
   （`CONFIG_NOETH` / `CFG_NO_FLASH` 之类）与本机不同，重建时要按 `SB6120.bin` 里的实际行为校一遍。

## 结论

* 想在 U-Boot 里跑网页 → 必须**自己写 TCP + HTTP 服务器**（公开树里没有可抄的），
  而可用空间只有 21 KiB，所以同时要裁剪掉 bootp/rarp/nfs/sntp 等（`net/` 共 4,610 行）。
* 这是"可行但要动 U-Boot"的工程，风险等级高于改 rootfs：
  刷坏 mtd0 就只能靠 SPI 编程器（`docs/hardware.md` 第 5 章）。
* Linux 侧的等价物已经做完并打进了编程器固件（`device/` + `docs/固件说明-编程器版.md`）。
