#!/usr/bin/env python3
"""r27: 就地改写原厂 dropbear 0.50 里的两处只读字符串（等长改写，不改变文件大小）。

背景（真机 + 反汇编确认，见 docs/固件说明-编程器版.md §0.33）：

  * 原厂把 dropbear 的 `getpwnam()` 换成了自己的实现（dropbear 的动态符号表里
    `getpwnam` 是 GLOBAL DEFAULT，地址 0x eaa4，652 字节），它读
        /var/tmp/tlvPasswordSeedEnable   （1 字节开关）
        /var/tmp/tlvUserName /var/tmp/tlvPassword
    并把账号模式写进自己的全局（1 = 内置账号, 2 = TLV 文件, 3 = seed）。
    内置账号那条分支返回 pw_passwd = "Smx573Bcf"、pw_shell = "/usr/sbin/cli"。

  * 密码校验函数在 0xf67c：模式 1 走明文比较（strcpy + strcmp），模式 2/3 走
    crypt() 比较，而 crypt 分支之后用未初始化的栈槽当长度做 m_burn()，
    真机上必然 Aiee, segfault!。-> TLV 文件那条路是坏的，只能用内置账号。

  * 因此这里只改两个字符串：
        "Smx573Bcf"      -> "sb6120"      （内置账号口令；DES 只吃前 8 位，够用）
        "/usr/sbin/cli"  -> "/bin/sh"     （登录后直接是 root 的 shell，不再是 CLI）

用法:  python3 tools/patch_dropbear.py <rootfs>/usr/sbin/dropbear
"""
import sys

# (原文, 新文) —— 新文长度必须 <= 原文长度，尾部补 NUL
PATCHES = [
    (b"Smx573Bcf", b"sb6120"),
    (b"/usr/sbin/cli", b"/bin/sh"),
]


def main(path):
    data = bytearray(open(path, "rb").read())
    ok = True
    for old, new in PATCHES:
        hits = [i for i in range(len(data)) if data.startswith(old, i)]
        # 允许已经打过补丁的情况（幂等）
        if not hits:
            if data.find(new) >= 0:
                print("  已打过补丁，跳过: %r" % old.decode())
                continue
            print("  !! 找不到 %r" % old.decode(), file=sys.stderr)
            ok = False
            continue
        if len(hits) != 1:
            print("  !! %r 出现 %d 次，拒绝改" % (old.decode(), len(hits)), file=sys.stderr)
            ok = False
            continue
        off = hits[0]
        assert len(new) <= len(old)
        pad = old[len(new):]
        data[off:off + len(old)] = new + b"\x00" * len(pad)
        print("  %-14s -> %-9s @0x%06x" % (old.decode(), new.decode(), off))
    if not ok:
        return 1
    open(path, "wb").write(bytes(data))
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
