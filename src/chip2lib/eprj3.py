"""EasyEDA Pro (嘉立创 EDA 专业版) ``.eprj3`` 文件夹工程写入器。

本模块实现 Chip2Lib 所需的 eprj3 本地文件格式子集：

* 记录行语法 ``{"type":...,"ticket":N,"id":"..."}||{body}|``；
* ``SYMBOL`` / ``FOOTPRINT`` / ``DEVICE`` / ``SCH_PAGE`` / ``PCB`` 文档；
* 文件夹工程骨架（``<name>.eprj3`` 索引 + ``sch/`` + ``pcb/`` + ``.ecfg``）。

格式依据（均以真实客户端保存的记录为准）：

* 嘉立创 EDA 专业版 4.1.128 自带 ``lceda-pro doc format`` 格式参考；
* 官方参考工程 ``official-4layer-badge``（4.1.128 保存）中的
  ``P1.esch2`` / ``PCB1.epcb2`` 记录；
* 官方 ``easyeda-eprj3-skill``（MIT）的模板与格式说明
  （``templates/sheet.esch2`` 的 A4 图框文档与 ``templates/pcb.epcb2`` 的
  空白 PCB 主文档已复制到 ``chip2lib/templates/``，见 NOTICE）。

单位约定：原理图坐标 = 10 mil（1 页面单位）；PCB / 封装坐标 = mil（即使
CANVAS 写 ``unit: "mm"`` 也不缩放，这是官方文件的实际行为）。
"""

from __future__ import annotations

import contextvars
import hashlib
import json
import math
import secrets
import time
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any, Iterable

EDIT_VERSION = "2.3.0"
PART_ID = "pid8a0e77bacb214e"
MIL_PER_MM = 39.37007874015748
MM_PER_MIL = 1.0 / MIL_PER_MM


# --------------------------------------------------------------------------- 基础工具
def mm_to_mil(mm: float) -> float:
    return mm * MIL_PER_MM


def mil_to_mm(mil: float) -> float:
    return mil * MM_PER_MIL


def _rotate_xy(x: float, y: float, deg: float) -> tuple[float, float]:
    """原理图坐标系（y 向上）内绕原点逆时针旋转 ``deg`` 度。"""
    d = deg % 360
    if d == 0:
        return x, y
    if d == 90:
        return -y, x
    if d == 180:
        return -x, -y
    if d == 270:
        return y, -x
    r = math.radians(d)
    c, s = math.cos(r), math.sin(r)
    return x * c - y * s, x * s + y * c


class _IdGen:
    """确定性 id 序列：同一 seed 下依次产出可复现的 16/32 位十六进制 id。"""

    def __init__(self, seed: str) -> None:
        self.seed = seed
        self.n = 0

    def next(self, length: int) -> str:
        self.n += 1
        return hashlib.sha1(f"chip2lib-id:{self.seed}:{self.n}".encode("utf-8")).hexdigest()[:length]


_ID_CTX: contextvars.ContextVar[_IdGen | None] = contextvars.ContextVar("chip2lib_ids", default=None)


class deterministic_ids:
    """上下文管理器：进入后所有 ``uuid16()/uuid32()`` 按 seed 有序产出，保证逐字节可复现构建。"""

    def __init__(self, seed: str) -> None:
        self.gen = _IdGen(str(seed))
        self._token = None

    def __enter__(self) -> _IdGen:
        self._token = _ID_CTX.set(self.gen)
        return self.gen

    def __exit__(self, *exc: Any) -> None:
        if self._token is not None:
            _ID_CTX.reset(self._token)


def uuid16() -> str:
    """16 位小写十六进制文档 / 图元 id。"""
    g = _ID_CTX.get()
    return g.next(16) if g is not None else secrets.token_hex(8)


def uuid32() -> str:
    g = _ID_CTX.get()
    return g.next(32) if g is not None else secrets.token_hex(16)


def compact(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def record(type_: str, ticket: int, id_: str | None, body: Any) -> str:
    """一行 eprj3 记录：``head||body|``。``body`` 为 ``None`` 时输出空体。"""
    head: dict[str, Any] = {"type": type_, "ticket": ticket}
    if id_ is not None:
        head["id"] = id_
    body_s = "" if body is None else compact(body)
    return compact(head) + "||" + body_s + "|"


def doc_head(doc_type: str, client: str, doc_uuid: str, ms: int) -> str:
    body = {
        "docType": doc_type,
        "client": client,
        "uuid": doc_uuid,
        "updateTime": ms,
        "version": str(ms),
        "editVersion": EDIT_VERSION,
        "user": {},
    }
    return '{"type":"DOCHEAD"}||' + compact(body) + "|"


def make_source(owner_uuid: str, seed: str | None = None) -> str:
    return f"{seed or uuid32()}|{owner_uuid}"


def _template(name: str) -> str:
    return resources.files("chip2lib.templates").joinpath(name).read_text(encoding="utf-8")


def read_records(text_or_lines: str | Iterable[str]) -> list[tuple[dict, Any]]:
    """把记录流解析为 ``(head, body)`` 列表。"""
    lines = text_or_lines.splitlines() if isinstance(text_or_lines, str) else list(text_or_lines)
    out: list[tuple[dict, Any]] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        head_s, _, rest = line.partition("||")
        head = json.loads(head_s)
        body_s = rest[:-1] if rest.endswith("|") else rest
        body = json.loads(body_s) if body_s else None
        out.append((head, body))
    return out


class LogDoc:
    """单文档记录构造器：自动维护 ticket 与 zIndex。"""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.ticket = 0
        self.z = 0

    def add(self, type_: str, body: Any, id_: str | None = None) -> str:
        self.ticket += 1
        if id_ is None:
            id_ = uuid16()
        self.lines.append(record(type_, self.ticket, id_, body))
        return id_

    def add_elem(self, type_: str, body: dict, id_: str | None = None) -> str:
        """带 zIndex 的图元记录（zIndex 单调递增）。"""
        self.z += 1
        body = {**body, "zIndex": self.z}
        return self.add(type_, body, id_)

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


# --------------------------------------------------------------------------- 符号文档
@dataclass
class SymPin:
    """原理图引脚。

    ``x, y`` 是引脚外端点（接线热点）；``rotation`` 指向器件本体：
    0=左列（向右），180=右列（向左），90=底边（向上），270=顶边（向下）。
    """

    num: str
    name: str
    x: float
    y: float
    rotation: int = 0
    length: float = 10
    etype: str = "Undefined"  # 引脚电气类型（Pin Type）
    show_name: bool = True
    show_number: bool = True


@dataclass
class SymbolSpec:
    uuid: str
    title: str
    pins: list[SymPin]
    bbox: tuple[float, float, float, float]  # (left, bottom, right, top)
    body_rect: tuple[float, float, float, float] | None = None  # (left, top, right, bottom)
    labels: list[dict] = field(default_factory=list)  # 组标题 TEXT：{x,y,value,fontSize?}
    graphics: list[dict] = field(default_factory=list)  # 额外图元（已含 type/body 字段）
    description: str = ""
    tags: list[str] = field(default_factory=list)
    name: str | None = None
    designator: str = "U?"
    doc_type: int = 2
    extra_parts: list["SymbolPart"] = field(default_factory=list)  # 多 Part 时的其余 PART
    pin_ids: dict[str, str] = field(default_factory=dict)  # 引脚编号 → 符号文档内 PIN 图元 id（build 时填充）
    client: str = ""
    ms: int = 0
    source: str = ""


@dataclass
class SymbolPart:
    part_id: str
    title: str
    bbox: tuple[float, float, float, float]
    body_rect: tuple[float, float, float, float]
    pins: list[SymPin]
    labels: list[dict] = field(default_factory=list)


def _pin_attr_positions(p: SymPin) -> dict[str, tuple[float, float, str, int]]:
    """按官方库符号记录的标注偏移，计算 Pin Name / Pin Number 位置。"""
    L = p.length
    if p.rotation == 0:  # 左列：引脚从 (x,y) 向右伸入本体
        inner = p.x + L
        return {
            "name": (inner + 3.7, p.y - 5.915, "LEFT_BOTTOM", 0),
            "num": (inner - 0.5, p.y - 0.915, "RIGHT_BOTTOM", 0),
        }
    if p.rotation == 180:  # 右列：引脚从 (x,y) 向左伸入本体
        inner = p.x - L
        return {
            "name": (inner - 3.7, p.y - 5.915, "RIGHT_BOTTOM", 0),
            "num": (inner + 0.5, p.y - 0.915, "LEFT_BOTTOM", 0),
        }
    if p.rotation == 90:  # 底边：引脚从 (x,y) 向上伸入本体
        inner_y = p.y + L
        return {
            "name": (p.x + 3.0, inner_y + 1.085, "LEFT_BOTTOM", 0),
            "num": (p.x - 1.0, inner_y - 1.415, "RIGHT_BOTTOM", 0),
        }
    # 顶边：引脚从 (x,y) 向下伸入本体
    inner_y = p.y - L
    return {
        "name": (p.x + 2.0, inner_y - 5.615, "LEFT_BOTTOM", 90),
        "num": (p.x - 1.0, inner_y - 1.415, "RIGHT_BOTTOM", 90),
    }


def _emit_symbol_body(b: LogDoc, spec: SymbolSpec) -> None:
    b.lines.append(doc_head("SYMBOL", spec.client, spec.uuid, spec.ms))
    b.add(
        "META",
        {
            "title": spec.title,
            "description": spec.description,
            "tags": spec.tags,
            "docType": spec.doc_type,
            "source": spec.source,
        },
        "META",
    )
    b.add("CANVAS", {"originX": 0, "originY": 0, "yAxisDirection": "up"}, "CANVAS")

    parts: list[SymbolPart] = [
        SymbolPart(
            part_id=PART_ID,
            title="",
            bbox=spec.bbox,
            body_rect=spec.body_rect or (spec.bbox[0], spec.bbox[3], spec.bbox[2], spec.bbox[1]),
            pins=spec.pins,
            labels=spec.labels,
        )
    ] + list(spec.extra_parts)

    for pi, part in enumerate(parts):
        pid = part.part_id if pi == 0 else part.part_id
        b.add("PART", {"BBOX": list(part.bbox), "title": part.title}, pid)
        ctx = {"partId": pid, "groupId": "", "locked": False, "yAxisDirection": "up"}
        left, top, right, bottom = part.body_rect
        b.add_elem(
            "RECT",
            {
                **ctx,
                "dotX1": left,
                "dotY1": top,
                "dotX2": right,
                "dotY2": bottom,
                "radiusX": 0,
                "radiusY": 0,
                "rotation": 0,
                "strokeColor": None,
                "strokeStyle": "SOLID",
                "fillColor": None,
                "strokeWidth": 1,
                "fillStyle": "NONE",
            },
        )
        if pi == 0:
            for g in spec.graphics:
                body = {**ctx, "zIndex": b.z + 1, **g["body"], "partId": pid}
                b.z += 1
                b.add(g["type"], body)
        for lab in part.labels:
            b.add_elem(
                "TEXT",
                {
                    **ctx,
                    "x": lab["x"],
                    "y": lab["y"],
                    "rotation": 0,
                    "color": None,
                    "fontFamily": None,
                    "fontSize": lab.get("fontSize", 8),
                    "fontWeight": None,
                    "italic": None,
                    "underline": None,
                    "align": lab.get("align", "CENTER_MIDDLE"),
                    "value": lab["value"],
                    "fillColor": None,
                },
            )
        for p in part.pins:
            pin_id = b.add_elem(
                "PIN",
                {
                    **ctx,
                    "display": True,
                    "x": p.x,
                    "y": p.y,
                    "length": p.length,
                    "rotation": p.rotation,
                    "color": None,
                    "pinShape": "NONE",
                },
            )
            if pi == 0:
                spec.pin_ids.setdefault(p.num, pin_id)
            pos = _pin_attr_positions(p)
            nx, ny, na, nr = pos["name"]
            mx, my, ma, mr = pos["num"]
            b.add(
                "ATTR",
                {
                    **ctx,
                    "zIndex": b.z + 1,
                    "parentId": pin_id,
                    "key": "Pin Name",
                    "value": p.name or p.num,
                    "keyVisible": False,
                    "valueVisible": bool(p.show_name),
                    "x": nx,
                    "y": ny,
                    "rotation": nr,
                    "color": None,
                    "fillColor": None,
                    "fontFamily": None,
                    "fontSize": 9.72222,
                    "strikeout": False,
                    "underline": False,
                    "italic": False,
                    "fontWeight": False,
                    "align": na,
                    "version": "2.0",
                },
            )
            b.z += 1
            b.add(
                "ATTR",
                {
                    **ctx,
                    "zIndex": b.z + 1,
                    "parentId": pin_id,
                    "key": "Pin Number",
                    "value": str(p.num),
                    "keyVisible": False,
                    "valueVisible": bool(p.show_number),
                    "x": mx,
                    "y": my,
                    "rotation": mr,
                    "color": None,
                    "fillColor": None,
                    "fontFamily": None,
                    "fontSize": 9.72222,
                    "strikeout": False,
                    "underline": False,
                    "italic": False,
                    "fontWeight": False,
                    "align": ma,
                    "version": "2.0",
                },
            )
            b.z += 1
            b.add(
                "ATTR",
                {
                    **ctx,
                    "zIndex": b.z + 1,
                    "parentId": pin_id,
                    "key": "Pin Type",
                    "value": p.etype or "Undefined",
                    "keyVisible": False,
                    "valueVisible": False,
                    "x": p.x,
                    "y": p.y,
                    "rotation": 0,
                    "color": None,
                    "fillColor": None,
                    "fontFamily": None,
                    "fontSize": 6.75,
                    "strikeout": False,
                    "underline": False,
                    "italic": False,
                    "fontWeight": False,
                    "align": "LEFT_BOTTOM",
                    "version": "2.0",
                },
            )
            b.z += 1

    if len(parts) == 1:
        for key, value in (("Name", spec.name if spec.name is not None else spec.title), ("Designator", spec.designator)):
            b.add(
                "ATTR",
                {
                    "partId": PART_ID,
                    "groupId": "",
                    "locked": False,
                    "yAxisDirection": "up",
                    "zIndex": b.z + 1,
                    "parentId": "",
                    "key": key,
                    "value": value,
                    "keyVisible": False,
                    "valueVisible": False,
                    "x": None,
                    "y": None,
                    "rotation": 0,
                    "color": None,
                    "fillColor": None,
                    "fontFamily": None,
                    "fontSize": 6.75,
                    "strikeout": False,
                    "underline": False,
                    "italic": False,
                    "fontWeight": False,
                    "align": "LEFT_BOTTOM",
                    "version": "2.0",
                },
            )
            b.z += 1
    else:
        # 多 Part 符号：每个 PART 携带自己的 Symbol/Designator/Name/Device/Footprint/Multi-Part Group
        for pi, part in enumerate(parts):
            pid = part.part_id
            for key, value in (
                ("Symbol", spec.uuid),
                ("Designator", spec.designator),
                ("Name", None),
                ("Device", ""),
                ("Footprint", ""),
                ("Multi-Part Group", None),
            ):
                b.add(
                    "ATTR",
                    {
                        "partId": pid,
                        "groupId": "",
                        "locked": False,
                        "yAxisDirection": "up",
                        "zIndex": b.z + 1,
                        "parentId": pid,
                        "key": key,
                        "value": value,
                        "keyVisible": False,
                        "valueVisible": False,
                        "x": None,
                        "y": None,
                        "rotation": 0,
                        "color": None,
                        "fillColor": None,
                        "fontFamily": None,
                        "fontSize": None,
                        "strikeout": False,
                        "underline": False,
                        "italic": False,
                        "fontWeight": False,
                        "align": None,
                        "version": "2.0",
                    },
                )
                b.z += 1


def build_symbol_doc(spec: SymbolSpec) -> str:
    b = LogDoc()
    _emit_symbol_body(b, spec)
    return b.text()


def symbol_attr_z(lines: str) -> dict[str, int]:
    """读取符号文档尾部 Name / Designator ATTR 的 zIndex（放置时镜像用）。"""
    out: dict[str, int] = {}
    for head, body in read_records(lines):
        if head.get("type") == "ATTR" and isinstance(body, dict) and body.get("parentId") == "":
            if body.get("key") in ("Name", "Designator"):
                out[body["key"]] = body.get("zIndex", 0)
    if "Name" not in out:
        out.setdefault("Name", 10)
    if "Designator" not in out:
        out.setdefault("Designator", 11)
    return out


# --------------------------------------------------------------------------- 封装文档
@dataclass
class FpPad:
    """封装焊盘（坐标 / 尺寸单位 mil）。

    ``w`` 为焊盘短边（切向），``h`` 为焊盘长边（径向）；``angle=90`` 时焊盘
    旋转 90°，长边沿 X 轴（左右列）；``angle=0`` 时长边沿 Y 轴（上下排）。
    """

    num: str
    x: float
    y: float
    w: float
    h: float
    shape: str = "ROUND_RECT"  # RECT | ROUND_RECT | OVAL | ELLIPSE
    radius: float = 0
    angle: int = 0
    layer: int = 1
    hole: float | None = None
    paste_expansion: float | None = None


@dataclass
class FpGraphic:
    layer: int
    path: list
    width: float = 6
    poly_type: str = "NORMAL"


@dataclass
class FootprintSpec:
    uuid: str
    title: str
    pads: list[FpPad]
    outline: list | None = None  # layer 48 外形 /  courtyard 折线
    graphics: list[FpGraphic] = field(default_factory=list)  # 丝印 / 装配层
    description: str = ""
    tags: list[str] = field(default_factory=list)
    designator: str = "U?"
    client: str = ""
    ms: int = 0
    source: str = ""


def build_footprint_doc(spec: FootprintSpec) -> tuple[str, dict[str, str], dict[str, dict]]:
    """返回 (文档文本, 焊盘号→PAD 图元 id, {Footprint/Designator: {id, z}})。"""
    b = LogDoc()
    b.lines.append(doc_head("FOOTPRINT", spec.client, spec.uuid, spec.ms))
    b.add(
        "META",
        {"title": spec.title, "description": spec.description, "tags": spec.tags, "source": spec.source},
        "META",
    )
    layers = [
        (1, "TOP", "Top Layer", "#FF0000", "#7F0000"),
        (2, "BOTTOM", "Bottom Layer", "#0000FF", "#00007F"),
        (3, "TOP_SILK", "Top Silkscreen Layer", "#FFCC00", "#7F6600"),
        (4, "BOT_SILK", "Bottom Silkscreen Layer", "#66CC33", "#336619"),
        (5, "TOP_SOLDER_MASK", "Top Solder Mask Layer", "#800080", "#400040"),
        (6, "BOT_SOLDER_MASK", "Bottom Solder Mask Layer", "#AA00FF", "#55007F"),
        (7, "TOP_PASTE_MASK", "Top Paste Mask Layer", "#808080", "#404040"),
        (8, "BOT_PASTE_MASK", "Bottom Paste Mask Layer", "#800000", "#400000"),
        (9, "TOP_ASSEMBLY", "Top Assembly Layer", "#33CC99", "#19664C"),
        (10, "BOT_ASSEMBLY", "Bottom Assembly Layer", "#5555FF", "#2A2A7F"),
        (11, "OUTLINE", "Board Outline Layer", "#FF00FF", "#7F007F"),
        (12, "MULTI", "Multi-Layer", "#C0C0C0", "#606060"),
        (13, "DOCUMENT", "Document Layer", "#FFFFFF", "#7F7F7F"),
        (14, "MECHANICAL", "Mechanical Layer", "#F022F0", "#781178"),
        (48, "COMPONENT_SHAPE", "Component Shape Layer", "#00CCCC", "#006666"),
        (49, "COMPONENT_MARKING", "Component Marking Layer", "#66FFCC", "#337F66"),
        (50, "PIN_SOLDERING", "Pin Soldering Layer", "#CC9999", "#664C4C"),
        (51, "PIN_FLOATING", "Pin Floating Layer", "#FF99FF", "#7F4C7F"),
        (52, "COMPONENT_MODEL", "Component Model Layer", "#FFFFFF", "#7F7F7F"),
    ]
    for lid, ltype, lname, active, inactive in layers:
        b.add(
            "LAYER",
            {
                "layerType": ltype,
                "layerName": lname,
                "use": True,
                "show": True,
                "locked": False,
                "activeColor": active,
                "activateTransparency": 1,
                "inactiveColor": inactive,
                "inactiveTransparency": 1,
            },
            f'["LAYER",{lid}]',
        )
    b.add("ACTIVE_LAYER", {"layerId": 1}, "ACTIVE_LAYER")
    b.add(
        "CANVAS",
        {
            "originX": 0,
            "originY": 0,
            "unit": "mm",
            "gridXSize": 10,
            "gridYSize": 10,
            "snapXSize": 0.5,
            "snapYSize": 0.5,
            "gridType": "NONE",
            "multiGridType": "NONE",
            "highlightValue": 0.5,
            "layerBrightness": "NORMAL",
        },
        "CANVAS",
    )

    if spec.outline:
        b.add_elem(
            "POLY",
            {
                "groupId": 0,
                "netName": "",
                "layerId": 48,
                "width": 2,
                "path": spec.outline,
                "locked": False,
                "polyType": "NORMAL",
            },
            "e1",
        )
    ecount = 1 if spec.outline else 0
    for g in spec.graphics:
        ecount += 1
        b.add_elem(
            "POLY",
            {
                "groupId": 0,
                "netName": "",
                "layerId": g.layer,
                "width": g.width,
                "path": g.path,
                "locked": False,
                "polyType": g.poly_type,
            },
            f"e{ecount}",
        )

    pad_ids: dict[str, str] = {}
    for p in spec.pads:
        if p.hole:
            hole = {"holeType": "ROUND", "width": p.hole, "height": p.hole}
            layer = 12
            dp = {"padType": "ELLIPSE", "width": p.w, "height": p.h}
        else:
            hole = {"holeType": "ROUND", "width": 0, "height": 0}
            layer = p.layer
            # 客户端 EPadShapeType 只有 ELLIPSE / RECT / OVAL / POLYGON：
            # 「圆角矩形」= RECT + radius，写 "ROUND_RECT" 会让整个封装加载失败（组件数为 0）。
            shape = "RECT" if p.shape == "ROUND_RECT" else p.shape
            dp = {"padType": shape, "width": p.w, "height": p.h}
            if shape == "RECT":
                dp["radius"] = p.radius
        body = {
            "groupId": 0,
            "netName": "",
            "layerId": layer,
            "num": str(p.num),
            "centerX": round(p.x, 4),
            "centerY": round(p.y, 4),
            "padAngle": 0,
            "hole": hole,
            "defaultPad": dp,
            "specialPad": [],
            "padOffsetX": 0,
            "padOffsetY": 0,
            "relativeAngle": p.angle,
            "plated": True,
            "padType": "NORMAL",
            "topSolderExpansion": None,
            "bottomSolderExpansion": None,
            "topPasteExpansion": p.paste_expansion,
            "bottomPasteExpansion": None,
            "locked": False,
            "zIndex": b.z + 1,
            "connectMode": None,
            "spokeSpace": None,
            "spokeWidth": None,
            "spokeAngle": None,
            "padLen": 0,
        }
        b.z += 1
        ecount += 1
        pid = b.add("PAD", body, f"e{ecount}")
        pad_ids[str(p.num)] = pid

    attr_meta: dict[str, dict] = {}
    for key, value in (("Footprint", spec.title), ("Designator", spec.designator)):
        b.z += 1
        ecount += 1
        aid = b.add(
            "ATTR",
            {
                "groupId": 0,
                "parentId": "",
                "layerId": 3,
                "x": None,
                "y": None,
                "key": key,
                "value": value,
                "keyVisible": False,
                "valueVisible": False,
                "fontFamily": "default",
                "fontSize": 67.5,
                "strokeWidth": 6,
                "bold": False,
                "italic": False,
                "origin": "LEFT_BOTTOM",
                "angle": 0,
                "reverse": False,
                "expansion": 0,
                "mirror": False,
                "locked": False,
                "zIndex": b.z,
            },
            f"e{ecount}",
        )
        attr_meta[key] = {"id": aid, "z": b.z}

    b.add("NET", None, '["NET",""]')
    return b.text(), pad_ids, attr_meta


# --------------------------------------------------------------------------- 器件文档
@dataclass
class DeviceSpec:
    uuid: str
    title: str
    symbol_uuid: str
    symbol_name: str
    footprint_uuid: str | None = None
    footprint_name: str | None = None
    designator: str = "U?"
    description: str = ""
    tags: list[str] = field(default_factory=list)
    extra_attributes: dict[str, Any] = field(default_factory=dict)
    client: str = ""
    ms: int = 0
    source: str = ""


def build_device_doc(spec: DeviceSpec) -> str:
    attrs: dict[str, Any] = {
        "Symbol": spec.symbol_uuid,
        "Designator": spec.designator,
        "Name": spec.title,
        "Description": spec.description,
        "SymbolName": json.dumps({"name": spec.symbol_name, "uuid": spec.symbol_uuid, "source": ""}, ensure_ascii=False),
    }
    if spec.footprint_uuid:
        attrs["Footprint"] = spec.footprint_uuid
        attrs["FootprintName"] = json.dumps(
            {"name": spec.footprint_name or "", "uuid": spec.footprint_uuid, "source": ""}, ensure_ascii=False
        )
    attrs.update(spec.extra_attributes)
    meta = {"title": spec.title, "tags": spec.tags, "source": spec.source, "images": [], "attributes": attrs}
    return "\n".join([doc_head("DEVICE", spec.client, spec.uuid, spec.ms), record("META", 1, "META", meta)]) + "\n"


# --------------------------------------------------------------------------- 电源/端口符号文档
def build_power_symbol_doc(uuid: str, title: str, net: str, style: str, client: str, ms: int, source: str) -> str:
    """电源/地符号（docType 18）。``style='down'`` 为地符号（横杠在下方），否则为电源（横杠在上方）。"""
    down = style == "down"
    b = LogDoc()
    b.lines.append(doc_head("SYMBOL", client, uuid, ms))
    b.add("META", {"title": title, "description": "", "tags": [], "docType": 18, "source": source}, "META")
    name_align = "CENTER_TOP" if down else "CENTER_BOTTOM"
    name_y = -19 if down else 10
    name_z = 3 if down else 9
    gnn_z = 17 if down else 11

    def page_attr(key: str, value: Any, z: int, visible: bool = False) -> None:
        b.add("ATTR", {
            "x": 0, "y": name_y, "rotation": 0, "color": None, "fontFamily": None, "fontSize": None,
            "fontWeight": None, "italic": None, "underline": None, "strikeout": None, "align": name_align,
            "value": value, "keyVisible": None, "valueVisible": visible, "key": key,
            "fillColor": None, "parentId": PART_ID, "zIndex": z, "partId": PART_ID,
        })

    page_attr("Global Net Name", net, gnn_z, False)
    page_attr("Name", net, name_z, (not down))
    b.add("CANVAS", {"originX": 0, "originY": 0, "yAxisDirection": "up"}, "CANVAS")
    b.add("PART", {"BBOX": [-10, 0, 10, -19] if down else [-5, 10, 5, 0], "title": ""}, PART_ID)
    b.add("ATTR", {
        "partId": PART_ID, "groupId": "", "locked": False, "yAxisDirection": "up", "zIndex": 1,
        "parentId": "", "key": "Symbol", "value": title, "keyVisible": False, "valueVisible": False,
        "x": 0, "y": -30 if down else 30, "rotation": 360, "color": None, "fillColor": None,
        "fontFamily": None, "fontSize": 10 if down else None, "strikeout": None, "underline": None,
        "italic": None, "fontWeight": None, "align": None,
    })
    pin_id = b.add_elem("PIN", {
        "partId": PART_ID, "groupId": "", "locked": False, "yAxisDirection": "up", "zIndex": 4 if down else 3,
        "display": True, "x": 0, "y": 0, "length": 10 if down else 5, "rotation": 270 if down else 90,
        "color": None, "pinShape": "NONE",
    })
    pin_nulls = {"color": None, "fillColor": None, "fontFamily": None, "fontSize": None, "strikeout": None,
                 "underline": None, "italic": None, "fontWeight": None, "rotation": 90}
    if down:
        pin_attrs = [
            ("Pin Name", "Pin1", {"x": 0, "y": -10, "align": "RIGHT_MIDDLE"}),
            ("Pin Number", "1", {"x": -1, "y": -10, "align": "LEFT_BOTTOM", "fontFamily": "宋体", "underline": False, "italic": False, "fontWeight": False}),
            ("Pin Type", "IN", {"x": 0, "y": 0, "align": "RIGHT_TOP"}),
        ]
    else:
        pin_attrs = [
            ("Pin Name", "Pin1", {"x": 0, "y": 5, "align": "LEFT_MIDDLE"}),
            ("Pin Number", "1", {"x": 0, "y": 4.5, "align": None}),
            ("Pin Type", "IN", {"x": -14, "y": 2, "align": None}),
        ]
    for i, (key, value, pos) in enumerate(pin_attrs):
        b.add("ATTR", {
            "partId": PART_ID, "groupId": "", "locked": False, "yAxisDirection": "up",
            "zIndex": (5 if down else 4) + i, "parentId": pin_id, "key": key, "value": value,
            "keyVisible": False, "valueVisible": False, **pin_nulls, **pos,
        })
    bars = (
        [[[-10, -10], [10, -10]], [[-1, -19], [1, -19]], [[-4, -16], [4, -16]], [[-7, -13], [7, -13]]]
        if down
        else [[[-5, 10], [5, 10]], [[0, 10], [0, 5]]]
    )
    for i, pts in enumerate(bars):
        b.add_elem("POLY", {
            "partId": PART_ID, "groupId": "", "locked": False, "yAxisDirection": "up",
            "zIndex": (8 if down else 7) + i, "points": [{"x": x, "y": y} for x, y in pts],
            "closed": False, "strokeColor": None, "strokeStyle": None, "fillColor": None,
            "strokeWidth": 1 if down else None, "fillStyle": None,
        })
    return b.text()


def build_power_device_doc(uuid: str, title: str, net: str, symbol_uuid: str, client: str, ms: int, source: str) -> str:
    meta = {
        "title": title, "tags": ["特殊器件", "网络标识"], "source": source, "images": [],
        "attributes": {
            "Symbol": symbol_uuid, "Name": net, "Description": "", "Global Net Name": net,
            "3D Model": "", "3D Model Title": "", "3D Model Transform": "",
            "SymbolName": json.dumps({"name": title, "uuid": symbol_uuid, "source": ""}, ensure_ascii=False),
        },
    }
    return "\n".join([doc_head("DEVICE", client, uuid, ms), record("META", 1, "META", meta)]) + "\n"


def build_port_symbol_doc(uuid: str, title: str, net: str, client: str, ms: int, source: str) -> str:
    """网络端口符号（docType 19）：引脚热点在 (0,0)，本体向 +x 延伸。"""
    b = LogDoc()
    b.lines.append(doc_head("SYMBOL", client, uuid, ms))
    b.add("META", {"title": title, "description": "", "tags": ["特殊器件", "网络标识"], "docType": 19, "source": source}, "META")
    nulls = {
        "rotation": 0, "color": None, "fontFamily": None, "fontSize": None, "fontWeight": None, "italic": None,
        "underline": None, "align": "CENTER_MIDDLE", "fillColor": None, "parentId": PART_ID, "partId": PART_ID,
    }
    b.add("ATTR", {**nulls, "x": 0, "y": 25, "value": net, "keyVisible": None, "valueVisible": False,
                   "key": "Global Net Name", "zIndex": 11})
    b.add("ATTR", {**nulls, "x": 0, "y": 25, "value": net, "keyVisible": None, "valueVisible": True,
                   "key": "Name", "zIndex": 9})
    b.add("CANVAS", {"originX": 0, "originY": 0, "yAxisDirection": "up"}, "CANVAS")
    b.add("PART", {"BBOX": [0, -7, 25, 7], "title": ""}, PART_ID)
    b.add("ATTR", {
        "partId": PART_ID, "groupId": "", "locked": False, "yAxisDirection": "up", "zIndex": 1, "parentId": "",
        "key": "Symbol", "value": title, "keyVisible": False, "valueVisible": False, "x": 0, "y": 30,
        "rotation": 360, "color": None, "fillColor": None, "fontFamily": None, "fontSize": None,
        "strikeout": None, "underline": None, "italic": None, "fontWeight": None, "align": None,
    })
    pin_id = b.add_elem("PIN", {
        "partId": PART_ID, "groupId": "", "locked": False, "yAxisDirection": "up", "zIndex": 3,
        "display": True, "x": 0, "y": 0, "length": 5, "rotation": 0, "color": None, "pinShape": "NONE",
    })
    pin_nulls = {"color": None, "fillColor": None, "fontFamily": None, "fontSize": None, "strikeout": None,
                 "underline": None, "italic": None, "fontWeight": None, "rotation": 0}
    pin_attrs = [
        ("Pin Name", "Pin1", {"x": 2.5, "y": -2, "align": "CENTER_BOTTOM"}),
        ("Pin Number", "1", {"x": 2.5, "y": 2, "align": "CENTER_TOP"}),
        ("Pin Type", "IN", {"x": 0, "y": 0, "align": "CENTER_MIDDLE"}),
    ]
    for i, (key, value, pos) in enumerate(pin_attrs):
        b.add("ATTR", {
            "partId": PART_ID, "groupId": "", "locked": False, "yAxisDirection": "up", "zIndex": 4 + i,
            "parentId": pin_id, "key": key, "value": value, "keyVisible": False, "valueVisible": False,
            **pin_nulls, **pos,
        })
    b.add_elem("RECT", {
        "partId": PART_ID, "groupId": "", "locked": False, "yAxisDirection": "up", "zIndex": 7,
        "dotX1": 5, "dotY1": -7, "dotX2": 25, "dotY2": 7, "radiusX": 0, "radiusY": 0, "rotation": 0,
        "strokeColor": None, "strokeStyle": "SOLID", "fillColor": None, "strokeWidth": 1, "fillStyle": "NONE",
    })
    return b.text()


def build_port_device_doc(uuid: str, title: str, net: str, symbol_uuid: str, client: str, ms: int, source: str) -> str:
    meta = {
        "title": title, "tags": ["特殊器件", "网络标识"], "source": source, "images": [],
        "attributes": {
            "Symbol": symbol_uuid, "Name": net, "Description": "", "Global Net Name": net,
            "3D Model": "", "3D Model Title": "", "3D Model Transform": "",
            "SymbolName": json.dumps({"name": title, "uuid": symbol_uuid, "source": ""}, ensure_ascii=False),
        },
    }
    return "\n".join([doc_head("DEVICE", client, uuid, ms), record("META", 1, "META", meta)]) + "\n"


# --------------------------------------------------------------------------- 原理图图页
def _frame_docs(client: str, ms: int) -> tuple[list[str], str, str]:
    """读取模板中的 A4 图框 SYMBOL / DEVICE 文档记录，并返回 (记录行, 图框符号 uuid, 图框器件 uuid)。"""
    raw = _template("frame_sheet.esch2")
    lines = raw.splitlines()
    docs: list[list[str]] = []
    heads: list[dict] = []
    cur: list[str] = []
    for line in lines:
        if not line.strip():
            continue
        head, _, rest = line.partition("||")
        hj = json.loads(head)
        if hj.get("type") == "DOCHEAD":
            if cur:
                docs.append(cur)
            cur = []
            heads.append(json.loads(rest[:-1] if rest.endswith("|") else rest))
        cur.append(line)
    if cur:
        docs.append(cur)
    frame_sym_lines, frame_dev_lines = docs[0], docs[1]
    sym_uuid = heads[0]["uuid"]
    dev_uuid = heads[1]["uuid"]

    def rewrite(doc_lines: list[str], doc_uuid: str, doc_type: str) -> list[str]:
        out = [doc_head(doc_type, client, doc_uuid, ms)]
        out.extend(doc_lines[1:])
        return out

    return rewrite(frame_sym_lines, sym_uuid, "SYMBOL") + rewrite(frame_dev_lines, dev_uuid, "DEVICE"), sym_uuid, dev_uuid


def frame_uuids() -> tuple[str, str]:
    raw = _template("frame_sheet.esch2")
    heads = []
    for line in raw.splitlines():
        if line.startswith('{"type":"DOCHEAD"}'):
            rest = line.split("||", 1)[1]
            heads.append(json.loads(rest[:-1] if rest.endswith("|") else rest))
    return heads[0]["uuid"], heads[1]["uuid"]


@dataclass
class PageComponent:
    """SCH_PAGE 上放置的普通器件（符号来自本工程 SYMBOL 文档）。"""

    symbol_uuid: str
    device_uuid: str
    device_name: str
    footprint_uuid: str | None
    refdes: str
    x: float
    y: float
    rotation: int = 0
    unique_id: str = "gge1"
    name: str | None = None
    name_pos: tuple[float, float] | None = None
    designator_pos: tuple[float, float] | None = None
    name_z: int = 10
    designator_z: int = 11
    symbol_z: int = 12
    z_index: int = 1
    # NO_CONNECT 标记：(符号引脚图元 id, 引脚局部 x, 引脚局部 y)，由 builder 从 SymbolSpec 生成
    nc_pins: list[tuple[str, float, float]] = field(default_factory=list)


class PageBuilder:
    """构造 ``SCH_PAGE`` 文档（A4 图框 + 放置的器件 + 连线 / 网络标签）。"""

    def __init__(self, sheet_uuid: str, sheet_title: str, schematic_uuid: str, schematic_name: str,
                 board_title: str, project_name: str, date_str: str, client: str, ms: int) -> None:
        self.sheet_uuid = sheet_uuid
        self.sheet_title = sheet_title
        self.schematic_uuid = schematic_uuid
        self.schematic_name = schematic_name
        self.board_title = board_title
        self.project_name = project_name
        self.date_str = date_str
        self.client = client
        self.ms = ms
        self.entries: list[tuple[str, Any]] = []  # (kind, payload)

    # ---- 图元登记 -------------------------------------------------------
    def add_component(self, c: PageComponent) -> None:
        self.entries.append(("component", c))

    def add_text(self, x: float, y: float, value: str, font_size: float = 10, align: str = "LEFT_BOTTOM") -> None:
        self.entries.append(("text", {"x": x, "y": y, "value": value, "fontSize": font_size, "align": align}))

    def add_wire(self, points: list[tuple[float, float]], net: str | None = None) -> None:
        """一条连续折线导线（相邻两点之间各一条 LINE，同一 WIRE 分组）。"""
        self.entries.append(("wire", {"points": points, "net": net}))

    def add_power_flag(self, symbol_uuid: str, device_uuid: str, net: str, x: float, y: float, style: str = "up") -> None:
        self.entries.append(("power", {"symbol_uuid": symbol_uuid, "device_uuid": device_uuid, "net": net, "x": x, "y": y, "style": style}))

    def add_port(self, symbol_uuid: str, device_uuid: str, net: str, x: float, y: float, rotation: int = 0) -> None:
        self.entries.append(("port", {"symbol_uuid": symbol_uuid, "device_uuid": device_uuid, "net": net, "x": x, "y": y, "rotation": rotation}))

    # ---- 记录生成 -------------------------------------------------------
    def build(self) -> str:
        frame_lines, frame_sym_uuid, frame_dev_uuid = _frame_docs(self.client, self.ms)
        # 解析模板 SCH_PAGE 段（第 3 个文档）作为图框基础
        raw = _template("frame_sheet.esch2").splitlines()
        page_start = None
        for i, line in enumerate(raw):
            if line.startswith('{"type":"DOCHEAD"}'):
                rest = line.split("||", 1)[1]
                hj = json.loads(rest[:-1] if rest.endswith("|") else rest)
                if hj.get("docType") == "SCH_PAGE":
                    page_start = i
                    break
        assert page_start is not None
        page_lines = raw[page_start:]
        b = LogDoc()
        b.lines.append(doc_head("SCH_PAGE", self.client, self.sheet_uuid, self.ms))
        max_ticket = 0
        frame_comp_id = None
        for line in page_lines[1:]:
            head_s, _, rest = line.partition("||")
            hj = json.loads(head_s)
            body_s = rest[:-1] if rest.endswith("|") else rest
            body = json.loads(body_s) if body_s else None
            t = hj.get("ticket", 0)
            max_ticket = max(max_ticket, t)
            if hj.get("type") == "META":
                body["title"] = self.sheet_title
                body["schematic"] = self.schematic_uuid
                body["zIndex"] = 1
            if hj.get("type") == "COMPONENT":
                frame_comp_id = hj.get("id")
                body["attrs"]["DeviceName"] = json.dumps(
                    {"uuid": frame_dev_uuid, "name": "Drawing-Symbol_A4", "source": ""}, ensure_ascii=False
                )
            # 去掉模板中可能写死的旧值
            if hj.get("type") == "ATTR" and isinstance(body, dict):
                if body.get("key") == "Symbol" and body.get("value") == frame_sym_uuid:
                    pass
                if body.get("key") in ("@Project Name",) and body.get("parentId") == frame_comp_id:
                    body["value"] = self.project_name
            b.lines.append(record(hj["type"], t, hj.get("id"), body))
        b.ticket = max_ticket
        b.z = 100
        max_z = 100
        # 让新增图元的 zIndex 位于图框之上
        self._next_unique = 1
        for kind, payload in self.entries:
            if kind == "component":
                self._emit_component(b, payload, max_z)
            elif kind == "text":
                b.z = max(b.z, max_z)
                b.add("TEXT", {
                    "x": payload["x"], "y": payload["y"], "rotation": 0, "color": None, "fontFamily": None,
                    "fontSize": payload["fontSize"], "fontWeight": None, "italic": None, "underline": None,
                    "strikeout": False,
                    "align": payload["align"], "value": payload["value"], "fillColor": None,
                    "zIndex": b.z + 1, "groupId": "", "locked": False, "yAxisDirection": "up",
                })
                b.z += 1
            elif kind == "wire":
                self._emit_wire(b, payload)
            elif kind == "power":
                self._emit_power(b, payload)
            elif kind == "port":
                self._emit_port(b, payload)
        return "\n".join(frame_lines + b.lines) + "\n"

    @staticmethod
    def _attr_null(key: str, value: Any, parent_z: int, parent_id: str, over: dict | None = None) -> dict:
        body = {
            "x": None, "y": None, "rotation": None, "color": None, "fontFamily": None,
            "fontSize": None, "fontWeight": None, "italic": None, "underline": None, "align": None,
            "value": value, "keyVisible": None, "valueVisible": None, "key": key,
            "fillColor": None, "parentId": parent_id, "zIndex": parent_z, "yAxisDirection": "up",
        }
        if over:
            body.update(over)
        return body

    @staticmethod
    def _attr_styled(over: dict) -> dict:
        base = {
            "x": None, "y": None, "rotation": 0, "color": None, "fontFamily": None,
            "fontSize": None, "fontWeight": None, "italic": None, "underline": None, "align": None,
            "value": None, "keyVisible": None, "valueVisible": None, "key": None,
            "fillColor": None, "parentId": None, "zIndex": None, "locked": False, "yAxisDirection": "up",
        }
        base.update(over)
        return base

    def _emit_component(self, b: LogDoc, c: PageComponent, _max_z: int) -> None:
        comp_id = uuid16()
        zc = 120 + 5 * getattr(self, "_comp_count", 0)
        self._comp_count = getattr(self, "_comp_count", 0) + 1
        b.add("COMPONENT", {
            "partId": PART_ID,
            "x": c.x, "y": c.y, "rotation": c.rotation, "isMirror": False,
            "attrs": {
                "Footprints": "[]",
                "Devices": "[]",
                "DeviceName": json.dumps({"uuid": c.device_uuid, "name": c.device_name, "source": ""}, ensure_ascii=False),
                "FootprintName": None,
                "pinClass": {},
                "differentialPairClass": {},
                "Symbols": "[]",
            },
            "zIndex": zc,
            "yAxisDirection": "up",
        }, comp_id)
        b.add("ATTR", self._attr_null("Symbol", c.symbol_uuid, c.symbol_z, comp_id))
        b.add("ATTR", self._attr_null("Device", c.device_uuid, -2, comp_id))
        b.add("ATTR", self._attr_null("Unique ID", c.unique_id, -5, comp_id))
        b.add("ATTR", self._attr_null("Footprint", c.footprint_uuid, -1, comp_id))
        b.add("ATTR", self._attr_null("Relevance", "[]", 2, comp_id))
        nx, ny = c.name_pos or (c.x - 40, c.y + 30)
        dx, dy = c.designator_pos or (c.x - 40, c.y + 44)
        b.add("ATTR", self._attr_styled({
            "x": nx, "y": ny, "fontSize": 6.75, "fontWeight": False, "italic": False, "underline": False,
            "value": c.name, "valueVisible": True, "align": "LEFT_BOTTOM", "key": "Name", "parentId": comp_id,
            "zIndex": c.name_z,
        }))
        b.add("ATTR", self._attr_styled({
            "x": dx, "y": dy, "fontSize": 6.75, "fontWeight": False, "italic": False, "underline": False,
            "value": c.refdes, "valueVisible": True, "align": "LEFT_BOTTOM", "key": "Designator",
            "parentId": comp_id, "zIndex": c.designator_z,
        }))
        b.add("ATTR", self._attr_null("Reuse Block", None, 32, comp_id))
        b.add("ATTR", self._attr_null("Group ID", None, 33, comp_id))
        b.add("ATTR", self._attr_null("Channel ID", None, 34, comp_id))
        for elem_id, lx, ly in c.nc_pins:
            px, py = _rotate_xy(lx, ly, c.rotation)
            # 语义与客户端 API sch_PrimitivePin.modify({noConnected:true}) 保存结果一致：
            # x = 页面 x，y = −页面 y；此处补全 schema 必填的通用 ATTR 字段。
            b.add("ATTR", self._attr_null("NO_CONNECT", "yes", 18, f"{comp_id}-{elem_id}", {
                "x": c.x + px, "y": -(c.y + py),
            }))

    def _emit_wire(self, b: LogDoc, w: dict) -> None:
        pts = w["points"]
        if len(pts) < 2:
            return
        wire_id = uuid16()
        b.add("WIRE", {"zIndex": b.z + 1}, wire_id)
        b.z += 1
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            b.add("LINE", {
                "fillColor": None, "fillStyle": None, "strokeColor": None, "strokeStyle": None,
                "strokeWidth": None, "startX": x1, "startY": y1, "endX": x2, "endY": y2,
                "lineGroup": wire_id, "yAxisDirection": "up",
            })
        if w.get("net"):
            # 网络标签挂在导线第一段起点（与官方示例 NET attr 同形）
            b.add("ATTR", self._attr_null("NET", w["net"], 7, wire_id, {
                "keyVisible": False, "valueVisible": True, "x": pts[0][0], "y": pts[0][1],
            }))

    def _emit_power(self, b: LogDoc, p: dict) -> None:
        comp_id = uuid16()
        down = p["style"] == "down"
        zc = 120 + 5 * getattr(self, "_comp_count", 0)
        self._comp_count = getattr(self, "_comp_count", 0) + 1
        b.add("COMPONENT", {
            "partId": PART_ID, "x": p["x"], "y": p["y"], "rotation": 0, "isMirror": False,
            "attrs": {"Footprints": "[]", "Devices": "[]", "DeviceName": None, "FootprintName": None},
            "zIndex": zc, "yAxisDirection": "up",
        }, comp_id)
        b.add("ATTR", self._attr_styled({
            "x": p["x"], "y": p["y"] + (-30 if down else 30), "fontSize": 10 if down else None,
            "value": p["symbol_uuid"], "key": "Symbol", "parentId": comp_id, "zIndex": 1,
        }))
        b.add("ATTR", self._attr_null("Device", p["device_uuid"], 18 if down else 12, comp_id))
        b.add("ATTR", self._attr_null("Relevance", "[]", 0, comp_id))
        name_y = p["y"] - 19 if down else p["y"] + 10
        align = "CENTER_TOP" if down else "CENTER_BOTTOM"
        pos = {"x": p["x"], "y": name_y, "align": align}
        b.add("ATTR", self._attr_null("Name", p["net"], 3 if down else 9, comp_id, pos))
        b.add("ATTR", self._attr_null("Global Net Name", p["net"], 17 if down else 11, comp_id, pos))

    def _emit_port(self, b: LogDoc, p: dict) -> None:
        comp_id = uuid16()
        zc = 120 + 5 * getattr(self, "_comp_count", 0)
        self._comp_count = getattr(self, "_comp_count", 0) + 1
        rot = p.get("rotation", 0)
        if rot == 0:
            name_pos = {"x": p["x"] + 45, "y": p["y"], "align": "LEFT_MIDDLE"}
        elif rot == 180:
            name_pos = {"x": p["x"] - 45, "y": p["y"], "align": "RIGHT_MIDDLE"}
        elif rot == 90:
            name_pos = {"x": p["x"] + 12, "y": p["y"] + 20, "align": "LEFT_MIDDLE"}
        else:
            name_pos = {"x": p["x"] + 12, "y": p["y"] - 20, "align": "LEFT_MIDDLE"}
        b.add("COMPONENT", {
            "partId": PART_ID, "x": p["x"], "y": p["y"], "rotation": rot, "isMirror": False,
            "attrs": {"Footprints": "[]", "Devices": "[]", "DeviceName": None, "FootprintName": None},
            "zIndex": zc, "yAxisDirection": "up",
        }, comp_id)
        b.add("ATTR", self._attr_styled({
            "x": p["x"], "y": p["y"] + 30, "value": p["symbol_uuid"], "key": "Symbol",
            "parentId": comp_id, "zIndex": 1,
        }))
        b.add("ATTR", self._attr_null("Device", p["device_uuid"], 12, comp_id))
        b.add("ATTR", self._attr_null("Relevance", "[]", 0, comp_id))
        b.add("ATTR", self._attr_null("Name", p["net"], 9, comp_id, {"valueVisible": True, "keyVisible": False, "rotation": 0, **name_pos}))
        b.add("ATTR", self._attr_null("Global Net Name", p["net"], 11, comp_id, {"rotation": 0, **name_pos}))


# --------------------------------------------------------------------------- PCB 主文档
@dataclass
class PcbComponent:
    refdes: str
    device_uuid: str
    device_name: str
    footprint_uuid: str
    footprint_name: str
    x: float
    y: float
    angle: float = 0
    pad_nets: dict[str, str] = field(default_factory=dict)
    unique_id: str | None = None


class PcbBuilder:
    """以空白 PCB 模板为底板，写入网表 + 器件实例 + 板框尺寸。"""

    def __init__(self, pcb_uuid: str, title: str, board_uuid: str, client: str, ms: int,
                 board_w_mil: float = 4000, board_h_mil: float = 3000, board_x: float = 0, board_y: float = 0) -> None:
        self.pcb_uuid = pcb_uuid
        self.title = title
        self.board_uuid = board_uuid
        self.client = client
        self.ms = ms
        self.w = board_w_mil
        self.h = board_h_mil
        self.x = board_x
        self.y = board_y
        self.nets: list[str] = []
        self.components: list[tuple[PcbComponent, dict[str, str], dict[str, int]]] = []
        self.extra_records: list[tuple[str, str, Any]] = []  # (type, id, body) 追加在末尾

    def add_component(self, c: PcbComponent, pad_ids: dict[str, str], attr_z: dict[str, int]) -> None:
        self.components.append((c, pad_ids, attr_z))
        for net in c.pad_nets.values():
            if net and net not in self.nets and net != "NC":
                self.nets.append(net)

    def add_string(self, x: float, y: float, text: str, layer: int = 3, size: float = 40) -> None:
        self.extra_records.append(("STRING", uuid16(), {
            "partitionId": "", "groupId": 0, "layerId": layer, "x": x, "y": y, "text": text,
            "fontFamily": "default", "fontSize": size, "strokeWidth": 6, "bold": 0, "italic": 0,
            "origin": "CENTER_MIDDLE", "angle": 0, "reverse": False, "expansion": 0,
            "mirror": layer == 2, "locked": False, "zIndex": -1,
        }))

    def build(self) -> str:
        raw_lines = [l for l in _template("pcb_blank.epcb2").splitlines() if l.strip()]
        recs = read_records(raw_lines)
        # 1) 主文档记录重写
        out: list[str] = [doc_head("PCB", self.client, self.pcb_uuid, self.ms)]
        ticket = 0
        i = 1
        n = len(recs)
        # DOCHEAD 之后到空 NET 之前：META/PRIMITIVE/LAYER/RULE/... 原样保留
        def emit(head: dict, body: Any, force_id: str | None = None) -> None:
            nonlocal ticket
            ticket += 1
            hid = force_id if force_id is not None else head.get("id")
            out.append(record(head["type"], ticket, hid, body))

        while i < n:
            head, body = recs[i]
            if head.get("type") == "META":
                body = {**body, "title": self.title, "board": self.board_uuid}
            if head.get("type") == "POLY" and isinstance(body, dict) and body.get("polyType") == "BOARD_OUTLINE":
                body = {**body, "path": ["R", self.x, self.y + self.h, self.w, self.h, 0, 0]}
            if head.get("type") == "PRIMITIVE" and isinstance(body, dict) and "display" not in body:
                body = {"display": True, **body}
            if head.get("type") == "PREFERENCE" and isinstance(body, dict) and "preferenceConfig" not in body:
                body = {**body, "preferenceConfig": {}}
            if head.get("type") == "NET" and head.get("id") == '["NET",""]':
                emit(head, body)
                # 空 NET 之后、首个 PAD_NET 之前插入具名 NET
                for net in self.nets:
                    ticket += 1
                    out.append(record("NET", ticket, f'["NET",{json.dumps(net, ensure_ascii=False)}]', {
                        "netType": None, "specialColor": None, "retLine": True,
                        "differentialName": None, "isPositiveNet": False, "equalLengthGroupName": None,
                    }))
                i += 1
                continue
            if head.get("type") == "RULE_SELECTOR" and head.get("id") == '["RULE_SELECTOR",["NET",""]]':
                emit(head, body)
                for net in self.nets:
                    ticket += 1
                    out.append(record("RULE_SELECTOR", ticket, f'["RULE_SELECTOR",["NET",{json.dumps(net, ensure_ascii=False)}]]', None))
                i += 1
                continue
            emit(head, body)
            i += 1

        # 2) 器件实例
        gge = 0
        for c, pad_ids, attr_z in self.components:
            comp_id = uuid16()
            gge += 1
            pin_swap: dict[str, dict] = {}
            for pad in c.pad_nets:
                elem = pad_ids.get(str(pad), "")
                net = c.pad_nets[pad]
                ticket += 1
                out.append(record("PAD_NET", ticket, f'["PAD_NET","{comp_id}","{pad}","{elem}"]', {
                    "partitionId": "", "padNet": "" if net in ("", "NC") else net,
                    "padLen": None, "propagationDelay": None, "attrsMap": {},
                }))
                pin_swap[comp_id + elem] = {"pinClass": "", "differentialPairClass": ""}
            ticket += 1
            out.append(record("COMPONENT", ticket, comp_id, {
                "partitionId": "", "groupId": 0, "layerId": 1, "x": c.x, "y": c.y, "angle": c.angle,
                "attrs": {
                    "Reuse Block": "", "Group ID": "", "Channel ID": "",
                    "Unique ID": c.unique_id or f"gge{gge}",
                    "DeviceName": json.dumps({"name": c.device_name, "source": "", "uuid": c.device_uuid}, ensure_ascii=False),
                },
                "locked": False, "zIndex": -1, "pinSwap": False, "pinSwapInfo": pin_swap,
                "footprintPrimitives": True,
            }))

            def pcb_attr(over: dict) -> dict:
                base = {
                    "partitionId": "", "groupID": 0, "parentId": comp_id, "layerId": 3,
                    "x": None, "y": None, "key": None, "value": None,
                    "keyVisible": False, "valueVisible": False, "fontFamily": "default", "fontSize": 45,
                    "strokeWidth": 6, "bold": 0, "italic": 0, "origin": "LEFT_BOTTOM", "angle": 90,
                    "reverse": False, "expansion": 0, "mirror": False, "locked": False,
                    "zIndex": -1, "specialColor": None,
                }
                base.update(over)
                return base

            # Footprint attr 记录 id = compId + footprint 文档里 Footprint attr 的 id
            fp_attr = attr_z.get("Footprint", {"id": uuid16(), "z": 15})
            des_attr = attr_z.get("Designator", {"id": uuid16(), "z": 16})
            ticket += 1
            out.append(record("ATTR", ticket, comp_id + fp_attr["id"], pcb_attr({
                "key": "Footprint", "value": c.footprint_uuid, "zIndex": fp_attr["z"],
            })))
            ticket += 1
            out.append(record("ATTR", ticket, comp_id + des_attr["id"], pcb_attr({
                "x": c.x, "y": c.y + 40, "key": "Designator", "value": c.refdes, "valueVisible": True,
                "zIndex": des_attr["z"],
            })))
            ticket += 1
            out.append(record("ATTR", ticket, comp_id + "e0", pcb_attr({
                "key": "Device", "value": c.device_uuid, "zIndex": -1,
            })))

        # 3) 额外图元（丝印文字等）
        for _type, _id, body in self.extra_records:
            ticket += 1
            out.append(record(_type, ticket, _id, body))

        return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- 工程写盘
@dataclass
class EmbeddedDoc:
    doc_type: str  # SYMBOL / FOOTPRINT / DEVICE / POWER / PORT
    lines: str
    in_pcb: bool = True


def strip_first_line(text: str) -> list[str]:
    return text.splitlines()[1:]


def rewrite_dochead(text: str, client: str, ms: int) -> str:
    lines = text.splitlines()
    if not lines:
        return text
    head_s, _, rest = lines[0].partition("||")
    body = json.loads(rest[:-1] if rest.endswith("|") else rest)
    body["client"] = client
    body["updateTime"] = ms
    body["version"] = str(ms)
    lines[0] = '{"type":"DOCHEAD"}||' + compact(body) + "|"
    return "\n".join(lines) + "\n"


class ProjectWriter:
    """写一个完整的 ``.eprj3`` 文件夹工程。"""

    def __init__(self, out_dir: str | Path, name: str, client: str | None = None,
                 owner_uuid: str | None = None, ms: int | None = None) -> None:
        self.dir = Path(out_dir)
        self.name = name
        fixed = ms is not None
        self.ms = ms if ms is not None else int(time.time() * 1000)

        def _det(tag: str, n: int) -> str:
            # 显式给定 ms 时走确定性构建：同一 (name, ms) 产出逐字节相同的工程
            return hashlib.sha1(f"{name}:{self.ms}:{tag}".encode("utf-8")).hexdigest()[:n]

        self.owner_uuid = owner_uuid or (_det("owner", 32) if fixed else uuid32())
        self.client = client or (_det("client", 16) if fixed else secrets.token_hex(8))
        self.date_str = time.strftime("%Y-%m-%d", time.localtime(self.ms / 1000.0))
        self.time_str = time.strftime("%H:%M:%S", time.localtime(self.ms / 1000.0))
        self.board_uuid = _det("board", 16) if fixed else uuid16()
        self.sch_uuid = _det("sch", 16) if fixed else uuid16()
        self.sheet_uuid = _det("sheet", 16) if fixed else uuid16()
        self.pcb_uuid = _det("pcb", 16) if fixed else uuid16()
        self.source = f"{_det('source', 32) if fixed else uuid32()}|{self.owner_uuid}"
        self.embedded: list[EmbeddedDoc] = []
        self.page_lines: str | None = None
        self.pcb_lines: str | None = None

    # ---- 文档登记 -------------------------------------------------------
    def add_embedded(self, doc_type: str, lines: str, in_pcb: bool = True) -> str:
        """登记需要嵌入容器的文档；``in_pcb=False`` 的文档（电源/端口符号）只进原理图容器。"""
        rewritten = rewrite_dochead(lines, self.client, self.ms)
        self.embedded.append(EmbeddedDoc(doc_type, rewritten, in_pcb))
        return rewritten

    def set_page(self, page_lines: str) -> None:
        self.page_lines = page_lines

    def set_pcb(self, pcb_lines: str) -> None:
        self.pcb_lines = pcb_lines

    def write(self) -> Path:
        def write_lf(path: Path, text: str) -> None:
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)

        self.dir.mkdir(parents=True, exist_ok=True)
        sch_dir = self.dir / "sch" / "Schematic1"
        pcb_dir = self.dir / "pcb"
        sch_dir.mkdir(parents=True, exist_ok=True)
        pcb_dir.mkdir(parents=True, exist_ok=True)

        index = {
            "name": self.name,
            "owner_uuid": self.owner_uuid,
            "creator_uuid": self.owner_uuid,
            "created_at": f"{self.date_str} 10:00:00",
            "updated_at": f"{self.date_str} 10:00:00",
            "modifier_uuid": self.owner_uuid,
            "content": "",
            "archive": False,
            "cbb_project": 0,
            "thumb": "",
            "ticket": 1,
            "g_ticket": 1,
            "boards": [],
            "block_symbol_attrs_groups": {},
            "default_sheet": "",
            "branch_uuid": "",
            "pcb_count": 1,
            "format": "folder",
            "profile": {
                "boards": {self.board_uuid: {"uuid": self.board_uuid, "title": "Board1", "zIndex": 1}},
                "schematics": {
                    self.sch_uuid: {
                        "uuid": self.sch_uuid, "name": "Schematic1", "board": self.board_uuid,
                        "source": "", "version": str(self.ms + 10), "updateTime": self.ms + 10,
                    }
                },
                "sheets": {
                    self.sheet_uuid: {
                        "uuid": self.sheet_uuid, "title": "P1", "schematic_uuid": self.sch_uuid,
                        "zIndex": 1, "source": "", "version": str(self.ms + 20), "updateTime": self.ms + 20,
                    }
                },
                "pcbs": {
                    self.pcb_uuid: {
                        "uuid": self.pcb_uuid, "title": "PCB1", "board": self.board_uuid,
                        "parent_uuid": "", "source": "", "version": str(self.ms + 30), "updateTime": self.ms + 30,
                    }
                },
                "panels": {},
                "blockSymbols": {},
                "owner": {"uuid": self.owner_uuid},
                "simSchematics": {},
                "simulations": {},
            },
            "config": {"defaultSheet": "", "settings": {}},
        }
        write_lf(self.dir / f"{self.name}.eprj3", json.dumps(index, ensure_ascii=False, indent=2) + "\n")

        # .ecfg（V3 形状：DOCHEAD + META + RULE + RULE，沿用模板正文并改写 uuid/client）
        ecfg_raw = _template("schematic.ecfg").splitlines()
        ecfg_out = [doc_head("SCH", self.client, self.sch_uuid, self.ms)]
        for line in ecfg_raw[1:]:
            head_s, _, rest = line.partition("||")
            hj = json.loads(head_s)
            body_s = rest[:-1] if rest.endswith("|") else rest
            body = json.loads(body_s) if body_s else None
            if hj.get("type") == "META" and isinstance(body, dict):
                body["title"] = "Schematic1"
                body["board"] = self.board_uuid
            ecfg_out.append(record(hj["type"], hj.get("ticket", 1), hj.get("id"), body))
        write_lf(sch_dir / "Schematic1.ecfg", "\n".join(ecfg_out) + "\n")
        write_lf(sch_dir / "Schematic1.evar", "")

        # .esch2：嵌入 SYMBOL/DEVICE 文档 + SCH_PAGE
        sch_lines: list[str] = []
        for ed in self.embedded:
            sch_lines.extend(ed.lines.rstrip("\n").splitlines())
        assert self.page_lines is not None, "page not set"
        sch_lines.extend(self.page_lines.rstrip("\n").splitlines())
        write_lf(sch_dir / "P1.esch2", "\n".join(sch_lines) + "\n")

        # .epcb2：嵌入 SYMBOL/FOOTPRINT/DEVICE + PCB 主文档
        pcb_lines: list[str] = []
        for ed in self.embedded:
            if not ed.in_pcb:
                continue
            pcb_lines.extend(ed.lines.rstrip("\n").splitlines())
        assert self.pcb_lines is not None, "pcb not set"
        pcb_lines.extend(self.pcb_lines.rstrip("\n").splitlines())
        write_lf(pcb_dir / "PCB1.epcb2", "\n".join(pcb_lines) + "\n")
        return self.dir