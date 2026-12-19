"""Read the original app from an isolated archive. Run with the archived app on PYTHONPATH."""

from pathlib import Path
import json, time
from app.ocr import extract_text
from app.extract import extract

records = json.loads(Path("reports/corpus.lock.json").read_text())
results = []
for ext in ("pdf", "jpg"):
    for i, r in enumerate(records):
        if r["split"] != "test":
            continue
        p = Path(f"data/corpus/{i:03}.{ext}")
        start = time.perf_counter()
        ocr = extract_text(p.read_bytes(), p.name)
        fields = extract(ocr.text, "rules").fields.model_dump()
        results.append(
            dict(
                id=i,
                ext=ext,
                seconds=time.perf_counter() - start,
                correct=sum(v == fields[k] for k, v in r["fields"].items()),
            )
        )
        Path("reports/original.json").write_text(json.dumps(results, indent=1))
