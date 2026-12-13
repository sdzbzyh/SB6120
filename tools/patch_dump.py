#!/usr/bin/env python3
"""把一份 8 MB 编程器备份修成"能开机 + 槽 1 是最新固件"的镜像。

做的事（只碰 env 和槽 1，其它字节原样保留）：

  1. 校验两份 env 的 CRC，打印当前变量；
  2. 补回被误删的 ubootpartsize / envpartsize / evalval（启动脚本的算术要用），
     可选把 bootdelay 调成 1；
  3. 把给定的 UBFI 镜像写进**槽 1**（0x40000，长度上限 0x3B0000），尾部 0xFF 填充；
  4. `setenv ACTIMAGE 1`；
  5. 用 env_check 的名单复核，并把按 env 算出来的 mtdparts 打出来对照
     （长度为空就是没修好，直接报错退出）；
  6. 写出 <out>.bin 并打印 sha256。

    ./tools/patch_dump.py 当前备份.bin firmware/puma5_ubfi-1.0.6.15-r68-bball.bin \
        --out SB6120-fixed.bin
    ./tools/patch_dump.py 当前备份.bin -ubfi XXX.bin --bootdelay 1 --allow-empty-slot1
"""
import argparse
import hashlib
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import env_tool  # noqa: E402

FLASH = 0x800000
SLOT1 = 0x40000
SLOT1_SIZE = 0x3B0000
SLOT2 = 0x3F0000
NVRAM = 0xB10000

FIX = {
    "ubootpartsize": "0x20000",
    "envpartsize": "0x10000",
    "evalval": "0x3f0f18",
}


def rd_env(blk):
    return env_tool.parse(blk)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dump", help="8 MB 编程器备份")
    ap.add_argument("ubfi", nargs="?", help="写进槽 1 的 UBFI 镜像（puma5_ubfi-*.bin）")
    ap.add_argument("--out", default="SB6120-fixed.bin")
    ap.add_argument("--bootdelay", default=None, help="顺手把 bootdelay 改成这个值")
    ap.add_argument("--allow-empty-slot1", action="store_true",
                    help="不给 UBFI 时，允许槽 1 保持原样")
    a = ap.parse_args()

    raw = bytearray(open(a.dump, "rb").read())
    if len(raw) != FLASH:
        print("!! 备份大小 %d，不是 8 MB，先确认是整片 dump" % len(raw))
        return 2
    if not a.ubfi and not a.allow_empty_slot1:
        ap.error("没有给 UBFI，又不肯用 --allow-empty-slot1：那槽 1 还是旧的")

    # ---- 1. 现状 ----
    env1 = raw[0x20000:0x30000]
    env2 = raw[0x30000:0x40000]
    print("env1 CRC %s / env2 CRC %s" %
          ("OK" if env_tool.check(bytes(env1)) else "BAD",
           "OK" if env_tool.check(bytes(env2)) else "BAD"))
    env = rd_env(env1)
    print("变量 %d 条；ACTIMAGE=%s LOADADDR=%s" %
          (len(env), env.get("ACTIMAGE"), env.get("LOADADDR")))
    for k in FIX:
        print("   %-14s = %r" % (k, env.get(k)))

    # ---- 2. 补变量 ----
    for k, v in FIX.items():
        if env.get(k) != v:
            env[k] = v
            print("+ 写入 %s = %s" % (k, v))
    if a.bootdelay is not None:
        env["bootdelay"] = str(a.bootdelay)
        print("+ bootdelay = %s" % a.bootdelay)
    env["ACTIMAGE"] = "1"
    print("+ ACTIMAGE = 1（从槽 1 启动）")

    # ---- 3. 槽 1 ----
    if a.ubfi:
        img = open(a.ubfi, "rb").read()
        if len(img) > SLOT1_SIZE:
            print("!! 镜像 %d > 槽大小 0x%X" % (len(img), SLOT1_SIZE))
            return 2
        raw[SLOT1:SLOT1 + SLOT1_SIZE] = img + b"\xff" * (SLOT1_SIZE - len(img))
        print("+ 槽 1 ← %s（%d 字节，补齐到 0x%X）" % (a.ubfi, len(img), SLOT1_SIZE))

    # ---- 4. env 回写（两份，各自 flags 不变）----
    for off, flags in ((0x20000, raw[0x20004]), (0x30000, raw[0x30004])):
        blk = env_tool.build(env, flags)
        raw[off:off + 0x10000] = blk
        assert env_tool.check(bytes(raw[off:off + 0x10000]))
    print("+ env1/env2 已重写，CRC 自校验通过")

    # ---- 5. 复核 ----
    env_after = rd_env(bytes(raw[0x20000:0x30000]))
    miss = [k for k in ("evalval", "envpartsize", "ubootpartsize",
                        "ACTIMAGE", "UBFIADDR1", "UBFIADDR2", "LOADADDR",
                        "bootargs", "bootcmd", "ethaddr") if k not in env_after]
    if miss:
        print("!! 仍然缺：%s" % " ".join(miss))
        return 1
    mtd = ("%s(U-Boot)ro,%s(env1),%s(env2)" %
           (env_after["ubootpartsize"], env_after["envpartsize"], env_after["envpartsize"]))
    print("   按 env 应拼出：mtdparts=spansion:%s,...  ← 长度不为空才对" % mtd)

    # ---- 6. 输出 ----
    open(a.out, "wb").write(bytes(raw))
    h = hashlib.sha256(raw).hexdigest()
    print("\n写出 %s  %d 字节" % (a.out, len(raw)))
    print("sha256 %s" % h)
    print("\n刷写：编程器整片写到 0x000000；或 U-Boot 里 tftpboot 后写 0x000000 起 8 MB。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
