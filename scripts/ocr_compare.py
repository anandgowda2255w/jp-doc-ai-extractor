"""Validation only. Run separately per TESSDATA_DIR."""

import json, time, sys
import os
from pathlib import Path
from app.ocr import extract_text
from app.extract import extract

from scripts.verify import verify

verify()
if sys.argv[1] == "paddle":
    os.environ["STRICT_OCR"] = "1"
    if os.environ.get("OCR_ENGINE") != "paddle":
        raise ValueError("Set OCR_ENGINE=paddle")
records = json.loads(Path("reports/corpus.lock.json").read_text())
results = []
for i, r in enumerate(records):
    if sys.argv[1] == "paddle" and len(results) == 8:
        break
    if r["split"] != "validation":
        continue
    path = Path(f"data/corpus/{i:03}.jpg")
    start = time.perf_counter()
    ocr = extract_text(path.read_bytes(), path.name)
    fields = extract(ocr.text, "rules").fields.model_dump()
    results.append(
        dict(
            id=i,
            seconds=time.perf_counter() - start,
            correct=sum(v == fields[k] for k, v in r["fields"].items()),
            fields=fields,
        )
    )
    Path(f"reports/{sys.argv[1]}.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1)
    )
