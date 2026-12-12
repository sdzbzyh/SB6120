# relay —— 让 AI 隔着 GitHub 操作这台机器

## 为什么需要它

Agent 的沙箱**只能出站**到 `github.com` / `api.github.com` / `pypi.org` 这几个域名，
够不到你内网的 `192.168.100.1`，也没有任何入站通道。所以"直接连上去"不可能。

但盒子**不需要上网**：让你的 PC 当桥就行。

```
   [SB6120]  ◄── telnet 2323 / HTTP 8080 ──  [你的 PC: runner.py]
                                                     │  git pull / push
                                                     ▼
                                              [github.com/sdzbzyh/SB6120]
                                                     ▲
                                                     │  读写同一个仓库
                                              [Agent 的沙箱]
```

- **Agent** 把要执行的命令写进 `relay/inbox/NNNN.json`，推到分支上；
- **runner.py**（跑在你的 PC 上）取下来，**逐条问你 Y/n**，执行，把结果写进 `relay/out/NNNN.json` 推回去；
- **Agent** 下次读 `relay/out/` 就知道结果了。

## 信任模型（仓库是**公开**的，所以这条很重要）

| 防线 | 说明 |
| --- | --- |
| 执行前确认 | runner 默认**每条命令都要你敲 `y`**。加 `--yes` 才会自动执行 —— 只在你确认过 inbox 内容之后再用 |
| 只读执行流 | runner **从不修改你的分支**，结果推到独立分支 `relay-out` |
| 白名单 | 只认 `via` 是 `telnet` / `http` / `local` / `ssh` 这四种，其它一律拒绝 |
| 超时 + 截断 | 每条命令有超时，输出超过 64 KB 截断 |
| 不碰凭据 | runner 里没有任何口令；telnet 2323 是明码免密的 |

有人往公开仓库提 PR 改 `relay/inbox/` 是没用的 —— 他改不了你的**分支**；
就算有人能写，runner 也会先问你。

## 先回答一个拓扑问题：**别把盒子挂到你家交换机上**

很多人第一反应是"把它接到交换机上，让它也上网"。这条路有三个硬事实挡着：

| 事实 | 依据 |
| --- | --- |
| **盒子的 LAN 侧是 DHCP 服务器，不是客户端** | 它给 `192.168.100.10–63` 发地址（池子来自 `/nvram/8/1/dhcpServer.conf`），从不去向你家路由器要地址 |
| **它的 WAN 侧要 CMTS** | `wan0` 是 DOWN，没有有线电视头端/开户，DOCSIS 永远协商不上，不存在"上游分配地址"这回事 |
| **挂上去 = 在你的 L2 里多一个网关** | 它会成为一个 NAT 路由器 + 第二个 DHCP 服务器。最坏结果：你家其他设备被它抢走地址，掉进 `192.168.100.x` 的孤岛 |

所以结论是：**不需要动任何网线**。Windows 那台机器本来就同时够得着盒子和互联网，
中转站直接跑在它上面 —— 见下面的路线 B。

（真要挂共享交换机也不是不行，但必须先把它的 `udhcpd` 停掉，再给静态地址；
收益为零，风险不为零，不推荐。）

## 三条路线，按省事程度排

| 路线 | 需要什么 | 适合谁 |
| --- | --- | --- |
| **B. Windows + PowerShell**（推荐） | 什么都不用装，PowerShell 是系统自带的 | 你现在的情况：不能装 Python/git，但盒子就插在这台机器上 |
| A. Debian + git + Python | Debian 要有**两个**网络（见下） | 想长期常驻、自动跑 |
| C. 手工上传 | 无 | 只跑一次 |

**Debian 单网口的问题**：它的唯一网口要么接盒子（`192.168.100.2/24`），
那样它就没有互联网、够不到 GitHub；要么接你家交换机，那样够不到盒子。
要同时满足只有两种办法：加一个 USB 网卡（几十块钱，最干净），或者把盒子也挂到
共享交换机上（就是上面不推荐的那种）。**所以如果只是让 Agent 上去跑命令，
用 Windows 那台就够了，Debian 可以先不动。**

## 路线 B：Windows，什么都不用装（推荐）

一条命令，先看它要干什么：

```powershell
powershell -ExecutionPolicy Bypass -File relay\runner.ps1 -DryRun
```

确认没问题再去掉 `-DryRun`：

```powershell
powershell -ExecutionPolicy Bypass -File relay\runner.ps1
```

- 它会问你 `执行这些命令？[y/N]`，**每条 job 问一次**；
- 结果写到本地 `relay-out\0001.json`，并打印出来；
- **没有 `-Token` 时不会推送**：你把这个文件拖进 GitHub 网页的 `relay/out/` 就行
  （你之前传 `SB6120_r36.bin` 用的就是那个"Add files via upload"，同一套动作）。

想让它自动推回去、连拖拽都省掉，就给它一个**只对这个仓库有写权限**的 fine-grained PAT：

```powershell
powershell -ExecutionPolicy Bypass -File relay\runner.ps1 -Token ghp_xxx
```

> 注意：`runner.ps1` 是在沙箱里写的，**没在真 PowerShell 上跑过**（这边没有 Windows）。
> 第一次请务必先 `-DryRun`，报错把原文发我。

## 路线 A：Debian / git + Python（想常驻时用）

前提：这台 Debian 要能**同时**够到盒子和互联网（见上面的"单网口"说明）。
仓库里 `firmware/` 有 400 MB，所以**不要整仓 clone**，用稀疏检出只拿 `relay/`：

```sh
git clone --depth 1 --filter=blob:none --sparse https://github.com/sdzbzyh/SB6120.git sb6120
cd sb6120
git sparse-checkout set relay
git fetch origin arena/8c1fe336-sb6120
git checkout -B work arena/8c1fe336-sb6120
```

然后：

```sh
python3 relay/runner.py --dry-run    # 先看
python3 relay/runner.py --once       # 跑一轮
python3 relay/runner.py --loop 30    # 常驻
```

| 参数 | 作用 |
| --- | --- |
| `--once` | 跑一轮就退出（默认） |
| `--loop 30` | 每 30 秒拉一次，常驻 |
| `--dry-run` | 只显示要执行什么，不执行、不推送 |
| `--yes` | 不逐条确认（危险，建议只在 `--dry-run` 看过之后用） |
| `--host 192.168.100.1` | 盒子地址 |
| `--no-push` | 结果只写本地文件，不推 GitHub |

## 命令格式

`relay/inbox/0001.json`：

```json
{
  "id": "0001",
  "note": "基线快照（只读，不写 flash）",
  "steps": [
    {"via": "telnet", "cmd": "uname -a", "timeout": 10},
    {"via": "http",   "cmd": "cmd=status"},
    {"via": "local",  "cmd": "ipconfig"}
  ]
}
```

- `via: telnet` —— 连盒子 2323，用 shell 跑（**主用**）
- `via: http`  —— 走 8080 的 `/cgi-bin/api?<cmd>`（只读类命令最稳）
- `via: local` —— 在 PC 上跑（`ipconfig`、`ping`、`curl` 这类）
- `via: ssh`   —— 连 22 端口（自动带上老算法开关，`cm` 账号）

结果 `relay/out/0001.json` 里每条 step 都有 `rc`、`out`、耗时。

## 现在能做什么

一旦跑起来，下面这些就不用再手工复制粘贴了（也就是这两轮踩过的坑）：

- 开机日志整段抓取（串口那边你可以另外用 `--serial COM3` 扩展，见 runner 里的 TODO）；
- `bbcheck` 的完整输出、`ps`、`/proc/net/tcp`、`ifconfig -a`；
- 网页 8080 的结构化状态（`cmd=status|parts|env|check&slot=N`）；
- 刷写与切换槽之后的效果，都能自动留档。
