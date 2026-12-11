/*
 * probe3-tls.c —— 确认 TLS（线程指针 TP）在这台内核上是否真的被设上了。
 *
 * 线索：probe2 打到 `S2 raw open ... fd=3 errno=` 就 SIGSEGV —— 崩在读 errno，
 * 而 musl 的 errno 就是 *(TP + off)，TP=0 时立刻段错误。说明 TLS 没设上。
 *
 * T2/T4 用 `mrc p15, 0, rN, c13, c0, 3` 直接读 TPIDRURO。
 * T3 用裸 svc 调 __ARM_NR_set_tls(0xf0005)，绕过 libc。
 * T5 读 kuser 页里的 __kuser_get_tls(0xffff0fe0)（老式 TLS）。
 * 输出全部走原始 write()，不碰 errno。
 */
/* probe3：确认 TLS（线程指针）在这台内核上到底有没有被设上 */
#include <unistd.h>
#include <string.h>

static void w(const char *s) { size_t n = strlen(s); while (n) { long r = write(1, s, n); if (r <= 0) return; s += r; n -= r; } }
static void wn(long v) { char t[24]; int i = 0; char c; if (v < 0) { w("-"); v = -v; } if (!v) { c = '0'; write(1,&c,1); return; } while (v) { t[i++] = (char)('0' + v % 10); v /= 10; } while (i) { c = t[--i]; write(1,&c,1); } }
static void wh(unsigned long v) { const char *h = "0123456789abcdef"; char t[16]; int i = 0; char c; w("0x"); if (!v) { c = '0'; write(1,&c,1); return; } while (v) { t[i++] = h[v & 15]; v >>= 4; } while (i) { c = t[--i]; write(1,&c,1); } }

static inline long raw_svc(long nr, long arg)
{
    register long r0 asm("r0") = arg;
    register long r7 asm("r7") = nr;
    asm volatile("svc #0" : "+r"(r0) : "r"(r7) : "memory");
    return r0;
}
static inline unsigned long read_tp(void)
{
    unsigned long tp;
    asm volatile("mrc p15, 0, %0, c13, c0, 3" : "=r"(tp));
    return tp;
}

static char tlsbuf[64] __attribute__((aligned(8)));

int main(void)
{
    long rc;
    w("T1 start\n");

    w("T2 tp(现在) = "); wh(read_tp()); w("\n");

    rc = raw_svc(0xf0005, (long)tlsbuf);      /* __ARM_NR_set_tls */
    w("T3 set_tls(0xf0005) 返回 "); wn(rc); w("  (0=成功, -38=ENOSYS 内核没有)\n");

    w("T4 tp(之后) = "); wh(read_tp()); w("\n");

    {   /* kuser 页里的 __kuser_get_tls：老式 TLS */
        unsigned long (*kget)(void) = (unsigned long (*)(void))0xffff0fe0UL;
        w("T5 kuser_get_tls = "); wh(kget()); w("\n");
    }

    w("T6 done\n");
    return 0;
}
