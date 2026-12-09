# 日本語業務文書 AI抽出・自動化システム
**Japanese Document AI Extractor** — OCR + LLM (Tool Calling) + RAG

請求書・見積書・納品書（PDF・スキャン画像・スマホ写真）から、書類番号・日付・取引先・登録番号・金額などを自動で抽出し、
人が確認・修正して承認できる Web アプリです。抽出した文書には AI に自然言語で質問できます。

Extracts structured fields from Japanese business documents (invoices, quotations, delivery notes), validates them
with business rules, lets a person review and approve the result, and answers questions about the documents.

---

## Features

| | |
|---|---|
| **OCR** | Digital PDFs use the embedded text layer; scans and photos are cleaned up (grayscale, upscale, contrast, denoise) and read with Tesseract (`jpn+eng`). OCR quirks are repaired (`請 求 書` → `請求書`, `550, 300` → `550,300`). |
| **LLM extraction (Tool Calling)** | The LLM must call a `save_document_fields` tool with the values it found. If a model answers in text instead, the call is repeated in strict JSON mode. |
| **Any LLM provider** | Groq, OpenAI, Gemini, Anthropic, Mistral, DeepSeek, OpenRouter, any OpenAI-compatible endpoint (Azure OpenAI, vLLM, LM Studio, company gateway), your own adapter, or local Ollama — tried in order with automatic fallback. |
| **Normalisation** | LLM output is never trusted as-is: 和暦 → 西暦 (`令和8年11月30日` → `2026-11-30`), full-width → half-width, `¥605,330-（税込）` → `605330`, `御中`/`様` removed. |
| **Validation** | 小計 + 消費税 = 合計, tax rate 10 % / 8 %, due date after issue date, required fields, and the **check digit of the 登録番号** (法人番号 algorithm) to catch OCR misreads. |
| **Human review** | Side-by-side original and fields; problems are highlighted on the field; documents with errors cannot be approved. |
| **AI Q&A (agent + RAG)** | The LLM chooses between two tools: `find_documents` (structured search / sort on extracted fields) and `search_text` (hybrid semantic + keyword search with **BGE-M3** embeddings over the OCR text). Answers cite the documents used. |
| **Evaluation** | Synthetic documents with known answers, digital and "scanned" (rotated, blurred, noisy, JPEG), measured field by field for rules / LLM / hybrid. |

## Architecture

```mermaid
flowchart LR
    U[React + TypeScript UI] -->|/api| A[FastAPI]
    A --> O[OCR<br/>PyMuPDF text layer<br/>or Tesseract jpn]
    O --> E{Extraction}
    E -->|rules| R[Regex baseline]
    E -->|LLM tool call| L[LLM provider layer<br/>Groq / OpenAI / Gemini / Anthropic /<br/>OpenAI-compatible / custom / Ollama]
    R --> N[Normalise<br/>和暦・全角・金額]
    L --> N
    N --> V[Validate<br/>金額・税率・日付・登録番号]
    V --> S[(SQLite<br/>documents + chunks)]
    S --> I[Index<br/>BGE-M3 embeddings]
    U -->|question| Q[Agent]
    Q -->|find_documents| S
    Q -->|search_text| I
    Q --> L
```

**Hybrid mode** uses the LLM first and fills any field it left empty from the rule-based result, so one weak
answer does not lose a value the rules could read.

## Evaluation

`python scripts/evaluate.py` — 30 synthetic documents × 2 sets, 10 fields each. Full report: [reports/evaluation.md](reports/evaluation.md).

| Set | Mode | Field accuracy | Documents 100 % correct |
|---|---|---|---|
| Digital PDF | rules | 100.0 % | 100.0 % |
| Scanned image (OCR) | rules | 88.3 % | 36.7 % |

LLM and hybrid rows are added by running the script with an API key configured.

Honest notes:
* The synthetic documents share two layouts, so the regex rules fit them very well. Real documents vary much more;
  that is where the LLM matters, and why hybrid mode keeps both.
* On scans the misses come from OCR (e.g. the `消費税` label or a small-print due date being misread), not from
  the parsing; the 登録番号 check digit flags many of these for the reviewer.

## Run it

Requirements: Python 3.11+, Node 18+, [Tesseract](https://github.com/tesseract-ocr/tesseract) 5,
and (for RAG search) [Ollama](https://ollama.com) with `ollama pull bge-m3`.

```bash
# 1. Python
python -m venv .venv && .venv\Scripts\activate        # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

# 2. Japanese OCR model (tessdata_best, 14 MB) into ./tessdata
curl -L -o tessdata/jpn.traineddata https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/main/jpn.traineddata
curl -L -o tessdata/eng.traineddata https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/main/eng.traineddata

# 3. LLM key: copy .env.example to .env and fill in any one key (GROQ_API_KEY, GEMINI_API_KEY, OPENAI_API_KEY, ...)
cp .env.example .env

# 4. Web UI
cd web && npm install && npm run build && cd ..

# 5. Start (UI at http://localhost:8000, API docs at http://localhost:8000/docs)
uvicorn app.api:app --port 8000
```

Development with hot reload: run the API as above and `npm run dev` in `web/` (http://localhost:5173).

Sample data and evaluation:

```bash
python scripts/generate_samples.py --count 30   # samples/pdf, samples/scan, samples/ground_truth.json
python scripts/evaluate.py                       # reports/evaluation.md
pytest                                           # 29 tests, no network or keys needed
```

## LLM providers

Set `DOCAI_LLM_PROVIDERS` to the order to try. Providers without a key are skipped.

```ini
DOCAI_LLM_PROVIDERS=groq,gemini,openai,anthropic,ollama
GEMINI_API_KEY=...                       # only the keys you have
```

| Provider | Key | Default model |
|---|---|---|
| groq | `GROQ_API_KEY` | qwen/qwen3-32b |
| openai | `OPENAI_API_KEY` | gpt-4o-mini |
| gemini | `GEMINI_API_KEY` | gemini-2.5-flash |
| anthropic | `ANTHROPIC_API_KEY` | claude-haiku-4-5 |
| mistral / deepseek / openrouter | `<NAME>_API_KEY` | see `app/llm.py` |
| openai_compat | `DOCAI_OPENAI_COMPAT_BASE_URL`, `_MODEL`, `_API_KEY`, `_AUTH_HEADER` | any |
| custom | `DOCAI_CUSTOM_PROVIDER=module:function` | your adapter |
| ollama | none (local) | qwen3:4b |

Behaviour: 429/503 → wait for `Retry-After` and retry; other 4xx (wrong key, bad request) → next provider immediately;
every provider failed → error (the app never invents values). Per-provider health is shown in the UI and at `/api/health`.

## API

| Method | Path | |
|---|---|---|
| POST | `/api/documents?mode=hybrid\|llm\|rules` | upload a PDF/image, extract, validate, index |
| GET | `/api/documents`, `/api/documents/{id}` | list / detail (OCR text, fields, issues) |
| GET | `/api/documents/{id}/preview` | first page as PNG |
| PUT | `/api/documents/{id}` | save corrections (`approve: true` is refused while errors remain) |
| POST | `/api/ask` | question → agent answer with tool calls and cited documents |
| GET | `/api/evaluation` | evaluation summary |
| GET | `/api/health` | provider status and health |

## Project layout

```
app/            FastAPI app: ocr, extract (rules + LLM), normalize, validate, llm (providers), rag (agent), store
web/            React + TypeScript (Vite) UI
scripts/        generate_samples.py, evaluate.py
samples/        30 synthetic documents (PDF + scanned PNG) and ground_truth.json
reports/        evaluation results
tests/          pytest (normalisation, validation, provider fallback, API flow)
```

All companies, numbers, registration numbers and bank accounts in `samples/` are fictional.
