"""Measure field-level accuracy of the three extraction modes against the known answers.

Usage: python scripts/evaluate.py [--limit 30] [--sets pdf,scan] [--skip-llm]
Writes reports/evaluation.md and reports/evaluation.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import llm  # noqa: E402
from app.extract import extract_llm, extract_rules  # noqa: E402
from app.normalize import normalize_fields  # noqa: E402
from app.ocr import extract_text  # noqa: E402
from app.schema import FIELD_LABELS, FIELDS  # noqa: E402

SAMPLES = ROOT / "samples"
REPORTS = ROOT / "reports"


def compare(pred: dict, truth: dict) -> dict[str, bool]:
    return {k: pred.get(k) == truth.get(k) for k in FIELDS}


def run(limit: int, sets: list[str], skip_llm: bool) -> dict:
    truth = json.loads((SAMPLES / "ground_truth.json").read_text(encoding="utf-8"))
    ids = sorted(truth)[:limit]
    modes = ["rules"] + ([] if skip_llm else ["llm", "hybrid"])
    results: dict = {s: {m: [] for m in modes} for s in sets}
    timing: dict = {s: {"ocr": [], "llm": []} for s in sets}
    errors: list[dict] = []
    providers: dict[str, int] = {}

    for s in sets:
        ext = "pdf" if s == "pdf" else "png"
        for doc_id in ids:
            path = SAMPLES / s / f"{doc_id}.{ext}"
            t0 = time.perf_counter()
            try:
                ocr = extract_text(path.read_bytes(), path.name)
            except Exception as exc:
                errors.append({"set": s, "doc": doc_id, "stage": "ocr", "error": str(exc)[:200]})
                for mode in modes:
                    results[s][mode].append({"doc": doc_id, "ok": dict.fromkeys(FIELDS, False), "wrong": {}})
                continue
            timing[s]["ocr"].append(time.perf_counter() - t0)
            rules = normalize_fields(extract_rules(ocr.text))
            preds = {"rules": rules}
            if not skip_llm:
                t1 = time.perf_counter()
                try:
                    raw, method = extract_llm(ocr.text)
                    providers[method] = providers.get(method, 0) + 1
                    llm_fields = normalize_fields(raw)
                except (llm.LLMError, ValueError) as e:
                    errors.append({"set": s, "doc": doc_id, "stage": "llm", "error": str(e)[:200]})
                    llm_fields = {k: None for k in FIELDS}
                timing[s]["llm"].append(time.perf_counter() - t1)
                preds["llm"] = llm_fields
                preds["hybrid"] = {k: llm_fields[k] if llm_fields[k] is not None else rules[k] for k in FIELDS}
            for m, p in preds.items():
                ok = compare(p, truth[doc_id])
                results[s][m].append({"doc": doc_id, "ok": ok,
                                      "wrong": {k: [p.get(k), truth[doc_id][k]] for k, v in ok.items() if not v}})
            print(f"{s} {doc_id} " + " ".join(f"{m}={sum(r[-1]['ok'].values())}/{len(FIELDS)}"
                                              for m, r in results[s].items()), flush=True)
    return {"ids": ids, "modes": modes, "results": results, "timing": timing, "errors": errors,
            "providers": providers}


def field_acc(rows: list[dict], field: str) -> float:
    return sum(r["ok"][field] for r in rows) / len(rows)


def overall(rows: list[dict]) -> float:
    return sum(sum(r["ok"].values()) for r in rows) / (len(rows) * len(FIELDS))


def perfect(rows: list[dict]) -> float:
    return sum(all(r["ok"].values()) for r in rows) / len(rows)


def report(data: dict) -> str:
    modes, res = data["modes"], data["results"]
    lines = ["# Evaluation report", "",
             f"Documents per set: {len(data['ids'])} synthetic Japanese business documents "
             "(請求書・見積書・納品書) with known correct values.", "",
             "* **pdf**: digital PDFs (text layer)",
             "* **scan**: the same documents rasterised, rotated, blurred, noised and JPEG-compressed, read with Tesseract OCR",
             "", "## Overall", "", "| Set | Mode | Field accuracy | Documents 100% correct |", "|---|---|---|---|"]
    for s, by_mode in res.items():
        for m in modes:
            lines.append(f"| {s} | {m} | {overall(by_mode[m]):.1%} | {perfect(by_mode[m]):.1%} |")
    for s, by_mode in res.items():
        lines += ["", f"## Per field: {s}", "", "| Field | " + " | ".join(modes) + " |",
                  "|---|" + "---|" * len(modes)]
        for f in FIELDS:
            lines.append(f"| {FIELD_LABELS[f]} ({f}) | " +
                         " | ".join(f"{field_acc(by_mode[m], f):.0%}" for m in modes) + " |")
    lines += ["", "## Speed (average seconds per document)", "", "| Set | OCR | LLM |", "|---|---|---|"]
    for s, t in data["timing"].items():
        avg = lambda xs: f"{sum(xs) / len(xs):.2f}" if xs else "-"  # noqa: E731
        lines.append(f"| {s} | {avg(t['ocr'])} | {avg(t['llm'])} |")
    if data["providers"]:
        lines += ["", "LLM calls by method/provider: " +
                  ", ".join(f"{k}: {v}" for k, v in sorted(data["providers"].items()))]
    for s, samples in data["timing"].items():
        lines.append(f"OCR coverage ({s}): {len(samples['ocr'])}/{len(data['ids'])}.")
    for error in data["errors"]:
        lines.append(f"* {error['set']}/{error['doc']} ({error['stage']}): {error['error']}")
    lines += ["", "## Typical errors", ""]
    for s, by_mode in res.items():
        m = modes[-1]
        shown = 0
        for r in by_mode[m]:
            for k, (got, want) in r["wrong"].items():
                if shown < 8:
                    lines.append(f"* {s}/{m} {r['doc']} {k}: got `{got}`, expected `{want}`")
                    shown += 1
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--sets", default="pdf,scan")
    ap.add_argument("--skip-llm", action="store_true")
    args = ap.parse_args()
    data = run(args.limit, args.sets.split(","), args.skip_llm)
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "evaluation.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    md = report(data)
    (REPORTS / "evaluation.md").write_text(md, encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
