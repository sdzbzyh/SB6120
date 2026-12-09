# 参考：uBootKit（U-Boot 内置 Web 救援界面）源码副本

来源：<https://github.com/chenxin527/uboot-qsdk12.5-build> 的 `u-boot-2016/failsafe/`
（GPL-2.0；`failsafe.c` 头部注明作者 chenxin527，httpd/tcp 来自 MediaTek 2019 年的 U-Boot 补丁）。

**这是给用户参考/移植用的，不是本项目的构建目标。**
可行性分析见 [`../webui-port.md`](../webui-port.md)：这套东西**不能**跑在 SB6120 的
U-Boot 1.2.0 里（没有 TCP 协议栈，且 128 KB 分区只剩 21 KB），但它的**前端页面**
可以原样接到 SB6120 Linux 侧的 `ti_webserver`（CGI）上。

| 目录/文件 | 内容 |
|---|---|
| `fsdata/` | 前端（12 个文件）：`index.html`、`main.js`(283 KB)、`style.css`(87 KB)、`backup.html`、`env.html`、`mac.html`、`network.html`、`settings.html`、`syslog.html`、`webterm.html`、`reboot.html`、`404.html` |
| `failsafe.c` | U-Boot 命令 `httpd`、主循环、URI 注册 |
| `modules/` | 各接口后端：`backup.c`、`env.c`、`mac.c`、`network.c`、`sysinfo.c`、`syslog.c`、`upgrade.c`、`webterm.c`、`mibib.c`（高通分区表）、`misc.c`、`helpers.c` |
| `fs.c` / `fs.h` | 把 `fsdata` 编译成内嵌只读文件系统（可选 gzip） |
| `Makefile` / `Kconfig` | 构建集成（`makefsdata` Perl 脚本把 fsdata 生成 `httpd-fsdata.c`） |
