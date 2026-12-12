/* Freestanding ARM big-endian: no libc, direct syscalls. */
static long sys3(long n, long a, long b, long c) {
    register long r0 __asm__("r0") = a;
    register long r1 __asm__("r1") = b;
    register long r2 __asm__("r2") = c;
    register long r7 __asm__("r7") = n;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r7) : "memory");
    return r0;
}
static void sys1(long n, long a) {
    register long r0 __asm__("r0") = a;
    register long r7 __asm__("r7") = n;
    __asm__ volatile("svc #0" : : "r"(r0), "r"(r7) : "memory");
}
static const char msg[] = "HELLO-BE sizeof(long)=4\n";
void _start(void) {
    sys3(4, 1, (long)msg, sizeof(msg) - 1);
    sys1(1, 7);
}
