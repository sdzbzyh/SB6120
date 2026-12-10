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
