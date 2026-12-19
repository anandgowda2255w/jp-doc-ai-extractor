"""LLM layer: one API key, any provider.

Configure three variables in .env (only the key is needed):

    LLM_API_KEY=   key from any provider
    LLM_MODEL=     optional; empty -> a default model for the detected provider
    LLM_BASE_URL=  optional; any OpenAI-compatible endpoint (Azure OpenAI, company gateway, vLLM, LM Studio)

The provider is detected from the key itself:

    sk-ant-  -> Anthropic      gsk_    -> Groq         AIza -> Gemini
    sk-or-   -> OpenRouter     sk-     -> OpenAI

Keys with no telling prefix (DeepSeek, Mistral, ...) name the provider in the model:
LLM_MODEL=deepseek/deepseek-chat or mistral/mistral-small-latest. No key at all -> local Ollama.

Every provider returns the same message shape, so callers never care which one answered:
    {"content": str, "tool_calls": [{"id": str, "function": {"name": str, "arguments": dict}}],
     "provider": str, "model": str}

Behaviour: 429 / 503 -> wait for Retry-After (capped) and retry; other 4xx (wrong key, bad request)
fail at once; still failing -> LLMError. Nothing is ever invented in place of an answer.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass

import httpx

from . import config


class LLMError(RuntimeError):
    pass


class ProviderConfigError(LLMError):
    """The settings cannot work (provider cannot be determined). Never retried."""


# ---------------------------------------------------------------- provider detection
PROVIDERS = {
    # name: (base_url, default model)
    "openai": ("https://api.openai.com/v1", "gpt-4o-mini"),
    "anthropic": ("https://api.anthropic.com/v1", "claude-haiku-4-5"),
    "groq": ("https://api.groq.com/openai/v1", "openai/gpt-oss-120b"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.5-flash"),
    "openrouter": ("https://openrouter.ai/api/v1", "openai/gpt-4o-mini"),
    "mistral": ("https://api.mistral.ai/v1", "mistral-small-latest"),
    "deepseek": ("https://api.deepseek.com/v1", "deepseek-chat"),
    "ollama": (None, "qwen3:4b"),
}
KEY_PREFIXES = [("sk-ant-", "anthropic"), ("gsk_", "groq"), ("AIza", "gemini"), ("sk-or-", "openrouter"),
                ("sk-", "openai")]
# These hosts serve many vendors' models whose ids contain a slash ("openai/gpt-oss-20b"),
# so a slash in the model name there is part of the id, not a provider prefix.
MULTI_VENDOR = {"groq", "openrouter"}


def _env(name: str, default=None):
    v = os.environ.get(name, "").strip()
    return v or default


@dataclass
class Provider:
    name: str
    model: str
    api_key: str | None
    base_url: str
    detected_by: str
    timeout: float = 60.0
    retries: int = 2
    auth_header: str = "Authorization"


def detect_provider(key: str | None) -> str | None:
    for prefix, name in KEY_PREFIXES:
        if key and key.startswith(prefix):
            return name
    return None


def current_provider() -> Provider:
    """Work out provider, model and endpoint from LLM_API_KEY / LLM_MODEL / LLM_BASE_URL."""
    key, model, base_url = _env("LLM_API_KEY"), _env("LLM_MODEL"), _env("LLM_BASE_URL")

    if base_url:  # any OpenAI-compatible endpoint
        if not model:
            raise ProviderConfigError("LLM_BASE_URL is set, so LLM_MODEL is required (the model or deployment name).")
        azure = "azure" in base_url.lower()
        return Provider("openai-compatible", model, key, base_url.rstrip("/"), "LLM_BASE_URL",
                        auth_header="api-key" if azure else "Authorization")

    if not key:
        name, model = "ollama", (model.split("/", 1)[1] if model and model.startswith("ollama/") else model)
        return Provider(name, model or PROVIDERS["ollama"][1], None, config.OLLAMA_URL, "no key: local Ollama",
                        timeout=120, retries=0)

    name, how = detect_provider(key), "key prefix"
    if model and "/" in model:
        prefix, rest = model.split("/", 1)
        if prefix in PROVIDERS and prefix != "ollama" and name not in MULTI_VENDOR:
            name, model, how = prefix, rest, "LLM_MODEL prefix"
    if name is None:
        raise ProviderConfigError(
            "Cannot tell the provider from this key. Write it in the model name, e.g. "
            "LLM_MODEL=deepseek/deepseek-chat, or set LLM_BASE_URL for an OpenAI-compatible endpoint.")
    base, default_model = PROVIDERS[name]
    return Provider(name, model or default_model, key, base, how)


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
    if p.name == "groq" and "gpt-oss" in p.model:
        body["reasoning_effort"] = "low"  # extraction needs little reasoning: faster, same accuracy
    if tools:
        body["tools"] = tools
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    headers = {"Content-Type": "application/json"}
    if p.api_key:
        h = p.auth_header
        headers[h] = f"Bearer {p.api_key}" if h == "Authorization" else p.api_key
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


def _status_code(e: Exception) -> int | None:
    return e.response.status_code if isinstance(e, httpx.HTTPStatusError) else None


def _retry_after(e: Exception, attempt: int) -> float:
    try:
        wait = float(e.response.headers.get("retry-after", 2 ** attempt))
    except (AttributeError, ValueError):
        wait = 2 ** attempt
    return min(max(wait, 0.5), 30.0)


# ---------------------------------------------------------------- public API
def require_local(url):
    from urllib.parse import urlsplit
    if urlsplit(url).hostname not in {"localhost","127.0.0.1","::1","ollama"}:
        raise LLMError("Remote inference disabled")

def chat(messages: list[dict], tools: list[dict] | None = None, json_mode: bool = False) -> dict:
    p = current_provider()
    require_local(p.base_url)
    call = {"anthropic": _call_anthropic, "ollama": _call_ollama}.get(p.name, _call_openai)
    errors: list[str] = []
    code = None
    for attempt in range(1 + max(0, p.retries)):
        start = time.perf_counter()
        try:
            msg = call(p, messages, tools, json_mode)
            msg["content"] = re.sub(r"<think>.*?</think>", "", msg["content"], flags=re.S).strip()
            if not msg["content"] and not msg["tool_calls"]:
                raise LLMError("empty response")
            _record(p.name, True, (time.perf_counter() - start) * 1000)
            return {**msg, "provider": p.name, "model": p.model}
        except (httpx.HTTPError, LLMError, KeyError, ValueError) as e:
            code = _status_code(e)
            detail = e.response.text[:200] if code else str(e)
            _record(p.name, False, (time.perf_counter() - start) * 1000, f"{code or ''} {detail}")
            errors.append(f"#{attempt + 1}: {code or type(e).__name__} {detail}")
            if code in (429, 503):
                time.sleep(_retry_after(e, attempt))
                continue
            if code and 400 <= code < 500:
                break  # wrong key / bad request: retrying the same call will not help
    hint = (" Check LLM_API_KEY in .env." if code in (401, 403) else
            " The model may be retired: set LLM_MODEL to one your provider lists." if code == 404 else "")
    raise LLMError(f"LLM call failed ({p.name}, {p.model}): " + " | ".join(errors) + hint)


def embed(texts: list[str]) -> list[list[float]]:
    """BGE-M3 embeddings via Ollama (multilingual, strong on Japanese)."""
    try:
        require_local(config.OLLAMA_URL)
        r = httpx.post(f"{config.OLLAMA_URL}/api/embed", json={"model": config.EMBED_MODEL, "input": texts},
                       timeout=120)
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise LLMError(f"Ollama embed failed: {e}") from e
    return r.json()["embeddings"]


def status() -> dict:
    try:
        p = current_provider()
    except ProviderConfigError as e:
        return {"llm": {"error": str(e)}, "embedding_model": config.EMBED_MODEL}
    llm_info = {"provider": p.name, "model": p.model, "detected_by": p.detected_by,
                **({"stats": _stats[p.name]} if p.name in _stats else {})}
    return {"llm": llm_info, "embedding_model": config.EMBED_MODEL}
