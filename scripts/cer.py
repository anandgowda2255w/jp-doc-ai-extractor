"""Character errors on a synthetic validation subset in normalized reading order."""

from pathlib import Path
import json, re
from app.ocr import extract_text
from app.normalize import nfkc


def distance(a, b):
    row = list(range(len(b) + 1))
    for i, c in enumerate(a, 1):
        prev, row = row, [i]
        for j, d in enumerate(b, 1):
            row.append(min(prev[j] + 1, row[-1] + 1, prev[j - 1] + (c != d)))
    return row[-1]


def text(i, ext):
    path = Path(f"data/corpus/{i:03}.{ext}")
    result = extract_text(path.read_bytes(), path.name)
    return re.sub(r"\s+", "", nfkc("".join(l["text"] for l in result.lines)))


rows = []
for i in range(120, 128):
    a, b = text(i, "pdf"), text(i, "jpg")
    entry = dict(id=i)
    for name, pattern in [
        ("all", r"\s"),
        ("digits", r"[^0-9]"),
        ("japanese", r"[^ぁ-ヿ一-鿿]"),
    ]:
        truth = re.sub(pattern, "", a)
        entry[name] = dict(
            chars=len(truth), edits=distance(truth, re.sub(pattern, "", b))
        )
    rows.append(entry)
Path("reports/cer-fast.json").write_text(json.dumps(rows, indent=1))
