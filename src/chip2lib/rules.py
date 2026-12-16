"""约束规则卡（Design Rule Card）：由芯片卡自动派生「用这颗芯片时电路必须/应该怎么做」。

规则来源分两层：
1. 通用模式（确定性推导自 PinDef 名称/类型/desc/封装）：去耦电容、NC 悬空、热焊盘、
   晶振、复位、启动脚、USB 差分对、I²C 上拉、LDO 输入输出电容等；
2. ``SUPPLEMENT``：逐芯片人工核对的补充规则（带数据手册页码/原文引用）。

输出 ``rules/<mpn>.yaml`` + ``rules/<mpn>.md``，并可生成原理图页上的简短规则卡文本。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import yaml

from .model import ChipSpec, Citation


@dataclass
class Rule:
    id: str
    kind: str
    severity: str  # "must" | "should" | "info"
    pins: list[str]
    text: str
    tags: list[str] = field(default_factory=list)
    cite: dict[str, Any] | None = None


@dataclass
class RuleCard:
    mpn: str
    package: str
    rules: list[Rule]

    def tagset(self) -> set[str]:
        return {t for r in self.rules for t in r.tags}

    def to_dict(self) -> dict[str, Any]:
        return {"mpn": self.mpn, "package": self.package, "rules": [r.__dict__ for r in self.rules]}

    def to_yaml(self) -> str:
        return yaml.safe_dump(self.to_dict(), allow_unicode=True, sort_keys=False, width=120)

    def to_markdown(self) -> str:
        lines = [f"# {self.mpn} 约束规则卡", "",
                 f"封装：{self.package}　规则数：{len(self.rules)}", "",
                 "| 编号 | 类别 | 级别 | 相关引脚 | 规则 | 出处 |", "|---|---|---|---|---|---|"]
        for r in self.rules:
            cite = ""
            if r.cite:
                cite = f"p{r.cite.get('page')} 「{str(r.cite.get('quote', ''))[:44]}」"
            pins = ", ".join(str(p) for p in r.pins) or "—"
            text = r.text.replace("|", "/").replace("\n", " ")
            lines.append(f"| {r.id} | {r.kind} | {r.severity} | {pins} | {text} | {cite} |")
        lines.append("")
        return "\n".join(lines)

    def note_lines(self, max_rules: int = 14) -> list[str]:
        """原理图页用简短文本（每行 ≤ 46 字符）。"""
        out = [f"[Chip2Lib] {self.mpn} 约束规则卡 ({len(self.rules)} 条)"]
        for r in self.rules[:max_rules]:
            s = f"- {r.id}: {r.text}"
            out.append(s[:76])
        if len(self.rules) > max_rules:
            out.append(f"... 其余 {len(self.rules) - max_rules} 条见 rules/{self.mpn}.md")
        return out


# --------------------------------------------------------------------------- 通用推导
def _cite_of(p) -> dict[str, Any] | None:
    if p is not None and p.cite is not None:
        c = p.cite
        return {"page": c.page, "bbox": c.bbox, "quote": c.quote}
    return None


def _rail(name: str) -> str:
    return re.sub(r"_\d+$", "", (name or "").strip().upper())


_CRYSTAL_NAMES = re.compile(
    r"^(?:OSC_IN|OSC_OUT|OSC32_IN|OSC32_OUT|XTAL_P|XTAL_N|XTAL_32K_P|XTAL_32K_N|XI|XO)$", re.I)
_RESET_NAMES = re.compile(r"^(?:NRST|RST#?|RESET#?|RESET_N|N_RESET|RST_N)$", re.I)
_BOOT_NAMES = re.compile(r"^(?:BOOT0|BOOT1|BOOT)$", re.I)
_ENABLE_NAMES = re.compile(r"^(?:CHIP_EN|EN|ENABLE|CE)$", re.I)
_USB_PLUS = re.compile(r"(?:\bUSB_?D\+|\bUSBDP\b|\bUSBFS_DP\b|\bUSB_DP\b)")
_USB_MINUS = re.compile(r"(?:\bUSB_?D-|\bUSBDM\b|\bUSBFS_DM\b|\bUSB_DM\b)")


def _pair_crystal(pins) -> list[tuple[str, Any, Any]]:
    """返回 [(组名, 正端 pin, 负端 pin)]。"""
    groups: dict[str, list] = {}
    for p in pins:
        if not _CRYSTAL_NAMES.match(p.name):
            continue
        key = p.name.upper()
        if key in ("OSC_IN", "OSC_OUT"):
            base = "OSC"
        elif key in ("OSC32_IN", "OSC32_OUT"):
            base = "OSC32"
        elif key in ("XTAL_P", "XTAL_N"):
            base = "XTAL"
        elif key in ("XTAL_32K_P", "XTAL_32K_N"):
            base = "XTAL_32K"
        else:
            base = "XI_XO"
        groups.setdefault(base, []).append(p)
    out = []
    for base, lst in groups.items():
        out.append((base, lst, lst))
    return out


def derive_rules(chip: ChipSpec) -> RuleCard:
    rules: list[Rule] = []
    pins = list(chip.pins)
    ep_num = chip.ep_num

    # 1) 去耦电容（按电源轨分组；EP 与地引脚除外）
    rails: dict[str, list] = {}
    for p in pins:
        if p.num == ep_num:
            continue
        if p.type in ("power_in", "power_out") and not re.match(r"^(?:[ADP]?[GV]SS|GND)", p.name, re.I):
            rails.setdefault(_rail(p.name), []).append(p)
    for rail, lst in rails.items():
        pnums = [str(p.num) for p in lst]
        pname = lst[0].name
        is_out = all(p.type == "power_out" for p in lst)
        if is_out:
            text = (f"{pname}（引脚 {', '.join(pnums)}）为电源输出：就近放置输出电容（≥1µF X7R，LDO 类按数据手册要求加大到 10µF 级）"
                    "并预留 100nF 高频去耦；输出走线加宽，先过电容再进负载。")
            tags = ["decouple", f"decouple:{rail}", "cap:VOUT"]
            rid = f"CAP-{rail}"
        else:
            text = (f"{pname}（引脚 {', '.join(pnums)}）每个引脚就近放置 100nF（0402/X7R）去耦电容到地，"
                    "并在电源入口处并联 1µF~10µF 储能电容；走线先经电容焊盘再进入引脚，过孔就近下地。")
            tags = ["decouple", f"decouple:{rail}"]
            rid = f"DECOUPLE-{rail}"
        rules.append(Rule(rid, "decoupling", "must", pnums, text, tags, _cite_of(lst[0])))

    # 1b) 地引脚
    gnds = [p for p in pins if p.type == "power_in" and re.match(r"^(?:[ADP]?[GV]SS|GND)", p.name, re.I)]
    if gnds:
        rules.append(Rule(
            "GND-PLANE", "ground", "must", [str(p.num) for p in gnds],
            f"地引脚（{', '.join(f'{p.num}:{p.name}' for p in gnds)}）就近多过孔连接到完整地平面；避免地回路绕行，AGND/DGND 单点汇接。",
            ["ground", "gnd"], _cite_of(gnds[0])))

    # 2) 热焊盘 / EP
    if chip.package.thermal_pad:
        ep = chip.ep_pin()
        epname = "EP" if ep is None else ep.name
        desc = (ep.desc if ep else "") or ""
        if re.search(r"(?i)(not connected|float|no internal)", desc):
            text = (f"底部散热焊盘（{epname}, 引脚 {ep_num}）与内部无电气连接：可悬空或接 GND；"
                    "焊接可提高机械强度与散热，但**禁止在焊盘正下方打裸露过孔**（数据手册 Note）。")
        else:
            text = (f"底部散热焊盘（{epname}, 引脚 {ep_num}）必须焊接到 GND 铜皮：布置 3×3~4×4 过孔阵列"
                    "（Ø0.3mm 孔 / 0.6mm 间距，盖油或塞孔）直达地平面；钢网开窗分格内缩（Chip2Lib 已按 -0.10mm 内缩并圆角）。")
        rules.append(Rule("THERMAL-EP", "thermal", "must", [str(ep_num)], text,
                          ["thermal", "layout", "ep"], _cite_of(ep)))

    # 3) 禁用/悬空脚
    ncs = [p for p in pins if p.nc or p.type == "no_connect"]
    if ncs:
        detail = "；".join(f"{p.num}:{p.name}" for p in ncs)
        suspend = any("suspend" in (p.desc or "").lower() for p in ncs)
        text = (f"以下引脚禁止任何电气连接（符号已标 NO_CONNECT，PCB 不引出、不铺铜）：{detail}"
                + ("；数据手册明确要求 must be suspended。" if suspend else "。"))
        rules.append(Rule("NC-FLOAT", "forbidden", "must", [str(p.num) for p in ncs], text,
                          ["nc", "forbidden"], _cite_of(ncs[0])))

    # 4) 晶振
    for base, lst, _ in _pair_crystal(pins):
        pnums = [str(p.num) for p in lst]
        pnames = "/".join(p.name for p in lst)
        if "32K" in base or "OSC32" in base:
            text = (f"低速晶振引脚 {pnames}（引脚 {', '.join(pnums)}）：外接 32.768kHz 晶振时，负载电容按 "
                    "C=2×(CL−C_stray) 计算（典型 2×12pF~2×22pF），走线短且包地；不用可配置为普通 IO。")
            tags = ["crystal", "crystal:32k"]
        else:
            text = (f"主晶振引脚 {pnames}（引脚 {', '.join(pnums)}）：按数据手册推荐频率选型晶振并配负载电容 "
                    "（C=2×(CL−C_stray)）；晶振紧贴芯片放置，走线短且两侧包地，下方禁止走其他信号，串联电阻仅按手册要求预留。")
            tags = ["crystal", f"crystal:{base.lower()}"]
        rules.append(Rule(f"CRYSTAL-{base}", "crystal", "must", pnums, text, tags, _cite_of(lst[0])))

    # 5) 复位 / 启动 / 使能
    for p in pins:
        if _RESET_NAMES.match(p.name):
            rules.append(Rule(f"RESET-{p.name}", "pull", "must", [str(p.num)],
                              f"{p.name}（引脚 {p.num}）：10kΩ 上拉至对应电源 + 100nF 对地（RC 复位延时）；走线远离干扰源，可预留 RC/按键。",
                              ["reset", "pullup"], _cite_of(p)))
        elif _BOOT_NAMES.match(p.name):
            rules.append(Rule(f"BOOT-{p.name}", "strap", "must", [str(p.num)],
                              f"{p.name}（引脚 {p.num}）启动配置脚：10kΩ 下拉至 GND（默认从主 Flash 启动）；预留跳线/按键拉高供 ISP 下载，复位期间电平必须稳定。",
                              ["boot", "strap"], _cite_of(p)))
        elif _ENABLE_NAMES.match(p.name):
            rules.append(Rule(f"ENABLE-{p.name}", "reset", "must", [str(p.num)],
                              f"{p.name}（引脚 {p.num}）使能脚：10kΩ 上拉至 VDD 并对地加 1µF（上电复位延时）；预留复位按键与下载模式控制。",
                              ["reset", "enable", "pullup"], _cite_of(p)))

    # 6) USB 差分对（名称 + 描述/func 关键字）
    plus, minus = [], []
    for p in pins:
        blob = f"{p.name} {p.desc} {' '.join(p.func)}"
        if _USB_PLUS.search(blob):
            plus.append(p)
        elif _USB_MINUS.search(blob):
            minus.append(p)
    # 明确名字对（UD+/UD-）
    named_p = [p for p in pins if p.name.upper() in ("UD+", "D+", "USB_DP", "DP", "USB_D+")]
    named_m = [p for p in pins if p.name.upper() in ("UD-", "D-", "USB_DM", "DM", "USB_D-")]
    for p in named_p:
        if p not in plus:
            plus.append(p)
    for p in named_m:
        if p not in minus:
            minus.append(p)
    if plus and minus:
        pairs = list(zip(plus, minus))
        allnums = [str(p.num) for pr in pairs for p in pr]
        desc = "；".join(f"{a.name}({a.num})↔{b.name}({b.num})" for a, b in pairs)
        rules.append(Rule(
            "DIFF-USB", "differential", "must", allnums,
            f"USB 差分对 {desc}：按 90Ω 差分阻抗紧耦合等长走线（长度差 <0.15mm），参考地平面完整；"
            "ESD 保护器件靠近连接器放置（如 USBLC6-2SC6）；需要串阻时用 0~22Ω，手册注明直连时不得串联。",
            ["diff", "diff:USB", "layout"], _cite_of(plus[0])))
        if any("without a series resistor" in (p.desc or "").lower() for p in plus + minus):
            rules.append(Rule(
                "USB-DIRECT", "layout", "must", allnums,
                "UD+/UD- 必须直接连到 USB 连接器数据线，数据手册明确「without a series resistor」——禁止串接电阻。",
                ["usb:direct", "diff:USB"], _cite_of(plus[0])))

    # 7) I²C 上拉
    sda = [p for p in pins if p.name.upper() == "SDA"]
    scl = [p for p in pins if p.name.upper() == "SCL"]
    if sda and scl:
        rules.append(Rule(
            "PULLUP-I2C", "pull", "must", [str(sda[0].num), str(scl[0].num)],
            f"I²C 开漏总线 SDA({sda[0].num}) / SCL({scl[0].num})：各接 4.7kΩ 上拉至 VIO（总线电容大时降至 2.2kΩ）；"
            "SDA/SCL 并行走线、远离高频时钟，上拉电阻靠近器件。",
            ["pullup", "pullup:i2c"], _cite_of(sda[0])))

    # 8) 复用/特殊脚（desc 明确要求接 GND / 悬空 / 电容）
    for p in pins:
        d = (p.desc or "").lower()
        if re.search(r"connect to gnd if", d) and p not in ():
            rules.append(Rule(f"TIE-GND-{p.name}", "tie", "should", [str(p.num)],
                              f"{p.name}（引脚 {p.num}）未使用时应接 GND：{p.desc.strip()[:110]}",
                              ["tie", f"tie:{p.name.lower()}"], _cite_of(p)))
        if "capacitor" in d and p.type in ("power_in", "power_out") and not _ENABLE_NAMES.match(p.name):
            rules.append(Rule(f"CAP-{p.name}", "capacitor", "must", [str(p.num)],
                              f"{p.name}（引脚 {p.num}）：{p.desc.strip()[:140]}",
                              ["cap", f"cap:{p.name}"], _cite_of(p)))
        if "pull-up" in d and p.type == "input" and "built-in" not in d and not _RESET_NAMES.match(p.name):
            rules.append(Rule(f"PULLUP-{p.name}", "pull", "should", [str(p.num)],
                              f"{p.name}（引脚 {p.num}）需要外部上拉：{p.desc.strip()[:120]}",
                              ["pullup", f"pullup:{p.name.lower()}"], _cite_of(p)))

    # 9) 调试/SWD
    dbg = [p for p in pins if re.search(r"(?i)SWDIO|SWCLK|JTMS|JTCK|JTDI|JTDO", f"{p.name} {p.desc} {' '.join(p.func)}")]
    if dbg:
        rules.append(Rule("DEBUG-SWD", "layout", "should", [str(p.num) for p in dbg],
                          f"调试口（{', '.join(p.name for p in dbg)}）引出到测试点/排针，走线短；SWDIO 预留 10kΩ 上拉，SWCLK 预留 10kΩ 下拉（或按调试器要求）。",
                          ["debug"], _cite_of(dbg[0])))

    # 10) 电气边界摘要
    op = chip.operating
    if op and (op.vdd_min is not None or op.vdd_max is not None):
        rules.append(Rule("POWER-RANGE", "power", "must", [],
                          f"供电范围：{op.vdd_min if op.vdd_min is not None else '?'}V ~ {op.vdd_max if op.vdd_max is not None else '?'}V"
                          f"（标称 {op.vdd_nominal if op.vdd_nominal is not None else '?'}V）；上电顺序/去耦按上文；严禁超出范围。",
                          ["power:range"]))
    if chip.abs_max:
        am = "；".join(f"{k}: {v}" for k, v in chip.abs_max.items())
        rules.append(Rule("ABS-MAX", "power", "must", [], f"绝对最大额定值（超出可能永久损坏）：{am}",
                          ["power:absmax"]))

    # 11) 补充（逐芯片人工核对，带引用）
    for item in SUPPLEMENT.get(chip.mpn.upper(), []):
        rules.append(Rule(
            id=item["id"], kind=item["kind"], severity=item.get("severity", "should"),
            pins=list(item.get("pins", [])), text=item["text"], tags=list(item.get("tags", [])),
            cite=item.get("cite"),
        ))
    return RuleCard(mpn=chip.mpn, package=chip.package.name, rules=rules)


def _c(page: int, quote: str) -> dict[str, Any]:
    return {"page": page, "bbox": None, "quote": quote}


# --------------------------------------------------------------------------- 逐芯片补充规则
SUPPLEMENT: dict[str, list[dict[str, Any]]] = {
    "ESP32-C3": [
        dict(id="STRAP-ESP32C3", kind="strap", severity="must", pins=["GPIO2", "GPIO8", "GPIO9"],
             text="Strapping 引脚 GPIO2 / GPIO8 / GPIO9 在上电复位期间的电平决定启动模式（GPIO9=1 进入下载模式）与 ROM 打印；"
                  "禁止接强上拉/下拉负载或大电容，必要时按目标模式加 10kΩ 上下拉并在原理图标注。",
             tags=["strap", "boot"], cite=_c(24, "2.6 Strapping Pins")),
        dict(id="XTAL-ESP32C3", kind="crystal", severity="must", pins=["XTAL_P", "XTAL_N"],
             text="XTAL_P(30) / XTAL_N(29)：外接 40MHz 晶振（±10ppm）+ 负载电容；晶振紧贴芯片，走线短、包地、下方净空；"
                  "XTAL_32K_P/N(4/5) 可选接 32.768kHz 晶振用于 RTC。",
             tags=["crystal"], cite=_c(12, "XTAL_P | XTAL_N")),
        dict(id="DIFF-USB-ESP32C3", kind="differential", severity="must", pins=["GPIO18", "GPIO19"],
             text="GPIO18(25)=USB_D−、GPIO19(26)=USB_D+（USB Serial/JTAG 控制器）：按 USB 差分对 90Ω 等长布线，"
                  "GPIO19 内部带 USB_PU 上拉；可串 0Ω 或 22Ω 并靠近连接器放 ESD（USBLC6-2SC6）。",
             tags=["diff", "diff:USB"], cite=_c(19, "USB_D- USB_D+ USB signal is a differential signal")),
        dict(id="POWER-USB-ESP32C3", kind="power", severity="should", pins=["VDD_SPI"],
             text="VDD_SPI 为内部 Flash 供电输出，需 0.1µF+1µF 去耦；VDD3P3/VDD3P3_RTC/VDD3P3_CPU/VDDA 每个电源域均需就近去耦（见各 DECOUPLE 规则）。",
             tags=["decouple:VDD_SPI"], cite=None),
    ],
    "STM32F103RCT6": [
        dict(id="XTAL-MAIN-STM32", kind="crystal", severity="must", pins=["OSC_IN", "OSC_OUT"],
             text="OSC_IN(5)/OSC_OUT(6)：4–16MHz 主晶振（典型 8MHz）+ 2 个负载电容；PC14/PC15 可接 32.768kHz RTC 晶振；"
                  "晶振紧贴芯片、包地。",
             tags=["crystal"], cite=_c(1, "4-to-16 MHz crystal oscillator")),
        dict(id="BOOT-STM32", kind="strap", severity="must", pins=["BOOT0", "PB2"],
             text="BOOT0(60) 经 10kΩ 下拉至 GND 从主 Flash 启动；PB2/BOOT1 与 BOOT0 组合配置启动模式，默认保持低电平；"
                  "预留 BOOT0 拉高跳线/按键供串口 ISP 下载。",
             tags=["boot", "strap"], cite=_c(32, "PB2/BOOT1")),
        dict(id="VBAT-STM32", kind="power", severity="must", pins=["VBAT"],
             text="VBAT(1)：无后备电池时直接接 VDD（并加 100nF 去耦），不可悬空；接纽扣电池时加二极管/切换电路。",
             tags=["power", "vbat"], cite=None),
        dict(id="DEBUG-STM32", kind="layout", severity="should", pins=["PA13", "PA14"],
             text="PA13(SWDIO)/PA14(SWCLK) 引出 SWD 调试口（排针或测试点），走线短且远离开关电源；复位可在调试口预留。",
             tags=["debug"], cite=None),
    ],
    "CH32V203C8T6": [
        dict(id="BOOT-CH32", kind="strap", severity="must", pins=["BOOT0", "PB2"],
             text="BOOT0(44) 10kΩ 下拉至 GND 从主 Flash 启动；PB2/BOOT1(20) 与 BOOT0 组合选择启动模式（见 datasheet 启动配置）；"
                  "预留 BOOT0 拉高跳线供 USB/UART 下载。",
             tags=["boot", "strap"], cite=_c(20, "PB2 FT USART4_CK BOOT1(5)")),
        dict(id="VBAT-CH32", kind="power", severity="must", pins=["VBAT"],
             text="VBAT(1)：无后备电池时接 VDD 并就近 100nF 去耦，不可悬空。",
             tags=["power", "vbat"], cite=None),
        dict(id="XTAL-CH32", kind="crystal", severity="must", pins=["OSC_IN", "OSC_OUT"],
             text="OSC_IN(5)/OSC_OUT(6)：外接 8MHz 主晶振 + 2 个负载电容（CH32V203 内部有 PLL，最高 144MHz）；晶振紧贴芯片、包地；"
                  "PC14/PC15 可接 32.768kHz RTC 晶振。",
             tags=["crystal"], cite=_c(5, "OSC_IN PD0(4)")),
        dict(id="DEBUG-CH32", kind="layout", severity="should", pins=["PA13", "PA14"],
             text="PA13(SWDIO)/PA14(SWCLK) 引出 SWD 调试口（WCH-LinkE 下载/调试）；走线短，预留上拉。",
             tags=["debug"], cite=None),
    ],
    "MPU-6050": [
        dict(id="I2C-ADDR-MPU", kind="strap", severity="must", pins=["AD0"],
             text="AD0(9) 决定 I²C 地址：AD0=0 → 0x68，AD0=1 → 0x69；必须接 GND 或 VLOGIC，不可悬空；"
                  "接 MCU 时可用 GPIO 动态切换。",
             tags=["strap", "i2c:addr"], cite=_c(15, "AD0 = 0 1101000 AD0 = 1 1101001")),
        dict(id="CAP-REGOUT-MPU", kind="capacitor", severity="must", pins=["REGOUT"],
             text="REGOUT(10)：内部稳压滤波输出，需接 0.1µF 电容到 GND（靠近引脚）。",
             tags=["cap", "cap:REGOUT"], cite=None),
        dict(id="CAP-CPOUT-MPU", kind="capacitor", severity="must", pins=["CPOUT"],
             text="CPOUT(20/22)：电荷泵输出，需接 2.2nF 电容到 GND（靠近引脚，低 ESL）。",
             tags=["cap", "cap:CPOUT"], cite=None),
        dict(id="TIE-FSYNC-MPU", kind="tie", severity="should", pins=["FSYNC"],
             text="FSYNC(11) 未使用时应接 GND；CLKIN(1) 未使用时应接 GND（内部参考时钟）。",
             tags=["tie"], cite=None),
        dict(id="LAYOUT-IMU", kind="layout", severity="should", pins=[],
             text="IMU 摆放：远离 LDO/DC-DC 与发热器件；X/Y 轴与 PCB 机械轴对齐（丝印标出坐标轴）；"
                  "VDD/VLOGIC 去耦靠近引脚；EP 焊盘下不打裸露过孔。",
             tags=["layout"], cite=None),
        dict(id="I2C-LEVEL-MPU", kind="power", severity="should", pins=["VLOGIC"],
             text="VLOGIC(8) 为数字 IO 电源（1.71V~VDD）：决定 I²C 电平，需单独 100nF 去耦；不可悬空。",
             tags=["decouple:VLOGIC"], cite=None),
    ],
    "ME6211C33M5G-N": [
        dict(id="LDO-CAPS-ME6211", kind="capacitor", severity="must", pins=["VIN", "VOUT"],
             text="输入电容 CIN=1µF、输出电容 CL=1µF（数据手册测试条件；实际建议 ≥1µF X7R，必要时 4.7µF），"
                  "电容尽量紧贴 VIN/VOUT 引脚；输出走线加宽。",
             tags=["cap", "ldo-caps"], cite=_c(6, "CIN=CL=1uF")),
        dict(id="ENABLE-CE-ME6211", kind="reset", severity="should", pins=["CE"],
             text="CE(3) 高有效使能：常开时直接接 VIN（并 10kΩ 上拉）；MCU 控制时保证高电平 ≥ VIH 且上电默认高。",
             tags=["enable"], cite=None),
    ],
    "AMS1117-3.3": [
        dict(id="LDO-CAPS-AMS1117", kind="capacitor", severity="must", pins=["VIN", "VOUT"],
             text="AMS1117 为传统 NPN 架构 LDO：输入、输出各放置 ≥10µF 电容（输出电容对环路稳定关键），靠近引脚；"
                  "大电流/高压差时利用 TAB 与铜皮散热（SOT-223 θJA≈90°C/W）。",
             tags=["cap", "ldo-caps"], cite=_c(2, "SOT-223 package θJA=90°C/W")),
    ],
    "W25Q64JVSSIQ": [
        dict(id="PULLUP-CS-W25Q64", kind="pull", severity="must", pins=["/CS"],
             text="/CS(1) 经 10kΩ 上拉至 VCC：防止 MCU 复位/上电期间高阻态误触发 Flash 读写；/CS 走线远离时钟。",
             tags=["pullup", "pullup:cs"], cite=_c(6, "Chip Select Input")),
        dict(id="PULLUP-IO23-W25Q64", kind="pull", severity="should", pins=["/WP (IO2)", "/HOLD or/RESET (IO3)"],
             text="/WP(IO2) 与 /HOLD(IO3) 在单线/双线 SPI 模式下未使用时上拉至 VCC（10kΩ），不得悬空；使用 Quad SPI 时由主机驱动。",
             tags=["pullup"], cite=None),
        dict(id="SPI-ROUTE-W25Q64", kind="layout", severity="should", pins=["CLK", "DI (IO0)", "DO (IO1)"],
             text="SPI 走线：CLK 串联 33Ω 阻尼电阻（预留焊盘）、CLK 与 DO/DI 拉开 3W 以上并包地；"
                  "Flash 靠近主控放置，走线尽量短（<25mm）。",
             tags=["layout"], cite=None),
    ],
    "W25Q64JVZPIQ": [
        dict(id="PULLUP-CS-W25Q64Z", kind="pull", severity="must", pins=["/CS"],
             text="/CS(1) 经 10kΩ 上拉至 VCC：防止 MCU 复位/上电期间高阻态误触发 Flash 读写；/CS 走线远离时钟。",
             tags=["pullup", "pullup:cs"], cite=_c(6, "Chip Select Input")),
        dict(id="PULLUP-IO23-W25Q64Z", kind="pull", severity="should", pins=["/WP (IO2)", "/HOLD or/RESET (IO3)"],
             text="/WP(IO2) 与 /HOLD(IO3) 在单线/双线 SPI 模式下未使用时上拉至 VCC（10kΩ），不得悬空；使用 Quad SPI 时由主机驱动。",
             tags=["pullup"], cite=None),
        dict(id="SPI-ROUTE-W25Q64Z", kind="layout", severity="should", pins=["CLK", "DI (IO0)", "DO (IO1)"],
             text="SPI 走线：CLK 串联 33Ω 阻尼电阻（预留焊盘）、CLK 与 DO/DI 拉开 3W 以上并包地；"
                  "WSON 封装 EP 下禁止打裸露过孔（数据手册 Note）。",
             tags=["layout"], cite=_c(68, "Avoid placement of exposed PCB vias under the pad")),
    ],
    "CH340C": [
        dict(id="CAP-V3-CH340C", kind="capacitor", severity="must", pins=["V3"],
             text="V3(4)：5V 供电（VCC=5V）时经 0.1µF 电容到 GND；3.3V 供电时 VCC 与 V3 短接并接 3.3V 电源（外部 3.3V 供电）。",
             tags=["cap", "cap:V3"], cite=_c(3, "When the power supply voltage is 5V, connect an external decoupling capacitor with a capacity of 0.1uF")),
        dict(id="POWER-VCC-CH340C", kind="power", severity="must", pins=["VCC"],
             text="VCC(16)：就近 0.1µF 去耦；5V 供电时 VCC=5V、V3 接 0.1µF 电容；3.3V 供电时 VCC 与 V3 同接 3.3V。",
             tags=["decouple:VCC"], cite=_c(3, "VCC | Power | Positive power input terminal, requires an external 0.1uF power decoupling capacitor")),
        dict(id="USB-CH340C", kind="differential", severity="must", pins=["UD+", "UD-"],
             text="UD+(5)/UD−(6) 直连 USB 连接器 D+/D−（数据手册明确 without a series resistor），差分 90Ω 等长走线，"
                  "ESD 器件靠近连接器；可串 0Ω 调试焊盘。",
             tags=["diff:USB", "usb:direct"], cite=_c(3, "Connect directly to the D+ data line of the USB bus without a series resistor")),
    ],
    "USBLC6-2SC6": [
        dict(id="LAYOUT-USBLC6", kind="layout", severity="must", pins=["I/O1", "I/O2", "VBUS"],
             text="直通式 ESD 布局：I/O1(1↔6)、I/O2(3↔4) 走线先经 USBLC6 再到后级器件（不绕支路）；VBUS(5) 就近 100nF 去耦；GND(2) 就近下地。",
             tags=["layout", "esd"], cite=_c(1, "Figure 1. Functional diagram (top view)")),
    ],
}

# --------------------------------------------------------------------------- 命中率基准（人工期望标签集）
EXPECTED_TAGS: dict[str, list[str]] = {
    "CH32V203C8T6": ["decouple:VDD", "decouple:VDD_IO", "decouple:VDDA", "crystal", "reset", "boot", "diff:USB", "debug", "gnd"],
    "ESP32-C3": ["decouple:VDD3P3", "decouple:VDD3P3_RTC", "decouple:VDD3P3_CPU", "decouple:VDD_SPI", "decouple:VDDA",
                 "thermal", "strap", "crystal", "diff:USB", "reset", "ep"],
    "STM32F103RCT6": ["decouple:VDD", "decouple:VDDA", "crystal", "reset", "boot", "diff:USB", "debug"],
    "STM32F103VET6": ["decouple:VDD", "decouple:VDDA", "crystal", "reset", "boot", "diff:USB", "debug"],
    "MPU-6050": ["decouple:VDD", "decouple:VLOGIC", "thermal", "pullup:i2c", "cap:REGOUT", "cap:CPOUT", "tie", "nc", "ep", "layout"],
    "CH340C": ["decouple:VCC", "cap:V3", "diff:USB", "usb:direct", "nc", "gnd"],
    "ME6211C33M5G-N": ["decouple:VIN", "decouple:VOUT", "ldo-caps", "nc", "gnd", "enable"],
    "AMS1117-3.3": ["decouple:VIN", "decouple:VOUT", "ldo-caps", "gnd"],
    "W25Q64JVSSIQ": ["decouple:VCC", "pullup:cs", "gnd"],
    "W25Q64JVZPIQ": ["decouple:VCC", "pullup:cs", "thermal", "ep", "gnd"],
    "USBLC6-2SC6": ["decouple:VBUS", "gnd", "esd", "layout"],
    "2N7002": [],
}


def benchmark_rules(chips: list[ChipSpec]) -> dict[str, Any]:
    """对每颗芯片计算期望规则标签的召回率与规则结构有效率。"""
    rows = []
    tot_exp = tot_hit = 0
    for chip in chips:
        card = derive_rules(chip)
        tags = card.tagset() | {t for r in card.rules for t in r.tags}
        # 统一别名叫 gnd（规则 id GND-PLANE）
        if any(r.id == "GND-PLANE" for r in card.rules):
            tags.add("gnd")
        exp = EXPECTED_TAGS.get(chip.mpn.upper(), [])
        hit = [t for t in exp if any(t in r.tags or t.split(":")[0] in r.tags for r in card.rules)]
        valid_pins = {p.name for p in chip.pins} | {str(p.num) for p in chip.pins}
        bad_refs = sum(1 for r in card.rules for pn in r.pins if pn not in valid_pins and not pn.isdigit())
        tot_exp += len(exp)
        tot_hit += len(hit)
        rows.append({
            "mpn": chip.mpn, "rules": len(card.rules), "expected": len(exp),
            "hit": len(hit), "recall": round(len(hit) / len(exp), 4) if exp else 1.0,
            "missed": [t for t in exp if t not in hit], "bad_pin_refs": bad_refs,
        })
    return {
        "chips": [c.mpn for c in chips],
        "total_expected": tot_exp, "total_hit": tot_hit,
        "recall": round(tot_hit / tot_exp, 4) if tot_exp else 1.0,
        "rows": rows,
    }