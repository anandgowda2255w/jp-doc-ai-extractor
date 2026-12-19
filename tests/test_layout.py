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
