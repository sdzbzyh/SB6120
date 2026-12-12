/* armv6_sync.c -- 给「自编 compiler_rt」补上它自己引用的 __sync_*（libgcc 才有）。
 *
 * 为什么需要：zig 的 compiler_rt 里 atomics 模块把 __atomic_* 实现成对 __sync_* 的调用，
 * 而这些符号在 ARM 上由 libgcc 提供，我们的"只用 zig"工具链没有这一份。
 * 以前链接靠 `--unresolved-symbols=ignore-all` 把它们当 0 糊过去 —— 真走到就是跳地址 0。
 *
 * 实现是**非原子**的：这块板子是单核 ARM1176、busybox 单线程，没有并发场景。
 * 真要并发，这里得换 ldrex/strex（ARMv6 有）。
 *
 * 手法：函数名用 __asm__ 标签指定。直接写 `__sync_fetch_and_add_1` 会被 clang
 * 当成内建函数重声明而报错（cannot redeclare builtin function）。
 */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;

#define DEF_add_1 \
  u8 sb_add_1(volatile void *p, u8 v) __asm__("__sync_fetch_and_add_1"); \
  u8 sb_add_1(volatile void *p, u8 v) \
  { volatile u8 *q = (volatile u8 *)p; u8 o = *q; *q = (u8)(o + v); return o; }
DEF_add_1

#define DEF_add_2 \
  u16 sb_add_2(volatile void *p, u16 v) __asm__("__sync_fetch_and_add_2"); \
  u16 sb_add_2(volatile void *p, u16 v) \
  { volatile u16 *q = (volatile u16 *)p; u16 o = *q; *q = (u16)(o + v); return o; }
DEF_add_2

#define DEF_add_4 \
  u32 sb_add_4(volatile void *p, u32 v) __asm__("__sync_fetch_and_add_4"); \
  u32 sb_add_4(volatile void *p, u32 v) \
  { volatile u32 *q = (volatile u32 *)p; u32 o = *q; *q = (u32)(o + v); return o; }
DEF_add_4

#define DEF_sub_1 \
  u8 sb_sub_1(volatile void *p, u8 v) __asm__("__sync_fetch_and_sub_1"); \
  u8 sb_sub_1(volatile void *p, u8 v) \
  { volatile u8 *q = (volatile u8 *)p; u8 o = *q; *q = (u8)(o - v); return o; }
DEF_sub_1

#define DEF_sub_2 \
  u16 sb_sub_2(volatile void *p, u16 v) __asm__("__sync_fetch_and_sub_2"); \
  u16 sb_sub_2(volatile void *p, u16 v) \
  { volatile u16 *q = (volatile u16 *)p; u16 o = *q; *q = (u16)(o - v); return o; }
DEF_sub_2

#define DEF_sub_4 \
  u32 sb_sub_4(volatile void *p, u32 v) __asm__("__sync_fetch_and_sub_4"); \
  u32 sb_sub_4(volatile void *p, u32 v) \
  { volatile u32 *q = (volatile u32 *)p; u32 o = *q; *q = (u32)(o - v); return o; }
DEF_sub_4

#define DEF_and_1 \
  u8 sb_and_1(volatile void *p, u8 v) __asm__("__sync_fetch_and_and_1"); \
  u8 sb_and_1(volatile void *p, u8 v) \
  { volatile u8 *q = (volatile u8 *)p; u8 o = *q; *q = (u8)(o & v); return o; }
DEF_and_1

#define DEF_and_2 \
  u16 sb_and_2(volatile void *p, u16 v) __asm__("__sync_fetch_and_and_2"); \
  u16 sb_and_2(volatile void *p, u16 v) \
  { volatile u16 *q = (volatile u16 *)p; u16 o = *q; *q = (u16)(o & v); return o; }
DEF_and_2

#define DEF_and_4 \
  u32 sb_and_4(volatile void *p, u32 v) __asm__("__sync_fetch_and_and_4"); \
  u32 sb_and_4(volatile void *p, u32 v) \
  { volatile u32 *q = (volatile u32 *)p; u32 o = *q; *q = (u32)(o & v); return o; }
DEF_and_4

#define DEF_or_1 \
  u8 sb_or_1(volatile void *p, u8 v) __asm__("__sync_fetch_and_or_1"); \
  u8 sb_or_1(volatile void *p, u8 v) \
  { volatile u8 *q = (volatile u8 *)p; u8 o = *q; *q = (u8)(o | v); return o; }
DEF_or_1

#define DEF_or_2 \
  u16 sb_or_2(volatile void *p, u16 v) __asm__("__sync_fetch_and_or_2"); \
  u16 sb_or_2(volatile void *p, u16 v) \
  { volatile u16 *q = (volatile u16 *)p; u16 o = *q; *q = (u16)(o | v); return o; }
DEF_or_2

#define DEF_or_4 \
  u32 sb_or_4(volatile void *p, u32 v) __asm__("__sync_fetch_and_or_4"); \
  u32 sb_or_4(volatile void *p, u32 v) \
  { volatile u32 *q = (volatile u32 *)p; u32 o = *q; *q = (u32)(o | v); return o; }
DEF_or_4

#define DEF_xor_1 \
  u8 sb_xor_1(volatile void *p, u8 v) __asm__("__sync_fetch_and_xor_1"); \
  u8 sb_xor_1(volatile void *p, u8 v) \
  { volatile u8 *q = (volatile u8 *)p; u8 o = *q; *q = (u8)(o ^ v); return o; }
DEF_xor_1

#define DEF_xor_2 \
  u16 sb_xor_2(volatile void *p, u16 v) __asm__("__sync_fetch_and_xor_2"); \
  u16 sb_xor_2(volatile void *p, u16 v) \
  { volatile u16 *q = (volatile u16 *)p; u16 o = *q; *q = (u16)(o ^ v); return o; }
DEF_xor_2

#define DEF_xor_4 \
  u32 sb_xor_4(volatile void *p, u32 v) __asm__("__sync_fetch_and_xor_4"); \
  u32 sb_xor_4(volatile void *p, u32 v) \
  { volatile u32 *q = (volatile u32 *)p; u32 o = *q; *q = (u32)(o ^ v); return o; }
DEF_xor_4

#define DEF_nand_1 \
  u8 sb_nand_1(volatile void *p, u8 v) __asm__("__sync_fetch_and_nand_1"); \
  u8 sb_nand_1(volatile void *p, u8 v) \
  { volatile u8 *q = (volatile u8 *)p; u8 o = *q; *q = (u8)(o & ~v); return o; }
DEF_nand_1

#define DEF_nand_2 \
  u16 sb_nand_2(volatile void *p, u16 v) __asm__("__sync_fetch_and_nand_2"); \
  u16 sb_nand_2(volatile void *p, u16 v) \
  { volatile u16 *q = (volatile u16 *)p; u16 o = *q; *q = (u16)(o & ~v); return o; }
DEF_nand_2

#define DEF_nand_4 \
  u32 sb_nand_4(volatile void *p, u32 v) __asm__("__sync_fetch_and_nand_4"); \
  u32 sb_nand_4(volatile void *p, u32 v) \
  { volatile u32 *q = (volatile u32 *)p; u32 o = *q; *q = (u32)(o & ~v); return o; }
DEF_nand_4

#define DEF_umin_1 \
  u8 sb_umin_1(volatile void *p, u8 v) __asm__("__sync_fetch_and_umin_1"); \
  u8 sb_umin_1(volatile void *p, u8 v) \
  { volatile u8 *q = (volatile u8 *)p; u8 o = *q; *q = (u8)(v < o ? v : o); return o; }
DEF_umin_1

#define DEF_umin_2 \
  u16 sb_umin_2(volatile void *p, u16 v) __asm__("__sync_fetch_and_umin_2"); \
  u16 sb_umin_2(volatile void *p, u16 v) \
  { volatile u16 *q = (volatile u16 *)p; u16 o = *q; *q = (u16)(v < o ? v : o); return o; }
DEF_umin_2

#define DEF_umin_4 \
  u32 sb_umin_4(volatile void *p, u32 v) __asm__("__sync_fetch_and_umin_4"); \
  u32 sb_umin_4(volatile void *p, u32 v) \
  { volatile u32 *q = (volatile u32 *)p; u32 o = *q; *q = (u32)(v < o ? v : o); return o; }
DEF_umin_4

#define DEF_umax_1 \
  u8 sb_umax_1(volatile void *p, u8 v) __asm__("__sync_fetch_and_umax_1"); \
  u8 sb_umax_1(volatile void *p, u8 v) \
  { volatile u8 *q = (volatile u8 *)p; u8 o = *q; *q = (u8)(v > o ? v : o); return o; }
DEF_umax_1

#define DEF_umax_2 \
  u16 sb_umax_2(volatile void *p, u16 v) __asm__("__sync_fetch_and_umax_2"); \
  u16 sb_umax_2(volatile void *p, u16 v) \
  { volatile u16 *q = (volatile u16 *)p; u16 o = *q; *q = (u16)(v > o ? v : o); return o; }
DEF_umax_2

#define DEF_umax_4 \
  u32 sb_umax_4(volatile void *p, u32 v) __asm__("__sync_fetch_and_umax_4"); \
  u32 sb_umax_4(volatile void *p, u32 v) \
  { volatile u32 *q = (volatile u32 *)p; u32 o = *q; *q = (u32)(v > o ? v : o); return o; }
DEF_umax_4

u8 sb_tas_1(volatile void *p, u8 v) __asm__("__sync_lock_test_and_set_1");
u8 sb_tas_1(volatile void *p, u8 v)
{ volatile u8 *q = (volatile u8 *)p; u8 o = *q; *q = v; return o; }

void sb_rel_1(volatile void *p) __asm__("__sync_lock_release_1");
void sb_rel_1(volatile void *p) { *(volatile u8 *)p = (u8)0; }

u8 sb_cas_1(volatile void *p, u8 oldv, u8 newv) __asm__("__sync_val_compare_and_swap_1");
u8 sb_cas_1(volatile void *p, u8 oldv, u8 newv)
{ volatile u8 *q = (volatile u8 *)p; u8 cur = *q;
  if (cur == oldv) { *q = newv; return oldv; } return cur; }

u16 sb_tas_2(volatile void *p, u16 v) __asm__("__sync_lock_test_and_set_2");
u16 sb_tas_2(volatile void *p, u16 v)
{ volatile u16 *q = (volatile u16 *)p; u16 o = *q; *q = v; return o; }

void sb_rel_2(volatile void *p) __asm__("__sync_lock_release_2");
void sb_rel_2(volatile void *p) { *(volatile u16 *)p = (u16)0; }

u16 sb_cas_2(volatile void *p, u16 oldv, u16 newv) __asm__("__sync_val_compare_and_swap_2");
u16 sb_cas_2(volatile void *p, u16 oldv, u16 newv)
{ volatile u16 *q = (volatile u16 *)p; u16 cur = *q;
  if (cur == oldv) { *q = newv; return oldv; } return cur; }

u32 sb_tas_4(volatile void *p, u32 v) __asm__("__sync_lock_test_and_set_4");
u32 sb_tas_4(volatile void *p, u32 v)
{ volatile u32 *q = (volatile u32 *)p; u32 o = *q; *q = v; return o; }

void sb_rel_4(volatile void *p) __asm__("__sync_lock_release_4");
void sb_rel_4(volatile void *p) { *(volatile u32 *)p = (u32)0; }

u32 sb_cas_4(volatile void *p, u32 oldv, u32 newv) __asm__("__sync_val_compare_and_swap_4");
u32 sb_cas_4(volatile void *p, u32 oldv, u32 newv)
{ volatile u32 *q = (volatile u32 *)p; u32 cur = *q;
  if (cur == oldv) { *q = newv; return oldv; } return cur; }

void sb_synchronize(void) __asm__("__sync_synchronize");
void sb_synchronize(void) { __asm__ __volatile__("mcr p15, 0, r0, c7, c10, 5" ::: "memory"); }
