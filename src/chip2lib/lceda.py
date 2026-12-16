"""lceda-pro CLI 桥接（Windows / 嘉立创 EDA 专业版 4.1.x）。

所有调用都回归一 JSON 信封 ``{ok, value, error}``：

* ``doctor`` / ``format validate`` 直接返回；
* ``open --path <工程> --headless true`` 返回 ``sessionId``；
* ``invoke --session <id> --code-file <js>`` 在编辑器命令空间执行脚本，
  脚本顶层可 ``await``，用 ``return`` 返回 JSON 值；
* ``session close --session <id> --destroy true`` 销毁无头会话。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

_WIN_CANDIDATES = [
    r"C:\Program Files\lceda-pro\lceda-pro.exe",
    r"C:\Program Files\EasyEDA Pro\easyeda-pro.exe",
    r"C:\Program Files\easyeda-pro\easyeda-pro.exe",
    r"D:\lceda-pro-4.1.128\lceda-pro.exe",
]


def find_cli(explicit: str | None = None) -> str:
    cands: list[str] = []
    if explicit:
        cands.append(explicit)
    for env in ("LCEDA_PRO_CLI", "EASYEDA_PRO_CLI"):
        if os.environ.get(env):
            cands.append(os.environ[env])
    cands.extend(_WIN_CANDIDATES)
    for name in ("lceda-pro", "easyeda-pro"):
        w = shutil.which(name)
        if w:
            cands.append(w)
    for c in cands:
        if Path(c).exists():
            return c
    raise FileNotFoundError("未找到 lceda-pro CLI，可用 --cli 或环境变量 LCEDA_PRO_CLI 指定路径")


def _parse_envelope(stdout: str) -> dict:
    text = (stdout or "").strip()
    if not text:
        return {"ok": False, "error": {"code": "EMPTY_OUTPUT", "message": "CLI 无输出"}}
    try:
        return json.loads(text)
    except Exception:
        pass
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except Exception:
                continue
    return {"ok": False, "error": {"code": "UNPARSEABLE_OUTPUT", "message": text[:600]}}


class LcedaCli:
    def __init__(self, cli: str | None = None, scratch: str | Path | None = None) -> None:
        self.bin = find_cli(cli)
        self.scratch = Path(scratch or tempfile.gettempdir()) / "chip2lib_eda"
        self.scratch.mkdir(parents=True, exist_ok=True)

    # ---- 原生命令 -------------------------------------------------------
    def run(self, args: list[str], timeout: float = 120) -> dict:
        try:
            proc = subprocess.run(
                [self.bin, *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                cwd=str(self.scratch),
            )
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": {"code": "TIMEOUT", "message": f"CLI timeout: {args[:2]}"}}
        env = _parse_envelope(proc.stdout)
        env.setdefault("_returncode", proc.returncode)
        return env

    def doctor(self) -> dict:
        return self.run(["doctor"], timeout=30)

    def version(self) -> str | None:
        env = self.doctor()
        if env.get("ok"):
            return env.get("value", {}).get("bridgeVersion")
        return None

    def format_validate(self, file: str | Path, max_problems: int = 50) -> dict:
        # CLI 子进程的 cwd 是临时目录，必须传绝对路径，否则相对路径会找不到文件
        p = Path(file).resolve()
        env = self.run(["format", "validate", "--file", str(p), "--max-problems", str(max_problems)], timeout=60)
        return env

    # ---- 会话 -----------------------------------------------------------
    def open(self, project_path: str | Path, headless: bool = True, timeout: float = 120) -> str:
        p = Path(project_path).resolve()
        if p.is_dir():
            idx = sorted(p.glob("*.eprj3"))
            if idx:
                p = idx[0]
        env = self.run(["open", "--path", str(p), "--headless", "true" if headless else "false"], timeout=timeout)
        if not env.get("ok") or not env.get("value", {}).get("sessionId"):
            raise RuntimeError(f"lceda-pro open 失败: {json.dumps(env.get('error') or env, ensure_ascii=False)[:500]}")
        time.sleep(0.8)
        return env["value"]["sessionId"]

    def invoke(self, session_id: str, code: str, timeout: float = 120) -> Any:
        """在编辑器命令空间执行脚本（函数体，顶层可 await，return 返回值）。"""
        code_file = self.scratch / f"invoke_{os.getpid()}_{int(time.time()*1000)}.js"
        code_file.write_text("'use strict';\n" + code + "\n", encoding="utf-8")
        try:
            env = self.run(
                ["invoke", "--session", session_id, "--code-file", str(code_file), "--timeout", str(int(timeout * 1000))],
                timeout=timeout + 30,
            )
        finally:
            try:
                code_file.unlink()
            except OSError:
                pass
        if not env.get("ok"):
            raise RuntimeError(f"invoke 失败: {json.dumps(env.get('error') or env, ensure_ascii=False)[:800]}")
        return env.get("value")

    def close(self, session_id: str | None) -> None:
        if not session_id:
            return
        self.run(["session", "close", "--session", str(session_id), "--destroy", "true"], timeout=30)

    @contextmanager
    def session(self, project_path: str | Path, headless: bool = True, timeout: float = 120) -> Iterator[str]:
        sid = self.open(project_path, headless=headless, timeout=timeout)
        try:
            yield sid
        finally:
            self.close(sid)

    # ---- 常用封装 -------------------------------------------------------
    def validate_project_files(self, project_dir: str | Path) -> dict[str, dict]:
        """对工程内所有 .esch2 / .epcb2 / .ecfg 跑 format validate。"""
        d = Path(project_dir).resolve()
        out: dict[str, dict] = {}
        for f in sorted(list(d.rglob("*.esch2")) + list(d.rglob("*.epcb2")) + list(d.rglob("*.ecfg"))):
            env = self.format_validate(f)
            val = env.get("value") or {}
            out[str(f.relative_to(d))] = {
                "ok": bool(env.get("ok")) and bool(val.get("ok", True)),
                "summary": val.get("summary", {}),
                "problems": [p for p in val.get("problems", []) if p.get("severity") == "error"],
            }
        return out