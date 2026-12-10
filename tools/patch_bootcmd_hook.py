#!/usr/bin/env python3
"""
Add (or remove) the "TFTP recovery hook" at the head of bootcmd.

Why: this board's PSPU-Boot has **no interruptible autoboot** — there is no
`Hit any key` prompt and no `idle`/`tstc` poll between `getenv("bootdelay")`
and `run_command(getenv("bootcmd"))` (verified by disassembling
`extracted/uboot-0x000000.bin`), so the only way into a command line is to
replace U-Boot itself.  Instead of touching the code, this prepends one
conditional to the *environment*:

    if tftpboot 0x80000100 recovery.scr;then autoscr 0x80000100;fi;<original bootcmd>

Consequences, by design:

* no TFTP server answering  -> `tftpboot` fails (netretry=no), a few seconds
  later the original bootcmd runs exactly as before;
* a TFTP server serving `recovery.scr` -> that U-Boot script runs with full
  command access (flash slot 1, switch ACTIMAGE, ...) before the normal boot.

The original bootcmd is preserved verbatim in the variable `bootcmd_normal`,
so `setenv bootcmd ${bootcmd_normal}; saveenv` (or `--remove`) reverts it.

    ./patch_bootcmd_hook.py firmware/sb6120-web-1.0.6.15.bin            # add
    ./patch_bootcmd_hook.py firmware/sb6120-web-1.0.6.15.bin --remove   # revert
    ./patch_bootcmd_hook.py img.bin -o out.bin                          # copy

Env block layout and CRC come from `env_tool.py` (crc32 over bytes[5:0x10000]).
"""
import argparse
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from env_tool import ENV_SIZE, PARTS, build, check, parse        # noqa: E402

HOOK = "if tftpboot 0x80000100 recovery.scr;then autoscr 0x80000100;fi;"


def patch(img: bytearray, remove: bool = False) -> str:
    blocks = [bytearray(img[o:o + ENV_SIZE]) for o in PARTS]
    for i, b in enumerate(blocks):
        if not check(b):
            raise SystemExit("env%d at %#x has a bad CRC - refusing to touch it"
                             % (i + 1, PARTS[i]))
    env = parse(blocks[0])
    bootcmd = env.get("bootcmd")
    if not bootcmd:
        raise SystemExit("no bootcmd in env1")

    if remove:
        if "bootcmd_normal" not in env:
            raise SystemExit("bootcmd_normal missing - nothing to restore")
        env["bootcmd"] = env["bootcmd_normal"]
        del env["bootcmd_normal"]
        action = "removed hook"
    else:
        if bootcmd.startswith(HOOK):
            return "hook already present, image left unchanged"
        if "bootcmd_normal" not in env:
            env["bootcmd_normal"] = bootcmd          # keep the original safe
        env["bootcmd"] = HOOK + bootcmd
        action = "added hook"

    for i, b in enumerate(blocks):
        flags = b[4]
        img[PARTS[i]:PARTS[i] + ENV_SIZE] = build(env, flags)
    return action


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("image")
    ap.add_argument("-o", "--out", help="write here instead of in place")
    ap.add_argument("--remove", action="store_true",
                    help="restore bootcmd from bootcmd_normal")
    a = ap.parse_args()

    img = bytearray(open(a.image, "rb").read())
    msg = patch(img, a.remove)
    print(msg)
    print("bootcmd 长度 %d 字节，hook %d 字节"
          % (len(parse(img[PARTS[0]:PARTS[0] + ENV_SIZE])["bootcmd"]), len(HOOK)))
    out = a.out or a.image
    if out == a.image:
        shutil.copyfile(a.image, a.image + ".bak")
    open(out, "wb").write(img)
    print("saved %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
