#!/usr/bin/env python3
"""
最小只读 TFTP 服务器（RFC 1350），给 SB6120 的 U-Boot `tftpboot` 用。

    python3 tools/tftp_server.py --dir . --port 69

* 只用 Python 3 标准库，Windows / Linux / macOS 都能跑；
* 只实现读（RRQ），512 字节块，不做 option 协商 —— U-Boot 1.2.0 的 tftp
  客户端不会协商 blksize，正好匹配；
* 每个请求打一行日志（文件名、大小、完成的块数），传完一块都不少才算成功。

Linux/macOS 上 69 是特权端口，需要 `sudo python3 ...`（或者换个端口：
U-Boot 侧没法定服务器端口，所以必须 69，除非本机 69 被占用）。
Windows 上直接运行即可，记得在防火墙里放行 python（UDP 入站）。
"""
import argparse
import os
import socket
import struct
import sys
import threading
import time

OP_RRQ, OP_DATA, OP_ACK, OP_ERROR = 1, 3, 4, 5
BLOCK = 512


def log(msg):
    sys.stderr.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), msg))
    sys.stderr.flush()


def send_error(sock, addr, code, text):
    sock.sendto(struct.pack(">HH", OP_ERROR, code) + text.encode() + b"\0", addr)


def serve_file(path, peer, name):
    """Send one file to one client (each transfer gets its own socket/TID)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(2.0)
    size = os.path.getsize(path)
    total = (size + BLOCK - 1) // BLOCK + 1
    log("%s 请求 %s（%d 字节，%d 块）" % (peer[0], name, size, total))
    sent_blocks = 0
    with open(path, "rb") as f:
        block = 1
        while True:
            data = f.read(BLOCK)
            pkt = struct.pack(">HH", OP_DATA, block & 0xFFFF) + data
            for _try in range(6):
                sock.sendto(pkt, peer)
                try:
                    ack, _ = sock.recvfrom(1024)
                except socket.timeout:
                    continue
                if len(ack) >= 4 and struct.unpack(">H", ack[:2])[0] == OP_ACK \
                        and struct.unpack(">H", ack[2:4])[0] == (block & 0xFFFF):
                    break
            else:
                log("%s 传输中断（块 %d）" % (peer[0], block))
                sock.close()
                return
            sent_blocks += 1
            if len(data) < BLOCK:
                break
            block += 1
            if block % 1024 == 0:
                log("%s %d / %d 块" % (peer[0], block, total))
    log("%s 完成：%d 字节 / %d 块" % (peer[0], size, sent_blocks))
    sock.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=".", help="TFTP 根目录（默认当前目录）")
    ap.add_argument("--port", type=int, default=69)
    ap.add_argument("--iface", default="0.0.0.0",
                    help="监听地址（电脑有多张网卡时建议写实际 IP）")
    a = ap.parse_args()
    root = os.path.abspath(a.dir)

    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind((a.iface, a.port))
    except PermissionError:
        sys.exit("绑定 %d 端口需要 root：sudo python3 %s" % (a.port, sys.argv[0]))
    except OSError as e:
        sys.exit("绑定 %s:%d 失败：%s" % (a.iface, a.port, e))

    log("TFTP 根目录 %s，监听 %s:%d" % (root, a.iface, a.port))
    log("把固件放在该目录并命名为 puma5_ubfi，然后在 U-Boot 里 run update1")

    while True:
        try:
            pkt, peer = s.recvfrom(1024)
        except KeyboardInterrupt:
            break
        if len(pkt) < 4:
            continue
        op = struct.unpack(">H", pkt[:2])[0]
        if op != OP_RRQ:
            send_error(s, peer, 4, "only read requests are supported")
            continue
        parts = pkt[2:].split(b"\0")
        name = parts[0].decode("latin1")
        path = os.path.join(root, os.path.basename(name))
        if not os.path.isfile(path):
            log("%s 请求不存在的文件 %r" % (peer[0], name))
            send_error(s, peer, 1, "file not found")
            continue
        threading.Thread(target=serve_file, args=(path, peer, name),
                         daemon=True).start()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
