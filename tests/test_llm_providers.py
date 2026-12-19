"""One-key LLM configuration: provider detection, retries and adapters, with HTTP mocked (no network, no keys)."""
import httpx
import pytest

from app import llm


def _resp(status, body=None, headers=None, url="https://x/chat/completions"):
    return httpx.Response(status, json=body or {}, headers=headers or {}, request=httpx.Request("POST", url))


OPENAI_OK = {"choices": [{"message": {"content": "", "tool_calls": [
    {"id": "c1", "function": {"name": "save", "arguments": '{"total": 1100}'}}]}}]}


@pytest.mark.parametrize("key,provider,model", [
    ("sk-ant-abc", "anthropic", "claude-haiku-4-5"),
    ("gsk_abc", "groq", "openai/gpt-oss-120b"),
    ("AIzaSyabc", "gemini", "gemini-2.5-flash"),
    ("sk-or-v1-abc", "openrouter", "openai/gpt-4o-mini"),
    ("sk-proj-abc", "openai", "gpt-4o-mini"),
])
def test_provider_is_detected_from_the_key(monkeypatch, key, provider, model):
    monkeypatch.setenv("LLM_API_KEY", key)
    p = llm.current_provider()
    assert (p.name, p.model, p.detected_by) == (provider, model, "key prefix")


def test_model_prefix_names_the_provider_for_generic_keys(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "sk-deepseekkey")          # DeepSeek keys also start with sk-
    monkeypatch.setenv("LLM_MODEL", "deepseek/deepseek-chat")
    p = llm.current_provider()
    assert (p.name, p.model) == ("deepseek", "deepseek-chat")
    assert p.base_url.startswith("https://api.deepseek.com")


def test_slash_in_model_is_kept_on_multi_vendor_hosts(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "gsk_abc")
    monkeypatch.setenv("LLM_MODEL", "openai/gpt-oss-120b")        # a Groq model id, not "use OpenAI"
    p = llm.current_provider()
    assert (p.name, p.model) == ("groq", "openai/gpt-oss-120b")


def test_unknown_key_without_hint_is_a_clear_config_error(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "abc123")
    with pytest.raises(llm.ProviderConfigError, match="LLM_MODEL=deepseek"):
        llm.current_provider()


def test_no_key_uses_local_ollama():
    p = llm.current_provider()
    assert p.name == "ollama" and p.api_key is None


def test_base_url_makes_any_openai_compatible_endpoint_work(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "https://my-resource.openai.azure.com/openai/v1")
    monkeypatch.setenv("LLM_MODEL", "gpt-4o")
    monkeypatch.setenv("LLM_API_KEY", "azkey")
    captured = {}

    def post(url, json, headers, timeout):
        captured.update(url=url, headers=headers, model=json["model"])
        return _resp(200, {"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(llm.httpx, "post", post)
    assert llm.chat([{"role": "user", "content": "x"}])["content"] == "ok"
    assert captured["url"] == "https://my-resource.openai.azure.com/openai/v1/chat/completions"
    assert captured["headers"]["api-key"] == "azkey"                # Azure header
    assert captured["model"] == "gpt-4o"


def test_base_url_without_model_is_a_config_error(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "http://localhost:1234/v1")
    with pytest.raises(llm.ProviderConfigError, match="LLM_MODEL is required"):
        llm.current_provider()


def test_rate_limit_is_retried_then_succeeds(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "gsk_test")
    calls = iter([_resp(429, headers={"retry-after": "1"}), _resp(200, OPENAI_OK)])
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: next(calls))
    msg = llm.chat([{"role": "user", "content": "x"}], tools=[{"type": "function", "function": {"name": "save"}}])
    assert msg["provider"] == "groq"
    assert msg["tool_calls"][0]["function"]["arguments"] == {"total": 1100}
    assert llm.status()["llm"]["stats"]["success"] == 1


def test_wrong_key_fails_once_with_a_hint(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "sk-wrong")
    seen = []

    def post(url, **kw):
        seen.append(url)
        return _resp(401, {"error": "invalid key"})

    monkeypatch.setattr(llm.httpx, "post", post)
    with pytest.raises(llm.LLMError, match="Check LLM_API_KEY"):
        llm.chat([{"role": "user", "content": "x"}])
    assert len(seen) == 1                                            # 401 is not retried


def test_anthropic_adapter_maps_tools(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "sk-ant-k")
    captured = {}

    def post(url, json, headers, timeout):
        captured.update(json=json, headers=headers)
        return _resp(200, {"content": [{"type": "tool_use", "id": "t1", "name": "save", "input": {"tax": 10}}]}, url=url)

    monkeypatch.setattr(llm.httpx, "post", post)
    tool = {"type": "function", "function": {"name": "save", "description": "d", "parameters": {"type": "object"}}}
    msg = llm.chat([{"role": "system", "content": "sys"}, {"role": "user", "content": "x"}], tools=[tool])
    assert captured["json"]["system"] == "sys"
    assert captured["json"]["tools"][0]["input_schema"] == {"type": "object"}
    assert captured["headers"]["x-api-key"] == "sk-ant-k"
    assert msg["tool_calls"][0]["function"]["arguments"] == {"tax": 10}


def test_server_errors_raise_and_never_invent(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "sk-k")
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: _resp(500, {"error": "boom"}))
    with pytest.raises(llm.LLMError, match="LLM call failed"):
        llm.chat([{"role": "user", "content": "x"}])


@pytest.fixture(autouse=True)
def mocked_transport(monkeypatch):
    # Adapter contract tests use mocked HTTP exclusively.
    monkeypatch.setattr(llm,"require_local",lambda url:None)
