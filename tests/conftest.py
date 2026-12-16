from __future__ import annotations

import json
from pathlib import Path

import pytest

from chip2lib.cases import load_chips
from chip2lib.model import ChipSpec

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def chip_map() -> dict[str, ChipSpec]:
    return load_chips(ROOT / "chips")


@pytest.fixture(scope="session")
def chips(chip_map) -> list[ChipSpec]:
    return [chip_map[k] for k in sorted(chip_map)]


@pytest.fixture()
def sample_netlist():
    p = ROOT / "cases" / "ch340c-usb-uart"
    files = sorted((p / "sch").rglob("P1.esch2"))
    if files:
        return {"sch": str(files[0])}
    return {}