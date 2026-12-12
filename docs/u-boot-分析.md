# 原厂 U-Boot 分析：为什么进不去、能不能换

> 结论先写：**"换成现代 U-Boot" 做不到**（没有移植、没有源码）；**"让现在这套能中断" 也做不到现成改法**
> —— 厂商把整个交互 shell 从二进制里裁掉了，要恢复必须往镜像里注入代码。
> 本文是 2026-12-09 对 `SB6120.bin` 的 0x0–0x20000（128 KB）做的静态分析记录。

---

## 1. 镜像基本情况

| 项 | 值 |
| --- | --- |
| 区段 | `0x000000–0x020000`（128 KB，U-Boot 分区） |
| 有效字节 | 106,797 非 `0xFF`（尾部 `0x1AA24–0x1FFFF` 是 **21,980 字节连续空洞**） |
| 装载地址 | **`0x81FC0000`**（由 banner 字符串 `0x81FD4AF8` 反推：`0x14AF8` 是文件内偏移） |
| 版本串 | `U-Boot 1.2.0 (Apr  3 2008 - 14:23:32)` + `PSPU-Boot 1.0.0.4m1`，**同一二进制**（两个字符串紧挨着） |
| 内嵌默认 env | 里面是 **TI 参考板**的布局：`root=/dev/mtdblock5 mtdparts=physmap-flash.0:512k(U-Boot)ro,256K(env1),…`，与本机（`0x20000` env / `0x40000` UBFI1）不同 → 这份 U-Boot 是从参考板移植过来的 |

命令表是**齐全**的（说明没有被裁剪功能，只是没有入口）：
`go / md / mw / setenv / saveenv / printenv / tftpboot / autoscr / itest / protect / erase /
cp.b / imi / run / sleep / echo / reset / help / eval / bdinfo / coninfo / bootm / bootd`。

---

## 2. 关键发现：`main_loop` 里没有交互循环

`main_loop` 位于 **`0x81FC4B0C`**（文件偏移 `0x4AF8+0x14 = 0x4B0C`），反汇编：

```
0x81fc4b0c: push {r4, r5, lr}
0x81fc4b10: ldr  r1, [pc, #0x5c]
0x81fc4b14: ldr  r0, [pc, #0x5c]
0x81fc4b18: bl   #0x81fc8ec0          ; setenv?/copy
0x81fc4b1c: bl   #0x81fcba54
0x81fc4b20: ldr  r0, [pc, #0x54]      ; "bootdelay"  (0x81FD5CC4)
0x81fc4b24: bl   #0x81fc8940          ; getenv("bootdelay")
0x81fc4b28: cmp  r0, #0
0x81fc4b2c: beq  0x81fc4b3c
0x81fc4b30: mov  r1, #0
0x81fc4b34: mov  r2, #0xa             ; 十进制
0x81fc4b38: bl   #0x81fcee64          ; simple_strtol(s, NULL, 10)
0x81fc4b3c: ldr  r0, [pc, #0x3c]      ; "bootcmd"    (0x81FD5CD0)
0x81fc4b40: bl   #0x81fc8940          ; getenv("bootcmd")
0x81fc4b44: subs r5, r0, #0
0x81fc4b48: beq  0x81fc4b6c
0x81fc4b4c: mov  r0, #1
0x81fc4b50: bl   #0x81fc9948          ; （控制台/ctrlc 相关，见 §4 未知项）
0x81fc4b54: mov  r1, #3
0x81fc4b58: mov  r4, r0
0x81fc4b5c: mov  r0, r5
0x81fc4b60: bl   #0x81fccc9c          ; run_command(bootcmd, flag=3)
0x81fc4b64: mov  r0, r4
0x81fc4b68: bl   #0x81fc9948
0x81fc4b6c: bl   #0x81fccc54
0x81fc4b70: b    0x81fc4b70          ; ← 死循环，永远不会进 shell
```

对照 U-Boot 1.2.0 原版：

```c
s = getenv("bootcmd");
if (bootdelay >= 0 && s && !abortboot(bootdelay))     // ← 这一行整个没有了
        run_command(s, 0);
for (;;) { len = readline(CFG_PROMPT); ... }          // ← 也没有了
```

三处被抹掉的东西：

1. **`abortboot()` 调用**（读按键、打印 `Hit any key to stop autoboot: N`）—— 所以 `bootdelay=5`
   形同虚设，任何键都没用；
2. **`readline` 主循环** —— 所以即使停下来也没有 `=>` 提示符；
3. `=> ` 这个字符串**还在**（文件偏移 `0x184FC`，VA `0x81FD84FC`），但**全镜像没有任何指令引用它**
   （扫遍 `0x0–0x14A00` 的 `ldr rX, [pc, #imm]`，命中 0 次）→ 它是**死数据**，是裁代码时留下的残骸。

这就解释了真机现象：`Err: serial` 之后直接 `*** ACTIMAGE = 2`，没有倒计时、按什么都没反应。

---

## 3. 为什么"换现代 U-Boot"不成立

| 障碍 | 说明 |
| --- | --- |
| **没有上游移植** | 主线 U-Boot 从来没有 TI Puma5 / TNETC550 这块板。GitHub 搜 `puma5`、`TNETC550` 只有机械臂 PUMA560，没有任何 bootloader 代码 |
| **这份 U-Boot 不是"标准 U-Boot"** | 里面带着 TI 自己写的 SPI flash 驱动（`setup_spi_xfer`、`sf_write_enable`、`sf_read_status`、`sf_erase_sector`、`flash_real_protect`、`Spansion Serial Flash FLASH_S25FL064A`），以及 `PSPU-Boot` 这一层；上电到 DRAM 可用这一段就在这 128 KB 里 |
| **DDR 初始化没有资料** | Puma5 的 DDR/PSPU 初始化是 TI 私有序列，公开渠道没有源码或寄存器表。现代 U-Boot 就算能编出来，也起不来 DRAM |
| **内核是按它定制的** | 2.6.18_pro500、`machine: puma5`、`bootargs` 由它拼（`root=/dev/mtdblock6 mtdparts=spansion:…`）。换掉等于同时重做分区传递与 ATAG，缺一个就开不了机 |

---

## 4. 如果一定要"能中断"，唯一的做法是往这份二进制里注入代码

可行但没做完，下面是已经查清的部分和缺口：

**已有条件**

- 有 21,980 字节连续空洞（`0x1AA24–0x1FFFF`，VA `0x81FDAA24`）可以放代码；
- `run_command` 地址已确认（`0x81FCCC9C`），`printf` 在用（字符串遍地），`getenv` = `0x81FC8940`，
  `simple_strtol` = `0x81FCEE64`；
- `main_loop` 末尾的 `b .`（`0x81FC4B70`）正好是一个天然的补丁点：改成 `bl <注入的循环>` 即可。

**缺口（这就是为什么还不能出货）**

1. 串口读字符的入口没定位（`tstc`/`getc`，或 `stdio_devices` 里的 `getc` 函数指针）；
2. `readline` 应该**不在**镜像里（没人引用 `=> `），需要自己写行编辑：`getc` → 退格/回车 → `run_command`；
3. 不知道 `PSPU-Boot` 这一层是否有对 U-Boot 区的完整性校验（`PSPU` 这个名字本身就暗示可能有），
   如果校验，打完补丁会直接起不来；
4. 补丁必须落在 128 KB 内、且不能覆盖 `0x20000` 起的 env。

**风险与兜底**：改坏了这台机器只会停在 U-Boot 里不动（不会更坏），恢复手段是
**SPI 编程器重写整片** —— 你手里有，所以可以试。

---

## 5. 建议的推进顺序

1. **先要 8 MB 整片 dump**（含本机 nvram），把"能开机 + 保留证书"这条底线做出来；
2. 在这个前提下再改 U-Boot：每次只改 4 字节（`b .` → `bl`），配合编程器逐次试；
3. 真要让 U-Boot 好用到"能刷机、能 TFTP、能 md/mw"，第 1 步注入成功之后剩下的就是把
   命令表接出来 —— 难度远低于第 1 步。
