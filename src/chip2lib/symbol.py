"""芯片卡 → 原理图符号（lceda-pro .eprj3 SYMBOL 文档）。

布局规则（确定性、可检验）：
- 左列：电源（power_in / power_out / 电源类 passive）、复位/启动/时钟等控制脚、输入脚；
- 右列：双向（IO）、输出、开漏/开射、空脚（NC）与未分类脚；
- 间距 10（100mil 网格），引脚长 10，本体半宽 40；
- 引脚电气类型（Pin Type）保守取 ``IN``（仅输入/电源输入）或 ``Undefined``
  （easyeda-eprj3-skill 实测客户端只稳定识别这两种枚举）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .eprj3 import SymPin, SymbolSpec, build_symbol_doc, uuid16
from .model import ChipSpec, PinDef

PIN_PITCH = 10.0
PIN_LEN = 10.0
BODY_HALF_W = 40.0
BODY_MARGIN_Y = 10.0
BBOX_MARGIN = 8.0

_CTRL_NAME = re.compile(
    r"^(?:NRST|RST|RST#|RESET|RESET#|RESET_N|N_RESET|CHIP_EN|EN|ENABLE|BOOT0|BOOT1|BOOT|"
    r"OSC_IN|OSC_OUT|OSC32_IN|OSC32_OUT|XI|XO|XTAL|XTAL_P|XTAL_N|CLK|CLKIN|CLKOUT)$", re.I
)
_POWER_PASSIVE = re.compile(r"^(?:VDD|VCC|VSS|GND|AVDD|DVDD|VBAT|VBUS|VIN|VREF|EP)[A-Z0-9_]*$", re.I)


def etype_for(pin: PinDef) -> str:
    """EasyEDA Pin Type 保守映射：只使用 IN / Undefined。"""
    if pin.type in ("input", "power_in"):
        return "IN"
    return "Undefined"


def designator_for(chip: ChipSpec) -> str:
    mpn = chip.mpn.upper()
    cat = (chip.category or "").lower()
    if mpn.startswith(("2N", "MMBT", "BC8", "S8050", "AO3")) or any(
        k in cat for k in ("mosfet", "transistor", "bjt", "二极管", "三极管")
    ):
        return "Q?"
    if chip.package.family == "sot223" or any(k in cat for k in ("ldo", "regulator", "稳压")):
        return "U?"
    return "U?"


def _group_pin(pin: PinDef) -> str:
    """左列还是右列：'L' / 'R'。"""
    nm = (pin.name or "").upper()
    if pin.type in ("power_in", "power_out"):
        return "L"
    if pin.type == "passive" and _POWER_PASSIVE.match(nm):
        return "L"
    if pin.type == "input":
        return "L"
    if pin.type == "passive" and _CTRL_NAME.match(nm):
        return "L"
    return "R"


@dataclass
class SymbolBuild:
    spec: SymbolSpec
    text: str = ""
    pin_positions: dict[int, tuple[float, float, int]] = field(default_factory=dict)  # num -> (x, y, rotation)

    @property
    def pin_ids(self) -> dict[str, str]:
        return self.spec.pin_ids


def layout_pins(chip: ChipSpec) -> tuple[list[PinDef], list[PinDef]]:
    pins = sorted(chip.pins, key=lambda p: p.num)
    left = [p for p in pins if _group_pin(p) == "L"]
    right = [p for p in pins if _group_pin(p) == "R"]

    # 排序：左列 电源 → 控制 → 输入；右列 双向 → 输出 → 其它 → NC（NC 靠下）
    def lkey(p: PinDef):
        grp = 0 if p.type in ("power_in", "power_out") or (p.type == "passive" and _POWER_PASSIVE.match(p.name or "")) else (
            1 if _CTRL_NAME.match(p.name or "") else 2)
        return (grp, p.num)

    def rkey(p: PinDef):
        grp = {"bidirectional": 0, "output": 1, "open_collector": 2, "open_emitter": 2,
               "passive": 3, "unspecified": 4, "no_connect": 5}.get(p.type, 4)
        return (grp, p.num)

    left.sort(key=lkey)
    right.sort(key=rkey)

    # 均衡两列：仅在非电源脚里搬移，避免一边空列
    n = len(pins)
    if not left and n > 1:
        left = right[: n // 2]
        right = right[n // 2:]
    elif not right and n > 1:
        left, right = left[: n // 2], left[n // 2:]
    moves = 0
    while len(left) - len(right) > max(2, n // 4) and moves < n:
        # 从 left 末尾（非电源）搬到 right 头部
        idx = next((i for i in range(len(left) - 1, -1, -1)
                    if left[i].type not in ("power_in", "power_out")), None)
        if idx is None:
            break
        right.insert(0, left.pop(idx))
        moves += 1
    moves = 0
    while len(right) - len(left) > max(2, n // 4) and moves < n:
        # 从 right 末尾（跳过 NC）搬到 left 末尾
        idx = next((i for i in range(len(right) - 1, -1, -1)
                    if right[i].type != "no_connect"), None)
        if idx is None:
            break
        left.append(right.pop(idx))
        moves += 1
    return left, right


def build_symbol(chip: ChipSpec, *, uuid: str | None = None, client: str = "",
                 ms: int = 0, source: str = "", name: str | None = None) -> SymbolBuild:
    left, right = layout_pins(chip)
    pins: list[SymPin] = []
    positions: dict[int, tuple[float, float, int]] = {}

    def place(col: list[PinDef], side: str) -> None:
        cnt = len(col)
        top = (cnt - 1) * PIN_PITCH / 2.0
        for i, p in enumerate(col):
            y = round(top - i * PIN_PITCH, 3)
            if side == "L":
                x = -BODY_HALF_W - PIN_LEN
                rot = 0
            else:
                x = BODY_HALF_W + PIN_LEN
                rot = 180
            pins.append(SymPin(num=str(p.num), name=p.name or str(p.num), x=x, y=y,
                               rotation=rot, length=PIN_LEN, etype=etype_for(p)))
            positions[p.num] = (x, y, rot)

    place(left, "L")
    place(right, "R")
    pins.sort(key=lambda sp: int(sp.num))

    ys = [sp.y for sp in pins] or [0.0]
    ymax, ymin = max(ys), min(ys)
    body_top = round(ymax + BODY_MARGIN_Y, 3) if len(pins) else BODY_MARGIN_Y
    body_bottom = round(ymin - BODY_MARGIN_Y, 3) if len(pins) else -BODY_MARGIN_Y
    # 保持本体至少 60 高，避免小器件（3 脚）符号过扁
    mid = (body_top + body_bottom) / 2.0
    if body_top - body_bottom < 60.0:
        body_top, body_bottom = round(mid + 30.0, 3), round(mid - 30.0, 3)
    body_rect = (-BODY_HALF_W, body_top, BODY_HALF_W, body_bottom)
    bbox = (-BODY_HALF_W - PIN_LEN - BBOX_MARGIN, round(body_bottom - BBOX_MARGIN, 3),
            BODY_HALF_W + PIN_LEN + BBOX_MARGIN, round(body_top + BBOX_MARGIN, 3))

    spec = SymbolSpec(
        uuid=uuid or uuid16(),
        title=name or chip.mpn,
        pins=pins,
        bbox=bbox,
        body_rect=body_rect,
        labels=[],
        graphics=[],
        description=(chip.description or f"{chip.mpn} {chip.category}")[:240],
        tags=["Chip2Lib", chip.category or "IC"],
        name=name or chip.mpn,
        designator=designator_for(chip),
        doc_type=2,
        client=client,
        ms=ms,
        source=source,
    )
    text = build_symbol_doc(spec)
    return SymbolBuild(spec=spec, text=text, pin_positions=positions)