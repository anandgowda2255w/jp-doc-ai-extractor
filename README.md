# Japanese Document AI Extractor · 日本語業務文書の抽出と確認

Review Japanese invoices, quotations, delivery notes and receipts before exporting accounting data. Each extracted row can be checked against the original page. A reviewer can correct values, see validation issues, approve a document and search indexed text.

**Measured takeaway.** All 40 held-out synthetic digital PDFs matched every field and row. No held-out scan did. Keep a reviewer in the loop for scans. The small vision model also missed most totals, so it stays in the research harness.

[Two-minute demo and interview guide](docs/interview.md) · [Research scripts](scripts) · [Training notebook](notebooks/01_japanese_document_lora.ipynb) · [Checkpoint log](PROGRESS.md)

## Run locally

```sh
docker compose -f compose.yaml -f compose.demo.yaml up --build
```

Open [the app](http://localhost:8000) or [API docs](http://localhost:8000/docs). The first build downloads base images, Python packages, Node packages and Japanese OCR data. No API key, GPU or model subscription is needed. The app binds to loopback. SQLite, uploads and revision history persist in the documents volume. Use fictional data.

1. Select ルールのみ and the PDF for doc_003. Click 確認する.
2. Focus a quantity to highlight its source. Change it and try 承認. Restore the original quantity to clear the arithmetic error.
3. Approve and download CSV or JSON. Try AIに質問 with 精密加工部品. Without Ollama it returns matching excerpts and document links.
4. Compare a scan with the retry box enabled and disabled. Check the row count against the source even when totals balance.

## Run it for a team

```sh
docker compose build
docker compose run --rm extractor python -m app.auth NAME   # prints an entry for APP_USERS
cp .env.example .env                                        # paste the entry, comma-separated
docker compose up -d
```

- The app refuses to start without users. Passwords are stored as salted scrypt hashes, and repeated wrong passwords are blocked for 15 minutes.
- Sign-in uses HTTP Basic, so put an HTTPS reverse proxy in front of `127.0.0.1:8000`. Set `FORWARDED_ALLOW_IPS` to the proxy's address so blocking works per visitor.
- All users share one role and one document list.
- Back up the `documents` volume. It holds the originals, the database and the history. The container runs as user 10001, so a volume from an older version needs `docker compose run --rm --user root extractor chown -R app data` once.

![Japanese upload screen with synthetic samples](docs/upload.png)
![Reviewing a delivery note with the source row highlighted](docs/review.png)

## How it works

```mermaid
flowchart TD
  UI[React and TypeScript] --> API[FastAPI]
  API --> PAGE{Per page}
  PAGE -->|Digital| PDF[PyMuPDF text and positions]
  PAGE -->|Image| OCR[Tesseract or optional PP-OCRv6]
  PDF --> L[Group tokens by coordinates]
  OCR --> L
  L --> X[Extract fields and table rows]
  X --> V[Normalize Japanese values and validate]
  V -->|Scan with errors or missing rows| R[LangGraph retry up to twice]
  R --> OCR
  V --> H[Human review]
  H --> S[(SQLite and local files)]
  S --> Q[Keyword search or local Ollama tools]
  S --> E[Approved JSON and CSV]
```

- **Layout.** Cluster words by vertical position and sort left to right. Detect a header and parse aligned rows with description, quantity, unit price, amount and optional tax rate. Store normalized page coordinates. This is geometric layout analysis. No learned layout detector is required.
- **Validation.** Normalize full-width text, Japanese era dates, currency and company honorifics. Check required fields, date order, registration check digits, line products, subtotal, grouped tax and total. A valid check digit does not prove registration.
- **Recovery.** Try segmentation modes 6, 4 and 11 at most once each. Rank attempts by error count, missing rows, issue count and missing fields. Keep alternatives in the document details. Retries use rules and reread the document. They can lose correct rows. Disable the checkbox or pass `retry=false` for a single pass.
- **Review.** Scores are source-line heuristics. Digital words start at 100. OCR uses mean token scores. A flagged field is capped at 40. Missing evidence is shown as a dash. The low-score filter uses 80 as a display threshold. Scores refer to the original prediction and are not calibrated probabilities. Approval is always manual. Errors block approval, warnings do not. A total without subtotal, tax or rows, or a likely duplicate (same file, or same issuer and number), needs an explicit confirmation that is kept in the history. Approved documents are locked until someone takes the approval back. The history records who uploaded, saved, approved and reopened. Every change raises the document's `revision`. The API answers 409 when a save, approval, reopening or deletion was based on an older one, and the page then shows both versions so that no typing is lost. API clients should send the `revision` they read. Existing databases gain the column on first use; back up `data/` before upgrading, and to go back restore that copy.
- **Search.** Corrections reindex the document. Keyword retrieval uses Japanese bigrams. Optional local BGE-M3 embeddings and Ollama tool calls support semantic and structured search. Search includes unapproved material and original OCR, so verify citations before use.

## Results on synthetic data

The [locked manifest](reports/corpus.lock.json) contains 200 unique documents and ten layouts. Both renderings stay together. Training uses 120 IDs, validation uses 40 and test uses 40. Layouts 8 and 9 appear only in test. Each split contains all four document types. This benchmark uses fictional names, dates and amounts, with shared generator vocabulary.

### Original versus upgraded application

The original rules from commit 834f717 were run separately on the same locked files. Each set has 400 header values including correct nulls and 144 line items. Row F1 matches multisets of all five normalized row attributes, ignoring order. Perfect means all ten fields and all rows match. The original version did not output rows.

| Input | Pipeline | Header accuracy | Row F1 | Perfect | Median / p95 seconds |
|---|---|---:|---:|---:|---:|
| PDF | Original | 400/400 | — | — | 0.01 / 0.03 |
| PDF | Upgraded | 400/400 | 1.000 | 40/40 | 0.01 / 0.02 |
| Scan | Original Tesseract Fast | 312/400 (78.0%) | — | — | 2.54 / 6.46 |
| Scan | Upgraded first pass | 305/400 (76.25%) | 0.648 | 0/40 | — |
| Scan | Upgraded with retries | 314/400 (78.5%) | 0.627 | 0/40 | 7.73 / 24.92 |

34 scans triggered retries. Nine more header values matched than on the upgraded first pass, but exact matched rows fell from 79 to 73. The first pass was captured inside the workflow, so no standalone latency is claimed. Timings are wall-clock measurements on a shared CPU under concurrent load. They are unsuitable for capacity planning. [Original](reports/original.json) · [PDF](reports/test-pdf.json) · [Scans](reports/test-jpg.json)

### OCR selection on validation scans

| Local engine + identical rules | First 8 header values correct out of 80 | All 40 out of 400 | Median seconds on first 8 |
|---|---:|---:|---:|
| [Tesseract Fast](reports/fast.json) | 65 | 316 | 2.67 |
| [Tesseract Best](reports/best.json) | 58 | 292 | 6.19 |
| [PP-OCRv6 Medium via RapidOCR](reports/paddle.json) | 80 | — | 31.42 |

The Paddle run was limited to the first eight validation scans for CPU cost and time. It is promising for quality, but that subset is too small to establish a winner across layouts. Tesseract Fast is the lightweight default. On these same eight scans, Fast made 93 edits over 1,772 normalized characters (5.25% CER), including 5 edits over 733 digits and 41 over 741 Japanese characters when scored separately. [CER counts](reports/cer-fast.json)

### Direct vision versus prompting with LoRA

Same eight validation images, same prompt, exact grand total in yen. All three OCR pipelines read 8/8 totals. A CPU-sized [SmolVLM-256M-Instruct](https://huggingface.co/HuggingFaceTB/SmolVLM-256M-Instruct) pilot used 16 training scans, one step per scan, rank 4, alpha 8, query/value projections and greedy generation. This replaced the planned larger GPU models for this experiment. No claim is made about Qwen or PaddleOCR-VL performance.

| Method | Exact totals | Median seconds |
|---|---:|---:|
| Prompt only | 0/8 | 8.43 |
| Same prompt + LoRA | 1/8 | 11.43 |

One additional correct total is weak evidence. The adapter is excluded from the app. [Raw answers](reports/vision.json) · [Notebook](notebooks/01_japanese_document_lora.ipynb)

The historical [30-document report](reports/evaluation.md) uses different layouts and a hosted model. It is retained for provenance. No hosted inference was used for the new results.

## Configuration and reproduction

Python 3.12, Node 22 and Tesseract 5 with jpn and eng are recommended. From the repository root, install dependencies into a fresh virtual environment.

```sh
pip install -r requirements-dev.txt
python -m pytest -q
(cd web && npm ci && npm run build)
python -m playwright install chromium
# With Compose running, this creates a synthetic approved record
python scripts/browser_check.py
python -m scripts.corpus
python -m scripts.verify
python scripts/stats.py
```

The renderer verifies hashes against the committed lock. Different rasterizer or JPEG versions can change hashes. Investigate any mismatch before evaluation. Never regenerate the lock to accept test changes. The older scripts/generate_samples.py is a separate legacy generator.

For OCR reproduction, place jpn.traineddata and eng.traineddata from [Fast](https://github.com/tesseract-ocr/tessdata_fast) and [Best](https://github.com/tesseract-ocr/tessdata_best) into separate directories. Use the following shell commands after generating the corpus. They overwrite corresponding local measurement files.

```sh
export OMP_THREAD_LIMIT=1 TESSDATA_DIR=/absolute/path/to/fast
python -m scripts.ocr_compare fast
TESSDATA_DIR=/absolute/path/to/best python -m scripts.ocr_compare best
python -m scripts.cer
python -m scripts.locked pdf
python -m scripts.locked jpg
mkdir -p data/baseline
git archive 834f717 app | tar -x -C data/baseline
PYTHONPATH=data/baseline TESSERACT_CMD=tesseract python scripts/original.py
```

Optional model experiments run separately from the web service. Use the notebook on free Colab or Kaggle with a project ZIP, or run locally. Only synthetic examples belong in the notebook.

```sh
pip install -r requirements-research.txt
python -m scripts.paddle_weights
OCR_ENGINE=paddle python -m scripts.ocr_compare paddle
python -m scripts.vision
python scripts/stats.py
# Optional higher-compute OCR service after downloading weights
docker compose -f compose.yaml -f compose.paddle.yaml up --build
```

The model downloader verifies SHA-256 before writing ONNX files. Paddle falls back to Tesseract when unavailable. For a native launch use `uvicorn app.api:app --port 8000`. Configure OCR_ENGINE, PP_DIR, TESSDATA_DIR, VISION_MODEL, OLLAMA_URL, LLM_MODEL and EMBED_MODEL through [.env.example](.env.example). The standard Compose image uses its own defaults. Host localhost is separate from container localhost. Native Ollama is optional. The API rejects non-local model URLs. Do not connect a local proxy to a cloud service.

## Limitations and licences

- Supports PDFs up to 12 pages and uploads up to 15 MiB. Scans may be slow. Mixed-page routing cannot reliably separate an image and a misleading text layer on one page. Geometric matching can associate repeated amounts with the wrong line.
- The synthetic scans use grayscale, rotation, blur and JPEG compression. Multi-page scans are vertically concatenated. Real photos, handwriting, vertical writing, wrapped names, discounts and complex tables need separate evaluation. Row arithmetic assumes positive integer quantities and whole yen.
- No encryption at rest and no separate roles. Files and revisions remain local until deletion. Protect the data volume. Keep untrusted documents away from public-facing deployments.
- Tesseract, PaddleOCR and SmolVLM model cards or projects list Apache 2.0. Review the specific weights and redistribution terms before shipping. [PyMuPDF](https://pymupdf.readthedocs.io/en/latest/about.html#license) is offered under AGPL or commercial terms. No third-party model weights are bundled.

## 日本語概要

請求書・見積書・納品書・領収書から項目と明細を抽出し、原本と照合して承認後に CSV・JSON で出力するローカルアプリです。未学習レイアウトの合成 PDF は 40 件すべてが完全一致しましたが、スキャン画像は 40 件中 0 件でした。再読取で項目の正解数が増える一方、明細の F1 は低下しました。金額と明細は必ず原本で確認してください。
