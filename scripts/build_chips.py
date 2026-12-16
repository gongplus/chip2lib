"""生成 chips/*.yaml（12 颗真实芯片基准）。

被抽取的 8 颗走确定性表格抽取流水线（extract.pipeline.run_extract）；
CH340C（4 封装列合并表）与 3 颗图注型器件（2N7002 / AMS1117-3.3 / USBLC6-2SC6）
走人工复核引脚表（每条引脚仍带数据手册页码+原文引用），即「LLM 兜底路径」的人工等价物。

用法::

    python scripts/build_chips.py            # 生成并校验全部 12 颗
    python scripts/build_chips.py ch340c    # 只生成指定芯片
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from chip2lib.check import lint_chip  # noqa: E402
from chip2lib.extract.pipeline import add_ep_pin, make_pin_defs, run_extract  # noqa: E402
from chip2lib.model import (  # noqa: E402
    ChipSpec, Citation, DatasheetRef, OperatingConditions, PackageSpec, PinDef,
)

DS = ROOT / "datasheets"
IDX = json.loads((DS / "index.json").read_text(encoding="utf-8"))


def _dsref(key: str, title: str, pages: int, vendor: str) -> DatasheetRef:
    info = IDX[key]
    pdf = DS / f"{key}.pdf"
    return DatasheetRef(
        file=f"datasheets/{key}.pdf",
        sha256=hashlib.sha256(pdf.read_bytes()).hexdigest(),
        pages=pages,
        title=title,
        url=info.get("pdf_url", ""),
        lcsc=info.get("lcsc", ""),
        vendor=vendor,
    )


def _cite(page: int, quote: str) -> dict:
    return {"page": page, "bbox": None, "quote": quote}


def _curated_pins(rows: list[tuple[int, str, str, str, int, str]]) -> list[dict]:
    out = []
    for num, name, ptype, desc, page, quote in rows:
        out.append({"num": num, "name": name, "type": ptype, "desc": desc, "func": [],
                    "cite": _cite(page, quote or desc)})
    return out


# --------------------------------------------------------------------------- 人工复核引脚表
CH340C_PINS = _curated_pins([
    (1, "GND", "power_in", "Common ground, directly connected to the ground of the USB bus", 3,
     "GND | Power | Common ground, directly connected to the ground of the USB bus"),
    (2, "TXD", "output", "Serial data output (CH340R model is inverted output)", 3,
     "TXD | Output | Serial data output"),
    (3, "RXD", "input", "Serial data input with built-in controllable pull-up and pull-down resistors", 3,
     "RXD | Input | Serial data input with built-in controllable pull-up and pull-down resistors"),
    (4, "V3", "power_in", "3.3V regulator pin: with 5V VCC connect a 0.1uF decoupling capacitor; with 3.3V supply connect V3 to VCC", 3,
     "V3 | Power | When the power supply voltage is 5V, connect an external decoupling capacitor with a capacity of 0.1uF"),
    (5, "UD+", "bidirectional", "USB D+ data line; connect directly without a series resistor", 3,
     "UD+ | USB signal | Connect directly to the D+ data line of the USB bus without a series resistor"),
    (6, "UD-", "bidirectional", "USB D- data line; connect directly without a series resistor", 3,
     "UD- | USB signal | Connect directly to the D- data line of the USB bus without a series resistor"),
    (7, "NC", "no_connect", "CH340C: Empty pin, must be suspended", 3,
     "CH340C: Empty pin, must be suspended"),
    (8, "OUT#", "output", "CH340C: MODEM general output signal, active low; some lots can be switched to second DTR#", 3,
     "OUT# | Output | CH340C: MODEM general output signal, software defined, active low"),
    (9, "CTS#", "input", "MODEM contact input signal, clear to send, active low", 3,
     "CTS# | Input | MODEM contact input signal, clear to send, active low"),
    (10, "DSR#", "input", "MODEM contact input signal, data device ready, active low", 3,
     "DSR# | Input | MODEM contact input signal, data device ready, active low"),
    (11, "RI#", "input", "MODEM contact input signal, ringing indication, active low", 3,
     "RI# | Input | MODEM contact input signal, ringing indication, active low"),
    (12, "DCD#", "input", "MODEM contact input signal, carrier detection, active low", 3,
     "DCD# | Input | MODEM contact input signal, carrier detection"),
    (13, "DTR#", "output", "MODEM contact output signal, data terminal ready, active low", 4,
     "DTR# | Output | MODEM contact output signal, data terminal ready, active low"),
    (14, "RTS#", "output", "MODEM contact output signal, request to send, active low", 4,
     "RTS# | Output | MODEM contact output signal, request to send, active low"),
    (15, "R232", "input", "CH340T/R/G/C: Auxiliary RS232 enable, active high, built-in pull-down", 4,
     "R232 | Input | CH340T/R/G/C: Auxiliary RS232 enable, active high level, built-in pull-down"),
    (16, "VCC", "power_in", "Positive power input, requires an external 0.1uF power decoupling capacitor", 3,
     "VCC | Power | Positive power input terminal, requires an external 0.1uF power decoupling capacitor"),
])

MOS_2N7002_PINS = _curated_pins([
    (1, "G", "input", "GATE", 1, "SOT-23: 1. GATE 2. SOURCE 3. DRAIN"),
    (2, "S", "passive", "SOURCE", 1, "SOT-23: 1. GATE 2. SOURCE 3. DRAIN"),
    (3, "D", "passive", "DRAIN", 1, "SOT-23: 1. GATE 2. SOURCE 3. DRAIN"),
])

AMS1117_PINS = _curated_pins([
    (1, "GND", "power_in", "Ground (fixed version) / Adjust (adjustable version) — 1- Ground/Adjust", 1,
     "1- Ground/Adjust 2- VOUT 3- VIN"),
    (2, "VOUT", "power_out", "Regulated output, 3.3V (2- VOUT)", 1, "1- Ground/Adjust 2- VOUT 3- VIN"),
    (3, "VIN", "power_in", "Input supply (3- VIN)", 1, "1- Ground/Adjust 2- VOUT 3- VIN"),
    (4, "VOUT", "power_out", "TAB IS OUTPUT (internally connected to pin 2)", 1, "TAB IS OUTPUT"),
])

USBLC6_PINS = _curated_pins([
    (1, "I/O1", "bidirectional", "ESD protection data line 1 (flow-through with pin 6)", 1,
     "Figure 1. Functional diagram (top view): 1-6 I/O1, 2 GND, 5 VBUS, 3-4 I/O2"),
    (2, "GND", "power_in", "Ground", 1, "Figure 1. Functional diagram (top view): 2 GND"),
    (3, "I/O2", "bidirectional", "ESD protection data line 2 (flow-through with pin 4)", 1,
     "Figure 1. Functional diagram (top view): 3-4 I/O2"),
    (4, "I/O2", "bidirectional", "ESD protection data line 2 (flow-through with pin 3)", 1,
     "Figure 1. Functional diagram (top view): 3-4 I/O2"),
    (5, "VBUS", "power_in", "VBUS ESD protection / supply rail", 1,
     "Figure 1. Functional diagram (top view): 5 VBUS"),
    (6, "I/O1", "bidirectional", "ESD protection data line 1 (flow-through with pin 1)", 1,
     "Figure 1. Functional diagram (top view): 1-6 I/O1"),
])


# --------------------------------------------------------------------------- 芯片元数据表
def pkg(name, family, pin_count, pitch, body_w, body_l, lead_span=None, lead_width=None,
        lead_length=None, body_h=None, ep_w=None, ep_l=None, density="B", source="", cite=None):
    return PackageSpec(
        name=name, family=family, pin_count=pin_count, pitch=pitch, body_w=body_w, body_l=body_l,
        lead_span=lead_span, lead_width=lead_width, lead_length=lead_length, body_h=body_h,
        ep_w=ep_w, ep_l=ep_l, density=density, source=source,
        cite=Citation(**(cite or {"page": 1})),
    )


CHIPS: dict[str, dict] = {
    "ch32v203c8t6": dict(
        mpn="CH32V203C8T6", manufacturer="WCH 南京沁恒", lcsc="C3001172", category="MCU",
        description="RISC-V MCU (QingKe V4B, 144MHz), 64KB Flash, 20KB SRAM, USB2.0 FS + CAN, LQFP-48",
        vendor="WCH", ds_title="CH32V203 Datasheet V2.8 (WCH)", ds_pages=64,
        package=pkg("LQFP-48", "qfp", 48, 0.5, 7.0, 7.0, 9.0, 0.22, 0.6, 1.6,
                    source="datasheet p62 Fig 5-6 LQFP48 + WCH standard LQFP-48 outline",
                    cite={"page": 62, "quote": "Figure 5-6 LQFP48 package"}),
        extract=dict(package_hint="LQFP-48", expected=48, mpn_hint="CH32V203C8T6"),
        operating=OperatingConditions(vdd_min=2.4, vdd_max=3.6, vdd_nominal=3.3, temp_min=-40, temp_max=85),
        abs_max={}, features=["RISC-V QingKe V4B @144MHz", "64KB Flash / 20KB SRAM", "USB 2.0 FS + CAN + 4xUSART", "2.4-3.6V supply"],
    ),
    "stm32f103rct6": dict(
        mpn="STM32F103RCT6", manufacturer="STMicroelectronics", lcsc="C8323", category="MCU",
        description="ARM Cortex-M3 MCU @72MHz, 256KB Flash, 48KB SRAM, USB/CAN, LQFP-64",
        vendor="ST", ds_title="STM32F103xC/D/E Datasheet DS5792 Rev 13 (ST)", ds_pages=143,
        package=pkg("LQFP-64", "qfp", 64, 0.5, 10.0, 10.0, 12.0, 0.22, 0.6, 1.6,
                    source="datasheet p129 Table 73 LQFP64 10x10mm: D/E=12.00, D1/E1=10.00, b=0.22 typ, A=1.600 max",
                    cite={"page": 129, "quote": "LQFP64 - 10 x 10 mm 64 pin low-profile quad flat package"}),
        extract=dict(package_hint="LQFP-64", expected=64, mpn_hint="STM32F103RCT6"),
        operating=OperatingConditions(vdd_min=2.0, vdd_max=3.6, vdd_nominal=3.3, temp_min=-40, temp_max=85),
        abs_max={}, features=["Cortex-M3 @72MHz", "256KB Flash / 48KB SRAM", "USB + CAN + 3xUSART + 2xSPI + 2xI2C", "VDD 2.0-3.6V"],
    ),
    "stm32f103vet6": dict(
        mpn="STM32F103VET6", manufacturer="STMicroelectronics", lcsc="C8308", category="MCU",
        description="ARM Cortex-M3 MCU @72MHz, 512KB Flash, 64KB SRAM, USB/CAN/FSMC, LQFP-100",
        vendor="ST", ds_title="STM32F103xC/D/E Datasheet DS5792 Rev 13 (ST)", ds_pages=143,
        package=pkg("LQFP-100", "qfp", 100, 0.5, 14.0, 14.0, 16.0, 0.22, 0.6, 1.6,
                    source="datasheet p126 Table 72 LQFP100 14x14mm: D/E=16.00, D1/E1=14.00, b=0.22 typ, A=1.600 max",
                    cite={"page": 126, "quote": "LQFP100 - 14 x 14 mm 100 pin low-profile quad flat package"}),
        extract=dict(package_hint="LQFP-100", expected=100, mpn_hint="STM32F103VET6"),
        operating=OperatingConditions(vdd_min=2.0, vdd_max=3.6, vdd_nominal=3.3, temp_min=-40, temp_max=85),
        abs_max={}, features=["Cortex-M3 @72MHz", "512KB Flash / 64KB SRAM", "FSMC + USB + CAN", "VDD 2.0-3.6V"],
    ),
    "esp32-c3": dict(
        mpn="ESP32-C3", manufacturer="Espressif 乐鑫", lcsc="C2838500", category="Wi-Fi/BLE SoC",
        description="RISC-V single-core Wi-Fi 4 + Bluetooth 5 LE SoC, QFN-32 (5x5), 3.7x3.7 exposed pad",
        vendor="Espressif", ds_title="ESP32-C3 Series Datasheet v1.5 (Espressif)", ds_pages=60,
        package=pkg("QFN-32-EP(5x5)", "qfn", 32, 0.5, 5.0, 5.0, None, 0.25, 0.4, 0.9, 3.7, 3.7,
                    source="datasheet p54 Fig 5-1 QFN32 (5x5mm) + Espressif recommended land (EP 3.7x3.7)",
                    cite={"page": 54, "quote": "Figure 5-1. QFN32 (5x5 mm) Package"}),
        extract=dict(package_hint="QFN-32", expected=32, mpn_hint="ESP32-C3"),
        operating=OperatingConditions(vdd_min=3.0, vdd_max=3.6, vdd_nominal=3.3, temp_min=-40, temp_max=85),
        abs_max={}, features=["RISC-V @160MHz", "Wi-Fi 4 + BLE5", "22 GPIO", "EP must be soldered to GND"],
    ),
    "mpu6050": dict(
        mpn="MPU-6050", manufacturer="TDK InvenSense", lcsc="C24112", category="IMU 六轴传感器",
        description="6-axis MEMS IMU (3-axis gyro + 3-axis accel), I2C, QFN-24 4x4",
        vendor="TDK InvenSense", ds_title="MPU-6000/MPU-6050 Product Specification PS-MPU-6000A-00 Rev 3.4", ds_pages=52,
        package=pkg("QFN-24-EP(4x4)", "qfn", 24, 0.5, 4.0, 4.0, None, 0.25, 0.35, 0.9, 2.7, 2.6,
                    source="datasheet p42 11.3 Pad Dimensions: D/E=4.00, D2=2.70, E2=2.60, e=0.50, b=0.25, L=0.35",
                    cite={"page": 42, "quote": "D 4.00 E 4.00 D2 Exposed Pad Width 2.70 E2 Exposed Pad Length 2.60 e 0.50"}),
        extract=dict(package_hint="QFN-24", expected=24, mpn_hint="MPU-6050"),
        operating=OperatingConditions(vdd_min=2.375, vdd_max=3.46, vdd_nominal=3.3, temp_min=-40, temp_max=85),
        abs_max={}, features=["3-axis gyro + 3-axis accelerometer", "I2C @400kHz", "VDD 2.375-3.46V, VLOGIC 1.71V-VDD", "10,000g shock tolerant"],
    ),
    "w25q64jvssiq": dict(
        mpn="W25Q64JVSSIQ", manufacturer="Winbond 华邦", lcsc="C179171", category="SPI NOR Flash",
        description="64Mbit (8MB) Serial NOR Flash, Quad SPI, SOIC-8 208mil",
        vendor="Winbond", ds_title="W25Q64JV Datasheet (Winbond)", ds_pages=100,
        package=pkg("SOP-8(208mil)", "sop", 8, 1.27, 5.28, 5.28, 7.9, 0.42, 0.65, 1.95,
                    source="datasheet p67 §10.1 SOIC 208-mil package dimensions: D=5.28, E=5.28, e=1.27, H=7.90, L=0.65, b=0.42, A=1.95",
                    cite={"page": 67, "quote": "10.1 Package Dimensions SOIC 208-mil"}),
        extract=dict(package_hint="SOP-8", expected=8, mpn_hint="W25Q64JVSSIQ"),
        operating=OperatingConditions(vdd_min=2.7, vdd_max=3.6, vdd_nominal=3.3, temp_min=-40, temp_max=85),
        abs_max={"VCC": "-0.6 to 4.6 V", "VIO": "-0.6 to VCC+0.4 V"},
        features=["64Mbit SPI NOR Flash", "Quad SPI up to 133MHz", "2.7-3.6V supply"],
    ),
    "w25q64jvzpiq": dict(
        mpn="W25Q64JVZPIQ", manufacturer="Winbond 华邦", lcsc="C2940197", category="SPI NOR Flash",
        description="64Mbit (8MB) Serial NOR Flash, Quad SPI, WSON-8 6x5 with exposed pad",
        vendor="Winbond", ds_title="W25Q64JV Datasheet (Winbond)", ds_pages=100,
        package=pkg("WSON-8-EP(6x5)", "dfn", 8, 1.27, 6.0, 5.0, None, 0.4, 0.6, 0.75, 3.4, 4.3,
                    source="datasheet p68 §10.2 WSON 8-Pad 6x5mm: D=6.00, E=5.00, D2=3.40, E2=4.30, e=1.27, L=0.60, b=0.40, A=0.75",
                    cite={"page": 68, "quote": "10.2 Package Dimensions WSON 8-Pad 6x5mm"}),
        extract=dict(package_hint="WSON-8", expected=8, mpn_hint="W25Q64JVZPIQ"),
        operating=OperatingConditions(vdd_min=2.7, vdd_max=3.6, vdd_nominal=3.3, temp_min=-40, temp_max=85),
        abs_max={"VCC": "-0.6 to 4.6 V"},
        features=["64Mbit SPI NOR Flash, WSON 6x5", "EP not internally connected: float or connect GND", "2.7-3.6V supply"],
        ep_cite={"page": 68, "quote": "Exposed pad is not connected to any internal electrical signals, may be left floating or connected to GND"},
    ),
    "ch340c": dict(
        mpn="CH340C", manufacturer="WCH 南京沁恒", lcsc="C84681", category="USB-UART 桥",
        description="USB to UART bridge with built-in clock (no external crystal), SOP-16",
        vendor="WCH", ds_title="CH340 Datasheet V3C (WCH)", ds_pages=16,
        package=pkg("SOP-16", "sop", 16, 1.27, 9.9, 3.9, 6.0, 0.4, 0.6, 1.55,
                    source="datasheet p2 §3 Package: SOP-16, shaping width 3.9mm (150mil), pin spacing 1.27mm; body 9.9mm, span 6.0mm standard",
                    cite={"page": 2, "quote": "SOP-16 | 3.9mm | 150mil | 1.27mm | 50mil"}),
        curated=CH340C_PINS,
        operating=OperatingConditions(vdd_min=3.3, vdd_max=5.0, vdd_nominal=5.0, temp_min=-20, temp_max=70),
        abs_max={"VCC": "-0.5 to 6.0 V", "VIO": "-0.5 to VCC+0.5 V", "TA": "-20 to 70 °C"},
        features=["USB to UART, built-in clock", "VCC 5V (V3 0.1uF) or 3.3V (V3=VCC)", "No crystal needed"],
    ),
    "2n7002": dict(
        mpn="2N7002", manufacturer="CJ 长电", lcsc="C8545", category="MOSFET N-Channel",
        description="N-channel enhancement mode MOSFET, 60V, 115mA, SOT-23",
        vendor="CJ", ds_title="2N7002 SOT-23 Plastic-Encapsulate MOSFET (CJ)", ds_pages=5,
        package=pkg("SOT-23-3", "sot23", 3, 1.9, 2.9, 1.3, 2.4, 0.4, 0.45, 1.15,
                    source="datasheet p4 SOT-23 outline: D 2.8-3.0, E 1.2-1.4, E1 2.25-2.55, e 1.8-2.0, b 0.3-0.5, A 0.9-1.15",
                    cite={"page": 4, "quote": "SOT-23 Package Outline Dimensions D 2.800 3.000 E 1.200 1.400 E1 2.250 2.550"}),
        curated=MOS_2N7002_PINS,
        operating=None, abs_max={"VDS": "60 V", "VGS": "±20 V", "ID": "115 mA", "PD": "225 mW"},
        features=["N-channel MOSFET", "VDS 60V, ID 115mA", "RDS(on) 5Ω @ VGS=10V"],
    ),
    "ams1117-3.3": dict(
        mpn="AMS1117-3.3", manufacturer="AMS Advanced Monolithic Systems", lcsc="C6186", category="LDO 线性稳压",
        description="1A low-dropout linear regulator, fixed 3.3V output, SOT-223",
        vendor="AMS", ds_title="AMS1117 1A Low Dropout Voltage Regulator Datasheet (AMS)", ds_pages=8,
        package=pkg("SOT-223", "sot223", 4, 2.3, 6.5, 3.5, 7.0, 0.74, 0.9, 1.8,
                    source="datasheet p7 SOT-223: body 6.30-6.71 x 3.30-3.71, span 6.71-7.29, pitch 2.29 nom, pin width 0.64-0.84, height 1.80 max",
                    cite={"page": 7, "quote": "3 LEAD SOT-223 PLASTIC PACKAGE 0.090 (2.29) NOM 0.071 (1.80) MAX"}),
        curated=AMS1117_PINS,
        operating=OperatingConditions(vdd_max=15.0, vdd_nominal=5.0, temp_min=-40, temp_max=125),
        abs_max={"Input Voltage": "15 V", "Operating Junction Temperature": "-40 to 125 °C"},
        features=["1A LDO, fixed 3.3V", "Dropout 1.3V max", "SOT-223 (tab = VOUT)"],
    ),
    "usblc6-2sc6": dict(
        mpn="USBLC6-2SC6", manufacturer="STMicroelectronics", lcsc="C7519", category="ESD 保护",
        description="Very low capacitance ESD protection for USB 2.0 data lines + VBUS, SOT-23-6L",
        vendor="ST", ds_title="USBLC6-2 ESD Protection Datasheet Doc ID 11265 Rev 5 (ST)", ds_pages=14,
        package=pkg("SOT-23-6", "sot23", 6, 0.95, 2.9, 1.6, 2.8, 0.4, 0.55, 1.25,
                    source="datasheet p12 Table 4 SOT23-6L: D 2.80-3.05, E 1.50-1.75, e 0.95, H 2.60-3.00, b 0.35-0.50, A 0.90-1.45",
                    cite={"page": 12, "quote": "Table 4 SOT23-6L dimensions e 0.95 H 2.60 3.00"}),
        curated=USBLC6_PINS,
        operating=OperatingConditions(vdd_nominal=5.0, vdd_max=5.25, temp_min=-40, temp_max=125),
        abs_max={"VPP": "IEC 61000-4-2 ±15 kV (air/contact)", "Tj": "-40 to 125 °C"},
        features=["2 data-line ESD protection + VBUS", "3.5pF max line capacitance", "IEC 61000-4-2 level 4"],
    ),
    "me6211c33m5g-n": dict(
        mpn="ME6211C33M5G-N", manufacturer="Microne 南京微盟", lcsc="C82942", category="LDO 线性稳压",
        description="500mA low-dropout linear regulator, 3.3V fixed output, SOT-23-5",
        vendor="Microne", ds_title="ME6211 Datasheet V14 (Microne)", ds_pages=20,
        package=pkg("SOT-23-5", "sot23", 5, 0.95, 3.0, 1.7, 2.8, 0.35, 0.55, 1.45,
                    source="datasheet p17 SOT23-5: D 2.7-3.10, E1 1.30-1.80, E 2.2-3.2, e 0.95REF, B 0.2-0.5, L 0.1-0.6, A 0.9-1.45",
                    cite={"page": 17, "quote": "SOT23-5 DIM D 2.7 3.10 E1 1.30 1.80 E 2.2 3.2 e 0.95REF"}),
        extract=dict(package_hint="SOT-23-5", expected=5, mpn_hint="ME6211C33M5G-N"),
        operating=OperatingConditions(vdd_min=2.0, vdd_max=6.0, vdd_nominal=3.3, temp_min=-40, temp_max=85),
        abs_max={"VIN": "6.5 V", "IOUT": "600 mA", "VCE": "VSS-0.3 to VIN+0.3 V"},
        features=["500mA LDO, 3.3V fixed", "100mV dropout @100mA", "40uA quiescent current"],
    ),
}


def build_chip(key: str) -> ChipSpec:
    meta = CHIPS[key]
    pins: list[PinDef]
    extracted_by: str
    confidence: float | None
    notes: str
    if "curated" in meta:
        pins = make_pin_defs(meta["curated"])
        extracted_by = "manual-review(LLM-fallback capable)"
        confidence = 0.99
        notes = "图注型/合并单元格表格引脚表：人工复核自数据手册（每条引脚带页码与原文引用）。"
    else:
        ex = meta["extract"]
        r = run_extract(DS / f"{key}.pdf", package_hint=ex["package_hint"], mpn_hint=ex["mpn_hint"],
                        expected_count=ex["expected"], use_llm=False)
        if r.method != "tables":
            raise SystemExit(f"{key}: 表格抽取失败 {r.warnings}")
        pins = make_pin_defs(r.pins)
        extracted_by = "rules+tables(deterministic)"
        confidence = round(r.confidence, 3)
        notes = f"引脚表由确定性表格抽取流水线从 PDF p{r.page} 抽取（{len(pins)} pin）。"
    pins = add_ep_pin(pins, meta["package"])
    # 特殊：EP 引脚的出处说明
    if meta["package"].thermal_pad:
        ep_num = meta["package"].pin_count + 1
        for p in pins:
            if p.num == ep_num:
                if "ep_cite" in meta:
                    ec = meta["ep_cite"]
                    p.cite = Citation(page=ec["page"], quote=ec["quote"])
                if key == "esp32-c3":
                    p.desc = "Exposed thermal pad (EP), must be connected to GND"
                    p.type = "power_in"
                    p.nc = False
                if key == "mpu6050":
                    p.desc = "Exposed pad (D2=2.70, E2=2.60 mm); connect to GND per datasheet"
                    p.type = "power_in"
                    p.nc = False
    chip = ChipSpec(
        mpn=meta["mpn"], manufacturer=meta["manufacturer"], lcsc=meta["lcsc"],
        category=meta["category"], description=meta["description"],
        datasheet=_dsref(key, meta["ds_title"], meta["ds_pages"], meta["vendor"]),
        package=meta["package"], pins=pins,
        operating=meta.get("operating"), abs_max=meta.get("abs_max", {}),
        features=meta.get("features", []), reviewed=True, extracted_by=extracted_by,
        confidence=confidence, notes=notes,
    )
    issues = lint_chip(chip)
    if issues:
        raise SystemExit(f"{key}: lint 失败: " + "; ".join(str(i) for i in issues))
    return chip


def main() -> None:
    out = ROOT / "chips"
    out.mkdir(exist_ok=True)
    only = set(sys.argv[1:])
    for key in CHIPS:
        if only and key not in only:
            continue
        chip = build_chip(key)
        path = chip.save(out / f"{key}.yaml")
        print(f"OK {key:18s} {chip.package.name:16s} pins={len(chip.pins):3d} conf={chip.confidence} "
              f"eps={chip.package.thermal_pad} -> {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()