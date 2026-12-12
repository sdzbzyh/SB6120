#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SB6120 relay runner (Python 版) —— 跑在 Debian/任意 Linux 上。
和 runner.ps1 做同一件事，但这台机器有 git，所以**结果会自动提交并推回仓库**，
不需要手工上传。

    python3 relay/runner.py --once              # 跑一轮
    python3 relay/runner.py --loop 30 --yes     # 常驻，每 30 秒拉一次，不再逐条问
    python3 relay/runner.py --dry-run           # 只看要执行什么

设计要点：
  * 只用标准库（telnet 自己用 socket 实现，不依赖 telnetlib 是否还在）；
  * 修好就跑：先 `git pull`，再跑 `relay/inbox/*.json` 里还没出现在
    `relay/out/` 的任务，然后把结果 `git add/commit/push` 回去；
  * 仓库是**公开**的，所以 `--yes` 模式下危险命令一律拒绝（黑名单见 DANGER）；
  * 每条命令有超时，输出截断到 64 KB。
"""
import argparse
import json
import os
import re
import socket
import subprocess
import sys
import time

MAX_OUT = 64 * 1024
BANNER = "Enter 'help' for a list of built-in commands."
HOSTS = ["192.168.3.200", "192.168.100.1"]      # 家里交换机上 / 直连 PC
TELNET_PORT = 2323
HTTP_PORT = 8080

# 公开仓库 + --yes 的护栏：这些词一出现就拒绝执行
DANGER = (
    "reboot", "sbflash", "flash_erase", "nandwrite", "mtd", "mkfs",
    "dd if=", "rm -rf", "setenv", "update1", "puma5_ubfi",
)


# ---------------------------------------------------------------- 清理输出
def clean(text, cmd):
    """去掉 telnet 协商字节、登录横幅、回显的命令行、行尾的 '# echo'。"""
    text = text.replace("\r", "")
    text = re.sub(r"\xff[\xfb-\xfe].", "", text, flags=re.S)
    text = "".join(c for c in text if c in "\n\t" or 32 <= ord(c) <= 126)
    i = text.find(BANNER)
    if i >= 0:
        text = text[i + len(BANNER):]
    lines = text.split("\n")
    while lines and (lines[0].strip() in ("", "#") or lines[0].lstrip().startswith("# ")):
        lines.pop(0)
    while lines and lines[-1].strip().startswith("# echo"):
        lines.pop()
    return "\n".join(lines).strip("\n")


# ---------------------------------------------------------------- 后端
def run_telnet(host, cmd, timeout, port=TELNET_PORT):
    marker = "__RELAY_%06d__" % int(time.time() * 1000 % 10 ** 6)
    try:
        s = socket.create_connection((host, port), timeout=6)
    except OSError as e:
        return "TELNET FAILED: cannot connect to %s:%d (%s)" % (host, port, e)
    buf = b""
    try:
        s.settimeout(1.0)
        try:                                    # 先把横幅读掉
            while True:
                chunk = s.recv(4096)
                if not chunk:
                    break
                buf += chunk
                if BANNER.encode() in buf:
                    break
        except socket.timeout:
            pass
        s.sendall(("\n" + cmd + "\necho " + marker + "\n").encode("ascii", "replace"))
        s.settimeout(timeout)
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                chunk = s.recv(4096)
            except socket.timeout:
                break
            if not chunk:
                break
            buf += chunk
            if marker.encode() in buf:
                break
    finally:
        try:
            s.close()
        except OSError:
            pass
    text = buf.decode("utf-8", "replace")
    i = text.find(marker)
    if i >= 0:
        text = text[:i]
    return clean(text, cmd)


def run_http(host, query, timeout, port=HTTP_PORT):
    import urllib.request
    url = "http://%s:%d/cgi-bin/api?%s" % (host, port, query)
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")
    except Exception as e:                      # noqa: BLE001
        return "HTTP FAILED: %s" % e


def run_local(cmd, timeout):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, timeout=timeout)
        out = (p.stdout + p.stderr).decode("utf-8", "replace")
        return out
    except subprocess.TimeoutExpired:
        return "LOCAL TIMEOUT after %ss" % timeout
    except Exception as e:                      # noqa: BLE001
        return "LOCAL FAILED: %s" % e


def resolve_host(want):
    if want and want != "auto":
        return want
    for h in HOSTS:
        try:
            s = socket.create_connection((h, TELNET_PORT), timeout=1.5)
            s.close()
            return h
        except OSError:
            continue
    return HOSTS[-1]


# ---------------------------------------------------------------- git
def git(*args, check=True):
    p = subprocess.run(
        ["git", "-c", "http.version=HTTP/1.1"] + list(args),
        capture_output=True, text=True,
    )
    if check and p.returncode != 0:
        sys.stderr.write("git %s failed: %s\n" % (" ".join(args), (p.stderr or "").strip()))
    return p


def pull(branch):
    git("pull", "--rebase", "origin", branch, check=False)


def push(branch, msg):
    add = subprocess.run(["git", "add", "relay/out"], capture_output=True, text=True)
    if add.returncode != 0:
        return False
    st = subprocess.run(["git", "status", "--porcelain", "relay/out"],
                        capture_output=True, text=True)
    if not st.stdout.strip():
        return True                              # 没有变化
    c = subprocess.run(["git", "commit", "-m", msg], capture_output=True, text=True)
    if c.returncode != 0:
        return False
    p = git("push", "origin", "HEAD:%s" % branch, check=False)
    if p.returncode != 0:                        # 别人推过东西，rebase 再来一次
        pull(branch)
        p = git("push", "origin", "HEAD:%s" % branch, check=False)
    return p.returncode == 0


# ---------------------------------------------------------------- 主流程
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=None, help="仓库工作副本目录（默认：脚本上一级）")
    ap.add_argument("--branch", default="arena/8c1fe336-sb6120")
    ap.add_argument("--host", default="auto", help="盒子地址，或 auto")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--loop", type=int, default=0, metavar="SEC")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true", help="不逐条确认（危险命令仍会被拒绝）")
    ap.add_argument("--allow-danger", action="store_true", help="连黑名单也放行（慎用）")
    ap.add_argument("--no-push", action="store_true")
    a = ap.parse_args()

    root = a.repo or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.chdir(root)
    inbox = os.path.join("relay", "inbox")
    outbox = os.path.join("relay", "out")
    if not os.path.isdir(inbox):
        sys.exit("找不到 %s —— 请在仓库根目录运行" % inbox)
    os.makedirs(outbox, exist_ok=True)

    host = resolve_host(a.host)
    print("仓库 %s  分支 %s  盒子 %s" % (root, a.branch, host), flush=True)

    while True:
        pull(a.branch)
        done = {f[:-5] for f in os.listdir(outbox) if f.endswith(".json")}
        todo = sorted(f for f in os.listdir(inbox)
                      if f.endswith(".json") and f[:-5] not in done)
        if not todo:
            print("没有新任务", flush=True)
        for f in todo:
            try:
                with open(os.path.join(inbox, f), encoding="utf-8") as fh:
                    job = json.load(fh)
            except Exception as e:              # noqa: BLE001
                print("跳过 %s：%s" % (f, e), flush=True)
                continue
            if not isinstance(job, dict) or "steps" not in job:
                continue                        # index.json 之类，不是任务
            print("\n===== %s  %s =====" % (job.get("id", f), job.get("note", "")), flush=True)
            for i, st in enumerate(job.get("steps", [])):
                print("  [%d] via=%s  %s" % (i, st.get("via", "telnet"), st.get("cmd", ""))[:200],
                      flush=True)
            if a.dry_run:
                continue

            bad = [st.get("cmd", "") for st in job.get("steps", [])
                   if any(w in st.get("cmd", "") for w in DANGER)]
            if bad and not a.allow_danger:
                print("  拒绝：任务里有黑名单命令（--allow-danger 可放行）", flush=True)
                continue
            if not a.yes:
                try:
                    ans = input("  执行这些命令？[y/N] ").strip().lower()
                except EOFError:
                    ans = "n"
                if ans != "y":
                    print("  跳过", flush=True)
                    continue

            results = []
            for i, st in enumerate(job.get("steps", [])):
                via = st.get("via") or "telnet"
                cmd = st.get("cmd", "")
                tmo = int(st.get("timeout") or 15)
                t0 = time.time()
                if via == "telnet":
                    out = run_telnet(host, cmd, tmo)
                elif via == "http":
                    out = run_http(host, cmd, tmo)
                elif via == "local":
                    out = run_local(cmd, tmo)
                else:
                    out = "REFUSED: unknown via=%s" % via
                sec = round(time.time() - t0, 1)
                out = out[:MAX_OUT]
                print("  [%d] %.1fs  %d bytes" % (i, sec, len(out)), flush=True)
                results.append({"via": via, "cmd": cmd, "rc": 0, "sec": sec, "out": out})

            rec = {
                "id": job.get("id", f[:-5]),
                "note": job.get("note", ""),
                "host": host,
                "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "steps": results,
            }
            path = os.path.join(outbox, "%s.json" % rec["id"])
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(rec, fh, ensure_ascii=False, indent=2)
            print("  写入 %s" % path, flush=True)

            if not a.no_push:
                if push(a.branch, "relay: results %s" % rec["id"]):
                    print("  已推回仓库", flush=True)
                else:
                    print("  推送失败（先修 git 配置/权限），结果只在本地", flush=True)

        if not a.loop:
            break
        time.sleep(a.loop)


if __name__ == "__main__":
    main()
