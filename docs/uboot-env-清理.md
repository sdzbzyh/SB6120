# U-Boot 环境变量审查：哪些是冗余、怎么清

> 2026-12-13，基于 `printenv` 全量输出 + 仓库里 `SB6120.bin` 原厂环境区（`tools/env_tool.py list SB6120.bin`，env1/env2 CRC 均 ok）。
> 结论可直接执行，全部办法都是**可逆**的，备份文件一写就能还原。

## 0. 一句话

环境区 64 KB，原厂用了 **3077 B（4.7%）**，我们加了 `bootcmd_normal`/`FORCE_RECOVERY` 之后实测 **4348 B（6.6%，36 条）**——
**不是空间问题**。真正的冗余是三种性质不同的东西：

1. **危险的老命令**：`update_uimage`、`update_sqfs` 是原厂「裸 uImage + sqfs 分区」时代的产物，
   现在的槽里装的是 **UBFI 脚本镜像**，误跑一次就会把一个好好的槽擦成不可 autoscr 的东西；
2. **与 `bootargs` 完全重复的死信息**：`mtdinfo`、`rootinfo`、`evalval`（还有纯文档性质的 `ubootpartsize`/`envpartsize`）；
3. **我们自己造成的重复**：`bootcmd` 里内嵌了整段原厂脚本，`bootcmd_normal` 又存了一份同样的 ~980 字符。

建议：**删 7 条（662 B）**，**保留 `bootcmd_normal`**（它是断网时唯一能手工恢复原厂 bootcmd 的东西）。

## 1. 全量判定表

字节数 = `KEY=VALUE\0`，取自原厂 `SB6120.bin` 的 env1。

| 变量 | 字节 | 谁在用 | 判定 |
| --- | ---: | --- | --- |
| `bootcmd` | 926 | U-Boot 启动 | **核心，别动**（现在 1173 B：头部 `FORCE_RECOVERY` 闸门 + 原厂脚本 + 尾部 TFTP 兜底） |
| `bootargs` | 266 | 内核命令行 | **核心**（含 `mtdparts=…,0x50000@0x7b0000(nvram)` 和 `ethaddr0=`） |
| `update1` | 264 | `run update1` 刷槽 1 | 保留 |
| `update2` | 264 | `run update2` 刷槽 2 | 保留 |
| `update_uboot` | 216 | 重写 U-Boot 本体 | 保留（最后手段，别删） |
| `update_sqfs` | 213 | 原厂「裸 sqfs 写 0x483F0000」 | **删**——现在 0x483F0000 是 UBFI2 槽，写成裸 sqfs 后 `autoscr` 必失败 |
| `update_uimage` | 213 | 原厂「裸 uImage 写 0x48040000」 | **删**——同理，会把 UBFI1 槽擦成不可启动 |
| `mtdinfo` | 153 | 无人引用 | **删**——是 `bootargs` 里 `mtdparts=` 的**旧副本**（少了 nvram 那一段），照它算分区会算错 |
| `ver` | 62 | 只用来显示 | 删了下次 `saveenv` 又回来（U-Boot 默认变量），**不用管** |
| `erase_env` | 63 | 手敲 `run erase_env` | 保留（删环境是自断后路，但它是原厂留的，不主动用就行） |
| `ethaddr` | 26 | U-Boot 网口 MAC | **核心**，与 `bootargs` 的 `ethaddr0=` 必须同步 |
| `rootinfo` | 24 | 无人引用 | **删**——就是 `bootargs` 里的 `root=/dev/mtdblock6` |
| `gatewayip`/`netmask`/`ipaddr`/`serverip` | 24/22/21/23 | TFTP 恢复用 | 保留（192.168.100.x 那套） |
| `UBFIADDR1`/`UBFIADDR2` | 21/21 | `update1`/`update2` 里的地址 | **核心**（0x48040000 / 0x483F0000） |
| `UBFINAME1`/`UBFINAME2` | 21/21 | TFTP 文件名 | 保留。两条**同值** `puma5_ubfi` 是原厂设计（靠 `ACTIMAGE` 区分槽），合并只省 14 B，不值得改文档 |
| `LOADADDR` | 20 | `bootm ${LOADADDR}` | **核心**（0x483f0ecc） |
| `fileaddr`/`filesize` | 18/15 | `tftpboot` 每次自动改写 | 删了也没用（`tftpboot` 会重设），**不用管** |
| `evalval` | 17 | 无人引用 | **删**（0x3f0f18，原厂内核载入偏移的残留） |
| `ubootpartsize`/`envpartsize` | 22/20 | 无人引用 | **删**（纯注释性质；env 其实是两份 0x10000，这条信息本身也容易误导） |
| `baudrate`/`stdin`/`stdout`/`stderr` | 16/13/14/14 | U-Boot 默认值 | 删了下次 `saveenv` 又回来，**不用管** |
| `netretry` | 12 | U-Boot 网络重试策略 | 保留（`no`，恢复脚本的等待时间就是按它算的） |
| `bootdelay` | 12 | 现在 5 秒 | 保留 |
| `sdelay` | 9 | `update*` 里的擦写间隔 | 保留 |
| `ACTIMAGE` | 11 | 选槽 1 / 槽 2 | **核心** |
| `bootcmd_normal` | 980 | 我们自己加的 | **保留**（见 §3） |
| `FORCE_RECOVERY` | 15 | 头部闸门 | **核心**（0 时只多一条 `itest`） |

删 7 条 = `update_uimage` 213 + `update_sqfs` 213 + `mtdinfo` 153 + `evalval` 17 + `rootinfo` 24 + `ubootpartsize` 22 + `envpartsize` 20 = **662 B**。

## 2. 怎么清（三种办法，任选）

### A. 在跑着的系统上直接改（推荐，不动槽、不用重启）

r65 起设备上会有 `/usr/sbin/ubootenv`（把原厂那对 `printenv`/`setenv` 收成一个命令，改动前自动备份；源码已在仓库 `device/usr/sbin/ubootenv`，r61 上可先 `base64 -d` 到 `/var/tmp` 试）：

```
ubootenv bak                                  # → /var/tmp/uboot-env-<时间>.txt
ubootenv del update_uimage update_sqfs mtdinfo rootinfo evalval ubootpartsize envpartsize
ubootenv size                                 # 已用字节 / 剩余
ubootenv list | head -20                      # 复核
```

写的是 U-Boot 环境区（env1+env2 两份），**不需要重启**，下次上电照旧用同一个 `bootcmd`。
（`ubootenv` 属于 r65 的 rootfs；r61 上可以先手动 `setenv KEY` 一条条删，效果一样。）

### B. 串口 / U-Boot 命令行

仓库里已生成两个脚本镜像：

| 文件 | sha256 | 作用 |
| --- | --- | --- |
| `firmware/env-slim.scr` | `13ef1b6f02a266816b0dd204a2ec498f112bed85662bb3bacdab277528eb4ca1` | 删那 7 条 + `saveenv` + `printenv` 复核 |
| `firmware/env-restore.scr` | `2f6cd943b0200a4d2617bae1d70f0378559971c3e202affefb76e8a261fe8837` | 按原厂值把 7 条写回去 |

源码在 `tools/env-slim.txt` / `tools/env-restore.txt`，改完用
`python3 tools/mkscript.py tools/env-slim.txt -o firmware/env-slim.scr` 重打。
用法：`tftpboot 0x80000100 env-slim.scr; autoscr 0x80000100`，或者直接手敲
`setenv update_uimage; setenv update_sqfs; …; saveenv`（`setenv KEY` 不带值就是删除）。

### C. 离线改整片镜像（编程器路线）

```
./tools/env_tool.py list   SB6120.bin
./tools/env_tool.py unset  SB6120.bin update_uimage -o SB6120-slim.bin   # 一条一条来
```
它会同时重算 env1/env2 的 CRC（`crc32(bytes[5:0x10000])`），并留 `SB6120.bin.bak`。

## 3. 为什么 `bootcmd_normal` 留着

它和 `bootcmd` 里内嵌的那段是同一份文本，看着最像"冗余"，但：

- `bootcmd` 现在 = `FORCE_RECOVERY` 闸门 + 原厂脚本 + 尾部 TFTP 兜底，**删掉 `bootcmd_normal` 就再也没有一处干净的原厂 bootcmd** 可以直接 `setenv bootcmd ${bootcmd_normal}`；
- `firmware/recovery-revert.scr` 里虽然也硬编码了原厂 bootcmd，但那需要先有 TFTP；
- 一旦 env 被写坏，`bootcmd_normal` 也跟着没了，它只在"还活着"的时候有用——所以它的价值是**免 TFTP 的手工回滚**，995 B 换这个很值。

如果确实想再省这 1 KB：`ubootenv del bootcmd_normal`，之后回滚只能走 `recovery-revert.scr`（TFTP）或串口手敲。

## 4. 绝对不要碰的

- `LOADADDR=0x483f0ecc`、`UBFIADDR1/2`、`bootargs` 里的 `mtdparts=` —— 地址算术是
  `Kernel 0xc70e8@0x3f0f18` + `RootFileSystem 0x205400` 落在 **0x4b8000–0x6bd400**，
  已经跨进 UBFI2 区（0x483F0000 起），这些数字之间是**互相咬合**的，改一个就崩。
- `ethaddr` 与 `bootargs` 的 `ethaddr0=` 必须一致。
- `update_uboot` / `erase_env`：功能正常但都是"自断后路"的操作，保留原样、不主动跑。

## 5. 还原

任何一步都能退回：

```
ubootenv restore /var/tmp/uboot-env-<时间>.txt      # 设备上
# 或者
tftpboot 0x80000100 env-restore.scr; autoscr 0x80000100    # 串口
```

`env-restore.scr` 里的值就是原厂那 7 条的原文（`tftpboot … ${filesize}` 之类保持字面 `${}`，由 U-Boot 运行时展开）。
