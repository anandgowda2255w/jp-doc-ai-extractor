"""REST API + web app.

Run:  uvicorn app.api:app --port 8000
  * API under /api        (interactive docs at /docs)
  * React app at /        (after `npm run build` in web/; during development use `npm run dev`)
"""
from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

from fastapi import APIRouter, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, llm, rag, store
from .extract import extract
from .normalize import normalize_fields
from .ocr import IMAGE_EXT, extract_text, render_preview
from .schema import FIELD_LABELS, DocumentFields
from .validate import validate

app = FastAPI(title="Japanese Document AI Extractor",
              description="請求書・見積書・納品書から項目を自動抽出し、確認・検索できるAPI")
api = APIRouter(prefix="/api")

MAX_BYTES = 15 * 1024 * 1024
ALLOWED = IMAGE_EXT | {".pdf"}
MODES = "^(rules|llm|hybrid)$"
SAMPLES = config.ROOT / "samples"
REPORTS = config.ROOT / "reports"
WEB_DIST = config.ROOT / "web" / "dist"


class Review(BaseModel):
    fields: dict
    approve: bool = False


class Question(BaseModel):
    question: str


def process(content: bytes, filename: str, mode: str) -> dict:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED:
        raise HTTPException(415, f"対応していないファイル形式です: {ext or filename}")
    if len(content) > MAX_BYTES:
        raise HTTPException(413, "ファイルサイズが大きすぎます（15MBまで）")
    try:
        ocr = extract_text(content, filename)
    except Exception as e:  # corrupt PDF / unreadable image
        raise HTTPException(422, f"ファイルを読み取れませんでした: {e}") from e
    try:
        result = extract(ocr.text, mode=mode)
    except llm.LLMError as e:
        raise HTTPException(503, f"LLMを利用できません（「ルールのみ」なら利用可能）: {e}") from e
    config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    path = config.UPLOAD_DIR / f"{uuid.uuid4().hex}{ext}"
    path.write_bytes(content)
    doc_id = store.insert_document(filename, str(path), ocr, result)
    rag.index_document(doc_id)
    return store.get_document(doc_id)


@api.get("/health")
def health():
    return {"status": "ok", **llm.status()}


@api.get("/fields")
def fields():
    return FIELD_LABELS


@api.post("/documents")
async def upload(file: UploadFile = File(...), mode: str = Query("hybrid", pattern=MODES)):
    return process(await file.read(), file.filename or "", mode)


@api.get("/documents")
def list_docs():
    return [{k: d[k] for k in ("id", "filename", "created_at", "status", "fields", "issues", "method")}
            for d in store.list_documents()]


@api.get("/documents/{doc_id}")
def get_doc(doc_id: int):
    doc = store.get_document(doc_id)
    if not doc:
        raise HTTPException(404, "文書が見つかりません")
    return doc


@api.get("/documents/{doc_id}/preview")
def preview(doc_id: int):
    doc = get_doc(doc_id)
    return Response(render_preview(Path(doc["path"]).read_bytes(), doc["filename"]), media_type="image/png")


@api.put("/documents/{doc_id}")
def review(doc_id: int, body: Review):
    get_doc(doc_id)
    doc_fields = DocumentFields(**normalize_fields(body.fields))
    issues = validate(doc_fields)
    if body.approve and any(i.level == "error" for i in issues):
        raise HTTPException(422, {"message": "エラーが残っているため承認できません",
                                  "issues": [i.model_dump() for i in issues]})
    store.save_review(doc_id, doc_fields.model_dump(), [i.model_dump() for i in issues], body.approve)
    rag.index_document(doc_id)  # keep the search index in sync with corrected values
    return store.get_document(doc_id)


@api.delete("/documents/{doc_id}")
def delete(doc_id: int):
    doc = get_doc(doc_id)
    store.delete_document(doc_id)
    Path(doc["path"]).unlink(missing_ok=True)
    return {"deleted": doc_id}


@api.post("/ask")
def ask(q: Question):
    if not q.question.strip():
        raise HTTPException(422, "質問を入力してください")
    try:
        return rag.ask(q.question)
    except llm.LLMError as e:
        raise HTTPException(503, str(e)) from e


@api.get("/samples")
def samples():
    return sorted(p.name for p in (SAMPLES / "scan").glob("*.png")) + \
        sorted(p.name for p in (SAMPLES / "pdf").glob("*.pdf"))


@api.post("/samples/{name}")
def process_sample(name: str, mode: str = Query("hybrid", pattern=MODES)):
    if not re.fullmatch(r"doc_\d{3}\.(png|pdf)", name):
        raise HTTPException(404, "サンプルが見つかりません")
    path = SAMPLES / ("scan" if name.endswith(".png") else "pdf") / name
    if not path.exists():
        raise HTTPException(404, "サンプルが見つかりません")
    return process(path.read_bytes(), name, mode)


@api.get("/evaluation")
def evaluation():
    path = REPORTS / "evaluation.json"
    if not path.exists():
        raise HTTPException(404, "評価結果がありません。python scripts/evaluate.py を実行してください")
    data = json.loads(path.read_text(encoding="utf-8"))
    summary = []
    for s, by_mode in data["results"].items():
        for m, rows in by_mode.items():
            n = len(rows)
            summary.append({
                "set": s, "mode": m,
                "field_accuracy": sum(sum(r["ok"].values()) for r in rows) / (n * len(FIELD_LABELS)),
                "perfect_documents": sum(all(r["ok"].values()) for r in rows) / n,
                "per_field": {f: sum(r["ok"][f] for r in rows) / n for f in FIELD_LABELS},
            })
    timing = {s: {k: (sum(v) / len(v) if v else None) for k, v in t.items()} for s, t in data["timing"].items()}
    return {"documents": len(data["ids"]), "summary": summary, "timing": timing,
            "providers": data.get("providers", {})}


app.include_router(api)

if WEB_DIST.exists():
    app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
