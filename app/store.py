"""SQLite storage for documents, extraction results, reviewer corrections and RAG chunks."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    filename    TEXT NOT NULL,
    path        TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    ocr_text    TEXT,
    ocr_source  TEXT,
    ocr_conf    REAL,
    extracted   TEXT,           -- JSON: what the AI extracted
    corrected   TEXT,           -- JSON: final values after human review
    issues      TEXT,           -- JSON: validation issues
    method      TEXT,
    seconds     REAL,
    status      TEXT NOT NULL DEFAULT 'review'   -- review | approved
);
CREATE TABLE IF NOT EXISTS chunks (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id    INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    idx       INTEGER NOT NULL,
    text      TEXT NOT NULL,
    embedding BLOB            -- float32 vector (NULL if embeddings were unavailable)
);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);
"""


@contextmanager
def connect():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(config.DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        con.executescript(SCHEMA)
        if "details" not in {r[1] for r in con.execute("PRAGMA table_info(documents)")}:
            con.execute("ALTER TABLE documents ADD COLUMN details TEXT DEFAULT '{}' ")
        if "sha256" not in {r[1] for r in con.execute("PRAGMA table_info(documents)")}:
            con.execute("ALTER TABLE documents ADD COLUMN sha256 TEXT")
        con.execute("CREATE INDEX IF NOT EXISTS idx_documents_sha ON documents(sha256)")
        yield con
        con.commit()
    finally:
        con.close()


def _row(r: sqlite3.Row | None) -> dict | None:
    if r is None:
        return None
    d = dict(r)
    for k in ("extracted", "corrected", "issues", "details"):
        d[k] = json.loads(d[k]) if d.get(k) else None
    d["fields"] = d["corrected"] or d["extracted"]
    return d


def insert_document(filename: str, path: str, ocr, result, details=None, sha256=None) -> int:
    with connect() as con:
        cur = con.execute(
            "INSERT INTO documents (filename, path, created_at, ocr_text, ocr_source, ocr_conf,"
            " extracted, issues, method, seconds) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                filename,
                path,
                datetime.now().isoformat(timespec="seconds"),
                ocr.text,
                ocr.source,
                ocr.confidence,
                result.fields.model_dump_json(),
                json.dumps([i.model_dump() for i in result.issues], ensure_ascii=False),
                result.method,
                result.seconds,
            ),
        )
        con.execute(
            "UPDATE documents SET details=?, sha256=? WHERE id=?",
            (json.dumps(details or {}), sha256, cur.lastrowid),
        )
        return cur.lastrowid


def get_document(doc_id: int) -> dict | None:
    with connect() as con:
        return _row(
            con.execute("SELECT * FROM documents WHERE id=?", (doc_id,)).fetchone()
        )


def list_documents() -> list[dict]:
    with connect() as con:
        rows = con.execute("SELECT * FROM documents ORDER BY id DESC").fetchall()
        return [_row(r) for r in rows]


def save_review(
    doc_id: int, fields: dict, issues: list[dict], approve: bool, details: dict
) -> bool:
    """Save a review. False if the document was approved or deleted in the meantime."""
    with connect() as con:
        cur = con.execute(
            "UPDATE documents SET details=?, corrected=?, issues=?, status=?"
            " WHERE id=? AND status='review'",
            (
                json.dumps(details),
                json.dumps(fields, ensure_ascii=False),
                json.dumps(issues, ensure_ascii=False),
                "approved" if approve else "review",
                doc_id,
            ),
        )
        return cur.rowcount == 1


def set_details(doc_id: int, issues: list[dict], details: dict, reopen: bool = False) -> None:
    with connect() as con:
        con.execute(
            "UPDATE documents SET issues=?, details=? WHERE id=?",
            (json.dumps(issues, ensure_ascii=False), json.dumps(details), doc_id),
        )
        if reopen:
            con.execute("UPDATE documents SET status='review' WHERE id=?", (doc_id,))


def find_duplicates(doc_id: int, sha256: str | None, fields: dict) -> list[int]:
    """Other documents with the same file, or the same issuer and document number."""
    vendor, number = fields.get("vendor_name"), fields.get("document_number")
    found = []
    for d in list_documents():
        other = d["fields"] or {}
        same_file = sha256 and d.get("sha256") == sha256
        same_number = vendor and number and (
            (other.get("vendor_name"), other.get("document_number")) == (vendor, number)
        )
        if d["id"] != doc_id and (same_file or same_number):
            found.append(d["id"])
    return sorted(found)


def delete_document(doc_id: int) -> None:
    with connect() as con:
        con.execute("DELETE FROM documents WHERE id=?", (doc_id,))


def replace_chunks(doc_id: int, chunks: list[tuple[str, bytes | None]]) -> None:
    with connect() as con:
        con.execute("DELETE FROM chunks WHERE doc_id=?", (doc_id,))
        con.executemany(
            "INSERT INTO chunks (doc_id, idx, text, embedding) VALUES (?,?,?,?)",
            [(doc_id, i, t, e) for i, (t, e) in enumerate(chunks)],
        )


def all_chunks() -> list[dict]:
    with connect() as con:
        rows = con.execute(
            "SELECT c.id, c.doc_id, c.idx, c.text, c.embedding, d.filename"
            " FROM chunks c JOIN documents d ON d.id = c.doc_id"
        ).fetchall()
        return [dict(r) for r in rows]
