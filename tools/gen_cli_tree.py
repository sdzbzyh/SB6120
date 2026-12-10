#!/usr/bin/env python3
"""Turn an evidence/cli-menu-map-*.txt capture into the JS tree used by
device/www/index.html ("CLI 菜单" tab).

Usage:  python3 tools/gen_cli_tree.py [capture] [--check]

The capture is produced on the device by /etc/init.d/climap and downloaded from
the web console.  Everything in this file is data: menu titles in Chinese and a
translation table for the commands we have translated so far.  Anything not in
the tables is rendered with its original English description and marked "*",
so partial translation never hides a command.
"""
import json
import re
import sys
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
CAPTURE = ROOT / "evidence" / "cli-menu-map-1.0.6.15-r19.txt"
INDEX = ROOT / "device" / "www" / "index.html"

# ----------------------------------------------------------------- 菜单标题 ---
MENU_ZH = {
    "mainMenu": "主菜单",
    "system": "系统",
    "system startup": "启动项",
    "system nvram": "NVRAM 数据库",
    "system environment": "环境变量",
    "system pp": "包处理器",
    "system sme": "状态机引擎",
    "docsis": "DOCSIS",
    "docsis Show": "显示",
    "docsis Motorola": "摩托罗拉专有",
    "docsis Motorola mProduction": "摩托罗拉·产测",
    "docsis Motorola mGeneral": "摩托罗拉·通用",
    "docsis Motorola mDebug": "摩托罗拉·调试",
    "docsis Production": "产测",
    "docsis Production Test": "产测·测试项",
    "docsis Production Test Tuner": "产测·调谐器",
    "docsis Certification": "认证（证书/BPI）",
    "docsis General": "通用（调谐/重初始化）",
    "docsis Atp": "ATP 测试",
    "docsis Fw": "固件/升级",
    "docsis Qos": "QoS",
    "docsis Qos database": "QoS·数据库",
    "docsis Qos debug": "QoS·调试",
    "docsis Qos dsxtest": "QoS·DSx 测试",
    "docsis Qos atp": "QoS·ATP",
    "docsis Debug": "调试",
    "docsis Dsid": "DSID / 桥接",
    "docsis Pp": "包处理器",
    "docsis Psm": "省电模式",
    "logger": "日志",
    "eventm": "事件管理",
}

# 每层都有的通用条目
COMMON_ZH = {
    "help": "显示本层命令",
    "shortcuts": "按键快捷方式",
    "exit": "返回上一层",
    "top": "回到主菜单",
    "shell": "打开 shell（CLI 留在后台）",
    "quit": "退出 CLI",
    "reboot": "重启设备",
}

# ------------------------------------------------------- 已翻译的命令（分批）---
# key = (菜单路径, 命令名)  -> 中文标签
CMD_ZH = {
    ("mainMenu", "system"): "进入系统菜单",
    ("mainMenu", "docsis"): "进入 DOCSIS 菜单",
    ("mainMenu", "logger"): "进入日志菜单",
    ("mainMenu", "eventm"): "进入事件管理菜单",
    ("mainMenu", "version"): "显示系统版本",
    ("", "version"): "显示系统版本",

    ("system", "startup"): "进入启动项菜单",
    ("system", "nvram"): "进入 NVRAM 菜单",
    ("system", "environment"): "进入环境变量菜单",
    ("system", "pp"): "进入包处理器菜单",
    ("system", "sme"): "进入状态机引擎菜单",
    ("system", "network"): "网络信息（接口/IP/路由）",
    ("system", "memory"): "内存信息",
    ("system", "timers"): "定时器请求列表",
    ("system", "gimdb"): "GIM 数据库",
    ("system", "netrxReduce"): "降低 net-rx 任务优先级",
    ("system", "netrxRestore"): "恢复 net-rx 任务优先级",
    ("system", "ipPrint"): "打印系统用的 IP 地址",

    ("system startup", "enable"): "启用自动启动（执行启动脚本）",
    ("system startup", "disable"): "关闭自动启动（进命令行）",
    ("system startup", "filename"): "设置启动脚本文件名",
    ("system startup", "default"): "恢复默认启动脚本并启用",
    ("system startup", "show"): "查看当前设置",

    ("system nvram", "show"): "列出某组件的某模块数据库 [组件 模块]",
    ("system nvram", "remove"): "删除某组件的某模块数据库 [组件 模块]",

    ("system environment", "printenv"): "打印环境变量",
    ("system environment", "setenv"): "设置环境变量 [变量 值]",
    ("system environment", "hexgetenv"): "以十六进制读取环境变量 [变量]",

    ("docsis", "version"): "DOCSIS 版本",
    ("docsis", "phystatus"): "各信道 PHY 状态 <0 1 2 3>",
    ("docsis", "tuner"): "调谐器设频 <主-1/从-0> <频率 MHz>",
    ("docsis", "statustuner"): "调谐器配置/状态",
    ("docsis", "scan"): "下行扫描开关 <0 停 / 1 开>",
    ("docsis", "cerreset"): "复位 CER 计数 <信道 0-3>",
    ("docsis", "cmstatus"): "CM 状态",
    ("docsis", "listDocsisModules"): "模块列表（含启用/禁用状态）",
    ("docsis", "configDocsisModule"): "启用/禁用模块 <模块号> <1/0>",
    ("docsis", "testDsLoss"): "模拟下行信号丢失 <上行口> <秒> <恢复方式>",
    ("docsis", "Show"): "进入显示菜单",
    ("docsis", "Motorola"): "进入摩托罗拉专有菜单",
    ("docsis", "Production"): "进入产测菜单",
    ("docsis", "Certification"): "进入认证菜单",
    ("docsis", "General"): "进入通用菜单",
    ("docsis", "Atp"): "进入 ATP 菜单",
    ("docsis", "Fw"): "进入固件/升级菜单",
    ("docsis", "Qos"): "进入 QoS 菜单",
    ("docsis", "Debug"): "进入调试菜单",
    ("docsis", "Dsid"): "进入 DSID 菜单",
    ("docsis", "Pp"): "进入包处理器菜单",
    ("docsis", "Psm"): "进入省电模式菜单",

    ("docsis Show", "cpe"): "已学习到的 CPE 列表",
    ("docsis Show", "timeoverversion"): "镜像编译日期时间",
    ("docsis Show", "cmstatusmasks"): "CM-STATUS 掩码",

    ("docsis Motorola", "mProduction"): "进入摩托罗拉产测菜单",
    ("docsis Motorola", "mGeneral"): "进入摩托罗拉通用菜单",
    ("docsis Motorola", "mDebug"): "进入摩托罗拉调试菜单",
    ("docsis Motorola", "mCmDsSpeed"): "下行测速 <用户名> <密码> <端口> <服务器> <文件名>",

    ("docsis Motorola mProduction", "docsisPlatformFeature"): "查看/设置 DOCSIS 平台特性",
    ("docsis Motorola mProduction", "basePlatformType"): "查看/设置基础平台类型",
    ("docsis Motorola mProduction", "prodmibGet"): "读取产测 MIB 值",
    ("docsis Motorola mProduction", "prodmibSet"): "设置产测 MIB 值",
    ("docsis Motorola mProduction", "htmlReadOnly"): "网页只读开关",
    ("docsis Motorola mProduction", "extendedUpstreamHw"): "硬件是否支持 85 MHz 扩展上行",
    ("docsis Motorola mProduction", "usbCapableHw"): "硬件是否带 USB",
    ("docsis Motorola mProduction", "disableSWUP"): "查看/设置禁用 SWUP",

    ("docsis Motorola mGeneral", "dhcpServerEnable"): "DHCP 服务器开关",
    ("docsis Motorola mDebug", "rEnetPhy"): "读以太网 PHY 寄存器 <寄存器>",
    ("docsis Motorola mDebug", "wEnetPhy"): "写以太网 PHY 寄存器 <寄存器> <值>",

    ("docsis Certification", "status"): "认证状态（BPI 开/关）",
    ("docsis Certification", "accesstime"): "接入起始时间",
    ("docsis Certification", "resetaccesstime"): "复位接入起始时间",
    ("docsis Certification", "cmcert"): "CM 证书字段",
    ("docsis Certification", "mfgcert"): "厂商标书字段",
    ("docsis Certification", "rootpublickey"): "根公钥",

    ("docsis General", "ucd"): "UCD 信息 <序号 1-4>",
    ("docsis General", "ipcable"): "打印 Cable 侧 IP",
    ("docsis General", "goto"): "设频并指定上行信道 <频率> <信道>",
    ("docsis General", "tune"): "调谐到指定频率 <频率>",
    ("docsis General", "next"): "用下一个频点重新初始化 MAC",
    ("docsis General", "rem"): "保持 <毫秒> 后用当前频点重新初始化",
    ("docsis General", "macaddr"): "Cable MAC 地址",
    ("docsis General", "hwcounters"): "硬件计数器",

    ("docsis Atp", "addcpe"): "添加 CPE MAC <MAC>",
    ("docsis Atp", "snmp"): "创建内部 SNMPv3 用户",
    ("docsis Atp", "triggercmstatus"): "触发 CM-STATUS 上报 <事件 1-10> <开关> <信道>",
    ("docsis Atp", "suspendcmstatus"): "暂停/恢复 CM-STATUS <1 暂停 0 恢复>",
    ("docsis Atp", "printcmstatusevents"): "打印 CM-STATUS 事件",
    ("docsis Atp", "overdsidholdoffovr"): "覆盖 CM-STATUS DSID",
    ("docsis Atp", "deldsidholdoff"): "删除 CM-STATUS DSID",

    ("docsis Dsid", "mdfMode"): "MDF 模式",
    ("docsis Dsid", "dsidCounters"): "DSID 计数器",
    ("docsis Dsid", "confCode"): "DSID 确认码",
    ("docsis Dsid", "reseqDsids"): "重排序 DSID",
    ("docsis Dsid", "mcastDsids"): "组播 DSID",
    ("docsis Dsid", "allDsids"): "全部 DSID",
    ("docsis Dsid", "printDsidDb"): "DSID 数据库信息",
    ("docsis Dsid", "dbridgeMdfDb"): "DOCSIS 桥 MDF 数据库",
    ("docsis Dsid", "dbridgeAlt"): "DOCSIS 桥地址学习表",
    ("docsis Dsid", "dbridgeListCpe"): "DOCSIS 桥 CPE MAC 列表",
    ("docsis Dsid", "dbridgeCounters"): "DOCSIS 桥计数器",

    ("docsis Psm", "downstream"): "下行省电开关 <1/0> <2-8>",
    ("docsis Psm", "upstream"): "上行省电开关 <1/0> <2-4>",
    ("docsis Psm", "pompt"): "PoMPT 开关 <1/0>（DS Primary over MPEG-Tuner）",
    ("docsis Psm", "pp"): "包处理器省电开关 <1/0>",
    ("docsis Psm", "psm"): "PSM 总开关 <1/0>",
}

# 描述里没写 <参数> 但其实需要参数的命令（真机上验证过 scan 需要数字）
PARAM_HINT = {
    "scan": "0=停止 1=开启",
}

CMD_RE = re.compile(r"^ ([A-Za-z][A-Za-z0-9_]*)\s+-\s+(.*)$")


def parse(path):
    """-> {menu_path: [(cmd, desc), ...]} in capture order."""
    text = path.read_text(encoding="utf-8", errors="replace")
    parts = re.split(r"===== PATH: \[(.*?)\] =====\n", text)
    out = {}
    for i in range(1, len(parts) - 1, 2):
        p = parts[i]
        p = "" if p == "mainMenu" else p
        cmds = []
        for line in parts[i + 1].splitlines():
            m = CMD_RE.match(line)
            if m:
                cmds.append((m.group(1), m.group(2).strip()))
        out[p] = cmds
    return out


def build(menus):
    known_paths = set(menus)
    nodes = {}
    for p in menus:
        nodes[p] = {"path": p, "zh": MENU_ZH.get(p, p or "主菜单"),
                    "cmds": [], "children": []}
    for p, cmds in menus.items():
        for name, desc in cmds:
            child = (p + " " + name).strip()
            if child in known_paths:
                nodes[p]["children"].append(child)
                continue
            zh = COMMON_ZH.get(name) or CMD_ZH.get((p, name))
            param = PARAM_HINT.get(name, "")
            if not param:
                m = re.search(r"<([^>]*)>", desc)
                if m:
                    param = m.group(1).strip()
            nodes[p]["cmds"].append({
                "n": name,
                "d": desc,
                "z": zh or "",
                "p": param,
            })
    return [nodes[p] for p in menus]


def emit(tree):
    """拆成 meta + 若干 <=6KB 的块，写到 device/www/climenu-*.htm"""
    www = ROOT / "device" / "www"
    for old in www.glob("climenu-*.htm"):
        old.unlink()

    idx = {m["path"]: i for i, m in enumerate(tree)}
    meta = ["# chunks menus"]
    for i, m in enumerate(tree):
        # 父菜单 = 路径前缀里最长的那个
        parent = -1
        if m["path"]:
            cands = [q for q in idx
                     if q != m["path"] and (q == "" or m["path"].startswith(q + " "))]
            if cands:
                parent = idx[max(cands, key=len)]
        meta.append("\t".join([str(i), str(parent), m["zh"], m["path"]]))

    chunks, cur, cur_len = [], [], 0
    for i, m in enumerate(tree):
        lines = []
        for c in m["cmds"]:
            if c["z"]:
                lines.append("\t".join([str(i), c["n"], c["z"], "", c["p"]]))
            else:
                lines.append("\t".join([str(i), c["n"], "", c["d"].replace("\t", " "), c["p"]]))
        blob = "\n".join(lines) + ("\n" if lines else "")
        if cur and cur_len + len(blob.encode()) > 5500:
            chunks.append(cur); cur, cur_len = [], 0
        cur.append(blob); cur_len += len(blob.encode())
    if cur:
        chunks.append(cur)

    meta[0] = "# %d %d" % (len(chunks), len(tree))
    (www / "climenu-meta.htm").write_text("\n".join(meta) + "\n", encoding="utf-8")
    sizes = []
    for k, ch in enumerate(chunks):
        data = "".join(ch)
        (www / ("climenu-d%d.htm" % k)).write_text(data, encoding="utf-8")
        sizes.append(len(data.encode()))
    return len(chunks), sizes


# --------------------------------------------------- 第二批（r22，剩余全部）---
CMD_ZH.update({
    # ---- system pp ----
    ("system pp", "version"): "包处理器固件版本",
    ("system pp", "enable"): "启用包处理器",
    ("system pp", "disable"): "关闭包处理器",
    ("system pp", "deinit"): "反初始化全部包处理器组件",
    ("system pp", "setTimeout"): "设置会话超时 <秒>",
    ("system pp", "resetTimeout"): "恢复默认会话超时 30 秒",
    ("system pp", "resetStats"): "清零 HIL 分析统计",
    ("system pp", "dbg"): "打开调试",
    ("system pp", "nodbg"): "关闭调试",
    ("system pp", "global"): "全局统计",
    ("system pp", "stats"): "HIL 分析报告",
    ("system pp", "pids"): "打印等值 PID",
    ("system pp", "vpids"): "按 vpid 计数",
    ("system pp", "session"): "会话列表",
    ("system pp", "devs"): "按网络设备计数",
    ("system pp", "brief"): "全局/vpid/会话摘要",
    ("system pp", "psm"): "C/Q/M-PDSP 进入省电",
    ("system pp", "nopsm"): "C/Q/M-PDSP 退出省电",
    ("system pp", "qos"): "启用 QoS 处理（仅调试用）",
    ("system pp", "noqos"): "关闭 QoS 处理（仅调试用）",
    ("system pp", "setThreshold"): "设置 TDOX 取消的 RTT 门限",
    ("system pp", "thresholdDisable"): "关闭动态 TDOX 取消",
    # ---- system sme ----
    ("system sme", "list"): "列出所有顶层状态机",
    ("system sme", "lshort"): "列出所有状态机（可带过滤）",
    ("system sme", "llong"): "列出所有状态机及状态路径（可带过滤）",
    ("system sme", "SetModule"): "设置日志模块 <状态机名> <模块号> [组件号]",
    ("system sme", "SetSeverity"): "设置日志等级 <状态机名> <等级号>",
    # ---- docsis Production ----
    ("docsis Production", "dir"): "列出可用的 Modem 软件版本",
    ("docsis Production", "dl"): "下载 <区号> <服务器IP> <网口> <文件名> <是否加密>",
    ("docsis Production", "erase"): "擦除扇区 <区号>",
    ("docsis Production", "prodset"): "设置产测参数",
    ("docsis Production", "prodshow"): "显示产测参数",
    ("docsis Production", "setdef"): "把扇区 1/2 设为默认 Modem 软件 <扇区>",
    ("docsis Production", "rev1set"): "设置 Rev1 默认调制方式 <1 STDMA 0 ATDMA>",
    ("docsis Production", "rev1get"): "查看 Rev1 默认调制方式",
    ("docsis Production", "boardConfigs"): "可用板型配置",
    ("docsis Production", "currentBoardConfig"): "当前板型配置",
    ("docsis Production", "Calibration"): "进入校准菜单",
    ("docsis Production", "Test"): "进入测试菜单",
    ("docsis Production", "Prodcertification"): "进入产测认证菜单",
    # ---- docsis Production Test ----
    ("docsis Production Test", "phytest"): "运行 PHY 测试 <测试编号>",
    ("docsis Production Test", "txpower"): "设置 4 个上行口发射功率 <4 个 dB 值>",
    ("docsis Production Test", "adcdump"): "ADC 采样抓取 <ADC 号> <窄带模式> <长度>",
    ("docsis Production Test", "dump"): "转储 PHY 寄存器 <区域 0-3>",
    ("docsis Production Test", "read"): "读 PHY 寄存器 <寄存器>",
    ("docsis Production Test", "stattuner"): "调谐器配置/状态",
    ("docsis Production Test", "usstatus"): "上行配置数据",
    ("docsis Production Test", "write"): "写 PHY 寄存器 <数据> <寄存器>",
    ("docsis Production Test", "phystatus"): "各信道 PHY 状态 <0 1 2 3>",
    ("docsis Production Test", "berstatus"): "误码率统计 <信道> <秒>",
    ("docsis Production Test", "periodicCer"): "每秒打印 CER 计数 <信道> <秒>",
    ("docsis Production Test", "allphystatus"): "所有在用下行信道的 PHY 状态",
    ("docsis Production Test", "testmode"): "进入测试模式",
    ("docsis Production Test", "tuner"): "调谐器设频 <主-1/从-0> <频率>",
    ("docsis Production Test", "wbtuner"): "主 PUMA 宽带调谐器设频 <4 个频点>",
    ("docsis Production Test", "babywbtuner"): "副 PUMA 宽带调谐器设频 <4 个频点>",
    ("docsis Production Test", "secondarywbtuner"): "第二 PUMA 宽带调谐器设频 <4 个频点>",
    ("docsis Production Test", "nbtuner"): "窄带调谐器设频 <下行序号> <频率>",
    ("docsis Production Test", "clearfreq"): "清除调谐器频率 <下行序号>",
    ("docsis Production Test", "freq"): "设置上行频率 <上行序号> <MHz>",
    ("docsis Production Test", "sdattn"): "设置上行数字增益 <上行序号> <dB>",
    ("docsis Production Test", "gdattn"): "读取上行数字增益 <上行序号>",
    ("docsis Production Test", "gain"): "设置 PGA 增益码 <值>",
    ("docsis Production Test", "greppow"): "读取当前上行口实测功率 <上行序号>",
    ("docsis Production Test", "activecodes"): "活动码数 <上行序号> <64-128>",
    ("docsis Production Test", "pgaon"): "放大器常开 <0 正常 1 常开>",
    ("docsis Production Test", "bcounter"): "设置突发间隔",
    ("docsis Production Test", "blength"): "设置突发长度 <上行序号> <值>",
    ("docsis Production Test", "bmode"): "选择上行方式 <上行序号> <0 ATDMA 1 SCDMA>",
    ("docsis Production Test", "bPRBS"): "数据模式 <上行序号> <1 PRBS 0 正常>",
    ("docsis Production Test", "bseedprbsload"): "给各 PRBS 发送器装载不同种子",
    ("docsis Production Test", "upstream"): "上行数据模式 <上行序号> <1 PRBS 0 关>",
    ("docsis Production Test", "bprlen"): "设置 PRBS 前导 <上行序号> <长度 0 关 2-1536>",
    ("docsis Production Test", "bprtype"): "设置前导类型 <上行序号> <0/1/2>",
    ("docsis Production Test", "bsinus"): "正弦测试 <上行序号> <1 开 0 关>",
    ("docsis Production Test", "codesperms"): "码/符号数 <上行序号> <2-32>",
    ("docsis Production Test", "cont"): "上行连续发送 <上行序号> <0 正常 1 连续>",
    ("docsis Production Test", "txtestsig"): "测试信号开关 <0 关 1 开>",
    ("docsis Production Test", "initphy"): "初始化 PHY",
    ("docsis Production Test", "ledhelp"): "LED 命令帮助",
    ("docsis Production Test", "ledset"): "设置 LED <LED 号> <起始> <1 亮 0 灭>",
    ("docsis Production Test", "modulation"): "设置上行调制 <上行序号> <1 QPSK … 7 QAM256>",
    ("docsis Production Test", "sethightr"): "设置大功率门限",
    ("docsis Production Test", "setthrenable"): "PGA 特殊/普通模式 <1/0>",
    ("docsis Production Test", "spreader"): "扩频模式 <上行序号> <1 开 0 关>",
    ("docsis Production Test", "symb"): "设置上行符号率 <上行序号> <1 2 4 8 16 32>",
    ("docsis Production Test", "tcm"): "TCM 模式 <上行序号> <1 开 0 关>",
    ("docsis Production Test", "ucd"): "UCD 信息 <序号>",
    ("docsis Production Test", "mml"): "写物理地址 <数据> <地址>",
    ("docsis Production Test", "dml"): "读物理地址 <地址> <长度>",
    ("docsis Production Test", "cerreset"): "复位 CER 计数 <信道 0-3>",
    ("docsis Production Test", "macread"): "读 MAC 寄存器 <偏移>",
    ("docsis Production Test", "macwrite"): "写 MAC 寄存器 <值> <偏移>",
    ("docsis Production Test", "temptuner"): "读调谐器温度 <0 宽带 1 窄带> <序号>",
    ("docsis Production Test", "oobtxon"): "设置 OOB 上行（口 4）<符号率> <频率> <功率>",
    ("docsis Production Test", "oobrxon"): "设置 OOB 下行（口 4）<符号率> <频率> <频谱反转>",
    ("docsis Production Test", "dsstatus"): "下行信道状态",
    ("docsis Production Test", "calibtuner"): "标记调谐器需校准 <0 否 1 是>",
    ("docsis Production Test", "phylock"): "PHY 直接锁频（不动调谐器）<口 1-4> <频率>",
    ("docsis Production Test", "Tuner"): "进入调谐器菜单",
    # ---- docsis Production Test Tuner ----
    ("docsis Production Test Tuner", "phystatus"): "各下行信道 PHY 状态 <0-7>",
    ("docsis Production Test Tuner", "read"): "读 PHY 寄存器 <寄存器>",
    ("docsis Production Test Tuner", "write"): "写 PHY 寄存器 <数据> <寄存器>",
    ("docsis Production Test Tuner", "berstatus"): "误码率统计 <下行序号> <秒>",
    ("docsis Production Test Tuner", "periodicCer"): "每秒打印 CER 计数 <下行序号> <秒>",
    ("docsis Production Test Tuner", "cerreset"): "复位 CER 计数 <下行序号>",
    ("docsis Production Test Tuner", "trr"): "读调谐器寄存器 <调谐器号> <寄存器地址>",
    ("docsis Production Test Tuner", "trw"): "写调谐器寄存器 <调谐器号> <寄存器> <值>",
    ("docsis Production Test Tuner", "iictrr"): "经 IIC 读调谐器寄存器 <IIC 地址> <寄存器>",
    ("docsis Production Test Tuner", "iictrw"): "经 IIC 写调谐器寄存器 <IIC 地址> <寄存器> <值>",
    ("docsis Production Test Tuner", "dsstatus"): "所有下行信道状态",
    ("docsis Production Test Tuner", "gettunerparam"): "读调谐器参数 <调谐器号> <参数号>",
    ("docsis Production Test Tuner", "settunerparam"): "写调谐器参数 <调谐器号> <参数号>",
    ("docsis Production Test Tuner", "phylock"): "PHY 口直接设中频 <下行序号> <中频 MHz>",
    ("docsis Production Test Tuner", "setprimary"): "设置主下行 <下行序号 0-7>",
    ("docsis Production Test Tuner", "TunerSet"): "调谐器设频带宽 <调谐器号> <频率> <带宽>",
    ("docsis Production Test Tuner", "ChannelSet"): "信道设频 <下行序号> <频率> <调谐器号>",
    ("docsis Production Test Tuner", "reInitTuner"): "复位调谐器并重下固件、重新初始化",
    ("docsis Production Test Tuner", "resetTuner"): "复位调谐器并下载固件",
    ("docsis Production Test Tuner", "HandOver261"): "进入 MxL261 省电交接模式",
    ("docsis Production Test Tuner", "RecoverHandOver261"): "退出 MxL261 省电交接模式",
    ("docsis Production Test Tuner", "Debug261DemodLock"): "MxL261 解调锁定调试 <下行 5-8> <频率> <调谐器 1-2>",
    ("docsis Production Test Tuner", "mptSetQam"): "设置 MPEG 调谐器 QAM <下行 5-8> <0=256 1=64>",
    ("docsis Production Test Tuner", "mptSetAnnex"): "设置 MPEG 调谐器制式 <下行 5-8> <0 AnnexB 1 AnnexA>",
    ("docsis Production Test Tuner", "mptSetSpectInv"): "设置频谱反转 <下行 5-8> <0 正常 1 反转>",
    ("docsis Production Test Tuner", "mptOverwriteDef"): "覆盖 MPEG 调谐器默认值 <调谐器号> <下行 1-8>",
    ("docsis Production Test Tuner", "mptSetNbChan"): "设 MPEG 窄带信道 <下行 5-8> <频率> <带宽 6/8> <调谐器>",
    ("docsis Production Test Tuner", "mptSetIFNbChan"): "设 MPEG 中频窄带信道 <下行 1-4> <频率> <带宽> <调谐器>",
    ("docsis Production Test Tuner", "disableTuner"): "关闭调谐器及其映射的窄带信道 <调谐器号>",
    ("docsis Production Test Tuner", "setIfLevel"): "设置中频输出电平 <下行 1-4> <dBmV>",
    ("docsis Production Test Tuner", "printDsCalInfo"): "打印下行校准信息",
    ("docsis Production Test Tuner", "printTunerStatus"): "打印调谐器状态",
    ("docsis Production Test Tuner", "lock8ds"): "一次锁定 8 个下行频点 <8 个频率>",
    ("docsis Production Test Tuner", "disableNbChannel"): "关闭窄带信道 <下行 1-8>",
    ("docsis Production Test Tuner", "printTunerPSMInfo"): "打印调谐器省电信息（含解调器）",
    ("docsis Production Test Tuner", "setDemodPSM"): "设置解调器省电 <下行 5-8> <0/1>",
    # ---- docsis Fw ----
    ("docsis Fw", "version"): "MAC 固件版本",
    ("docsis Fw", "mapperStats"): "Mapper 统计",
    ("docsis Fw", "isrStats"): "中断统计",
    ("docsis Fw", "mbxStats"): "邮箱统计",
    ("docsis Fw", "errStats"): "错误统计",
    ("docsis Fw", "sfStats"): "服务流统计 <SF 号 0-31>",
    ("docsis Fw", "guardTimeStats"): "保护时间统计",
    ("docsis Fw", "rtosStats"): "RTOS 统计",
    ("docsis Fw", "clusterSidTable"): "SID 簇表",
    ("docsis Fw", "iucEnList"): "各信道启用的 IUC",
    ("docsis Fw", "backoffCounters"): "退避计数器",
    ("docsis Fw", "cppiStats"): "CPPI 统计",
    ("docsis Fw", "printAll"): "打印全部统计",
    ("docsis Fw", "gQosDbFwPrivateArray"): "QoS 私有数组 <SF 号 0-31>",
    ("docsis Fw", "gQosDbHostConfigArray"): "QoS 主机配置数组 <SF 号 0-31>",
    ("docsis Fw", "gQosDbClusterArray"): "QoS 簇数组 <簇号 0-38>",
    ("docsis Fw", "gQosDbPhsInfo"): "QoS PHS 信息",
    ("docsis Fw", "gUsChannelPrivateInfo"): "上行信道私有信息 <信道 0-3>",
    ("docsis Fw", "gUsChannelConfigInfo"): "上行信道配置信息 <信道 0-3>",
    ("docsis Fw", "gUpstreamBpiInfo"): "上行 BPI 信息",
    ("docsis Fw", "gUgsMaxQueueDepth"): "设置 UGS 最大队列深度 <2-255>",
    ("docsis Fw", "dsCounters"): "下行 MIB 计数器",
    ("docsis Fw", "dsPdsp1Configuration"): "下行 PDSP1 配置",
    ("docsis Fw", "dsPdsp2Configuration"): "下行 PDSP2 配置",
    ("docsis Fw", "dsBpi"): "下行 BPI 配置",
    ("docsis Fw", "dsPhs"): "下行 PHS 配置",
    ("docsis Fw", "dsUnicast"): "下行单播 CAM",
    ("docsis Fw", "tdoxStats"): "TDOX 计数器",
    ("docsis Fw", "setOOROverrideEnable"): "越界覆盖开关 <1 开 0 关>",
    ("docsis Fw", "setOOROverridePackets"): "设置越界覆盖包数门限",
    ("docsis Fw", "setOOROverrideTimeout"): "设置越界覆盖保护时间门限 <秒>",
    # ---- docsis Qos ----
    ("docsis Qos", "database"): "进入 QoS 数据库菜单",
    ("docsis Qos", "debug"): "进入 QoS 调试菜单",
    ("docsis Qos", "dsxtest"): "进入 DSx 测试菜单",
    ("docsis Qos", "atp"): "进入 QoS ATP 菜单",
    ("docsis Qos database", "sid_cluster"): "本机已分配的 SID 簇",
    ("docsis Qos database", "sf"): "所有服务流参数",
    ("docsis Qos database", "classifiers"): "所有上下行分类器参数",
    ("docsis Qos database", "phs"): "所有 PHS 参数",
    ("docsis Qos database", "dsxstatistics"): "动态业务事务统计",
    ("docsis Qos database", "servstatistics"): "指定服务流统计 <SFID>",
    ("docsis Qos database", "cos"): "DOCSIS 1.0 CoS 参数",
    ("docsis Qos debug", "printsf"): "短格式 SF 内部信息 <SF 索引>",
    ("docsis Qos debug", "printcl"): "分类器内部信息 <分类器索引>",
    ("docsis Qos debug", "printfullsf"): "完整 SF 内部信息 <SF 索引>",
    ("docsis Qos debug", "printactsf"): "完整活动上行 SF 信息",
    ("docsis Qos debug", "printactphs"): "完整活动 PHS 信息",
    ("docsis Qos debug", "printta"): "DSX 事务数据库信息",
    ("docsis Qos debug", "printmsg"): "DSX 请求/响应/确认缓冲 <TA 索引>",
    ("docsis Qos debug", "printusprimarysf"): "上行主服务流",
    ("docsis Qos debug", "senddsxevent"): "发送 DSX 事务事件 <TA 索引> <事件号>",
    ("docsis Qos debug", "sendeventlog"): "发送事件日志 <0 DSA 1 DSC 2 DSD> <1 请求 2 响应> <确认码>",
    ("docsis Qos dsxtest", "test1"): "DSX 接口发 DSA 请求",
    ("docsis Qos dsxtest", "test2"): "DSX 接口发 DSC 请求",
    ("docsis Qos dsxtest", "test3"): "DSX 接口发 DSD 请求",
    ("docsis Qos dsxtest", "test4"): "DQOS 接口发 DSA 请求",
    ("docsis Qos dsxtest", "test5"): "DQOS 接口发 DSC 请求",
    ("docsis Qos dsxtest", "test6"): "DQOS 接口发 DSA 请求（4 个 SF）",
    ("docsis Qos dsxtest", "testdsd"): "对指定 SF 发 DSD 请求 <SF 句柄>",
    ("docsis Qos dsxtest", "testsfping"): "建指定调度类型的 SF 并加 ICMP 分类器 <6 UGS 2 BE>",
    ("docsis Qos dsxtest", "substsfid"): "替换 SFID <旧> <新>",
    ("docsis Qos dsxtest", "getsfinfo"): "取服务流信息 <SF 句柄>",
    ("docsis Qos dsxtest", "getclassinfo"): "取分类器信息 <分类器句柄>",
    ("docsis Qos dsxtest", "getphsinfo"): "取 PHS 信息 <分类器句柄> <PHS 句柄>",
    ("docsis Qos atp", "dsa100a"): "DSA（1-2 个 SF）<100/200> <上行口> <下行口>",
    ("docsis Qos atp", "dsc200a"): "DSC（1-2 个 SF）<上行 SFID> <100/200> <下行 SFID> <分类器> <下行口>",
    ("docsis Qos atp", "dsa100_abc"): "DSA（1 个上行 SF）<100/200> <口 A> <口 B> <口 C>",
    ("docsis Qos atp", "dsa300a"): "DSA（1 个 UGS SF + 2 分类器 + 1 PHS）<目的 IP> <上行口>",
    ("docsis Qos atp", "dsc300a"): "DSC 激活 usf-300a 的 PHS <SFID> <分类器> <PHS>",
    ("docsis Qos atp", "dsa300b"): "DSA（1 个 BE SF + 1 分类器）<目的 IP> <上行口>",
    ("docsis Qos atp", "dsa_scn_4"): "场景 4：建上下行 SF <上行口 A B C> <下行口 D>",
    ("docsis Qos atp", "dsc_scn_4"): "场景 4：改上下行 SF <上下行 SFID> <口 B C D>",
    # ---- docsis Debug ----
    ("docsis Debug", "cerreset"): "复位 CER 计数 <信道 0-3>",
    ("docsis Debug", "equadump"): "转储均衡器系数（应用态执行可能异常）",
    ("docsis Debug", "equthresh"): "读均衡器门限",
    ("docsis Debug", "macread"): "读 MAC 寄存器 <偏移>",
    ("docsis Debug", "macwrite"): "写 MAC 寄存器 <值> <偏移>",
    ("docsis Debug", "setequthresh"): "设置均衡器门限 <值>",
    ("docsis Debug", "temptuner"): "读调谐器温度 <0 宽带 1 窄带> <序号>",
    ("docsis Debug", "adcdump"): "ADC 采样 <0 屏显 1 存文件> <ADC 号> <长度>",
    ("docsis Debug", "dump"): "转储 PHY 寄存器",
    ("docsis Debug", "read"): "读 PHY 寄存器 <寄存器>",
    ("docsis Debug", "tunerstatus"): "调谐器配置/状态",
    ("docsis Debug", "usstatus"): "上行配置数据",
    ("docsis Debug", "dsstatus"): "下行信道状态",
    ("docsis Debug", "write"): "写 PHY 寄存器 <数据> <寄存器>",
    ("docsis Debug", "mml"): "写物理地址 <数据> <地址>",
    ("docsis Debug", "dml"): "读物理地址 <地址> <长度>",
    ("docsis Debug", "phystatus"): "各信道 PHY 状态 <0 1 2 3>",
    ("docsis Debug", "berstatus"): "误码率统计 <信道> <秒>",
    ("docsis Debug", "isrmask"): "中断屏蔽 <位图> <中断组> <1 屏蔽 0 放开>",
    ("docsis Debug", "clearNvramDsUsFreqDb"): "清除 NVRAM 里上下行频点库",
    ("docsis Debug", "clearNvramUsFreqDb"): "清除 NVRAM 里上行频点库",
    ("docsis Debug", "printNvramDsUsFreqDb"): "打印 NVRAM 频点库",
    ("docsis Debug", "initDsUsFreqDb"): "初始化上下行频点库",
    ("docsis Debug", "allphystatus"): "所有在用下行信道 PHY 状态",
    ("docsis Debug", "ucdCollectStatus"): "UCD 收集状态",
    ("docsis Debug", "SetDebugOption"): "设置调试选项 <选项> <1/0>",
    ("docsis Debug", "SetAllDebugOptions"): "设置全部调试选项 <值>",
    ("docsis Debug", "showDebugOptions"): "显示调试选项",
    ("docsis Debug", "ForceT4Multiplier"): "强制 T4 倍数 <UCID> <1-10>",
    ("docsis Debug", "ForceRngRspAbort"): "中止 RNG-RSP <UCID> <1/0>",
    ("docsis Debug", "ForceRngRspFreq"): "忽略超时内的 RNG-RSP <UCID> <超时>",
    ("docsis Debug", "ForceRngRspDRW"): "RNG-RSP 的 DRW TLV <忽略/覆盖/关/打印> <值>",
    ("docsis Debug", "ForceRngRspPowerOffset"): "下个 RNG-RSP 用指定功率偏移 <UCID> <值>",
    ("docsis Debug", "RebootSimulate"): "模拟内部复位请求 [是否批准] [延时]",
    ("docsis Debug", "SetMimo"): "MIMO 设置 <-1 关 0 MDD 1 v4 2 v6 3 apm 4 dpm>",
    ("docsis Debug", "SetMdCfgIpProvMode"): "IP 获取模式 <4 MDD 0 IPv4 1 IPv6> [是否易失]",
    ("docsis Debug", "DCC"): "从 /share/DCC 文件发 DCC",
    ("docsis Debug", "DBC"): "从 /share/DBC 文件发 DBC",
    ("docsis Debug", "ForceUsPSM"): "强制上行口省电 <1-4> <on/off>",
    ("docsis Debug", "ForceDsPSM"): "强制下行信道省电 <1-8> <on/off>",
    # ---- docsis Pp ----
    ("docsis Pp", "enableTdox"): "启用 TDOX",
    ("docsis Pp", "disableTdox"): "关闭 TDOX",
    ("docsis Pp", "tdox"): "TDOX 驱动内部数据库",
    ("docsis Pp", "stats"): "HIL 分析报告",
    ("docsis Pp", "if"): "按网络设备统计接口计数",
    ("docsis Pp", "tpPorts"): "透明端口帧计数",
    ("docsis Pp", "filters"): "按过滤器统计命中数",
    ("docsis Pp", "classifiers"): "按 SF 和分类器统计 QoS 命中包",
    ("docsis Pp", "all"): "全部 DOCSIS 包处理器计数",
    # ---- logger ----
    ("logger", "ComponentConfig"): "启用/禁用组件 <组件号> <1/0>",
    ("logger", "AllComponentsConfig"): "启用/禁用全部组件 <1/0>",
    ("logger", "ModuleConfig"): "启用/禁用模块 <组件号> <模块号> <1/0>",
    ("logger", "AllModulesConfig"): "启用/禁用某组件全部模块 <组件号> <1/0>",
    ("logger", "SeverityConfig"): "启用/禁用某等级 <等级> <1/0>",
    ("logger", "AllSeveritiesConfig"): "启用/禁用全部等级 <1/0>",
    ("logger", "SocketConfig"): "设置 UDP 日志目标 <IP> <端口>",
    ("logger", "FilenameConfig"): "设置文件日志路径（telnet 用 /dev/pts/0）",
    ("logger", "QueueLimitConfig"): "设置队列上限 <条数> <字节>（0 不限 -1 默认）",
    ("logger", "DebugModulesConfig"): "开关某模块调试输出 <组件号> <模块号> <1/0>",
    ("logger", "AllDebugModulesConfig"): "开关某组件全部模块调试输出 <组件号> <1/0>",
    ("logger", "TimeDisplay"): "显示时间戳 <1/0>",
    ("logger", "ComponentDisplay"): "显示组件名 <1/0>",
    ("logger", "ModuleDisplay"): "显示模块名 <1/0>",
    ("logger", "FullDisplay"): "完整显示格式",
    ("logger", "DefaultDisplay"): "默认显示格式",
    ("logger", "ShortDisplay"): "简短显示格式",
    ("logger", "UserDisplay"): "保存/恢复自定义显示 <1/0>",
    ("logger", "TargetConfig"): "开关输出目标 <目标号> <1/0>",
    ("logger", "componentsList"): "组件列表（含启用状态）",
    ("logger", "modulesList"): "某组件的模块列表 <组件号>",
    ("logger", "severitiesList"): "日志等级列表（含启用状态）",
    ("logger", "displayConfigList"): "显示配置列表",
    ("logger", "targetsList"): "输出目标列表",
    ("logger", "socketShow"): "查看 UDP 日志目标",
    ("logger", "filenameShow"): "查看文件日志路径",
    ("logger", "queueLimitShow"): "查看队列上限",
    ("logger", "setDefaults"): "恢复日志默认配置",
    ("logger", "list"): "所有组件及其模块",
    ("logger", "info"): "全部日志信息（等级/目标/队列…）",
    ("logger", "enable"): "打开日志输出",
    ("logger", "disable"): "关闭日志输出",
    # ---- eventm ----
    ("eventm", "SendEvent"): "发送事件 <cm/mta> <事件号> <厂商> <是否带头文本> <厂商文本>",
    ("eventm", "SendStdTrap"): "发送标准 Trap <cm/mta> <子类型> <if_id> <管理状态> <运行状态>",
    ("eventm", "ResetLog"): "清空事件日志 <cm/mta>",
    ("eventm", "DefaultEventTables"): "事件表恢复默认 <cm/mta>",
    ("eventm", "SetEventLevel"): "设置事件等级 <cm/mta> <事件号> <新等级>",
    ("eventm", "SetEventMask"): "设置事件掩码 <cm/mta> <事件号> <新掩码>",
    ("eventm", "SetEventText"): "设置事件文本 <cm/mta> <事件号> <新文本>",
    ("eventm", "SetPriorityMask"): "设置优先级掩码 <cm/mta> <优先级> <新掩码>",
    ("eventm", "GetEventsList"): "获取事件列表 <cm/mta> <是否含厂商事件>",
    ("eventm", "SetThrotAdmin"): "限速管理状态 <cm/mta> <1 不限 2 门限下 3 到门限停 4 禁止>",
    ("eventm", "SetThrotThresh"): "设置限速门限 <cm/mta> <门限>",
    ("eventm", "SetThrotInterval"): "设置限速周期 <cm/mta> <周期>",
    ("eventm", "GetThrotParams"): "读取限速参数 <cm/mta>",
    ("eventm", "StartSyslog"): "启动 syslog <cm/mta> <0 IPv4 1 IPv6> <服务器 IP>",
    ("eventm", "StopSyslog"): "停止 syslog <cm/mta>",
    ("eventm", "GetSyslogServer"): "查看 syslog 服务器 <cm/mta>",
    ("eventm", "StartSNMP"): "启动 SNMP <cm/mta>",
    ("eventm", "StopSNMP"): "停止 SNMP <cm/mta>",
    ("eventm", "ExitManager"): "停止并退出事件管理器 <cm/mta>",
})


def main():
    cap = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else CAPTURE
    menus = parse(cap)
    tree = build(menus)
    total = sum(len(m["cmds"]) for m in tree)
    done = sum(1 for m in tree for c in m["cmds"] if c["z"])
    print(f"菜单 {len(tree)} 个，命令 {total} 条，已翻译 {done} 条 "
          f"({100 * done // max(total, 1)}%)")
    if "--check" in sys.argv:
        return
    nchunks, sizes = emit(tree)
    print(f"数据拆成 {nchunks} 块，最大 {max(sizes)} 字节，合计 {sum(sizes)} 字节")

    html = INDEX.read_text(encoding="utf-8")
    start = "/* CLI_TREE_START */"
    end = "/* CLI_TREE_END */"
    if start not in html or end not in html:
        raise SystemExit("index.html 里找不到 CLI_TREE 标记")
    a = html.index(start) + len(start)
    b = html.index(end)
    html = html[:a] + "\nvar CLI_CHUNKS=%d;\n" % nchunks + html[b:]
    INDEX.write_text(html, encoding="utf-8")
    print("index.html %d 字节" % len(html.encode()))


if __name__ == "__main__":
    main()
