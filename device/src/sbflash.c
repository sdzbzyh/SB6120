/*
 * sbflash - flash helper for the Motorola SB6120 (TI Puma5 / TNETC4830)
 *
 *   sbflash info                    list /proc/mtd partitions
 *   sbflash dump   <mtdnum> <out>   copy a partition to a file
 *   sbflash verify <ubfi-file>      check uImage header+data CRCs and the
 *                                   TI UBFI length table
 *   sbflash write  <mtdnum> <file>  erase + write + read-back verify
 *
 * Built with the TI Puma5 toolchain (armeb-linux-uclibceabi-gcc), static:
 *     ./build.sh
 * Everything is plain C89 + Linux 2.6 MTD ioctls; no external libraries.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <stdint.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <mtd/mtd-user.h>

#define CHUNK (128 * 1024)

static uint32_t crc_table[256];
static void crc_init(void)
{
    uint32_t i, j, c;
    for (i = 0; i < 256; i++) {
        c = i;
        for (j = 0; j < 8; j++)
            c = (c & 1) ? (0xEDB88320u ^ (c >> 1)) : (c >> 1);
        crc_table[i] = c;
    }
}

static uint32_t crc32_buf(const unsigned char *buf, size_t len)
{
    uint32_t c = 0xFFFFFFFFu;
    size_t i;
    for (i = 0; i < len; i++)
        c = crc_table[(c ^ buf[i]) & 0xFF] ^ (c >> 8);
    return c ^ 0xFFFFFFFFu;
}

static uint32_t be32(const unsigned char *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8) | p[3];
}

static int read_file(const char *path, unsigned char **buf, size_t *len)
{
    FILE *f = fopen(path, "rb");
    long n;
    if (!f) { perror(path); return -1; }
    fseek(f, 0, SEEK_END);
    n = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (n <= 0) { fprintf(stderr, "%s: empty\n", path); fclose(f); return -1; }
    *buf = malloc((size_t)n);
    if (!*buf) { fclose(f); return -1; }
    if (fread(*buf, 1, (size_t)n, f) != (size_t)n) {
        fprintf(stderr, "%s: short read\n", path); fclose(f); free(*buf); return -1;
    }
    fclose(f);
    *len = (size_t)n;
    return 0;
}

/* ---- uImage / UBFI verification ---------------------------------------- */
static int check_uimage(const unsigned char *b, size_t len, size_t off,
                        const char **name, size_t *total, size_t *payload)
{
    uint32_t hcrc, dcrc, size;
    unsigned char hdr[64];
    if (off + 64 > len) { fprintf(stderr, "truncated header @%#zx\n", off); return -1; }
    memcpy(hdr, b + off, 64);
    if (be32(hdr) != 0x27051956) {
        fprintf(stderr, "bad uImage magic @%#zx: %08x\n", off, be32(hdr));
        return -1;
    }
    hcrc = be32(hdr + 4);
    size = be32(hdr + 12);
    dcrc = be32(hdr + 24);
    if (off + 64 + size > len) { fprintf(stderr, "image @%#zx overruns file\n", off); return -1; }

    memset(hdr + 4, 0, 4);
    if (crc32_buf(hdr, 64) != hcrc) { fprintf(stderr, "header CRC mismatch @%#zx\n", off); return -1; }
    if (crc32_buf(b + off + 64, size) != dcrc) { fprintf(stderr, "data CRC mismatch @%#zx\n", off); return -1; }

    *name = (const char *)(b + off + 32);
    *payload = size;
    *total = 64 + size;
    return 0;
}

static int do_verify(const char *path)
{
    unsigned char *b;
    size_t len, total1 = 0, pay1 = 0, total2 = 0, pay2 = 0;
    const char *name;
    unsigned int k, f, z;
    const unsigned char *ub;
    int rc = 1;

    if (read_file(path, &b, &len)) return 1;

    /* uImage #1: "Boot Script File" */
    if (check_uimage(b, len, 0, &name, &total1, &pay1)) goto out;
    if (pay1 < 8 || b[64] != 0 || b[65] != 0) {
        fprintf(stderr, "boot script payload lacks the PSPU 8-byte prefix\n");
        goto out;
    }
    printf("script=%s\nscript_bytes=%u\n", name, (unsigned)pay1 - 8);

    /* uImage #2: "Multi Image File" (TI UBFI) */
    if (check_uimage(b, len, total1, &name, &total2, &pay2)) goto out;
    printf("multi=%s\nmulti_bytes=%u\n", name, (unsigned)pay2);

    ub = b + total1 + 64;
    if (pay2 < 12) { fprintf(stderr, "multi payload too small\n"); goto out; }
    k = be32(ub);
    f = be32(ub + 4);
    z = be32(ub + 8);
    if (z != 0)
        fprintf(stderr, "warning: length table terminator is %u, not 0\n", z);
    if (k == 0 || f == 0) { fprintf(stderr, "empty length table\n"); goto out; }
    if (12 + (size_t)k + f > pay2) {
        fprintf(stderr, "length table overruns payload (%u + %u > %u)\n",
                k, f, (unsigned)pay2 - 12);
        goto out;
    }
    printf("kernel=%u\nrootfs=%u\n", k, f);

    if (memcmp(ub + 12, "\x27\x05\x19\x56", 4) == 0) {
        printf("kernel_format=uImage\n");
    } else if (be32(ub + 12 + 0x24) == 0x016f2818u) {
        /* standard ARM zImage: magic at 0x24, start/end at 0x28/0x2c */
        printf("kernel_format=arm-zImage\n");
        printf("kernel_start=%u\nkernel_end=%u\n",
               be32(ub + 12 + 0x28), be32(ub + 12 + 0x2c));
    } else {
        printf("kernel_format=unknown\n");
    }
    if (memcmp(ub + 12 + k, "qshs", 4) == 0)
        printf("rootfs_format=squashfs3-be-lzma\n");
    else if (memcmp(ub + 12 + k, "sqsh", 4) == 0 || memcmp(ub + 12 + k, "hsqs", 4) == 0)
        printf("rootfs_format=squashfs-other-endian (check!)\n");
    else
        printf("rootfs_format=unknown\n");

    printf("total=%u\nstatus=valid\n", (unsigned)len);
    rc = 0;
out:
    free(b);
    return rc;
}

/* ---- MTD helpers ------------------------------------------------------- */
static int mtd_open(int n, int *fd_out, mtd_info_t *info)
{
    char path[32];
    int fd;
    sprintf(path, "/dev/mtd%d", n);
    fd = open(path, O_RDWR);
    if (fd < 0) { perror(path); return -1; }
    if (ioctl(fd, MEMGETINFO, info) < 0) { perror("MEMGETINFO"); close(fd); return -1; }
    *fd_out = fd;
    return 0;
}

static int do_dump(int n, const char *out)
{
    int fd, ofd;
    mtd_info_t info;
    unsigned char *buf;
    size_t left;

    if (mtd_open(n, &fd, &info)) return 1;
    ofd = open(out, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (ofd < 0) { perror(out); close(fd); return 1; }
    buf = malloc(CHUNK);
    left = info.size;
    while (left) {
        size_t want = left < CHUNK ? left : CHUNK;
        ssize_t r = read(fd, buf, want);
        if (r <= 0) { perror("read"); break; }
        if (write(ofd, buf, (size_t)r) != r) { perror("write"); break; }
        left -= (size_t)r;
    }
    free(buf); close(ofd); close(fd);
    printf("dumped /dev/mtd%d (%u bytes) to %s\n", n, (unsigned)info.size, out);
    return 0;
}

static int do_write(int n, const char *path)
{
    unsigned char *data, *back;
    size_t len, done;
    mtd_info_t info;
    int fd;
    struct erase_info_user ei;

    if (read_file(path, &data, &len)) return 1;
    if (mtd_open(n, &fd, &info)) { free(data); return 1; }
    if (len > (size_t)info.size) {
        fprintf(stderr, "file (%u) larger than partition (%u)\n",
                (unsigned)len, (unsigned)info.size);
        close(fd); free(data); return 1;
    }
    printf("partition=/dev/mtd%d size=%u erasesize=%u filesize=%u\n",
           n, (unsigned)info.size, (unsigned)info.erasesize, (unsigned)len);

    /* erase the blocks we are going to touch */
    for (done = 0; done < len; done += info.erasesize) {
        ei.start = (uint32_t)done;
        ei.length = info.erasesize;
        if (ioctl(fd, MEMERASE, &ei) < 0) {
            fprintf(stderr, "MEMERASE @%u failed: %s\n", (unsigned)done, strerror(errno));
            close(fd); free(data); return 1;
        }
        printf("erased %u\n", (unsigned)(done + info.erasesize));
    }

    /* write */
    if (lseek(fd, 0, SEEK_SET) < 0) { perror("lseek"); close(fd); free(data); return 1; }
    done = 0;
    while (done < len) {
        size_t want = len - done < CHUNK ? len - done : CHUNK;
        ssize_t w = write(fd, data + done, want);
        if (w < 0) { fprintf(stderr, "write @%u failed: %s\n", (unsigned)done, strerror(errno)); close(fd); free(data); return 1; }
        done += (size_t)w;
        printf("wrote %u\n", (unsigned)done);
    }
    fsync(fd);

    /* read-back verify */
    back = malloc(len);
    if (!back) { close(fd); free(data); return 1; }
    if (lseek(fd, 0, SEEK_SET) < 0) { perror("lseek"); close(fd); free(data); free(back); return 1; }
    done = 0;
    while (done < len) {
        ssize_t r = read(fd, back + done, len - done);
        if (r <= 0) break;
        done += (size_t)r;
    }
    if (done != len || memcmp(back, data, len) != 0) {
        fprintf(stderr, "read-back verify FAILED (%u/%u bytes)\n", (unsigned)done, (unsigned)len);
        close(fd); free(data); free(back); return 1;
    }
    printf("verify=ok\nstatus=written\n");
    close(fd); free(data); free(back);
    return 0;
}

static int do_info(void)
{
    FILE *f = fopen("/proc/mtd", "r");
    char line[256];
    if (!f) { perror("/proc/mtd"); return 1; }
    while (fgets(line, sizeof line, f)) fputs(line, stdout);
    fclose(f);
    return 0;
}

int main(int argc, char **argv)
{
    crc_init();
    if (argc < 2) {
        fprintf(stderr,
            "usage: sbflash info\n"
            "       sbflash dump   <mtdnum> <outfile>\n"
            "       sbflash verify <ubfi-file>\n"
            "       sbflash write  <mtdnum> <file>\n");
        return 2;
    }
    if (!strcmp(argv[1], "info")) return do_info();
    if (!strcmp(argv[1], "dump") && argc == 4) return do_dump(atoi(argv[2]), argv[3]);
    if (!strcmp(argv[1], "verify") && argc == 3) return do_verify(argv[2]);
    if (!strcmp(argv[1], "write") && argc == 4) return do_write(atoi(argv[2]), argv[3]);
    fprintf(stderr, "bad usage\n");
    return 2;
}
