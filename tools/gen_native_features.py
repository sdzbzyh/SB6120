#!/usr/bin/env python3
"""把原厂的功能清单(docsis.pcd / system.pcd 里的 RULE 块)生成成网页用的表。

    python3 tools/gen_native_features.py [--check]

产物：device/www/natfeat.htm，每行 "组|名称|原厂状态|进程或模块名|说明"
  原厂状态 1 = ACTIVE = YES   0 = ACTIVE = NO
  进程/模块名 = 网页拿它去 ps / /sys/module 的输出里做子串匹配，判断"此刻在不在跑"

数据来源是解包出来的原厂 rootfs（tools/build_device_firmware.sh 也是从
extracted/rootfs-1.0.6.14 起步），所以状态和镜像内容永远一致。
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PCD_DIR = ROOT / "extracted" / "rootfs-1.0.6.14" / "etc" / "scripts"
OUT = ROOT / "device" / "www" / "natfeat.htm"

# 规则 -> (分组, 中文名, 查找用的进程/模块名, 说明)
# 说明写"它到底干什么"，给不懂 DOCSIS 的人看。
META = {
    # ---- 驱动与内核模块 ----
    "DOCSIS_BRIDGE": ("驱动与内核模块", "DOCSIS 桥驱动", "docsis_bridge",
                      "在 Cable 侧和以太网口之间转发帧，CPE 上网靠它"),
    "DOCSIS_CNI": ("驱动与内核模块", "Cable 网络接口", "avalanche_cnid",
                   "Cable 侧的网络设备（cni0）"),
    "DOCSIS_HALVLYNQ": ("驱动与内核模块", "VLYNQ 总线", "hal_vlynq",
                        "PUMA5 芯片内部互连总线"),
    "DOCSIS_SOCIFDRV": ("驱动与内核模块", "SoC 接口驱动", "soc_if_driver",
                        "用户态程序访问芯片寄存器的通道"),
    "DOCSIS_MKNODSOCIFDRV": ("驱动与内核模块", "/dev/soc_if_driver", "soc_if_driver",
                             "上面那个驱动的设备节点"),
    "DOCSIS_MNG": ("驱动与内核模块", "DOCSIS 管理通道", "docsis_mng",
                   "厂商工具读写 MAC 层的通道"),
    "DOCSIS_MKNODMNG": ("驱动与内核模块", "/dev/docsis_mng", "docsis_mng",
                        "管理通道的设备节点"),
    "DOCSIS_KINTR": ("驱动与内核模块", "内核中断服务", "kintr",
                     "把硬件中断转给用户态守护进程"),
    "DOCSIS_FILTERCLASS": ("驱动与内核模块", "下行过滤器/分类器", "docsis_fltr_class",
                           "按规则过滤、分类下行包"),
    "DOCSIS_PP": ("驱动与内核模块", "包处理器加速", "docsis_pp",
                  "硬件加速转发，CLI 的 docsis Pp 菜单就是看它"),
    "DOCSIS_HALIOV": ("驱动与内核模块", "HAL IOV（虚拟化）", "hal_iov",
                      "IOV 虚拟化支持"),
    "DOCSIS_EROUTERTESTDLM": ("驱动与内核模块", "路由器测试驱动", "erouter_test",
                              "产测用的驱动"),

    # ---- DOCSIS 核心 ----
    "DOCSIS_APPRUN": ("DOCSIS 核心", "应用运行标志", "app_run",
                      "写 /var/tmp/app_run，告诉各组件\"可以干活了\""),
    "DOCSIS_INITONCE": ("DOCSIS 核心", "一次性初始化", "docsis_init_once",
                        "开机把 DOCSIS 栈初始化一次"),
    "DOCSIS_HALCMDMBOX": ("DOCSIS 核心", "硬件命令邮箱", "hal_cmd_mbox",
                          "用户态向 MAC 硬件下命令"),
    "DOCSIS_HALEVENTMBOX": ("DOCSIS 核心", "硬件事件邮箱", "hal_event_mbox",
                            "硬件把事件送回用户态"),
    "DOCSIS_MLX": ("DOCSIS 核心", "主控进程 mlx", "mlx",
                   "DOCSIS 协议主循环（-d DOCINT -n 8）"),
    "DOCSIS_HALTUNERMGR": ("DOCSIS 核心", "调谐器管理", "hal_tuner_mgr",
                           "管宽带/窄带调谐器与解调器"),
    "DOCSIS_FCDEV": ("DOCSIS 核心", "过滤器设备初始化", "dfltr_class_init",
                     "建过滤器类设备"),
    "DOCSIS_DBRIDGEINIT": ("DOCSIS 核心", "DOCSIS 桥初始化", "dbridge_init",
                           "初始化 DOCSIS 桥（CPE 地址学习）"),
    "DOCSIS_DBRIDGEMDFINIT": ("DOCSIS 核心", "桥 MDF 初始化", "dbridge_mdf_init",
                              "多播转发数据库"),
    "DOCSIS_DBRIDGEL2VPNDSINIT": ("DOCSIS 核心", "桥 L2VPN 下行初始化", "dbridge_l2vpn_ds_init",
                                  "运营商 L2VPN 下行"),
    "DOCSIS_PPDEV": ("DOCSIS 核心", "包处理器设备初始化", "dpp_dev_init",
                     "建包处理器的设备节点"),
    "DOCSIS_BPIAUTH": ("DOCSIS 核心", "BPI+ 认证", "bpi_auth",
                       "运营商基线隐私认证（能不能上网就卡在这）"),
    "DOCSIS_BPITEK": ("DOCSIS 核心", "BPI+ 密钥", "bpi_tek",
                      "BPI+ 密钥交换"),
    "DOCSIS_BPISAMAP": ("DOCSIS 核心", "BPI+ SA 映射", "bpi_sa_map",
                        "安全关联映射"),
    "DOCSIS_QOSDSXSM": ("DOCSIS 核心", "QoS DSx 状态机", "qos_dsx_sm",
                        "动态业务流（DSA/DSC/DSD）状态机"),
    "DOCSIS_DISPATCHER": ("DOCSIS 核心", "消息分发器", "dispatcher",
                          "组件之间收发消息"),
    "DOCSIS_MACDRIVER": ("DOCSIS 核心", "MAC 驱动", "docsis_mac_driver",
                         "下行/上行信道与 MAC 调度"),
    "DOCSIS_MACMANAGER": ("DOCSIS 核心", "MAC 管理", "docsis_mac_manager",
                          "MAC 状态与信道管理"),
    "DOCSIS_CMSTATUS": ("DOCSIS 核心", "CM-STATUS 上报", "cm_status",
                        "向 CMTS 上报信道状态事件"),

    # ---- 网络与 DHCP ----
    "DOCSIS_DHCPV4": ("网络与 DHCP", "DHCPv4 客户端（原厂）", "ti_udhcpc",
                      "原厂用 ti_udhcpc 取地址；本固件改用 ethauto 调 /sbin/udhcpc"),
    "DOCSIS_DHCPV6": ("网络与 DHCP", "DHCPv6 客户端（原厂）", "ti_dhcp6c",
                      "IPv6 取地址"),
    "DOCSIS_DHCPSERVER": ("网络与 DHCP", "DHCP 服务器（原厂）", "udhcpd",
                          "原厂给 LAN 口发地址；本固件由 ethauto 接管这同一套二进制"),
    "DOCSIS_ROUTERDHCP": ("网络与 DHCP", "路由器模式 DHCP", "ti_udhcpc",
                          "路由模式下的 WAN 侧取地址"),
    "DOCSIS_IPTABLESCONF": ("网络与 DHCP", "防火墙", "arno-iptables",
                            "原厂防火墙脚本（镜像里其实没有这个文件）"),

    # ---- 管理与监控 ----
    "DOCSIS_SNMPAGENT": ("管理与监控", "SNMP 代理", "snmp_agent_cm",
                         "运营商网管用；CLI 的 eventm 菜单能启停它"),
    "DOCSIS_EVENTMNGR": ("管理与监控", "事件管理器", "eventmgr_cm",
                         "事件/告警/syslog 上报，对应 CLI 的 eventm 菜单"),
    "DOCSIS_LED": ("管理与监控", "LED 控制", "ledd",
                   "前面板指示灯，CLI 产测里的 ledset/ledhelp 也在动它"),
    "MOTO_FACTD": ("管理与监控", "产测守护 factd", "factd",
                   "工厂测试用"),
    "MOTO_WEB": ("管理与监控", "原厂网页", "ti_webserver",
                 "原厂 Motorola 界面（/mot/web）。本固件把它关掉，让自家 /www 接管同一台 web server"),
    "DOCSIS_DMGPROV": ("管理与监控", "DMG 配置", "dmg_provisioning",
                       "设备管理配置"),
    "DOCSIS_SWDL": ("管理与监控", "软件下载", "sw_dl",
                    "远端软件下载"),
    "DOCSIS_DSMNGR$": ("管理与监控", "下行管理器", "downstream_manager",
                       "按下行信道 fork（4 个），由 docsis_mac_manager 启动，pcd 里只是模板"),
    "DOCSIS_USMNGR$": ("管理与监控", "上行管理器", "upstream_manager",
                       "按上行信道 fork（4 个），由 docsis_mac_manager 启动"),
    "DOCSIS_MPT_INT": ("管理与监控", "MPEG 调谐器中断", "mptint",
                       "MPEG 调谐器中断处理"),
    "DOCSIS_EROUTERTESTAPP": ("管理与监控", "路由器测试应用", "erouter_test",
                              "产测用"),

    # ---- 系统服务（system.pcd）----
    "SYSTEM_WATCHDOG": ("系统服务", "硬件看门狗", "watchdog_rt",
                        "喂 /dev/watchdog；不喂 → 10 秒复位"),
    "SYSTEM_LOGGER": ("系统服务", "TI 日志服务", "logger",
                      "往 /var/log/messages 写日志；刷屏就是它"),
    "SYSTEM_GIM": ("系统服务", "GIM", "gim",
                   "全局接口管理（组件注册表），CLI 里 system gimdb 能 dump"),
    "SYSTEM_GPTIMER": ("系统服务", "通用定时器", "gptimer",
                       "给各组件提供定时器；CLI 里 system timers 能看"),
}

# 本固件加的（原厂没有），单独一组，状态来自进程是否在跑
OURS = [
    ("本固件新增", "网页控制台", "ti_webserver", "本固件启动，服务 /www（原厂界面换成中文控制台）"),
    ("本固件新增", "网口自动模式", "ethauto", "侦测对端是 DHCP 服务器还是客户端，自动取/发地址"),
    ("本固件新增", "CLI 菜单采集", "climap", "逐层走进 CLI 每个菜单执行 help，导出原文"),
    ("本固件新增", "开机停扫描", "scanstop", "开机用 CLI 执行 docsis scan 0，止住 2.3 KB/s 刷屏"),
    ("本固件新增", "日志截断", "logcap", "每 60 秒检查 /var/log/messages，超限就截断"),
]

# 构建时会被改掉的状态（tools/build_device_firmware.sh 里同样有一处）：
#   MOTO_WEB: ACTIVE=YES -> NO，免得原厂网页跟我们的 /www 抢 80 端口
OVERRIDES = {"MOTO_WEB": "NO"}

# 这些进程不在 pcd 里启动，而是由 docsis_mac_manager 按信道自己 fork 的，
# ps 里能看到（downstream_manager 1 5 / upstream_manager 2 25 …），
# 所以"原厂"列不能写"关"，写"自动"。
AUTO_STARTED = {"DOCSIS_DSMNGR$", "DOCSIS_USMNGR$"}

SKIP = {"DOCSIS_HALREADY", "DOCSIS_LASTRULE", "SYSTEM_LASTRULE"}


def parse_pcd(path):
    s = path.read_text(encoding="latin-1")
    out = []
    for b in re.split(r"^RULE = ", s, flags=re.M)[1:]:
        name = b.split("\n")[0].strip()
        m = re.search(r"ACTIVE = (\w+)", b)
        cmd = re.search(r"COMMAND = (.*)", b)
        out.append((name, (m.group(1) if m else "NO").strip(),
                    cmd.group(1).strip() if cmd else ""))
    return out


def main():
    rows = []
    for fname in ("docsis.pcd", "system.pcd"):
        f = PCD_DIR / fname
        if not f.exists():
            raise SystemExit(f"找不到 {f}（先解包原厂 rootfs）")
        for name, active, cmd in parse_pcd(f):
            active = OVERRIDES.get(name, active)
            if name in SKIP:
                continue
            meta = META.get(name)
            if not meta:
                rows.append(("未分类", name, active == "YES", "", cmd))
                continue
            group, zh, proc, desc = meta
            cfg = 2 if name in AUTO_STARTED else (1 if active == "YES" else 0)
            rows.append((group, zh, cfg, proc, desc))
    for group, zh, proc, desc in OURS:
        rows.append((group, zh, True, proc, desc))

    lines = ["# group|name|cfg|proc|desc"]
    for group, zh, on, proc, desc in rows:
        desc = desc.replace("|", "/").replace("\n", " ")
        lines.append("%s|%s|%d|%s|%s" % (group, zh, on, proc, desc))
    data = "\n".join(lines) + "\n"
    OUT.write_text(data, encoding="utf-8")
    on = sum(1 for r in rows if r[2] == 1)
    print(f"{len(rows)} 项：原厂开启 {on} 项、关闭 {len(rows) - on} 项 → {OUT.relative_to(ROOT)} "
          f"({len(data.encode())} 字节)")


if __name__ == "__main__":
    main()
