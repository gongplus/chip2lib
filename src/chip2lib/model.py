"""Chip2Lib 核心数据模型（pydantic v2）。

一份 ``chip.yaml`` 即「芯片卡」：把数据手册里的 MPN / 封装尺寸 / 引脚表 /
电气边界 / 每个字段的溯源引用固化下来，后续的符号、封装、约束规则卡、
变异测试和 EDA 工程都从它派生。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PinType = Literal[
    "input", "output", "bidirectional", "power_in", "power_out",
    "open_collector", "open_emitter", "passive", "no_connect", "unspecified",
]

Family = Literal["qfp", "qfn", "sop", "sot23", "sot223", "dfn"]


class Citation(BaseModel):
    """数据手册中的一处出处（1 起始页码 + PDF 坐标 + 原文摘录）。"""

    model_config = ConfigDict(extra="ignore")
    page: int = 1
    bbox: list[float] | None = None  # [x0, y0, x1, y1] PDF pt
    quote: str = ""


class PinDef(BaseModel):
    num: int
    name: str  # 原理图显示名（短名，如 PA0 / CS#）
    type: PinType = "unspecified"
    desc: str = ""
    func: list[str] = Field(default_factory=list)  # 复用/备用功能（数据手册原名）
    nc: bool = False
    cite: Citation | None = None

    @field_validator("num")
    @classmethod
    def _num_pos(cls, v: int) -> int:
        if v < 1:
            raise ValueError("pin number must be >= 1")
        return v


class PackageSpec(BaseModel):
    """封装几何（mm）。``family`` 决定 IPC-7351B 焊盘计算走哪条公式。"""

    name: str  # 数据手册封装名，如 LQFP-48 / QFN-32-EP(5x5) / SOT-23-5
    family: Family
    pin_count: int
    pitch: float
    body_w: float  # 塑封体宽（沿引脚排布方向的 X 尺寸）
    body_l: float  # 塑封体长
    lead_span: float | None = None  # 引脚端到端跨度 E（QFP/SOP/SOT）
    lead_width: float | None = None  # 引脚宽 b
    lead_length: float | None = None  # 引脚着座长 L
    body_h: float | None = None  # 总高
    ep_w: float | None = None  # 底部散热焊盘宽
    ep_l: float | None = None  # 底部散热焊盘长
    thermal_pad: bool = False
    density: Literal["A", "B", "C"] = "B"
    source: str = ""
    cite: Citation | None = None

    @model_validator(mode="after")
    def _ep_consistency(self) -> "PackageSpec":
        has_ep = self.ep_w is not None and self.ep_l is not None
        if self.thermal_pad and not has_ep:
            raise ValueError("thermal_pad=True 需要给出 ep_w/ep_l")
        if has_ep and not self.thermal_pad:
            object.__setattr__(self, "thermal_pad", True)
        if self.pin_count < 2:
            raise ValueError("pin_count must be >= 2")
        return self


class OperatingConditions(BaseModel):
    vdd_min: float | None = None
    vdd_max: float | None = None
    vdd_nominal: float | None = None
    ioh_max: float | None = None
    temp_min: float | None = None
    temp_max: float | None = None
    units: str = "V"


class DatasheetRef(BaseModel):
    file: str = ""
    sha256: str = ""
    pages: int = 0
    title: str = ""
    url: str = ""
    lcsc: str = ""
    vendor: str = ""


class ChipSpec(BaseModel):
    """芯片卡。"""

    model_config = ConfigDict(extra="forbid")

    mpn: str
    manufacturer: str = ""
    lcsc: str = ""
    category: str = ""
    description: str = ""
    datasheet: DatasheetRef = Field(default_factory=DatasheetRef)
    package: PackageSpec
    pins: list[PinDef]
    operating: OperatingConditions | None = None
    abs_max: dict[str, str] = Field(default_factory=dict)
    features: list[str] = Field(default_factory=list)
    reviewed: bool = False
    extracted_by: str = ""
    confidence: float | None = None
    notes: str = ""

    # ---- 派生属性 -------------------------------------------------------
    @property
    def pad_count(self) -> int:
        return self.package.pin_count + (1 if self.package.thermal_pad else 0)

    @property
    def ep_num(self) -> int | None:
        return self.package.pin_count + 1 if self.package.thermal_pad else None

    def pin_by_num(self) -> dict[int, PinDef]:
        return {p.num: p for p in self.pins}

    def ep_pin(self) -> PinDef | None:
        for p in self.pins:
            if p.num == self.ep_num:
                return p
        return None

    def pad_number_map(self) -> dict[int, str]:
        """封装焊盘号 → 符号引脚号（字符串）。EP 焊盘号为 ``EP``/``pin_count+1``。"""
        return {p.num: str(p.num) for p in self.pins}

    @model_validator(mode="after")
    def _check_pins(self) -> "ChipSpec":
        nums = [p.num for p in self.pins]
        if len(nums) != len(set(nums)):
            dup = sorted({n for n in nums if nums.count(n) > 1})
            raise ValueError(f"重复的引脚号: {dup}")
        expect = set(range(1, self.package.pin_count + 1))
        if self.package.thermal_pad:
            expect.add(self.package.pin_count + 1)
        missing = sorted(expect - set(nums))
        extra = sorted(set(nums) - expect)
        if missing:
            raise ValueError(f"缺少引脚: {missing[:12]}{'...' if len(missing) > 12 else ''}")
        if extra:
            raise ValueError(f"多出的引脚号: {extra}")
        return self

    # ---- 序列化 ---------------------------------------------------------
    def to_yaml(self) -> str:
        data = self.model_dump(mode="json", exclude_none=True)
        return yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=120)

    def to_json(self) -> str:
        return json.dumps(self.model_dump(mode="json", exclude_none=True), ensure_ascii=False, indent=2)

    @classmethod
    def from_yaml(cls, path_or_text: str | Path) -> "ChipSpec":
        p = Path(path_or_text)
        if isinstance(path_or_text, Path) or (isinstance(path_or_text, str) and "\n" not in path_or_text and p.exists()):
            text = p.read_text(encoding="utf-8")
        else:
            text = str(path_or_text)
        return cls.model_validate(yaml.safe_load(text))

    def save(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.to_yaml(), encoding="utf-8")
        return path


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()