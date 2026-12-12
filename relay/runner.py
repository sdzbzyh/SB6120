#!/usr/bin/env python3
"""
SB6120 relay runner —— 跑在你的 PC 上，把 GitHub 仓库变成 Agent 和这台机器之间的中转站。

    python relay/runner.py --once          # 跑一轮
    python relay/runner.py --loop 30       # 常驻，每 30 秒拉一次
    python relay/runner.py --dry-run       # 只看要执行什么

设计要点：
  * 只用标准库，Windows / Linux 都能跑；
  * **每条命令默认要你敲 y**（仓库是公开的，见 relay/README.md 的信任模型）；
  * 从不改你的工作分支，结果推到独立分支 relay-out；
  * 所有输出有超时和大小上限，跑飞了也不会把仓库撑爆。
"""
import argparse
import json
import os
import socket
import subprocess
import sys
import time

MAX_OUT = 64 * 1024
SSH_OPTS = [
    "-oKexAlgorithms=+diffie-hellman-group1-sha1",
    "-oHostKeyAlgorithms=+ssh-rsa",
    "-oCiphers=+aes128-cbc",
    "-oStrictHostKeyChecking=no",
    "-oUserKnownHostsFile=/dev/null" if os.name != "nt" else "-oUserKnownHostsFile=NUL",
]


# ---------------------------------------------------------------- backends
def run_telnet(host, port, cmd, timeout):
    """连 2323（utelnetd -> /bin/sh），跑一条命令，用回显标记判断结束。"""
    marker = "__RELAY_%d__" % int(time.time() * 1000 % 10 ** 9)
    s = socket.create_connection((host, port), timeout=6)
    s.settimeout(timeout)
    buf = b""
    try:
        time.sleep(0.3)
        s.sendall(b"\n")
        s.sendall(cmd.encode() + b"\n")
        s.sendall(("echo %s\n" % marker).encode())
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                d = s.recv(4096)
            except socket.timeout:
                break
            if not d:
                break
            buf += d
            if marker.encode() in buf:
                break
    finally:
        s.close()
    text = buf.decode("latin1", "replace").replace("\r", "")
    cut = text.find(marker)
    if cut >= 0:
        text = text[:cut]
    lines = text.split("\n")
    # 去掉本地回显的那两行（命令本身 + 空行）
    if lines and lines[0].strip() == cmd.strip():
        lines = lines[1:]
    return 0, "\n".join(lines).strip("\n")


def run_http(host, port, query, timeout):
    """走 8080 的 /cgi-bin/api?<query>。"""
    import urllib.request
    url = "http://%s:%d/cgi-bin/api?%s" % (host, port, query.strip())
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return 0, r.read().decode("latin1", "replace")
    except Exception as e:                                    # noqa: BLE001
        return 1, "HTTP 失败: %s" % e


def run_local(cmd, timeout):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).decode("latin1", "replace")
    except Exception as e:                                    # noqa: BLE001
        return 1, "本地命令失败: %s" % e


def run_ssh(host, cmd, timeout):
    argv = ["ssh"] + SSH_OPTS + ["-p", "22", "cm@" + host, cmd]
    try:
        p = subprocess.run(argv, capture_output=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).decode("latin1", "replace")
    except Exception as e:                                    # noqa: BLE001
        return 1, "ssh 失败: %s" % e


def execute(step, host):
    via = step.get("via", "telnet")
    cmd = step.get("cmd", "")
    timeout = int(step.get("timeout", 15))
    if via == "telnet":
        return run_telnet(host, 2323, cmd, timeout)
    if via == "http":
        return run_http(host, 8080, cmd, timeout)
    if via == "local":
        return run_local(cmd, timeout)
    if via == "ssh":
        return run_ssh(host, cmd, timeout)
    return 1, "拒绝执行：未知的 via=%r（只认 telnet/http/local/ssh）" % via


# ---------------------------------------------------------------- git
def sh(*argv, **kw):
    return subprocess.run(argv, capture_output=True, text=True, **kw)


def git_pull():
    r = sh("git", "pull", "--ff-only", "--quiet")
    if r.returncode != 0:
        print("  [git pull] %s" % (r.stderr.strip() or r.stdout.strip()))


def git_push_results(paths):
    sh("git", "add", *paths)
    r = sh("git", "commit", "-m", "relay: results")
    if r.returncode != 0:
        return
    r = sh("git", "push", "origin", "HEAD:relay-out")
    if r.returncode != 0:
        print("  [git push] %s" % (r.stderr.strip() or r.stdout.strip()))
    else:
        print("  已推送到 relay-out")


def load_done(outdir):
    done = set()
    if os.path.isdir(outdir):
        for f in os.listdir(outdir):
            if f.endswith(".json"):
                done.add(f[:-5])
    return done


def resolve_host(want):
    """盒子可能有两个地址：直连 192.168.100.1 / 挂在家庭交换机上 192.168.3.200。"""
    if want and want != "auto":
        return want
    for c in ("192.168.3.200", "192.168.100.1"):
        try:
            s = socket.create_connection((c, 2323), timeout=1.5)
            s.close()
            return c
        except Exception:                                   # noqa: BLE001
            pass
    return "192.168.100.1"


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="auto")
    ap.add_argument("--inbox", default=os.path.join("relay", "inbox"))
    ap.add_argument("--outbox", default=os.path.join("relay", "out"))
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--loop", type=int, default=0, metavar="SEC")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--no-push", action="store_true")
    a = ap.parse_args()

    a.host = resolve_host(a.host)
    print("盒子地址：%s" % a.host)

    if not os.path.isdir(a.inbox):
        sys.exit("找不到 %s —— 请在仓库根目录运行" % a.inbox)
    os.makedirs(a.outbox, exist_ok=True)

    while True:
        git_pull()
        done = load_done(a.outbox)
        todo = sorted(f for f in os.listdir(a.inbox)
                      if f.endswith(".json") and f[:-5] not in done)
        if not todo:
            print("inbox 里没有待执行的东西")
        for f in todo:
            path = os.path.join(a.inbox, f)
            try:
                job = json.load(open(path, encoding="utf-8"))
            except Exception as e:                            # noqa: BLE001
                print("跳过 %s：%s" % (f, e))
                continue
            print("\n===== %s  %s =====" % (job.get("id", f), job.get("note", "")))
            for i, st in enumerate(job.get("steps", [])):
                print("  [%d] via=%s  %s" % (i, st.get("via", "telnet"), st.get("cmd", "")))
            if a.dry_run:
                continue
            if not a.yes:
                ans = input("执行这些命令？[y/N] ").strip().lower()
                if ans != "y":
                    print("  跳过（不计入 outbox，下次还会问）")
                    continue
            results = []
            for i, st in enumerate(job.get("steps", [])):
                t0 = time.time()
                rc, out = execute(st, a.host)
                out = out[:MAX_OUT]
                dt = round(time.time() - t0, 1)
                print("  [%d] rc=%s  %ss  %d 字节" % (i, rc, dt, len(out)))
                results.append({"via": st.get("via", "telnet"), "cmd": st.get("cmd", ""),
                                "rc": rc, "sec": dt, "out": out})
            rec = {"id": job.get("id", f[:-5]), "note": job.get("note", ""),
                   "host": a.host, "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                   "steps": results}
            outp = os.path.join(a.outbox, (job.get("id", f[:-5])) + ".json")
            with open(outp, "w", encoding="utf-8") as fh:
                json.dump(rec, fh, ensure_ascii=False, indent=1)
            print("  结果写入 %s" % outp)
            if not a.no_push:
                git_push_results([outp])

        if not a.loop:
            break
        time.sleep(a.loop)


if __name__ == "__main__":
    main()
