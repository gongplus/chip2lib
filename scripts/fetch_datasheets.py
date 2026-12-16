"""下载 12 颗基准芯片的数据手册并把来源元数据写入 datasheets/index.json。

数据来源：立创商城公开商品详情接口（返回商品型号 / 品牌 / 封装 / 数据手册 PDF 地址）。
用法：
    python scripts/fetch_datasheets.py            # 下载缺失的 PDF 并刷新 index
    python scripts/fetch_datasheets.py --force    # 全部重新下载
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "datasheets"
INDEX = OUT_DIR / "index.json"
API = "https://wmsc.lcsc.com/ftps/wm/product/detail?productCode={code}"

# 12 颗基准芯片：case 1/2/3 是三个端到端案例，其余覆盖常见封装族。
CHIPS = [
    # (key, manufacturer_part, lcsc_code, role)
    ("ch32v203c8t6",   "CH32V203C8T6",   "C3001172", "case1: LQFP-48 MCU"),
    ("esp32-c3",       "ESP32-C3",       "C2838500", "case2: QFN-32 + EP SoC"),
    ("me6211c33m5g-n", "ME6211C33M5G-N", "C82942",   "case3: SOT-23-5 LDO"),
    ("stm32f103rct6",  "STM32F103RCT6",  "C8323",    "LQFP-64 MCU"),
    ("stm32f103vet6",  "STM32F103VET6",  "C8308",    "LQFP-100 MCU"),
    ("w25q64jvssiq",   "W25Q64JVSSIQ",   "C179171",  "SOP-8 / SOIC-8 208mil Flash"),
    ("ch340c",         "CH340C",         "C84681",   "SOP-16 USB-UART"),
    ("2n7002",         "2N7002",         "C8545",    "SOT-23-3 MOSFET"),
    ("ams1117-3.3",    "AMS1117-3.3",    "C6186",    "SOT-223 LDO"),
    ("mpu6050",        "MPU-6050",       "C24112",   "QFN-24 IMU"),
    ("w25q64jvzpiq",   "W25Q64JVZPIQ",   "C2940197", "WSON-8-EP 5x6 Flash"),
    ("usblc6-2sc6",    "USBLC6-2SC6",    "C7519",    "SOT-23-6 ESD"),
]


def fetch_meta(sess: requests.Session, code: str) -> dict:
    r = sess.get(API.format(code=code), timeout=30)
    r.raise_for_status()
    d = (r.json() or {}).get("result") or {}
    if not d:
        raise RuntimeError(f"LCSC 无此商品: {code}")
    pkg = ""
    for p in d.get("paramVOList") or []:
        if p.get("paramNameEn") in ("Package", "Packaging") or p.get("paramName") == "封装":
            pkg = p.get("paramValueEn") or p.get("paramValue") or ""
            if pkg:
                break
    return {
        "lcsc": d.get("productCode") or code,
        "mpn": d.get("productModel") or "",
        "brand": d.get("brandNameEn") or d.get("brandName") or "",
        "package": pkg,
        "pdf_url": d.get("pdfUrl") or "",
        "lcsc_url": f"https://item.szlcsc.com/{d.get('productCode') or code}.html",
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    sess = requests.Session()
    sess.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) chip2lib/0.1"})

    index = {}
    if INDEX.exists():
        index = json.loads(INDEX.read_text(encoding="utf-8"))
    ok = 0
    for key, mpn, code, role in CHIPS:
        pdf_path = OUT_DIR / f"{key}.pdf"
        entry = index.get(key, {})
        try:
            meta = fetch_meta(sess, code)
            if not meta["pdf_url"]:
                # 详情接口偶尔不给 pdfUrl：退回 LCSC 通用 pdf 下载地址
                meta["pdf_url"] = f"https://datasheet.lcsc.com/lcsc/{meta['mpn']}.pdf"
            if args.force or not pdf_path.exists() or pdf_path.stat().st_size < 10_000:
                rr = sess.get(meta["pdf_url"], timeout=90)
                rr.raise_for_status()
                if rr.content[:4] != b"%PDF":
                    raise RuntimeError(f"返回内容不是 PDF: {rr.content[:40]!r}")
                pdf_path.write_bytes(rr.content)
            entry = {
                "key": key, "mpn": meta["mpn"] or mpn, "brand": meta["brand"],
                "package": meta["package"], "lcsc": meta["lcsc"], "role": role,
                "file": f"datasheets/{key}.pdf", "bytes": pdf_path.stat().st_size,
                "sha256": hashlib.sha256(pdf_path.read_bytes()).hexdigest(),
                "pdf_url": meta["pdf_url"], "lcsc_url": meta["lcsc_url"],
                "fetched_at": time.strftime("%Y-%m-%d"),
            }
            index[key] = entry
            ok += 1
            print(f"[ok] {key:16s} {entry['mpn']:18s} {entry['brand']:16s} {entry['package']:16s} {entry['bytes']//1024:5d} KB")
        except Exception as e:  # noqa: BLE001
            print(f"[FAIL] {key} ({code}): {e}", file=sys.stderr)
    INDEX.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"done: {ok}/{len(CHIPS)}; index -> {INDEX}")
    return 0 if ok == len(CHIPS) else 1


if __name__ == "__main__":
    raise SystemExit(main())