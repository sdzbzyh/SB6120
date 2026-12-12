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

## 一次性准备（在 PC 上，约 3 分钟）

仓库里 `firmware/` 有 400 MB，所以**不要整仓 clone**，用稀疏检出只拿 `relay/`：

```bat
git clone --depth 1 --filter=blob:none --sparse https://github.com/sdzbzyh/SB6120.git sb6120
cd sb6120
git sparse-checkout set relay
git fetch origin arena/8c1fe336-sb6120
git checkout -B work arena/8c1fe336-sb6120
```

> 第一次 `git push` 会要求登录 GitHub（浏览器弹窗或 PAT）—— 那是你自己的账号，
> 不需要交给 Agent。

## 用法

```bat
python relay\runner.py --once
```

它做四件事：`git pull` → 找出 inbox 里还没执行过的命令 → 逐条问你 → 结果推到 `relay-out`。

常用参数：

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
