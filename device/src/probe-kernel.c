/*
 * probe-kernel.c —— 在现代 busybox（musl 静态、ARM 大端 BE32）跑不动时用来定位。
 *
 * 逐项打点，直到哪一条没打印出来，就是崩在哪：
 *   P1  printf / stdio          P2  /var/tmp 两个文件是否一致（校验 cat 拷贝有没有截断）
 *   P3  strncmp/strstr          P4  sched_getaffinity(242)
 *   P5  mmap + munmap           P7  stat(/proc/self/exe) = 文件大小
 *   P8  /proc/cpu/alignment     P9  模拟 busybox 的 applet 名表线性查找
 *   P10 通过函数指针调用        P11 malloc/free 200 KB
 *   P12 varargs（含 %f，验证软浮点路径）
 *
 * 构建：tools/build_busybox_armeb.sh 生成的 cc.sh 包装器
 *   cc.sh -c probe-kernel.c -o probe.o && cc.sh -static -o probe probe.o
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <unistd.h>
#include <errno.h>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/syscall.h>

/* ---- 模拟 busybox 的三张表 ---- */
static const char names[] = "awk\0base64\0cat\0echo\0find\0sed\0wc\0";
static int n_entries = 7;
static int f_awk(void){ return 1; }
static int f_echo(void){ static const char s[]="P15 通过函数指针调用 ok\n"; write(1,s,sizeof s-1); return 0; }
static int f_sed(void){ return 3; }
static int (*const mains[])(void) = { f_awk, f_awk, f_awk, f_echo, f_awk, f_sed, f_awk };

static int lookup(const char *name)
{
    const char *p = names; int i = 0;
    while (*p) {
        int j = 0;
        for (; *p == name[j]; ++j) { if (*p++ == '\0') return i; }
        if (*p > name[j]) return -1;
        while (*p++ != '\0') continue;
        i++;
    }
    return -1;
}
static long filesum(const char *path, long *sz)
{
    int fd = open(path, O_RDONLY);
    if (fd < 0) { *sz = -1; return -1; }
    long total = 0, n; unsigned long sum = 0;
    static unsigned char buf[65536];
    while ((n = read(fd, buf, sizeof buf)) > 0) {
        long k; for (k = 0; k < n; k++) sum = sum * 31 + buf[k];
        total += n;
    }
    close(fd); *sz = total; return (long)sum;
}

int main(void)
{
    char b[160]; long sz; 
    printf("P1 printf ok\n"); fflush(stdout);

    { long s1 = filesum("/var/tmp/bbx", &sz); long z1 = sz;
      long s2 = filesum("/var/tmp/busybox", &sz); long z2 = sz;
      printf("P2 bbx size=%ld sum=%ld | busybox size=%ld sum=%ld | 相同=%s\n",
             z1, s1, z2, s2, (z1==z2 && s1==s2) ? "是" : "否");
      fflush(stdout); }

    printf("P3 strncmp=%d strstr=%s\n", strncmp("--list","--list",6),
           strstr("--list","--list") ? "ok" : "null"); fflush(stdout);

    { unsigned char cs[128]; memset(cs,0,sizeof cs);
      long r = syscall(242, 0, sizeof cs, cs);          /* sched_getaffinity */
      printf("P4 getaffinity rc=%ld mask=%02x%02x%02x%02x\n", r, cs[0],cs[1],cs[2],cs[3]);
      fflush(stdout); }

    { void *p = mmap(0,0x1f000,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
      printf("P5 mmap %p\n", p); fflush(stdout);
      if (p != MAP_FAILED) { munmap((char*)p+0x10000,0xf000); printf("P6 munmap ok\n"); fflush(stdout);} }

    { struct stat st; if (stat("/proc/self/exe",&st)==0) {
          printf("P7 exe size=%ld\n",(long)st.st_size); } else perror("P7 stat");
      fflush(stdout); }

    { FILE *f = fopen("/proc/cpu/alignment","r");
      if (!f) printf("P8 无 /proc/cpu/alignment (errno=%d)\n", errno);
      else { if (fgets(b,sizeof b,f)) printf("P8 alignment=%s", b); fclose(f); }
      fflush(stdout); }

    { int i = lookup("echo");
      printf("P9 查表 echo -> %d (应为 3)\n", i); fflush(stdout);
      if (i >= 0) { int r = mains[i](); printf("P10 调用结果 rc=%d\n", r); fflush(stdout); } }

    { char *h = malloc(200000); if (!h) { perror("malloc"); return 1; }
      memset(h, 0x5a, 200000); free(h); printf("P11 malloc 200KB ok\n"); fflush(stdout); }

    { char c = 'Z'; printf("P12 varargs %s %d %ld %c %.2f\n", "x", 42, 123456789L, c, 3.5);
      fflush(stdout); }

    printf("P13 全部完成\n"); fflush(stdout);
    return 0;
}
