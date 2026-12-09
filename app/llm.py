"""Multi-provider LLM layer with automatic fallback.

Works with any API key: set DOCAI_LLM_PROVIDERS to the providers to try, in order.

  Provider     | Key variable           | API style
  ------------ | ---------------------- | ----------------------------------------------
  groq         | GROQ_API_KEY           | OpenAI-compatible
  openai       | OPENAI_API_KEY         | OpenAI-compatible
  gemini       | GEMINI_API_KEY         | OpenAI-compatible (Google's /openai endpoint)
  mistral      | MISTRAL_API_KEY        | OpenAI-compatible
  deepseek     | DEEPSEEK_API_KEY       | OpenAI-compatible
  openrouter   | OPENROUTER_API_KEY     | OpenAI-compatible (hundreds of models)
  anthropic    | ANTHROPIC_API_KEY      | Anthropic Messages API (native adapter)
  openai_compat| DOCAI_OPENAI_COMPAT_*  | any other endpoint: Azure OpenAI, vLLM, LM Studio, LiteLLM, company gateway
  custom       | DOCAI_CUSTOM_PROVIDER  | your own function "module:function"
  ollama       | (none)                 | local models, offline fallback

Every provider returns the same message shape, so callers never care which one answered:
    {"content": str, "tool_calls": [{"id": str, "function": {"name": str, "arguments": dict}}],
     "provider": str, "model": str}

Behaviour:
* A provider without a key is skipped (not counted as a failure).
* 429 / 503 -> wait for Retry-After (capped) and retry; other 4xx -> next provider at once
  (replaying a bad request or a wrong key never helps).
* Each provider has its own retries/timeout; per-provider health counters feed /health.
* All providers failed -> LLMError. Nothing is ever invented in its place.
"""
from __future__ import annotations

import importlib
import json
import os
import re
import time
from dataclasses import dataclass, field

import httpx

from . import config


class LLMError(RuntimeError):
    pass


class ProviderConfigError(LLMError):
    """Wrong settings (unknown provider, bad custom hook). Never retried."""


# ---------------------------------------------------------------- provider settings
PRESETS = {
    # name: (base_url, key env var, default model)
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY", "qwen/qwen3-32b"),
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY", "gpt-4o-mini"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY", "gemini-2.5-flash"),
    "mistral": ("https://api.mistral.ai/v1", "MISTRAL_API_KEY", "mistral-small-latest"),
    "deepseek": ("https://api.deepseek.com/v1", "DEEPSEEK_API_KEY", "deepseek-chat"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "qwen/qwen3-32b"),
}
KNOWN = (*PRESETS, "anthropic", "openai_compat", "custom", "ollama")


def _env(name: str, default=None):
    v = os.environ.get(name)
    return v if v not in (None, "") else default


@dataclass
class Provider:
    name: str
    model: str | None
    api_key: str | None = None
    base_url: str = ""
    timeout: float = 60.0
    retries: int = 1
    extra: dict = field(default_factory=dict)

    @property
    def configured(self) -> bool:
        if self.name == "ollama":
            return True
        if self.name == "openai_compat":
            return bool(self.base_url and self.model)  # self-hosted endpoints may need no key
        if self.name == "custom":
            return bool(self.extra.get("hook"))
        return bool(self.api_key)


def build_provider(name: str) -> Provider:
    """Read settings fresh each call, so a rotated key in the environment is picked up without restart."""
    up = name.upper()
    timeout = float(_env(f"DOCAI_{up}_TIMEOUT", 120 if name == "ollama" else 60))
    retries = int(_env(f"DOCAI_{up}_RETRIES", 0 if name == "ollama" else 2))
    if name in PRESETS:
        url, key_env, model = PRESETS[name]
        return Provider(name, _env(f"DOCAI_{up}_MODEL", model), _env(key_env), url, timeout, retries)
    if name == "anthropic":
        return Provider(name, _env("DOCAI_ANTHROPIC_MODEL", "claude-haiku-4-5"), _env("ANTHROPIC_API_KEY"),
                        "https://api.anthropic.com/v1", timeout, retries)
    if name == "openai_compat":
        return Provider(name, _env("DOCAI_OPENAI_COMPAT_MODEL"), _env("DOCAI_OPENAI_COMPAT_API_KEY"),
                        (_env("DOCAI_OPENAI_COMPAT_BASE_URL", "")).rstrip("/"), timeout, retries,
                        {"auth_header": _env("DOCAI_OPENAI_COMPAT_AUTH_HEADER", "Authorization"),
                         "json_mode": _env("DOCAI_OPENAI_COMPAT_JSON_MODE", "on").lower() not in ("off", "0", "false")})
    if name == "custom":
        return Provider(name, _env("DOCAI_CUSTOM_MODEL", "custom"), None, "", timeout, retries,
                        {"hook": _env("DOCAI_CUSTOM_PROVIDER", "")})
    if name == "ollama":
        return Provider(name, _env("DOCAI_OLLAMA_MODEL", "qwen3:4b"), None, config.OLLAMA_URL, timeout, retries)
    raise ProviderConfigError(f"Unknown provider '{name}'. Allowed: {', '.join(KNOWN)}")


def provider_order() -> list[str]:
    raw = _env("DOCAI_LLM_PROVIDERS", "groq,ollama")
    order: list[str] = []
    for part in raw.split(","):
        name = part.strip().lower()
        if not name:
            continue
        if name not in KNOWN:
            raise ProviderConfigError(f"DOCAI_LLM_PROVIDERS has unknown provider '{name}'. Allowed: {', '.join(KNOWN)}")
        if name not in order:
            order.append(name)
    return order


# ---------------------------------------------------------------- health counters
_stats: dict[str, dict] = {}


def _record(name: str, ok: bool, ms: float, error: str | None = None) -> None:
    s = _stats.setdefault(name, {"requests": 0, "success": 0, "failures": 0, "consecutive_failures": 0,
                                 "avg_latency_ms": 0.0, "last_error": None, "health": "healthy"})
    s["requests"] += 1
    s["avg_latency_ms"] = round(s["avg_latency_ms"] + (ms - s["avg_latency_ms"]) / s["requests"], 1)
    if ok:
        s["success"] += 1
        s["consecutive_failures"] = 0
        s["health"] = "healthy"
    else:
        s["failures"] += 1
        s["consecutive_failures"] += 1
        s["last_error"] = (error or "")[:200]
        s["health"] = "down" if s["consecutive_failures"] >= 4 else "degraded" if s["consecutive_failures"] >= 2 else s["health"]


# ---------------------------------------------------------------- OpenAI-compatible adapter
def _to_openai_messages(messages: list[dict]) -> list[dict]:
    out = []
    for m in messages:
        if m["role"] == "assistant" and m.get("tool_calls"):
            out.append({"role": "assistant", "content": m.get("content") or "",
                        "tool_calls": [{"id": c.get("id") or f"call_{i}", "type": "function",
                                        "function": {"name": c["function"]["name"],
                                                     "arguments": json.dumps(c["function"].get("arguments") or {},
                                                                             ensure_ascii=False)}}
                                       for i, c in enumerate(m["tool_calls"])]})
        elif m["role"] == "tool":
            out.append({"role": "tool", "tool_call_id": m.get("tool_call_id") or "call_0", "content": m["content"]})
        else:
            out.append({"role": m["role"], "content": m["content"]})
    return out


def _parse_args(args) -> dict:
    if isinstance(args, dict):
        return args
    try:
        return json.loads(args or "{}")
    except json.JSONDecodeError:
        return {}


def _call_openai(p: Provider, messages, tools, json_mode) -> dict:
    body: dict = {"model": p.model, "messages": _to_openai_messages(messages), "temperature": 0}
    if p.name in ("groq", "openrouter") and "qwen3" in (p.model or ""):
        body["reasoning_effort"] = "none"  # skip hidden reasoning: faster, cleaner structured output
    if tools:
        body["tools"] = tools
    if json_mode and p.extra.get("json_mode", True):
        body["response_format"] = {"type": "json_object"}
    headers = {"Content-Type": "application/json"}
    if p.api_key:
        h = p.extra.get("auth_header", "Authorization")
        headers[h] = f"Bearer {p.api_key}" if h.lower() == "authorization" else p.api_key
    url = p.base_url if p.base_url.endswith("/chat/completions") else f"{p.base_url}/chat/completions"
    r = httpx.post(url, json=body, headers=headers, timeout=p.timeout)
    r.raise_for_status()
    m = r.json()["choices"][0]["message"]
    calls = [{"id": c.get("id"), "function": {"name": c["function"]["name"],
                                              "arguments": _parse_args(c["function"].get("arguments"))}}
             for c in m.get("tool_calls") or []]
    return {"content": m.get("content") or "", "tool_calls": calls}


# ---------------------------------------------------------------- Anthropic adapter
def _call_anthropic(p: Provider, messages, tools, json_mode) -> dict:
    system = "\n".join(m["content"] for m in messages if m["role"] == "system")
    if json_mode:
        system += "\nJSONオブジェクトのみを出力してください。"
    conv: list[dict] = []
    for m in messages:
        if m["role"] == "system":
            continue
        if m["role"] == "assistant" and m.get("tool_calls"):
            blocks = [{"type": "text", "text": m["content"]}] if m.get("content") else []
            blocks += [{"type": "tool_use", "id": c.get("id") or f"toolu_{i}", "name": c["function"]["name"],
                        "input": c["function"].get("arguments") or {}} for i, c in enumerate(m["tool_calls"])]
            conv.append({"role": "assistant", "content": blocks})
        elif m["role"] == "tool":
            block = {"type": "tool_result", "tool_use_id": m.get("tool_call_id") or "toolu_0", "content": m["content"]}
            if conv and conv[-1]["role"] == "user" and isinstance(conv[-1]["content"], list):
                conv[-1]["content"].append(block)  # several tool results go in one user turn
            else:
                conv.append({"role": "user", "content": [block]})
        else:
            conv.append({"role": m["role"], "content": m["content"]})
    body: dict = {"model": p.model, "max_tokens": 2048, "temperature": 0, "system": system, "messages": conv}
    if tools:
        body["tools"] = [{"name": t["function"]["name"], "description": t["function"].get("description", ""),
                          "input_schema": t["function"]["parameters"]} for t in tools]
    r = httpx.post(f"{p.base_url}/messages", json=body, timeout=p.timeout,
                   headers={"x-api-key": p.api_key, "anthropic-version": "2023-06-01"})
    r.raise_for_status()
    content = r.json().get("content", [])
    text = "".join(b.get("text", "") for b in content if b["type"] == "text")
    calls = [{"id": b["id"], "function": {"name": b["name"], "arguments": b.get("input") or {}}}
             for b in content if b["type"] == "tool_use"]
    return {"content": text, "tool_calls": calls}


# ---------------------------------------------------------------- Ollama adapter
def _call_ollama(p: Provider, messages, tools, json_mode) -> dict:
    payload: dict = {"model": p.model, "messages": messages, "stream": False, "think": False,
                     "options": {"temperature": 0, "num_ctx": 4096}}
    if tools:
        payload["tools"] = tools
    if json_mode:
        payload["format"] = "json"
    r = httpx.post(f"{p.base_url}/api/chat", json=payload, timeout=p.timeout)
    r.raise_for_status()
    m = r.json()["message"]
    calls = [{"id": c.get("id") or f"call_{i}", "function": {"name": c["function"]["name"],
                                                             "arguments": _parse_args(c["function"].get("arguments"))}}
             for i, c in enumerate(m.get("tool_calls") or [])]
    return {"content": m.get("content") or "", "tool_calls": calls}


# ---------------------------------------------------------------- custom adapter
def _call_custom(p: Provider, messages, tools, json_mode) -> dict:
    spec = p.extra["hook"]
    module_name, _, func_name = spec.partition(":")
    try:
        func = getattr(importlib.import_module(module_name), func_name)
    except (ImportError, AttributeError, ValueError) as e:
        raise ProviderConfigError(f"DOCAI_CUSTOM_PROVIDER '{spec}' could not be loaded: {e}") from e
    result = func(messages=messages, tools=tools, json_mode=json_mode)
    if isinstance(result, str):
        return {"content": result, "tool_calls": []}
    return {"content": result.get("content") or "", "tool_calls": result.get("tool_calls") or []}


def _caller(name: str):
    if name in PRESETS or name == "openai_compat":
        return _call_openai
    return {"anthropic": _call_anthropic, "ollama": _call_ollama, "custom": _call_custom}[name]


def _status_code(e: Exception) -> int | None:
    return e.response.status_code if isinstance(e, httpx.HTTPStatusError) else None


def _retry_after(e: Exception, attempt: int) -> float:
    try:
        wait = float(e.response.headers.get("retry-after", 2 ** attempt))
    except (AttributeError, ValueError):
        wait = 2 ** attempt
    return min(max(wait, 0.5), 30.0)


# ---------------------------------------------------------------- public API
def chat(messages: list[dict], tools: list[dict] | None = None, json_mode: bool = False) -> dict:
    errors: list[str] = []
    for name in provider_order():
        p = build_provider(name)
        if not p.configured:
            continue
        for attempt in range(1 + max(0, p.retries)):
            start = time.perf_counter()
            try:
                msg = _caller(name)(p, messages, tools, json_mode)
                msg["content"] = re.sub(r"<think>.*?</think>", "", msg["content"], flags=re.S).strip()
                if not msg["content"] and not msg["tool_calls"]:
                    raise LLMError("empty response")
                _record(name, True, (time.perf_counter() - start) * 1000)
                return {**msg, "provider": name, "model": p.model}
            except ProviderConfigError:
                raise
            except (httpx.HTTPError, LLMError, KeyError, ValueError) as e:
                code = _status_code(e)
                detail = e.response.text[:200] if code else str(e)
                _record(name, False, (time.perf_counter() - start) * 1000, f"{code or ''} {detail}")
                errors.append(f"{name}#{attempt + 1}: {code or type(e).__name__} {detail}")
                if code in (429, 503):
                    time.sleep(_retry_after(e, attempt))
                    continue
                if code and 400 <= code < 500:
                    break  # wrong key / bad request: retrying the same call will not help
    raise LLMError("All LLM providers failed. " + (" | ".join(errors) if errors else
                   "No provider configured: add an API key to .env (see .env.example)."))


def embed(texts: list[str]) -> list[list[float]]:
    """BGE-M3 embeddings via Ollama (multilingual, strong on Japanese)."""
    try:
        r = httpx.post(f"{config.OLLAMA_URL}/api/embed", json={"model": config.EMBED_MODEL, "input": texts},
                       timeout=120)
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise LLMError(f"Ollama embed failed: {e}") from e
    return r.json()["embeddings"]


def status() -> dict:
    try:
        order = provider_order()
    except ProviderConfigError as e:
        return {"error": str(e)}
    providers = []
    for name in order:
        p = build_provider(name)
        providers.append({"name": name, "model": p.model, "configured": p.configured,
                          **({"stats": _stats[name]} if name in _stats else {})})
    return {"providers": providers, "embedding_model": config.EMBED_MODEL}
