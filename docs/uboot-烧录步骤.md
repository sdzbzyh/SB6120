# 在 U-Boot 下烧录（不用编程器）

芯片已经焊回板子，这一版**只需要替换 1 号固件槽（UBFI1）里的 3.1 MB 内容**，
不碰 U-Boot、不碰环境变量块、不碰 nvram、不碰槽 2 的原厂固件。

> **⚠ 先读第 2 节。** 你这块板子的 PSPU-Boot **没有"按任意键中断自动启动"这个窗口**
> （提示串压根没编进固件，`main_loop` 把 `bootdelay` 解析完就丢掉了）。
> 能不能用 TFTP 刷机，取决于第 2.1 节那 3 分钟能不能按出 `=>` 提示符；
> 按不出来就走第 2.2 节：**SOIC-16 测试夹 + CH341A 在线写，同样不用拆焊**。

| 项目 | 值 |
|---|---|
| 要烧的文件 | `firmware/puma5_ubfi-1.0.6.15.bin`（**TFTP 里必须改名成 `puma5_ubfi`**，名字写死在 U-Boot 环境变量 `UBFINAME1` 里） |
| 大小 | 3,136,512 字节（`0x2FDC00`） |
| SHA-256 | `36f6227422b62f07a7af87f735d4855a2efe15a5db1e9e70079c1d6f7ffbf0e0` |
| MD5 | `0ff7681a48757fd457afd1fd7d60dc16` |
| CRC32 | `0x4d8322b1`（写完后在 U-Boot 里用 `crc32` 直接比对） |
| 写入位置 | flash `0x00040000` 起（U-Boot 里的地址 `0x48040000`），长度 `0x2fdc00` |
| 进提示符 | **本机没有**：没有 `Hit any key`、没有倒计时，按不出 `=>` → 见第 2 节（2.1 试空格，2.2 夹子在线写） |
| 以后的刷机方式 | **不用再拆焊**：镜像里的 `bootcmd` 带 TFTP 恢复钩子，上电先试 `recovery.scr` → 见 2.3 |
| 用时 | 约 **2 分钟**：TFTP 传输 6000 多块（十几秒）+ 擦除 59 个 64 KB 扇区（半分钟左右） |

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

## 2. 进 U-Boot 命令行 —— 先说结论：**这台机器的 U-Boot 没有可中断点**

以前的文档（以及网上大多数 SB6120 教程）都写"上电后 5 秒内按任意键停下自动启动"，
**这个说法对你这块板子是错的**。串口日志里从来没有 `Hit any key to stop autoboot: 5` 这一行，
因为这句提示根本没有被编译进固件。反汇编 `extracted/uboot-0x000000.bin` 得到的证据：

| 检查项 | 结果 |
|---|---|
| 字符串 `Hit any key to stop autoboot` | **0 处**（整个 128 KB 里都没有） |
| 字符串 `Press SPACE to abort autoboot` / `%d second(s)` | **0 处** —— 源码 `tnetc550.h` 里那段 `CONFIG_AUTOBOOT_KEYED` 的提示串没编进来 |
| 倒计时用的格式串 `\b\b\b%2d` | **0 处** |
| 字符串 `bootstopkey`（keyed autoboot 读的环境变量） | **0 处** —— keyed autoboot 的代码也没编进来 |
| `main_loop` 里对 `bootdelay` 的处理 | `getenv("bootdelay")` → `simple_strtoul(s,0,10)`，**返回值直接被丢掉**，紧接着 `getenv("bootcmd")` → `run_command`；两者之间没有 `tstc`/`getc` 轮询，也没有延时循环 |

也就是说启动流程是：上电 → 打 `PSPU-Boot 1.0.0.4m1` → **立刻**执行 `bootcmd`。没有倒计时，没有等待，没有按键窗口。
（`=> ` 提示符和完整命令表确实还在二进制里，但正常启动路径走不到那里：`bootcmd` 是个
`while itest.b 1 == 1` 的死循环，正常情况永远不返回；就算返回了，`main_loop` 也是再执行一条硬编码命令
然后 `b .` 停在那里，不会进 `readline`。）

自己复核一次（不用装任何工具）：

```bash
python3 - <<'EOF'
d = open('extracted/uboot-0x000000.bin','rb').read()
for k in (b'Hit any key', b'abort autoboot', b'second(s)', b'bootstopkey', b'%2d'):
    print('%-16s %d 处' % (k.decode('latin1'), d.count(k)))
EOF
# Hit any key      0 处
# abort autoboot   0 处
# second(s)        0 处
# bootstopkey      0 处
# %2d              0 处
```

### 2.1 最后一次尝试（值 3 分钟，且没有风险）

反汇编也可能看错函数（厂商改过 `main.c`），所以值得花 3 分钟试一次——**但要注意：如果真是 keyed autoboot，
停住它的是「空格」，不是回车、也不是 Ctrl-C**（`CONFIG_AUTOBOOT_STOP_STR " "`）：

1. **先**让串口开始往板子灌空格，**再**上电（关键：窗口可能只有几百毫秒）：
   * Windows（PuTTY/Tera Term）：按住空格键不放，同时给板子上电，保持 8 秒；
   * Linux/macOS：
     ```bash
     # 另开一个终端，只发空格，别抢串口软件
     stty -F /dev/ttyUSB0 115200 raw -echo
     while :; do printf '        ' ; sleep 0.05 ; done > /dev/ttyUSB0
     ```
2. 8 秒内看到 `=>` 就成功 → **跳到第 3 节**。
3. 看到 `*** ACTIMAGE = 1, will try to boot UBFI1 ...` 就说明窗口已经过去（或压根不存在），继续 2.2。

> 不要指望"等内核 panic 之后再按键"：panic 之后 CPU 不再看串口，只能重新上电。

### 2.2 进不去怎么办：**用 SOIC-16 测试夹在线写，不用拆焊**

没有 U-Boot 提示符，就只有两条路：夹子在线写（下面），或者把芯片吹下来用编程器
（接线见 [`docs/hardware.md`](hardware.md) §2.2，整片写命令见 [`docs/固件说明-编程器版.md`](固件说明-编程器版.md) 3.1–3.3）。
在线写的好处是**不用动烙铁**，缺点是夹子必须夹稳、SoC 不能抢 SPI 总线。

需要的：CH341A（**必须是 3.3 V 版本或已改 3.3 V 的**，5 V 直捅会伤芯片）+ SOP16 测试夹（1.27 mm 间距，
300 mil）+ flashrom。板上 flash 是 **Spansion S25FL064A**（16 脚 SO 封装）。

```bash
# 1) 断电（板子完全不带电），夹上测试夹，注意 pin 1 方向（芯片丝印小圆点）
flashrom -p ch341a_spi -c "S25FL064A" -r backup.bin      # 先整片读出，读不到就别往下做
# 2) 整片写（这份镜像就是从你这块板子的原始 dump 改出来的，其余区域逐字节相同）
flashrom -p ch341a_spi -c "S25FL064A" -w firmware/sb6120-web-1.0.6.15.bin
# 3) 整片校验
flashrom -p ch341a_spi -c "S25FL064A" -v firmware/sb6120-web-1.0.6.15.bin
```

* **读不出来 / 读出来全是 `FF` 或全 `00`**：SoC 还在抢总线。按 `docs/hardware.md` §2.2 把 **R362** 那个 ISP 点
  对地短接（让 SoC 放弃 SPI），或者把板子按住复位不放，再重试。夹子接触不良也会这样，先压紧、缩短引线。
* **只想写槽 1（3.1 MB）而不碰 U-Boot/env/nvram**：用 layout 只写一个区，
  数据取自 `firmware/puma5_ubfi-1.0.6.15.bin`：
  ```bash
  cat > sb6120.layout <<'EOF'
  00000000:0003ffff U-Boot
  00040000:003effff UBFI1
  003f0000:0079ffff UBFI2
  007a0000:007fffff nvram
  EOF
  flashrom -p ch341a_spi -c "S25FL064A" -l sb6120.layout \
           -i UBFI1:firmware/puma5_ubfi-1.0.6.15.bin \
           -w firmware/sb6120-web-1.0.6.15.bin
  ```
  这条命令由 flashrom 的 region 机制保证只擦写 `UBFI1`。**万一它报错，就直接回到上一步整片写**
  （整片里其余区域和现存内容逐字节相同，写回去等于没改）。
* 写完上电，串口应当直接进内核并出现 `(none) login:` —— 判据和本文件第 6 节完全一样。
* 没有 CH341A 但有 **USBJTAG NT**：`docs/hardware.md` §2.2 有 14 针接线和 `TSB6120.xml` 命令序列
  （`flshdct 0` → `ldram 0` → `sprogram 0 800000` → `cmpram 0 800000`），同样是夹着写、不拆焊
  （`docs/hardware.md` §2.2 也写了：板上没有引出标准 JTAG 排针，USBJTAG NT 走的就是 SPI ISP 这条路）。

### 2.3 但**这次的镜像里装了后门**：上电先试一次 `recovery.scr`

`firmware/sb6120-web-1.0.6.15.bin`（sha256 `2f5b8dea…abca`）已经改过 `bootcmd`：

```
bootcmd = if tftpboot 0x80000100 recovery.scr;then autoscr 0x80000100;fi;<原来的 bootcmd>
```

U-Boot 代码一个字节没动，原 bootcmd 原样存在 `bootcmd_normal` 里（细节见
[固件说明-编程器版.md](固件说明-编程器版.md) 0.5 节）。**从这一版起，刷机/回滚都不再需要拆焊，
也不再需要提示符**：

1. 电脑网卡设成 `192.168.100.2/24`，网线接板子；
2. TFTP 目录里放要用的文件：
   * **平时**：只放 `recovery.scr`（= `firmware/recovery.scr`，安全版，只打印信息）；
   * **要刷槽 1**：再把 `firmware/puma5_ubfi-1.0.6.15.bin` 改名为 `puma5_ubfi` 一起放进去，
     并把 `recovery.scr` 换成 `firmware/recovery-flash.scr`（它自己执行 `run update1`）；
3. 起服务器：`python3 tools/tftp_server.py --dir . --port 69`；
4. **给板子上电**。串口里会先看到：

```
TFTP from server 192.168.100.2; our IP address is 192.168.100.1
Filename 'recovery.scr'.
Load address: 0x80000100
Loading: #####
done
Bytes transferred = 582 (246 hex)
## Executing script at 80000100
*** SB6120 recovery script loaded over TFTP ***
ACTIMAGE=1
...
*** continuing with normal boot ***
*** ACTIMAGE = 1, will try to boot UBFI1 stored @0x48040000     ← 之后和以前一样启动
```

没有服务器（或目录里没这个文件）时，`tftpboot` 失败，然后**照旧启动**，不会有任何破坏。
**注意：没插网线时串口会先安静十几秒**（emac 驱动在等 PHY 链路），然后打印一行 `Link TIMEOUT.`
才开始正常启动 —— 这不是卡死（真机实测日志见 `analysis/真机启动日志-1.0.6.15.txt`）。

**常用动作**（写进 `firmware/recovery.txt` 再打包成 `.scr`）：

| 想做 | 脚本里写 |
|---|---|
| 从 TFTP 刷 1 号槽（最常用） | `run update1;` |
| 切回原厂槽 2（回滚） | `setenv ACTIMAGE 2; saveenv; reset;` |
| 切回槽 1 | `setenv ACTIMAGE 1; saveenv; reset;` |
| **切回槽 1（本仓库现成）** | `firmware/recovery-slot1.scr`（`setenv ACTIMAGE 1; saveenv; reset`） |
| **切到槽 2（本仓库现成）** | `firmware/recovery-slot2.scr`（`setenv ACTIMAGE 2; saveenv; reset`） |
| 撤销这个钩子（恢复原厂 bootcmd） | `setenv bootcmd ${bootcmd_normal}; saveenv;`（或直接用 `firmware/recovery-revert.scr`） |
| 看当前环境 | `printenv;` |

改完文本重新打包（0.2 秒，格式与出厂启动脚本完全一致：uImage type=6 + `u32 len,u32 0,text`）：

```bash
python3 tools/mk_script_image.py firmware/recovery.txt firmware/recovery.scr --text
```

> 注意：`tftpboot` 用的是**环境变量里现有的** `ipaddr=192.168.100.1` / `serverip=192.168.100.2`，
> 所以电脑必须是 `192.168.100.2`。如果你的电脑只能用别的地址，先在能进恢复脚本的时候
> `setenv serverip <你的IP>; saveenv`。

---

### 2.4 实战：不用拆焊、**也不用串口输入**，把 r2/r3 刷进槽 1

这是 2026-12-10 真机验证过的那条路（`bootcmd` 钩子 → `recovery.scr` → `run update1`）。
前提只有一条：**U-Boot 的网口能起来**（串口里不能一直是 `Link TIMEOUT.`）。

1. 电脑网卡设 **192.168.100.2 / 255.255.255.0**，网线接板子的 LAN 口；
2. 建一个目录，放两个文件（**名字必须是这样**）：
   ```
   recovery.scr   ← 复制 firmware/recovery-flash.scr（内容：run update1）
   puma5_ubfi     ← 复制 firmware/puma5_ubfi-1.0.6.15-r5.bin（3,140,608 字节）
                    （r2~r5 尺寸完全一样，换哪个就把哪个拷过来改名；当前推荐 r5）
   ```
3. 起服务器：`python3 tools/tftp_server.py --dir . --port 69`；
4. **重启板子**：拔插电源，或者用它现在还开着的原厂网页点 "Restart Cable Modem"；
5. 盯串口，正常会一路看到：
   ```
   Link TIMEOUT.                       ← 若仍是这行，说明网口没链上，跳到下面"失败了怎么办"
   TFTP from server 192.168.100.2; our IP address is 192.168.100.1
   Filename 'recovery.scr'.
   ...
   ## Executing script at 80000100
   *** recovery: flashing slot 1 from TFTP file puma5_ubfi ***
   Filename 'puma5_ubfi'.
   ...
   Bytes transferred = 3140608 (2fec00 hex)
   Erase Flash Sectors 48-59 in Bank # 1 ... done
   Copy to Flash... done
   Saving Environment to Flash... done          ← update1 里最后一步
   *** update1 finished, ACTIMAGE=1 ***
   *** ACTIMAGE = 1, will try to boot UBFI1 stored @0x48040000   ← 接着就启动新槽 1
   ```
   擦除+写入大约 1 分钟，中间串口会安静，**别断电**。
6. 起来以后：浏览器 `http://192.168.100.1/` 应该是**我们自己的控制台**（不再是 SURFboard 界面；r3 起 `/` 不再 404，r4 起串口安静并直接给 `#`，见固件说明 0.7/0.8），
   `http://192.168.100.1/cgi-bin/diag` 是纯文本诊断页（里面有串口 rx/tx 计数，用来判断"能看不能输"）。

**失败了怎么办**

| 现象 | 含义 / 处理 |
|---|---|
| 串口仍是 `Link TIMEOUT.`，没有 `TFTP from server ...` | U-Boot 的网口没链上（PHY/网线/交换机）。换网线、直连电脑、确认电脑网卡是 100M 而不是 1G 强制；仍不行就只能走串口 shell（先把 RX 修好）或再拆焊 |
| `TFTP error: 'File not found'` | 文件名不是 `recovery.scr` / `puma5_ubfi`，或 TFTP 目录选错 |
| `Retry count exceeded` | 电脑不在 `192.168.100.2`，或防火墙挡了 UDP 69 |
| 写了但起不来 | 槽 2 的原厂 1.0.6.12 还在：TFTP 目录里放 `recovery-revert` 那类脚本，或用 `firmware/recovery.scr` 里提示的 `setenv ACTIMAGE 2; saveenv; reset` |

> 下面第 3～9 节是"**如果侥幸进到了 `=>` 提示符**"才用得上的流程（TFTP 只写槽 1，最快最稳）。
> 进不去就用 2.2，写完的效果和第 4～6 节完全一样。

---

**（以下接第 3 节）进到提示符后先确认一下环境：**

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
上电 → 进到 => 提示符（第 2 节：本机大概率进不去）
=> setenv ACTIMAGE 2
=> saveenv
=> reset
```

就从槽 2 启动，机器回到原厂状态（网页恢复成 Motorola 蓝界面）。
想再试槽 1：`setenv ACTIMAGE 1; saveenv; reset`。

**但如果第 2 节进不去（本机的正常情况）**，就没有命令行可用，回滚只剩两条：

* **夹子在线写**（第 2.2 节）：把当初读出来的 `backup.bin`（或 `SB6120.bin`）整片写回去，
  `ACTIMAGE` 就在 env 里，跟着一起恢复成原始值；
* 或者只把 env1 区（`0x20000-0x2FFFF`）恢复：`flashrom ... -i env1:...`，槽内容不动也能切回槽 2。

别再依赖"上电按任意键切槽"——这台机器不存在那个时机。

---

## 8. 故障排查

| 现象 | 原因 / 处理 |
|---|---|
| 上电后**根本看不到** `Hit any key` / 按什么都没反应 | 正常现象，本机没有中断点（第 2 节）。走 2.1 试空格，不行就 2.2 夹子在线写 |
| `flashrom` 读出全 `FF`/全 `00`、或识别不到芯片 | 夹子没压紧 / SoC 抢总线。按 `docs/hardware.md` §2.2 把 ISP 点 R362 对地短接，或按住复位，再试 |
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
