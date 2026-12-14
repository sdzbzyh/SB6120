# 工具说明（本仓库的工具）

所有工具只依赖 Python 3 标准库（`lzma` 模块），无第三方包，Linux/macOS/Windows 都能跑。

| 工具 | 作用 | 状态 |
|---|---|---|
| `tools/ubfi_tool.py` | 拆/查/打包 TI UBFI（两层 uImage + 长度表 + kernel + rootfs） | 已验证：拆→打包与原厂**逐字节一致** |
| `tools/sqfs3_extract.py` | 解 SquashFS 3.1（大端、每块 LZMA、magic 被改成 `qshs`） | 已验证：解出 402 个 inode |
| `tools/sqfs3_pack.py` | **重打包**同格式 SquashFS（分析用） | pack→extract 往返一致，但**内核挂不上**，见下 |
| `tools/build-mksquashfs.sh` | 编译内核同款 squashfs 3.3 + sqlzma LZMA 参考实现 | 官方源码，正式镜像用它 |
| `tools/build_rootfs_sqfs.py` | 还原设备节点 + `-be` 打包 + 钉死 `mkfs_time` | 正式镜像的 rootfs 就是它打的 |
| `device/src/sbflash.c` | 设备端/PC 端镜像校验与 MTD 擦写 | 校验逻辑已在 PC 上验证 |
| `tools/build_busybox_armeb.sh` | 用 zig 交叉编译现代 busybox（armeb **BE32** 静态） | 已产出 609 KB 二进制，**待真机验跑** |

---

## 0. `build_busybox_armeb.sh`（补全 busybox）

板子自带的 busybox 1.15.2 缺 `sed awk find head tail wc xargs nc httpd` 等一大批 applet。
这份现代 busybox 用 **zig**（自带 LLVM + musl 源码）交叉编译，产物
`device/bin/busybox-musl`：**609 KB 原始 / 313 KB gzip**，静态、无动态解释器。

```sh
pip install ziglang                       # 提供 zig 0.17
./tools/build_busybox_armeb.sh /tmp/bb    # 克隆 mirror/busybox 371fe9f + 打补丁 + 编译 + 自检
```

### ★ BE32 陷阱（真机 `Illegal instruction` 的根因）

这台机器的用户态是 **BE32**：指令也按大端存放。证据是工厂二进制 `e_flags=0x04000002`、
`.text` 开头 `e9 2d 40 10`（`push {r4,lr}`）。

而 zig 链接 `armeb-linux-*` 时会打上 `EF_ARM_BE8` 并**把指令流改成小端存放**（BE8），
数据仍是大端 —— 于是第一条指令就 SIGILL。第一次真机测试就是这样死的：

| | 工厂 busybox | 第一版（zig 直接链接） | 现在 |
|---|---|---|---|
| `.text` 开头 | `e9 2d 40 10` | `00 b0 a0 e3`（字节反了） | `e3 a0 b0 00` |
| `e_flags` | `0x04000002` | `0x05800200`（含 BE8 位） | `0x05000200` |

**做法**：编译仍用 `zig cc`（目标文件里的指令本来就是 BE32），**链接改用 `zig ld.lld`
且不加 `--be8`**；musl 的 `crt1.o / libc.a / libcompiler_rt.a / libzigc.a` 从 zig 缓存里
挑出 ARM 大端的那几份，用 `--start-group` 包住（musl 的 libc.a 需要多轮扫描，
`frexpl` 在 `libzigc.a` 里）。

### 其它三处补丁

`scripts/trylink` 里的 `--warn-common` / `-Map` / `--verbose` 是 GNU ld 专有参数、lld 不认；
`.config` 里关掉 `CONFIG_SHA1_HWACCEL` / `CONFIG_SHA256_HWACCEL`（x86 SHA-NI 代码交叉编译时
报未定义符号）和 `CONFIG_TC`（musl 头缺 CBQ 常量）；`SKIP_STRIP=y`（宿主 strip 不认 ARM 大端 ELF）。

`tools/busybox-armeb.config` 是实测可用的最小配置（109 个 applet，含 `sed awk find
grep httpd nc tftpd crond syslogd less vi diff patch md5sum sha256sum`），有意关掉了
`ash/hush`（板子上已有 shell）和 `iproute/mdev`。

### ★ TLS 陷阱（真机 `Segmentation fault` 的根因，比 BE32 更隐蔽）

真机现象：二进制能启动、能打印，但只要一碰 `errno` 就 SIGSEGV。用 `probe2` 定位到
`open()` 成功（`fd=3`）后读 `errno` 的瞬间崩溃 —— musl 的 `errno` 是 `*(TP+off)`。

`probe3` / `probe5` 的三次真机探测（`device/src/probe5-hwcap.c`，只用 `write()`，不碰 errno）：

| 探针 | 真机结果 | 含义 |
|---|---|---|
| `AT_HWCAP`（读 `/proc/self/auxv`） | `0x197`，bit15 = **0** | 内核**如实**上报：没有 HWCAP_TLS |
| kuser 版本字 `0xffff0ffc` | `3` | kuser 页是 v3，`__kuser_cmpxchg` 可用 |
| `mrc p15,0,r0,c13,c0,3`（TPIDRURO） | 永远 `0x0` | TLS 寄存器读不到值 |
| `svc 0xf0005`（set_tls） | 返回 `0`（成功） | 内核「假装」设置成功 |
| `__kuser_get_tls`(0xffff0fe0) | `0x31054` | **老式 kuser TLS 才是唯一可用的** |
| 随后读 `errno` | `Segmentation fault` | 崩在 `__errno_location` 里 |

即这颗内核处于 **TLS_REG 模拟模式**：TLS 只经 kuser helper 暴露，`TPIDRURO` 不能用。
旁证：工厂 `libuClibC-0.9.29.so` 的 `__aeabi_read_tp` 就两条指令
`mvn r0,#0xf000 / sub pc,r0,#0x1f` —— 直接跳到 `0xffff0fe0`。

> ⚠ **勘误**：早前这里写过「HWCAP 是谎报的，bit15=1」。那是 **Qiling 模拟器**给出的
> auxv（`0xd7b81f`），不是真机。真机 `0x197` 的 bit15 是 0，内核没有撒谎。
> 之所以仍会崩，是因为崩的那条路根本不看 HWCAP。

**真正的根因**：`zig` 自带的 `libc.a` 是**按 ARMv6K+ 预编译好的成品**，里面
`arch/arm/pthread_arch.h` 走的是内联分支，`__errno_location` 被编成写死的

```
mrc p15,0,r0,c13,c0,3     ; ee1d0f70
sub r0,r0,#0x5c
bx  lr
```

（`device/bin/probe5` 里 `__errno_location@0x20c3c`、`__a_gettp_cp15@0x20e64` 均为如此。）
应用层加 `-mcpu` 只影响 busybox 自己的 `.o`，**改不了这个预编译的 `libc.a`**；链接期
覆盖 `__set_thread_area` 也没用——那条内联 `mrc` 根本不经过函数指针。两次真机实测都印证了：
`-mcpu=arm926ej_s` 单独上（625,504 B）→ SIGSEGV；再加 `__set_thread_area` 覆盖（621,520 B）→ 仍然 SIGSEGV。

**最终解法：musl 自己从源码编，`-mcpu=arm926ej_s`（ARMv5TE）。**

- 源码：`github.com/kraj/musl`，commit `77eea778…`（musl 1.2.6）
- 配置：`CC="zig cc -target armeb-linux-musleabi -mcpu=arm926ej_s"`、
  `./configure --prefix=$OUT/musl-armeb --disable-shared --enable-static`、`make ARCH=arm`
- 于是 `arch/arm/pthread_arch.h` 走 `__ARM_ARCH < 6` 分支：`__get_tp()` 变成
  `ldr r0,[pc]; ldr r0,[r0]; blx r0`（读 `__a_gettp_ptr`），`a_cas` 也退回
  `__a_cas_ptr`（运行期指向 kuser `cmpxchg`）。
- 运行期由 musl 自己的 `__set_thread_area()` 收尾：真机 `HWCAP_TLS = 0` → 走 `else` 分支，
  把 `__a_gettp_ptr/__a_cas_ptr/__a_barrier_ptr` 钉到
  `0xffff0fe0 / 0xffff0fc0 / 0xffff0fa0`，再发 `set_tls` 让内核记下 tp_value。
  **所以 `device/src/musl-armeb-kuser-tls.c` 那个覆盖对象现在已经不需要了**（保留在仓库里
  仅作记录，链接行里已移除）。
- `tools/build_busybox_armeb.sh` 已内置这一步（第 0.2 步，`MUSL_PREFIX` 可指向现成产物），
  脚本末尾自检会断言二进制里存在
  `ldr r0,[pc]; ldr r0,[r0]; blx r0; sub r0,r0,#0x5c` 这段 `__errno_location` 特征码，
  内联 `mrc` 一旦回潮，构建直接失败。
- 链接加 `--strip-all`：宿主 strip 不认 ARM 大端，但 lld 可以，顺带省下 ~1 MB 符号表。

产物：`device/bin/busybox-musl` = **501,164 B**（gzip -9 ≈ 275,556 B），
`e_flags=0x05000200`（BE32）。

> 附带发现：musl 的 `__a_cas_v7`（含 `dmb ish`/`ldrex`）仍然会被链进二进制，但真机上
> `__a_cas_ptr` 指向 kuser `cmpxchg`，那段代码**永不执行**，对 ARM1176 无害。
> 反过来，在 **Qiling 里会误报 `UC_ERR_INSN_INVALID`**——因为 Qiling 的 auxv 声称
> HWCAP_TLS=1，musl 于是选了 v7 原子操作，而模拟器不认 `dmb`。别拿 Qiling 的
> TLS/HWCAP 行为当判据。

### ★ 坑 4：clang + ARM 会把 busybox 的「const 指针 hack」编译成先读后写

真机表现（r29，第一条真实可用的 armeb busybox）：`echo` / `sed` / `ls` / `uname` /
`wc` / `sort` / `printf` 全部正常，但 **`awk` 和 `httpd` 一进 `main` 就 SIGSEGV**。
`probe6` 证明 musl 的基础函数（malloc/mmap/fork/vfork/strtod/pow/socket/setjmp/
qsort/regex/opendir/大栈帧/深递归）全都没问题；ARM 2.6.18 又不会给用户态段错误
打印 PC，于是用 `probe7`（ptrace 抓现场）拿到：

```
awk:   PC=0x0003152c  (awk_main+0x30)
httpd: PC=0x00059f5c  (httpd_main+0x28)
```

反汇编两条指令，都是同一个形状 —— `str rX,[rY]`，其中 `rY` 是**刚被读出来的 NULL**：

```
ldr  sb, [pc, #0x4d8]   ; sb = &ptr_to_globals
add  r0, r0, #0x88      ; xzalloc 的返回值 + sizeof(G1)
ldr  ???, [sb]          ; ← 先读 ptr_to_globals（此刻还是 0）
str  r0, [sb]           ; 再把新指针写进去
str  r0, [sb=0, #0x84]  ; ← 往地址 0x84 写 → SIGSEGV
```

源头在 `include/libbb.h`：`ptr_to_globals` 被声明成 **const 指针**（让 gcc 优化得
更好），再靠 `not_const_pp()` 里的一段内联汇编「骗过」编译器去写它。clang 的 ARM
后端不买账：它认为那个 store 落到未知地址，于是把后面 `G.xxx` 需要的
`ptr_to_globals` 的 load 提到了 store 之前 —— 用上了旧值（NULL）。

上游给的正解就写在 `libbb.h` 的注释里：**用 `-DBB_GLOBAL_CONST=` 关掉这个优化**
（`CONFIG_EXTRA_CFLAGS="-DBB_GLOBAL_CONST="`）；构建脚本另外把
`#if defined(__clang_major__) && __clang_major__ >= 9` 两处（`include/libbb.h`、
`libbb/const_hack.c`）都改成 `#if 0`，让代码退化成最朴素的
`*(void**)pptr = v; barrier();`。

代价：`ptr_to_globals` 不能再被编译器 CSE，二进制大约 +3.5 KB（542,988 → 546,516）。
收益：`awk` / `httpd` 正常。

> 这类「看起来无害的指令上收到 SIGSEGV」的现场，**PC 往往不是真正出错的那条**：
> clang 把 load 提前之后，出错的是后面那条 store，而 PC/LR 反映的是被打乱的顺序。
> 所以拿到 PC 后一定要把前后十几条指令都反汇编出来看，别只盯着那一条。

### ★ 文件名陷阱（真机 `bbx: applet not found`）

busybox 靠 **argv[0] 的前缀**决定怎么跑：`is_prefixed_with(name, "busybox")` 成立才把
argv[1] 当 applet；否则它把**自己的文件名**当 applet 名去查表。所以文件叫 `bbx` 时
`bbx echo ok` 会去找名叫 "bbx" 的 applet，然后报 `bbx: applet not found`。
放成 `busybox` / `busybox-musl`（前缀匹配）就正常。真机已验证。

### 状态

| 项 | 结果 |
|---|---|
| 构建 | 可复现；脚本末尾自检 `e_flags` 不含 `0x00800000`（BE8） |
| 真机执行 | ✅ 能跑（BE32 + 源码自编 musl 的 kuser TLS，见上面两个坑） |
| CPU 实测 | `cat /proc/cpuinfo`：`ARMv6-compatible rev 4 (v6b)`、`CPU part 0xb76` = **ARM1176JZF-S**，`BogoMIPS 399.76`，Features `swp half thumb fastmult edsp java` |
| applet 分发 | ✅（改名成 `busybox*` 之后） |

---

## 1. `ubfi_tool.py`

```
./tools/ubfi_tool.py info   <flash.bin> <offset>
./tools/ubfi_tool.py unpack <flash.bin> <offset> <outdir>
./tools/ubfi_tool.py pack   <script.txt> <zImage> <rootfs.sqfs> <out.bin> [mtime]
```

* `info`：打印两层 uImage 的头、长度表、kernel/rootfs 偏移与大小，并做 CRC 检查。
* `unpack`：把 `script.txt`（脚本镜像去掉 8 字节前缀后的正文）、`zImage`、`rootfs.sqfs` 写到目录。
* `pack`：用三份内容重新打一个 `puma5_ubfi`。**重算所有 CRC**，`mtime` 可选（固定可复现）。

示例：

```
$ ./tools/ubfi_tool.py info SB6120.bin 0x40000
=== UBFI @ 0x40000 ===
  uImage @0x0  name='Boot Script File' size=7216 ...
  uImage @0x1c70  name='Multi Image File' load=0x80a00000 ...
   kernel @0x1cbc size 778052
   rootfs @0xbfc00 size 2332672
```

槽位约束：一个 UBFI 不能超过 `0x3B0000`（3,866,624 B）。

---

## 2. `sqfs3_extract.py`

```
./tools/sqfs3_extract.py <image> <fs_offset> <fs_size> <outdir>
```

这个 squashfs 不是标准版，四处改动：

1. **magic 换成了 `qshs`**（`sqhs` 的高低 16 位互换），用来防止标准 unsquashfs 直接读；
2. **全部大端**（ARM BE 内核）；
3. **数据块和元数据块前面都有 13 字节 LZMA_alone 头**：`props=0x5d`（lc3 lp0 pb2）、
   `dict=0x20000`、`u64 原始长度`（小端）；
4. **元数据块再加 16 位 BE 长度字**（bit15 = 未压缩存放）。

所以标准 `unsquashfs` 和 `jefferson` 都读不了（`jefferson` 能读普通 LZMA squashfs，
但这里多了自定义头），必须用本工具。解出来的结果：

```
extracted: {'file': 280, 'symlink': 80, 'dev': 2, 'fifo': 0, 'bytes': 6652231}
```

设备节点写成占位文件：`dev/console.dev` 内容 `type=chr mode=0644 rdev=0x501`。

---

## 3. `sqfs3_pack.py`（分析用，**不要用来出正式镜像**）

```
./tools/sqfs3_pack.py <dir> <out.sqfs> [--mkfs-time SEC] [--block-size N] [--quiet]
```

生成与原厂结构相同的镜像：

* 大端、magic `qshs`、版本 3.1；
* 每个数据块（128 KiB）和元数据块（8 KiB）都带 13 字节 LZMA_alone 前缀；
* 不使用 fragment（原厂用 41 个 fragment 存文件尾巴，我们让每个文件尾巴单独成块，简单且内核同样支持）；
* 布局 `superblock(0x77) | 数据 | inode 表 | 目录表 | uid | gid`；
* `.dev` 占位文件会还原成字符/块设备 inode；
* 目录项用 4 字节打包格式（`offset:13 | type:3 | size:8 | inode:16`），每个目录项单独一个
  `dir_header`（`count=0` + 32 位基础 inode 号），这是 3.x 允许的合法形式；
* `--mkfs-time` 固定时间戳，同样输入 → 同样输出（可复现构建）。

### 往返验证（本仓库实测）

```
$ ./tools/sqfs3_pack.py extracted/rootfs-1.0.6.14 /tmp/test.sqfs --mkfs-time 1394099822
packed /tmp/test.sqfs: 402 inodes (280 files, 40 dirs), 2512885 bytes
        [data 2504851, inodes 3810, dirs 4097]

$ ./tools/sqfs3_extract.py /tmp/test.sqfs 0 2512885 /tmp/rt
extracted: {'file': 280, 'symlink': 80, 'dev': 2, 'fifo': 0, 'bytes': 6652231}

files orig 282 / roundtrip 282
missing: []   extra: []   content-diff: []
symlinks 80/80 mismatch []
```

打包后再用 `ubfi_tool.py pack` 装进 UBFI：3,298,293 字节，占槽位 85.3%，余量 568 KB。

> **真机结果（重要）**：用本打包器生成的 `sb6120-web-1.0.6.14.bin` 在真机上
> `No filesystem could mount root, tried: squashfs` → `Kernel panic ... unknown-block(31,6)`，
> 连一条 `SQUASHFS error:` 都没打出来。往返一致只证明 packer 和 extractor 互相自洽，
> 不能证明内核认可。正式镜像改用 `tools/build_rootfs_sqfs.py`（参考实现 mksquashfs 3.3
> + sqlzma，`-be`），见 `docs/固件说明-编程器版.md` 第 0 节。

---

## 4. `device/src/sbflash.c`

```
sbflash info                     # 打印 /proc/mtd
sbflash dump   <mtdnum> <out>    # 备份分区
sbflash verify <ubfi-file>       # uImage 头/数据 CRC + UBFI 长度表 + kernel/rootfs 格式
sbflash write  <mtdnum> <file>   # 擦除 → 写入 → 读回比对
sbflash recv   <mtdnum> < img    # 流式写入：stdin 边收边写 flash，只用 96 KB 内存（r31）
sbflash check  <mtdnum>          # 只读校验分区里已有的镜像（r31，和 recv 同一套校验）
sbflash settime <epoch>          # 设系统时间（r31；没有 RTC，HTTPS 需要）
sbflash tty [set]                # 读/修串口 termios
sbflash envget | envset k v | envunset k
sbflash www "<query string>" <method> <content-length>
```

**`recv` 的校验顺序**（全部流式，内存与镜像大小无关）：整段 CRC 的「收到 vs 读回」比对 →
multi image 载荷 CRC 对 uImage 头里的 `dcrc` → 两个 uImage 头 CRC → UBFI 长度表 →
squashfs 魔数。**任何一步失败都不会改 `ACTIMAGE`**，所以写坏的是「另一个槽」，开机
仍然落在原来那份上。

`recv`/`check` 的逻辑可以在 PC 上先验一遍（不需要真机、不碰 flash）：

```sh
./tools/test_sbflash_host.sh firmware/puma5_ubfi-1.0.6.15-r30.bin
#  1) check 正例   2) recv 往返逐字节一致
#  3) 载荷翻一个字节 -> 拒绝   4) 少传 100 字节 -> 拒绝
```

它把 `sbflash-fw.c` 里的 `sc4()`/`_start()` 剥掉、换成「`/dev/mtd3` = 普通文件」的宿主
实现，然后直接调 `do_check()`/`do_recv()`。

> **模拟器现在照真机的 mtd-abi 走**：`MEMGETINFO` 只认 `0x80184d01`
> （2.6.18 的 `sizeof(struct mtd_info_user)=24`），对老代码里流传的 `0x80044d01`
> 返回 `-EINVAL` —— r32 的 "真机 MEMGETINFO failed" 就是这么在 PC 上原样复现出来的。

更进一步：`tools/emu_sbflash.py` 用 Unicorn 跑**真正的 ARM 大端二进制**（擦除=写 `0xFF`，
8 MB 假 flash），所以连 erase/write 的 ioctl 用法、raw syscall 都覆盖到了：

```sh
# 造一个 8 MB 假 flash，把镜像放到槽 1（0x40000）
python3 -c "d=open('firmware/puma5_ubfi-1.0.6.15-r31.bin','rb').read(); b=bytearray(b'\xff'*0x800000); b[0x40000:0x40000+len(d)]=d; open('/tmp/flash8.bin','wb').write(b)"

python3 tools/emu_sbflash.py device/bin/sbflash check 3 --dump /tmp/flash8.bin
#   -> status=valid（crc_payload == uImage 里的 dcrc）

python3 tools/emu_sbflash.py device/bin/sbflash recv 3 firmware/puma5_ubfi-1.0.6.15-r31.bin
#   -> flash slice == image: True ; tail erased: True
#      crc_stream=<X> crc_flash=<X> ... status=valid
#   （<X> 应当等于构建时打印的槽 1 slice crc32，两条独立路径互相印证）

python3 tools/emu_sbflash.py device/bin/sbflash recv 3 <改了一个字节的镜像>
#   -> status=invalid  [exit=1]

# r95：整条“网页点写入”的链路（cmd=flash 读的是 /var/tmp/upload.bin，用 --upload-file 预置）
python3 tools/emu_sbflash.py device/bin/sbflash www "cmd=flash&slot=2" \
        --method POST --upload-file firmware/puma5_ubfi-1.0.6.15-r95-bball.bin --dump /tmp/dev.bin
#   -> verify: status=valid；erased 58 bar / wrote 39 bar；verify=ok status=written status=ok ok=1
#      env1/env2 ACTIMAGE 变 2；UBFI2 == uploaded image: True、UBFI1 未动
#   --dump 要给一份“当前真机”的镜像：槽 1 = 正在跑的版本、槽 2 = 另一个版本，ACTIMAGE 用
#   tools/env_tool.py set <dump> ACTIMAGE 1 -o <out> 改成 1（env 的 CRC 会被重算）
```

`sbflash` 自己用 zig 编（freestanding，无 libc）：

```sh
./device/src/build-fw.sh                 # -> device/bin/sbflash（自检 BE32）
```

`verify` 输出示例（在 PC 上用 x86 gcc 编译后对真镜像跑）：

```
script=Boot Script File
script_bytes=7208
multi=Multi Image File
multi_bytes=3290949
kernel=778052
rootfs=2512885
kernel_format=arm-zImage
rootfs_format=squashfs3-be-lzma
total=3298293
status=valid
```

`write` 会往 stdout 打进度：`erased N`（设备版每擦一块一行，r95 起；`device/src/sbflash.c`
这个宿主版一直是逐块） / `wrote N`（每读完一块 96 KB） / `verify=ok`，
所以网页那边能把进度留在日志里。**它不会自己改 `ACTIMAGE`**，切换由上层脚本/CGI 决定。

编译（设备端静态链接）：

```
cd device/src && CROSS_COMPILE=armeb-linux-uclibceabi- ./build.sh
```

没有 mtd 头文件时（PC 上验证逻辑用）：

```bash
mkdir -p /tmp/stub/mtd && cat > /tmp/stub/mtd/mtd-user.h <<'EOF'
typedef struct { unsigned int type,flags,size,erasesize,writesize,oobsize; } mtd_info_t;
struct erase_info_user { unsigned int start, length; };
#define MEMGETINFO 0x80044d01
#define MEMERASE   0x40084d02
EOF
gcc -O2 -I/tmp/stub -o sbflash device/src/sbflash.c
```

## 5. `mk_script_image.py` / `patch_bootcmd_hook.py`（U-Boot 侧的两个小工具）

本机的 U-Boot 没有可中断的自启动（见 `docs/uboot-烧录步骤.md` 第 2 节的反汇编证据），
所以"进命令行"只能靠**上电先跑一段网络脚本**。这两个工具就是为此写的。

`mk_script_image.py` 把纯文本脚本打包成 U-Boot 的 script uImage，格式与 UBFI1 里的出厂启动脚本
**完全一致**（64 字节 uImage 头，type=6 `IH_TYPE_SCRIPT`，os=5 / arch=7；负载是 legacy 格式
`u32 len | u32 0 | text`）：

```bash
python3 tools/mk_script_image.py firmware/recovery.txt firmware/recovery.scr --text
# wrote firmware/recovery.scr: 582 bytes (uImage 64 + script 518)
#   type=6 (script) os=5 arch=7 comp=0 load=0x0 ep=0x0
# --- script ---   （--text 会把解析回来的正文打一遍，用来确认往返一致）
```

`patch_bootcmd_hook.py` 在镜像的**两个 env 块**里把 `bootcmd` 改成
`if tftpboot 0x80000100 recovery.scr;then autoscr 0x80000100;fi;<原 bootcmd>`，
原值存进 `bootcmd_normal`；只动 env 区，U-Boot 代码/U BFI/nvram 一个字节都不碰，幂等：

```bash
python3 tools/patch_bootcmd_hook.py firmware/sb6120-web-1.0.6.15.bin            # 装
python3 tools/patch_bootcmd_hook.py firmware/sb6120-web-1.0.6.15.bin --remove   # 撤
```

现成的三个脚本：`firmware/recovery.scr`（只打印信息）、`firmware/recovery-flash.scr`
（`run update1` 从 TFTP 刷 1 号槽）、`firmware/recovery-revert.scr`（撤钩子）。

## 6. `build_device_firmware.sh`（一条命令出设备固件）

从原厂 `extracted/rootfs-1.0.6.14` + 本仓库 `device/` overlay 出整套产物：

```bash
ZINC=/usr/local/include/node ./tools/build-mksquashfs.sh      # 一次性，编参考 mksquashfs
VER=1.0.6.15-r3 ./tools/build_device_firmware.sh /tmp/b --install
```

它做六件事：装 overlay（`sbflash`、`/www`、`/cgi-bin/{api,diag,sh}`、`/etc/init.d/websrv`）→
**补回空目录**（见下）→ 改 `rcS`（启动 websrv+守护）→ 把 `docsis.pcd` 的
`RULE = MOTO_WEB` 设成 `ACTIVE = NO`（否则 pcd 会在 rcS 之后把原厂 web server 拉到 80 端口）→
`build_rootfs_sqfs.py` 打包 → `make_image.py` 合成整片 + `patch_bootcmd_hook.py` 装 TFTP 钩子 →
按 UBFI 长度表切出槽 1 的 3,140,608 字节切片。

**空目录的坑**：`/nvram`、`/proc`、`/sys`、`/var`、`/usr/www*`、`/usr/lib`、`/usr/share`
在原厂 rootfs 里是**空目录**，git 不保存空目录，所以从仓库里的解包树直接打包会缺它们——
`/nvram` 缺了 `rcS` 的 jffs2 mount 就失败（DOCSIS 证书读不到），`/proc` 缺了更严重。
脚本第 1.5 步会从 `SB6120.bin` 里解出原厂 rootfs 的目录骨架补回去，并打印目录数对比
（原厂 400 / 新树 400+）。
