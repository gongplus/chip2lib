"""多模型兼容的 LLM 增强层（OpenAI 兼容 Chat Completions 协议）。

支持 6 家厂商的预设（base_url / 模型 / API Key 环境变量），任何 OpenAI 兼容
端点都可用 ``CHIP2LIB_LLM_BASE_URL`` / ``CHIP2LIB_LLM_API_KEY`` /
``CHIP2LIB_LLM_MODEL`` 接入。没有可用 Key 时 :func:`discover_providers` 返回空列表，
上层自动降级为确定性规则抽取（无网络、可重复）。
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

# (env_key, base_url, default_model)
PROVIDER_PRESETS: dict[str, tuple[str, str, str]] = {
    "openai": ("OPENAI_API_KEY", "https://api.openai.com/v1", "gpt-4o-mini"),
    "deepseek": ("DEEPSEEK_API_KEY", "https://api.deepseek.com/v1", "deepseek-chat"),
    "dashscope": ("DASHSCOPE_API_KEY", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus"),
    "moonshot": ("MOONSHOT_API_KEY", "https://api.moonshot.cn/v1", "moonshot-v1-8k"),
    "ark": ("ARK_API_KEY", "https://ark.cn-beijing.volces.com/api/v3", "doubao-1-5-pro-32k-250115"),
    "zhipu": ("ZHIPU_API_KEY", "https://open.bigmodel.cn/api/paas/v4", "glm-4-flash"),
}


class LLMError(RuntimeError):
    pass


@dataclass
class LLMProvider:
    name: str
    base_url: str
    api_key: str
    model: str
    timeout: float = 60.0

    @property
    def endpoint(self) -> str:
        return self.base_url.rstrip("/") + "/chat/completions"


def discover_providers(env: dict[str, str] | None = None) -> list[LLMProvider]:
    """按 ``CHIP2LIB_LLM_PROVIDER`` 优先顺序发现可用模型（无 Key 的跳过）。"""
    env = dict(os.environ) if env is None else env
    out: list[LLMProvider] = []
    order = env.get("CHIP2LIB_LLM_PROVIDER", "").strip()
    prefer = [p.strip().lower() for p in re.split(r"[,;]", order) if p.strip()]
    names = prefer + [n for n in PROVIDER_PRESETS if n not in prefer]
    for name in names:
        if name not in PROVIDER_PRESETS:
            continue
        env_key, base, model = PROVIDER_PRESETS[name]
        key = env.get(env_key, "").strip()
        if not key:
            continue
        out.append(LLMProvider(
            name=name,
            base_url=env.get(f"CHIP2LIB_LLM_{name.upper()}_BASE_URL", base),
            api_key=key,
            model=env.get(f"CHIP2LIB_LLM_{name.upper()}_MODEL", model),
        ))
    if env.get("CHIP2LIB_LLM_API_KEY", "").strip() and env.get("CHIP2LIB_LLM_BASE_URL", "").strip():
        out.append(LLMProvider(
            name="custom",
            base_url=env["CHIP2LIB_LLM_BASE_URL"],
            api_key=env["CHIP2LIB_LLM_API_KEY"],
            model=env.get("CHIP2LIB_LLM_MODEL", "gpt-4o-mini"),
        ))
    return out


def chat_completion(provider: LLMProvider, messages: list[dict[str, str]], *,
                    temperature: float = 0.0, timeout: float | None = None) -> str:
    """调用 OpenAI 兼容 ``/chat/completions``，返回助手文本。"""
    payload = json.dumps({
        "model": provider.model,
        "messages": messages,
        "temperature": temperature,
        "stream": False,
    }).encode("utf-8")
    req = urllib.request.Request(
        provider.endpoint, data=payload, method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {provider.api_key}",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout or provider.timeout) as resp:  # noqa: S310
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:  # noqa: PERF203
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise LLMError(f"{provider.name} HTTP {exc.code}: {detail}") from exc
    except Exception as exc:  # noqa: BLE001
        raise LLMError(f"{provider.name} request failed: {exc}") from exc
    try:
        data = json.loads(raw)
        return data["choices"][0]["message"]["content"] or ""
    except Exception as exc:  # noqa: BLE001
        raise LLMError(f"{provider.name} unexpected response: {raw[:200]}") from exc


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S | re.I)


def _strip_fence(text: str) -> str:
    m = _FENCE.search(text)
    if m:
        return m.group(1).strip()
    i, j = text.find("{"), text.rfind("}")
    if i != -1 and j > i:
        return text[i:j + 1]
    return text.strip()


def chat_json(provider: LLMProvider, system: str, user: str, **kw: Any) -> Any:
    txt = chat_completion(provider, [{"role": "system", "content": system},
                                     {"role": "user", "content": user}], **kw)
    return json.loads(_strip_fence(txt))


PIN_EXTRACT_SYSTEM = (
    "You are an electronics datasheet extraction engine. Extract the complete pin table. "
    "Return STRICT JSON only: {\"pins\":[{\"num\":int,\"name\":str,\"type\":str,\"desc\":str}]}. "
    "Do not invent pins; keep names exactly as printed; 'num' is the package pin number."
)


def build_pin_extract_prompt(mpn: str, package: str, pin_count: int, pages_text: str) -> str:
    return (
        f"Chip: {mpn}\nPackage: {package}\nExpected pin count: {pin_count}\n"
        f"Datasheet excerpt:\n---\n{pages_text[:12000]}\n---\n"
        "Extract every pin of this package. Output the JSON object."
    )


def extract_pins_llm(provider: LLMProvider, mpn: str, package: str, pin_count: int,
                     pages_text: str) -> list[dict[str, Any]] | None:
    """用 LLM 从页面文本里抽引脚表；失败返回 None（由上层降级）。"""
    try:
        data = chat_json(provider, PIN_EXTRACT_SYSTEM,
                         build_pin_extract_prompt(mpn, package, pin_count, pages_text))
    except Exception:  # noqa: BLE001
        return None
    pins = data.get("pins") if isinstance(data, dict) else None
    if not isinstance(pins, list) or not pins:
        return None
    out = []
    for p in pins:
        if not isinstance(p, dict):
            continue
        try:
            num = int(p.get("num"))
        except Exception:  # noqa: BLE001
            continue
        out.append({"num": num, "name": str(p.get("name", "")).strip(),
                    "raw_type": str(p.get("type", "")).strip(),
                    "desc": str(p.get("desc", "")).strip()})
    return out or None