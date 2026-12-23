"""Two people working on the same document. Nobody's work, and no approved file, may vanish."""
import json
import sqlite3
import threading
from pathlib import Path

import pytest

from app import api, config, rag, store
from tests.test_production import approve, client, upload  # noqa: F401


def during_next_load(monkeypatch, action):
    """Run ``action`` after the next request has read the document but before it writes."""
    real, done = api.load, []

    def load(doc_id):
        doc = real(doc_id)
        if not done:
            done.append(True)
            action()
        return doc

    monkeypatch.setattr(api, "load", load)


def test_approval_beats_a_deletion_that_had_already_started(client, monkeypatch):
    doc = upload(client).json()
    url = f"/api/documents/{doc['id']}"
    path = Path(store.get_document(doc["id"])["path"])
    replies = []
    during_next_load(monkeypatch, lambda: replies.append(approve(client, doc)))
    assert client.delete(url).status_code == 409
    assert replies[0].status_code == 200
    after = client.get(url)
    assert after.status_code == 200 and after.json()["status"] == "approved"
    assert path.exists() and len(after.json()["details"]["revisions"]) == 1


def test_overlapping_corrections_keep_both_or_refuse_one(client, monkeypatch):
    doc = upload(client).json()
    url = f"/api/documents/{doc['id']}"

    def correct(name):
        return client.put(url, json={"fields": {**doc["fields"], "vendor_name": name}})

    replies = []
    during_next_load(monkeypatch, lambda: replies.append(correct("Bの修正")))
    late = correct("Aの修正")
    assert replies[0].status_code == 200 and late.status_code == 409
    saved = client.get(url).json()
    assert saved["fields"]["vendor_name"] == "Bの修正"
    assert [r["fields"]["vendor_name"] for r in saved["details"]["revisions"]] == ["Bの修正"]


def test_a_page_opened_before_someone_else_saved_cannot_overwrite_it(client):
    doc = upload(client).json()
    url = f"/api/documents/{doc['id']}"
    body = {"fields": {**doc["fields"], "vendor_name": "先の修正"}, "revision": doc["revision"]}
    first = client.put(url, json=body).json()
    assert first["revision"] == doc["revision"] + 1
    stale = client.put(url, json={**body, "fields": {**doc["fields"], "vendor_name": "後の修正"}})
    assert stale.status_code == 409
    assert client.put(url, json={**body, "approve": True}).status_code == 409
    assert client.delete(url, params={"revision": doc["revision"]}).status_code == 409
    again = client.put(url, json={**body, "revision": first["revision"]}).json()
    assert len(again["details"]["revisions"]) == 2


def test_reopening_twice_keeps_one_entry(client, monkeypatch):
    doc = upload(client).json()
    url = f"/api/documents/{doc['id']}"
    approved = approve(client, doc).json()
    replies = []
    during_next_load(monkeypatch, lambda: replies.append(client.post(url + "/reopen")))
    assert client.post(url + "/reopen").status_code == 409
    history = client.get(url).json()["details"]["revisions"]
    assert replies[0].status_code == 200 and [bool(r.get("reopened")) for r in history] == [False, True]
    assert approved["fields"] == client.get(url).json()["fields"]


def test_many_reviewers_at_once_lose_nothing(client):
    doc = upload(client).json()
    url = f"/api/documents/{doc['id']}"
    start, codes = threading.Barrier(8), []

    def save(n):
        start.wait()
        reply = client.put(url, json={"fields": {**doc["fields"], "vendor_name": f"修正{n}"}})
        codes.append((n, reply.status_code))

    threads = [threading.Thread(target=save, args=(n,)) for n in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    accepted = {f"修正{n}" for n, code in codes if code == 200}
    assert {code for _, code in codes} <= {200, 409} and accepted
    saved = client.get(url).json()
    assert {r["fields"]["vendor_name"] for r in saved["details"]["revisions"]} == accepted
    assert len(saved["details"]["revisions"]) == len(accepted) == saved["revision"]


def test_exports_hold_the_approved_values(client):
    doc = upload(client).json()
    url = f"/api/documents/{doc['id']}"
    done = approve(client, doc, revision=doc["revision"], fields={"vendor_name": "確定した会社"})
    assert done.status_code == 200
    assert client.get(url + "/export?fmt=json").json()["vendor_name"] == "確定した会社"
    assert "確定した会社" in client.get(url + "/export?fmt=csv").text


def test_a_file_that_cannot_be_removed_is_retried(client, monkeypatch):
    doc = upload(client).json()
    path = Path(store.get_document(doc["id"])["path"])
    real = Path.unlink

    def locked(self, missing_ok=False):
        raise PermissionError("in use")

    monkeypatch.setattr(Path, "unlink", locked)
    assert client.delete(f"/api/documents/{doc['id']}").status_code == 200
    assert path.exists()
    monkeypatch.setattr(Path, "unlink", real)
    store.remove_deleted_files()
    assert not path.exists()
    with store.connect() as con:
        assert con.execute("SELECT COUNT(*) FROM files_to_delete").fetchone()[0] == 0


def test_a_slow_index_never_replaces_a_newer_one(client):
    doc = upload(client).json()
    client.put(f"/api/documents/{doc['id']}", json={"fields": {**doc["fields"], "vendor_name": "新しい会社"}})
    store.replace_chunks(doc["id"], [("古い会社", None)], doc["revision"])
    texts = " ".join(c["text"] for c in store.all_chunks())
    assert "新しい会社" in texts and "古い会社" not in texts
    store.replace_chunks(999, [("x", None)], 0)  # deleted meanwhile: no error


def test_a_database_from_the_previous_version_is_upgraded(client):
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    original = config.DATA_DIR / "old.pdf"
    original.write_bytes(b"x")
    con = sqlite3.connect(config.DB_PATH)
    con.executescript(store.SCHEMA)
    con.execute("ALTER TABLE documents ADD COLUMN details TEXT DEFAULT '{}'")
    con.execute("ALTER TABLE documents ADD COLUMN sha256 TEXT")
    history = json.dumps({"revisions": [{"user": "aiko", "approved": True}]})
    con.execute(
        "INSERT INTO documents (filename, path, created_at, extracted, issues, status, details)"
        " VALUES ('old.pdf', ?, '2026-01-01', '{}', '[]', 'approved', ?)", (str(original), history))
    con.commit()
    con.close()
    old = client.get("/api/documents/1").json()
    assert old["revision"] == 0 and old["status"] == "approved"
    assert client.delete("/api/documents/1").status_code == 409 and original.exists()
    reopened = client.post("/api/documents/1/reopen", params={"revision": 0}).json()
    assert reopened["revision"] == 1 and len(reopened["details"]["revisions"]) == 2
