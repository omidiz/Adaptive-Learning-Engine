import uuid


def upload(client, rows, deck="Test", domain="language"):
    if isinstance(rows, int):
        rows = "\n".join(f"q{i},a{i}" for i in range(rows))
    data = rows if isinstance(rows, bytes) else rows.encode()
    return client.post(
        "/api/import", files={"file": ("f.csv", data)}, data={"deck_name": deck, "domain": domain}
    )


def next_item(client, **params):
    return client.get("/api/review/next", params=params).json()


def answer(client, item_id, grade=3, event_id=None, *, probe=False):
    body = {
        "client_event_id": str(event_id or uuid.uuid4()),
        "grade": grade,
        "duration_ms": 4000,
    }
    return client.post(f"/api/review/{item_id}{'/probe' if probe else ''}", json=body)
