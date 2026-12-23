"""Central settings. Values come from environment variables or a local .env file (never committed)."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(ROOT / ".env")
# Runs contain document text. Keep LangGraph telemetry off.
for key in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING"):
    os.environ[key] = "false"

# LLM settings (LLM_API_KEY, LLM_MODEL, LLM_BASE_URL) are read by app/llm.py.
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
EMBED_MODEL = os.getenv("EMBED_MODEL", "bge-m3")

TESSERACT_CMD = os.getenv("TESSERACT_CMD", "tesseract")
TESSDATA_DIR = Path(os.getenv("TESSDATA_DIR", ROOT / "tessdata"))
OCR_LANG = os.getenv("OCR_LANG", "jpn+eng")
OCR_DPI = int(os.getenv("OCR_DPI", "300"))

DATA_DIR = Path(os.getenv("DATA_DIR", ROOT / "data"))
DB_PATH = Path(os.getenv("DB_PATH", DATA_DIR / "app.db"))
UPLOAD_DIR = DATA_DIR / "uploads"

# Reviewers who may sign in, as "name:salt.hash,..." from `python -m app.auth NAME`
APP_USERS = os.getenv("APP_USERS", "")
# Only for a demo on your own computer: no sign-in at all
ALLOW_ANONYMOUS = os.getenv("ALLOW_ANONYMOUS", "0") == "1"
# Documents read at the same time. OCR uses a full CPU core each.
MAX_JOBS = int(os.getenv("MAX_JOBS", "2"))

API_URL = os.getenv("API_URL", "http://localhost:8000")

OCR_ENGINE = os.getenv("OCR_ENGINE", "tesseract")
PP_DIR = Path(os.getenv("PP_DIR", ROOT / "models"))
VISION_MODEL = os.getenv("VISION_MODEL", "HuggingFaceTB/SmolVLM-256M-Instruct")
