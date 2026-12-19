"""Read only recorded measurements. No imputation of missing cases."""

from pathlib import Path
from statistics import median
import json
from math import ceil


def read(name):
    return json.loads(Path(f"reports/{name}.json").read_text())


def timing(a):
    values = sorted(r["seconds"] for r in a)
    return round(median(values), 2), round(values[ceil(len(a) * 0.95) - 1], 2)


for name in ("fast", "best", "paddle"):
    a = read(name)
    for rows in (a[:8], a):
        print(
            name,
            len(rows),
            sum(x["correct"] for x in rows),
            sum(x["correct"] == 10 for x in rows),
            timing(rows),
        )
for ext in ("pdf", "jpg"):
    a = read("test-" + ext)
    print(ext, len(a), timing(a), "retried", sum(x["attempts"] > 1 for x in a))
    for mode in ("before", "after"):

        def count(key):
            return sum(x[mode][key] for x in a)

        print(
            mode,
            count("fields"),
            count("perfect"),
            "row F1",
            round(2 * count("tp") / (count("expected") + count("found")), 4),
        )
if Path("reports/vision.json").exists():
    for k in ("prompt", "lora"):
        a = read("vision")[k]
        print(k, len(a), sum(x["correct"] for x in a), timing(a))
for ext in ("pdf", "jpg"):
    rows = [x for x in read("original") if x["ext"] == ext]
    print("834f717", ext, len(rows), sum(x["correct"] for x in rows), timing(rows))
for key in ("all", "digits", "japanese"):
    rows = read("cer-fast")
    print(
        "CER",
        key,
        sum(r[key]["edits"] for r in rows) / sum(r[key]["chars"] for r in rows),
    )
