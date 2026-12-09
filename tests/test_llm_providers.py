"""Provider fallback, retry and adapter behaviour, with the HTTP layer mocked (no network, no keys)."""
import httpx
import pytest

from app import llm


def _resp(status, body=None, headers=None, url="https://x/chat/completions"):
    return httpx.Response(status, json=body or {}, headers=headers or {}, request=httpx.Request("POST", url))


OPENAI_OK = {"choices": [{"message": {"content": "", "tool_calls": [
    {"id": "c1", "function": {"name": "save", "arguments": '{"total": 1100}'}}]}}]}


def test_unconfigured_providers_are_skipped(monkeypatch):
    monkeypatch.setenv("DOCAI_LLM_PROVIDERS", "groq,openai")
    with pytest.raises(llm.LLMError, match="No provider configured"):
        llm.chat([{"role": "user", "content": "hi"}])


def test_unknown_provider_is_a_config_error(monkeypatch):
    monkeypatch.setenv("DOCAI_LLM_PROVIDERS", "groq,gpt5")
    with pytest.raises(llm.ProviderConfigError):
        llm.provider_order()


def test_rate_limit_is_retried_then_succeeds(monkeypatch):
    monkeypatch.setenv("DOCAI_LLM_PROVIDERS", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "test")
    calls = iter([_resp(429, headers={"retry-after": "1"}), _resp(200, OPENAI_OK)])
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: next(calls))
    msg = llm.chat([{"role": "user", "content": "x"}], tools=[{"type": "function", "function": {"name": "save"}}])
    assert msg["provider"] == "groq"
    assert msg["tool_calls"][0]["function"]["arguments"] == {"total": 1100}
    assert llm.status()["providers"][0]["stats"]["success"] == 1


def test_bad_key_falls_through_to_next_provider_without_retrying(monkeypatch):
    monkeypatch.setenv("DOCAI_LLM_PROVIDERS", "groq,gemini")
    monkeypatch.setenv("GROQ_API_KEY", "wrong")
    monkeypatch.setenv("GEMINI_API_KEY", "ok")
    seen = []

    def post(url, **kw):
        seen.append(url)
        return _resp(401, {"error": "invalid key"}) if "groq" in url else _resp(200, OPENAI_OK)

    monkeypatch.setattr(llm.httpx, "post", post)
    msg = llm.chat([{"role": "user", "content": "x"}])
    assert msg["provider"] == "gemini"
    assert sum("groq" in u for u in seen) == 1   # 401 is not retried
    assert "generativelanguage.googleapis.com" in seen[-1]


def test_anthropic_adapter_maps_tools(monkeypatch):
    monkeypatch.setenv("DOCAI_LLM_PROVIDERS", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    captured = {}

    def post(url, json, headers, timeout):
        captured.update(json=json, headers=headers)
        return _resp(200, {"content": [{"type": "tool_use", "id": "t1", "name": "save", "input": {"tax": 10}}]}, url=url)

    monkeypatch.setattr(llm.httpx, "post", post)
    tool = {"type": "function", "function": {"name": "save", "description": "d", "parameters": {"type": "object"}}}
    msg = llm.chat([{"role": "system", "content": "sys"}, {"role": "user", "content": "x"}], tools=[tool])
    assert captured["json"]["system"] == "sys"
    assert captured["json"]["tools"][0]["input_schema"] == {"type": "object"}
    assert captured["headers"]["x-api-key"] == "k"
    assert msg["tool_calls"][0]["function"]["arguments"] == {"tax": 10}


def test_openai_compat_uses_custom_header(monkeypatch):
    monkeypatch.setenv("DOCAI_LLM_PROVIDERS", "openai_compat")
    monkeypatch.setenv("DOCAI_OPENAI_COMPAT_BASE_URL", "https://my-azure/openai/v1")
    monkeypatch.setenv("DOCAI_OPENAI_COMPAT_MODEL", "gpt-4o")
    monkeypatch.setenv("DOCAI_OPENAI_COMPAT_API_KEY", "azkey")
    monkeypatch.setenv("DOCAI_OPENAI_COMPAT_AUTH_HEADER", "api-key")
    captured = {}

    def post(url, json, headers, timeout):
        captured.update(url=url, headers=headers)
        return _resp(200, {"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(llm.httpx, "post", post)
    assert llm.chat([{"role": "user", "content": "x"}])["content"] == "ok"
    assert captured["url"] == "https://my-azure/openai/v1/chat/completions"
    assert captured["headers"]["api-key"] == "azkey"


def test_all_failed_raises_and_never_invents(monkeypatch):
    monkeypatch.setenv("DOCAI_LLM_PROVIDERS", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: _resp(500, {"error": "boom"}))
    with pytest.raises(llm.LLMError, match="All LLM providers failed"):
        llm.chat([{"role": "user", "content": "x"}])
