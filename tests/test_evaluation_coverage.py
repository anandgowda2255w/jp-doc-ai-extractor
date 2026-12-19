import json

from scripts import evaluate


def test_missing_document_is_counted_and_next_document_is_read(monkeypatch, tmp_path):
    fields = dict.fromkeys(evaluate.FIELDS)
    (tmp_path / "ground_truth.json").write_text(json.dumps({"a": fields, "b": fields}))
    (tmp_path / "pdf").mkdir()
    (tmp_path / "pdf/b.pdf").write_bytes(b"test")
    monkeypatch.setattr(evaluate, "SAMPLES", tmp_path)
    monkeypatch.setattr(evaluate, "extract_text", lambda *_: type("Result", (), {"text": ""})())
    data = evaluate.run(2, ["pdf"], True)
    rows = data["results"]["pdf"]["rules"]
    assert [r["doc"] for r in rows] == ["a", "b"]
    assert not any(rows[0]["ok"].values())
    assert data["errors"][0]["stage"] == "ocr"
    assert "OCR coverage (pdf): 1/2" in evaluate.report(data)
