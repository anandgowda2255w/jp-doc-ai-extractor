"""End-to-end through the API with rules mode (no LLM needed) and a mocked LLM for hybrid mode."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import api, extract, llm, rag

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
TRUTH = json.loads((SAMPLES / "ground_truth.json").read_text(encoding="utf-8"))


@pytest.fixture
def client(monkeypatch):
    def no_embed(texts):
        raise llm.LLMError("embeddings off in tests")
    monkeypatch.setattr(rag.llm, "embed", no_embed)
    return TestClient(api.app)


def test_digital_pdf_rules_mode_matches_ground_truth(client):
    pdf = SAMPLES / "pdf" / "doc_001.pdf"
    r = client.post("/api/documents?mode=rules", files={"file": (pdf.name, pdf.read_bytes())})
    assert r.status_code == 200
    doc = r.json()
    assert doc["ocr_source"] == "text-layer"
    assert doc["fields"] == TRUTH["doc_001"]


def test_hybrid_fills_fields_the_llm_missed(monkeypatch):
    text = (SAMPLES / "pdf" / "doc_002.pdf").read_bytes()
    from app.ocr import extract_text
    ocr = extract_text(text, "doc_002.pdf")
    monkeypatch.setattr(extract.llm, "chat", lambda *a, **k: {
        "content": "", "provider": "mock", "model": "m",
        "tool_calls": [{"id": "1", "function": {"name": "save_document_fields",
                                                "arguments": {"document_type": "請求書", "total": "¥1,000"}}}]})
    res = extract.extract(ocr.text, mode="hybrid")
    assert res.method == "llm-tool(mock)+rules"
    assert res.fields.total == 1000                                   # LLM value kept (and normalised)
    assert res.fields.vendor_name == TRUTH["doc_002"]["vendor_name"]  # filled by rules


def test_review_flow_blocks_approval_with_errors(client):
    pdf = SAMPLES / "pdf" / "doc_003.pdf"
    doc = client.post("/api/documents?mode=rules", files={"file": (pdf.name, pdf.read_bytes())}).json()
    bad = {**doc["fields"], "total": doc["fields"]["total"] + 1}
    assert client.put(f"/api/documents/{doc['id']}", json={"fields": bad, "approve": True}).status_code == 422
    ok = client.put(f"/api/documents/{doc['id']}", json={"fields": doc["fields"], "approve": True})
    assert ok.json()["status"] == "approved"


def test_unsupported_file_type(client):
    assert client.post("/api/documents", files={"file": ("a.docx", b"x")}).status_code == 415


def test_keyword_search_works_without_embeddings(client):
    pdf = SAMPLES / "pdf" / "doc_002.pdf"
    client.post("/api/documents?mode=rules", files={"file": (pdf.name, pdf.read_bytes())})
    hits = rag.search_text("振込先 銀行")
    assert hits and "振込先" in hits[0]["text"]
    assert rag.find_documents(document_type=TRUTH["doc_002"]["document_type"])
