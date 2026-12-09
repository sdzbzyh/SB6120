# SB6120 Web 控制台（Linux 侧，替代 uBootKit 的 failsafe 界面）

给 SB6120 用的一套"网页刷机 + 备份 + 环境变量"控制台。它**不碰 U-Boot**，
运行在 Linux 用户态，用的是板子自带的 `ti_webserver`（CGI 容器）。

```
device/
├── www/index.html          单文件前端（状态 / 环境变量 / 备份 / 刷机 / 日志 / 重启）
├── www/cgi-bin/api         后端（POSIX sh，被 ti_webserver 当 CGI 调用）
├── src/sbflash.c           刷写/校验工具（uImage CRC + UBFI 长度表 + MTD 擦写）
├── src/build.sh            交叉编译脚本（TI Puma5 armeb 工具链）
└── install.sh              在设备上安装到 /nvram/www 并启动服务
```

## 一、编译（在 PC 上）

```bash
# 需要 Motorola/ARRIS 发布的 Puma5 工具链（armeb-linux-uclibceabi-gcc 4.2.0）
export PATH=/opt/armeb-linux/ti-puma5/usr/bin:$PATH
cd device/src && ./build.sh          # 产出 sbflash（静态链接，约 30 KB）
```

## 二、拷到设备（串口 login 后就是 root，无需密码）

```bash
# 方式 A：设备上有网络，直接 scp/http 拉过去
scp -r device root@192.168.100.1:/nvram/

# 方式 B：没有网络，用串口 + base64（文件都很小）
#   本地: base64 -w0 device/www/index.html | xclip
#   串口: echo '<base64>' | base64 -d > /nvram/www/index.html
```

## 三、安装并启动

```bash
cd /nvram/device
./install.sh            # 安装到 /nvram/www 并启动（若 80 端口被占用会提示）
./install.sh --replace  # 直接接管 80 端口（原厂 Web UI 会被替换，重启后恢复）
```

然后浏览器打开 **http://192.168.100.1/**（或你的 eth0 地址）。

## 四、能做什么

| 页面 | 功能 | 实现 |
|---|---|---|
| 状态 | 固件版本、内核、运行时间、内存、IP/MAC、`ACTIMAGE`、mtd 分区表 | `/proc`、`printenv` |
| 环境变量 | 读取/修改 U-Boot env（只写改动的项） | `/usr/sbin/printenv`、`/usr/sbin/setenv` |
| 备份 | 按分区下载（含 U-Boot、env、UBFI1/2、nvram） | `dd if=/dev/mtdN` |
| 刷写固件 | 上传 `puma5_ubfi` → 校验 → 写入**非运行中**的那一份 → 切 `ACTIMAGE` → 重启 | `sbflash verify/write` |
| 日志 | `dmesg` 尾部 | `dmesg` |
| 系统 | 重启 | `reboot` |

刷机后如果新镜像起不来，U-Boot 的 `bootcmd` 会自动尝试另一份镜像并把 `ACTIMAGE` 改回去
——这就是原厂的双镜像回滚，网页刷机和串口刷机一样安全。

## 五、注意事项

* `/nvram` 只有 320 KB，本套前端约 40 KB，够用；**别往里塞大文件**。
* 上传的镜像临时放在 `/var/tmp`（tmpfs，掉电即失），不会写坏 nvram。
* 没有 `sbflash` 时，"刷写"按钮会拒绝执行——先在 PC 上编译好再装上。
* 没有网络又不想编译？用 U-Boot 的 TFTP 路线：`run update1` / `run update2`（见 `docs/使用指南.md`）。
