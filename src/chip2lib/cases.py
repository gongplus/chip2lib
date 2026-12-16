"""三个可运行案例定义（网表 + 摆放 + PCB 坐标）。

每个案例都满足：所有网络 ≥2 个器件引脚、其余引脚显式 NO_CONNECT，
便于在 lceda-pro 中做到 ERC 清零，并由 ``chip2lib verify`` 对照网表。
"""
from __future__ import annotations

import re
from pathlib import Path

from .builder import CaseComp, CaseSpec
from .model import ChipSpec

CASES: dict[str, dict] = {
    "ch32v203-minimal": {
        "title": "CH32V203C8T6 最小系统（USB 5V → ME6211 3V3）",
        "description": "CH32V203C8T6 + ME6211C33M5G-N LDO + USB 供电/通信 + 复位/BOOT/SWD；"
                       "每个电源脚独立去耦，未用引脚全部 NO_CONNECT。",
        "main_chip": "ch32v203c8t6",
    },
    "esp32-c3-flash": {
        "title": "ESP32-C3 + W25Q64 外部 Flash 系统（USB 5V → ME6211 3V3）",
        "description": "ESP32-C3 QFN32(EP) + W25Q64JVSSIQ SPI Flash + USBLC6-2SC6 ESD 保护 + "
                       "ME6211 LDO；EN 上拉/延时、GPIO8/9 与 CS 上拉、完整 6 线 QSPI 走线网表。",
        "main_chip": "esp32-c3",
    },
    "ch340c-usb-uart": {
        "title": "CH340C USB 转 UART 模块（USBLC6 ESD + V3 去耦）",
        "description": "CH340C + USBLC6-2SC6 流通过 ESD 保护 + 2P UART 排针；"
                       "5V 供电模式 V3 脚 100nF 去耦、VCC 100nF+10µF 去耦、R232 接地选 TTL。",
        "main_chip": "ch340c",
    },
}


def load_chips(chips_dir: str | Path) -> dict[str, ChipSpec]:
    out: dict[str, ChipSpec] = {}
    for f in sorted(Path(chips_dir).glob("*.yaml")):
        c = ChipSpec.from_yaml(f)
        out[f.stem] = c
    return out


def _pin(chip: ChipSpec, name: str) -> int:
    hits = [p.num for p in chip.pins if p.name == name]
    if len(hits) != 1:
        raise ValueError(f"{chip.mpn}: 按名字 {name!r} 找到 {len(hits)} 个引脚")
    return hits[0]


def _rail_pins(chip: ChipSpec, kind: str) -> list[int]:
    """按引脚类型 + 名称前缀选出电源/地引脚（随数据手册抽取结果自动迁移）。"""
    if kind == "vdd":
        rx = re.compile(r"^(?:VDD|VDDA|VBAT|VCC|VDD3P3)", re.I)
        return [p.num for p in chip.pins if p.type == "power_in" and rx.match(p.name)]
    rx = re.compile(r"^(?:VSS|VSSA|GND)", re.I)
    return [p.num for p in chip.pins if p.type == "power_in" and rx.match(p.name)]


# ---------------------------------------------------------------------------
# 案例 1：CH32V203C8T6 最小系统
# ---------------------------------------------------------------------------
def case_ch32v203_minimal(chips: dict[str, ChipSpec]) -> CaseSpec:
    u1 = chips["ch32v203c8t6"]
    u2 = chips["me6211c33m5g-n"]
    vdd = _rail_pins(u1, "vdd")
    vss = _rail_pins(u1, "vss")
    comps = [
        CaseComp("U1", "chip", "CH32V203C8T6", "ch32v203c8t6", (400, 430), (900, 1500, 0)),
        CaseComp("U2", "chip", "ME6211C33M5G-N", "me6211c33m5g-n", (170, 640), (2200, 1900, 0)),
        CaseComp("J1", "USB4", "USB_2.0", None, (170, 230), (500, 2500, 90)),
        CaseComp("R1", "R", "10k", None, (590, 700), (1400, 800, 90)),
        CaseComp("C6", "C", "100nF", None, (590, 630), (1600, 800, 90)),
        CaseComp("R2", "R", "10k", None, (590, 560), (1800, 800, 90)),
        CaseComp("C5", "C", "100nF", None, (590, 490), (2000, 800, 90)),
        CaseComp("R5", "R", "10k", None, (770, 700), (1400, 1200, 90)),
        CaseComp("R6", "R", "10k", None, (770, 630), (1600, 1200, 90)),
        CaseComp("R3", "R", "22R", None, (770, 560), (1800, 1200, 90)),
        CaseComp("R4", "R", "22R", None, (770, 490), (2000, 1200, 90)),
        CaseComp("C1", "C", "4.7uF", None, (950, 700), (1400, 1600, 90)),
        CaseComp("C2", "C", "100nF", None, (950, 630), (1600, 1600, 90)),
        CaseComp("C3", "C", "10uF", None, (950, 560), (1800, 1600, 90)),
        CaseComp("C4", "C", "100nF", None, (950, 490), (2000, 1600, 90)),
    ]
    nets = {
        "VBUS_5V": [("J1", 1), ("C1", 1), ("C2", 1), ("U2", _pin(u2, "VIN")), ("U2", _pin(u2, "CE"))],
        "3V3": [("U2", _pin(u2, "VOUT")), ("C3", 1), ("C4", 1), ("C5", 1), ("R1", 1), ("R5", 2)]
               + [("U1", n) for n in vdd],
        "GND": [("J1", 4), ("U2", _pin(u2, "VSS")), ("C1", 2), ("C2", 2), ("C3", 2), ("C4", 2),
                ("C5", 2), ("C6", 2), ("R2", 2), ("R6", 2)] + [("U1", n) for n in vss],
        "NRST": [("U1", _pin(u1, "NRST")), ("R1", 2), ("C6", 1)],
        "BOOT0": [("U1", _pin(u1, "BOOT0")), ("R2", 1)],
        "USB_DM_MCU": [("U1", _pin(u1, "PA11")), ("R3", 1)],
        "USB_DM": [("R3", 2), ("J1", 2)],
        "USB_DP_MCU": [("U1", _pin(u1, "PA12")), ("R4", 1)],
        "USB_DP": [("R4", 2), ("J1", 3)],
        "SWDIO": [("U1", _pin(u1, "PA13")), ("R5", 1)],
        "SWCLK": [("U1", _pin(u1, "PA14")), ("R6", 1)],
    }
    return CaseSpec(
        slug="ch32v203-minimal", title=CASES["ch32v203-minimal"]["title"],
        description=CASES["ch32v203-minimal"]["description"],
        comps=comps, nets=nets,
        power_nets={"VBUS_5V": "up", "3V3": "up", "GND": "down"},
        board_mil=(3200, 2600),
        notes=["[Chip2Lib] CH32V203C8T6 最小系统设计约束卡（摘自规则卡）"],
    )


# ---------------------------------------------------------------------------
# 案例 2：ESP32-C3 + W25Q64 外部 Flash
# ---------------------------------------------------------------------------
def case_esp32_c3_flash(chips: dict[str, ChipSpec]) -> CaseSpec:
    u1 = chips["esp32-c3"]
    u2 = chips["me6211c33m5g-n"]
    u3 = chips["w25q64jvssiq"]
    u4 = chips["usblc6-2sc6"]
    vdd = _rail_pins(u1, "vdd")
    gnd_ep = [p.num for p in u1.pins if p.type == "power_in" and p.name.upper() in ("GND", "EP")]
    comps = [
        CaseComp("U1", "chip", "ESP32-C3", "esp32-c3", (440, 420), (1050, 1900, 0)),
        CaseComp("U2", "chip", "ME6211C33M5G-N", "me6211c33m5g-n", (170, 650), (2150, 2300, 0)),
        CaseComp("U3", "chip", "W25Q64JVSSIQ", "w25q64jvssiq", (190, 420), (2100, 1500, 0)),
        CaseComp("U4", "chip", "USBLC6-2SC6", "usblc6-2sc6", (640, 680), (1450, 1100, 0)),
        CaseComp("J1", "USB4", "USB_2.0", None, (150, 240), (500, 2700, 90)),
        CaseComp("R1", "R", "10k", None, (640, 570), (1450, 750, 90)),
        CaseComp("C5", "C", "1uF", None, (640, 500), (1650, 750, 90)),
        CaseComp("R3", "R", "10k", None, (640, 430), (1850, 750, 90)),
        CaseComp("C1", "C", "4.7uF", None, (640, 360), (1450, 500, 90)),
        CaseComp("C2", "C", "100nF", None, (640, 290), (1650, 500, 90)),
        CaseComp("C3", "C", "10uF", None, (640, 220), (1850, 500, 90)),
        CaseComp("R2", "R", "10k", None, (830, 570), (2350, 900, 90)),
        CaseComp("R4", "R", "10k", None, (830, 500), (2550, 900, 90)),
        CaseComp("C4", "C", "100nF", None, (830, 430), (2050, 500, 90)),
    ]
    nets = {
        "VBUS_5V": [("J1", 1), ("C1", 1), ("C2", 1), ("U2", _pin(u2, "VIN")), ("U2", _pin(u2, "CE")),
                    ("U4", 5)],
        "3V3": [("U2", _pin(u2, "VOUT")), ("C3", 1), ("C4", 1), ("R1", 2), ("R2", 2), ("R3", 2), ("R4", 2),
                ("U3", _pin(u3, "VCC"))] + [("U1", n) for n in vdd],
        "GND": [("J1", 4), ("U2", _pin(u2, "VSS")), ("U3", _pin(u3, "GND")), ("U4", 2),
                ("C1", 2), ("C2", 2), ("C3", 2), ("C4", 2), ("C5", 2)] + [("U1", n) for n in gnd_ep],
        "CHIP_EN": [("U1", _pin(u1, "CHIP_EN")), ("R1", 1), ("C5", 1)],
        "GPIO9": [("U1", _pin(u1, "GPIO9")), ("R2", 1)],
        "GPIO8": [("U1", _pin(u1, "GPIO8")), ("R4", 1)],
        "FLASH_CS": [("U1", _pin(u1, "SPICS0")), ("U3", _pin(u3, "/CS")), ("R3", 1)],
        "FLASH_CLK": [("U1", _pin(u1, "SPICLK")), ("U3", _pin(u3, "CLK"))],
        "FLASH_DI": [("U1", _pin(u1, "SPID")), ("U3", _pin(u3, "DI (IO0)"))],
        "FLASH_DO": [("U1", _pin(u1, "SPIQ")), ("U3", _pin(u3, "DO (IO1)"))],
        "FLASH_WP": [("U1", _pin(u1, "SPIWP")), ("U3", _pin(u3, "/WP (IO2)"))],
        "FLASH_HD": [("U1", _pin(u1, "SPIHD")), ("U3", _pin(u3, "/HOLD or/RESET (IO3)"))],
        "USB_DM_IN": [("J1", 2), ("U4", 1)],
        "USB_DM": [("U4", 6), ("U1", _pin(u1, "GPIO18"))],
        "USB_DP_IN": [("J1", 3), ("U4", 3)],
        "USB_DP": [("U4", 4), ("U1", _pin(u1, "GPIO19"))],
    }
    return CaseSpec(
        slug="esp32-c3-flash", title=CASES["esp32-c3-flash"]["title"],
        description=CASES["esp32-c3-flash"]["description"],
        comps=comps, nets=nets,
        power_nets={"VBUS_5V": "up", "3V3": "up", "GND": "down"},
        board_mil=(3400, 3200),
        notes=["[Chip2Lib] ESP32-C3 + W25Q64 设计约束卡（摘自规则卡）"],
    )


# ---------------------------------------------------------------------------
# 案例 3：CH340C USB 转 UART
# ---------------------------------------------------------------------------
def case_ch340c_usb_uart(chips: dict[str, ChipSpec]) -> CaseSpec:
    u1 = chips["ch340c"]
    u2 = chips["usblc6-2sc6"]
    comps = [
        CaseComp("U1", "chip", "CH340C", "ch340c", (430, 420), (1100, 1400, 0)),
        CaseComp("U2", "chip", "USBLC6-2SC6", "usblc6-2sc6", (160, 620), (2300, 1900, 0)),
        CaseComp("J1", "USB4", "USB_2.0", None, (160, 250), (500, 2000, 90)),
        CaseComp("J2", "HDR2", "UART_2P", None, (800, 420), (2500, 1200, 0)),
        CaseComp("C1", "C", "100nF", None, (680, 620), (1500, 800, 90)),
        CaseComp("C2", "C", "10uF", None, (680, 540), (1700, 800, 90)),
        CaseComp("C3", "C", "100nF", None, (680, 460), (1900, 800, 90)),
    ]
    nets = {
        "VBUS_5V": [("J1", 1), ("U2", 5), ("U1", _pin(u1, "VCC")), ("C1", 1), ("C2", 1)],
        "GND": [("J1", 4), ("U2", 2), ("U1", _pin(u1, "GND")), ("U1", _pin(u1, "R232")),
                ("C1", 2), ("C2", 2), ("C3", 2)],
        "V3": [("U1", _pin(u1, "V3")), ("C3", 1)],
        "USB_DM_IN": [("J1", 2), ("U2", 1)],
        "USB_DM": [("U2", 6), ("U1", _pin(u1, "UD-"))],
        "USB_DP_IN": [("J1", 3), ("U2", 3)],
        "USB_DP": [("U2", 4), ("U1", _pin(u1, "UD+"))],
        "UART_TX": [("U1", _pin(u1, "TXD")), ("J2", 1)],
        "UART_RX": [("U1", _pin(u1, "RXD")), ("J2", 2)],
    }
    return CaseSpec(
        slug="ch340c-usb-uart", title=CASES["ch340c-usb-uart"]["title"],
        description=CASES["ch340c-usb-uart"]["description"],
        comps=comps, nets=nets,
        power_nets={"VBUS_5V": "up", "GND": "down"},
        board_mil=(3200, 2400),
        notes=["[Chip2Lib] CH340C 设计约束卡（摘自规则卡）"],
    )


CASE_BUILDERS = {
    "ch32v203-minimal": case_ch32v203_minimal,
    "esp32-c3-flash": case_esp32_c3_flash,
    "ch340c-usb-uart": case_ch340c_usb_uart,
}


def make_case(slug: str, chips: dict[str, ChipSpec]) -> CaseSpec:
    if slug not in CASE_BUILDERS:
        raise KeyError(f"未知案例 {slug}，可选: {', '.join(CASE_BUILDERS)}")
    return CASE_BUILDERS[slug](chips)