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

# LLM provider settings are read by app/llm.py (DOCAI_LLM_PROVIDERS, <PROVIDER>_API_KEY, ...).
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
EMBED_MODEL = os.getenv("EMBED_MODEL", "bge-m3")

TESSERACT_CMD = os.getenv("TESSERACT_CMD", r"C:\Program Files\Tesseract-OCR\tesseract.exe")
TESSDATA_DIR = Path(os.getenv("TESSDATA_DIR", ROOT / "tessdata"))
OCR_LANG = os.getenv("OCR_LANG", "jpn+eng")
OCR_DPI = int(os.getenv("OCR_DPI", "300"))

DATA_DIR = Path(os.getenv("DATA_DIR", ROOT / "data"))
DB_PATH = Path(os.getenv("DB_PATH", DATA_DIR / "app.db"))
UPLOAD_DIR = DATA_DIR / "uploads"

API_URL = os.getenv("API_URL", "http://localhost:8000")
