"""Question answering over the processed documents.

The assistant has two tools and the LLM decides which to use:
* find_documents  : structured search on the extracted fields (vendor, type, dates, amounts)
                    -> good for "合計が一番高い請求書は？", "11月の請求書は何件？"
* search_text     : semantic search (BGE-M3 embeddings + keyword score) over the OCR text
                    -> good for "振込先の銀行は？", "納品場所はどこ？"
"""
from __future__ import annotations

import json
import re

import numpy as np

from . import llm, store
from .normalize import nfkc
from .schema import FIELD_LABELS

CHUNK_CHARS = 350


# ---------------------------------------------------------------- indexing
def summary_text(doc: dict) -> str:
    f = doc.get("fields") or {}
    parts = [f"[文書{doc['id']}: {doc['filename']}]"]
    for k, label in FIELD_LABELS.items():
        v = f.get(k)
        if v not in (None, ""):
            parts.append(f"{label}: {v:,}円" if isinstance(v, int) else f"{label}: {v}")
    for item in (doc.get("details") or {}).get("items",[]):
        parts.append(f"{item['description']} × {item['quantity']} = {item['amount']:,}円")
    return " / ".join(parts)


def chunk_text(text: str, size: int = CHUNK_CHARS) -> list[str]:
    lines = [l for l in text.splitlines() if l.strip()]
    chunks, cur = [], ""
    for line in lines:
        if cur and len(cur) + len(line) > size:
            chunks.append(cur)
            cur = cur.splitlines()[-1] + "\n"  # one line of overlap keeps context across chunks
        cur += line + "\n"
    if cur.strip():
        chunks.append(cur)
    return [c.strip() for c in chunks]


def index_document(doc_id: int) -> int:
    doc = store.get_document(doc_id)
    if doc is None:  # deleted meanwhile
        return 0
    texts = [summary_text(doc)] + chunk_text(doc.get("ocr_text") or "")
    try:
        vecs = llm.embed(texts)
        blobs = [np.asarray(v, dtype=np.float32).tobytes() for v in vecs]
    except llm.LLMError:
        blobs = [None] * len(texts)  # still searchable by keywords
    store.replace_chunks(doc_id, list(zip(texts, blobs)), doc["revision"])
    return len(texts)


# ---------------------------------------------------------------- retrieval
def _bigrams(s: str) -> set[str]:
    s = re.sub(r"\s", "", nfkc(s))
    return {s[i:i + 2] for i in range(len(s) - 1)}


def keyword_score(query: str, text: str) -> float:
    q = _bigrams(query)
    return len(q & _bigrams(text)) / len(q) if q else 0.0


def search_text(query: str, k: int = 5) -> list[dict]:
    chunks = store.all_chunks()
    if not chunks:
        return []
    kw = np.array([keyword_score(query, c["text"]) for c in chunks])
    sem = np.zeros(len(chunks))
    if any(c["embedding"] for c in chunks):
        try:
            q = np.asarray(llm.embed([query])[0], dtype=np.float32)
            q /= np.linalg.norm(q) + 1e-9
            for i, c in enumerate(chunks):
                if c["embedding"]:
                    v = np.frombuffer(c["embedding"], dtype=np.float32)
                    sem[i] = float(v @ q / (np.linalg.norm(v) + 1e-9))
        except llm.LLMError:
            pass
    score = 0.7 * sem + 0.3 * kw if sem.any() else kw  # hybrid: meaning + exact words
    top = np.argsort(-score)[:k]
    return [{"doc_id": chunks[i]["doc_id"], "filename": chunks[i]["filename"],
             "text": chunks[i]["text"], "score": round(float(score[i]), 3)} for i in top if score[i] > 0]


def find_documents(vendor: str | None = None, customer: str | None = None,
                   document_type: str | None = None, date_from: str | None = None,
                   date_to: str | None = None, sort_by_total: str | None = None,
                   limit: int = 10) -> list[dict]:
    rows = []
    for d in store.list_documents():
        f = d.get("fields") or {}
        if vendor and nfkc(vendor) not in (f.get("vendor_name") or ""):
            continue
        if customer and nfkc(customer) not in (f.get("customer_name") or ""):
            continue
        if document_type and document_type != f.get("document_type"):
            continue
        if date_from and (f.get("issue_date") or "") < date_from:
            continue
        if date_to and (f.get("issue_date") or "9999") > date_to:
            continue
        rows.append({"doc_id": d["id"], "filename": d["filename"], "status": d["status"], **f})
    if sort_by_total in ("asc", "desc"):
        rows.sort(key=lambda r: r.get("total") or 0, reverse=sort_by_total == "desc")
    return rows[:limit]


# ---------------------------------------------------------------- agent
TOOLS = [
    {"type": "function", "function": {
        "name": "find_documents",
        "description": "抽出済みの項目（発行元・宛先・種別・発行日・金額）で文書を検索・並べ替えする。件数、金額の比較、期間の絞り込みに使う。",
        "parameters": {"type": "object", "properties": {
            "vendor": {"type": "string", "description": "発行元の会社名（部分一致）"},
            "customer": {"type": "string", "description": "宛先の会社名（部分一致）"},
            "document_type": {"type": "string", "enum": ["請求書", "見積書", "納品書"]},
            "date_from": {"type": "string", "description": "発行日の開始 YYYY-MM-DD"},
            "date_to": {"type": "string", "description": "発行日の終了 YYYY-MM-DD"},
            "sort_by_total": {"type": "string", "enum": ["asc", "desc"]},
            "limit": {"type": "integer"},
        }, "required": []}}},
    {"type": "function", "function": {
        "name": "search_text",
        "description": "文書の本文（OCRテキスト）を意味検索する。振込先、品目、備考など項目以外の内容を調べるときに使う。",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "検索したい内容"},
        }, "required": ["query"]}}},
]

SYSTEM = """あなたは社内の業務文書（請求書・見積書・納品書）について質問に答えるアシスタントです。
必ずツールを使って情報を確認してから回答してください。推測で答えないこと。
回答は日本語で簡潔に。根拠にした文書は [文書ID] の形で示してください（例: [文書3]）。
見つからない場合は「該当する情報が見つかりませんでした」と答えてください。"""

_IMPL = {"find_documents": find_documents, "search_text": search_text}


def ask(question: str, max_rounds: int = 3) -> dict:
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": question}]
    used: list[dict] = []
    for _ in range(max_rounds):
        msg = llm.chat(messages, tools=TOOLS)
        calls = msg.get("tool_calls") or []
        if not calls:
            break
        messages.append(msg)
        for call in calls:
            fn = call["function"]["name"]
            args = call["function"].get("arguments") or {}
            if isinstance(args, str):
                args = json.loads(args or "{}")
            args = {k: v for k, v in args.items() if v not in (None, "")}
            try:
                result = _IMPL[fn](**args)
            except (KeyError, TypeError) as e:
                result = {"error": str(e)}
            used.append({"tool": fn, "args": args, "results": result})
            messages.append({"role": "tool", "tool_name": fn, "tool_call_id": call.get("id"),
                             "content": json.dumps(result, ensure_ascii=False)[:6000]})
    else:
        msg = llm.chat(messages)
    answer = msg.get("content") or ""
    cited = sorted({int(x) for x in re.findall(r"文書\s*(\d+)", answer)})
    return {"answer": answer, "tool_calls": used, "cited_documents": cited, "provider": msg.get("provider")}
