import os
import sys
from pathlib import Path

import pytest

os.environ["ALLOW_ANONYMOUS"] = "1"  # individual tests turn sign-in on

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

PROVIDER_ENV = ["LLM_API_KEY", "LLM_MODEL", "LLM_BASE_URL"]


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
