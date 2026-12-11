#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/stat.h>

static unsigned char fake_info[24];
static char *target;
static unsigned int part_size = 0x3b0000, part_erase = 0x10000;

long sc4(long n, long a, long b, long c, long d)
{
    switch (n) {
    case 5:
        return open(target, (int)b);
    case 3:
        if ((int)a == 0) return read(0, (void *)b, (size_t)c);
        return read((int)a, (void *)b, (size_t)c);
    case 4:
        if ((int)a == 1) return write(1, (void *)b, (size_t)c);
        return write((int)a, (void *)b, (size_t)c);
    case 6:  return close((int)a);
    case 19: return lseek((int)a, b, c);
    case 54:
        if ((unsigned)b == 0x80044d01u) { memcpy((void *)c, fake_info, 24); return 0; }
        if ((unsigned)b == 0x40084d02u) {          /* MEMERASE */
            unsigned *ei = (unsigned *)c;
            int fd = 5; /* 用 pwrite 风格：lseek 到 start 再写 0xFF */
            (void)fd;
            return 0;   /* 由 main 预先把目标文件填成 0xFF，这里空实现 */
        }
        return -1;
    case 1:  exit((int)a);
    }
    return -1;
}

#include HOST_SRC

int main(int argc, char **argv)
{
    long clen = (argc > 2) ? atol(argv[2]) : 0;
    int fd;
    unsigned char *z = calloc(1, part_erase);
    long i;

    target = argv[1];
    crc_init();
    memset(fake_info, 0, sizeof fake_info);
    fake_info[0] = 3;
    *(unsigned *)(fake_info + 8)  = part_size;
    *(unsigned *)(fake_info + 12) = part_erase;

    /* 预先把目标文件刷成 0xFF（模拟擦除后的 NOR flash） */
    memset(z, 0xFF, part_erase);
    fd = open(target, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    for (i = 0; i < (long)part_size; i += (long)part_erase) write(fd, z, part_erase);
    close(fd);

    return do_recv(3, clen, argc > 3);   /* 第 3 个参数：quiet（模拟网页 CGI 模式） */
}
