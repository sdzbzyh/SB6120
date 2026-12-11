/*
 * probe2-kernel.c —— 第二轮打点：全部输出走原始 write()，不碰 stdio。
 *
 * 起因：probe 跑到 P8（fopen("/proc/cpu/alignment")）时 SIGSEGV。
 * 这一版把 fopen/fgets 拆成 open/read/malloc/fopen 四段单独验：
 *   S1  开始
 *   S2  原始 open("/proc/cpu/alignment")   → fd / errno
 *   S3  原始 read                            → 字节数 + 内容
 *   S5  errno 往返（打开一个不存在的路径）    → 应为 errno=2
 *   S6  malloc(16)  + S7 free
 *   S8  malloc(200000) + S9 free
 *   S10 fopen → S11 fgets → S12 fclose
 *   S13 完成
 */
#define _GNU_SOURCE
#include <unistd.h>
#include <string.h>
#include <stdlib.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>

/* 全部输出走原始 write()，不依赖 stdio，这样崩在哪一目了然 */
static void w(const char *s) { size_t n = strlen(s); while (n) { long r = write(1, s, n); if (r <= 0) return; s += r; n -= r; } }
static void wn(long v)
{
    char t[24]; int i = 0; char c;
    if (v < 0) { w("-"); v = -v; }
    if (v == 0) { c = '0'; write(1, &c, 1); return; }
    while (v > 0) { t[i++] = (char)('0' + (v % 10)); v /= 10; }
    while (i > 0) { c = t[--i]; write(1, &c, 1); }
}
static void wp(const void *p) { wn((long)(size_t)p); }

int main(void)
{
    char buf[64];
    int fd, n; void *p;

    w("S1 start\n");

    fd = open("/proc/cpu/alignment", O_RDONLY);
    w("S2 raw open /proc/cpu/alignment fd="); wn(fd); w(" errno="); wn(errno); w("\n");

    if (fd >= 0) {
        n = (int)read(fd, buf, sizeof buf - 1);
        w("S3 raw read n="); wn(n);
        if (n > 0) { buf[n] = 0; w(" data="); w(buf); }
        w("\n");
        close(fd);
        w("S4 close ok\n");
    }

    errno = 0;
    fd = open("/no/such/file", O_RDONLY);
    w("S5 errno 往返: fd="); wn(fd); w(" errno="); wn(errno); w(" (应 2)\n");

    p = malloc(16);
    w("S6 malloc(16) = "); wp(p); w("\n");
    if (p) { *(char *)p = 'x'; free(p); w("S7 free ok\n"); }

    p = malloc(200000);
    w("S8 malloc(200000) = "); wp(p); w("\n");
    if (p) { ((char *)p)[100] = 'y'; ((char *)p)[199999] = 'z'; free(p); w("S9 free big ok\n"); }

    { FILE *f = fopen("/proc/cpu/alignment", "r");
      w("S10 fopen = "); wp(f); w("\n");
      if (f) {
          if (fgets(buf, sizeof buf, f)) { w("S11 fgets = "); w(buf); }
          else w("S11 fgets 返回 NULL\n");
          fclose(f); w("S12 fclose ok\n");
      } }

    w("S13 全部完成\n");
    return 0;
}
