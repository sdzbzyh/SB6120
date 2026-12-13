#!/usr/bin/env python3
"""检查一份 U-Boot 环境里有没有"启动脚本依赖"的变量缺失。

为什么要有这个工具：r66 的 env 清理把 `evalval` / `envpartsize` / `ubootpartsize`
当成"没人引用"删掉了。它们不是给 `bootcmd` 用的，而是给**每个 UBFI 槽里那份启动脚本**
用的（`analysis/bootscript.txt`）：

  * 脚本用 `eval` 做整数运算，结果放在 `evalval` —— 它是**寄存器**；
  * `envpartsize` / `ubootpartsize` 参与算 UBFI 偏移与 nvram 位置，空了两者的
    `mtdparts` 长度就是空字符串。

真机现象（2026-12-13 实测）：

    mtdparts=spansion:(U-Boot)ro,(env1),(env2),0x3b0000@0x3b0000(UBFI1),...
    mtd: partition size too small (0)
    VFS: Cannot open root device "mtdblock6"
    Kernel panic - not syncing: VFS: Unable to mount root fs

    ./tools/env_check.py relay/env-backup-2026-12-13.txt     # 检查 printenv 备份
    ./tools/env_check.py --image SB6120.bin                  # 检查整片镜像
    ./tools/env_check.py --print-protected                   # 打印"不许删"名单
"""
import argparse
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BOOTSCRIPT = os.path.join(ROOT, "analysis", "bootscript.txt")

# 缺了就会挂的名单（依据 analysis/bootscript.txt）。
# 脚本里另有 NFS_BOOT / KLOGLEVEL / RSIZE / WSIZE / boardtype / usbhostaddr /
# CLOCK_25_MHZ / dual_flash / UBFI3RAMRESERVE 之类，都是**可选**的：脚本用
# `eval 0${NFS_BOOT} + 0` 这种写法自己补默认值，空着不会挂。
REQUIRED = [
    "evalval", "envpartsize", "ubootpartsize",
    "ACTIMAGE", "UBFIADDR1", "UBFIADDR2", "LOADADDR",
    "bootcmd", "bootargs", "ethaddr",
    "ipaddr", "serverip", "gatewayip", "netmask", "baudrate",
]


def parse_dump(text):
    """printenv 的输出 -> dict。注意 ver 的值里可能带换行。"""
    out, cur = {}, None
    for line in text.split("\n"):
        if not line.strip():
            continue
        if "=" in line:
            cur = line.split("=", 1)[0]
            out[cur] = line.split("=", 1)[1]
        elif cur is not None:
            out[cur] += "\n" + line
    return out


def bootscript_vars():
    with open(BOOTSCRIPT, "r", encoding="latin1") as fh:
        text = fh.read()
    refs = set(re.findall(r"\$\{([A-Za-z0-9_]+)\}", text))
    local = set()
    for m in re.finditer(r"^\s*([A-Za-z0-9_]+)=", text, re.M):
        local.add(m.group(1))
    for m in re.finditer(r"setenv\s+([A-Za-z0-9_]+)", text):
        local.add(m.group(1))
    for m in re.finditer(r"do\s+([A-Za-z0-9_]+)=", text):
        local.add(m.group(1))
    return refs, local


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dump", nargs="?", help="printenv 备份文件")
    ap.add_argument("--image", help="整片镜像（读 0x20000 / 0x30000 两份 env）")
    ap.add_argument("--print-protected", action="store_true")
    a = ap.parse_args()

    if a.print_protected:
        print("不许删（%d 个）：" % len(REQUIRED))
        print("  " + " ".join(REQUIRED))
        print("\n其它变量（NFS_* / KLOGLEVEL / boardtype …）脚本会自己补默认值，")
        print("删了不会立刻挂，但也没必要删 —— 它们只占几十字节。")
        return 0

    if a.image:
        sys.path.insert(0, HERE)
        from env_tool import parse
        d = open(a.image, "rb").read()
        env = parse(d[0x20000:0x30000])
        src = a.image
    elif a.dump:
        env = parse_dump(open(a.dump, encoding="utf-8").read())
        src = a.dump
    else:
        ap.error("要么给一份 printenv 备份，要么 --image")

    refs, local = bootscript_vars()
    optional = sorted(v for v in refs if v not in local and v not in REQUIRED)

    print("检查 %s：%d 个变量" % (src, len(env)))
    if optional:
        print("（启动脚本引用但可选、空着也不会挂：%s）" % " ".join(optional))

    missing = [v for v in REQUIRED if v not in env]
    if missing:
        print("!! 缺少启动必需变量（%d）：" % len(missing))
        for v in missing:
            print("     %s" % v)
        print("\n这些变量由 UBFI 槽里的启动脚本使用；缺了会拼出空的 mtdparts，")
        print("真机表现是 mtd 分区被丢弃 + VFS panic。恢复：firmware/env-bootfix.scr，")
        print("或者在 U-Boot 里手动：")
        print("     setenv ubootpartsize 0x20000")
        print("     setenv envpartsize 0x10000")
        print("     setenv evalval 0x3f0f18")
        print("     saveenv")
        return 1
    print("OK：bootscript 与 bootcmd 需要的变量都在。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
