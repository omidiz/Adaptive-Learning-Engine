from pathlib import Path

import pytest

from ale.api import app as app_module

NEURON = (Path(__file__).parent / "fixtures" / "neuron.pdf").read_bytes()


def add(client, data=NEURON, filename="neuron.pdf", deck="Bio"):
    return client.post(
        "/api/documents",
        files={"file": (filename, data)},
        data={"deck_name": deck, "domain": "science"},
    )


def test_add_list_and_delete(client):
    document = add(client).json()
    assert document["pages"] == 3 and document["pages_without_text"] == 0
    assert (document["kind"], document["deck_name"]) == ("pdf", "Bio")
    assert add(client).json() == document, "the same file is stored once"
    assert client.get("/api/documents").json() == [document]
    assert client.delete(f"/api/documents/{document['id']}").status_code == 204
    assert client.get("/api/documents").json() == []
    assert client.get(f"/api/documents/{document['id']}").status_code == 404


def test_pages(client):
    pdf = add(client).json()["id"]
    text = add(client, "<script>alert(1)</script> متن".encode(), "notes.md").json()["id"]
    page = client.get(f"/api/documents/{pdf}/pages/2")
    assert page.headers["content-type"] == "image/jpeg" and page.content[:2] == b"\xff\xd8"
    page = client.get(f"/api/documents/{text}/pages/1")
    assert page.headers["content-type"] == "text/plain; charset=utf-8"
    assert page.headers["x-content-type-options"] == "nosniff"
    for number in (0, 4):
        assert client.get(f"/api/documents/{pdf}/pages/{number}").status_code == 404


def test_rejected_file_creates_no_deck(client, monkeypatch):
    assert add(client, b"%PDF-1.4 junk").json()["detail"]["code"] == "damaged"
    monkeypatch.setattr(app_module, "MAX_DOCUMENT_BYTES", 100)
    assert add(client).status_code == 413
    assert client.get("/api/decks").json() == []


@pytest.mark.parametrize("deck", ["", "  "])
def test_deck_name_is_required(client, deck):
    assert add(client, deck=deck).status_code == 422
