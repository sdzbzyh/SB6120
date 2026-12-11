/*
 * probe6-libc.c - 找出 musl 在这台机器上到底是哪一个函数崩的。
 *
 * 背景：busybox 1.37 + 自编 armeb musl 已经能跑（echo/sed/ls/uname/wc/printf %f
 * 都正常），但 `awk` 和 `httpd` 一启动就 SIGSEGV。ARM 2.6.18 内核不会给用户态
 * 段错误打印 PC，所以只能自己一项一项试：每做完一项就用 write() 打一个字母
 * （不走 stdio、不碰 errno —— errno 这条已经单独验证过了）。
 *
 * 输出是一个字母序列，最后停在哪里 + 一句 "OK/FAIL"：
 *   A 起   B malloc 1 MB + 写满   C mmap 1 MB   D fork/waitpid
 *   E strtod   F snprintf("%f")   G pow()       H socket/bind/listen
 *   I setjmp/longjmp   J qsort   K regcomp/regexec   L opendir/readdir
 *   M time/localtime   N 大栈帧(64 KB 局部数组)   O 递归 20 万层(栈溢出探测)
 *   Z done
 *
 * 编译（沙箱里）：
 *   /tmp/armeb/cc2.sh -static -o probe6 probe6-libc.c
 */
typedef unsigned int u32;
typedef unsigned long ulong;

#ifdef __arm__
static long sc(long n, long a, long b, long c)
{
    register long r7 __asm__("r7") = n;
    register long r0 __asm__("r0") = a;
    register long r1 __asm__("r1") = b;
    register long r2 __asm__("r2") = c;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r7), "r"(r1), "r"(r2) : "memory");
    return r0;
}
#else
/* 只是为了能在 x86 上把测试逻辑跑一遍（验逻辑，不验 libc） */
extern long write(int, const void *, unsigned long);
extern void _exit(int);
extern int close(int);
static long sc(long n, long a, long b, long c)
{
    if (n == 4) return write((int)a, (const void *)b, (unsigned long)c);
    if (n == 1) { _exit((int)a); return 0; }
    if (n == 6) return close((int)a);
    return -1;
}
#endif
static void outs(const char *s) { long n = 0; while (s[n]) n++; sc(4, 1, (long)s, n); }
static void outc(int c) { char b = (char)c; sc(4, 1, (long)&b, 1); }
#define STEP(c, expr) do { outs(#c ": "); if (expr) outs("OK\n"); else outs("FAIL\n"); } while (0)

/* ---- 引用 libc 符号 ---- */
extern void *malloc(ulong);
extern void free(void *);
extern void *mmap(void *, ulong, int, int, int, long);
extern int fork(void);
extern int vfork(void);
extern int waitpid(int, int *, int);
extern double strtod(const char *, char **);
extern int snprintf(char *, ulong, const char *, ...);
extern double pow(double, double);
extern int socket(int, int, int);
extern int bind(int, const void *, unsigned);
extern int listen(int, int);
extern int setjmp(void *);
extern void qsort(void *, ulong, ulong, int (*)(const void *, const void *));
extern int regcomp(void *, const char *, int);
extern int regexec(const void *, const char *, unsigned, void *, int);
extern void *opendir(const char *);
extern void *readdir(void *);
extern long time(long *);
extern void *localtime(const long *);

static void outs_dec(long v)
{
    char b[24];
    int i = 23;
    unsigned long u = (unsigned long)v;
    b[i] = 0;
    if (v < 0) { outs("-"); u = (unsigned long)(-v); }
    do { b[--i] = (char)('0' + (u % 10)); u /= 10; } while (u);
    outs(b + i);
}

static int cmp(const void *a, const void *b)
{
    int x = *(const int *)a, y = *(const int *)b;
    return x < y ? -1 : (x > y);
}

static void recurse(int n, volatile char *prev)
{
    volatile char buf[256];
    buf[0] = (char)n;
    if (n > 0) recurse(n - 1, buf);
}

int probe6_main(int argc, char **argv);

int probe6_main(int argc, char **argv)
{
    outs("P6 start\n");

    /* A0: 100 KB x3 —— 走 brk 增长（不是 mmap），musl 的堆就在这里长 */
    {
        int k;
        char *p[3];
        int ok = 1;
        for (k = 0; k < 3; k++) {
            p[k] = (char *)malloc(100 * 1024);
            if (!p[k]) ok = 0;
            else { p[k][0] = (char)k; p[k][100 * 1024 - 1] = (char)k; }
        }
        outs("A0 brkheap: ");
        outs(ok ? "OK\n" : "FAIL\n");
        for (k = 0; k < 3; k++) free(p[k]);
    }

    /* A: malloc 1 MB 并真的写一遍 */
    {
        char *p = (char *)malloc(1024 * 1024);
        outs("A malloc: ");
        if (!p) { outs("NULL\n"); }
        else {
            ulong i;
            for (i = 0; i < 1024 * 1024; i += 4096) p[i] = (char)i;
            outs("OK\n");
            free(p);
        }
    }

    /* B: mmap 1 MB */
    {
        char *p = (char *)mmap(0, 1024 * 1024, 3 /*RW*/, 0x22 /*PRIVATE|ANON*/, -1, 0);
        outs("B mmap: ");
        if ((long)p < 0 || !p) { outs("FAIL\n"); }
        else { p[0] = 1; p[4095] = 2; outs("OK\n"); }
    }

    /* C: fork + waitpid */
    {
        int st = -1, pid;
        outs("C fork: ");
        pid = fork();
        if (pid == 0) sc(1, 0, 0, 0);   /* 子进程直接 _exit(0) */
        if (pid < 0) { outs("FAIL\n"); }
        else { waitpid(pid, &st, 0); outs("OK\n"); }
    }

    /* C2: vfork + waitpid（httpd 起 CGI 用的就是这个） */
    {
        int st = -1, pid;
        outs("C2 vfork: ");
        pid = vfork();
        if (pid == 0) sc(1, 0, 0, 0);
        if (pid < 0) { outs("FAIL\n"); }
        else { waitpid(pid, &st, 0); outs("OK\n"); }
    }

    /* D: strtod */
    {
        char *end = 0;
        double d = strtod("3.25", &end);
        outs("D strtod: ");
        outs((d > 3.2 && d < 3.3 && end && *end == 0) ? "OK\n" : "FAIL\n");
    }

    /* E: 浮点格式化 */
    {
        char b[64];
        int n = snprintf(b, sizeof b, "%.3f", 1.5);
        outs("E snprintf: ");
        outs((n == 5 && b[0] == '1') ? "OK\n" : "FAIL\n");
    }

    /* F: libm */
    {
        double d = pow(2.0, 10.0);
        outs("F pow: ");
        outs((d > 1023.9 && d < 1024.1) ? "OK\n" : "FAIL\n");
    }

    /* G: socket 栈（httpd 的第一步） */
    {
        u32 sa[4];
        /* sockaddr_in: family(2) port(2) addr(4) zero(8) —— 大端 */
        sa[0] = 0x00021F90;   /* AF_INET, port 8080 */
        sa[1] = 0x7F000001;   /* 127.0.0.1 */
        sa[2] = 0;
        sa[3] = 0;
        int fd = socket(2 /*AF_INET*/, 1 /*SOCK_STREAM*/, 0);
        outs("G socket: ");
        if (fd < 0) { outs("FAIL\n"); }
        else if (bind(fd, sa, 16) < 0) { outs("bind FAIL\n"); }
        else if (listen(fd, 5) < 0) { outs("listen FAIL\n"); }
        else { outs("OK\n"); sc(6, fd, 0, 0); }
    }

    /* H: setjmp/longjmp（musl 的版本要保存 VFP/sigmask） */
    {
        char jb[256];
        outs("H setjmp: ");
        if (setjmp(jb) == 0) {
            extern void longjmp(void *, int);
            longjmp(jb, 1);            /* 直接跳回来 */
        } else {
            outs("longjmp OK\n");
        }
    }

    /* I: qsort */
    {
        int a[8];
        int i;
        for (i = 0; i < 8; i++) a[i] = 8 - i;
        qsort(a, 8, sizeof(int), cmp);
        outs("I qsort: ");
        outs((a[0] == 1 && a[7] == 8) ? "OK\n" : "FAIL\n");
    }

    /* J: 正则（sed 用 BRE，awk 用 ERE —— 两条路都试） */
    {
        char re[256];
        char m[256];
        outs("J regex: ");
        if (regcomp(re, "a(b+)c", 1 /*REG_EXTENDED*/) != 0) { outs("compile FAIL\n"); }
        else if (regexec(re, "xabbbcy", 1, m, 0) != 0) { outs("exec FAIL\n"); }
        else outs("OK\n");
    }

    /* K: 目录 */
    {
        void *d = opendir("/etc");
        outs("K opendir: ");
        if (!d) outs("FAIL\n");
        else { outs(readdir(d) ? "OK\n" : "empty\n"); }
    }

    /* L: 时间 */
    {
        long t = time(0);
        void *tm = localtime(&t);
        outs("L time: ");
        outs("t="); outs_dec(t);
        outs(" localtime="); outs(tm ? "non-null" : "NULL");
        outs("\n");
    }

    /* M: 64 KB 局部数组（大栈帧） */
    {
        volatile char big[64 * 1024];
        big[0] = 1;
        big[64 * 1024 - 1] = 2;
        outs("M bigstack: OK\n");
    }

    /* N: 深递归，看默认栈到底多大 */
    {
        char seed = 0;
        outs("N deepstack(200k): ");
        recurse(200000, &seed);
        outs("OK\n");
    }

    outs("Z done\n");
    return 0;
}

/* musl 的 crt1.o 负责 _start / __libc_start_main，这里只需要一个 main */
int main(void)
{
    return probe6_main(0, 0);
}
