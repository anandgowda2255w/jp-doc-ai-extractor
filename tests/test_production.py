"""Sign-in, approval rules and limits that a real installation depends on."""
import base64
import io
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import api, auth, config, llm, ocr, rag

PDF = Path(__file__).resolve().parent.parent / "samples" / "pdf" / "doc_001.pdf"


@pytest.fixture
def client(monkeypatch):
    def no_embed(texts):
        raise llm.LLMError("embeddings off in tests")
    monkeypatch.setattr(rag.llm, "embed", no_embed)
    return TestClient(api.app)


@pytest.fixture
def users(monkeypatch):
    auth._verified.clear()
    auth._failures.clear()
    monkeypatch.setattr(config, "ALLOW_ANONYMOUS", False)
    monkeypatch.setattr(config, "APP_USERS", "aiko:" + auth.hash_password("a long password"))


def basic(name, password):
    return {"Authorization": "Basic " + base64.b64encode(f"{name}:{password}".encode()).decode()}


def upload(client, content=None, name="a.pdf", **kwargs):
    return client.post(
        "/api/documents?mode=rules", files={"file": (name, content or PDF.read_bytes())}, **kwargs
    )


def approve(client, doc, **extra):
    fields = {**doc["fields"], **extra.pop("fields", {})}
    return client.put(
        f"/api/documents/{doc['id']}", json={"fields": fields, "approve": True, **extra}
    )


def test_refuses_to_start_without_users(monkeypatch):
    monkeypatch.setattr(config, "ALLOW_ANONYMOUS", False)
    monkeypatch.setattr(config, "APP_USERS", "")
    with pytest.raises(RuntimeError, match="No users"):
        auth.check_config()
    with pytest.raises(RuntimeError, match="malformed"):
        auth.load_users("aiko:plaintext")


def test_everything_except_health_needs_sign_in(client, users):
    assert client.get("/api/health").json() == {"status": "ok"}
    for path in ("/api/documents", "/api/documents/1", "/docs", "/openapi.json", "/"):
        assert client.get(path).status_code == 401
    assert client.get("/api/documents", headers=basic("aiko", "wrong")).status_code == 401
    assert client.get("/api/documents", headers=basic("ghost", "x")).status_code == 401
    assert client.get("/api/documents", headers={"Authorization": "Basic %%%"}).status_code == 401
    good = basic("aiko", "a long password")
    assert client.get("/api/documents", headers=good).status_code == 200
    assert client.get("/api/health", headers=good).json()["user"] == "aiko"


def test_guessing_is_slowed_down(client, users):
    for _ in range(auth.MAX_FAILURES):
        assert client.get("/api/documents", headers=basic("aiko", "guess")).status_code == 401
    assert client.get("/api/documents", headers=basic("aiko", "guess")).status_code == 429


def test_other_sites_cannot_post(client, users):
    headers = {**basic("aiko", "a long password"), "Sec-Fetch-Site": "cross-site"}
    assert upload(client, headers=headers).status_code == 403


def test_history_names_the_reviewer_and_hides_the_server_path(client, users):
    headers = basic("aiko", "a long password")
    doc = upload(client, headers=headers).json()
    assert "path" not in doc and doc["details"]["uploaded_by"] == "aiko"
    client.headers.update(headers)
    done = approve(client, doc).json()
    assert done["status"] == "approved"
    assert done["details"]["revisions"][-1]["user"] == "aiko"


def test_approved_documents_are_locked_until_reopened(client):
    doc = upload(client).json()
    url = f"/api/documents/{doc['id']}"
    assert approve(client, doc).status_code == 200
    assert client.put(url, json={"fields": doc["fields"]}).status_code == 409
    assert client.delete(url).status_code == 409

    again = client.post(url + "/reopen").json()
    assert again["status"] == "review"
    assert [bool(r.get("reopened")) for r in again["details"]["revisions"]] == [False, True]
    assert client.get(url + "/export").status_code == 409
    assert client.delete(url).status_code == 200


def test_a_total_without_evidence_needs_an_explicit_yes(client):
    doc = upload(client).json()
    bare = dict(fields={"subtotal": None, "tax": None, "total": 99_999_999}, items=[])
    refused = approve(client, doc, **bare)
    assert refused.status_code == 422 and refused.json()["detail"]["needs_confirmation"]
    accepted = approve(client, doc, **bare, confirm=True).json()
    assert accepted["status"] == "approved"
    assert len(accepted["details"]["revisions"][-1]["accepted"]) == 2


def test_the_same_invoice_twice_is_flagged(client):
    first, second = upload(client).json(), upload(client).json()
    assert not any(i["level"] == "confirm" for i in first["issues"])
    assert any(f"#{first['id']}" in i["message"] for i in second["issues"])
    assert approve(client, second).status_code == 422
    assert approve(client, second, confirm=True).status_code == 200


def test_oversized_pages_and_hidden_pages(client):
    with pymupdf.open() as big:
        big.new_page(width=14_000, height=14_000).insert_text((72, 72), "invoice " * 10)
        content = big.tobytes()
    image = Image.open(io.BytesIO(ocr.render_preview(content, "big.pdf")))
    assert image.width * image.height <= ocr.MAX_PIXELS * 1.05

    pages = [Image.new("L", (50, 50), 255) for _ in range(2)]
    buf = io.BytesIO()
    pages[0].save(buf, "TIFF", save_all=True, append_images=pages[1:])
    assert upload(client, buf.getvalue(), "two.tiff").status_code == 422


def test_busy_server_says_so(client, monkeypatch):
    class Busy:
        def acquire(self, timeout):
            return False
    monkeypatch.setattr(api, "_jobs", Busy())
    assert upload(client).status_code == 503
