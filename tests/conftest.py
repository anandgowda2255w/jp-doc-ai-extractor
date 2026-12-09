import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PROVIDER_ENV = ["DOCAI_LLM_PROVIDERS", "GROQ_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
                "MISTRAL_API_KEY", "DEEPSEEK_API_KEY", "OPENROUTER_API_KEY", "DOCAI_OPENAI_COMPAT_BASE_URL",
                "DOCAI_OPENAI_COMPAT_MODEL", "DOCAI_CUSTOM_PROVIDER"]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    """Tests never use real keys or the real database."""
    for name in PROVIDER_ENV:
        monkeypatch.delenv(name, raising=False)
    from app import config, llm
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    llm._stats.clear()
