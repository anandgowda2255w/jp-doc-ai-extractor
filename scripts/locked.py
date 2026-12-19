"""Paired single pass vs bounded workflow on the locked synthetic split."""

import json, time, hashlib, sys
from pathlib import Path
from collections import Counter
from app.workflow import analyze
from app.normalize import nfkc


def key(row):
    return (
        nfkc(row["description"]).replace(" ", ""),
        row["quantity"],
        row["unit_price"],
        row["amount"],
        row["tax_rate"],
    )


def score(pred, r):
    fields = sum(x == pred["fields"].get(k) for k, x in r["fields"].items())
    expected = Counter(map(key, r["items"]))
    actual = Counter(map(key, pred["items"]))
    return dict(
        fields=fields,
        tp=sum((actual & expected).values()),
        expected=sum(expected.values()),
        found=sum(actual.values()),
        perfect=fields == 10 and actual == expected,
    )


def run(ext):
    records = json.loads(Path("reports/corpus.lock.json").read_text())
    output = Path(f"reports/test-{ext}.json")
    results = []
    for i, r in enumerate(records):
        if r["split"] != "test":
            continue
        p = Path(f"data/corpus/{i:03}.{ext}")
        data = p.read_bytes()
        assert hashlib.sha256(data).hexdigest() == r["sha256"][int(ext == "jpg")]
        start = time.perf_counter()
        _, res, d = analyze(data, p.name, "rules")
        results.append(
            dict(
                id=i,
                before=score(d["attempts"][0], r),
                after=score(dict(fields=res.fields.model_dump(), items=d["items"]), r),
                attempts=len(d["attempts"]),
                seconds=time.perf_counter() - start,
            )
        )
        output.write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
    run(sys.argv[1])
