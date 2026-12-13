#!/usr/bin/env python3
"""把 relay/inbox/NNNN.json 里的脚本摊开成可读文件（只读，不改仓库内容）。

inbox 里的脚本有三种存法，这里都认：
  * step.body      —— POST 的正文（`via: post`，最推荐：不过 url_decode、不碰 base64）
  * step.body_b64  —— 同一件事的 base64 版
  * step.cmd 里的 `b64=`  —— 老的 GET 通道（`cmd=sh&b64=...`），几 KB 就会翻车，见 docs §66

用法：
    python3 relay/unpack.py 0091            # 摊到 /tmp/jobs/0091/
    python3 relay/unpack.py 0091 --out DIR  # 指到别处
"""
import base64
import json
import pathlib
import sys


def payloads(step):
    """(名字, 内容) —— 同一个 step 只会命中一种"""
    if step.get("body_b64"):
        return [("body.sh", base64.b64decode(step["body_b64"]))]
    if step.get("body"):
        return [("body.sh", step["body"].encode("utf-8"))]
    cmd = step.get("cmd") or ""
    if "b64=" in cmd:
        raw = cmd.split("b64=", 1)[1].split("&", 1)[0]
        try:
            return [("b64.sh", base64.b64decode(raw + "=" * (-len(raw) % 4)))]
        except Exception as exc:  # 半截 base64 解不开很正常，摊开给人看原文更有用
            return [("b64.raw.txt", raw.encode("utf-8") + b"\n# decode failed: " + str(exc).encode())]
    if step.get("via") == "local":
        return [("local.txt", (cmd + "\n").encode("utf-8"))]
    return []


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 1
    job_id = argv[1].lstrip("/")
    if not job_id.endswith(".json"):
        job_id += ".json"
    src = pathlib.Path("relay/inbox") / job_id
    if not src.exists():
        print("no such job: %s" % src)
        return 1

    out = pathlib.Path("/tmp/jobs") / src.stem
    if "--out" in argv:
        out = pathlib.Path(argv[argv.index("--out") + 1])
    out.mkdir(parents=True, exist_ok=True)

    job = json.loads(src.read_text(encoding="utf-8"))
    print("job %s  %s" % (job.get("id"), job.get("note", "")))
    for i, step in enumerate(job.get("steps", [])):
        for name, blob in payloads(step):
            dst = out / ("%02d-%s" % (i, name))
            dst.write_bytes(blob)
            print("  [%d] %-8s %-10s -> %s (%d B)" % (i, step.get("via", "telnet"), name, dst, len(blob)))
    print("摊开到", out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
