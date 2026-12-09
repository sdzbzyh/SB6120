# /nvram（Flash 0x7B0000，320 KB，JFFS2）解包内容

来源：`SB6120.bin` 偏移 `0x7b0000`、长度 `0x50000` → `extracted/nvram-0x7b0000.jffs2`
→ `jefferson extracted/nvram-0x7b0000.jffs2 -d out/`

JFFS2 里的文件是"节点编号"，没有目录项语义，所以目录名就是节点号。

| 节点 | 大小 | 内容 |
|---|---|---|
| `0/0` | 68 B | **启动配置**：指向 `/etc/scripts/sys_startup.sh` 的 TLV 记录 |
| `1/1` | 1994 B | **prodset 产品参数库**（PlatformDb）：厂商字符串 `Motorola Corporation`、24 位序列号、对 `dl_cm_cert.cer`/`dl_cm_key_priv.bin`/`dl_cm_root_pub_key.bin` 的引用 |
| `1/2` | 535 B | 安全下载的**已签名镜像记录**：`Moto_SB612x_6141-1.0.6.14-SCM01_C_140318.p7`、`...-1.0.6.12-SCM00_C_130322.p7`（PKCS#7，带 notBefore/notAfter） |
| `1/3` | 6055 B | **事件日志**（DOCSIS 事件 TLV）：CM-MAC、CMTS-MAC、`CM-QOS=1.1`、`CM-VER=3.0`、重启原因（power reset / TLV-11 等） |
| `1/DownstreamCal/*` | 40 B–7.8 KB | **下行工厂校准**（MxL201 调谐器、rffe、saw、aaf、gcAttn/gcDnc/gcRl、ifVga、clearTune、capTrimAvrg、refChannel） |
| `1/UpstreamCal/*` | 12 B / 386 B | **上行校准**表（usParametersFile / usTablesFile） |
| `1/run_docsis` | 17 B | 启动参数：`runall -U 4 -D 4`（4 上行 / 4 下行） |
| `3/5` | 856 B | 二进制统计记录（大部分为 0xFF 填充） |
| `6/1` `6/2` `6/3` | 68 / 564 / 52 B | 二进制状态/统计记录 |
| `reboot_reason.txt` | 0 B | 空文件（jefferson 解出时权限异常，内容为空） |

## 为什么没有 `1/security/`

原始提取里有：

```
1/security/cm_cert.cer              （DOCSIS 设备证书）
1/security/cm_key_prv.bin           （DOCSIS 设备私钥）
1/security/download/dl_cm_cert.cer
1/security/download/dl_cm_key_priv.bin
```

这些是**这台设备用于向运营商证明身份的材料（证书 + 私钥）**。把它们提交进一个公开仓库
等于公开自己的设备身份，且 git 历史很难彻底清除，所以**默认不纳入版本库**。
如果你确实要（例如仓库是私有的、只做本地研究），告诉我，我再放进来；
在那之前只有它们的 **sha256 与大小** 记录在本目录下的 `security-hashes.txt`。

## 记录格式（顺带记一下，方便以后解析）

这些文件是 **TLV 记录序列**：头部 4 字节（`00 00 00 N`），随后是若干
`u16 tag | u16 len | payload(按 4 字节对齐)`。例如 `0/0`：

```
00 00 00 03           版本/类型
3f 80 00 00 00 00 00 00 ...
00 01 00 1c  "/etc/scripts/sys_startup.sh\0\0"     ← 启动脚本路径
00 02 00 04  00 00 00 01                            ← 使能
```
