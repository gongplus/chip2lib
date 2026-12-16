"""lceda-pro 无头验证：`format validate` + 原理图/PCB DRC + 网表导出与比对。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .lceda import LcedaCli

_JS = r"""
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
async function pagesOf(){
  for (let i = 0; i < 40; i++) {
    try {
      const p = await eda.dmt_Schematic.getAllSchematicPagesInfo();
      if (p && p.length) return p;
    } catch (e) {}
    await sleep(500);
  }
  return [];
}
const out = {};
try {
  const pages = await pagesOf();
  out.schPages = pages ? pages.length : 0;
  if (pages && pages.length) {
    await eda.dmt_EditorControl.openDocument(pages[0].uuid);
    await sleep(2500);
    try { out.schDrc = await eda.sch_Drc.check(true, false, true); }
    catch (e) { out.schDrcErr = String(e && e.message || e); }
    try {
      const t = await eda.sch_ManufactureData.getNetlistFile('netlist', 'JLCEDA').then(f => f.text());
      out.netlist = JSON.parse(t);
    } catch (e) { out.netErr = String(e && e.message || e); }
  }
} catch (e) { out.schErr = String(e && e.message || e); }
try {
  const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
  out.pcbCount = pcbs ? pcbs.length : 0;
  if (pcbs && pcbs.length) {
    await eda.dmt_EditorControl.openDocument(pcbs[0].uuid);
    await sleep(2500);
    try { out.pcbDrc = await eda.pcb_Drc.check(true, false, true); }
    catch (e) { out.pcbDrcErr = String(e && e.message || e); }
  }
} catch (e) { out.pcbErr = String(e && e.message || e); }
return out;
"""


def drc_errors(drc: Any) -> list[Any]:
    """把 sch_Drc / pcb_Drc 的返回兼容成「问题列表」。"""
    if drc is None:
        return []
    if isinstance(drc, list):
        return drc
    if isinstance(drc, dict):
        for key in ("errors", "problems", "items", "list", "drcErrors", "result"):
            v = drc.get(key)
            if isinstance(v, list):
                return v
        # 空对象 / 仅含 ok:true 视为无问题
        if drc.get("ok") in (True, None) and not any(
                k for k in drc if k not in ("ok", "passed", "count", "elapsed", "elapsedMs")):
            return []
        return [drc]
    return [drc]


def parse_netlist(raw: Any) -> dict[str, dict[str, str]]:
    """把 lceda netlist JSON 归一化为 ``{refdes: {pin: net}}``。"""
    out: dict[str, dict[str, str]] = {}
    if not isinstance(raw, dict):
        return out
    comps = raw.get("components") or {}
    if isinstance(comps, list):
        it = [(c.get("designator") or c.get("refdes") or str(i), c) for i, c in enumerate(comps)]
    else:
        it = list(comps.items())
    for cid, c in it:
        if not isinstance(c, dict):
            continue
        props = c.get("props") if isinstance(c.get("props"), dict) else {}
        ref = c.get("designator") or c.get("refdes") or props.get("Designator") or cid
        pins = c.get("pinInfoMap") or c.get("pins") or {}
        pmap: dict[str, str] = {}
        if isinstance(pins, dict):
            for k, v in pins.items():
                if isinstance(v, dict):
                    num = str(v.get("number", v.get("pinNumber", k)))
                    pmap[num] = str(v.get("net") or "")
                else:
                    pmap[str(k)] = str(v or "")
        elif isinstance(pins, list):
            for v in pins:
                if isinstance(v, dict):
                    num = str(v.get("number", v.get("pinNumber", v.get("pin", ""))))
                    pmap[num] = str(v.get("net") or "")
        out[ref] = pmap
    return out


def compare_design_nets(netlist: dict[str, dict[str, str]], expected: dict[str, list[tuple[str, int]]],
                        *, ignore_single: bool = True) -> dict:
    """比对设计网表与 lceda 导出的网表；返回缺失/错网/多余连接清单。"""
    exp_pin: dict[tuple[str, str], str] = {}
    for net, pins in expected.items():
        for ref, num in pins:
            exp_pin[(ref, str(num))] = net
    actual: dict[tuple[str, str], str] = {}
    for ref, pm in netlist.items():
        for num, net in pm.items():
            if net:
                actual[(ref, str(num))] = net
    missing = sorted(list(k) for k in exp_pin if k not in actual)
    wrong = sorted((k[0], k[1], exp_pin[k], actual[k]) for k in exp_pin if k in actual and actual[k] != exp_pin[k])
    extra = sorted((k[0], k[1], actual[k]) for k in actual if k not in exp_pin)
    # 网络名是否一致（按每个期望网络在导出网表中的实际网络名集合比较；同名端口应保持一致）
    bad_nets = sorted(k for k in exp_pin if k in actual and actual[k] != exp_pin[k])
    return {
        "ok": not missing and not wrong and not extra,
        "expected_pins": len(exp_pin),
        "actual_pins": len(actual),
        "missing": missing,
        "wrong": wrong,
        "extra": extra,
        "wrong_pins": len(bad_nets),
    }


def parse_pcb_pad_nets(pcb_text: str) -> dict[str, dict[str, str]]:
    """从 ``.epcb2`` 的 PAD_NET 记录解析 ``{refdes: {pad: net}}``。"""
    import json

    from .eprj3 import read_records
    comp_des: dict[str, str] = {}
    pad_nets: dict[str, dict[str, str]] = {}
    for head, body in read_records(pcb_text):
        t = head.get("type")
        if t == "ATTR" and isinstance(body, dict) and body.get("key") == "Designator":
            parent = body.get("parentId")
            if parent:
                comp_des[parent] = str(body.get("value") or "")
        elif t == "PAD_NET":
            try:
                parts = json.loads(head.get("id") or "[]")
            except Exception:
                continue
            if isinstance(parts, list) and len(parts) >= 4 and parts[0] == "PAD_NET":
                net = (body or {}).get("padNet") or ""
                pad_nets.setdefault(parts[1], {})[str(parts[2])] = str(net)
    return {comp_des.get(cid, cid): pm for cid, pm in pad_nets.items()}


def compare_pin_nets(sch: dict[str, dict[str, str]], pcb: dict[str, dict[str, str]]) -> dict:
    """比较原理图网表与 PCB 焊盘网络（只看非空网络）。"""
    sch_pairs = {(r, str(p)): n for r, pm in sch.items() for p, n in pm.items() if n}
    pcb_pairs = {(r, str(p)): n for r, pm in pcb.items() for p, n in pm.items() if n}
    missing = sorted(k for k in sch_pairs if k not in pcb_pairs)
    extra = sorted(k for k in pcb_pairs if k not in sch_pairs)
    diff = sorted((k[0], k[1], sch_pairs[k], pcb_pairs[k]) for k in sch_pairs
                  if k in pcb_pairs and pcb_pairs[k] != sch_pairs[k])
    return {"ok": not missing and not extra and not diff, "sch_pins": len(sch_pairs),
            "pcb_pins": len(pcb_pairs), "missing": missing, "extra": extra, "diff": diff}


def verify_project(project_dir: str | Path, *, cli: LcedaCli | None = None,
                   timeout: int = 180) -> dict:
    """对一个 .eprj3 工程做完整验证，返回可序列化报告。"""
    d = Path(project_dir).resolve()
    cli = cli or LcedaCli()
    fmt = cli.validate_project_files(d)
    report: dict[str, Any] = {
        "project": str(d),
        "format_ok": bool(fmt) and all(v["ok"] for v in fmt.values()),
        "format": fmt,
        "lceda_ok": False,
    }
    try:
        with cli.session(d) as sid:
            res = cli.invoke(sid, _JS, timeout=timeout)
        report.update(res or {})
        report["lceda_ok"] = True
        report["netlist_parsed"] = parse_netlist(report.get("netlist"))
        report["sch_drc_errors"] = drc_errors(report.get("schDrc"))
        report["pcb_drc_errors"] = drc_errors(report.get("pcbDrc"))
        pcb_files = sorted((d / "pcb").glob("*.epcb2")) if (d / "pcb").exists() else []
        if pcb_files:
            pcb_nets = parse_pcb_pad_nets(pcb_files[0].read_text(encoding="utf-8"))
            report["pcb_pad_nets"] = pcb_nets
            report["pcb_vs_sch"] = compare_pin_nets(report["netlist_parsed"], pcb_nets)
    except Exception as exc:  # noqa: BLE001
        report["error"] = str(exc)
    return report


def summarize_report(rep: dict) -> dict:
    """精简报告（去掉完整网表原始 JSON），方便写入 bench/verify.json。"""
    out = {k: v for k, v in rep.items() if k not in ("netlist", "pcb_pad_nets")}
    nl = out.get("netlist_parsed") or {}
    out["component_count"] = len(nl)
    out["connected_pins"] = sum(1 for pm in nl.values() for v in pm.values() if v)
    out["sch_drc_count"] = len(out.get("sch_drc_errors", []))
    out["pcb_drc_count"] = len(out.get("pcb_drc_errors", []))
    # 未布线的连通性报错（Connection/No Connection/Netlist Error）属于 PCB 未布线阶段的正常现象，
    # 单独归类，避免与「设计错误」混淆。
    unrouted = 0
    other = 0
    for item in out.get("pcb_drc_errors", []):
        s = str(item)
        if any(k in s for k in ("Connection Error", "No Connection", "Netlist Error")):
            unrouted += 1
        else:
            other += 1
    out["pcb_drc_unrouted"] = unrouted
    out["pcb_drc_other"] = other
    return out