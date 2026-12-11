/*
 * musl-armeb-kuser-tls.c —— 强制 musl 用 kuser 页里的 TLS helper。
 *
 * 背景（真机实测）：这颗内核 ELF HWCAP 里**宣称**支持 TLS 寄存器，但
 * `set_tls`(0xf0005) 之后 `mrc p15,0,rN,c13,c0,3` 仍然读到 0；真正能用的只有
 * kuser 页里的 `__kuser_get_tls`(0xffff0fe0)。musl 的 `__set_thread_area()` 只要看到
 * HWCAP_TLS 就去用 cp15 路径，于是 errno = *(TP+off) 全部踩到地址 0 → SIGSEGV。
 * 工厂 libuClibc 的 `__aeabi_read_tp` 恰恰是直接跳到 0xffff0fe0，可作对照。
 *
 * 做法：用同名符号顶掉 libc.a 里的 `__set_thread_area`（链接时先到先得，档案成员
 * 不会被拉进来），把三个函数指针钉到 kuser helper 上。原子操作也因此退回
 * kuser cmpxchg —— 所以 busybox 要用 -mcpu=arm926ej_s（ARMv5TE，无 ldrex）来编译。
 */
#include <stdint.h>
#include <unistd.h>
#include <sys/syscall.h>

extern uintptr_t __a_gettp_ptr, __a_cas_ptr, __a_barrier_ptr;

extern char __a_barrier_oldkuser[];   /* musl 里自带的兼容实现 */

#define KUSER_MEMBAR      0xffff0fa0UL
#define KUSER_CMPXCHG     0xffff0fc0UL
#define KUSER_GET_TLS     0xffff0fe0UL
#define KUSER_VERSION     (*(volatile int *)0xffff0ffc)

int __set_thread_area(void *p)
{
	__a_gettp_ptr   = KUSER_GET_TLS;
	__a_cas_ptr     = KUSER_CMPXCHG;
	__a_barrier_ptr = KUSER_VERSION < 3 ? (uintptr_t)__a_barrier_oldkuser : KUSER_MEMBAR;

	return (int)syscall(0xf0005, p);
}
