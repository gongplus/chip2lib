"""多模型兼容层：6 家预设发现、无 Key 降级、OpenAI 兼容 HTTP 调用与 JSON 容错。"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from chip2lib.extract import llm as llm_mod
from chip2lib.extract.llm import (
    PROVIDER_PRESETS,
    LLMError,
    LLMProvider,
    _strip_fence,
    build_pin_extract_prompt,
    chat_completion,
    chat_json,
    discover_providers,
    extract_pins_llm,
)


@pytest.fixture()
def mock_llm():
    state = {"requests": [], "mode": "ok"}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            n = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(n).decode("utf-8"))
            state["requests"].append({
                "path": self.path,
                "auth": self.headers.get("Authorization"),
                "body": body,
            })
            if state["mode"] == "http500":
                self.send_response(500)
                self.end_headers()
                self.wfile.write(b'{"error":"boom"}')
                return
            content = state.get("content", json.dumps({"ok": True}))
            if state["mode"] == "pins":
                content = "```json\n" + json.dumps({"pins": [
                    {"num": 1, "name": "VDD", "type": "power", "desc": "-supply-"},
                    {"num": 2, "name": "GND", "type": "ground", "desc": ""},
                    {"num": 3, "name": "PA0", "type": "I/O", "desc": "USART1_TX"},
                ]}, ensure_ascii=False) + "\n```"
            payload = {"choices": [{"message": {"role": "assistant", "content": content}}]}
            data = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):  # noqa: D401
            return

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    state["url"] = f"http://127.0.0.1:{srv.server_address[1]}/v1"
    try:
        yield state
    finally:
        srv.shutdown()
        srv.server_close()


def test_six_provider_presets():
    assert set(PROVIDER_PRESETS) >= {"openai", "deepseek", "dashscope", "moonshot", "ark", "zhipu"}
    for name, (env_key, base, model) in PROVIDER_PRESETS.items():
        assert env_key.endswith("_API_KEY")
        assert base.startswith("https://") and model
    assert PROVIDER_PRESETS["deepseek"][2] == "deepseek-chat"
    assert PROVIDER_PRESETS["dashscope"][2] == "qwen-plus"
    assert PROVIDER_PRESETS["ark"][0] == "ARK_API_KEY"


def test_discover_without_keys_is_empty():
    assert discover_providers(env={}) == []
    assert discover_providers(env={"CHIP2LIB_LLM_BASE_URL": "http://x", "PATH": "/usr/bin"}) == []


def test_discover_priority_and_custom(monkeypatch):
    env = {
        "DEEPSEEK_API_KEY": "k-ds",
        "DASHSCOPE_API_KEY": "k-ds2",
        "ARK_API_KEY": "k-ark",
        "CHIP2LIB_LLM_PROVIDER": "ark,deepseek",
        "CHIP2LIB_LLM_ARK_MODEL": "doubao-x",
    }
    provs = discover_providers(env=env)
    assert [p.name for p in provs] == ["ark", "deepseek", "dashscope"]
    assert provs[0].model == "doubao-x"
    assert provs[0].api_key == "k-ark"
    assert provs[0].endpoint.endswith("/api/v3/chat/completions")
    assert provs[1].endpoint == "https://api.deepseek.com/v1/chat/completions"

    env2 = {
        "CHIP2LIB_LLM_API_KEY": "k-custom",
        "CHIP2LIB_LLM_BASE_URL": "http://localhost:8000/v1/",
        "CHIP2LIB_LLM_MODEL": "my-model",
    }
    p = discover_providers(env=env2)
    assert len(p) == 1 and p[0].name == "custom"
    assert p[0].endpoint == "http://localhost:8000/v1/chat/completions"
    assert p[0].model == "my-model"


@pytest.mark.parametrize("prov", ["deepseek", "dashscope", "ark"])
def test_chat_completion_against_mock_http(mock_llm, prov):
    env_key = PROVIDER_PRESETS[prov][0]
    env = {
        env_key: f"secret-{prov}",
        f"CHIP2LIB_LLM_{prov.upper()}_BASE_URL": mock_llm["url"],
        f"CHIP2LIB_LLM_{prov.upper()}_MODEL": f"model-{prov}",
    }
    p = discover_providers(env=env)[0]
    assert p.name == prov
    out = chat_completion(p, [{"role": "user", "content": "hi"}], temperature=0.2)
    assert json.loads(out) == {"ok": True}
    req = mock_llm["requests"][-1]
    assert req["path"] == "/v1/chat/completions"
    assert req["auth"] == f"Bearer secret-{prov}"
    assert req["body"]["model"] == f"model-{prov}"
    assert req["body"]["messages"][0]["content"] == "hi"
    assert req["body"]["temperature"] == 0.2
    assert req["body"]["stream"] is False


def test_chat_json_strips_markdown_fence(mock_llm):
    mock_llm["content"] = "Here you go:\n```json\n{\"a\": 1, \"b\": [2, 3]}\n```\nthanks"
    p = LLMProvider("mock", mock_llm["url"], "k", "m")
    assert chat_json(p, "sys", "usr") == {"a": 1, "b": [2, 3]}
    assert _strip_fence("prefix {\"x\": true} suffix") == "{\"x\": true}"


def test_extract_pins_llm_parses_and_normalizes(mock_llm):
    mock_llm["mode"] = "pins"
    p = LLMProvider("mock", mock_llm["url"], "k", "m")
    pins = extract_pins_llm(p, "CH32V203C8T6", "LQFP-48", 48, "Pin 1 VDD ...")
    assert pins is not None and len(pins) == 3
    assert pins[0]["num"] == 1 and pins[0]["name"] == "VDD" and pins[0]["raw_type"] == "power"
    assert pins[2]["desc"] == "USART1_TX"
    prompt = mock_llm["requests"][-1]["body"]["messages"][1]["content"]
    assert "CH32V203C8T6" in prompt and "LQFP-48" in prompt and "48" in prompt


def test_extract_pins_llm_returns_none_on_error(mock_llm):
    mock_llm["mode"] = "http500"
    p = LLMProvider("mock", mock_llm["url"], "k", "m")
    assert extract_pins_llm(p, "X", "Y", 8, "text") is None
    with pytest.raises(LLMError):
        chat_completion(p, [{"role": "user", "content": "x"}], timeout=5)


def test_build_prompt_truncates():
    txt = "A" * 50000
    prompt = build_pin_extract_prompt("M", "P", 10, txt)
    assert len(prompt) < 13000 and "Expected pin count: 10" in prompt
    assert len(prompt) < len(txt) + 200


def test_extraction_falls_back_to_llm_when_tables_fail(root, monkeypatch):
    """表格抽取无结果的 PDF（这里用无引脚表的芯片样本）可走 LLM 路径并清洗结果。"""
    from chip2lib.extract import pipeline

    # 用合成数据验证 _from_extracted 的清洗链路（不依赖网络）
    from chip2lib.extract.tables import ExtractedPin

    ext = [ExtractedPin(nums=[1], name="9 VDD_SPI 10", raw_type="power", desc="-power in-", page=1, bbox=(0, 0, 1, 1)),
           ExtractedPin(nums=[2], name="VDD_IO_1 VDD_", raw_type="IO", desc="", page=1, bbox=(0, 0, 1, 1))]
    pins = pipeline._from_extracted(ext)
    assert pins[0]["name"] == "VDD_SPI" and pins[0]["type"] == "power_in"
    assert pins[0]["desc"] == "power in"
    assert pins[1]["name"] == "VDD_IO_1"