# 在 U-Boot 下烧录（不用编程器）

芯片已经焊回板子，这一版**只需要替换 1 号固件槽（UBFI1）里的 3.1 MB 内容**，
不碰 U-Boot、不碰环境变量块、不碰 nvram、不碰槽 2 的原厂固件。

| 项目 | 值 |
|---|---|
| 要烧的文件 | `firmware/puma5_ubfi-1.0.6.15.bin`（**TFTP 里必须改名成 `puma5_ubfi`**，名字写死在 U-Boot 环境变量 `UBFINAME1` 里） |
| 大小 | 3,136,512 字节（`0x2FDC00`） |
| SHA-256 | `36f6227422b62f07a7af87f735d4855a2efe15a5db1e9e70079c1d6f7ffbf0e0` |
| MD5 | `0ff7681a48757fd457afd1fd7d60dc16` |
| CRC32 | `0x4d8322b1`（写完后在 U-Boot 里用 `crc32` 直接比对） |
| 写入位置 | flash `0x00040000` 起（U-Boot 里的地址 `0x48040000`），长度 `0x2fdc00` |
| 用时 | 约 **2 分钟**：TFTP 传输 6000 多块（十几秒）+ 擦除 48 个 64 KB 扇区（半分钟左右） |

> 为什么不是整片 8 MB 镜像：整片里除了槽 1，其余区域（U-Boot / env / 槽 2 / nvram）
> 都和你板子上现有的**逐字节相同**，U-Boot 又没法安全地重写它自己那一块。
> 只写槽 1 风险最小，出问题还能靠槽 2 回滚。

---

## 1. 准备

### 1.1 硬件

* 串口：115200 8N1（板子上的 TTL 串口，或 USB-TTL），**务必接好**，否则出问题看不到也控制不了。
* 网线：电脑 ↔ 板子网口直连（或都接到同一个交换机/路由器）。板子 U-Boot 用的是
  `ipaddr=192.168.100.1`，所以**电脑网卡设成 `192.168.100.2`，掩码 `255.255.255.0`**，
  网关不用填。
* 电脑上防火墙要放行 TFTP（UDP 69 入站）。Windows 第一次运行 Python 时会弹窗，选"允许"。

### 1.2 放文件

在电脑上建一个目录（例如 `D:\tftp` 或 `~/tftp`），把

```
firmware/puma5_ubfi-1.0.6.15.bin   →   改名为   puma5_ubfi
```

放进去。**文件名必须正好是 `puma5_ubfi`**（`printenv UBFINAME1` 就是它）。

### 1.3 起一个 TFTP 服务器

任选一种：

**(a) 仓库自带的（推荐，只用 Python，不装东西）**

```bash
# 在“放 puma5_ubfi 的那个目录”里执行
python3 /path/to/SB6120/tools/tftp_server.py --dir . --port 69
```

Linux/macOS 上 UDP 69 是特权端口，需要 `sudo python3 tools/tftp_server.py --dir . --port 69`。
Windows 上直接运行即可。启动后它会打印：

```
[10:00:01] TFTP 根目录 /home/me/tftp，监听 0.0.0.0:69
[10:00:01] 把固件放在该目录并命名为 puma5_ubfi，然后在 U-Boot 里 run update1
```

**(b) 用现成软件**：Windows 用 Tftpd64（Current Directory 选上面那个目录），
Linux 用 `tftpd-hpa`（`TFTP_DIRECTORY=/srv/tftp`）。注意 Tftpd64 默认可能只允许
"只读 + 指定目录"，按默认即可。

---

## 2. 进 U-Boot 命令行

上电，串口里出现：

```
PSPU-Boot 1.0.0.4m1 ...
Hit any key to stop autoboot:  5
```

**在这 5 秒内按任意键**，得到提示符（`=>` 或 `PSPU-Boot=>`，两种写法都一样）。
如果错过了也不要紧，等内核 panic 之后……不行，panic 会卡住，只能重新上电再来一次。

进去后先确认一下：

```
=> printenv ipaddr serverip ethaddr UBFINAME1
ipaddr=192.168.100.1
serverip=192.168.100.2
ethaddr=00.50.f1.10.00.01
UBFINAME1=puma5_ubfi
```

如果 `serverip` 不是 `192.168.100.2`，改成你电脑的地址：

```
=> setenv serverip 192.168.100.2
=> saveenv
```

---

## 3. 上传到内存（先不写 flash）

```
=> tftpboot 0x80000100 puma5_ubfi
```

正常情况下会看到：

```
TFTP from server 192.168.100.2; our IP address is 192.168.100.1
Filename 'puma5_ubfi'.
Load address: 0x80000100
Loading: #################################################################
         ...
done
Bytes transferred = 3136512 (2fdc00 hex)
```

**核对 `2fdc00 hex` 这个数字**。不是这个数就别往下走（多半是传了个旧文件或传输被截断）。

> `0x80000100` 是原厂环境变量里 `fileaddr` 的值，U-Boot 会把它写回 `fileaddr`/`filesize`。

---

## 4. 写入 flash

### 4.1 一条命令（推荐，用的就是原厂自带的更新命令）

```
=> run update1
```

它依次做：`protect off` → `erase`（`0x48040000` 起 `filesize` 字节）→ `sleep 3`
→ `cp.b` → `protect on` → `sleep 3` → `setenv ACTIMAGE 1` → `saveenv`，
全部成功才返回提示符。中间任何一步失败会停下来（`netretry=no`，不会重试）。

看到它回到 `=>` 就说明写完了。

### 4.2 或者手工一步一步来（想看清每一步时用）

```
=> protect off 0x48040000 +0x3b0000
=> erase 0x48040000 +0x3b0000
=> cp.b 0x80000100 0x48040000 0x2fdc00
=> protect on 0x48040000 +0x3b0000
=> setenv ACTIMAGE 1
=> setenv bootdelay 5
=> saveenv
```

* 这里把**整个槽**（`0x3B0000` = 3,866,624 字节 = 59 个 64 KB 扇区）都擦了，是为了顺手清掉
  上一版 3,316,408 字节镜像留在尾部的残渣；槽 2 从 `0x483F0000` 开始，不会被波及。
  整槽擦除大约 40～60 秒，串口里会安静一会儿，正常。
* `erase` 报 `Protected` 就是漏了 `protect off`；报 `not in flash bank` 就是长度写错了。

---

## 5. 写完立刻校验（重要，30 秒的事）

```
两种办法，都行，建议至少做第一种：

**(a) 算 flash 里的 CRC32，和文件对**

```
=> crc32 0x48040000 0x2fdc00
CRC32 for 48040000 ... 4833dc00 ==> 4d8322b1
```

必须正好是 `4d8322b1`（这就是 `firmware/puma5_ubfi-1.0.6.15.bin` 这一整段的 CRC32）。
对得上，说明 flash 里的内容和一个字节不差的固件完全相同。

**(b) 比对"内存里的"和"flash 里的"**

```
=> cmp.b 0x80000100 0x48040000 0x2fdc00
Total of 0x2fdc00 bytes were the same
```

任一不一致（`differ` / `were different` / 别的 CRC32 值）都说明写入被截断或擦除不干净，
回第 4 步重来一次（先 `protect off` 再 `erase`）。

> U-Boot 1.2.0 没有 `md5sum`/`sha1sum`，但有 `crc32` 和 `cmp`，上面这两条就够用了。
> PC 端可以自己再核一次：`python3 -c "import zlib;print('%#010x'%(zlib.crc32(open('puma5_ubfi','rb').read())&0xffffffff))"`。

---

## 6. 重启看结果

```
=> reset
```

串口里应该是这样一路往下走：

```
*** ACTIMAGE = 1, will try to boot UBFI1 stored @0x48040000
*** UBFI1 bootscript executed successfully.
Start booting...
Starting LZMA Uncompression Algorithm
Uncompressing Linux...... done, booting the kernel.
Linux version 2.6.18_pro500 ...
Kernel command line: root=/dev/mtdblock6 mtdparts=spansion:0x20000(U-Boot)ro,0x10000(env1),
    0x10000(env2),0x3b0000@0x40000(UBFI1),0x3b0000@0x3f0000(UBFI2),
    0xbdf44@0x41cbc(Kernel)ro,0x23e000(RootFileSystem)ro,0x50000@0x7b0000(nvram)  ...
squashfs: version 3.3 (2007/10/31) Phillip Lougher
...
TI DSDK release 1.0.6.14
...
[websrv: started (log: /var/tmp/websrv.log)]        ← 我们加的
(none) login:
```

**判据只有一条**：`mtdparts` 之后**不能**再出现

```
No filesystem could mount root, tried:  squashfs
Kernel panic - not syncing: VFS: Unable to mount root fs on unknown-block(31,6)
```

注意两处正常的变化：`RootFileSystem` 长度变成 `0x23e000`（= 2,351,104，比上一版
`0x269eb8` 小）；`Kernel` 段还是 `0xbdf44@0x41cbc`（内核没换）。

进了 `(none) login:` 就直接回车，是 root shell。然后浏览器开 **http://192.168.100.1/**
就是新的网页控制台。

---

## 7. 出问题怎么回滚（随时可用）

槽 2 里的原厂 1.0.6.12 **一个字节都没动**，所以：

```
上电 → 5 秒内按任意键 → 
=> setenv ACTIMAGE 2
=> saveenv
=> reset
```

就从槽 2 启动，机器回到原厂状态（网页恢复成 Motorola 蓝界面）。
想再试槽 1：`setenv ACTIMAGE 1; saveenv; reset`。

---

## 8. 故障排查

| 现象 | 原因 / 处理 |
|---|---|
| `TFTP error: 'File not found'` | 文件名不是 `puma5_ubfi`，或 TFTP 服务器根目录选错 |
| `Retry count exceeded; starting again` | 网线/IP/防火墙。确认电脑网卡是 `192.168.100.2/24`、防火墙放行 UDP 69；这块 U-Boot **没有 `ping` 命令**，能不能通只能靠 `tftpboot` 试 |
| `ERROR: TFTP server ... sent wrong block` | 服务器开了 option 协商（blksize）。换成本仓库的 `tools/tftp_server.py`，或关掉服务器的窗协商选项 |
| `Bytes transferred = <不是 2fdc00>` | 传的是旧文件 / 传输截断。重新核对 PC 上文件的 SHA-256，再 `tftpboot` 一次 |
| `erase` → `Error: end address ... not in flash bank` | 长度写错；用 `+0x3b0000` 或 `+${filesize}` |
| `cp.b` → `Protected` | 漏了 `protect off` |
| `cmp.b` → `were different`，或 `crc32` 不是 `4d8322b1` | 写入被截断/擦除不干净，重做第 4 步 |
| `*** UBFI1 is corrupted, try UBFI2...` | 写进去的不是合法 UBFI（文件头 uImage CRC 不对），重传重写 |
| 还是 `No filesystem could mount root` | 这次真的要看完整串口日志了：从 `PSPU-Boot` 到 panic 之后全部发我 |

**擦除/写入过程中千万别断电**（擦除半分钟到一分钟、写入约十几秒）。万一断电，重来一次 `run update1` 即可 ——
U-Boot 自己在别的扇区，不受影响；槽 2 也还在。

---

## 9. 没有网络时：串口 kermit 上传

U-Boot 1.2.0 带 `loadb`（kermit 协议），3.1 MB 在 115200 下大约 **6～10 分钟**：

1. SecureCRT：`Transfer → Send Kermit...` 选 `puma5_ubfi`（ExtraPuTTY 不支持 kermit）；
   Linux：`ckermit` 连串口后 `send puma5_ubfi`（先 `set modem type none`, `set line /dev/ttyUSB0`, `set speed 115200`, `connect`，Ctrl-\ c 回 kermit 后 `send`）。
2. U-Boot 里：

```
=> loadb 0x80000100
## Ready for binary (kermit) download to 0x80000100 at 115200 bps...
```

3. 开始发送，传完看到 `Bytes transferred = 3136512 (2fdc00 hex)`，
   然后照第 4.2 节（手工那 6 条命令）和 `cmp.b` 校验。

---

## 附：文件从哪来（可复查）

`firmware/puma5_ubfi-1.0.6.15.bin` 就是整片镜像 `firmware/sb6120-web-1.0.6.15.bin`
里 `0x40000` 起、长度 `0x2FDC00` 的那一段，一个字节都不差：

```bash
python3 - <<'EOF'
img = open('firmware/sb6120-web-1.0.6.15.bin','rb').read()
open('/tmp/puma5_ubfi','wb').write(img[0x40000:0x40000+0x2FDC00])
EOF
sha256sum /tmp/puma5_ubfi
# 36f6227422b62f07a7af87f735d4855a2efe15a5db1e9e70079c1d6f7ffbf0e0
```

整片镜像的结构（供对照）：

| flash 区间 | 内容 | 这次是否写入 |
|---|---|---|
| `0x000000-0x020000` | U-Boot | 不动 |
| `0x020000-0x030000` | env1 | 不动（`run update1` 只改 `ACTIMAGE`） |
| `0x030000-0x040000` | env2 | 同上 |
| `0x040000-0x3F0000` | **UBFI1** | **写 `puma5_ubfi`（3,136,512 字节）** |
| `0x3F0000-0x7A0000` | UBFI2（原厂回滚） | 不动 |
| `0x7B0000-0x800000` | nvram（证书/校准） | 不动 |
