#!/usr/bin/env python3
"""重建 relay/inbox/index.json（按文件名排序）。

index.json 只是 runner.ps1 在没有 contents API 时的静态清单；v14 的 runner 已经会
自己去列目录，但清单仍然要准，否则离线环境下又会"看不到最新那一单"。

    ./relay/reindex.py            # 重写 relay/inbox/index.json
    ./relay/reindex.py --check    # 只检查，不写（CI/提交前用）
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
INBOX = os.path.join(HERE, "inbox")
INDEX = os.path.join(INBOX, "index.json")


def wanted():
    return sorted(f for f in os.listdir(INBOX)
                  if f.endswith(".json") and f != "index.json")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()

    want = wanted()
    have = []
    if os.path.exists(INDEX):
        with open(INDEX, encoding="utf-8") as fh:
            have = [str(x) for x in json.load(fh)]
    if have == want:
        print("index.json 已是最新（%d 单）" % len(want))
        return 0
    missing = [f for f in want if f not in have]
    if missing:
        print("index.json 缺: " + " ".join(missing), file=sys.stderr)
    if a.check:
        return 1
    with open(INDEX, "w", encoding="utf-8") as fh:
        json.dump(want, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print("已重写 index.json（%d 单）" % len(want))
    return 0


if __name__ == "__main__":
    sys.exit(main())
