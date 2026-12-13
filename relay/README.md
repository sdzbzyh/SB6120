# relay —— 让 AI 隔着 GitHub 操作这台机器

## 为什么需要它

Agent 的沙箱**只能出站**到 `github.com` / `api.github.com` / `pypi.org` 这几个域名，
够不到你内网的 `192.168.100.1`，也没有任何入站通道。所以"直接连上去"不可能。

但盒子**不需要上网**：让你的 PC 当桥就行。

```
   [SB6120]  ◄── telnet 2323 / HTTP 80 ──  [你的 PC: runner.py]
                                                     │  git pull / push
                                                     ▼
                                              [github.com/sdzbzyh/SB6120]
                                                     ▲
                                                     │  读写同一个仓库
                                              [Agent 的沙箱]
```

- **Agent** 把要执行的命令写进 `relay/inbox/NNNN.json`，推到分支上（并跑一次 `./relay/reindex.py` 更新清单）；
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

## 盒子的网口是双向的 —— 而且 `ethauto` 早就实现了

（这一节我上一版写错了：说"盒子只会当 DHCP 服务器"。实际行为是下面这张表，
这也是这条线开工时就定下的要求。）

| 对端是什么 | 盒子做什么 |
| --- | --- |
| **对端是 DHCP 服务器**（比如你家路由器） | **盒子当客户端**，取一个对方分配的地址；同时**保留 `192.168.100.1` 作为别名** |
| 对端是 DHCP 客户端（比如一台 PC） | 盒子当服务器，发 `192.168.100.10–50` |

逻辑就在 `device/etc/init.d/ethauto`（r36 起），rcS 后台调 `ethauto auto`；
`udhcpc` 的回调里会把 `192.168.100.1` 加回 `lan0:0` —— 所以**就算换网段，
`http://192.168.100.1/` 也不会失联**，现有工具、脚本、文档都不用改。

### 换线之后**必须**让盒子重新探测一次

对端身份只在**开机**和**手动跑 ethauto** 时判断；之后的 `watch_loop` 只补地址，不再探测。
所以线换了而盒子不重启的话，它会一直停在 server 模式，看着像"拿不到上游地址"。

- **r38 及更早的镜像**：重启盒子（`reboot`）最省事 —— 开机时对端已经是路由器，探测直接成功。
  （这些镜像上重跑 `auto` 会被一个 bug 挡住：它把我们自己起的 udhcpd 当成"原厂已就绪"，
  直接 `hands off` 退出。）
- **r39 起**：`/etc/init.d/ethauto auto`（或 `/sbin/ethauto auto`）就能重跑，不用重启。

### 挂到你家交换机上之后怎么确认

盒子上（串口或 telnet）：

```sh
/etc/init.d/ethauto status      # mode=client ip=192.168.1.x ... 或 mode=server ip=192.168.100.1
cat /var/tmp/ethmode
cat /var/tmp/ethauto.log        # 里面会有 "peer is dhcp server -> client mode on lan0"
```

你家路由器上：找 MAC **`00:22:10:42:79:89`**（lan0）的租约。
你自己的机器上：`ping <那个地址>`、`http://<那个地址>/`（r74 起只剩 80，8080 已停用）。

### 什么情况下会出事

如果那段线里**根本没有 DHCP 服务器**，盒子就会切成服务器模式往外发 `192.168.100.x`。
你家网络本来有一台路由器在发地址，两边各发各的 = 租约互相抢。所以：

- 挂之前确认那段线确实接在你家路由器后面；
- 先记下 `ethauto status` + 路由器租约表，出问题时能立刻看出是哪边赢了；
- 最坏情况拔线即可 —— 它不会写坏 flash 里任何东西。

## 三条路线，按省事程度排

| 路线 | 需要什么 | 适合谁 |
| --- | --- | --- |
| **B. Windows + PowerShell**（最省事） | 什么都不用装，PowerShell 是系统自带的 | 盒子照旧插在这台机器上，不动任何网线 |
| A. Debian + git + Python | 盒子挂到家交换机、从路由器拿地址后，Debian 单网口**也够用**（同一段 L2） | 想长期常驻、自动跑 |
| C. 手工上传 | 无 | 只跑一次 |

**为什么 Debian 单网口也够用**：把盒子挂到你家交换机后，盒子会从路由器拿一个
`192.168.x.y` 的地址（见上一节），而 Debian 的唯一网口也在同一段 L2 上 ——
于是它**同时**够得着盒子和 GitHub，不需要第二张网卡。

唯一要留意的是：盒子的 `192.168.100.1` 别名在同一段 L2 上也还在，
所以 `ping 192.168.100.1` 和 `ping <路由器分配的地址>` 可能都通（Windows 上后者更可靠）。

## 盒子现在的地址（2026-12-12 起：开机自动，无需人工）

盒子挂在家庭交换机上，固定地址 **`192.168.3.200`**，由 `/nvram/0/sb-net.sh`
在开机时自动配好（DHCP 被原厂固件拦住，换 MAC 也不行，所以改用静态）。
`192.168.100.1` 作为 `lan0:0` 别名保留。

**重启不会丢**，而且它会把 `ethauto` 和 `udhcpd` 杀掉，所以不会往家里网络发地址。
开关是 `/nvram/ethauto.static`；删掉它 + `/nvram/0/sys_setup.sh` 并重启即恢复原厂行为。

`runner.ps1` / `runner.py` 默认 `-BoxIP auto`：先试 `192.168.3.200`，不通再试
`192.168.100.1`，所以两个地址都不用你记。

⚠️ **重启会退回 server 模式**（r38 镜像里还没有 `staticup`），恢复见文末。

## 让 Windows 版也自动回传（D 方案）

`api.github.com` 实测可达（`STATUS=200`），所以只要给一个 token，结果就会自动推回仓库。

**只需做一次**：

1. 打开 https://github.com/settings/tokens?type=beta （fine-grained token）
2. Repository access → **Only select repositories** → `sdzbzyh/SB6120`
3. Permissions → Repository permissions → **Contents: Read and write**（其它都给 No access）
4. 生成后复制那串 `github_pat_...`

把这串存成 `runner.ps1` 旁边的 **`token.txt`**（纯文本，单行）。之后：

```powershell
powershell -ExecutionPolicy Bypass -File runner.ps1
```

脚本会自己读 `token.txt`，跑完任务就 `PUT` 到 `relay/out/`，**你不需要再手动上传**。
第一行会打印 `token: loaded (NN chars)` 表示读到了。

> ⚠️ `token.txt` 就是密码，别提交进仓库、别贴到聊天里。它只该躺在你自己电脑上。
> 想撤销随时在 GitHub 上删掉那个 token。

## 路线 B：Windows，什么都不用装（手工上传）

一条命令，先看它要干什么：

**先把这个文件弄到你的 PC 上**（不需要 git）：浏览器打开

```
https://raw.githubusercontent.com/sdzbzyh/SB6120/arena/8c1fe336-sb6120/relay/runner.ps1
```

`Ctrl+S` 存成 `runner.ps1`（比如 `C:\sb6120\runner.ps1`）。脚本自己从 GitHub 读 inbox，
不需要本地仓库。

然后：

```powershell
powershell -ExecutionPolicy Bypass -File runner.ps1 -DryRun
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

> **`runner.ps1` 必须是纯 ASCII。** Windows PowerShell 5.1 会把没有 BOM 的 UTF-8
> 当成本地代码页（中文系统是 GBK）读，中文注释会变成乱码并把引号吃掉，整个脚本
> 语法崩掉。所以这个文件里一句中文都没有 —— 中文说明只放在这份 README 里。
>
> 注意：`runner.ps1` 是在沙箱里写的，**没在真 PowerShell 上跑过**（这边没有 Windows）。
> 第一次请务必先 `-DryRun`，报错把原文发我。

## 路线 A：Debian / git + Python（**会自动回传，不用手工上传**）

放在家庭网段的 Debian 上跑。盒子的固定地址 `192.168.3.200` 就在同一段 L2，
所以单个网口同时够得着盒子和 GitHub。

```sh
git clone --depth 1 --filter=blob:none --sparse https://github.com/sdzbzyh/SB6120.git sb6120
cd sb6120
git sparse-checkout set relay
git fetch origin arena/8c1fe336-sb6120
git checkout -B work arena/8c1fe336-sb6120
git config user.name  "sb6120 relay"
git config user.email "relay@localhost"

python3 relay/runner.py --dry-run          # 只看要跑什么
python3 relay/runner.py --once             # 跑一轮（每条任务问一次 y/N）
python3 relay/runner.py --loop 30 --yes    # 常驻：不再问，结果自动 commit + push
```

`--yes` 模式下危险命令（`reboot`/`sbflash`/`mtd`/`setenv`/`rm -rf`/…）会被**直接拒绝**，
要放行得显式加 `--allow-danger` —— 因为仓库是公开的。

> 推送需要一次性的 GitHub 凭据（SSH key 或 PAT）。配好之后就是全自动，
> 之后 Agent 只要往 `relay/inbox/` 放任务，这边几十秒内跑完并把结果推回去。

### 路线 A 的旧说明（保留）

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
- `via: http`  —— 走 80 的 `/cgi-bin/api?<cmd>`（只读类命令最稳）；
  r75 起 runner **自动探测端口**（8080 → 80）。v14 把 8080 写死成默认值，
  而 r74 已经停用 8080，于是 0069/0070/0071 三条全是 "无法连接到远程服务器"，
  而浏览器打开 `http://<地址>/` 一切正常 —— 就是这个原因。
- `via: local` —— 在 PC 上跑（`ipconfig`、`ping`、`curl` 这类）
- `via: ssh`   —— 连 22 端口（自动带上老算法开关，`cm` 账号）

结果 `relay/out/0001.json` 里每条 step 都有 `rc`、`out`、耗时。

## 现在能做什么

一旦跑起来，下面这些就不用再手工复制粘贴了（也就是这两轮踩过的坑）：

- 开机日志整段抓取（串口那边你可以另外用 `--serial COM3` 扩展，见 runner 里的 TODO）；
- `bbcheck` 的完整输出、`ps`、`/proc/net/tcp`、`ifconfig -a`；
- 网页的结构化状态（`cmd=status|parts|env|check&slot=N`）；
- 刷写与切换槽之后的效果，都能自动留档。

## 盒子重启之后怎么恢复（r38 镜像）

```sh
ps | grep ethauto          # 把 /etc/init.d/ethauto 的 PID 全部 kill 掉
killall udhcpd             # 关键：否则盒子会往你家网络发 192.168.100.x
ifconfig lan0 192.168.3.200 netmask 255.255.255.0 up
ifconfig lan0:0 192.168.100.1 netmask 255.255.255.0 up
route add default gw 192.168.3.1
```

刷过 r39 之后就不用这套了：

```sh
echo "192.168.3.200 255.255.255.0 192.168.3.1" > /nvram/ethauto.static
/etc/init.d/ethauto staticup
```

## 清单与"看不到最新一单"

`relay/inbox/index.json` 是一份**静态清单**，早期 `runner.ps1` 完全依赖它来知道有哪些单子；
它是手写的，所以漏过一次：**0057 推上去了但没进清单，runner 一直只念到 0056**。

现在的做法（`runner.ps1` v14 起）：

1. 先用 contents API **列目录**（一份请求，永不走缓存）；
2. 拿不到再退回 `index.json`；
3. 最后还会在"已知最大编号"之上再探 12 个位置（连空 3 个才停），所以清单过期也藏不住新单。

另外两条兜底：

```powershell
powershell -ExecutionPolicy Bypass -File runner.ps1 -Jobs 0057      # 点名跑，完全不看清单
./relay/reindex.py --check                                          # 提交前查清单是否漏
```
