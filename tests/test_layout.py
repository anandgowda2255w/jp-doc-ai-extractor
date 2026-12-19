from pathlib import Path
import json
from app import layout, ocr
import pymupdf


def test_legacy_table():
    doc = ocr.extract_text(Path("samples/pdf/doc_003.pdf").read_bytes(), "invoice.pdf")
    rows, boxes = layout.items(doc.lines)
    assert len(rows) == 5 and rows[3]["description"] == "部品 A-120"
    assert all(l["page"] == 1 for l in boxes)
    assert not layout.check(rows, 327200, 32720)
    rows[0]["quantity"] = 9
    assert layout.check(rows, 327200, 32720)[0].level == "error"


def test_mixed(monkeypatch):
    pdf = pymupdf.open()
    pdf.new_page().insert_text((30, 40), "Digital page with enough text")
    pdf.new_page()
    monkeypatch.setattr(
        ocr,
        "read_image",
        lambda image, page, psm: [dict(page=page, text="scan", score=80)],
    )
    result = ocr.extract_text(pdf.tobytes(), "mixed.pdf")
    assert result.source == "mixed" and result.text.endswith("scan")


def test_lock():
    records = json.loads(Path("reports/corpus.lock.json").read_text())
    assert len(records) == 200 and len({h for r in records for h in r["sha256"]}) == 400
    assert {r["layout"] for r in records if r["split"] == "test"} == {8, 9}
    assert all(r["layout"] < 8 for r in records if r["split"] != "test")


def test_local_policy(monkeypatch):
    from app import llm
    import pytest

    monkeypatch.setenv("LLM_API_KEY", "sk-test")
    monkeypatch.setattr(
        llm.httpx, "post", lambda *a, **k: pytest.fail("external request")
    )
    with pytest.raises(llm.LLMError, match="disabled"):
        llm.chat([])


def test_retry_cap(monkeypatch):
    from app.workflow import analyze

    seen = []

    def read(content, name, psm):
        seen.append(psm)
        return ocr.OCRResult("", 1, "ocr", 0, [])

    monkeypatch.setattr(ocr, "extract_text", read)
    assert len(analyze(b"x", "x.jpg", "rules")[2]["attempts"]) == 3
    assert seen == [6, 4, 11]
    seen.clear()
    analyze(b"x", "x.jpg", "rules", retry=False)
    assert seen == [6]


def test_review_exports(monkeypatch):
    from app.api import app, rag
    from fastapi.testclient import TestClient

    monkeypatch.setattr(rag, "index_document", lambda n: 0)
    c = TestClient(app)
    d = c.post("/api/samples/doc_003.pdf?mode=rules").json()
    url = f"/api/documents/{d['id']}"
    assert c.get(url + "/export").status_code == 409
    body = dict(fields=d["fields"], items=d["details"]["items"], approve=True)
    body["items"][0]["amount"] += 1
    assert c.put(url, json=body).status_code == 422
    body["items"][0]["amount"] -= 1
    assert len(c.put(url, json=body).json()["details"]["revisions"]) == 1
    assert len(c.get(url + "/export").json()["items"]) == 5
    assert "精密加工部品" in c.get(url + "/export?fmt=csv").text


def test_local_search_when_ollama_unavailable(monkeypatch):
    from app.api import app, rag, llm
    from fastapi.testclient import TestClient

    def unavailable(*args, **kwargs):
        raise llm.LLMError("offline")

    monkeypatch.setattr(llm, "chat", unavailable)
    monkeypatch.setattr(llm, "embed", unavailable)
    c = TestClient(app)
    d = c.post("/api/samples/doc_003.pdf?mode=hybrid").json()
    assert "fallback" in d["method"]
    answer = c.post("/api/ask", json={"question": "精密加工部品"}).json()
    assert d["id"] in answer["cited_documents"]
    assert answer["provider"] == "keyword"
    assert c.get(f"/api/documents/{d['id']}/preview?page=2").status_code == 404
    assert (
        c.post("/api/documents", files={"file": ("bad.pdf", b"broken")}).status_code
        == 422
    )
