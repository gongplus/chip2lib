"""CLI 端到端：version / doctor / check / mutate / rules / extract / build 命令。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from chip2lib.cli import app

ROOT = Path(__file__).resolve().parents[1]
runner = CliRunner()


def _run(*args, **kw):
    return runner.invoke(app, list(args), catch_exceptions=False, **kw)


def test_version():
    r = _run("version")
    assert r.exit_code == 0 and r.stdout.startswith("chip2lib ")


def test_doctor_environment():
    r = _run("doctor", "--root", str(ROOT))
    assert r.exit_code == 0, r.stdout
    assert "chips: 12" in r.stdout
    assert "LLM 预设" in r.stdout


def test_check_ok_and_unknown():
    r = _run("check", "ch32v203c8t6", "--root", str(ROOT))
    assert r.exit_code == 0, r.stdout
    assert "OK" in r.stdout and "rows=0" not in r.stdout
    r2 = _run("check", "no-such-chip", "--root", str(ROOT))
    assert r2.exit_code == 2


def test_check_multi_alias_by_mpn_and_lcsc(chip_map):
    c = chip_map["ch32v203c8t6"]
    r = _run("check", c.mpn.lower(), c.lcsc, "--root", str(ROOT))
    assert r.exit_code == 0, r.stdout
    assert r.stdout.count("OK") == 1  # 同一颗芯片去重


def test_mutate_single_chip():
    r = _run("mutate", "esp32-c3", "--root", str(ROOT))
    assert r.exit_code == 0, r.stdout
    assert "OK" in r.stdout and "FAIL" not in r.stdout


def test_rules_generate_and_benchmark(tmp_path):
    r = _run("rules", "ch32v203c8t6", "ch340c", "--root", str(ROOT), "--out", str(tmp_path), "--benchmark")
    assert r.exit_code == 0, r.stdout
    assert "命中 72/72" in r.stdout
    for key in ("ch32v203c8t6", "ch340c"):
        assert (tmp_path / f"{key}.yaml").exists()
        assert (tmp_path / f"{key}.md").exists()
    assert not (tmp_path / "esp32-c3.yaml").exists()


def test_extract_cli(tmp_path, root):
    from chip2lib.cases import load_chips

    c = load_chips(root / "chips")["esp32-c3"]
    pdf = root / c.datasheet.file
    out = tmp_path / "esp32.json"
    r = _run("extract", str(pdf), "--package", c.package.name, "--mpn", c.mpn, "--pins", str(c.package.pin_count),
             "--no-llm", "--out", str(out))
    assert r.exit_code == 0, r.stdout
    assert "method=tables" in r.stdout
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["method"] == "tables" and len(data["pins"]) == 33  # 32 脚 + EP


def test_build_library_and_case(tmp_path):
    lib = tmp_path / "lib"
    r = _run("build", "--root", str(ROOT), "--library", "--out", str(lib))
    assert r.exit_code == 0, r.stdout
    assert (lib / "chip2lib_Library.eprj3").exists()
    assert "12 颗芯片" in r.stdout

    case_dir = tmp_path / "case"
    r2 = _run("build", "--root", str(ROOT), "--case", "ch340c-usb-uart", "--out", str(case_dir))
    assert r2.exit_code == 0, r2.stdout
    assert (case_dir / "ch340c-usb-uart.eprj3").exists()
    assert "layout_issues=0" in r2.stdout


def test_build_unknown_case(tmp_path):
    r = _run("build", "--root", str(ROOT), "--case", "nope", "--out", str(tmp_path))
    assert r.exit_code == 2


def test_verify_help_exposes_options():
    r = _run("verify", "--help")
    assert r.exit_code == 0
    assert "--case" in r.stdout and "--json" in r.stdout


def test_bench_help_exposes_skip_lceda():
    r = _run("bench", "--help")
    assert r.exit_code == 0 and "--skip-lceda" in r.stdout