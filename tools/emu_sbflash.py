#!/usr/bin/env python3
"""
Run the ARM (big-endian) sbflash binary under Unicorn, without a device.

Used to verify the freestanding build before it goes into a flash image: the
real ELF runs (its own instructions, its own syscall stubs) and the handful of
syscalls it uses are implemented against Python objects.

    python3 tools/emu_sbflash.py <elf> info
    python3 tools/emu_sbflash.py <elf> verify <image>
    python3 tools/emu_sbflash.py <elf> write <mtdnum> <image>
    python3 tools/emu_sbflash.py <elf> recv  <mtdnum> <image>   # 模拟 stdin 流式写入
    python3 tools/emu_sbflash.py <elf> check <mtdnum> [--dump flash.bin]
    python3 tools/emu_sbflash.py <elf> envget [--dump <flash.bin>]
    python3 tools/emu_sbflash.py <elf> envset <k> <v> [--dump <flash.bin>]

The flash is one 8 MB bytearray split into the SB6120 partitions (see PARTS);
/dev/mtdN maps to its slice, MEMERASE puts 0xFF back, so erase/write/read-back
behaves like real NOR flash.  `--dump` seeds the flash from a real dump so the
env tests run against the factory environment.
"""
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_MODE_BIG_ENDIAN, UC_HOOK_INTR
from unicorn.arm_const import (
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R7,
    UC_ARM_REG_SP, UC_ARM_REG_PC,
)

STACK_BASE = 0x7F000000
STACK_SIZE = 1 << 20
# 真机的 mtd-abi（2.6.18）里 MEMGETINFO 的命令字编着 sizeof(struct mtd_info_user)=24：
#   _IOR('M',1,24) = 0x80184D01。写成 0x80044D01（size=4）的客户端在真机上会 EINVAL
#   —— r31 的 "MEMGETINFO failed" 就是这么来的，所以这里照真机只认 24 字节那个。
MEMGETINFO = 0x80184D01
MEMGETINFO_WRONG = 0x80044D01
MEMERASE = 0x40084D02
FLASH_SIZE = 0x800000
ERASE = 0x10000

PARTS = {                       # mtdnum -> (offset, size, name)
    0: (0x000000, 0x020000, "U-Boot"),
    1: (0x020000, 0x010000, "env1"),
    2: (0x030000, 0x010000, "env2"),
    3: (0x040000, 0x3B0000, "UBFI1"),
    4: (0x3F0000, 0x3B0000, "UBFI2"),
    5: (0x3F0F18, 0x0C70E8, "Kernel"),
    6: (0x4B8000, 0x205400, "RootFileSystem"),
    7: (0x7B0000, 0x050000, "nvram"),
}

I2C_RDWR = 0x0707          # i2c-dev 的 ioctl（宏里不带 sizeof，所以只有 16 位）
I2C_M_RD = 1

SYS = {1: "exit", 3: "read", 4: "write", 5: "open", 6: "close", 19: "lseek", 54: "ioctl"}


class Emu:
    def __init__(self, elf_path, verbose=False, flash=None):
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_ARM | UC_MODE_BIG_ENDIAN)
        self.files = {}
        self.disk = {}           # writable pseudo files: path -> bytearray
        self.next_fd = 3
        self.stdout = bytearray()
        self.exit_code = None
        self.verbose = verbose
        self.flash = bytearray(flash if flash is not None else b"\xff" * FLASH_SIZE)
        self.image_path = "/image.bin"
        self.extra = {           # canned pseudo files for the web API tests
            "/proc/uptime": b"12345.67 4567.89\n",
            "/proc/meminfo": (b"MemTotal:        28540 kB\nMemFree:          8123 kB\n"
                              b"Buffers:           128 kB\n"),
            "/proc/version": (b"Linux version 2.6.18_pro500 (gcc 4.2.0) "
                              b"#1 Thu Mar 6 15:26:38 CST 2014\n"),
            "/etc/versions": b"VERSION=1.0.6.14\nBUILD=SCM03\n",
            "/var/log/messages": b"Jan  1 00:00:01 (none) syslog.info syslogd started\n",
            "/proc/avalanche/cpmac_link": (b"CPMAC devices = 1\n"
                                           b"eth0: Link State: UP    Phy 1, Speed = 1000, Duplex = Full\n"),
            "/sys/class/net/eth0/carrier": b"1\n",
        }
        self._i2c_setup()
        self._load(elf_path)
        self.uc.mem_map(STACK_BASE, STACK_SIZE)
        self.uc.reg_write(UC_ARM_REG_SP, STACK_BASE + STACK_SIZE - 0x1000)
        self.uc.hook_add(UC_HOOK_INTR, self._intr)

    # ---- ELF loading ----------------------------------------------------
    def _i2c_setup(self):
        """挂在总线 0 上的假器件：0x50 是一片 24C02（第 N 字节的值就是 N），
        0x1a 是一个只会 NACK 之外什么都没的寄存器器件。scan 应该正好看到 0x50。"""
        self.i2c_devs = {
            0x50: {"reg": 0, "mem": bytearray(i & 0xFF for i in range(256))},
            0x1a: {"reg": 0, "mem": bytearray(b"\x00" * 16)},
        }
        self.i2c_log = []

    def _i2c_xfer(self, ptr):
        """按 kernel 2.6.18 的 i2c_msg 布局（u16 addr/flags/len + ptr，12 字节）执行一次 I2C_RDWR"""
        msgs_p, nmsgs = struct.unpack(">II", bytes(self.uc.mem_read(ptr, 8)))
        for k in range(nmsgs):
            mp = msgs_p + k * 12
            addr, flags, ln = struct.unpack(">HHH", bytes(self.uc.mem_read(mp, 6)))
            buf = struct.unpack(">I", bytes(self.uc.mem_read(mp + 8, 4)))[0]
            addr &= 0x7F
            dev = self.i2c_devs.get(addr)
            if dev is None:
                self.i2c_log.append((addr, "NACK"))
                return -6                      # -ENXIO：器件没应答
            if flags & I2C_M_RD:
                data = bytes(dev["mem"][dev["reg"]:dev["reg"] + ln])
                data = (data + b"\x00" * ln)[:ln]
                self.uc.mem_write(buf, data)
                self.i2c_log.append((addr, "read reg=%#x -> %s"
                                     % (dev["reg"], data.hex())))
            else:
                w = bytes(self.uc.mem_read(buf, ln))
                if ln == 1:
                    dev["reg"] = w[0]          # 只写 1 字节 = 设置寄存器指针
                else:
                    dev["reg"] = w[0]
                    dev["mem"][w[0]:w[0] + ln - 1] = w[1:]
                self.i2c_log.append((addr, "write %s" % w.hex()))
        return 0

    def _load(self, path):
        d = open(path, "rb").read()
        assert d[:4] == b"\x7fELF" and d[5] == 2, "need a 32-bit big-endian ELF"
        (_, _, mach, _, self.entry, phoff, _, _, _, phentsize, phnum,
         _, _, _) = struct.unpack(">16sHHIIIIIHHHHHH", d[:52])
        assert mach == 40, "not ARM"
        mapped = set()
        for i in range(phnum):
            off = phoff + i * phentsize
            t, o, v, _, fsz, msz, _, _ = struct.unpack(">8I", d[off:off + 32])
            if t != 1:
                continue
            page = v & ~0xFFF
            end = (v + msz + 0xFFF) & ~0xFFF
            if page not in mapped:
                self.uc.mem_map(page, max(end - page, 0x1000))
                mapped.add(page)
            if fsz:
                self.uc.mem_write(v, d[o:o + fsz])
        if self.verbose:
            print("loaded %d pages, entry %#x" % (len(mapped), self.entry))

    # ---- helpers --------------------------------------------------------
    def rd(self, reg):
        return self.uc.reg_read(reg)

    def cstr(self, addr, limit=512):
        out = bytearray()
        while len(out) < limit:
            b = self.uc.mem_read(addr + len(out), 1)[0]
            if b == 0:
                break
            out.append(b)
        return out.decode("latin1")

    def _part_of(self, path):
        if path.startswith("/dev/mtd") and path[8:].isdigit():
            n = int(path[8:])
            if n in PARTS:
                return PARTS[n]
        return None

    def _fill(self, f, n):
        """return up to n bytes from the current file position"""
        if f["kind"] == "flash":
            start, size, _ = f["part"]
            pos = start + f["pos"]
            end = min(start + size, pos + n)
            chunk = bytes(self.flash[pos:end])
        else:
            chunk = bytes(f["data"][f["pos"]:f["pos"] + n])
        f["pos"] += len(chunk)
        return chunk

    # ---- syscalls -------------------------------------------------------
    def _intr(self, uc, intno, user_data):
        if intno != 2:
            return
        nr = self.rd(UC_ARM_REG_R7)
        a0, a1, a2 = self.rd(UC_ARM_REG_R0), self.rd(UC_ARM_REG_R1), self.rd(UC_ARM_REG_R2)
        ret = self._syscall(nr, a0, a1, a2)
        if self.verbose:
            print("  %s(%#x, %#x, %#x) -> %s" % (SYS.get(nr, nr), a0, a1, a2, ret))
        if ret is None:
            uc.emu_stop()
            return
        uc.reg_write(UC_ARM_REG_R0, ret & 0xFFFFFFFF)
        pc = self.rd(UC_ARM_REG_PC)
        try:
            word = struct.unpack(">I", bytes(uc.mem_read(pc, 4)))[0]
        except Exception:
            word = 0
        if (word & 0x0F000000) == 0x0F000000:        # still parked on "svc"
            pc += 4
        uc.reg_write(UC_ARM_REG_PC, pc)

    def _syscall(self, nr, a0, a1, a2):
        if nr == 1:
            self.exit_code = a0
            return None
        if nr == 5:                                   # open
            path = self.cstr(a0)
            if path == "/proc/mtd":
                lines = ["dev:    size   erasesize  name"]
                for n in sorted(PARTS):
                    off, size, name = PARTS[n]
                    lines.append('mtd%d: %08x %08x "%s"' % (n, size, ERASE, name))
                data = ("\n".join(lines) + "\n").encode()
                return self._open({"kind": "ro", "data": data, "pos": 0})
            if path in self.extra:
                return self._open({"kind": "ro", "data": self.extra[path], "pos": 0})
            if path.startswith("/var/tmp/") or path.startswith("/tmp/"):
                if path not in self.disk:
                    if a1 & 0o100:
                        self.disk[path] = bytearray()
                    else:
                        return -2
                elif a1 & 0o1000:
                    del self.disk[path][:]
                return self._open({"kind": "ro", "data": self.disk[path], "pos": 0})
            if path.startswith("/dev/i2c-") and path[9:].isdigit():
                return self._open({"kind": "i2c", "bus": int(path[9:]), "pos": 0})
            part = self._part_of(path)
            if part:
                return self._open({"kind": "flash", "part": part, "pos": 0})
            if path == self.image_path:
                return self._open({"kind": "ro", "data": self.extra["image"], "pos": 0})
            if path in self.extra:
                return self._open({"kind": "ro", "data": self.extra[path], "pos": 0})
            return -2
        if nr == 3:                                   # read
            f = self.files.get(a0)
            if not f:
                return -9
            chunk = self._fill(f, a2)
            self.uc.mem_write(a1, chunk)
            return len(chunk)
        if nr == 4:                                   # write
            data = bytes(self.uc.mem_read(a1, a2))
            if a0 in (1, 2):
                self.stdout += data
                return len(data)
            f = self.files.get(a0)
            if not f:
                return -9
            if f["kind"] == "flash":
                start = f["part"][0] + f["pos"]
                self.flash[start:start + len(data)] = data
            else:
                f["data"][f["pos"]:f["pos"] + len(data)] = data
            f["pos"] += len(data)
            return len(data)
        if nr == 6:                                   # close
            self.files.pop(a0, None)
            return 0
        if nr == 19:                                  # lseek
            f = self.files.get(a0)
            if not f:
                return -9
            size = f["part"][1] if f["kind"] == "flash" else len(f["data"])
            if a2 == 0:
                f["pos"] = a1
            elif a2 == 1:
                f["pos"] += a1
            else:
                f["pos"] = size + (a1 if a1 < 0x80000000 else a1 - 2 ** 32)
            return f["pos"]
        if nr == 54:                                  # ioctl
            f = self.files.get(a0)
            if not f:
                return -9
            if a1 == I2C_RDWR and f["kind"] == "i2c":
                return self._i2c_xfer(a2)
            if f["kind"] != "flash":
                return -25
            if a1 == MEMGETINFO_WRONG:
                return -22                                 # -EINVAL，和真机一样
            if a1 == MEMGETINFO:
                size = f["part"][1] if f["kind"] == "flash" else len(f["data"])
                self.uc.mem_write(a2, struct.pack(">B3xIIIII", 3, 0, size, ERASE, 0x100, 0x40))
                return 0
            if a1 == MEMERASE:
                start, length = struct.unpack(">II", bytes(self.uc.mem_read(a2, 8)))
                if f["kind"] == "flash":
                    base = f["part"][0]
                    self.flash[base + start:base + start + length] = b"\xff" * length
                return 0
            return -25
        return -38

    def _open(self, entry):
        fd = self.next_fd
        self.next_fd += 1
        self.files[fd] = entry
        return fd

    # ---- runner ---------------------------------------------------------
    def run(self, argv, image=b"", stdin=b""):
        self.stdout = bytearray()
        self.exit_code = None
        if image:
            self.extra["image"] = image
        if stdin:
            self.files[0] = {"kind": "ro", "data": bytearray(stdin), "pos": 0}
        sp = self.rd(UC_ARM_REG_SP)
        strp = sp + 0x200
        ptrs = []
        for a in argv:
            raw = a.encode() + b"\0"
            self.uc.mem_write(strp, raw)
            ptrs.append(strp)
            strp += len(raw) + 4
        self.uc.mem_write(sp, struct.pack(">I", len(argv)))
        for i, p in enumerate(ptrs):
            self.uc.mem_write(sp + 4 + 4 * i, struct.pack(">I", p))
        pc = self.entry
        for _ in range(100000):
            try:
                self.uc.emu_start(pc, 0, count=100000)
            except Exception as e:                    # noqa: BLE001
                raise SystemExit("emulation fault: %s (pc=%#x)" % (e, self.rd(UC_ARM_REG_PC)))
            if self.exit_code is not None:
                return self.exit_code, bytes(self.stdout)
            pc = self.rd(UC_ARM_REG_PC)
        raise SystemExit("emulation did not finish")


def load_flash(path):
    d = open(path, "rb").read()
    buf = bytearray(b"\xff" * FLASH_SIZE)
    buf[:len(d)] = d[:FLASH_SIZE]
    return buf


def main():
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    if len(a) < 2:
        raise SystemExit(__doc__)
    elf, cmd = a[0], a[1]
    dump = None
    if "--dump" in sys.argv:
        dump = sys.argv[sys.argv.index("--dump") + 1]
    flash = load_flash(dump) if dump else None
    verbose = "-v" in sys.argv

    if cmd == "info":
        e = Emu(elf, verbose=verbose, flash=flash)
        rc, out = e.run(["sbflash", "info"])
    elif cmd == "verify":
        img = a[2]
        e = Emu(elf, verbose=verbose, flash=flash)
        e.extra[img] = open(img, "rb").read()
        rc, out = e.run(["sbflash", "verify", img], image=e.extra[img])
    elif cmd == "write":
        num, img = a[2], a[3]
        data = open(img, "rb").read()
        e = Emu(elf, verbose=verbose, flash=flash)
        e.extra[img] = data
        rc, out = e.run(["sbflash", "write", num, img], image=data)
        off, size, _ = PARTS[int(num)]
        got = bytes(e.flash[off:off + len(data)])
        tail = bytes(e.flash[off + len(data):off + size])
        print("flash slice == image: %s ; tail erased: %s"
              % (got == data, set(tail) <= {0xFF}))
    elif cmd == "www":
        q = a[2] if len(a) > 2 else ""
        method = "GET"
        if "--method" in sys.argv:
            method = sys.argv[sys.argv.index("--method") + 1]
        stdin = b""
        if "--stdin-file" in sys.argv:
            stdin = open(sys.argv[sys.argv.index("--stdin-file") + 1], "rb").read()
        e = Emu(elf, verbose=verbose, flash=flash)
        # cmd=flash 读的是 /var/tmp/upload.bin（先 cmd=upload 落的盘）。
        # 想整条链路一起跑（verify → 逐块擦写 → 读回 → 改 ACTIMAGE）就预先塞一份进去。
        if "--upload-file" in sys.argv:
            e.extra["/var/tmp/upload.bin"] = open(
                sys.argv[sys.argv.index("--upload-file") + 1], "rb").read()
        rc, out = e.run(["sbflash", "www", q, method, str(len(stdin))], stdin=stdin)
        if "cmd=recv" in q or "cmd=flash" in q:
            for name, lo in (("env1", 0x20000), ("env2", 0x30000)):
                at = bytes(e.flash).find(b"ACTIMAGE=", lo, lo + 0x10000)
                print("%s ACTIMAGE: %r" % (name, bytes(e.flash[at:at + 12]) if at > 0
                                           else "not found"))
            want = e.extra.get("/var/tmp/upload.bin") or stdin
            for name, lo in (("UBFI1", 0x40000), ("UBFI2", 0x3F0000)):
                got = bytes(e.flash[lo:lo + len(want)])
                print("%s == uploaded image: %s" % (name, got == want))
    elif cmd == "check":
        num = a[2]
        e = Emu(elf, verbose=verbose, flash=flash)
        rc, out = e.run(["sbflash", "check", num])
    elif cmd == "recv":
        num = a[2]
        src = a[3] if len(a) > 3 else None
        stdin = open(src, "rb").read() if src else sys.stdin.buffer.read()
        e = Emu(elf, verbose=verbose, flash=flash)
        rc, out = e.run(["sbflash", "recv", num], stdin=stdin)
        off, size, _ = PARTS[int(num)]
        got = bytes(e.flash[off:off + len(stdin)])
        tail = bytes(e.flash[off + len(stdin):off + size])
        print("flash slice == image: %s ; tail erased: %s"
              % (got == stdin, set(tail) <= {0xFF}))
    elif cmd == "i2c":
        bus = a[2] if len(a) > 2 else "0"
        rest = a[3:]
        e = Emu(elf, verbose=verbose, flash=flash)
        rc, out = e.run(["sbflash", "i2c", bus] + rest)
        for addr, what in e.i2c_log:
            sys.stderr.write("  [i2c %#04x] %s\n" % (addr, what))
    elif cmd == "settime":
        e = Emu(elf, verbose=verbose, flash=flash)
        rc, out = e.run(["sbflash", "settime", a[2]])
    elif cmd == "envget":
        e = Emu(elf, verbose=verbose, flash=flash)
        rc, out = e.run(["sbflash", "envget"])
    elif cmd == "envset":
        k, v = a[2], a[3]
        e = Emu(elf, verbose=verbose, flash=flash)
        rc, out = e.run(["sbflash", "envset", k, v])
        print("env1 crc ok: %s" % (env_crc_ok(bytes(e.flash[0x20000:0x30000]))))
        print("env2 crc ok: %s" % (env_crc_ok(bytes(e.flash[0x30000:0x40000]))))
        print("env1 flags=%d env2 flags=%d" % (e.flash[0x20004], e.flash[0x30004]))
    else:
        raise SystemExit(__doc__)
    sys.stdout.write(out.decode("latin1"))
    print("[exit=%s]" % rc)


def env_crc_ok(blk):
    import zlib
    if len(blk) < 0x10000:
        return False
    crc = int.from_bytes(blk[:4], "big")
    return crc == (zlib.crc32(blk[5:0x10000]) & 0xFFFFFFFF)


if __name__ == "__main__":
    main()
