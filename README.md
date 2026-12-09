# SB6120

Motorola SURFboard **SB6120**（TI **TNETC4830ZDWG** / Puma 5 / TI Avalanche，ARM1176JZ ARMv6 **大端**）
8 MiB SPI flash 编程器备份的分析与「可玩性改造」可行性研究。

* 分析报告（中文，含硬件确认、flash 分区、内核、根文件系统、`/nvram`、外部资料、可行性与实操路线）：
  **`analysis/SB6120-研究报告.md`**
* 固件封装工具：`tools/ubfi_tool.py`（拆分/打包 TI UBFI 镜像、解 LZMA 内核）
* 根文件系统工具：`tools/sqfs3_extract.py`（SquashFS 3.1 大端 + LZMA + 私有 magic `qshs`）
* 分析产物：`analysis/bootscript.txt`、`analysis/rootfs-1.0.6.14-filelist.txt`、
  `analysis/rootfs-diff-1.0.6.12-vs-1.0.6.14.txt`

```bash
# 备份里有两份固件（UBFI1 @0x40000 = 1.0.6.14，UBFI2 @0x3F0000 = 1.0.6.12）
python3 tools/ubfi_tool.py info    SB6120.bin 0x40000 0x3f0000
python3 tools/ubfi_tool.py unpack  SB6120.bin 0x3f0000 out/     # script.txt + zImage + rootfs.sqfs
python3 tools/ubfi_tool.py kerneldec out/zImage vmlinux.bin     # 裸 LZMA，lc3/lp0/pb2
python3 tools/sqfs3_extract.py out/rootfs.sqfs 0 $(stat -c%s out/rootfs.sqfs) rootfs/
```

> 说明：本仓库只做分析与工具，不包含用于盗用有线电视网络服务（改 MAC/证书/配置）的任何内容。
> `/nvram` 中含设备 DOCSIS 证书与私钥，请勿公开。
