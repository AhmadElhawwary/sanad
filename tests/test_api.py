import pytest
from fastapi.testclient import TestClient

from sanad.api import create_app


@pytest.fixture
def client(service):
    service.load_folder(__import__("tests.conftest", fromlist=["CORPUS"]).CORPUS)
    return TestClient(create_app(service))


def test_health_and_page(client):
    assert client.get("/healthz").json() == {"ok": True}
    page = client.get("/")
    assert page.status_code == 200 and "Sanad" in page.text
    assert client.get("/static/app.js").status_code == 200


def test_ask_returns_answer_citations_and_passages(client):
    r = client.post("/api/ask", json={"question": "كم مرة يمكن تجديد الاستعارة؟"})
    body = r.json()
    assert r.status_code == 200 and body["answerable"]
    assert "مرتين" in body["answer"]
    assert body["citations"][0]["doc_title"].startswith("لائحة الاستعارة")
    assert len(body["passages"]) == 5 and r.headers["x-request-id"]


def test_validation_errors_have_one_shape(client):
    r = client.post("/api/ask", json={"question": ""})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_request"
    r = client.post("/api/ask", json={"question": "   "})
    assert r.status_code == 422 and r.json()["error"]["code"] == "empty_question"


def test_upload_ask_and_delete(client):
    files = {"file": ("pets.md", "# Pets\n\nOur office cat, Simsim, sleeps sixteen hours a day.".encode(), "text/markdown")}
    r = client.post("/api/documents", files=files)
    assert r.status_code == 201 and r.json()["created"]
    doc_id = r.json()["document"]["id"]
    again = client.post("/api/documents", files=files)
    assert again.status_code == 200 and not again.json()["created"]

    answer = client.post("/api/ask", json={"question": "How long does Simsim sleep?"}).json()
    assert answer["answerable"] and answer["citations"][0]["doc_id"] == doc_id

    assert client.delete(f"/api/documents/{doc_id}").status_code == 204
    assert client.delete(f"/api/documents/{doc_id}").status_code == 404
    gone = client.post("/api/ask", json={"question": "How long does Simsim sleep?"}).json()
    assert all(c["doc_id"] != doc_id for c in gone["citations"])


def test_bad_uploads_are_refused(client, monkeypatch):
    r = client.post("/api/documents", files={"file": ("x.exe", b"MZ", "application/octet-stream")})
    assert r.status_code == 415 and r.json()["error"]["code"] == "unsupported_file"
    r = client.post("/api/documents", files={"file": ("broken.pdf", b"%PDF-1.4 nonsense", "application/pdf")})
    assert r.status_code == 422 and r.json()["error"]["code"] == "unreadable_file"
    monkeypatch.setattr("sanad.api.MAX_UPLOAD_BYTES", 10)
    r = client.post("/api/documents", files={"file": ("big.txt", b"x" * 11, "text/plain")})
    assert r.status_code == 413


def test_document_text_and_info(client):
    docs = client.get("/api/documents").json()["documents"]
    assert len(docs) == 9
    d = client.get(f"/api/documents/{docs[0]['id']}").json()
    assert d["text"] and client.get("/api/documents/99999").status_code == 404
    info = client.get("/api/info").json()
    assert info["mode"] == "practice" and info["documents"] == 9
