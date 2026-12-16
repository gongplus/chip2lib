"""焊盘图形（mm）→ lceda-pro .eprj3 FOOTPRINT 文档（mil）。

输出遵循官方库（立创系统库）实测记录形态：
- 上下排（长边沿 Y）焊盘：``width``=短边、``height``=长边、``relativeAngle``=90；
- 左右列（长边沿 X）焊盘：``width``=长边、``height``=短边、``relativeAngle``=0；
- 圆角矩形（散热焊盘）= ``padType: RECT`` + ``radius``（eprj3.build_footprint_doc 自动转换）；
- 层 48（Component Shape）矩形 = courtyard；层 3 丝印本体线 + 1 脚圆点；层 13 装配圆点；
  path 格式与官方一致：``[x0,y0,"L",x1,y0,x1,y1,x0,y1,x0,y0]`` / ``["CIRCLE",x,y,r]``。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .eprj3 import FpGraphic, FpPad, FootprintSpec, build_footprint_doc, uuid16
from .ipc7351 import LandPattern, compute_land_pattern
from .model import ChipSpec
from .symbol import designator_for

MIL_PER_MM = 39.37007874015748


def _m(v: float) -> float:
    return round(v * MIL_PER_MM, 4)


@dataclass
class FootprintBuild:
    spec: FootprintSpec
    land: LandPattern
    text: str = ""
    pad_ids: dict[str, str] = field(default_factory=dict)
    attr_meta: dict[str, dict] = field(default_factory=dict)


def _rect_path(l: float, b: float, r: float, t: float) -> list:
    return [round(l, 4), round(b, 4), "L", round(r, 4), round(b, 4), round(r, 4), round(t, 4),
            round(l, 4), round(t, 4), round(l, 4), round(b, 4)]


def land_to_fp_pads(land: LandPattern) -> list[FpPad]:
    out: list[FpPad] = []
    for p in land.pads:
        x, y = _m(p.x), _m(p.y)
        if p.shape == "ROUND_RECT":
            # 散热焊盘：X 向 ep_w、Y 向 ep_l（EP 无转角，angle 约定 0）
            out.append(FpPad(num=p.num, x=x, y=y, w=_m(p.w), h=_m(p.h), shape="ROUND_RECT",
                             radius=_m(p.radius), angle=0,
                             paste_expansion=_m(p.paste_expansion) if p.paste_expansion is not None else None))
        elif p.angle == 0:  # 长边沿 Y（上下排）
            out.append(FpPad(num=p.num, x=x, y=y, w=_m(p.w), h=_m(p.h), shape=p.shape,
                             radius=_m(p.radius), angle=90))
        else:  # 长边沿 X（左右列）
            out.append(FpPad(num=p.num, x=x, y=y, w=_m(p.h), h=_m(p.w), shape=p.shape,
                             radius=_m(p.radius), angle=0))
    return out


def build_footprint(chip: ChipSpec, *, uuid: str | None = None, client: str = "",
                    ms: int = 0, source: str = "", land: LandPattern | None = None) -> FootprintBuild:
    land = land or compute_land_pattern(chip.package)
    pads = land_to_fp_pads(land)
    cl, cb, cr, ct = land.courtyard
    outline = _rect_path(_m(cl), _m(cb), _m(cr), _m(ct))
    graphics: list[FpGraphic] = []
    for (x0, y0, x1, y1) in land.silk_lines:
        graphics.append(FpGraphic(layer=3, path=[_m(x0), _m(y0), "L", _m(x1), _m(y1)], width=6))
    if land.silk_dot:
        sx, sy, sr = land.silk_dot
        graphics.append(FpGraphic(layer=3, path=["CIRCLE", _m(sx), _m(sy), round(_m(sr), 4)], width=6))
    if land.assembly_dot:
        ax, ay, ar = land.assembly_dot
        graphics.append(FpGraphic(layer=13, path=["CIRCLE", _m(ax), _m(ay), round(_m(ar), 4)], width=7.874))

    spec = FootprintSpec(
        uuid=uuid or uuid16(),
        title=chip.mpn,
        pads=pads,
        outline=outline,
        graphics=graphics,
        description=f"{chip.mpn} {chip.package.name} (IPC-7351B density {chip.package.density}) — Chip2Lib",
        tags=["Chip2Lib", f"P{chip.package.pitch}mm", chip.package.name],
        designator=designator_for(chip),
        client=client,
        ms=ms,
        source=source,
    )
    text, pad_ids, attr_meta = build_footprint_doc(spec)
    return FootprintBuild(spec=spec, land=land, text=text, pad_ids=pad_ids, attr_meta=attr_meta)