/*
 * probe7-ptrace.c - 用 ptrace 抓出崩溃那一刻的 PC/LR/SP。
 *
 * 为什么需要它：这台机器是 ARM 2.6.18，用户态 SIGSEGV 时内核不打任何日志，
 * `dmesg` 里什么都没有，shell 只会说一句 Segmentation fault。没有 PC 就只能猜。
 * 这个探针自己 fork + PTRACE_TRACEME + execve 目标程序，等它收到致命信号时
 * 用 PTRACE_GETREGS（ARM 的 struct pt_regs 是 18 个 32 位字：r0..r15, cpsr,
 * orig_r0）把寄存器全读出来。
 *
 * 用法：
 *   probe7 /bin/busybox-musl awk 'BEGIN{print 6*7}'
 *   probe7 /bin/busybox-musl httpd -h /www2
 *
 * 输出：
 *   exec ok
 *   signal 11   PC=0009e660  LR=0009e1a4  SP=7eb5ed10  R0=...
 *   no crash (exit=0) / exit=N
 *
 * 纯 raw syscall，不依赖 libc（连 _start 都是自己的），所以它自己绝不会因为
 * musl 的某个函数出问题而挂掉。
 */
typedef unsigned int u32;
typedef unsigned long ulong;

#define SYS_exit      1
#define SYS_fork      2
#define SYS_write     4
#define SYS_execve   11
#define SYS_ptrace   26
#define SYS_kill     37
#define SYS_wait4   114

#define PTRACE_TRACEME   0
#define PTRACE_CONT      7
#define PTRACE_GETREGS  12
#define PTRACE_DETACH   17

static long sc4(long n, long a, long b, long c, long d)
{
    register long r7 __asm__("r7") = n;
    register long r0 __asm__("r0") = a;
    register long r1 __asm__("r1") = b;
    register long r2 __asm__("r2") = c;
    register long r3 __asm__("r3") = d;
    __asm__ volatile("svc #0" : "+r"(r0)
                     : "r"(r7), "r"(r1), "r"(r2), "r"(r3) : "memory");
    return r0;
}

static void outs(const char *s)
{
    long n = 0;
    while (s[n]) n++;
    sc4(SYS_write, 1, (long)s, n, 0);
}

static void outhex(u32 v)
{
    char b[11];
    int i;
    b[0] = '0'; b[1] = 'x';
    for (i = 0; i < 8; i++) {
        int d = (v >> (28 - i * 4)) & 0xf;
        b[2 + i] = (char)(d < 10 ? '0' + d : 'a' + d - 10);
    }
    b[10] = 0;
    outs(b);
}

static void outdec(long v)
{
    char b[24];
    int i = 23;
    unsigned long u = (unsigned long)v;
    b[i] = 0;
    if (v < 0) { outs("-"); u = (unsigned long)(-v); }
    do { b[--i] = (char)('0' + (u % 10)); u /= 10; } while (u);
    outs(b + i);
}

int probe7_main(int argc, char **argv);

int probe7_main(int argc, char **argv)
{
    int pid, status = 0, printed;
    u32 regs[18];
    long r;

    if (argc < 2) {
        outs("usage: probe7 <program> [args...]\n");
        return 2;
    }

    pid = (int)sc4(SYS_fork, 0, 0, 0, 0);
    if (pid == 0) {
        sc4(SYS_ptrace, PTRACE_TRACEME, 0, 0, 0);
        sc4(SYS_execve, (long)argv[1], (long)(argv + 1), 0, 0);
        outs("execve failed\n");
        sc4(SYS_exit, 127, 0, 0, 0);
    }
    if (pid < 0) { outs("fork failed\n"); return 1; }

    /* 第一次 wait：execve 之后停在 SIGTRAP；之后每次停下来先看是哪个信号。
     * ★ 关键教训（r29 第一次实测）：对普通信号用 PTRACE_CONT(…, 0) 继续会把
     *   SIGSEGV ""吃掉""，进程带着异常状态往下跑，于是打印出来的 PC 落在一堆
     *   无害指令上。必须先把现场寄存器读出来，再把信号原样递回去让它死。 */
    r = sc4(SYS_wait4, pid, (long)&status, 0, 0);
    if (r < 0) { outs("wait4 #1 failed\n"); return 1; }
    outs("exec ok\n");

    printed = 0;
    for (;;) {
        int sig, killed;
        if ((status & 0x7f) == 0) {              /* WIFEXITED */
            outs("exit="); outdec((status >> 8) & 0xff); outs("\n");
            return printed ? 1 : 0;
        }
        killed = ((status & 0x7f) != 0x7f);      /* WIFSIGNALED */
        sig = killed ? (status & 0x7f) : ((status >> 8) & 0xff);
        if (killed) {
            outs("died by signal "); outdec(sig); outs("\n");
            return 1;
        }
        if (sig == 5 /*SIGTRAP*/ && !printed) {  /* execve 的初始 stop */
            sc4(SYS_ptrace, PTRACE_CONT, pid, 0, 0);
        } else if (!printed) {
            outs("signal "); outdec(sig); outs("   ");
            if (sc4(SYS_ptrace, PTRACE_GETREGS, pid, 0, (long)regs) == 0) {
                outs("PC="); outhex(regs[15]);
                outs(" LR="); outhex(regs[14]);
                outs(" SP="); outhex(regs[13]);
                outs("\n     R0="); outhex(regs[0]);
                outs(" R1="); outhex(regs[1]);
                outs(" R2="); outhex(regs[2]);
                outs(" R3="); outhex(regs[3]);
                outs(" R4="); outhex(regs[4]);
                outs(" R5="); outhex(regs[5]);
                outs(" R6="); outhex(regs[6]);
                outs(" R7="); outhex(regs[7]);
                outs("\n     R8="); outhex(regs[8]);
                outs(" R9="); outhex(regs[9]);
                outs(" R10="); outhex(regs[10]);
                outs(" FP="); outhex(regs[11]);
                outs(" IP="); outhex(regs[12]);
                outs(" CPSR="); outhex(regs[16]);
                outs("\n");
            } else {
                outs("PTRACE_GETREGS failed\n");
            }
            printed = 1;
            sc4(SYS_ptrace, PTRACE_CONT, pid, 0, sig);   /* 把信号递回去 */
        } else {
            sc4(SYS_ptrace, PTRACE_CONT, pid, 0, sig);
        }
        r = sc4(SYS_wait4, pid, (long)&status, 0, 0);
        if (r < 0) { outs("wait4 failed\n"); return 1; }
    }
}

__attribute__((naked)) void _start(void)
{
    __asm__ volatile(
        "mov  r0, sp\n\t"
        "ldr  r1, [r0]\n\t"
        "add  r2, r0, #4\n\t"
        "mov  r0, r1\n\t"
        "mov  r1, r2\n\t"
        "bl   probe7_main\n\t"
        "mov  r7, #1\n\t"
        "svc  #0\n\t");
}
