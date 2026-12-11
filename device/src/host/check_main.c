#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/mman.h>

static unsigned int fake_size, fake_erasesize;
static unsigned char fake_info[24];
static char *target;   /* 真实文件代替 /dev/mtd3 */

long sc4(long n, long a, long b, long c, long d)
{
    switch (n) {
    case 5:   /* open */
        if (strcmp((char *)a, "/dev/mtd3") == 0 || strcmp((char *)a, "/dev/mtdblock3") == 0)
            return open(target, (int)b);
        return open((char *)a, (int)b);
    case 3:   return read((int)a, (void *)b, (size_t)c);
    case 4:   return write((int)a, (void *)b, (size_t)c);
    case 6:   return close((int)a);
    case 19:  return lseek((int)a, b, c);
    case 54:  /* ioctl: 只处理 MEMGETINFO(0x80044d01) */
        if ((unsigned)b == 0x80044d01u) {
            memcpy((void *)c, fake_info, 24);
            return 0;
        }
        return -1;
    case 1:   exit((int)a);
    }
    fprintf(stderr, "sc4: unhandled syscall %ld\n", n);
    return -1;
}

#include HOST_SRC

int main(int argc, char **argv)
{
    struct stat st;
    target = argv[1];
    if (stat(target, &st) != 0) { perror("stat"); return 2; }
    memset(fake_info, 0, sizeof fake_info);
    crc_init();
    fake_info[0] = 3;                       /* type = MTD_NORFLASH */
    *(unsigned *)(fake_info + 8)  = (unsigned)st.st_size;
    *(unsigned *)(fake_info + 12) = 0x10000;
    return do_check(3);
}
