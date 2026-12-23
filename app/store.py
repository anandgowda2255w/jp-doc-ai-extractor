"""SQLite storage for documents, extraction results, reviewer corrections and RAG chunks."""

from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from . import config

log = logging.getLogger(__name__)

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
CREATE TABLE IF NOT EXISTS files_to_delete (path TEXT PRIMARY KEY);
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
        if "revision" not in {r[1] for r in con.execute("PRAGMA table_info(documents)")}:
            # goes up with every review, approval and reopening
            con.execute("ALTER TABLE documents ADD COLUMN revision INTEGER NOT NULL DEFAULT 0")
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
    doc_id: int, fields: dict, issues: list[dict], approve: bool, details: dict, revision: int
) -> bool:
    """Save a review of ``revision``. False if anyone changed or deleted the document since."""
    with connect() as con:
        cur = con.execute(
            "UPDATE documents SET details=?, corrected=?, issues=?, status=?,"
            " revision=revision+1 WHERE id=? AND status='review' AND revision=?",
            (
                json.dumps(details),
                json.dumps(fields, ensure_ascii=False),
                json.dumps(issues, ensure_ascii=False),
                "approved" if approve else "review",
                doc_id,
                revision,
            ),
        )
        return cur.rowcount == 1


def set_first_issues(doc_id: int, issues: list[dict]) -> None:
    """Add what is only known once the document has an id. A review saved meanwhile wins."""
    with connect() as con:
        con.execute(
            "UPDATE documents SET issues=? WHERE id=? AND revision=0",
            (json.dumps(issues, ensure_ascii=False), doc_id),
        )


def reopen(doc_id: int, details: dict, revision: int) -> bool:
    """Take back the approval of ``revision``. False if someone else was first."""
    with connect() as con:
        cur = con.execute(
            "UPDATE documents SET details=?, status='review', revision=revision+1"
            " WHERE id=? AND status='approved' AND revision=?",
            (json.dumps(details), doc_id, revision),
        )
        return cur.rowcount == 1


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


def delete_document(doc_id: int, revision: int) -> bool:
    """Delete ``revision`` unless it was approved or changed since. The file goes afterwards."""
    with connect() as con:
        # Noted in the same transaction, so a file that can't be removed now is retried later.
        # This insert also takes the write lock: nothing can change before the delete.
        con.execute(
            "INSERT OR IGNORE INTO files_to_delete SELECT path FROM documents"
            " WHERE id=? AND status='review' AND revision=?",
            (doc_id, revision),
        )
        cur = con.execute(
            "DELETE FROM documents WHERE id=? AND status='review' AND revision=?",
            (doc_id, revision),
        )
        return cur.rowcount == 1


def remove_deleted_files() -> None:
    """Remove the originals of deleted documents, including any left from an earlier failure."""
    with connect() as con:
        paths = [r["path"] for r in con.execute("SELECT path FROM files_to_delete")]
    for path in paths:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError as e:
            log.warning("Could not remove a deleted document's file yet: %s", e)
            continue
        with connect() as con:
            con.execute("DELETE FROM files_to_delete WHERE path=?", (path,))


def replace_chunks(doc_id: int, chunks: list[tuple[str, bytes | None]], revision: int) -> None:
    """Index the text of ``revision``. Skipped when the document has moved on: that change indexes itself."""
    with connect() as con:
        con.execute("BEGIN IMMEDIATE")
        current = con.execute("SELECT revision FROM documents WHERE id=?", (doc_id,)).fetchone()
        if current is None or current["revision"] != revision:
            return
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
