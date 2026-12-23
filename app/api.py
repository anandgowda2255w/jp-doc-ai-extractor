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

from fastapi import APIRouter, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import auth, config, llm, rag, store
from .workflow import analyze
from . import layout
import csv, hashlib, io, datetime, threading
from .normalize import normalize_fields
from .ocr import IMAGE_EXT, render_preview
from .schema import FIELD_LABELS, DocumentFields, Issue
from .validate import incomplete, validate

auth.check_config()

app = FastAPI(
    title="Japanese Document AI Extractor",
    description="請求書・見積書・納品書から項目を自動抽出し、確認・検索できるAPI",
)
api = APIRouter(prefix="/api")
_jobs = threading.BoundedSemaphore(config.MAX_JOBS)


@app.middleware("http")
async def guard(request: Request, call_next):
    client = request.client.host if request.client else "?"
    try:
        user = await run_in_threadpool(
            auth.authenticate, request.headers.get("authorization"), client
        )
    except auth.TooManyFailures:
        return JSONResponse(
            {"detail": "ログイン失敗が多すぎます。15分後に再試行してください"}, 429
        )
    # Health stays open for the container's own check
    if user is None and request.url.path != "/api/health":
        return JSONResponse(
            {"detail": "ログインが必要です"},
            401,
            {"WWW-Authenticate": 'Basic realm="Document AI", charset="UTF-8"'},
        )
    if auth.cross_site(request.method, request.headers):
        return JSONResponse({"detail": "別サイトからの操作はできません"}, 403)
    request.state.user = user
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    if request.url.path.startswith("/api"):
        response.headers["Cache-Control"] = "no-store"
    return response

MAX_BYTES = 15 * 1024 * 1024
ALLOWED = IMAGE_EXT | {".pdf"}
MODES = "^(rules|llm|hybrid)$"
SAMPLES = config.ROOT / "samples"
REPORTS = config.ROOT / "reports"
WEB_DIST = config.ROOT / "web" / "dist"


class Review(BaseModel):
    fields: dict
    items: list[layout.Item] | None = Field(None, max_length=1000)
    approve: bool = False
    # The reviewer accepts the listed gaps, such as a missing tax amount or a duplicate
    confirm: bool = False
    # The revision the reviewer was looking at. Without it only truly simultaneous saves are caught
    revision: int | None = None


CHANGED = "他のユーザーが先に更新しました。最新の内容を確認してください"


def expect(doc: dict, revision: int | None) -> None:
    if revision is not None and revision != doc["revision"]:
        raise HTTPException(409, CHANGED)


class Question(BaseModel):
    question: str = Field(max_length=2000)


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def to_confirm(doc_id: int, sha256: str | None, fields: DocumentFields, rows: list) -> list[Issue]:
    issues = incomplete(fields, rows)
    if twins := store.find_duplicates(doc_id, sha256, fields.model_dump()):
        numbers = "、".join(f"#{i}" for i in twins)
        issues.append(
            Issue(
                field="document_number",
                level="confirm",
                message=f"重複の可能性があります（{numbers}）。二重払いに注意してください",
            )
        )
    return issues


def process(
    content: bytes, filename: str, mode: str, retry: bool = True, user: str | None = None
) -> dict:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED:
        raise HTTPException(415, f"対応していないファイル形式です: {ext or filename}")
    if len(content) > MAX_BYTES:
        raise HTTPException(413, "ファイルサイズが大きすぎます（15MBまで）")
    if not _jobs.acquire(timeout=30):
        raise HTTPException(503, "処理が混み合っています。しばらくしてから再試行してください")
    try:
        ocr, result, details = analyze(content, filename, mode, retry)
    except ValueError as e:
        raise HTTPException(422, "ファイルを読み取れませんでした") from e
    except llm.LLMError as e:
        raise HTTPException(
            503, f"LLMを利用できません（「ルールのみ」なら利用可能）: {e}"
        ) from e
    finally:
        _jobs.release()
    details["uploaded_by"] = user
    config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    path = config.UPLOAD_DIR / f"{uuid.uuid4().hex}{ext}"
    path.write_bytes(content)
    sha256 = hashlib.sha256(content).hexdigest()
    try:
        doc_id = store.insert_document(filename, str(path), ocr, result, details, sha256)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    result.issues.extend(to_confirm(doc_id, sha256, result.fields, details["items"]))
    store.set_first_issues(doc_id, [i.model_dump() for i in result.issues])
    store.remove_deleted_files()
    rag.index_document(doc_id)
    return get_doc(doc_id)


@api.get("/health")
def health(request: Request):
    if request.state.user is None:
        return {"status": "ok"}
    return {"status": "ok", "user": request.state.user, **llm.status()}


@api.get("/fields")
def fields():
    return FIELD_LABELS


@api.post("/documents")
def upload(
    request: Request,
    file: UploadFile = File(...),
    mode: str = Query("hybrid", pattern=MODES),
    retry: bool = True,
):
    return process(
        file.file.read(MAX_BYTES + 1),
        file.filename or "",
        mode,
        retry,
        request.state.user,
    )


@api.get("/documents")
def list_docs():
    return [
        {
            k: d[k]
            for k in (
                "id",
                "filename",
                "created_at",
                "status",
                "fields",
                "issues",
                "method",
            )
        }
        for d in store.list_documents()
    ]


@api.get("/documents/{doc_id}")
def get_doc(doc_id: int):
    # Where the file sits on the server is nobody's business
    return {k: v for k, v in load(doc_id).items() if k != "path"}


def load(doc_id: int) -> dict:
    doc = store.get_document(doc_id)
    if not doc:
        raise HTTPException(404, "文書が見つかりません")
    return doc


@api.get("/documents/{doc_id}/preview")
def preview(doc_id: int, page: int = Query(1, ge=1)):
    doc = load(doc_id)
    if page > doc["details"].get("pages", 1):
        raise HTTPException(404)
    return Response(
        render_preview(Path(doc["path"]).read_bytes(), doc["filename"], page=page),
        media_type="image/png",
    )


@api.put("/documents/{doc_id}")
def review(doc_id: int, body: Review, request: Request):
    doc = load(doc_id)
    if doc["status"] == "approved":
        raise HTTPException(409, "承認済みです。修正するには承認を取り消してください")
    expect(doc, body.revision)
    details = doc["details"]
    doc_fields = DocumentFields(**normalize_fields(body.fields))
    rows = (
        details.get("items", [])
        if body.items is None
        else [r.model_dump() for r in body.items]
    )
    issues = validate(doc_fields) + layout.check(
        rows, doc_fields.subtotal, doc_fields.tax
    )
    questions = to_confirm(doc_id, doc.get("sha256"), doc_fields, rows)
    details["items"] = rows
    details.setdefault("revisions", []).append(
        dict(
            time=now(),
            user=request.state.user,
            fields=doc_fields.model_dump(),
            items=rows,
            approved=body.approve,
            accepted=[i.message for i in questions] if body.approve else [],
        )
    )
    if body.approve and any(i.level == "error" for i in issues):
        raise HTTPException(
            422,
            {
                "message": "エラーが残っているため承認できません",
                "issues": [i.model_dump() for i in issues + questions],
            },
        )
    if body.approve and questions and not body.confirm:
        raise HTTPException(
            422,
            {
                "message": "承認前に確認が必要です",
                "needs_confirmation": True,
                "issues": [i.model_dump() for i in issues + questions],
            },
        )
    saved = store.save_review(
        doc_id,
        doc_fields.model_dump(),
        [i.model_dump() for i in issues + questions],
        body.approve,
        details,
        doc["revision"],
    )
    if not saved:
        raise HTTPException(409, CHANGED)
    rag.index_document(doc_id)  # keep the search index in sync with corrected values
    return get_doc(doc_id)


@api.post("/documents/{doc_id}/reopen")
def reopen(doc_id: int, request: Request, revision: int | None = None):
    """Take back an approval so the values can be corrected. The history keeps both."""
    doc = load(doc_id)
    if doc["status"] != "approved":
        raise HTTPException(409, "承認されていません")
    expect(doc, revision)
    details = doc["details"]
    details.setdefault("revisions", []).append(
        dict(time=now(), user=request.state.user, reopened=True)
    )
    if not store.reopen(doc_id, details, doc["revision"]):
        raise HTTPException(409, CHANGED)
    return get_doc(doc_id)


@api.get("/documents/{doc_id}/export")
def export(doc_id: int, fmt: str = Query("json", pattern="^(csv|json)$")):
    doc = get_doc(doc_id)
    if doc["status"] != "approved":
        raise HTTPException(409, "承認が必要です")
    fields = doc["fields"]
    rows = doc["details"].get("items", [])
    if fmt == "json":
        return {**fields, "items": rows}
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=[*fields, *layout.Item.model_fields])
    writer.writeheader()
    for row in rows or [{}]:
        writer.writerow(
            {
                k: (
                    "'" + v
                    if isinstance(v, str)
                    and v.lstrip().startswith(("=", "+", "-", "@"))
                    else v
                )
                for k, v in {**fields, **row}.items()
            }
        )
    return Response(
        "\ufeff" + buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=approved.csv"},
    )


@api.delete("/documents/{doc_id}")
def delete(doc_id: int, revision: int | None = None):
    doc = load(doc_id)
    if doc["status"] == "approved":
        raise HTTPException(409, "承認済みの文書は削除できません。先に承認を取り消してください")
    expect(doc, revision)
    if not store.delete_document(doc_id, doc["revision"]):
        raise HTTPException(409, CHANGED)
    store.remove_deleted_files()
    return {"deleted": doc_id}


@api.post("/ask")
def ask(q: Question):
    if not q.question.strip():
        raise HTTPException(422, "質問を入力してください")
    try:
        return rag.ask(q.question)
    except llm.LLMError:
        hits = rag.search_text(q.question, k=3)
        snippets = [f"文書{h['doc_id']} · {h['text'][:350]}" for h in hits]
        return dict(
            answer="ローカル検索結果（原文抜粋）\n" + "\n".join(snippets)
            if hits
            else "一致する資料がありません。",
            cited_documents=sorted({h["doc_id"] for h in hits}),
            provider="keyword",
            tool_calls=[
                dict(tool="search_text", args={"query": q.question}, results=hits)
            ],
        )


@api.get("/samples")
def samples():
    return sorted(p.name for p in (SAMPLES / "scan").glob("*.png")) + sorted(
        p.name for p in (SAMPLES / "pdf").glob("*.pdf")
    )


@api.post("/samples/{name}")
def process_sample(
    request: Request,
    name: str,
    mode: str = Query("hybrid", pattern=MODES),
    retry: bool = True,
):
    if not re.fullmatch(r"doc_\d{3}\.(png|pdf)", name):
        raise HTTPException(404, "サンプルが見つかりません")
    path = SAMPLES / ("scan" if name.endswith(".png") else "pdf") / name
    if not path.exists():
        raise HTTPException(404, "サンプルが見つかりません")
    return process(path.read_bytes(), name, mode, retry, request.state.user)


@api.get("/evaluation")
def evaluation():
    path = REPORTS / "evaluation.json"
    if not path.exists():
        raise HTTPException(
            404, "評価結果がありません。python scripts/evaluate.py を実行してください"
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    summary = []
    for s, by_mode in data["results"].items():
        for m, rows in by_mode.items():
            n = len(rows)
            summary.append(
                {
                    "set": s,
                    "mode": m,
                    "field_accuracy": sum(sum(r["ok"].values()) for r in rows)
                    / (n * len(FIELD_LABELS)),
                    "perfect_documents": sum(all(r["ok"].values()) for r in rows) / n,
                    "per_field": {
                        f: sum(r["ok"][f] for r in rows) / n for f in FIELD_LABELS
                    },
                }
            )
    timing = {
        s: {k: (sum(v) / len(v) if v else None) for k, v in t.items()}
        for s, t in data["timing"].items()
    }
    benchmark = []
    for ext in ("pdf", "jpg"):
        report = REPORTS / f"test-{ext}.json"
        if not report.exists():
            continue
        tests = json.loads(report.read_text())
        if len(tests) != 40:
            continue
        for key in ("before", "after"):
            rows = [r[key] for r in tests]
            benchmark.append(
                dict(
                    ext=ext,
                    stage=key,
                    accuracy=sum(r["fields"] for r in rows) / 400,
                    perfect=sum(r["perfect"] for r in rows),
                    f1=2
                    * sum(r["tp"] for r in rows)
                    / sum(r["found"] + r["expected"] for r in rows),
                )
            )
    return {
        "benchmark": benchmark,
        "documents": len(data["ids"]),
        "summary": summary,
        "timing": timing,
        "providers": data.get("providers", {}),
    }


app.include_router(api)

if WEB_DIST.exists():
    app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
