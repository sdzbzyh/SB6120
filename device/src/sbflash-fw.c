/*
 * sbflash-fw.c - freestanding (no libc) build of sbflash for the SB6120.
 *
 * The SB6120 runs Linux 2.6.18 on an ARM1176 in big-endian mode with uClibc
 * 0.9.29.  To avoid any dependency on that old libc (and on the toolchain the
 * user does not have), this variant talks to the kernel through raw EABI
 * syscalls only.  Result: a ~14 KB static ELF with no interpreter, no libc,
 * no relocation - it runs on any ARMv6+ EABI kernel from 2.6.x onwards.
 *
 * Same CLI as sbflash.c:
 *   sbflash info | dump <n> <out> | verify <file> | write <n> <file>
 */
typedef unsigned int   u32;
typedef unsigned char  u8;
typedef unsigned short u16;
typedef unsigned long  ulong;

/* ---- syscalls (ARM EABI: number in r7, args in r0..r3, svc #0) ---------- */
#define SYS_exit   1
#define SYS_read   3
#define SYS_write  4
#define SYS_open   5
#define SYS_close  6
#define SYS_lseek  19
#define SYS_ioctl  54
#define SYS_reboot 88
#define SYS_gettimeofday 78
#define SYS_settimeofday 79

static long sc4(long n, long a, long b, long c, long d)
{
    register long r0 __asm__("r0") = a;
    register long r1 __asm__("r1") = b;
    register long r2 __asm__("r2") = c;
    register long r3 __asm__("r3") = d;
    register long r7 __asm__("r7") = n;
    __asm__ volatile("svc #0"
                     : "+r"(r0)
                     : "r"(r1), "r"(r2), "r"(r3), "r"(r7)
                     : "memory");
    return r0;
}
#define sys_open(p, f)        sc4(SYS_open, (long)(p), (f), 0, 0)
#define sys_read(fd, b, n)    sc4(SYS_read, (long)(fd), (long)(b), (n), 0)
#define sys_write(fd, b, n)   sc4(SYS_write, (long)(fd), (long)(b), (n), 0)
#define sys_close(fd)         sc4(SYS_close, (long)(fd), 0, 0, 0)
#define sys_lseek(fd, o, w)   sc4(SYS_lseek, (long)(fd), (o), (w), 0)
#define sys_ioctl(fd, r, a)   sc4(SYS_ioctl, (long)(fd), (r), (long)(a), 0)
#define sys_exit(c)           sc4(SYS_exit, (c), 0, 0, 0)

#define O_RDONLY 0
#define O_WRONLY 1
#define O_RDWR   2
#define O_CREAT  0100
#define O_TRUNC  01000
#define SEEK_SET 0
#define SEEK_CUR 1

/* MEMGETINFO 的命令字里编着 sizeof(struct mtd_info_user)：
 *   2.6.18（这台机器） = 24 → 0x80184d01
 *   现代内核            = 32 → 0x80204d01
 * 老代码里流传的 0x80044d01（size=4）是错的编码，真机直接 EINVAL。
 * r31 栽过一次：check 一跑就 "MEMGETINFO failed"。所以这里不写死，运行期探测。*/
#define MEMGETINFO_24 0x80184d01u
#define MEMGETINFO_32 0x80204d01u
#define MEMGETINFO_4  0x80044d01u
#define MEMERASE      0x40084d02u

struct mtd_info_user {              /* 多留 8 字节，内核按 32 字节拷也不会越界 */
    u8  type;
    u32 flags;
    u32 size;
    u32 erasesize;
    u32 writesize;
    u32 oobsize;
    u32 pad[2];
};

struct erase_info_user {
    u32 start;
    u32 length;
};

/* ---- tiny output layer -------------------------------------------------- */
static char obuf[512];
static int  olen;

static void oflush(void)
{
    int off = 0;
    while (off < olen) {
        long w = sys_write(1, obuf + off, olen - off);
        if (w <= 0) break;
        off += (int)w;
    }
    olen = 0;
}
static void oputs(const char *s)
{
    while (*s) {
        if (olen >= (int)sizeof(obuf) - 1) oflush();
        obuf[olen++] = *s++;
    }
}
static void oputc(char c)
{
    if (olen >= (int)sizeof(obuf) - 1) oflush();
    obuf[olen++] = c;
}
static void oputdec(u32 v)
{
    char t[12];
    int i = 0;
    if (!v) { oputc('0'); return; }
    while (v) { t[i++] = (char)('0' + v % 10); v /= 10; }
    while (i) oputc(t[--i]);
}
static void oputhex(u32 v, int digits)
{
    const char *h = "0123456789abcdef";
    int i;
    oputs("0x");
    for (i = digits - 1; i >= 0; i--) oputc(h[(v >> (i * 4)) & 0xF]);
}
static void errputs(const char *s) { oputs("sbflash: "); oputs(s); oputs("\n"); oflush(); }

/* ---- string / number helpers ------------------------------------------- */
static int streq(const char *a, const char *b)
{
    while (*a && *a == *b) { a++; b++; }
    return *a == *b;
}
static int atoi_(const char *s)
{
    int v = 0;
    while (*s >= '0' && *s <= '9') v = v * 10 + (*s++ - '0');
    return v;
}
static int slen(const char *s) { int n = 0; while (s[n]) n++; return n; }
/* 和 atoi_ 不同：0x/0X 前缀按十六进制（I²C 地址/寄存器都是这么写的），
   解析失败返回 -1，让调用方报错而不是当成 0 */
static int numarg(const char *s)
{
    int v = 0, n = 0, base = 10;
    if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) { base = 16; s += 2; }
    while (*s) {
        int d;
        if (*s >= '0' && *s <= '9') d = *s - '0';
        else if (base == 16 && *s >= 'a' && *s <= 'f') d = *s - 'a' + 10;
        else if (base == 16 && *s >= 'A' && *s <= 'F') d = *s - 'A' + 10;
        else return -1;
        v = v * base + d; n++; s++;
    }
    return n ? v : -1;
}
static u32 be32(const u8 *p)
{
    return ((u32)p[0] << 24) | ((u32)p[1] << 16) | ((u32)p[2] << 8) | p[3];
}

/* ---- CRC32 (same polynomial as uImage / zlib) --------------------------- */
static u32 crc_table[256];
static void crc_init(void)
{
    u32 i, j, c;
    for (i = 0; i < 256; i++) {
        c = i;
        for (j = 0; j < 8; j++) c = (c & 1) ? (0xEDB88320u ^ (c >> 1)) : (c >> 1);
        crc_table[i] = c;
    }
}
static u32 crc32_upd(u32 c, const u8 *b, int len)
{
    int i;
    for (i = 0; i < len; i++) c = crc_table[(c ^ b[i]) & 0xFF] ^ (c >> 8);
    return c;
}
/* crc over one block, with the zlib/uImage init and final xor applied */
static u32 crc32_of(const u8 *b, int len)
{
    return crc32_upd(0xFFFFFFFFu, b, len) ^ 0xFFFFFFFFu;
}

/* ---- io helpers --------------------------------------------------------- */
static u8 buf[96 * 1024];
static u8 vbuf[64 * 1024];
static u8 envbuf[64 * 1024];        /* one U-Boot env partition (64 KB) */
static u8 envnew[64 * 1024];

/* read exactly n bytes at absolute offset; returns bytes read */
static long pread_all(int fd, u8 *out, long n, long off)
{
    long got = 0;
    if (sys_lseek(fd, off, SEEK_SET) < 0) return -1;
    while (got < n) {
        long r = sys_read(fd, out + got, n - got);
        if (r <= 0) break;
        got += r;
    }
    return got;
}

/* ---- verify ------------------------------------------------------------- */
static int read_hdr(int fd, long off, u8 *h)
{
    if (pread_all(fd, h, 64, off) != 64) { errputs("short read (header)"); return -1; }
    if (be32(h) != 0x27051956u) {
        oputs("bad uImage magic at "); oputhex(off, 8); oputs("\n"); oflush();
        return -1;
    }
    return 0;
}

/* returns 64+size on success, -1 on failure; also reports payload size */
static long check_image(int fd, long off, u32 *payload)
{
    u8 h[64];
    u32 hcrc, dcrc, size, c;
    long done;
    if (read_hdr(fd, off, h)) return -1;
    hcrc = be32(h + 4);
    size = be32(h + 12);
    dcrc = be32(h + 24);
    h[4] = h[5] = h[6] = h[7] = 0;
    if (crc32_of(h, 64) != hcrc) {
        oputs("header CRC mismatch\n"); oflush(); return -1;
    }
    /* stream the payload through the CRC engine */
    c = 0xFFFFFFFFu;
    done = 0;
    if (sys_lseek(fd, off + 64, SEEK_SET) < 0) return -1;
    while (done < (long)size) {
        long want = (long)size - done;
        long r;
        if (want > (long)sizeof(buf)) want = (long)sizeof(buf);
        r = sys_read(fd, buf, want);
        if (r <= 0) { oputs("short read (payload)\n"); oflush(); return -1; }
        c = crc32_upd(c, buf, (int)r);
        done += r;
    }
    if ((c ^ 0xFFFFFFFFu) != dcrc) { oputs("data CRC mismatch\n"); oflush(); return -1; }
    *payload = size;
    return 64 + (long)size;
}

static int do_verify(const char *path)
{
    int fd = (int)sys_open(path, O_RDONLY);
    u32 pay1 = 0, pay2 = 0, k, f, z;
    long total1, total2, uboff;
    u8 h[64];

    if (fd < 0) { errputs("cannot open image"); return 1; }
    total1 = check_image(fd, 0, &pay1);
    if (total1 < 0) goto bad;
    oputs("script=Boot Script File\nscript_bytes=");
    oputdec(pay1 - 8); oputs("\n");

    total2 = check_image(fd, total1, &pay2);
    if (total2 < 0) goto bad;
    oputs("multi=Multi Image File\nmulti_bytes=");
    oputdec(pay2); oputs("\n");

    uboff = total1 + 64;
    if (pread_all(fd, h, 12, uboff) != 12) { errputs("short read (table)"); goto bad; }
    k = be32(h);
    f = be32(h + 4);
    z = be32(h + 8);
    if (!k || !f) { errputs("empty length table"); goto bad; }
    if (12 + k + f > pay2) { errputs("length table overruns payload"); goto bad; }
    oputs("kernel="); oputdec(k);
    oputs("\nrootfs="); oputdec(f); oputs("\n");
    (void)z;

    if (pread_all(fd, h, 4, uboff + 12 + 0x24) != 4) { errputs("short read (kernel)"); goto bad; }
    if (be32(h) == 0x016f2818u) {
        oputs("kernel_format=arm-zImage\n");
        if (pread_all(fd, h, 8, uboff + 12 + 0x28) == 8) {
            oputs("kernel_start="); oputdec(be32(h));
            oputs("\nkernel_end="); oputdec(be32(h + 4)); oputs("\n");
        }
    } else if (be32(h) == 0x27051956u) {
        oputs("kernel_format=uImage\n");
    } else {
        oputs("kernel_format=unknown\n");
    }
    if (pread_all(fd, h, 4, uboff + 12 + k) != 4) { errputs("short read (rootfs)"); goto bad; }
    if (h[0] == 'q' && h[1] == 's' && h[2] == 'h' && h[3] == 's')
        oputs("rootfs_format=squashfs3-be-lzma\n");
    else { oputs("rootfs_format=unknown\n"); }

    /* total file size */
    oputs("total=");
    {
        long sz = sys_lseek(fd, 0, 2);
        oputdec((u32)sz);
    }
    oputs("\nstatus=valid\n");
    oflush();
    sys_close(fd);
    return 0;
bad:
    oflush();
    sys_close(fd);
    return 1;
}

static char pathbuf[32];
static void mkpath(const char *pre, int n)
{
    int i = 0;
    while (pre[i]) { pathbuf[i] = pre[i]; i++; }
    if (n >= 10) { pathbuf[i++] = (char)('0' + n / 10 % 10); }
    pathbuf[i++] = (char)('0' + n % 10);
    pathbuf[i] = 0;
}

/* Open mtdN.  Some firmware boots with no /dev/mtdN nodes at all (the udev of
 * this rootfs only renames ttys), so fall back to /dev/mtdblockN, which is what
 * the kernel always registers.  Reads work either way; erase/write needs the
 * character device, and rcS now mknod's them. */
static u32 meminfo_cmd;             /* 0 = 还没探测出来 */

/* 读 /proc/mtd 拿 size/erasesize（ioctl 两条路都不通时兜底） */
static int hexnum(const char **pp, u32 *out)
{
    const char *p = *pp;
    u32 v = 0;
    int n = 0;
    while (*p == ' ') p++;
    for (;;) {
        char c = *p;
        int d;
        if (c >= '0' && c <= '9') d = c - '0';
        else if (c >= 'a' && c <= 'f') d = c - 'a' + 10;
        else if (c >= 'A' && c <= 'F') d = c - 'A' + 10;
        else break;
        v = (v << 4) | (u32)d;
        p++; n++;
    }
    if (!n) return -1;
    *pp = p;
    *out = v;
    return 0;
}

static int mtd_info_proc(int num, struct mtd_info_user *info)
{
    int fd = (int)sys_open("/proc/mtd", O_RDONLY);
    long r, i = 0;
    if (fd < 0) return -1;
    r = sys_read(fd, buf, sizeof(buf) - 1);
    sys_close(fd);
    if (r <= 0) return -1;
    buf[r] = 0;
    while (i < r) {
        long j = i;
        while (j < r && buf[j] != '\n') j++;
        if (j > i + 4 && buf[i] == 'm' && buf[i + 1] == 't' && buf[i + 2] == 'd') {
            const char *p = (const char *)buf + i + 3;
            u32 n = 0, sz = 0, es = 0;
            int digits = 0;
            while (*p >= '0' && *p <= '9') { n = n * 10 + (u32)(*p - '0'); p++; digits++; }
            if (digits && n == (u32)num && *p == ':') {
                p++;
                if (hexnum(&p, &sz) == 0 && hexnum(&p, &es) == 0) {
                    info->type = 3;
                    info->flags = 0;
                    info->size = sz;
                    info->erasesize = es;
                    info->writesize = 1;
                    info->oobsize = 0;
                    info->pad[0] = info->pad[1] = 0;
                    return 0;
                }
            }
        }
        i = j + 1;
    }
    return -1;
}

/* 拿分区的 size/erasesize：ioctl（自动试三种编码）→ /proc/mtd */
static int mtd_info(int fd, int num, struct mtd_info_user *info)
{
    static const u32 cand[3] = { MEMGETINFO_24, MEMGETINFO_32, MEMGETINFO_4 };
    int k;
    info->type = 0; info->flags = 0; info->size = 0; info->erasesize = 0;
    info->writesize = 0; info->oobsize = 0; info->pad[0] = info->pad[1] = 0;
    if (meminfo_cmd) {                   /* 先用上次成功的那个 */
        if (sys_ioctl(fd, meminfo_cmd, info) == 0 && info->size && info->erasesize) return 0;
        meminfo_cmd = 0;                 /* 不行就重新全试一遍 */
        info->size = 0; info->erasesize = 0;
    }
    for (k = 0; k < 3; k++) {
        if (sys_ioctl(fd, cand[k], info) == 0 && info->size && info->erasesize) {
            meminfo_cmd = cand[k];
            return 0;
        }
        info->size = 0; info->erasesize = 0;
    }
    if (num >= 0 && mtd_info_proc(num, info) == 0) return 0;
    return -1;
}

static int mtd_open(int part, int flags)
{
    int fd;
    mkpath("/dev/mtd", part);
    fd = (int)sys_open(pathbuf, flags);
    if (fd >= 0) return fd;
    mkpath("/dev/mtdblock", part);
    return (int)sys_open(pathbuf, flags);
}

/* ---- console termios ----------------------------------------------------
 * The ash on /dev/tts/0 can only be used if the port is in cooked mode: echo on,
 * canonical, ICRNL (a PC terminal sends CR, not LF), 8N1.  Something in the
 * DSDK stack leaves ttyS0 in raw mode on some boots, and then typed keys are
 * neither echoed nor delivered as lines -- that is exactly what "串口能看不能输"
 * looks like.  `sbflash tty set` restores a known-good termios (read-modify-
 * write, the baud rate bits are never touched); `sbflash tty` only prints it,
 * which is what /cgi-bin/diag uses.
 */
#define TCGETS 0x5401
#define TCSETS 0x5402
struct ktermios {
    unsigned int iflag, oflag, cflag, lflag;
    unsigned char line;
    unsigned char cc[19];
};
#define I_BRKINT 0x2
#define I_ISTRIP 0x20
#define I_INLCR  0x40
#define I_IGNCR  0x80
#define I_ICRNL  0x100
#define I_IXON   0x400
#define O_OPOST  0x1
#define O_ONLCR  0x4
#define C_CSTOPB 0x40
#define C_CREAD  0x80
#define C_PARENB 0x100
#define C_CLOCAL 0x800
#define C_CS8    0x30
#define L_ISIG   0x1
#define L_ICANON 0x2
#define L_ECHO   0x8
#define L_ECHOE  0x10
#define L_ECHOK  0x20
#define L_ECHONL 0x40
#define L_IEXTEN 0x8000

static int do_tty(int set)
{
    struct ktermios t;
    int fd = (int)sys_open("/dev/tts/0", O_RDWR);
    if (fd < 0) fd = (int)sys_open("/dev/ttyS0", O_RDWR);
    if (fd < 0) { errputs("no console tty (/dev/tts/0)"); return 1; }
    if (sys_ioctl(fd, TCGETS, &t) < 0) { errputs("TCGETS failed"); sys_close(fd); return 1; }
    oputs("tty iflag="); oputhex(t.iflag, 4);
    oputs(" oflag=");    oputhex(t.oflag, 4);
    oputs(" cflag=");    oputhex(t.cflag, 4);
    oputs(" lflag=");    oputhex(t.lflag, 4);
    oputs(" echo=");     oputs((t.lflag & L_ECHO) ? "on" : "OFF");
    oputs(" icanon=");   oputs((t.lflag & L_ICANON) ? "on" : "OFF");
    oputs(" icrnl=");    oputs((t.iflag & I_ICRNL) ? "on" : "OFF");
    oputs("\n");
    if (set) {
        t.lflag |= (L_ECHO | L_ECHOE | L_ECHOK | L_ECHONL | L_ICANON | L_ISIG | L_IEXTEN);
        t.iflag |= (I_ICRNL | I_IXON | I_BRKINT);
        t.iflag &= ~(unsigned)(I_INLCR | I_IGNCR | I_ISTRIP);
        t.oflag |= (O_OPOST | O_ONLCR);
        t.cflag |= (C_CS8 | C_CREAD | C_CLOCAL);
        t.cflag &= ~(unsigned)(C_CSTOPB | C_PARENB);
        t.cc[6] = 1;                             /* VMIN  */
        t.cc[5] = 0;                             /* VTIME */
        if (sys_ioctl(fd, TCSETS, &t) < 0) { errputs("TCSETS failed"); sys_close(fd); return 1; }
        oputs("tty: cooked mode restored\n");
    }
    oflush();
    sys_close(fd);
    return 0;
}

/* ---- U-Boot environment (on-flash format) -------------------------------
 * Each env partition is 64 KB:
 *     u32 crc (big endian) | u8 flags | "k=v\0k=v\0...\0" + zero padding,
 * where crc = crc32(bytes[5 .. 0x10000])  -- verified against both factory
 * copies in the dump.
 */
#define ENV_SIZE 0x10000
#define ENV_HDR  5

static int find_mtd(const char *want)
{
    int fd = (int)sys_open("/proc/mtd", O_RDONLY);
    long r;
    int num = -1;
    if (fd < 0) return -1;
    r = sys_read(fd, buf, sizeof(buf) - 1);
    sys_close(fd);
    if (r <= 0) return -1;
    buf[r] = 0;
    {
        long i = 0;
        while (i < r) {
            /* line: "mtdN: 00010000 00010000 \"name\"" */
            while (i < r && buf[i] != '\n') i++;
            i++;
            if (i >= r) break;
            if (buf[i] == 'm' && buf[i + 1] == 't' && buf[i + 2] == 'd') {
                int n = 0, j = (int)i + 3;
                while (buf[j] >= '0' && buf[j] <= '9') n = n * 10 + (buf[j++] - '0');
                while (j < r && buf[j] != '"') j++;
                if (j < r) {
                    j++;
                    {
                        const char *nm = want;
                        int k = j, same = 1;
                        while (*nm) {
                            if (buf[k] != *nm) { same = 0; break; }
                            k++; nm++;
                        }
                        if (same && buf[k] == '"') { num = n; break; }
                    }
                }
            }
        }
    }
    return num;
}

static long env_read(int part, u8 *dst)
{
    struct mtd_info_user info;
    int fd;
    long got = 0;
    fd = mtd_open(part, O_RDONLY);
    if (fd < 0) return -1;
    if (mtd_info(fd, part, &info) < 0) { sys_close(fd); return -1; }
    if (info.size > ENV_SIZE) info.size = ENV_SIZE;
    while (got < (long)info.size) {
        long r = sys_read(fd, dst + got, (long)info.size - got);
        if (r <= 0) break;
        got += r;
    }
    sys_close(fd);
    return got;
}

static int env_parse(const u8 *b, long size)   /* returns 0 if CRC ok */
{
    u32 crc = be32(b);
    if (size < ENV_HDR + 2) return -1;
    if (crc32_of(b + ENV_HDR, (int)(size - ENV_HDR)) != crc) return -1;
    return 0;
}

/* copy the variable block to dst (size-5 bytes), dropping key if unset */
static void env_copy_vars(const u8 *src, long size, u8 *dst,
                          const char *drop, int *dropped)
{
    long i = ENV_HDR, o = ENV_HDR;
    *dropped = 0;
    while (i < size) {
        long start = i, n;
        if (src[i] == 0) break;                 /* end of variables */
        while (i < size && src[i]) i++;
        n = i - start;                          /* entry length, no NUL */
        if (n > 0) {
            int is_drop = 0;
            if (drop) {
                int k = 0;
                while (k < (int)n && src[start + k] == (u8)drop[k]) k++;
                if (drop[k] == 0 && k < (int)n && src[start + k] == '=') is_drop = 1;
            }
            if (is_drop) *dropped = 1;
            else {
                long j;
                for (j = 0; j < n; j++) dst[o + j] = src[start + j];
                dst[o + n] = 0;
                o += n + 1;
            }
        }
        i++;                                    /* skip NUL */
    }
    dst[o] = 0;                                 /* final terminator */
}

static int env_write(int part, const u8 *b, long size)
{
    struct mtd_info_user info;
    struct erase_info_user ei;
    int fd;
    long done = 0;
    fd = mtd_open(part, O_RDWR);
    if (fd < 0) { errputs("cannot open env partition"); return -1; }
    if (mtd_info(fd, part, &info) < 0) { sys_close(fd); return -1; }
    if ((u32)size > info.size) size = (long)info.size;
    for (done = 0; done < size; done += (long)info.erasesize) {
        ei.start = (u32)done;
        ei.length = info.erasesize;
        if (sys_ioctl(fd, MEMERASE, &ei) < 0) { errputs("env erase failed"); sys_close(fd); return -1; }
    }
    if (sys_lseek(fd, 0, SEEK_SET) < 0) { sys_close(fd); return -1; }
    done = 0;
    while (done < size) {
        long w = sys_write(fd, b + done, size - done);
        if (w <= 0) { errputs("env write failed"); sys_close(fd); return -1; }
        done += w;
    }
    sys_close(fd);
    return 0;
}

static int do_envget(void)
{
    int part = find_mtd("env1");
    long size;
    long i;
    if (part < 0) part = 1;
    size = env_read(part, envbuf);
    if (size <= 0) { errputs("cannot read env"); return 1; }
    if (env_parse(envbuf, size)) { errputs("warning: bad env CRC"); }
    for (i = ENV_HDR; i < size && envbuf[i]; i += slen((const char *)envbuf + i) + 1) {
        oputs((const char *)envbuf + i);
        oputc('\n');
    }
    oflush();
    return 0;
}

static int do_envmod(const char *key, const char *val, int unset)
{
    int p1 = find_mtd("env1"), p2 = find_mtd("env2");
    long size;
    int dropped = 0;
    long o;
    int i;

    if (p1 < 0) p1 = 1;
    if (p2 < 0) p2 = 2;
    size = env_read(p1, envbuf);
    if (size <= 0) { errputs("cannot read env"); return 1; }

    for (i = 0; i < ENV_SIZE; i++) envnew[i] = 0;
    envnew[4] = envbuf[4];                     /* keep the per-copy flag byte */
    env_copy_vars(envbuf, size, envnew, key, &dropped);

    /* append "key=value" if setting */
    if (!unset) {
        o = ENV_HDR;
        while (envnew[o]) o += slen((const char *)envnew + o) + 1;
        if (o + slen(key) + slen(val) + 2 < ENV_SIZE) {
            const char *s = key;
            while (*s) envnew[o++] = (u8)*s++;
            envnew[o++] = '=';
            s = val;
            while (*s) envnew[o++] = (u8)*s++;
            envnew[o++] = 0;
            envnew[o] = 0;
        } else { errputs("env full"); return 1; }
    }

    {
        u32 crc = crc32_of(envnew + ENV_HDR, (int)(ENV_SIZE - ENV_HDR));
        envnew[0] = (u8)(crc >> 24); envnew[1] = (u8)(crc >> 16);
        envnew[2] = (u8)(crc >> 8);  envnew[3] = (u8)crc;
    }
    if (env_write(p1, envnew, ENV_SIZE)) return 1;
    envnew[4] = envbuf[4] ^ 1;                 /* backup copy keeps other flag */
    {
        u32 crc = crc32_of(envnew + ENV_HDR, (int)(ENV_SIZE - ENV_HDR));
        envnew[0] = (u8)(crc >> 24); envnew[1] = (u8)(crc >> 16);
        envnew[2] = (u8)(crc >> 8);  envnew[3] = (u8)crc;
    }
    if (p2 != p1) env_write(p2, envnew, ENV_SIZE);
    oputs("env: "); oputs(key);
    oputs(unset ? " removed" : " set");
    oputs(dropped && !unset ? " (replaced)" : "");
    oputs("\nstatus=ok\n");
    oflush();
    return 0;
}

/* ---- info / dump -------------------------------------------------------- */
static int do_info(void)
{
    int fd = (int)sys_open("/proc/mtd", O_RDONLY);
    long r;
    if (fd < 0) { errputs("no /proc/mtd"); return 1; }
    while ((r = sys_read(fd, buf, sizeof(buf))) > 0) {
        long off = 0;
        while (off < r) {
            long w = sys_write(1, buf + off, r - off);
            if (w <= 0) break;
            off += w;
        }
    }
    sys_close(fd);
    return 0;
}

static int do_dump(int n, const char *out)
{
    int fd, ofd;
    struct mtd_info_user info;
    long left;
    fd = mtd_open(n, O_RDONLY);
    if (fd < 0) { errputs("cannot open mtd device"); return 1; }
    if (mtd_info(fd, n, &info) < 0) { errputs("cannot get mtd info (MEMGETINFO 与 /proc/mtd 都失败)"); sys_close(fd); return 1; }
    ofd = (int)sys_open(out, O_WRONLY | O_CREAT | O_TRUNC);
    if (ofd < 0) { errputs("cannot create output"); sys_close(fd); return 1; }
    left = (long)info.size;
    while (left > 0) {
        long want = left < (long)sizeof(buf) ? left : (long)sizeof(buf);
        long r = sys_read(fd, buf, want);
        long off = 0;
        if (r <= 0) break;
        while (off < r) {
            long w = sys_write(ofd, buf + off, r - off);
            if (w <= 0) { r = 0; break; }
            off += w;
        }
        if (!r) break;
        left -= r;
    }
    sys_close(ofd);
    sys_close(fd);
    oputs("dumped "); oputs(pathbuf); oputs(" (");
    oputdec(info.size); oputs(" bytes) to "); oputs(out); oputs("\n");
    oflush();
    return 0;
}

/* ---- write -------------------------------------------------------------- */
static int do_write(int n, const char *path)
{
    int fd, sfd;
    struct mtd_info_user info;
    struct erase_info_user ei;
    long size, done;

    sfd = (int)sys_open(path, O_RDONLY);
    if (sfd < 0) { errputs("cannot open image"); return 1; }
    size = sys_lseek(sfd, 0, 2);
    if (size <= 0) { errputs("empty image"); sys_close(sfd); return 1; }

    fd = mtd_open(n, O_RDWR);
    if (fd < 0) { errputs("cannot open mtd (rw)"); sys_close(sfd); return 1; }
    if (mtd_info(fd, n, &info) < 0) { errputs("cannot get mtd info (MEMGETINFO 与 /proc/mtd 都失败)"); sys_close(fd); sys_close(sfd); return 1; }
    if ((u32)size > info.size) { errputs("image larger than partition"); sys_close(fd); sys_close(sfd); return 1; }

    oputs("partition="); oputs(pathbuf);
    oputs(" size="); oputdec(info.size);
    oputs(" erasesize="); oputdec(info.erasesize);
    oputs(" filesize="); oputdec((u32)size); oputs("\n");
    oflush();

    for (done = 0; done < size; done += (long)info.erasesize) {
        ei.start = (u32)done;
        ei.length = info.erasesize;
        if (sys_ioctl(fd, MEMERASE, &ei) < 0) {
            oputs("MEMERASE failed at "); oputdec((u32)done); oputs("\n"); oflush();
            sys_close(fd); sys_close(sfd); return 1;
        }
        /* r95：每擦完一个块就报一次累计进度。网页的进度条靠这一行（页面的 api
         * 只取最后一条 `erased N`）。以前只有整段擦完才打一行，于是擦除那几十秒
         * 页面一直停在“校验镜像头…”3%，最后一下跳到完成 —— 见 docs/项目现状.md §85。 */
        {
            long shown = done + (long)info.erasesize;
            if (shown > size) shown = size;          /* 别报超过镜像大小的数，日志才单调 */
            oputs("erased "); oputdec((u32)shown); oputs("\n"); oflush();
        }
    }
    oputs("erased "); oputdec((u32)size); oputs("\n");

    /* write */
    if (sys_lseek(fd, 0, SEEK_SET) < 0) { errputs("lseek failed"); sys_close(fd); sys_close(sfd); return 1; }
    if (sys_lseek(sfd, 0, SEEK_SET) < 0) { errputs("lseek failed"); sys_close(fd); sys_close(sfd); return 1; }
    done = 0;
    while (done < size) {
        long want = size - done;
        long r, off = 0;
        if (want > (long)sizeof(buf)) want = (long)sizeof(buf);
        r = sys_read(sfd, buf, want);
        if (r <= 0) { errputs("short read from image"); sys_close(fd); sys_close(sfd); return 1; }
        while (off < r) {
            long w = sys_write(fd, buf + off, r - off);
            if (w <= 0) { errputs("write failed"); sys_close(fd); sys_close(sfd); return 1; }
            off += w;
        }
        done += r;
        /* r95：每读完一块（buf 96 KB）并写进 flash 后报一次累计进度，理由同上 */
        oputs("wrote "); oputdec((u32)done); oputs("\n"); oflush();
    }
    oputs("wrote "); oputdec((u32)done); oputs("\n");
    oflush();

    /* read-back verify: re-read file and flash side by side and compare */
    if (sys_lseek(fd, 0, SEEK_SET) < 0 || sys_lseek(sfd, 0, SEEK_SET) < 0) {
        errputs("lseek failed"); sys_close(fd); sys_close(sfd); return 1;
    }
    done = 0;
    while (done < size) {
        long want = size - done, got = 0, got2 = 0;
        if (want > (long)sizeof(vbuf)) want = (long)sizeof(vbuf);
        while (got < want) {
            long r = sys_read(sfd, buf + got, want - got);
            if (r <= 0) break;
            got += r;
        }
        while (got2 < want) {
            long r = sys_read(fd, vbuf + got2, want - got2);
            if (r <= 0) break;
            got2 += r;
        }
        if (got != want || got2 != want) {
            errputs("verify FAILED (short read)"); sys_close(fd); sys_close(sfd); return 1;
        }
        {
            long i;
            for (i = 0; i < want; i++) {
                if (buf[i] != vbuf[i]) {
                    oputs("verify FAILED at offset ");
                    oputdec((u32)(done + i)); oputs("\n"); oflush();
                    sys_close(fd); sys_close(sfd);
                    return 1;
                }
            }
        }
        done += want;
    }
    oputs("verify=ok\nstatus=written\n");
    oflush();
    sys_close(fd);
    sys_close(sfd);
    return 0;
}

/* ---- streaming write (r31) ----------------------------------------------
 * `sbflash recv <mtdnum>`: 从 stdin 读镜像，边读边直接写进 flash，只用 96 KB
 * 缓冲 + 8 KB 头部窗口，内存占用与镜像大小无关。
 *
 * 为什么需要：/var 是 ramfs，原来的上传路径要把整个 3.3 MB 镜像先落盘再写
 * flash，而整机只剩 ~7 MB 空闲 —— 太贴近悬崖。这条路不占内存。
 *
 * 校验（全部流式，零额外内存）：
 *   1. 收到内容的 crc32  ==  从 flash 读回内容的 crc32
 *   2. multi image 载荷的 crc32  ==  它 uImage 头里记的 dcrc
 *   3. 两个 uImage 的头 CRC、UBFI 长度表、squashfs 魔数
 * 三条全过，调用者才允许动 ACTIMAGE。
 */
#define HEADWIN 8192

static void memcopy(u8 *d, const u8 *s, long n)
{
    long i;
    for (i = 0; i < n; i++) d[i] = s[i];
}

/* 检查 off 处的 uImage 头，成功返回 64+payload 并写出 payload 大小 */
static long hdr_at(const u8 *win, long off, u32 *pay, u32 *dcrc, u32 *hcrc)
{
    u8 h[64];
    u32 hc;
    memcopy(h, win + off, 64);
    if (be32(h) != 0x27051956u) return -1;
    hc = be32(h + 4);
    h[4] = h[5] = h[6] = h[7] = 0;
    if (crc32_of(h, 64) != hc) return -1;
    *pay = be32(win + off + 12);
    *dcrc = be32(win + off + 24);
    *hcrc = hc;
    return 64 + (long)*pay;
}

static int do_recv(int n, long clen, int quiet)
{
    static u8 head[HEADWIN];
    int fd;
    struct mtd_info_user info;
    struct erase_info_user ei;
    long total = 0, done, off;
    long total1, mstart, mend;
    u32 cstream = 0xFFFFFFFFu, cflash = 0xFFFFFFFFu, cpay = 0xFFFFFFFFu;
    u32 pay1, pay2, dcrc1, dcrc2, hcrc1, hcrc2, kern, fslen;
    u8 m[4];
    int bad = 0;

    if (n < 0) { errputs("bad partition number"); return 1; }

    fd = mtd_open(n, O_RDWR);
    if (fd < 0) { errputs("cannot open mtd (rw)"); return 1; }
    if (mtd_info(fd, n, &info) < 0) { errputs("cannot get mtd info (MEMGETINFO 与 /proc/mtd 都失败)"); sys_close(fd); return 1; }

    if (!quiet) {
        oputs("partition="); oputs(pathbuf);
        oputs(" size="); oputdec(info.size);
        oputs(" erasesize="); oputdec(info.erasesize);
        if (clen > 0) { oputs(" clen="); oputdec((u32)clen); }
        oputs("\n"); oflush();
    }
    if (clen > 0 && (u32)clen > info.size) {
        errputs("image larger than partition"); sys_close(fd); return 1;
    }

    /* 整段擦除：流式写入事先不知道镜像多大 */
    for (done = 0; done < (long)info.size; done += (long)info.erasesize) {
        ei.start = (u32)done;
        ei.length = info.erasesize;
        if (sys_ioctl(fd, MEMERASE, &ei) < 0) {
            oputs("MEMERASE failed at "); oputdec((u32)done); oputs("\n"); oflush();
            sys_close(fd); return 1;
        }
    }
    if (!quiet) { oputs("erased "); oputdec(info.size); oputs("\n"); oflush(); }

    if (sys_lseek(fd, 0, SEEK_SET) < 0) { errputs("lseek failed"); sys_close(fd); return 1; }

    while (clen == 0 || total < clen) {
        long want = (long)sizeof(buf), r;
        if (clen > 0) { long left = clen - total; if (left < want) want = left; }
        r = sys_read(0, buf, want);
        if (r < 0) { errputs("read failed (stdin)"); sys_close(fd); return 1; }
        if (r == 0) break;
        if (total + r > (long)info.size) { errputs("image larger than partition"); sys_close(fd); return 1; }
        if (total < (long)HEADWIN) {
            long keep = (total + r > (long)HEADWIN) ? (long)HEADWIN - total : r;
            long i;
            for (i = 0; i < keep; i++) head[total + i] = buf[i];
        }
        cstream = crc32_upd(cstream, buf, (int)r);
        off = 0;
        while (off < r) {
            long w = sys_write(fd, buf + off, r - off);
            if (w <= 0) { errputs("write failed"); sys_close(fd); return 1; }
            off += w;
        }
        total += r;
    }
    cstream ^= 0xFFFFFFFFu;
    if (!quiet) { oputs("streamed "); oputdec((u32)total); oputs("\n"); oflush(); }

    if (total < 4096) { errputs("image too short"); sys_close(fd); return 1; }
    if (clen > 0 && total != clen) { errputs("short upload (少于 CONTENT_LENGTH)"); sys_close(fd); return 1; }

    /* ---- 结构检查（只解析那 8 KB 头窗口）---- */
    total1 = mstart = mend = -1;
    pay1 = pay2 = dcrc1 = dcrc2 = hcrc1 = hcrc2 = kern = fslen = 0;
    if (total1 < 0) {
        total1 = hdr_at(head, 0, &pay1, &dcrc1, &hcrc1);
        if (total1 < 0) { errputs("本槽 0 处没有合法 uImage（脚本头坏）"); bad = 1; }
    }
    if (!bad) {
        if (total1 + 64 > (long)HEADWIN) { errputs("头部窗口不足（脚本太长）"); bad = 1; }
        else {
            long t2 = hdr_at(head, total1, &pay2, &dcrc2, &hcrc2);
            if (t2 < 0) { errputs("multi image 头坏"); bad = 1; }
            else {
                mstart = total1 + 64;
                mend = mstart + pay2;
                kern = be32(head + mstart);
                fslen = be32(head + mstart + 4);
                if (!quiet) {
                    oputs("script_bytes="); oputdec(pay1); oputs("\n");
                    oputs("multi_bytes="); oputdec(pay2); oputs("\n");
                    oputs("kernel="); oputdec(kern);
                    oputs("\nrootfs="); oputdec(fslen); oputs("\n");
                }
                if (!kern || !fslen) { errputs("UBFI 长度表为空"); bad = 1; }
                else if (12 + kern + fslen > pay2) { errputs("长度表越界"); bad = 1; }
            }
        }
    }

    /* ---- 读回：整段 CRC + 载荷 CRC ---- */
    if (!bad) {
        if (sys_lseek(fd, 0, SEEK_SET) < 0) { errputs("lseek failed"); sys_close(fd); return 1; }
        done = 0;
        while (done < total) {
            long want = total - done, r, a, b;
            if (want > (long)sizeof(vbuf)) want = (long)sizeof(vbuf);
            r = sys_read(fd, vbuf, want);
            if (r <= 0) { errputs("readback failed"); sys_close(fd); return 1; }
            cflash = crc32_upd(cflash, vbuf, (int)r);
            a = done > mstart ? done : mstart;
            b = done + r < mend ? done + r : mend;
            if (b > a) cpay = crc32_upd(cpay, vbuf + (a - done), (int)(b - a));
            done += r;
        }
        cflash ^= 0xFFFFFFFFu;
        cpay ^= 0xFFFFFFFFu;

        if (total < mend) { errputs("镜像被截断（没收到完整载荷）"); bad = 1; }
        if (cstream != cflash) { errputs("crc: flash 内容与收到的字节不一致"); bad = 1; }
        if (cpay != dcrc2) { errputs("crc: multi image 载荷与 uImage 里的 dcrc 不一致"); bad = 1; }
        if (!bad) {
            if (pread_all(fd, m, 4, mstart + 12 + kern) != 4 || m[0] != 'q' || m[1] != 's'
                || m[2] != 'h' || m[3] != 's') {
                errputs("rootfs 不是 squashfs"); bad = 1;
            }
        }
        if (quiet) {
            oputs("size="); oputdec((u32)total);
            oputs("\nscript_bytes="); oputdec(pay1);
            oputs("\nmulti_bytes="); oputdec(pay2);
            oputs("\nkernel="); oputdec(kern);
            oputs("\nrootfs="); oputdec(fslen); oputs("\n");
        }
        oputs("crc_stream="); oputhex(cstream, 8);
        oputs(" crc_flash="); oputhex(cflash, 8);
        oputs("\ncrc_payload="); oputhex(cpay, 8);
        oputs(" dcrc="); oputhex(dcrc2, 8); oputs("\n");
    }

    if (bad) { oputs("status=invalid\n"); oflush(); sys_close(fd); return 1; }
    oputs("status=valid\n"); oflush();
    sys_close(fd);
    return 0;
}

/* ---- read-only check (r31) ----------------------------------------------
 * `sbflash check <mtdnum>`: 把 do_recv 里那套校验原样跑在**已经在 flash 里的**
 * 数据上，只读不写。这样新代码可以在真机上先验证一半：解析、CRC、魔数都对得
 * 上，才敢去动 erase/write。也顺便能拿它确认某个槽位里的镜像是不是完好的。
 */
static int do_check(int n)
{
    static u8 head[HEADWIN];
    int fd;
    struct mtd_info_user info;
    long total1, mstart, mend, done;
    u32 pay1, pay2, dcrc1, dcrc2, hcrc1, hcrc2, kern, fslen;
    u32 cflash = 0xFFFFFFFFu, cpay = 0xFFFFFFFFu;
    u8 m[4];

    if (n < 0) { errputs("bad partition number"); return 1; }
    fd = mtd_open(n, O_RDONLY);
    if (fd < 0) { errputs("cannot open mtd"); return 1; }
    if (mtd_info(fd, n, &info) < 0) { errputs("cannot get mtd info (MEMGETINFO 与 /proc/mtd 都失败)"); sys_close(fd); return 1; }
    oputs("partition="); oputs(pathbuf); oputs(" size="); oputdec(info.size); oputs("\n");

    if (pread_all(fd, head, HEADWIN, 0) != (long)HEADWIN) {
        errputs("short read (head window)"); sys_close(fd); return 1;
    }
    total1 = hdr_at(head, 0, &pay1, &dcrc1, &hcrc1);
    if (total1 < 0) { errputs("0 处不是合法 uImage（脚本头坏）"); sys_close(fd); return 1; }
    if (total1 + 64 > (long)HEADWIN) { errputs("头部窗口不足"); sys_close(fd); return 1; }
    {
        long t2 = hdr_at(head, total1, &pay2, &dcrc2, &hcrc2);
        if (t2 < 0) { errputs("multi image 头坏"); sys_close(fd); return 1; }
        mstart = total1 + 64;
        mend = mstart + pay2;
        kern = be32(head + mstart);
        fslen = be32(head + mstart + 4);
    }
    oputs("script_bytes="); oputdec(pay1); oputs("\n");
    oputs("multi_bytes="); oputdec(pay2); oputs("\n");
    oputs("kernel="); oputdec(kern); oputs("\nrootfs="); oputdec(fslen); oputs("\n");
    if (!kern || !fslen || 12 + kern + fslen > pay2) { errputs("UBFI 长度表异常"); sys_close(fd); return 1; }

    if (sys_lseek(fd, 0, SEEK_SET) < 0) { errputs("lseek failed"); sys_close(fd); return 1; }
    done = 0;
    while (done < mend) {
        long want = mend - done, r, a, b;
        if (want > (long)sizeof(vbuf)) want = (long)sizeof(vbuf);
        r = sys_read(fd, vbuf, want);
        if (r <= 0) { errputs("short read (payload)"); sys_close(fd); return 1; }
        cflash = crc32_upd(cflash, vbuf, (int)r);
        a = done > mstart ? done : mstart;
        b = done + r < mend ? done + r : mend;
        if (b > a) cpay = crc32_upd(cpay, vbuf + (a - done), (int)(b - a));
        done += r;
    }
    cflash ^= 0xFFFFFFFFu;
    cpay ^= 0xFFFFFFFFu;
    oputs("crc_payload="); oputhex(cpay, 8);
    oputs(" dcrc="); oputhex(dcrc2, 8); oputs("\n");
    if (cpay != dcrc2) { errputs("多镜像载荷 CRC 不匹配"); sys_close(fd); return 1; }
    if (pread_all(fd, m, 4, mstart + 12 + kern) != 4
        || m[0] != 'q' || m[1] != 's' || m[2] != 'h' || m[3] != 's') {
        errputs("rootfs 不是 squashfs"); sys_close(fd); return 1;
    }
    oputs("rootfs_format=squashfs3-be-lzma\nstatus=valid\n"); oflush();
    sys_close(fd);
    return 0;
}

/* ---- I²C (r34) ----------------------------------------------------------
 * 内核已经编进 CONFIG_I2C_CHARDEV=y（avalanche I²C，400 kHz），所以 /dev/i2c-N
 * 可以直接用。这三个子命令够做"这条总线活着吗、上面挂了什么"：
 *
 *   sbflash i2c <bus> scan                  扫 0x08..0x77（谁 ACK 谁就在）
 *   sbflash i2c <bus> get <addr> [reg]      读 1 字节（给 reg 就先写寄存器地址）
 *   sbflash i2c <bus> set <addr> <reg> <v>  写 1 字节
 *
 * 注意 ioctl 是 ARM 大端下的 i2c-dev（I2C_RDWR = 0x0707，宏里不带 sizeof）。
 */
#define I2C_RDWR 0x0707u

struct i2c_msg {
    u16 addr;
    u16 flags;
    u16 len;
    u8 *buf;
};

struct i2c_rdwr_ioctl_data {
    struct i2c_msg *msgs;
    u32 nmsgs;
};

static int i2c_open(int bus)
{
    char path[24];
    int i = 0;
    int fd;
    path[i++] = '/'; path[i++] = 'd'; path[i++] = 'e'; path[i++] = 'v';
    path[i++] = '/'; path[i++] = 'i'; path[i++] = '2'; path[i++] = 'c';
    path[i++] = '-';
    if (bus >= 10) path[i++] = (char)('0' + bus / 10);
    path[i++] = (char)('0' + bus % 10);
    path[i] = 0;
    fd = (int)sys_open(path, O_RDWR);
    return fd;
}

/* 读 addr 的 1 个字节；reg >= 0 时先写寄存器地址。返回 0/-1 */
static int i2c_read1(int fd, int addr, int reg, u8 *out)
{
    u8 r = (u8)reg;
    struct i2c_msg m[2];
    struct i2c_rdwr_ioctl_data d;
    int n = 0;
    if (reg >= 0) {
        m[0].addr = (u16)addr; m[0].flags = 0; m[0].len = 1; m[0].buf = &r;
        n = 1;
    }
    m[n].addr = (u16)addr; m[n].flags = 1 /* I2C_M_RD */; m[n].len = 1; m[n].buf = out;
    d.msgs = m;
    d.nmsgs = (u32)(n + 1);
    return sys_ioctl(fd, I2C_RDWR, &d) < 0 ? -1 : 0;
}

static int i2c_write2(int fd, int addr, u8 reg, u8 val)
{
    u8 b[2];
    struct i2c_msg m;
    struct i2c_rdwr_ioctl_data d;
    b[0] = reg; b[1] = val;
    m.addr = (u16)addr; m.flags = 0; m.len = 2; m.buf = b;
    d.msgs = &m;
    d.nmsgs = 1;
    return sys_ioctl(fd, I2C_RDWR, &d) < 0 ? -1 : 0;
}

static int do_i2c(int argc, char **argv)
{
    int bus, fd, addr;
    u8 v;

    if (argc < 4) { errputs("usage: sbflash i2c <bus> scan|get|set ..."); return 1; }
    bus = (int)atoi_(argv[2]);
    if (bus < 0 || bus > 9) { errputs("bad bus"); return 1; }
    fd = i2c_open(bus);
    if (fd < 0) { errputs("cannot open /dev/i2c-N（先确认 udev 建了这个节点）"); return 1; }

    if (streq(argv[3], "scan")) {
        int a, found = 0;
        oputs("bus="); oputdec((u32)bus); oputs("\n");
        for (a = 0x08; a <= 0x77; a++) {
            if (i2c_read1(fd, a, -1, &v) == 0) {
                oputs("found "); oputhex((u32)a, 2); oputs("\n");
                found++;
            }
        }
        oputs("devices="); oputdec((u32)found); oputs("\n");
        oflush();
        sys_close(fd);
        return 0;
    }
    if (argc < 5) { errputs("usage: sbflash i2c <bus> get|set <addr> ..."); sys_close(fd); return 1; }
    addr = numarg(argv[4]);
    if (addr < 0x08 || addr > 0x7f) { errputs("bad address（0x08..0x77，可写 0x50 也可写 80）"); sys_close(fd); return 1; }

    if (streq(argv[3], "get")) {
        int reg = (argc >= 6) ? numarg(argv[5]) : -1;
        if (argc >= 6 && (reg < 0 || reg > 0xff)) { errputs("bad register"); sys_close(fd); return 1; }
        if (i2c_read1(fd, addr, reg, &v) != 0) { errputs("read failed (NACK?)"); sys_close(fd); return 1; }
        oputs("addr="); oputhex((u32)addr, 2);
        if (reg >= 0) { oputs(" reg="); oputhex((u32)reg, 2); }
        oputs(" value="); oputhex((u32)v, 2);
        oputs(" ("); oputdec((u32)v); oputs(")\n");
        oflush();
        sys_close(fd);
        return 0;
    }
    if (streq(argv[3], "set")) {
        int reg, val;
        if (argc < 7) { errputs("usage: sbflash i2c <bus> set <addr> <reg> <value>"); sys_close(fd); return 1; }
        reg = numarg(argv[5]);
        val = numarg(argv[6]);
        if (reg < 0 || reg > 0xff || val < 0 || val > 0xff) {
            errputs("bad register/value（0..0xff，可写 0x1f 也可写 31）");
            sys_close(fd); return 1;
        }
        if (i2c_write2(fd, addr, (u8)reg, (u8)val) != 0) { errputs("write failed"); sys_close(fd); return 1; }
        oputs("ok=1\n"); oflush();
        sys_close(fd);
        return 0;
    }
    errputs("usage: sbflash i2c <bus> scan|get|set");
    sys_close(fd);
    return 1;
}

/* ---- clock (r31) --------------------------------------------------------
 * 这台机器没有 RTC、也没跑 NTP，开机就是 1970 —— 于是 wget 的 HTTPS 证书
 * 校验必然失败。浏览器知道正确时间，所以由网页把 Date.now() 送过来。
 * 注意 ARM OABI/EABI 的 2.6.18 里 time_t 是 32 位。
 */
static int do_settime(long t)
{
    u32 tv[2];
    long r;
    if (t <= 0) { errputs("bad epoch"); return 1; }
    tv[0] = (u32)t;
    tv[1] = 0;
    r = sc4(SYS_settimeofday, (long)tv, 0, 0, 0);
    if (r < 0) { errputs("settimeofday failed"); return 1; }
    oputs("epoch="); oputdec((u32)t); oputs("\nok=1\n"); oflush();
    return 0;
}

static long now_epoch(void)
{
    u32 tv[2];
    tv[0] = tv[1] = 0;
    if (sc4(SYS_gettimeofday, (long)tv, 0, 0, 0) < 0) return 0;
    return (long)tv[0];
}

/* ---- tiny HTTP/CGI frontend ---------------------------------------------
 * Serves the same API the browser UI talks to.  Everything is done here (no
 * shell applets, no CGI shell quirks): the CGI on the web server is a 2-line
 * shim that exec()s `sbflash www`.
 *   GET  /cgi-bin/api?cmd=status|parts|env|envset|backup|flash|log|reboot
 *   POST /cgi-bin/api?cmd=upload      (raw body = firmware image)
 */
static int file_read_all(const char *path, u8 *dst, int max)
{
    int fd = (int)sys_open(path, O_RDONLY);
    int got = 0;
    if (fd < 0) return -1;
    while (got < max - 1) {
        long r = sys_read(fd, dst + got, max - 1 - got);
        if (r <= 0) break;
        got += (int)r;
    }
    dst[got] = 0;
    sys_close(fd);
    return got;
}

/* find "key:" (or "key=") and copy the value up to a space/newline */
static int pick(const char *text, const char *key, char *out, int max)
{
    int i, k;
    for (i = 0; text[i]; i++) {
        if (i && text[i - 1] != '\n') continue;
        for (k = 0; key[k] && text[i + k] == key[k]; k++) ;
        if (key[k]) continue;
        {
            int j = i + k, o = 0;
            while (text[j] == ' ' || text[j] == ':' || text[j] == '\t' || text[j] == '=') j++;
            while (text[j] && text[j] != '\n' && text[j] != ' ' && o < max - 1) out[o++] = text[j++];
            out[o] = 0;
            return o;
        }
    }
    if (max) out[0] = 0;
    return -1;
}

static void hdr(const char *type, const char *extra)
{
    oputs("Content-Type: "); oputs(type); oputs("\r\n");
    if (extra) { oputs(extra); oputs("\r\n"); }
    oputs("Cache-Control: no-store\r\n\r\n");
}

static int hexval(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

/* value of ?key=... from a query string, percent-decoded */
static int qs_value(const char *qs, const char *key, char *out, int max)
{
    int i, k, o = 0;
    if (!qs) { if (max) out[0] = 0; return -1; }
    for (i = 0; qs[i]; i++) {
        if (i && qs[i - 1] != '&') continue;
        for (k = 0; key[k] && qs[i + k] == key[k]; k++) ;
        if (key[k] || qs[i + k] != '=') continue;
        i += k + 1;
        while (qs[i] && qs[i] != '&' && o < max - 1) {
            if (qs[i] == '%' && hexval(qs[i + 1]) >= 0 && hexval(qs[i + 2]) >= 0) {
                out[o++] = (char)(hexval(qs[i + 1]) * 16 + hexval(qs[i + 2]));
                i += 3;
            } else if (qs[i] == '+') { out[o++] = ' '; i++; }
            else out[o++] = qs[i++];
        }
        out[o] = 0;
        return o;
    }
    if (max) out[0] = 0;
    return -1;
}

static const char *find_str(const char *h, const char *n)
{
    int i, j;
    for (i = 0; h[i]; i++) {
        for (j = 0; n[j] && h[i + j] == n[j]; j++) ;
        if (!n[j]) return h + i;
    }
    return 0;
}

static void cmd_status(void)
{
    char tmp[256], v[96];
    int n;
    hdr("text/plain", 0);
    n = file_read_all("/etc/versions", (u8 *)tmp, sizeof(tmp));
    if (n > 0 && pick(tmp, "VERSION", v, sizeof(v)) > 0) {
        oputs("version="); oputs(v); oputs("\n");
    } else {
        oputs("version=1.0.6.15\n");
    }
    oputs("epoch="); oputdec((u32)now_epoch()); oputs("\n");
    n = file_read_all("/proc/version", (u8 *)tmp, sizeof(tmp));
    if (n > 0) {
        int i;
        for (i = 0; i < n && tmp[i] != '\n' && i < 80; i++) tmp[i] = tmp[i];
        tmp[i] = 0;
        oputs("kernel="); oputs(tmp); oputs("\n");
    }
    n = file_read_all("/proc/uptime", (u8 *)tmp, sizeof(tmp));
    if (n > 0 && pick(tmp, "", v, sizeof(v)) >= 0) { /* fallthrough */ }
    if (n > 0) {
        int i = 0;
        while (tmp[i] && tmp[i] != '.' && tmp[i] != ' ') i++;
        tmp[i] = 0;
        oputs("uptime="); oputs(tmp); oputs(" 秒\n");
    }
    n = file_read_all("/proc/meminfo", (u8 *)tmp, sizeof(tmp));
    if (n > 0) {
        char tot[24], fre[24];
        if (pick(tmp, "MemTotal", tot, sizeof(tot)) > 0 &&
            pick(tmp, "MemFree", fre, sizeof(fre)) > 0) {
            oputs("mem="); oputs(tot); oputs(" kB 总 / "); oputs(fre); oputs(" kB 空闲\n");
        }
    }
    {
        int part = find_mtd("env1");
        long size;
        if (part < 0) part = 1;
        size = env_read(part, envbuf);
        if (size > 0) {
            long i;
            for (i = ENV_HDR; i < size && envbuf[i]; i += slen((const char *)envbuf + i) + 1) {
                if (envbuf[i] == 'A' && envbuf[i + 1] == 'C' && envbuf[i + 2] == 'T') {
                    const char *e = (const char *)envbuf + i;
                    if (e[0] == 'A' && e[8] == '=') {
                        oputs("actimage="); oputs(e + 9); oputs("\n");
                    }
                }
                if (envbuf[i] == 'i' && envbuf[i + 1] == 'p' && envbuf[i + 2] == 'a') {
                    const char *e = (const char *)envbuf + i;
                    if (e[0] == 'i' && e[6] == '=') { oputs("ip="); oputs(e + 7); oputs("\n"); }
                }
            }
        }
    }
    /* 网口：/sys 的 carrier 可靠；速率只有 cpmac_link 里有，而它可能滞后 ——
     * 所以原样把驱动那行透出来，不假装是实时值。 */
    {
        char cl[160], cs[8];
        int cn, ncar = file_read_all("/sys/class/net/eth0/carrier", (u8 *)cs, sizeof(cs) - 1);
        if (ncar > 0 && (cs[0] == '0' || cs[0] == '1')) {
            oputs("link="); oputs(cs[0] == '1' ? "up" : "down"); oputs("\n");
        } else {
            oputs("link=unknown\n");
        }
        cn = file_read_all("/proc/avalanche/cpmac_link", (u8 *)cl, sizeof(cl) - 1);
        if (cn > 0) {
            const char *p;
            int k;
            cl[cn] = 0;
            p = find_str(cl, "Link State: ");
            if (p) {
                p += 12;
                for (k = 0; p[k] && p[k] != '\n' && k < 60; k++) ;
                oputs("link_drv=");
                {
                    int m;
                    for (m = 0; m < k; m++) oputc(p[m]);
                }
                oputs("\n");
            }
        }
    }
    oputs("mtd=");
    {
        int n2 = file_read_all("/proc/mtd", (u8 *)tmp, sizeof(tmp));
        int lines = 0, i;
        for (i = 0; i < n2; i++) if (tmp[i] == '\n') lines++;
        oputdec((u32)lines);
    }
    oputs(" 个分区\n");
}

static void cmd_parts(void)
{
    char tmp[1024];
    int n = file_read_all("/proc/mtd", (u8 *)tmp, sizeof(tmp));
    int i = 0;
    hdr("text/plain", 0);
    while (i < n) {
        int j = i;
        while (j < n && tmp[j] != '\n') j++;
        if (j > i && tmp[i] == 'm' && tmp[i + 1] == 't' && tmp[i + 2] == 'd') {
            int k = i + 3, num = 0;
            while (k < j && tmp[k] >= '0' && tmp[k] <= '9') num = num * 10 + (tmp[k++] - '0');
            oputdec((u32)num); oputc('|');
            /* name is between the first '"' and the next '"' */
            {
                int a = i;
                while (a < j && tmp[a] != '"') a++;
                a++;
                {
                    int b = a;
                    while (b < j && tmp[b] != '"') b++;
                    while (a < b) oputc(tmp[a++]);
                }
            }
            oputs("|");
            /* size: second field after the colon */
            {
                int a = i;
                while (a < j && tmp[a] != ':') a++;
                a++;
                while (a < j && tmp[a] == ' ') a++;
                while (a < j && tmp[a] != ' ') oputc(tmp[a++]);
            }
            oputs("\n");
        }
        i = j + 1;
    }
}

static int do_www(const char *qs, const char *method, const char *clen)
{
    char cmd[24], slot[8], part[16];

    qs_value(qs, "cmd", cmd, sizeof(cmd));
    if (!cmd[0]) { hdr("text/plain", 0); oputs("ok=1\n"); return 0; }

    if (streq(cmd, "status")) { cmd_status(); oflush(); return 0; }

    if (streq(cmd, "parts")) { cmd_parts(); oflush(); return 0; }

    if (streq(cmd, "env")) { hdr("text/plain", 0); return do_envget(); }

    if (streq(cmd, "envset") || streq(cmd, "envunset")) {
        char k[96], v[256];
        qs_value(qs, "k", k, sizeof(k));
        if (!k[0]) { hdr("text/plain", 0); oputs("ok=0\nerror=missing k\n"); oflush(); return 0; }
        if (streq(cmd, "envunset")) { hdr("text/plain", 0); oputs("ok=1\n");
            do_envmod(k, "", 1); oflush(); return 0; }
        qs_value(qs, "v", v, sizeof(v));
        hdr("text/plain", 0);
        oputs("ok=1\n");
        do_envmod(k, v, 0);
        oflush();
        return 0;
    }

    if (streq(cmd, "backup")) {
        int num;
        qs_value(qs, "part", part, sizeof(part));
        num = atoi_(part);
        {
            int fd = mtd_open(num, O_RDONLY);
            struct mtd_info_user info;
            long left;
            if (fd < 0) { hdr("text/plain", 0); oputs("ok=0\nerror=no such partition\n"); oflush(); return 0; }
            if (mtd_info(fd, num, &info) < 0) { sys_close(fd); return 0; }
            hdr("application/octet-stream", "Content-Disposition: attachment; filename=mtd.bin");
            oflush();
            left = (long)info.size;
            while (left > 0) {
                long want = left < (long)sizeof(buf) ? left : (long)sizeof(buf);
                long r = sys_read(fd, buf, want), off = 0;
                if (r <= 0) break;
                while (off < r) {
                    long w = sys_write(1, buf + off, r - off);
                    if (w <= 0) break;
                    off += w;
                }
                left -= r;
            }
            sys_close(fd);
            return 0;
        }
    }

    if (streq(cmd, "upload")) {
        int fd = (int)sys_open("/var/tmp/upload.bin", O_WRONLY | O_CREAT | O_TRUNC);
        long want = atoi_(clen), got = 0;
        if (fd < 0) { hdr("text/plain", 0); oputs("ok=0\nerror=cannot create /var/tmp/upload.bin\n"); oflush(); return 0; }
        while (got < want) {
            long n = want - got;
            long r;
            if (n > (long)sizeof(buf)) n = (long)sizeof(buf);
            r = sys_read(0, buf, n);
            if (r <= 0) break;
            {
                long off = 0;
                while (off < r) {
                    long w = sys_write(fd, buf + off, r - off);
                    if (w <= 0) break;
                    off += w;
                }
            }
            got += r;
        }
        sys_close(fd);
        hdr("text/plain", 0);
        if (got != want) { oputs("ok=0\nerror=short upload\n"); oflush(); return 0; }
        {
            int rc = do_verify("/var/tmp/upload.bin");
            oflush();
            if (rc != 0) { oputs("ok=0\nerror=verify failed\n"); oflush(); return 0; }
        }
        oputs("ok=1\nsize="); oputdec((u32)got); oputs("\nstatus=valid\n");
        oflush();
        return 0;
    }

    if (streq(cmd, "flash")) {
        char nm[16];
        int num, act_part = find_mtd("env1");
        int i, act = -1;
        qs_value(qs, "slot", slot, sizeof(slot));
        if (!slot[0]) { hdr("text/plain", 0); oputs("ok=0\nerror=missing slot\n"); oflush(); return 0; }
        nm[0] = 'U'; nm[1] = 'B'; nm[2] = 'F'; nm[3] = 'I';
        nm[4] = slot[0];
        nm[5] = 0;
        if (!streq(slot, "1") && !streq(slot, "2")) {
            hdr("text/plain", 0); oputs("ok=0\nerror=bad slot\n"); oflush(); return 0;
        }
        /* which slot is running? */
        if (act_part < 0) act_part = 1;
        {
            long size = env_read(act_part, envbuf);
            if (size > 0) {
                for (i = ENV_HDR; i < size && envbuf[i]; i += slen((const char *)envbuf + i) + 1) {
                    const char *e = (const char *)envbuf + i;
                    if (e[0] == 'A' && e[1] == 'C' && e[2] == 'T' && e[3] == 'I' && e[8] == '=')
                        act = e[9] - '0';
                }
            }
        }
        if (act == slot[0] - '0') {
            hdr("text/plain", 0); oputs("ok=0\nerror=该镜像正在运行，请选另一份\n"); oflush(); return 0;
        }
        num = find_mtd(nm);
        if (num < 0) { hdr("text/plain", 0); oputs("ok=0\nerror=no such partition\n"); oflush(); return 0; }
        hdr("text/plain", 0);
        if (do_verify("/var/tmp/upload.bin") != 0) { oputs("ok=0\nerror=verify failed\n"); oflush(); return 0; }
        oflush();
        if (do_write(num, "/var/tmp/upload.bin") != 0) { oputs("ok=0\nerror=write failed\n"); oflush(); return 0; }
        oflush();
        if (do_envmod("ACTIMAGE", slot, 0) != 0) { oputs("ok=0\nerror=env failed\n"); oflush(); return 0; }
        oputs("ok=1\n");
        oflush();
        return 0;
    }

    if (streq(cmd, "recv")) {
        /* 流式写：请求体就是镜像，直接进 flash（不落 /var，不占内存） */
        int num, act_part = find_mtd("env1"), act = -1, i;
        char nm[16];
        qs_value(qs, "slot", slot, sizeof(slot));
        qs_value(qs, "part", part, sizeof(part));
        if (!slot[0]) { hdr("text/plain", 0); oputs("ok=0\nerror=missing slot\n"); oflush(); return 0; }
        if (!streq(slot, "1") && !streq(slot, "2")) {
            hdr("text/plain", 0); oputs("ok=0\nerror=bad slot\n"); oflush(); return 0;
        }
        if (act_part < 0) act_part = 1;
        {
            long size = env_read(act_part, envbuf);
            if (size > 0) {
                for (i = ENV_HDR; i < size && envbuf[i]; i += slen((const char *)envbuf + i) + 1) {
                    const char *e = (const char *)envbuf + i;
                    if (e[0] == 'A' && e[1] == 'C' && e[2] == 'T' && e[3] == 'I' && e[8] == '=')
                        act = e[9] - '0';
                }
            }
        }
        if (act == slot[0] - '0') {
            hdr("text/plain", 0); oputs("ok=0\nerror=该镜像正在运行，请选另一份\n"); oflush(); return 0;
        }
        nm[0] = 'U'; nm[1] = 'B'; nm[2] = 'F'; nm[3] = 'I'; nm[4] = slot[0]; nm[5] = 0;
        num = find_mtd(nm);
        if (num < 0) { hdr("text/plain", 0); oputs("ok=0\nerror=no such partition\n"); oflush(); return 0; }
        /* 先收完整个 body 再吐响应：浏览器一旦看到早响应就可能中断上传 */
        {
            int rc = do_recv(num, atoi_(clen), 1);
            hdr("text/plain", 0);
            if (rc != 0) { oputs("ok=0\nerror=recv failed\n"); oflush(); return 0; }
        }
        if (do_envmod("ACTIMAGE", slot, 0) != 0) { oputs("ok=0\nerror=env failed\n"); oflush(); return 0; }
        oputs("ok=1\n");
        oflush();
        return 0;
    }

    if (streq(cmd, "check")) {
        int num;
        char nm[16];
        qs_value(qs, "slot", slot, sizeof(slot));
        if (streq(slot, "1") || streq(slot, "2")) {
            nm[0] = 'U'; nm[1] = 'B'; nm[2] = 'F'; nm[3] = 'I'; nm[4] = slot[0]; nm[5] = 0;
        } else {
            qs_value(qs, "part", part, sizeof(part));
            nm[0] = 0;
        }
        if (nm[0]) num = find_mtd(nm); else num = atoi_(part);
        hdr("text/plain", 0);
        return do_check(num) == 0 ? 0 : 1;
    }

    if (streq(cmd, "settime")) {
        char t[24];
        qs_value(qs, "t", t, sizeof(t));
        hdr("text/plain", 0);
        return do_settime((long)atoi_(t)) == 0 ? 0 : 1;
    }

    if (streq(cmd, "log")) {
        char tmp[2048];
        int n = file_read_all("/var/log/messages", (u8 *)tmp, sizeof(tmp));
        hdr("text/plain", 0);
        if (n <= 0) oputs("(no /var/log/messages; use the serial console for dmesg)\n");
        else { oputs(tmp); oputs("\n"); }
        oflush();
        return 0;
    }

    if (streq(cmd, "reboot")) {
        extern long sys_reboot_call(u32, u32, u32, u32);
        hdr("text/plain", 0);
        oputs("ok=1\nrebooting=1\n");
        oflush();
        sys_reboot_call(0xfee1dead, 672274793, 0x01234567, 0);
        return 0;
    }

    hdr("text/plain", 0);
    oputs("ok=0\nerror=unknown cmd\n");
    oflush();
    return 0;
}

long sys_reboot_call(u32 magic1, u32 magic2, u32 cmd, u32 arg)
{
    return sc4(SYS_reboot, (long)magic1, (long)magic2, (long)cmd, (long)arg);
}

/* ---- entry -------------------------------------------------------------- */
int sbflash_main(int argc, char **argv);

__attribute__((naked)) void _start(void)
{
    __asm__ volatile(
        "mov  r0, sp\n\t"      /* argc at [sp]      */
        "ldr  r1, [r0]\n\t"    /* argc              */
        "add  r2, r0, #4\n\t"  /* argv = sp + 4     */
        "mov  r0, r1\n\t"
        "mov  r1, r2\n\t"
        "bl   sbflash_main\n\t"
        "mov  r7, #1\n\t"      /* exit(ret)         */
        "svc  #0\n\t");
}

int sbflash_main(int argc, char **argv)
{
    crc_init();
    if (argc < 2) {
        errputs("usage: sbflash info | dump <n> <out> | verify <file> | "
                "write <n> <file> | recv <n> < image | check <n> | settime <epoch> | "
                "i2c <bus> scan|get|set ... | "
                "envget | envset <k> <v> | envunset <k> | "
                "www <query> <method> <length> | tty [set]");
        return 2;
    }
    if (streq(argv[1], "info")) return do_info();
    if (streq(argv[1], "envget") && argc == 2) return do_envget();
    if (streq(argv[1], "envset") && argc == 4) return do_envmod(argv[2], argv[3], 0);
    if (streq(argv[1], "envunset") && argc == 3) return do_envmod(argv[2], "", 1);
    if (streq(argv[1], "www"))
        return do_www(argc > 2 ? argv[2] : "", argc > 3 ? argv[3] : "",
                      argc > 4 ? argv[4] : "0");
    if (streq(argv[1], "tty")) return do_tty(argc > 2 && streq(argv[2], "set"));
    if (streq(argv[1], "recv") && argc == 3) return do_recv(atoi_(argv[2]), 0, 0);
    if (streq(argv[1], "check") && argc == 3) return do_check(atoi_(argv[2]));
    if (streq(argv[1], "i2c")) return do_i2c(argc, argv);
    if (streq(argv[1], "settime") && argc == 3) return do_settime((long)atoi_(argv[2]));
    if (streq(argv[1], "dump") && argc == 4) return do_dump(atoi_(argv[2]), argv[3]);
    if (streq(argv[1], "verify") && argc == 3) return do_verify(argv[2]);
    if (streq(argv[1], "write") && argc == 4) return do_write(atoi_(argv[2]), argv[3]);
    errputs("bad usage");
    return 2;
}
