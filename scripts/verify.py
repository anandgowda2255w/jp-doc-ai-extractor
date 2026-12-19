"""Validate the complete locked benchmark without downloading weights or calling providers."""

import json, hashlib
from pathlib import Path


def verify():
    records = json.loads(Path("reports/corpus.lock.json").read_text())
    for i, r in enumerate(records):
        for ext, digest in zip(("pdf", "jpg"), r["sha256"], strict=True):
            p = Path(f"data/corpus/{i:03}.{ext}")
            if hashlib.sha256(p.read_bytes()).hexdigest() != digest:
                raise ValueError(f"Changed document {p}")
    print("Verified", len(records), "synthetic PDF/scan pairs")


if __name__ == "__main__":
    verify()
