#!/usr/bin/env python3
"""
在 PC 上跑一个 ARM 大端静态 ELF，抓到第一条「非法指令」的位置。

用途：真机上 `dropbear-new` / `dropbearkey-new` 一执行就 `Illegal instruction`，
静态扫描分不清「指令」和「字面量池」，所以直接把程序放到 Unicorn 里跑：
遇到非法指令就停下，打印 PC 和前后字节，再用 capstone 反汇编出来。

    ./emu_probe.py device/bin/dropbearkey -t rsa -f /var/tmp/k

⚠ 现状（2026-12-09）：能加载、能跑 syscall，但对 musl 静态程序还**不够忠实** ——
   本机没有真实内核的 auxv/kuser 语义，跑 dropbearkey 会在 TLS 初始化之后跳进
   .bss（伪故障）。所以它现在只能用来抓「一启动就非法」这类简单情况，不能拿它的
   结论当真机结论。真机上 dropbear 的 SIGILL 仍未定位，见
   docs/替换原厂组件-操作手册.md §4。
"""
import struct
import sys

import capstone
from unicorn import (Uc, UcError, UC_ARCH_ARM, UC_MODE_ARM, UC_MODE_BIG_ENDIAN,
                     UC_HOOK_INTR, UC_HOOK_INSN_INVALID)
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_R7, UC_ARM_REG_SP,
                               UC_ARM_REG_PC, UC_ARM_REG_LR)

STACK = 0x7F000000
STACK_SZ = 1 << 20
SCRATCH = 0x6F000000          # phra、字符串、auxv
KUSER = 0xFFFF0000
BRK_START = 0x50000000

ENOENT, ENOSYS, EINVAL = 2, 38, 22


class Probe:
    def __init__(self, path, verbose=False):
        self.verbose = verbose
        self.out = bytearray()
        self.tls = 0
        self.brk = BRK_START
        d = open(path, "rb").read()
        (ident, etype, mach, ver, self.entry, phoff, shoff, flags,
         ehsize, phentsize, phnum) = struct.unpack(">16sHHIIIIIHHHHHH", d[:52])[:11]
        assert ident[:4] == b"\x7fELF" and ident[5] == 2, "需要 32 位大端 ELF"
        assert mach == 40, "不是 ARM"
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_ARM | UC_MODE_BIG_ENDIAN)
        self.phdrs = []
        for i in range(phnum):
            o = phoff + i * phentsize
            t, off, va, pa, fsz, msz, fl, al = struct.unpack(">8I", d[o:o + 32])
            self.phdrs.append((t, off, va, pa, fsz, msz, fl, al))
            if t != 1:
                continue
            page = va & ~0xFFF
            end = (va + msz + 0xFFF) & ~0xFFF
            self.uc.mem_map(page, max(end - page, 0x1000))
            if fsz:
                self.uc.mem_write(va, d[off:off + fsz])
        self.d = d
        self.uc.mem_map(STACK, STACK_SZ)
        self.uc.mem_map(SCRATCH, 0x100000)
        self.uc.mem_map(BRK_START, 8 << 20)      # 给 malloc 一块真的内存
        self._kuser()
        self.uc.hook_add(UC_HOOK_INTR, self._intr)
        self.uc.hook_add(UC_HOOK_INSN_INVALID, self._invalid)

    # ---- kuser 页：musl 在 ARMv5 上靠 0xffff0fe0 取 TLS ----
    def _kuser(self):
        self.uc.mem_map(KUSER, 0x1000)
        # 0xffff0fe0: ldr r0,[pc]  -> 读 0xffff0fe8 ; 0xffff0fe4: bx lr
        self.uc.mem_write(0xFFFF0FE0, struct.pack(">III", 0xE59F0000, 0xE12FFF1E, 0))
        self.uc.mem_write(0xFFFF0FFC, struct.pack(">I", 5))

    def _invalid(self, uc, user_data):
        pc = uc.reg_read(UC_ARM_REG_PC)
        word = struct.unpack(">I", bytes(uc.mem_read(pc, 4)))[0]
        print(f"\n>>> 非法指令 @ pc=0x{pc:08x}  字=0x{word:08x}")
        md = capstone.Cs(capstone.CS_ARCH_ARM,
                         capstone.CS_MODE_ARM | capstone.CS_MODE_BIG_ENDIAN)
        lo = pc - 24
        try:
            raw = bytes(uc.mem_read(lo, 64))
        except UcError:
            raw = b""
        for ins in md.disasm(raw, lo):
            mark = " <==" if ins.address == pc else ""
            print(f"    0x{ins.address:08x}: {ins.mnemonic:8s} {ins.op_str}{mark}")
        self.fault = (pc, word)
        uc.emu_stop()

    # ---- syscall ----
    def _intr(self, uc, intno, user_data):
        if intno != 2:
            return
        nr = uc.reg_read(UC_ARM_REG_R7)
        a0, a1, a2, a3 = (uc.reg_read(r) for r in
                          (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
        ret = self._sys(nr, a0, a1, a2, a3)
        if self.verbose:
            print(f"  sys {nr:#x}({a0:#x},{a1:#x},{a2:#x}) -> {ret}")
        if ret is None:
            uc.emu_stop()
            return
        uc.reg_write(UC_ARM_REG_R0, ret & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_PC) + 4)

    def cstr(self, a, limit=256):
        out = bytearray()
        for i in range(limit):
            b = self.uc.mem_read(a + i, 1)[0]
            if b == 0:
                break
            out.append(b)
        return out.decode("latin1")

    def alloc(self, data, align=16):
        p = self.heap = getattr(self, "heap", SCRATCH + 0x80000)
        self.heap = (p + len(data) + align) & ~(align - 1)
        self.uc.mem_write(p, data)
        return p

    def _sys(self, nr, a0, a1, a2, a3):
        uc = self.uc
        if nr in (1, 248):                       # exit / exit_group
            self.exit_code = a0
            return None
        if nr == 4:                              # write
            self.out += bytes(uc.mem_read(a0, a1))
            return a1
        if nr == 3:                              # read
            return 0
        if nr == 5:                              # open
            p = self.cstr(a0)
            if p in ("/dev/urandom", "/dev/random", "/dev/null"):
                return 3
            return -ENOENT
        if nr == 6:                              # close
            return 0
        if nr == 19:                             # lseek
            return 0
        if nr == 45:                             # brk
            if a0 and a0 > self.brk:
                self.brk = (a0 + 0xFFF) & ~0xFFF
            return self.brk
        if nr == 192:                            # mmap2
            ln = (a1 + 0xFFF) & ~0xFFF
            p = getattr(self, "mmap_at", BRK_START + 0x2000000)
            try:
                uc.mem_map(p, ln)
            except UcError:
                p += ln
                uc.mem_map(p, ln)
            self.mmap_at = p + ln
            return p
        if nr == 384:                            # getrandom
            for i in range(a1):
                uc.mem_write(a0 + i, bytes([(i * 37 + 11) & 0xFF]))
            return a1
        if nr == 0x0F0005:                       # ARM set_tls
            self.tls = a0
            # kuser 的 get_tls 读 0xffff0fe8 那个字，必须同步更新
            uc.mem_write(0xFFFF0FE8, struct.pack(">I", a0))
            return 0
        if nr == 0x0F0002:                       # cacheflush
            return 0
        if nr == 122:                            # uname
            uc.mem_write(a0, b"Linux".ljust(65, b"\0") + b"0".ljust(65, b"\0"))
            return 0
        if nr == 256:                            # set_tid_address
            return 1
        if nr in (20, 199, 200, 224):            # getpid/getuid/gid/tid
            return 1
        if nr in (78, 0x0F0000):                 # gettimeofday
            uc.mem_write(a0, struct.pack(">II", 1767000000, 0))
            return 0
        if nr in (33,):                          # access
            return 0 if self.cstr(a0) in ("/dev/null", "/dev/urandom") else -ENOENT
        if nr == 240:                            # futex
            return 0
        if nr == 67:                             # rt_sigaction
            return 0
        if nr in (106, 108, 195, 197):           # stat 家族：假装成功
            return 0
        if nr == 54:                             # ioctl
            return 0
        return -ENOSYS

    def run(self, argv):
        sp = STACK + STACK_SZ - 0x10000
        bases = []
        strs = []
        for a in argv:
            bases.append(self.alloc(a.encode() + b"\0", 4))
        env = self.alloc(b"PATH=/bin:/sbin:/usr/bin:/usr/sbin\0", 4)
        phdr_copy = self.alloc(b"".join(
            struct.pack(">8I", *p) for p in self.phdrs), 4)
        aux = [(6, 4096), (16, 0x197), (3, phdr_copy), (4, 32),
               (5, len(self.phdrs)), (0, 0)]
        p = sp
        words = [len(argv)] + bases + [0, env, 0]
        for k, v in aux:
            words += [k, v]
        for i, w in enumerate(words):
            self.uc.mem_write(p + 4 * i, struct.pack(">I", w))
        self.uc.reg_write(UC_ARM_REG_SP, p)
        self.uc.reg_write(UC_ARM_REG_LR, 0)
        self.fault = None
        self.exit_code = None
        pc = self.entry
        try:
            self.uc.emu_start(pc, 0, count=2000000)
        except UcError as e:
            print(f"[unicorn] {e} @ pc=0x{self.uc.reg_read(UC_ARM_REG_PC):08x}")
        return self.exit_code, bytes(self.out), self.fault


def main():
    argv = sys.argv[1:]
    if not argv:
        raise SystemExit("用法: emu_probe.py <elf> [args...]")
    pr = Probe(argv[0], verbose="-v" in argv)
    code, out, fault = pr.run([a for a in argv if a != "-v"])
    if out:
        print("---- 输出 ----")
        print(out.decode("latin1", "replace"))
    print(f"exit={code}  fault={fault}")


if __name__ == "__main__":
    main()
