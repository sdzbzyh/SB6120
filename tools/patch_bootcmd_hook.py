#!/usr/bin/env python3
"""
Install (or remove) the TFTP recovery hook in `bootcmd`, in its *late* form.

Why late: this board's PSPU-Boot has **no interruptible autoboot** — there is no
`Hit any key` prompt and no `idle`/`tstc` poll between `getenv("bootdelay")` and
`run_command(getenv("bootcmd"))`, so the only way into a command line is to
replace U-Boot itself.  Instead of touching the code, this edits the environment.

History: up to r24 the hook sat at the *head* of bootcmd, i.e. every power-on
did `tftpboot recovery.scr` before booting.  One failed probe costs, with
`netretry=no` and the factory timeouts (all compile-time constants):

    no link at all       eth_cppi41.c  timeout=0x8000 x udelay(1ms)  ~ 33 s
    link up, no peer     net.c  ARP_TIMEOUT 5 s x 5 tries            = 25 s
    peer ARPs, no TFTP   net/tftp.c  TIMEOUT 5 s x 10 retries        = 50 s

So r25 moves the automatic attempt to where it is actually needed and adds an
opt-in switch for the healthy case:

  * head  : `if itest.b ${FORCE_RECOVERY} == 1;then tftpboot ...;fi`  -> costs
            nothing (one `itest`) when the variable is 0, which is the default;
            set it to 1 (`/usr/sbin/setenv FORCE_RECOVERY 1`) to ask for a TFTP
            recovery on the next power-on even though the flash is fine;
            the hook clears it again (`setenv FORCE_RECOVERY 0;saveenv`) before
            running recovery.scr, so a stale flag cannot slow every later boot.
  * tail  : after `echo Backup image also corrupted...exit.` — i.e. only when
            *both* UBFI slots failed to execute their boot scripts — the same
            `tftpboot 0x80000100 recovery.scr; autoscr` runs unconditionally.
            A bricked unit still recovers over the network with no serial.

The original bootcmd is preserved verbatim in the variable `bootcmd_normal`
(with the late hook already in it), so `setenv bootcmd ${bootcmd_normal};saveenv`
or `--remove` reverts to a plain, network-free boot.

    ./patch_bootcmd_hook.py firmware/sb6120-web-1.0.6.15.bin            # install
    ./patch_bootcmd_hook.py firmware/sb6120-web-1.0.6.15.bin --remove   # revert

Env block layout and CRC come from `env_tool.py` (crc32 over bytes[5:0x10000]).
"""
import argparse
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from env_tool import ENV_SIZE, PARTS, build, check, parse        # noqa: E402

LOAD = "tftpboot 0x80000100 recovery.scr"

# head hook: gated, so a normal boot pays one `itest` and no network at all
HEAD_HOOK = ("if itest.b ${FORCE_RECOVERY} == 1;then "
             "echo *** FORCE_RECOVERY=1, trying TFTP recovery.scr ...;"
             "if " + LOAD + ";then setenv FORCE_RECOVERY 0;saveenv;"
             "autoscr 0x80000100;fi;fi;")

# tail hook: unconditional, only reachable once both UBFI slots are unusable
TAIL_HOOK = "if " + LOAD + ";then autoscr 0x80000100;fi;"

# anchor in the factory bootcmd: printed right before it gives up on the backup
ANCHOR = "echo Backup image also corrupted...exit."

# what r15..r24 prepended; stripped when rebuilding `bootcmd_normal`
OLD_HEAD = "if " + LOAD + ";then autoscr 0x80000100;fi;"

FORCE_VAR = "FORCE_RECOVERY"


def _normal_of(env) -> str:
    """The hook-free factory bootcmd (plus the late hook, if already added)."""
    if "bootcmd_normal" in env:
        return env["bootcmd_normal"]
    bc = env.get("bootcmd") or ""
    while bc.startswith(OLD_HEAD) or bc.startswith(HEAD_HOOK):
        bc = bc[len(OLD_HEAD):] if bc.startswith(OLD_HEAD) else bc[len(HEAD_HOOK):]
    return bc


def patch(img: bytearray, remove: bool = False) -> str:
    blocks = [bytearray(img[o:o + ENV_SIZE]) for o in PARTS]
    for i, b in enumerate(blocks):
        if not check(b):
            raise SystemExit("env%d at %#x has a bad CRC - refusing to touch it"
                             % (i + 1, PARTS[i]))
    env = parse(blocks[0])
    if not env.get("bootcmd"):
        raise SystemExit("no bootcmd in env1")

    normal = _normal_of(env)
    if ANCHOR not in normal:
        raise SystemExit("bootcmd has no %r - unexpected layout, not touching it"
                         % ANCHOR)

    if remove:
        if TAIL_HOOK in normal:
            normal = normal.replace(TAIL_HOOK, "", 1)
        env["bootcmd"] = normal
        env[FORCE_VAR] = "0"
        env.pop("bootcmd_normal", None)
        action = "hook removed (plain bootcmd, no network at power-on)"
    else:
        if TAIL_HOOK not in normal:
            # ANCHOR is followed by ";" in the factory bootcmd
            normal = normal.replace(ANCHOR + ";", ANCHOR + ";" + TAIL_HOOK, 1)
        env["bootcmd_normal"] = normal
        env["bootcmd"] = HEAD_HOOK + normal
        env.setdefault(FORCE_VAR, "0")
        action = ("hook installed: head gated on ${%s}, tail after "
                  "'both images corrupted'" % FORCE_VAR)

    for i, b in enumerate(blocks):
        flags = b[4]
        img[PARTS[i]:PARTS[i] + ENV_SIZE] = build(env, flags)
    return action


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("image")
    ap.add_argument("-o", "--out", help="write here instead of in place")
    ap.add_argument("--remove", action="store_true",
                    help="restore a plain bootcmd from bootcmd_normal")
    a = ap.parse_args()

    img = bytearray(open(a.image, "rb").read())
    msg = patch(img, a.remove)
    print(msg)

    env = parse(img[PARTS[0]:PARTS[0] + ENV_SIZE])
    bc = env["bootcmd"]
    print("bootcmd %d 字节（原厂 917），%s=%s"
          % (len(bc), FORCE_VAR, env.get(FORCE_VAR)))
    print("  head: %s" % bc[:len(HEAD_HOOK)][:70])
    tail_at = bc.find(TAIL_HOOK)
    print("  tail: %s" % ("@%d after ANCHOR" % tail_at if tail_at >= 0 else "无"))

    out = a.out or a.image
    if out == a.image:
        shutil.copyfile(a.image, a.image + ".bak")
    open(out, "wb").write(img)
    print("saved %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
