"""PDF 文本层的版面感知表格识别（PyMuPDF word boxes → 行 → 列 → 引脚表）。

不依赖 PDF 内嵌的表格结构（大多数芯片手册的引脚表只是普通绘图文本），
而是基于词框坐标做三件事：

1. 行聚类：同一基线（yc 容差 2.4pt）的词归为一行；
2. 表头定位：找到含 ``Pin``/``PAD``/``引脚`` 且含 ``Name``/``No.``/``Type`` 等的行；
3. 列模型：用数据区的 x0 直方图聚类找出「引脚号列 → (Y/N 变体列) → 名称列 → 类型列 → 描述列」，
   再按列区间把每个逻辑行（含跨行折行的续行）拼回单元格文本。
"""
from __future__ import annotations

import re
import os
from dataclasses import dataclass, field
from statistics import median
from typing import Iterable

import pymupdf as fitz

_DEBUG = bool(os.environ.get("CHIP2LIB_DEBUG"))


def _dbg(*a) -> None:
    if _DEBUG:
        import sys
        print("[tables]", *a, file=sys.stderr)

# --------------------------------------------------------------------------- 词 / 行
@dataclass
class Word:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str

    @property
    def xc(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def yc(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def h(self) -> float:
        return self.y1 - self.y0


@dataclass
class Row:
    yc: float
    words: list[Word]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def x0(self) -> float:
        return min(w.x0 for w in self.words)

    @property
    def x1(self) -> float:
        return max(w.x1 for w in self.words)


def page_rows(page: "fitz.Page", tol: float = 2.4) -> list[Row]:
    raw = page.get_text("words")
    words = [Word(w[0], w[1], w[2], w[3], w[4]) for w in raw if w[4].strip()]
    words.sort(key=lambda w: (w.yc, w.x0))
    rows: list[Row] = []
    for w in words:
        if rows and abs(w.yc - rows[-1].yc) <= tol:
            r = rows[-1]
            r.words.append(w)
            r.yc = sum(x.yc for x in r.words) / len(r.words)
        else:
            rows.append(Row(w.yc, [w]))
    for r in rows:
        r.words.sort(key=lambda w: w.x0)
    return rows


# --------------------------------------------------------------------------- 表头识别
_HDR_PIN = re.compile(r"(?:\bpin\b|\bpins\b|\bpad\b|\bpads\b|引脚|管脚|端子)", re.I)
_HDR_ATTR = re.compile(r"(?:\bname\b|\bno\.?\b|\bnumber\b|\btype\b|\bfunction\b|\bdescription\b|\bi/?o\b|名称|编号|功能|描述|类型)", re.I)
_CAPTION = re.compile(r"^\s*(Table|Figure|Fig\.|图|表)\s*[\dA-Z]", re.I)
_SECTION = re.compile(r"^\s*\d+(\.\d+)*\s+[A-Za-z\u4e00-\u9fff]")
_STOP = re.compile(r"^\s*(Table\s+[\dIVX]+[-.]|Figure\s+\d|Fig\.\s*\d|Notes?\b|注\s*[:：]|\d{1,2}\.\s+[A-Z])", re.I)
_CHROME = re.compile(r"(www\.|https?://|Page\s+\d+\s+of\s+\d+|\bDatasheet\b|Publication Release|^\s*\d+\s*/\s*\d+\s*$|\bRev\.?\s*[\dA-Z]+\b)")
_INT_TOKEN = re.compile(r"^\d{1,3}[,，]?$")
_DASH = {"-", "–", "—", "None", "NONE", "none"}


def _int_val(t: str) -> int | None:
    t = t.strip().strip(",，")
    if t.isdigit() and len(t) <= 3:
        return int(t)
    return None


def _is_header_row(r: Row) -> bool:
    t = r.text
    if len(t) > 140 or len(r.words) < 3:
        return False
    if _CAPTION.match(t) or _SECTION.match(t):
        return False
    return bool(_HDR_PIN.search(t) and _HDR_ATTR.search(t))


def _numericish(r: Row) -> int:
    n = 0
    for w in r.words:
        if _INT_TOKEN.match(w.text) or w.text in _DASH:
            n += 1
    return n


@dataclass
class TableCandidate:
    page_no: int  # 1-based
    rows: list[Row]
    header_idx: int
    header_words: list[Word] = field(default_factory=list)
    header_text: str = ""

    def band(self) -> list[Row]:
        """表头之后、直到明显中断的行序列。"""
        out: list[Row] = []
        stop_run = 0
        for r in self.rows[self.header_idx + 1:]:
            if _STOP.match(r.text) and len(out) > 4:
                break
            if _CHROME.search(r.text) and len(out) > 2:
                break
            if _is_header_row(r) and out:
                break
            # （短标签行不直接截断：表内折行/脚注碎片也常很短；图注区离末行远，由逻辑行归属距离阈值丢弃）
            n_words = len(r.words)
            has_num = _numericish(r) > 0
            if n_words >= 7 and not has_num:
                stop_run += 1
            elif not has_num and not any(_is_small_x(w) for w in r.words[:1]):
                stop_run += 1
            else:
                stop_run = 0
            if stop_run >= 4:
                break
            out.append(r)
        return out


def _is_small_x(w: Word) -> bool:
    return True


def find_pin_tables(doc: "fitz.Document", max_pages: int | None = None) -> list[TableCandidate]:
    cands: list[TableCandidate] = []
    pages = range(len(doc)) if max_pages is None else range(min(len(doc), max_pages))
    for pno in pages:
        rows = page_rows(doc[pno])
        for i, r in enumerate(rows):
            if not _is_header_row(r):
                continue
            hw: list[Word] = []
            # 表头窗口：上一行（可能是表格标题/上层表头）+ 锚行 + 后 3 行（多行表头）
            for j in range(max(0, i - 1), min(len(rows), i + 4)):
                if j > i and _is_header_row(rows[j]) and j - i > 1:
                    break
                if j > i and _numericish(rows[j]) >= 3 and len(rows[j].words) >= 6 and j - i >= 1:
                    # 已经进入数据区（有 ≥3 个数字/短横）
                    if j > i + 1:
                        break
                hw.extend(rows[j].words)
            cands.append(TableCandidate(pno + 1, rows, i, hw, " ".join(w.text for w in hw)))
    return cands


# --------------------------------------------------------------------------- 列聚类工具
def _cluster_x(xs: list[float], gap: float = 6.5) -> list[tuple[float, float]]:
    """把一维 x0 值聚成簇，返回 [(min, max)]（按位置）。"""
    if not xs:
        return []
    s = sorted(xs)
    out = [[s[0], s[0]]]
    for x in s[1:]:
        if x - out[-1][1] <= gap:
            out[-1][1] = x
        else:
            out.append([x, x])
    return [(a, b) for a, b in out]


def _norm(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


# --------------------------------------------------------------------------- 结果结构
@dataclass
class ExtractedPin:
    nums: list[int]
    name: str
    raw_type: str = ""
    desc: str = ""
    page: int = 1
    bbox: tuple[float, float, float, float] | None = None


@dataclass
class TableExtraction:
    pins: list[ExtractedPin]
    page: int
    header_text: str
    pin_column: str
    columns: dict[str, list[float]]
    warnings: list[str] = field(default_factory=list)
    pin_x0: float = 0.0
    pkg_match: int = 0

    @property
    def confidence(self) -> float:
        if not self.pins:
            return 0.0
        nums = sorted(n for p in self.pins for n in p.nums)
        contiguous = nums == list(range(1, len(nums) + 1))
        named = sum(1 for p in self.pins if p.name and not _is_placeholder(p.name))
        score = 0.35 + 0.35 * (named / max(1, len(self.pins))) + (0.25 if contiguous else 0.0)
        if self.warnings:
            score -= 0.1
        return round(max(0.0, min(1.0, score)), 3)


def _is_placeholder(name: str) -> bool:
    return _norm(name) in {"", "NC", "NA", "RESERVED", "RESV"}


# --------------------------------------------------------------------------- 主流程
def extract_table_pins(
    cand: TableCandidate,
    package_hint: str | None = None,
    mpn_hint: str | None = None,
    expected_count: int | None = None,
) -> TableExtraction | None:
    """从候选表里抽引脚。``package_hint`` 形如 ``LQFP-48`` / ``SOP-16`` / ``SOT-23-5``。"""
    band = cand.band()
    if len(band) < 3:
        return None

    # 1) 整数引脚号列候选：所有纯数字 token 的 x0 聚类
    int_words: list[tuple[Row, Word]] = []
    for r in band:
        for w in r.words:
            if _INT_TOKEN.match(w.text) and len(w.text) <= 3:
                int_words.append((r, w))
    if not int_words:
        return None
    clusters = _cluster_x([w.x0 for _, w in int_words], gap=7.5)
    # 合并相邻小簇（同一列的个位数与十位数 x0 略差）
    merged: list[list[float]] = []
    for a, b in clusters:
        if merged and a - merged[-1][1] <= 10 and max(merged[-1][1], b) - merged[-1][0] <= 12:
            merged[-1][1] = max(merged[-1][1], b)
            merged[-1][0] = min(merged[-1][0], a)
        else:
            merged.append([a, b])

    def col_stats(a: float, b: float) -> tuple[set[int], int]:
        nums: set[int] = set()
        rows_hit = 0
        for r, w in int_words:
            if a - 1.5 <= w.x0 <= b + 1.5:
                v = _int_val(w.text)
                if v is not None and v <= 400:
                    nums.add(v)
        for r in band:
            if any(a - 1.5 <= w.x0 <= b + 1.5 and _INT_TOKEN.match(w.text) for w in r.words[:8]):
                rows_hit += 1
        return nums, rows_hit

    stats = []
    for a, b in merged:
        nums, rows_hit = col_stats(a, b)
        if rows_hit >= 2:
            stats.append((a, b, nums, rows_hit))
    if not stats:
        return None

    # 2) 选列：包名匹配优先，其次 1..N 连续度最高
    def header_match(a: float, b: float, hint_norm: str) -> int:
        best = -1
        for w in cand.header_words:
            wn = _norm(w.text)
            if not wn or len(wn) < 2:
                continue
            # 表头词与数据列左边界（或覆盖该列）的水平距离
            if w.x0 <= a <= w.x1:
                dx = 0.0
            else:
                dx = min(abs(w.x0 - a), abs(w.x0 - b))
            local = dx <= 12.0
            if local and wn == hint_norm:
                best = max(best, 4)
            elif local and len(wn) >= 3 and len(hint_norm) >= 3 and (hint_norm in wn or wn in hint_norm):
                best = max(best, 3)
            elif hint_norm in wn and len(hint_norm) >= 4:
                best = max(best, 1)  # 页眉/标题行里的弱匹配
        return best

    hint_norm = _norm(package_hint) if package_hint else ""
    # 变体：去掉 EP/尾缀；去引脚数词干（LQFP48→LQFP、SOP8→SOP+SOIC、WSON8→WSON）
    hint_variants = set()
    if hint_norm:
        hint_variants.add(hint_norm)
        hint_variants.add(re.sub(r"EP$", "", hint_norm))
        stem = re.sub(r"\d+$", "", hint_norm)
        if len(stem) >= 4:
            hint_variants.add(stem)
        if stem == "SOP":
            hint_variants.update({"SOIC", "SOIC" + hint_norm[len(stem):]})
        if stem == "SOT23":
            hint_variants.add("SOT23")

    def score_col(item) -> tuple:
        a, b, nums, rows_hit = item
        run = 0
        while run + 1 in nums:
            run += 1
        cov = len({n for n in nums if 1 <= n <= 130})
        hm = 0
        if hint_norm:
            for hv in hint_variants:
                hm = max(hm, header_match(a, b, hv))
        exp = 0
        if expected_count:
            if run == expected_count:
                exp = 2
            elif run >= expected_count * 0.8:
                exp = 1
        return (hm, exp, run, cov, rows_hit)

    stats.sort(key=score_col, reverse=True)
    _dbg("hint_variants", hint_variants, "stats", [(round(s[0], 1), round(s[1], 1), len(s[2]), s[3], score_col(s)) for s in stats[:5]])
    _dbg("clusters", [(round(a, 1), round(b, 1), len(c[2]), c[3]) for c in stats[:6]])
    a, b, nums, rows_hit = stats[0]
    pkg_match = score_col(stats[0])[0]
    if package_hint and pkg_match <= 0 and len(stats) > 1:
        # 包名没匹配上：如果存在另外一列明确匹配，就用它
        for s in stats[1:]:
            if score_col(s)[0] > 0 and len(s[2]) >= 2:
                a, b, nums, rows_hit = s
                pkg_match = score_col(s)[0]
                break
    pin_x0 = a
    pin_x1 = b

    # 2.5) 变体标记列（MPU-6000 / MPU-6050 这类 Y 列）：用表头标签与 mpn 对齐
    flag_cols: list[tuple[float, float, str]] = []
    probe_right = [w for r in band for w in r.words if w.x0 > pin_x1 + 6]
    yn_words = [w for w in probe_right if w.text in {"Y", "N"}]
    hdr_y = cand.rows[cand.header_idx].yc
    for ca, cb in _cluster_x([w.x0 for w in yn_words], gap=6.5):
        ws = [w for w in yn_words if ca - 1.5 <= w.x0 <= cb + 1.5]
        if len(ws) < 3:
            continue
        # 同列里混入了太多非 Y/N 的词（名称/描述列）→ 不是变体标记列
        others = [w for w in probe_right if ca - 1.5 <= w.x0 <= cb + 1.5 and w.text not in {"Y", "N"}]
        if len(others) > 2:
            continue
        # 表头标签只取表头附近几行（多行表头：MPU- / 6000 分两行），避免把数据区首行的 Y 当成标签
        label = " ".join(w.text for w in cand.header_words
                         if hdr_y - 32 <= w.yc <= hdr_y + 16
                         and (ca - 14 <= w.xc <= cb + 14 or ca - 14 <= w.x0 <= cb + 14))
        flag_cols.append((ca, cb, label))
    active_flag: tuple[float, float] | None = None
    if flag_cols and mpn_hint:
        mpn_n = _norm(mpn_hint)
        for ca, cb, label in flag_cols:
            ln = _norm(label)
            if ln and (ln in mpn_n or mpn_n in ln or ln[-4:] in mpn_n):
                active_flag = (ca, cb)
                break
    _dbg("flag_cols", flag_cols, "active_flag", active_flag, "mpn", mpn_hint)

    band = _digit_repair(band, pin_x0, pin_x1)

    # 3) 逐行取引脚号 + 逻辑行
    @dataclass
    class _LR:
        nums: list[int] | None
        active: bool
        rows: list[Row]
        anchor_yc: float = 0.0
        flag_ok: bool = True

    anchors: list[_LR] = []
    extra_rows: list[Row] = []

    def in_pin_cell(w: Word) -> bool:
        return pin_x0 - 10 <= w.x0 <= pin_x1 + max(10.0, pin_x1 - pin_x0)

    def as_fragment(r: Row) -> list[int] | None:
        """纯引脚号碎片行：多引脚合并格被拆成多行（如 "2, 3, 4, 5, 14," / "15, 16, 17"）。"""
        if not r.words:
            return None
        vals: list[int] = []
        has_comma = False
        for w in r.words:
            t = w.text
            if not _INT_TOKEN.match(t) and t not in {",", "，", "-", "–", "—"}:
                return None
            if w.x1 > pin_x1 + 26:
                return None
            if t.endswith((",", "，")):
                has_comma = True
            v = _int_val(t)
            if v is not None and 1 <= v <= 400:
                vals.append(v)
        if len(vals) >= 2 or (vals and has_comma):
            return vals
        return None

    i = 0
    while i < len(band):
        r = band[i]
        if _is_header_row(r) and anchors:
            break
        fv = as_fragment(r)
        if fv is not None:
            frag_rows = [r]
            nums_f = list(fv)
            payload_yc = r.yc
            j = i + 1
            while j < len(band):
                rj = band[j]
                if rj.yc - frag_rows[-1].yc > 16:
                    break
                fv2 = as_fragment(rj)
                if fv2 is not None:
                    frag_rows.append(rj)
                    nums_f.extend(fv2)
                    j += 1
                    continue
                # 夹在碎片行之间的「载荷行」：引脚格为空，但右侧有名称/说明
                if not any(in_pin_cell(w) for w in rj.words) and not _is_header_row(rj):
                    frag_rows.append(rj)
                    payload_yc = rj.yc
                    j += 1
                    continue
                break
            flag_ok = True
            if active_flag is not None:
                flag_ok = any(active_flag[0] - 2 <= w.x0 <= active_flag[1] + 3 and w.text == "Y"
                              for rr in frag_rows for w in rr.words)
            anchors.append(_LR(nums_f, True, frag_rows, payload_yc, flag_ok))
            i = j
            continue
        cell = [w for w in r.words if in_pin_cell(w)]
        pin_nums: list[int] = []
        dash = False
        zero_only = False
        for w in cell:
            v = _int_val(w.text)
            if v is not None:
                if 1 <= v <= 400:
                    pin_nums.append(v)
                elif v == 0:
                    zero_only = True
            elif w.text in _DASH:
                dash = True
        flag_ok = True
        if active_flag is not None:
            flag_ok = any(active_flag[0] - 2 <= w.x0 <= active_flag[1] + 3 and w.text == "Y" for w in r.words)
        if pin_nums:
            anchors.append(_LR(pin_nums, True, [r], r.yc, flag_ok))
        elif dash or zero_only:
            anchors.append(_LR([], False, [r], r.yc, flag_ok))
        else:
            extra_rows.append(r)
        i += 1

    # 折行/上下溢出：按「相邻锚点行的中点」划分归属块（折行行高可能等于或小于正常行距）
    anchors_yc = [lr.anchor_yc for lr in anchors]
    for r in extra_rows:
        if not anchors:
            break
        # 找到最后一个 anchor_yc <= r.yc 的块；否则属于第一块
        blk = 0
        for i in range(len(anchors) - 1):
            mid = (anchors_yc[i] + anchors_yc[i + 1]) / 2
            if r.yc <= mid:
                blk = i
                break
        else:
            blk = len(anchors) - 1
            # 明显远离最后一块（图注、脚注、页脚）则丢弃
            if r.yc - anchors_yc[-1] > 22:
                continue
        if blk == 0 and anchors_yc[0] - r.yc > 8:
            continue
        anchors[blk].rows.append(r)
    for lr in anchors:
        lr.rows.sort(key=lambda r: (r.yc, r.x0))
    logical = anchors
    if active_flag is not None:
        logical = [lr for lr in logical if not lr.active or lr.flag_ok]

    if not logical:
        return None

    # 4) 右区列模型（只看 active 逻辑行的词）
    right_words: list[Word] = []
    for lr in logical:
        if not lr.active:
            continue
        for r in lr.rows:
            for w in r.words:
                if w.x0 > pin_x1 + 6:
                    right_words.append(w)
    if not right_words:
        return None
    # 用 x0 聚类找列起点；先剔除 Y/N 变体列与独立符号列
    clusters = _cluster_x([w.x0 for w in right_words], gap=6.5)
    # 粗合并间距 < 9 的簇（列内不同字符对齐抖动）
    cols: list[list[float]] = []
    for a_, b_ in clusters:
        if cols and a_ - cols[-1][1] <= 10:
            cols[-1][1] = b_
        else:
            cols.append([a_, b_])
    if not cols:
        return None
    # 名称列起点 = 首个非 flag 列
    def cluster_words(c: list[float]) -> list[Word]:
        return [w for w in right_words if c[0] - 1.5 <= w.x0 <= c[1] + 1.5]

    name_col_idx = 0
    for i, c in enumerate(cols):
        ws = cluster_words(c)
        texts = {w.text for w in ws}
        numeric_only = bool(ws) and all(re.fullmatch(r"[\d,，]+|\d+\.\d+", w.text.strip()) or w.text in {"-", "—", "Y", "N"} for w in ws)
        if numeric_only or (texts and texts <= {"Y", "N", "-", "—", "√", "●"}):
            continue
        name_col_idx = i
        break
    name_left = cols[name_col_idx][0]
    # 名称列常常是居中排版（列内 x0 随文本宽度浮动），因此右界取
    # 「距名称列起点 ≥45pt 的下一个列簇起点」，而不是紧邻的下一个簇。
    name_right = cols[name_col_idx][1] + 4
    next_idx = None
    for i in range(name_col_idx + 1, len(cols)):
        if cols[i][0] >= name_left + 45:
            next_idx = i
            break
    if next_idx is not None:
        name_right = max(name_right, cols[next_idx][0] - 3)
    else:
        name_right = 9999.0

    pin_tokens_len = max((w.x1 - w.x0) for (_, w) in int_words if pin_x0 - 1.5 <= w.x0 <= pin_x1 + 1.5) if int_words else 8
    pin_cell_right = pin_x1 + max(4.0, pin_tokens_len * 0.6)

    # 5) 拼接逻辑行文本
    def row_tokens(lr: _LR, lo: float, hi: float, skip_pin: bool = True) -> list[Word]:
        out: list[Word] = []
        for r in lr.rows:
            for w in r.words:
                if w.x0 < lo or w.x0 > hi:
                    continue
                if skip_pin and w.x0 <= pin_cell_right and w.x0 >= pin_x0 - 3:
                    continue
                out.append(w)
        return out

    # 名称右界不能把名称列之后的词吞进来：再按行内 token 连续性约束，见 _join_cell
    def join_cell(ws: list[Word]) -> str:
        ws = sorted(ws, key=lambda w: (round(w.yc / 3.0), w.x0))
        parts: list[str] = []
        for w in ws:
            parts.append(w.text)
        return _join_parts(parts)

    pins: list[ExtractedPin] = []
    warnings: list[str] = []
    for lr in logical:
        if not lr.active:
            continue
        name = join_cell(row_tokens(lr, name_left - 4, name_right))
        # 只保留 pin 列右侧的名称类词元：若名称区间过宽可能混入后续列，
        # 以「行内第一个 ≥ name_left 的巨大跳变」作为截断补偿（见下）
        name = _trim_name(name)
        rest_lo = name_right - 2 if next_idx is not None else name_left + 40
        tail_ws = row_tokens(lr, rest_lo, 9999)
        raw_type, desc = _split_type_desc(tail_ws, rest_lo)
        if not name:
            # 引脚名格留空的行（例如 "Not connected" 无名字的 NC 脚）不能丢：补占位名
            dl = desc.lower()
            if any(k in dl for k in ("not connected", "reserved", "do not connect", "no connect")):
                name = "NC"
            else:
                name = f"PIN{(lr.nums or [0])[0]}"
        bbox = None
        if lr.rows:
            ws0 = lr.rows[0].words
            bbox = (min(w.x0 for w in ws0), min(w.y0 for w in ws0), max(w.x1 for w in ws0), max(w.y1 for w in lr.rows[-1].words))
        pins.append(ExtractedPin(list(lr.nums or []), name, raw_type, desc, cand.page_no, bbox))

    if not pins:
        return None
    _dbg("pin_x0", pin_x0, "pin_x1", pin_x1, "name_left", name_left, "name_right", name_right, "nlogical", len(logical))
    for lr in logical[:12]:
        _dbg("  LR", lr.nums, lr.active, "rows", len(lr.rows), "text", " / ".join(r.text[:40] for r in lr.rows)[:120])
    nums_all = sorted(n for p in pins for n in p.nums)
    if len(nums_all) != len(set(nums_all)):
        warnings.append(f"duplicate pin numbers: {sorted({n for n in nums_all if nums_all.count(n) > 1})[:8]}")
    # 去掉纯占位且编号重复的行（变体列未过滤时）
    pins = _apply_variant_filter(pins, cand, mpn_hint)
    nums_all = sorted(n for p in pins for n in p.nums)
    if nums_all and nums_all != list(range(1, len(nums_all) + 1)):
        missing = sorted(set(range(1, max(nums_all) + 1)) - set(nums_all))
        if missing:
            warnings.append(f"pin numbers not contiguous; missing {missing[:10]}")
    return TableExtraction(pins, cand.page_no, cand.header_text,
                           pin_column=_col_name(cand, pin_x0, pin_x1), columns={},
                           warnings=warnings, pin_x0=pin_x0, pkg_match=pkg_match)


def extract_document_pins(
    doc: "fitz.Document",
    package_hint: str | None = None,
    mpn_hint: str | None = None,
    expected_count: int | None = None,
) -> TableExtraction | None:
    """全文档检索引脚表；对跨页续表（表头重复、同一列几何）自动合并。"""
    cands = find_pin_tables(doc)
    results: list[TableExtraction] = []
    for c in cands:
        try:
            r = extract_table_pins(c, package_hint=package_hint, mpn_hint=mpn_hint, expected_count=expected_count)
        except Exception as exc:  # noqa: BLE001
            _dbg("candidate failed", c.page_no, repr(exc))
            continue
        if r and r.pins:
            results.append(r)
    if not results:
        return None

    def full_score(r: TableExtraction) -> tuple:
        nums = sorted(n for p in r.pins for n in p.nums)
        contig = nums == list(range(1, len(nums) + 1))
        exact = bool(expected_count and len(nums) == expected_count)
        substantial = bool(expected_count is None or len(nums) >= expected_count * 0.5)
        return (r.pkg_match, 1 if (contig and exact) else 0, 1 if (contig and substantial) else 0, len(nums), r.confidence)

    results.sort(key=full_score, reverse=True)
    base = results[0]
    if expected_count and len({n for p in base.pins for n in p.nums}) == expected_count:
        return base
    pins_by_num: dict[int, ExtractedPin] = {}
    for p in base.pins:
        for n in p.nums:
            pins_by_num[n] = p
    from dataclasses import replace as _replace
    # 跨页续表：向前、向后都尝试（base 可能落在中间页），按距 base 的页距优先
    for r in sorted((x for x in results if x.page != base.page and abs(x.page - base.page) <= 10),
                    key=lambda x: (abs(x.page - base.page), x.page)):
        if abs(r.pin_x0 - base.pin_x0) > 4.0:
            continue
        for p in r.pins:
            missing = [n for n in p.nums if n not in pins_by_num]
            if not missing:
                continue
            if len(missing) == len(p.nums):
                pins_by_num.update({n: p for n in missing})
            else:
                pins_by_num.update({n: _replace(p, nums=[n]) for n in missing})
    merged = [pins_by_num[k] for k in sorted(pins_by_num)]
    nums = sorted(pins_by_num)
    missing = sorted(set(range(1, (nums[-1] if nums else 0) + 1)) - set(nums))
    if not missing and (expected_count is None or len(nums) == expected_count):
        warnings: list[str] = []
    else:
        warnings = list(base.warnings)
        if missing:
            warnings.append(f"missing pins after merge: {missing[:12]}")
    return TableExtraction(merged, base.page, base.header_text, base.pin_column, base.columns, warnings, base.pin_x0)


def _digit_repair(band: list[Row], pin_x0: float, pin_x1: float) -> list[Row]:
    """修复被 PDF 排版拆成上下两截的 3 位引脚号（如 "10"(上标) + 数据行 + "0")。

    只在极其严格的形态下触发：单独成行的 1~2 位数字 + 中间一行不含引脚格数字的数据行
    + 单独成行的 1~2 位数字，两数字水平位置相近。
    """
    out = list(band)
    i = 0
    while i + 2 < len(out):
        a, mid, b = out[i], out[i + 1], out[i + 2]
        if (len(a.words) == 1 and len(b.words) == 1
                and a.words[0].text.isdigit() and b.words[0].text.isdigit()
                and len(a.words[0].text) <= 2 and len(b.words[0].text) <= 2
                and 0 <= b.yc - a.yc <= 16
                and all(pin_x0 - 8 <= w.x0 <= pin_x1 + 12 for w in a.words + b.words)
                and abs(a.words[0].x0 - b.words[0].x0) <= 8
                and not any(pin_x0 - 8 <= w.x0 <= pin_x1 + 12 and any(ch.isdigit() for ch in w.text)
                            for w in mid.words)):
            comb = int(a.words[0].text + b.words[0].text)
            if 1 <= comb <= 400:
                w = Word(min(a.words[0].x0, b.words[0].x0), mid.yc - 2,
                         max(a.words[0].x1, b.words[0].x1), mid.yc + 2, str(comb))
                out[i:i + 3] = [Row(mid.yc, sorted([w] + mid.words, key=lambda x: x.x0))]
                i += 1
                continue
        i += 1
    return out


def _col_name(cand: TableCandidate, a: float, b: float) -> str:
    near = [w.text for w in cand.header_words if a - 16 <= w.xc <= b + 28]
    return " ".join(near)[:40] or f"x={a:.0f}"


def _split_type_desc(ws: list[Word], lo: float) -> tuple[str, str]:
    """从名称列右侧的词元里切出 (类型, 描述)。

    规则：按 x0 找第一个列簇作为「类型列」候选；仅当该簇词表很小（≤ 10 种，
    且绝大多数 ≤ 12 字符）时视为类型列，其余全部归描述列。
    """
    if not ws:
        return "", ""
    xs = [w.x0 for w in ws]
    clusters = _cluster_x(xs, gap=6.5)
    first = clusters[0]
    # 收集 first 簇里的所有词
    type_ws: list[Word] = []
    other_ws: list[Word] = []
    bound = first[1] + 5
    # 类型列右界：下一个显著列簇
    for a_, b_ in clusters[1:]:
        if a_ >= first[0] + 12:
            bound = min(bound, a_ - 3)
            break
    for w in ws:
        if first[0] - 1.5 <= w.x0 <= bound:
            type_ws.append(w)
        else:
            other_ws.append(w)
    vocab = {_norm(w.text) for w in type_ws}
    per_row_guess = max(1, len(type_ws) // max(1, len({round(w.yc / 5) for w in type_ws})))
    looks_type = bool(vocab) and len(vocab) <= 10 and all(len(v) <= 12 for v in vocab) and per_row_guess <= 3
    if not looks_type:
        all_ws = sorted(ws, key=lambda w: (round(w.yc / 3.0), w.x0))
        return "", _join_parts([w.text for w in all_ws])
    type_txt = _join_parts([w.text for w in sorted(type_ws, key=lambda w: (round(w.yc / 3.0), w.x0))])
    desc = _join_parts([w.text for w in sorted(other_ws, key=lambda w: (round(w.yc / 3.0), w.x0))])
    return type_txt, desc


def _join_parts(parts: Iterable[str]) -> str:
    out = ""
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if not out:
            out = p
        elif out.endswith(("-", "/", "_")) or p.startswith(("/", ")", ",", ".")):
            out += p
        else:
            out += " " + p
    out = re.sub(r"\s*/\s*", "/", out)
    out = re.sub(r"\s+", " ", out).strip()
    return out


def _trim_name(name: str) -> str:
    # 去掉脚注标记（PC3(7) → PC3）与参与列渗漏的碎片空格
    name = re.sub(r"\s*\(\d{1,2}\)\s*$", "", name)
    name = re.sub(r"\s+", " ", name).strip()
    return name


def _apply_variant_filter(pins: list[ExtractedPin], cand: TableCandidate, mpn_hint: str | None) -> list[ExtractedPin]:
    """若存在同一 pin 号多行（如 MPU-6000/MPU-6050 两列 Y 标记），按 mpn 关键词去重。"""
    from collections import defaultdict
    bynum: dict[int, list[ExtractedPin]] = defaultdict(list)
    for p in pins:
        for n in p.nums:
            bynum[n].append(p)
    dup = {n for n, v in bynum.items() if len({id(x) for x in v}) > 1}
    if not dup:
        return pins
    # 没有额外的列信息时：优先保留名字不含 "/" 变体？——退化为保留首行
    seen: set[int] = set()
    out: list[ExtractedPin] = []
    for p in pins:
        key = tuple(p.nums)
        if any(n in dup for n in p.nums):
            if key in seen:
                continue
            seen.add(key)
        out.append(p)
    return out