"""抽取流水线：PDF → 表格抽取（确定性）→ 可选 LLM 兜底 → 统一 PinDef / ChipSpec 规范。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from ..model import ChipSpec, Citation, DatasheetRef, PackageSpec, PinDef, PinType
from . import llm as llm_mod
from .tables import ExtractedPin, extract_document_pins

ALLOWED_TYPES: set[str] = {
    "input", "output", "bidirectional", "power_in", "power_out",
    "open_collector", "open_emitter", "passive", "no_connect", "unspecified",
}

# 数据手册原始类型列 → 规范 PinType
_RAW_TYPE_MAP: dict[str, PinType] = {
    "I": "input", "IN": "input", "INPUT": "input",
    "O": "output", "OUT": "output", "OUTPUT": "output",
    "IO": "bidirectional", "I/O": "bidirectional", "BIDIR": "bidirectional",
    "BIDIRECTIONAL": "bidirectional", "INOUT": "bidirectional", "IN/OUT": "bidirectional",
    "USB": "bidirectional", "OD": "open_collector", "OPENCOLLECTOR": "open_collector",
    "OPEN-DRAIN": "open_collector", "OC": "open_collector",
    "P": "power_in", "PWR": "power_in", "POWER": "power_in", "SUPPLY": "power_in",
    "POWER_IN": "power_in", "VDD": "power_in", "GND": "power_in", "S": "power_in",
    "PWROUT": "power_out", "POWER_OUT": "power_out",
    "A": "unspecified", "ANALOG": "unspecified", "AI": "input", "AO": "output",
    "AIO": "bidirectional", "PA": "unspecified", "PASSIVE": "passive",
    "NC": "no_connect", "N/C": "no_connect", "NO_CONNECT": "no_connect",
    "NOTCONNECTED": "no_connect", "RESERVED": "no_connect", "RESV": "no_connect",
}
_NC_NAME = re.compile(r"^(?:NC|N\.?C\.?|RESV|RESERVED|RSVD|DNC)$", re.I)
_NC_DESC = re.compile(r"(not connected|no connect|must be (?:left )?(?:suspended|floating)|do not connect|leave (?:this pin )?(?:unconnected|floating)|reserved)", re.I)
_PWR_IN_NAME = re.compile(r"^(?:[ADP]?[DV]DD[A-Z0-9_]*|VCC[A-Z0-9_]*|V(?:BAT|BUS|IN|REF|PP|CCA|CCIO|DDA|DDIO|3P3|5)|AVDD|IOVDD|DVDD|VDDIO|VDD3P3[A-Z0-9_]*|VREG_IN|VIN[A-Z0-9_]*)$", re.I)
_PWR_OUT_NAME = re.compile(r"^(?:VOUT[A-Z0-9_]*|VREG_OUT|LDO_OUT|3V3_OUT|VO)$", re.I)
_GND_NAME = re.compile(r"^(?:[ADP]?[GV]SS[A-Z0-9_]*|GND[A-Z0-9_]*|EP|EPAD|THERMAL|PAD)$", re.I)
_FUNC_TOKEN = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*(?:_(?:IN|OUT))?\b")


def normalize_pin_type(raw_type: str, name: str, desc: str = "") -> PinType:
    """把数据手册原始类型 + 名字/描述 归一化成 :data:`PinType`。"""
    name_s = (name or "").strip()
    desc_s = (desc or "").strip()
    raw = (raw_type or "").strip()
    raw_key = re.sub(r"[\s_]+", "", raw.upper())
    if _NC_NAME.match(name_s) or _NC_DESC.search(desc_s):
        return "no_connect"
    if raw_key in {"NC", "N/C", "RESERVED", "RESV", "DNC"}:
        return "no_connect"
    if raw_key:
        direct = _RAW_TYPE_MAP.get(raw.upper().strip()) or _RAW_TYPE_MAP.get(raw_key)
        if direct and direct != "unspecified":
            # 电源类型的兜底校正：类型列写 P 但名字是 GND / VDD
            if direct == "passive":
                return "passive"
            if direct in ("power_in", "output") and _GND_NAME.match(name_s) and not _PWR_OUT_NAME.match(name_s):
                return "power_in"
            return direct
    if _PWR_OUT_NAME.match(name_s):
        return "power_out"
    if _PWR_IN_NAME.match(name_s) or _GND_NAME.match(name_s):
        return "power_in"
    dl = desc_s.lower()
    if re.search(r"\b(?:power supply|supply voltage|power input|supply pin|power pin)\b", dl):
        return "power_in"
    if re.search(r"\b(?:output pin|output)\b", dl) and re.search(r"\binput\b", dl):
        return "bidirectional"
    return "unspecified"


_FOOTNOTE_TAIL = re.compile(r"\s*\(\s*\d{1,2}\s*\)\s*$")
_WS = re.compile(r"\s+")


def clean_pin_name(name: str) -> str:
    s = _WS.sub(" ", (name or "").strip())
    s = _FOOTNOTE_TAIL.sub("", s)
    s = s.replace("－", "-").replace("＃", "#").replace("／", "/").replace("＋", "+")
    # 去掉两侧孤立引号/点号
    s = s.strip(" ,;")
    # 全角字母数字
    s = "".join(chr(ord(c) - 0xFEE0) if 0xFF01 <= ord(c) <= 0xFF5E else c for c in s)
    # 去掉名称首尾的独立脚注数字（PDF 上/下标拆出的 "9 VDD_SPI 10" → "VDD_SPI"）
    toks = s.split()
    while len(toks) > 1 and re.fullmatch(r"\d{1,2}[,，.]?", toks[0]):
        toks.pop(0)
    while len(toks) > 1 and re.fullmatch(r"\d{1,2}[,，.]?", toks[-1]):
        toks.pop()
    s = " ".join(toks)
    # 去掉与首 token 同源、被拆行重复出来的截断残片（"VDD_IO_1 VDD_" / "VSS_1 VSS"）
    while len(toks) > 1:
        a, b = toks[0].rstrip("_"), toks[-1].rstrip("_")
        if a and b and a != b and (a.startswith(b + "_") or b.startswith(a + "_")):
            toks.pop()
        else:
            break
    s = " ".join(toks)
    return s.upper() if s and s != s.upper() and len(s) <= 12 and not re.search(r"[a-z]{3,}", s) else s


_DESC_PREFIX = re.compile(r"^[\s\-–—|]+")
_DESC_TAIL = re.compile(r"[\s\-–—|]+$")


def clean_desc(desc: str) -> str:
    """清理表格描述列的首尾破折号/竖线噪声。"""
    s = _WS.sub(" ", (desc or "").strip())
    s = _DESC_PREFIX.sub("", s)
    s = _DESC_TAIL.sub("", s)
    if re.fullmatch(r"[\-–—|.\s]*", s or ""):
        return ""
    return s


def extract_functions(name: str, desc: str, raw_type: str = "") -> list[str]:
    """从描述文本提取复用功能名（如 USART1_TX / ADC_IN0 / SWDIO）。"""
    out: list[str] = []
    for tok in _FUNC_TOKEN.findall(desc or ""):
        if tok in {"FT", "IO", "NC", "RESV", "GND", "VDD", "VCC", "TTL", "CMOS", "USB"}:
            continue
        if tok == name or "_" not in tok and tok not in {"SWDIO", "SWCLK", "JTMS", "JTCK", "JTDI", "JTDO", "NJTRST", "OSC_IN", "OSC_OUT"}:
            continue
        if tok not in out:
            out.append(tok)
        if len(out) >= 12:
            break
    return out


@dataclass
class ExtractResult:
    pins: list[dict] = field(default_factory=list)  # {num,name,type,desc,func,cite:{page,bbox,quote}}
    method: str = ""  # "tables" | "llm:<provider>" | "none"
    confidence: float = 0.0
    page: int = 1
    warnings: list[str] = field(default_factory=list)


def _from_extracted(ext: list[ExtractedPin], *, pin_count: int | None = None) -> list[dict]:
    pins: list[dict] = []
    seen: dict[int, str] = {}
    for ep in ext:
        name = clean_pin_name(ep.name)
        for n in ep.nums:
            if n in seen:
                # 多引脚对象重叠：保留首见，避免重复
                continue
            seen[n] = name
            ptype = normalize_pin_type(ep.raw_type, name, ep.desc)
            desc = clean_desc(ep.desc)
            if not desc and ptype == "no_connect":
                desc = "Not connected" if name.upper() in {"NC", "N.C."} else "Reserved / do not connect"
            if ptype == "no_connect" and desc.strip().lower() in {"connect", "nc", "n.c.", "-"}:
                desc = "No connect (leave floating)"
            pins.append({
                "num": n,
                "name": name,
                "type": ptype,
                "desc": desc,
                "func": extract_functions(name, desc, ep.raw_type),
                "cite": {"page": ep.page, "bbox": list(ep.bbox) if ep.bbox else None,
                         "quote": (desc or name)[:200]},
            })
    pins.sort(key=lambda p: p["num"])
    return pins


def run_extract(pdf_path: str | Path, *, package_hint: str | None = None,
                mpn_hint: str | None = None, expected_count: int | None = None,
                use_llm: bool = True) -> ExtractResult:
    """表格确定性抽取 → 失败/不完整时可选 LLM 兜底。"""
    import fitz  # pymupdf

    doc = fitz.open(str(pdf_path))
    res = ExtractResult()
    tex = None
    try:
        tex = extract_document_pins(doc, package_hint=package_hint, mpn_hint=mpn_hint,
                                    expected_count=expected_count)
    except Exception as exc:  # noqa: BLE001
        res.warnings.append(f"table-extract-error: {exc!r}")
    ok = False
    if tex and tex.pins:
        nums = sorted(n for p in tex.pins for n in p.nums)
        res.page = tex.page
        res.confidence = float(tex.confidence)
        res.warnings.extend(getattr(tex, "warnings", []) or [])
        contiguous = expected_count is None or nums in (
            list(range(1, expected_count + 1)), list(range(1, expected_count + 2)))
        if contiguous:
            res.pins = _from_extracted(tex.pins)
            res.method = "tables"
            ok = True
        else:
            res.warnings.append(f"table pin numbers not contiguous 1..{expected_count}: got {len(nums)}")
    if not ok and use_llm:
        providers = llm_mod.discover_providers()
        if providers:
            pages_text = "\n".join(doc[i].get_text()[:6000] for i in range(min(12, len(doc))))
            for prov in providers:
                raw = llm_mod.extract_pins_llm(prov, mpn_hint or "", package_hint or "",
                                               expected_count or 0, pages_text)
                if raw:
                    pins = []
                    for r in raw:
                        nm = clean_pin_name(r["name"])
                        ds = clean_desc(r.get("desc", ""))
                        pt = normalize_pin_type(r.get("raw_type", ""), nm, ds)
                        pins.append({"num": r["num"], "name": nm, "type": pt,
                                     "desc": ds,
                                     "func": extract_functions(nm, ds),
                                     "cite": {"page": 1, "bbox": None,
                                              "quote": (r.get("desc") or nm)[:200]}})
                    pins.sort(key=lambda p: p["num"])
                    res.pins = pins
                    res.method = f"llm:{prov.name}"
                    res.confidence = 0.60
                    ok = True
                    break
    doc.close()
    if not res.method:
        res.method = "none"
    return res


def make_pin_defs(pin_dicts: list[dict]) -> list[PinDef]:
    out: list[PinDef] = []
    for d in pin_dicts:
        c = d.get("cite") or {}
        cite = Citation(page=int(c.get("page") or 1), bbox=c.get("bbox"),
                        quote=str(c.get("quote") or ""))
        pt = d.get("type", "unspecified")
        if pt not in ALLOWED_TYPES:
            pt = "unspecified"
        out.append(PinDef(
            num=int(d["num"]), name=str(d["name"]), type=pt, desc=str(d.get("desc", "")),
            func=list(d.get("func") or []), nc=(pt == "no_connect"), cite=cite,
        ))
    return out


def add_ep_pin(pins: list[PinDef], pkg: PackageSpec) -> list[PinDef]:
    """若封装有散热焊盘而引脚表未含 pin_count+1，则自动追加 EP 脚。"""
    if not pkg.thermal_pad:
        return pins
    ep_num = pkg.pin_count + 1
    if any(p.num == ep_num for p in pins):
        return pins
    pins = list(pins)
    pins.append(PinDef(
        num=ep_num, name="EP", type="power_in",
        desc="Exposed thermal pad (connect to GND plane per datasheet)",
        func=[], nc=False,
        cite=Citation(page=1, bbox=None, quote="Exposed pad / thermal pad"),
    ))
    pins.sort(key=lambda p: p.num)
    return pins