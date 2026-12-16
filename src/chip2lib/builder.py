"""案例工程 / 库工程生成器：把芯片与无源器件组装为可打开的 lceda-pro ``.eprj3`` 工程。

本模块只负责「写盘」：

* :func:`build_case_project` —— 把 :class:`CaseSpec`（器件 + 网络表 + 摆放坐标）写成
  完整工程（原理图页 + PCB 页 + 内嵌 SYMBOL/FOOTPRINT/DEVICE/POWER/PORT 文档）；
* :func:`build_library_project` —— 把一组 :class:`ChipSpec` 写成纯库工程（不含实例）。

布局约定（已由 lceda-pro 4.1.128 实测）：

* 每个器件引脚的导线末端各接一个同名「网络端口」（信号网）或「电源/地标志」
  （电源网），同名端子让同一网络的所有器件引脚互连；配合 NO_CONNECT 记录
  使每个网络器件引脚数 ≥2，ERC 清零。
* 原理图坐标 y 轴向上，引脚热点坐标 = 器件原点 + 符号内局部坐标。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from . import eprj3 as E
from .footprint import build_footprint, FootprintBuild
from .model import ChipSpec
from .rules import RuleCard
from .symbol import build_symbol, SymbolBuild

STUB = 40.0  # 引脚到网络端子的导线长度（原理图单位，10 的整数倍保持网格对齐）
TEMPLATE_DIR = Path(__file__).resolve().parent / "templates" / "symbol_templates"
MIL_PER_MM = 39.37007874015748


def _det_uuid(*seed: Any) -> str:
    return hashlib.sha1(("chip2lib:" + ":".join(str(s) for s in seed)).encode("utf-8")).hexdigest()[:16]


def _rect_path(l: float, b: float, r: float, t: float) -> list:
    return [round(l, 3), round(b, 3), "L", round(r, 3), round(b, 3), round(r, 3), round(t, 3),
            round(l, 3), round(t, 3), round(l, 3), round(b, 3)]


# ---------------------------------------------------------------------------
# 模板读取（easyeda-eprj3-skill 预置符号/封装模板，MIT，见 NOTICE）
# ---------------------------------------------------------------------------
def _load_tpl(name: str) -> dict:
    p = TEMPLATE_DIR / f"{name}.json"
    if not p.exists():
        raise FileNotFoundError(f"缺少符号/封装模板 {p}")
    return json.loads(p.read_text(encoding="utf-8"))


def _tpl_doc(lines_key: str, tpl: dict) -> str:
    lines = tpl.get(lines_key) or []
    return "\n".join(lines).rstrip("\n") + "\n"


def template_symbol_info(tpl: dict) -> dict:
    doc = _tpl_doc("symbolDoc", tpl)
    pins: dict[int, dict] = {}
    raw_pins: dict[str, dict] = {}
    for head, body in E.read_records(doc):
        t = head.get("type")
        if t == "PIN":
            raw_pins[head.get("id") or ""] = body or {}
        elif t == "ATTR" and isinstance(body, dict) and body.get("key") == "Pin Number":
            pid = body.get("parentId")
            if pid in raw_pins:
                pb = raw_pins[pid]
                try:
                    num = int(str(body.get("value")))
                except ValueError:
                    continue
                pins[num] = {"id": pid, "x": pb.get("x", 0), "y": pb.get("y", 0),
                             "rot": pb.get("rotation", 0)}
    return {
        "uuid": tpl["symbolUuid"], "doc": doc, "pins": pins,
        "attr_z": E.symbol_attr_z(doc),
        "title": tpl.get("title") or tpl["name"], "name": tpl["name"],
        "designator": tpl.get("designator", "U?"),
        "description": tpl.get("description", ""),
    }


def template_footprint_info(tpl: dict) -> dict:
    doc = _tpl_doc("footprintDoc", tpl)
    elems = tpl.get("footprintElems") or {}
    pad_ids = {str(p["num"]): p["elemId"] for p in elems.get("pads", [])}
    az = tpl.get("attrZ") or {}
    attr_meta = {
        "Footprint": {"id": elems.get("attrFootprint") or "e15", "z": az.get("footprint", 15)},
        "Designator": {"id": elems.get("attrDesignator") or "e16", "z": az.get("designator", 16)},
    }
    return {
        "uuid": tpl["footprintUuid"], "doc": doc, "pad_ids": pad_ids, "attr_meta": attr_meta,
        "title": tpl.get("title") or tpl["name"], "name": tpl["name"],
        "designator": tpl.get("designator", "U?"),
    }


# ---------------------------------------------------------------------------
# 统一「可放置器件」（BuiltPart）
# ---------------------------------------------------------------------------
@dataclass
class BuiltPart:
    kind: str
    title: str
    designator: str
    symbol_uuid: str
    symbol_doc: str
    symbol_attr_z: dict[str, int]
    pin_pos: dict[int, tuple[float, float, int]] = field(default_factory=dict)
    pin_ids: dict[int, str] = field(default_factory=dict)
    footprint_uuid: str = ""
    footprint_doc: str = ""
    footprint_pad_ids: dict[str, str] = field(default_factory=dict)
    footprint_attr_meta: dict[str, dict] = field(default_factory=dict)
    footprint_name: str = ""
    device_uuid: str = ""
    device_doc: str = ""
    device_title: str = ""
    local_bbox: tuple[float, float, float, float] = (-40.0, -20.0, 40.0, 20.0)
    is_chip: bool = False
    description: str = ""


def _device_doc(uid: str, title: str, symbol_uuid: str, symbol_name: str,
                footprint_uuid: str, footprint_name: str, designator: str,
                description: str, tags: list[str], client: str, ms: int, source: str) -> str:
    spec = E.DeviceSpec(
        uuid=uid, title=title, symbol_uuid=symbol_uuid, symbol_name=symbol_name,
        footprint_uuid=footprint_uuid, footprint_name=footprint_name,
        designator=designator, description=description, tags=tags,
        client=client, ms=ms, source=source,
    )
    return E.build_device_doc(spec)


def part_chip(chip: ChipSpec, *, seed: str, client: str, ms: int, source: str) -> BuiltPart:
    sym: SymbolBuild = build_symbol(chip, uuid=_det_uuid(seed, "sym"), client=client, ms=ms, source=source)
    fp: FootprintBuild = build_footprint(chip, uuid=_det_uuid(seed, "fp"), client=client, ms=ms, source=source)
    dev_uuid = _det_uuid(seed, "dev")
    desc = chip.description or f"{chip.mpn} {chip.category or ''}".strip()
    dev_doc = _device_doc(dev_uuid, chip.mpn, sym.spec.uuid, sym.spec.title,
                          fp.spec.uuid, fp.spec.title, sym.spec.designator,
                          desc, ["Chip2Lib", chip.category or "IC"], client, ms, source)
    return BuiltPart(
        kind="chip", title=chip.mpn, designator=sym.spec.designator,
        symbol_uuid=sym.spec.uuid, symbol_doc=sym.text, symbol_attr_z=E.symbol_attr_z(sym.text),
        pin_pos={int(n): (v[0], v[1], v[2]) for n, v in sym.pin_positions.items()},
        pin_ids={int(n): pid for n, pid in sym.pin_ids.items()},
        footprint_uuid=fp.spec.uuid, footprint_doc=fp.text,
        footprint_pad_ids=fp.pad_ids, footprint_attr_meta=fp.attr_meta,
        footprint_name=fp.spec.title, device_uuid=dev_uuid, device_doc=dev_doc,
        device_title=chip.mpn, local_bbox=sym.spec.bbox, is_chip=True, description=desc,
    )


def part_passive(kind: str, *, seed: str, client: str, ms: int, source: str) -> BuiltPart:
    """kind = ``R`` 或 ``C``，复用预置 RES/CAP 符号 + R0603/C0603 封装模板。"""
    sym_tpl_name, fp_tpl_name = {"R": ("RES", "R0603"), "C": ("CAP", "C0603")}[kind]
    si = template_symbol_info(_load_tpl(sym_tpl_name))
    fi = template_footprint_info(_load_tpl(fp_tpl_name))
    dev_uuid = _det_uuid(seed, "dev")
    dev_doc = _device_doc(dev_uuid, si["title"], si["uuid"], si["name"],
                          fi["uuid"], fi["name"], si["designator"],
                          si["description"] or sym_tpl_name, ["Chip2Lib", "passive"],
                          client, ms, source)
    return BuiltPart(
        kind=kind, title=si["title"], designator=si["designator"],
        symbol_uuid=si["uuid"], symbol_doc=si["doc"], symbol_attr_z=si["attr_z"],
        pin_pos={n: (p["x"], p["y"], p["rot"]) for n, p in si["pins"].items()},
        pin_ids={n: p["id"] for n, p in si["pins"].items()},
        footprint_uuid=fi["uuid"], footprint_doc=fi["doc"],
        footprint_pad_ids=fi["pad_ids"], footprint_attr_meta=fi["attr_meta"],
        footprint_name=fi["name"], device_uuid=dev_uuid, device_doc=dev_doc,
        device_title=si["title"], local_bbox=(-34.0, -14.0, 34.0, 14.0),
        description=si["description"] or sym_tpl_name,
    )


def part_connector(kind: str, *, seed: str, client: str, ms: int, source: str) -> BuiltPart:
    """自绘连接器符号/封装：``USB4``（USB 2.0 四线）与 ``HDR2``（2P 排针）。"""
    if kind == "USB4":
        pins = [
            E.SymPin("1", "VBUS", -50, 10, rotation=0, length=10),
            E.SymPin("4", "GND", -50, -10, rotation=0, length=10),
            E.SymPin("2", "DM", 50, 10, rotation=180, length=10),
            E.SymPin("3", "DP", 50, -10, rotation=180, length=10),
        ]
        body = (-40, 20, 40, -20)
        bbox = (-58, -28, 58, 28)
        pad_specs = [("1", -75, 0), ("2", -25, 0), ("3", 25, 0), ("4", 75, 0)]
        pad_wh = (39.37, 78.74)
        court = (-98, -62, 98, 62)
        silk = [(-92, 48, 92, 48), (-92, -48, 92, -48)]
    elif kind == "HDR2":
        pins = [
            E.SymPin("1", "1", -30, 0, rotation=0, length=10),
            E.SymPin("2", "2", 30, 0, rotation=180, length=10),
        ]
        body = (-20, 10, 20, -10)
        bbox = (-38, -18, 38, 18)
        pad_specs = [("1", -50, 0), ("2", 50, 0)]
        pad_wh = (55.0, 65.0)
        court = (-85, -42, 85, 42)
        silk = [(-78, 34, 78, 34), (-78, -34, 78, -34)]
    else:
        raise ValueError(f"未知连接器类型 {kind}")

    sym_uuid = _det_uuid(seed, "sym")
    sym_spec = E.SymbolSpec(
        uuid=sym_uuid, title=kind, pins=pins, bbox=bbox, body_rect=body,
        labels=[], graphics=[], description=f"{kind} connector",
        tags=["Chip2Lib", "connector"], name=kind, designator="J?",
        client=client, ms=ms, source=source,
    )
    sym_text = E.build_symbol_doc(sym_spec)
    pad_list = [E.FpPad(num=n, x=x, y=y, w=pad_wh[0], h=pad_wh[1], shape="RECT", radius=0, angle=0)
                for n, x, y in pad_specs]
    fp_uuid = _det_uuid(seed, "fp")
    graphics = [E.FpGraphic(layer=3, path=[a, b, "L", c, d], width=6) for a, b, c, d in silk]
    fp_spec = E.FootprintSpec(
        uuid=fp_uuid, title=f"{kind}_Conn", pads=pad_list,
        outline=_rect_path(*court), graphics=graphics,
        description=f"{kind} connector footprint", tags=["Chip2Lib", kind],
        designator="J?", client=client, ms=ms, source=source,
    )
    fp_text, pad_ids, attr_meta = E.build_footprint_doc(fp_spec)
    dev_uuid = _det_uuid(seed, "dev")
    dev_doc = _device_doc(dev_uuid, kind, sym_uuid, kind, fp_uuid, fp_spec.title, "J?",
                          f"{kind} connector", ["Chip2Lib", "connector"], client, ms, source)
    return BuiltPart(
        kind=kind, title=kind, designator="J?",
        symbol_uuid=sym_uuid, symbol_doc=sym_text, symbol_attr_z=E.symbol_attr_z(sym_text),
        pin_pos={int(p.num): (p.x, p.y, p.rotation) for p in pins},
        pin_ids={n: pid for n, pid in sym_spec.pin_ids.items()},
        footprint_uuid=fp_uuid, footprint_doc=fp_text,
        footprint_pad_ids=pad_ids, footprint_attr_meta=attr_meta,
        footprint_name=fp_spec.title, device_uuid=dev_uuid, device_doc=dev_doc,
        device_title=kind, local_bbox=bbox, description=f"{kind} connector",
    )


# ---------------------------------------------------------------------------
# 案例规格
# ---------------------------------------------------------------------------
@dataclass
class CaseComp:
    ref: str
    kind: str  # "chip" | "R" | "C" | "USB4" | "HDR2"
    value: str = ""
    chip_key: str | None = None
    pos: tuple[float, float] = (0.0, 0.0)
    pcb_pos: tuple[float, float, float] = (0.0, 0.0, 0.0)  # x, y, angle（mil）


@dataclass
class CaseSpec:
    slug: str
    title: str
    description: str
    comps: list[CaseComp]
    nets: dict[str, list[tuple[str, int]]]  # net -> [(ref, pin_num)]
    power_nets: dict[str, str] = field(default_factory=dict)  # net -> "up" | "down"
    board_mil: tuple[int, int] = (4000, 3000)
    notes: list[str] = field(default_factory=list)

    def net_of(self) -> dict[tuple[str, int], str]:
        out: dict[tuple[str, int], str] = {}
        for net, pins in self.nets.items():
            for key in pins:
                if key in out and out[key] != net:
                    raise ValueError(f"{self.slug}: 引脚 {key} 同时属于 {out[key]} 与 {net}")
                out[key] = net
        return out


# ---------------------------------------------------------------------------
# 布局与几何自检
# ---------------------------------------------------------------------------
def _pin_abs(comp: CaseComp, part: BuiltPart, num: int) -> tuple[float, float, int]:
    lx, ly, rot = part.pin_pos[num]
    x, y = comp.pos
    dx, dy = E._rotate_xy(lx, ly, 0)
    return round(x + dx, 3), round(y + dy, 3), rot


def _stub_end(ax: float, ay: float, lx: float) -> tuple[float, float, int]:
    """返回 (末端 x, 末端 y, 端子旋转)；引脚在左半用端口朝左(180)，右半朝右(0)。"""
    if lx < 0:
        return round(ax - STUB, 3), ay, 180
    return round(ax + STUB, 3), ay, 0


def validate_case_layout(case: CaseSpec, parts: dict[str, BuiltPart]) -> list[str]:
    """检查导线末端/端子不重合、不落到其它引脚或导线段上（避免意外短路）。"""
    issues: list[str] = []
    pin_points: dict[tuple[float, float], str] = {}
    stubs: list[tuple[str, tuple[float, float], tuple[float, float]]] = []
    for comp in case.comps:
        part = parts[comp.ref]
        for num in part.pin_pos:
            ax, ay, _ = _pin_abs(comp, part, num)
            key = (ax, ay)
            if key in pin_points:
                issues.append(f"引脚热点重合 {comp.ref}.{num} 与 {pin_points[key]} @ {key}")
            pin_points[key] = f"{comp.ref}.{num}"
            lx = part.pin_pos[num][0]
            ex, ey, _ = _stub_end(ax, ay, lx)
            stubs.append((f"{comp.ref}.{num}", (ax, ay), (ex, ey)))
    ends: dict[tuple[float, float], str] = {}
    for name, a, b in stubs:
        if b in ends:
            issues.append(f"导线末端重合 {name} 与 {ends[b]} @ {b}")
        ends[b] = name
        if b in pin_points and pin_points[b] != name:
            issues.append(f"导线末端 {name} 落在其它引脚 {pin_points[b]} 上 @ {b}")
    for name, a, b in stubs:
        for other, c, d in stubs:
            if other == name:
                continue
            if abs(a[1] - c[1]) < 1e-6 and abs(c[1] - d[1]) < 1e-6:
                lo, hi = sorted((c[0], d[0]))
                if lo - 1e-6 <= b[0] <= hi + 1e-6 and not (b[0] == a[0]):
                    issues.append(f"导线末端 {name}{b} 落在 {other} 导线段上")
    return issues


# ---------------------------------------------------------------------------
# 工程写盘
# ---------------------------------------------------------------------------
class _ProjectEmitter:
    """把 BuiltPart 文档去重后登记到 ProjectWriter，并缓存其原理图 z 序。"""

    def __init__(self, pw: E.ProjectWriter, source: str) -> None:
        self.pw = pw
        self.source = source
        self._seen: set[str] = set()

    def add(self, part: BuiltPart) -> None:
        if part.symbol_uuid in self._seen:
            return
        self._seen.add(part.symbol_uuid)
        self.pw.add_embedded("SYMBOL", part.symbol_doc)
        self.pw.add_embedded("FOOTPRINT", part.footprint_doc)
        self.pw.add_embedded("DEVICE", part.device_doc)


def _emit_terminal_templates(pw: E.ProjectWriter) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for key, name, kind in (("GND", "GND", "POWER"), ("VCC", "VCC", "POWER"), ("PORT", "PORT_BI", "PORT")):
        tpl = _load_tpl(name)
        sym_key = "powerSymbolDoc" if "powerSymbolDoc" in tpl else "portSymbolDoc"
        dev_key = "powerDeviceDoc" if "powerDeviceDoc" in tpl else "portDeviceDoc"
        symdoc = _tpl_doc(sym_key, tpl)
        devdoc = _tpl_doc(dev_key, tpl)
        pw.add_embedded(kind, symdoc, in_pcb=False)
        pw.add_embedded(kind, devdoc, in_pcb=False)
        out[key] = tpl
    return out


def _notes_lines(notes: Iterable[str] | None, card: RuleCard | None, max_lines: int = 10) -> list[str]:
    lines = [n for n in (notes or []) if n.strip()]
    if card is not None:
        cl = card.note_lines(max_rules=max_lines)
        if lines and cl and cl[0].startswith("[Chip2Lib]"):
            cl = cl[1:]
        lines.extend(cl)
    return lines[:max_lines]


def build_case_project(case: CaseSpec, chips: dict[str, ChipSpec], out_dir: str | Path, *,
                       notes: RuleCard | None = None, ms: int | None = None) -> dict:
    """写出一个完整案例工程；返回构建报告（路径、器件数、网络数、NC 数、自检结果）。

    给定 ``ms``（时间戳）时进入确定性构建：同一输入 + 同一 ``ms`` 产出逐字节相同的工程目录。
    """
    if ms is None:
        return _build_case_project(case, chips, out_dir, notes=notes, ms=None)
    with E.deterministic_ids(f"case:{case.slug}:{ms}"):
        return _build_case_project(case, chips, out_dir, notes=notes, ms=ms)


def _build_case_project(case: CaseSpec, chips: dict[str, ChipSpec], out_dir: str | Path, *,
                        notes: RuleCard | None = None, ms: int | None = None) -> dict:
    """写出一个完整案例工程；返回构建报告（路径、器件数、网络数、NC 数、自检结果）。"""
    out_dir = Path(out_dir)
    pw = E.ProjectWriter(out_dir, case.slug, ms=ms)
    client, ms_ = pw.client, pw.ms
    source = pw.source

    # 1) 器件库文档
    parts: dict[str, BuiltPart] = {}
    emitter = _ProjectEmitter(pw, source)
    for comp in case.comps:
        if comp.kind == "chip":
            if not comp.chip_key or comp.chip_key not in chips:
                raise KeyError(f"{case.slug}: 未知芯片 {comp.chip_key}")
            part = part_chip(chips[comp.chip_key], seed=f"{case.slug}:{comp.ref}",
                             client=client, ms=ms_, source=source)
        elif comp.kind in ("R", "C"):
            part = part_passive(comp.kind, seed=f"passive:{comp.kind}",
                                client=client, ms=ms_, source=source)
        elif comp.kind in ("USB4", "HDR2"):
            part = part_connector(comp.kind, seed=f"connector:{comp.kind}",
                                  client=client, ms=ms_, source=source)
        else:
            raise ValueError(f"{case.slug}: 未知器件类型 {comp.kind}")
        parts[comp.ref] = part
        emitter.add(part)

    tpl = _emit_terminal_templates(pw)

    layout_issues = validate_case_layout(case, parts)
    pin_to_net = case.net_of()

    # 网络合法性：引用的引脚必须存在
    for net, pins in case.nets.items():
        for ref, num in pins:
            if ref not in parts:
                raise KeyError(f"{case.slug}: 网络 {net} 引用了不存在的器件 {ref}")
            if num not in parts[ref].pin_pos:
                raise KeyError(f"{case.slug}: 网络 {net} 引用了 {ref} 不存在的引脚 {num}")

    # 2) 原理图页
    pg = E.PageBuilder(pw.sheet_uuid, "P1", pw.sch_uuid, "Schematic1", "Board1",
                       case.title, pw.date_str, client, ms_)
    seq = 0
    comp_id_seq: dict[str, str] = {}
    nc_count = 0
    for comp in case.comps:
        seq += 1
        gid = f"gge{seq}"
        comp_id_seq[comp.ref] = gid
        part = parts[comp.ref]
        cx, cy = comp.pos
        minx, miny, maxx, maxy = part.local_bbox
        nc_pins: list[tuple[str, float, float]] = []
        for num in sorted(part.pin_pos):
            if (comp.ref, num) in pin_to_net:
                continue
            lx, ly, _ = part.pin_pos[num]
            pid = part.pin_ids.get(num)
            if pid:
                nc_pins.append((pid, lx, ly))
                nc_count += 1
        name = comp.value or part.device_title
        if comp.kind == "chip":
            name_pos = (cx + minx + 10, cy + miny - 24)
            des_pos = (cx + minx + 10, cy + miny - 12)
        else:
            name_pos = (cx - 16, cy + maxy + 8)
            des_pos = (cx - 16, cy + miny - 14)
        pg.add_component(E.PageComponent(
            symbol_uuid=part.symbol_uuid, device_uuid=part.device_uuid,
            device_name=part.device_title, footprint_uuid=part.footprint_uuid,
            refdes=comp.ref, x=cx, y=cy, name=name,
            name_z=part.symbol_attr_z.get("Name", 10),
            designator_z=part.symbol_attr_z.get("Designator", 11),
            symbol_z=part.symbol_attr_z.get("Designator", 11) + 1,
            name_pos=name_pos, designator_pos=des_pos,
            unique_id=gid, nc_pins=nc_pins,
        ))

    # 3) 导线 + 同名端子（每个器件引脚一条 stub + 一个端口/电源标志）
    terminal_count = 0
    for net, pins in case.nets.items():
        style = case.power_nets.get(net)
        for ref, num in pins:
            comp = next(c for c in case.comps if c.ref == ref)
            part = parts[ref]
            ax, ay, _ = _pin_abs(comp, part, num)
            lx = part.pin_pos[num][0]
            ex, ey, rot = _stub_end(ax, ay, lx)
            pg.add_wire([(ax, ay), (ex, ey)])
            if style:
                t = tpl["GND"] if style == "down" else tpl["VCC"]
                pg.add_power_flag(t["symbolUuid"], t["deviceUuid"], net, ex, ey, style=style)
            else:
                pg.add_port(tpl["PORT"]["symbolUuid"], tpl["PORT"]["deviceUuid"], net, ex, ey, rotation=rot)
            terminal_count += 1

    # 设计约束注记（写在原理图左下空白区）
    note_lines = _notes_lines(case.notes, notes)
    if note_lines:
        ny = 200.0
        for line in note_lines:
            pg.add_text(310.0, ny, line, font_size=6.5)
            ny -= 12.0

    pw.set_page(pg.build())

    # 4) PCB 页
    pcb = E.PcbBuilder(pw.pcb_uuid, "PCB1", pw.board_uuid, client, ms_,
                       board_w_mil=case.board_mil[0], board_h_mil=case.board_mil[1])
    pcb_meta: dict[str, dict] = {}
    for idx, comp in enumerate(case.comps, start=1):
        part = parts[comp.ref]
        px, py, angle = comp.pcb_pos
        pad_nets: dict[str, str] = {}
        for num in sorted(part.pin_pos):
            net = pin_to_net.get((comp.ref, num))
            if net:
                pad_nets[str(num)] = net
        pcb.add_component(
            E.PcbComponent(refdes=comp.ref, device_uuid=part.device_uuid, device_name=part.device_title,
                           footprint_uuid=part.footprint_uuid, footprint_name=part.footprint_name,
                           x=px, y=py, angle=angle, pad_nets=pad_nets, unique_id=f"gge{idx}"),
            part.footprint_pad_ids, part.footprint_attr_meta,
        )
        pcb_meta[comp.ref] = {"x": px, "y": py, "pads": len(part.footprint_pad_ids), "nets": len(pad_nets)}
    pcb.add_string(case.board_mil[0] / 2.0, 120.0, f"Chip2Lib {case.slug}", layer=3, size=50)
    pw.set_pcb(pcb.build())
    path = pw.write()

    return {
        "slug": case.slug,
        "title": case.title,
        "path": str(path),
        "components": len(case.comps),
        "nets": len(case.nets),
        "terminals": terminal_count,
        "nc_pins": nc_count,
        "layout_issues": layout_issues,
        "pcb": pcb_meta,
    }


def build_library_project(out_dir: str | Path, chips: list[ChipSpec], *,
                          name: str = "chip2lib_Library", notes: list[str] | None = None,
                          ms: int | None = None) -> dict:
    """把所有芯片的 SYMBOL/FOOTPRINT/DEVICE 写入一个可直接打开的库工程。"""
    if ms is None:
        return _build_library_project(out_dir, chips, name=name, notes=notes, ms=None)
    with E.deterministic_ids(f"lib:{name}:{ms}"):
        return _build_library_project(out_dir, chips, name=name, notes=notes, ms=ms)


def _build_library_project(out_dir: str | Path, chips: list[ChipSpec], *,
                           name: str = "chip2lib_Library", notes: list[str] | None = None,
                           ms: int | None = None) -> dict:
    out_dir = Path(out_dir)
    pw = E.ProjectWriter(out_dir, name, ms=ms)
    client, ms_ = pw.client, pw.ms
    source = pw.source
    emitter = _ProjectEmitter(pw, source)
    lines: list[str] = [
        f"Chip2Lib 芯库 — {len(chips)} 颗真实芯片器件库",
        "每颗芯片含：数据手册溯源引脚表 + 符号 + IPC-7351B 封装 + 规则卡",
        "",
    ]
    for c in chips:
        part = part_chip(c, seed=f"lib:{c.mpn}", client=client, ms=ms_, source=source)
        emitter.add(part)
        lines.append(f"{c.mpn} | {c.package.name} | {len(c.pins)} pin | {c.manufacturer}")
    pg = E.PageBuilder(pw.sheet_uuid, "P1", pw.sch_uuid, "Schematic1", "Board1",
                       name, pw.date_str, client, ms_)
    y = 700.0
    for i, line in enumerate(lines[:40]):
        pg.add_text(120.0, y - i * 14.0, line, font_size=9 if i == 0 else 7)
    for i, n in enumerate(notes or []):
        pg.add_text(120.0, y - (len(lines[:40]) + 2 + i) * 14.0, n, font_size=6.5)
    pw.set_page(pg.build())
    pcb = E.PcbBuilder(pw.pcb_uuid, "PCB1", pw.board_uuid, client, ms_, board_w_mil=4000, board_h_mil=3000)
    pcb.add_string(2000.0, 1500.0, "Chip2Lib Library", layer=3, size=80)
    pw.set_pcb(pcb.build())
    path = pw.write()
    return {"name": name, "path": str(path), "chips": [c.mpn for c in chips]}