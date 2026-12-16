"""封装族识别与外形尺寸目录（数据手册机械图缺失时的兜底默认值）。

``chips/*.yaml`` 里的尺寸优先来自数据手册机械尺寸表（人工复核）；本目录只为
新芯片的自动抽取提供「可覆盖的初始猜测」，所有条目都标注来源类别。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..model import Family


@dataclass(frozen=True)
class PackageOutline:
    name: str
    family: Family
    pin_count: int
    pitch: float
    body_w: float  # X：沿引脚排布方向
    body_l: float  # Y：跨行方向
    lead_span: float | None = None
    lead_width: float | None = None
    lead_length: float | None = None
    body_h: float | None = None
    ep_w: float | None = None
    ep_l: float | None = None
    source: str = "catalog-default"


# 常用封装外形目录（mm）——来源：各厂商通用封装规范 / 本仓库芯片卡复核值
CATALOG: dict[str, PackageOutline] = {
    "LQFP-48": PackageOutline("LQFP-48", "qfp", 48, 0.5, 7.0, 7.0, 9.0, 0.22, 0.6, 1.4),
    "LQFP-64": PackageOutline("LQFP-64", "qfp", 64, 0.5, 10.0, 10.0, 12.0, 0.22, 0.6, 1.4),
    "LQFP-100": PackageOutline("LQFP-100", "qfp", 100, 0.5, 14.0, 14.0, 16.0, 0.22, 0.6, 1.4),
    "QFN-32-EP(5x5)": PackageOutline("QFN-32-EP(5x5)", "qfn", 32, 0.5, 5.0, 5.0, None, 0.25, 0.4, 0.8, 3.7, 3.7),
    "QFN-24-EP(4x4)": PackageOutline("QFN-24-EP(4x4)", "qfn", 24, 0.5, 4.0, 4.0, None, 0.25, 0.4, 0.9, 2.7, 2.7),
    "SOP-8(208mil)": PackageOutline("SOP-8(208mil)", "sop", 8, 1.27, 5.28, 5.28, 7.9, 0.42, 0.65, 1.95),
    "SOP-16": PackageOutline("SOP-16", "sop", 16, 1.27, 9.9, 3.9, 6.0, 0.4, 0.65, 1.55),
    "SOT-23-3": PackageOutline("SOT-23-3", "sot23", 3, 1.9, 2.9, 1.3, 2.4, 0.4, 0.5, 1.1),
    "SOT-23-5": PackageOutline("SOT-23-5", "sot23", 5, 0.95, 3.0, 1.7, 2.8, 0.3, 0.55, 1.1),
    "SOT-23-6": PackageOutline("SOT-23-6", "sot23", 6, 0.95, 3.0, 1.7, 2.8, 0.3, 0.55, 1.1),
    "SOT-223": PackageOutline("SOT-223", "sot223", 4, 2.3, 6.5, 3.5, 7.0, 0.74, 0.9, 1.8),
    "WSON-8-EP(5x6)": PackageOutline("WSON-8-EP(5x6)", "dfn", 8, 1.27, 6.0, 5.0, None, 0.4, 0.6, 0.75, 3.4, 4.3),
}


def parse_package(name: str) -> tuple[Family, int] | None:
    """从封装名粗解析 (family, pin_count)。"""
    s = name.upper().replace(" ", "")
    m = re.search(r"LQFP[-_]?(\d+)", s)
    if m:
        return "qfp", int(m.group(1))
    m = re.search(r"QFN[-_]?(\d+)", s)
    if m:
        return "qfn", int(m.group(1))
    m = re.search(r"W?SON[-_]?(\d+)|DFN[-_]?(\d+)", s)
    if m:
        return "dfn", int(m.group(1) or m.group(2))
    m = re.search(r"SOP[-_]?(\d+)", s)
    if m:
        return "sop", int(m.group(1))
    if "SOT-223" in s or "SOT223" in s:
        return "sot223", 4
    m = re.search(r"SOT-?23-(\d+)", s)
    if m:
        return "sot23", int(m.group(1))
    return None


def lookup(name: str) -> PackageOutline | None:
    if name in CATALOG:
        return CATALOG[name]
    key = name.upper().replace(" ", "").replace("_", "-")
    for k, v in CATALOG.items():
        if k.upper().replace(" ", "").replace("_", "-") == key:
            return v
    return None