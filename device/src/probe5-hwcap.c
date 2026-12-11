/* probe5：读 AT_HWCAP（看内核有没有宣称 TLS 支持）+ 验证 musl 的 errno 路径 */
#include <unistd.h>
#include <string.h>
#include <errno.h>
#include <fcntl.h>

static void w(const char *s) { size_t n = strlen(s); while (n) { long r = write(1, s, n); if (r <= 0) return; s += r; n -= r; } }
static void wh(unsigned long v) { const char *h = "0123456789abcdef"; char t[16]; int i = 0; char c; w("0x"); if (!v) { c = '0'; write(1,&c,1); return; } while (v) { t[i++] = h[v & 15]; v >>= 4; } while (i) { c = t[--i]; write(1,&c,1); } }
static void wn(long v) { char t[24]; int i = 0; char c; if (v < 0) { w("-"); v = -v; } if (!v) { c = '0'; write(1,&c,1); return; } while (v) { t[i++] = (char)('0' + v % 10); v /= 10; } while (i) { c = t[--i]; write(1,&c,1); } }
static inline unsigned long read_tp(void) { unsigned long tp; asm volatile("mrc p15, 0, %0, c13, c0, 3" : "=r"(tp)); return tp; }

int main(void)
{
    unsigned int buf[64]; int i, fd, n; unsigned long hwcap = 0;
    w("U1 start\n");

    fd = open("/proc/self/auxv", O_RDONLY);
    if (fd >= 0) {
        n = (int)read(fd, buf, sizeof buf);
        close(fd);
        w("U2 auxv 字节数="); wn(n); w("\n");
        for (i = 0; i + 1 < n / 4; i += 2) {
            if (buf[i] == 16) { hwcap = buf[i + 1]; break; }
        }
        w("U3 AT_HWCAP="); wh(hwcap);
        w("  HWCAP_TLS(bit15)="); wn((hwcap >> 15) & 1); w("\n");
    } else w("U2 打不开 /proc/self/auxv\n");

    w("U4 kuser 版本字(0xffff0ffc)="); wn(*(volatile int *)0xffff0ffc); w("\n");
    w("U5 TPIDRURO="); wh(read_tp()); w("\n");
    { unsigned long (*kget)(void) = (unsigned long (*)(void))0xffff0fe0UL;
      w("U6 kuser_get_tls="); wh(kget()); w("\n"); }

    errno = 0;
    { int e = errno; w("U7 errno 读取成功, 值="); wn(e); w("\n"); }
    { int *p = __errno_location(); w("U8 __errno_location()="); wh((unsigned long)p); w("\n"); }

    w("U9 done\n");
    return 0;
}
