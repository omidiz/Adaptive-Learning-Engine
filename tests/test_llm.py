"""The real SDK against a local server that answers like the API."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import anthropic
import pytest

from ale.content.generate import Request
from ale.content.llm import Claude, GenerationFailed

REQUEST = Request(system="rules", material="<material/>", instruction="write")


def sse(stop_reason, text='{"questions": []}', model="claude-opus-5-6"):
    message = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": [],
        "stop_reason": None,
        "stop_sequence": None,
        "usage": {"input_tokens": 1000, "output_tokens": 1},
    }
    half = len(text) // 2
    events = [{"type": "message_start", "message": message}]
    if text:
        events.append(
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "text", "text": ""},
            }
        )
        events += [
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": part},
            }
            for part in (text[:half], text[half:])
        ]
        events.append({"type": "content_block_stop", "index": 0})
    events.append(
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop_reason, "stop_sequence": None},
            "usage": {"output_tokens": 500},
        }
    )
    events.append({"type": "message_stop"})
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)


@pytest.fixture
def api():
    class Handler(BaseHTTPRequestHandler):
        status, body = 200, sse("end_turn")

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            self.requests.append((self.path, dict(self.headers), body))
            data = type(self).body.encode()
            self.send_response(self.status)
            is_stream = data.startswith(b"event")
            self.send_header(
                "content-type", "text/event-stream" if is_stream else "application/json"
            )
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    Handler.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Handler.url = f"http://127.0.0.1:{server.server_port}"
    yield Handler
    server.shutdown()
    server.server_close()


@pytest.fixture
def claude(api):
    client = anthropic.Anthropic(api_key="test", base_url=api.url, max_retries=0)
    return Claude("claude-opus-5-6", client)


def test_generate(api, claude):
    reply = claude.generate(REQUEST, pdf=b"%PDF-")
    assert json.loads(reply.text) == {"questions": []}
    assert (reply.input_tokens, reply.output_tokens) == (1000, 500)
    assert reply.cost_usd == pytest.approx(0.004 + 0.01)

    [(path, headers, body)] = api.requests
    assert path.startswith("/v1/messages")
    assert "server-side-fallback" in headers["anthropic-beta"]
    assert (body["model"], body["fallbacks"], body["stream"]) == (
        "claude-opus-5-6",
        "default",
        True,
    )
    document, instruction = body["messages"][0]["content"]
    assert document["source"]["media_type"] == "application/pdf"
    assert instruction["text"] == "write"
    assert body["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert "maxLength" not in json.dumps(body)


def test_text_material_is_sent_as_text(api, claude):
    claude.generate(REQUEST, pdf=None)
    content = api.requests[-1][2]["messages"][0]["content"]
    assert [part["text"] for part in content] == ["<material/>", "write"]


@pytest.mark.parametrize(
    ("stop_reason", "code"),
    [
        ("refusal", "llm_refused"),
        ("max_tokens", "llm_too_long"),
        ("schema_enforcement_failed", "llm_bad_reply"),
        ("something_new", "llm_failed"),
    ],
)
def test_incomplete_replies_are_discarded(api, claude, stop_reason, code):
    api.body = sse(stop_reason)
    with pytest.raises(GenerationFailed) as error:
        claude.generate(REQUEST, None)
    assert error.value.code == code


def test_empty_reply(api, claude):
    api.body = sse("end_turn", text="")
    with pytest.raises(GenerationFailed, match="llm_bad_reply"):
        claude.generate(REQUEST, None)


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "llm_key_rejected"),
        (403, "llm_key_rejected"),
        (404, "llm_unknown_model"),
        (400, "llm_request_rejected"),
        (429, "llm_rate_limited"),
        (529, "llm_unreachable"),
    ],
)
def test_api_errors(api, claude, status, code):
    api.status, api.body = status, json.dumps({"type": "error", "error": {"type": "x"}})
    with pytest.raises(GenerationFailed) as error:
        claude.generate(REQUEST, None)
    assert error.value.code == code


def test_no_connection():
    client = anthropic.Anthropic(api_key="test", base_url="http://127.0.0.1:9", max_retries=0)
    with pytest.raises(GenerationFailed, match="llm_unreachable"):
        Claude("claude-opus-5-6", client).generate(REQUEST, None)


def test_estimate_and_price_of_unknown_model(api, claude):
    api.body = json.dumps({"input_tokens": 100_000})
    estimate = claude.estimate(REQUEST, None, question_count=10)
    assert estimate.input_tokens == 100_000
    assert 0.4 < estimate.low_usd < estimate.high_usd < 1
    unknown = Claude("claude-next", claude._client).estimate(REQUEST, None, 10)
    assert (unknown.low_usd, unknown.high_usd) == (None, None)


def test_oversized_pdf_is_not_sent(api, claude):
    with pytest.raises(GenerationFailed, match="pages_too_large"):
        claude.generate(REQUEST, b"0" * (23 * 1024 * 1024))
    assert api.requests == []


def test_availability(monkeypatch, tmp_path):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert not Claude("claude-opus-5-6").is_available()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    assert not Claude("claude-opus-5-6").is_available()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "key")
    assert Claude("claude-opus-5-6").is_available()
