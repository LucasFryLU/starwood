"""Offline tests for the Cloudflare Worker (web/src/worker.py). No LLM, no Cloudflare.

The `workers` module only exists inside Cloudflare, so these tests put a small
fake in its place, plus a fake Anthropic API, rate limiter and request.
"""
import asyncio
import json
import sys
import types
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "web"


class FakeResponse:
    """Stands in for workers.Response: keeps the status and the JSON body."""

    # Stores what the Worker replied so the test can look at it.
    # Response.json(data, status=...) is the only form worker.py uses.
    def __init__(self, data, status=200):
        self.data, self.status = data, status

    json = staticmethod(lambda data, status=200: FakeResponse(data, status))


class FakeHTTPReply:
    """What the fake fetch() returns, like the reply from api.anthropic.com."""

    # Keeps a status code and a body that will be sent back as JSON text.
    # Only .status and await .text() are used by AnthropicWorkerLLM.
    def __init__(self, status, body):
        self.status, self.body = status, body

    # Returns the body as JSON text, like a real fetch response.
    # It is async because the real one waits on the network.
    async def text(self):
        return json.dumps(self.body)


class FakeRequest:
    """Stands in for the request Cloudflare passes to fetch()."""

    # Builds a request with a URL, method, JSON body and a visitor IP header.
    # body=None makes request.json() fail, like a request with no JSON.
    def __init__(self, body, path="/api/check", method="POST"):
        self.url, self.method, self.body = "https://policy.example.com" + path, method, body
        self.headers = {"CF-Connecting-IP": "1.2.3.4"}

    # Returns the parsed JSON body, or raises like the real request would.
    # It is async because the real one reads the body from the network.
    async def json(self):
        if self.body is None:
            raise ValueError("no JSON body")
        return self.body


class FakeLimiter:
    """Stands in for the RATE_LIMITER binding: allows or refuses every call."""

    # allow=False makes every request look like it is over the limit.
    # The keys asked about are kept so a test can check the IP is used.
    def __init__(self, allow=True):
        self.allow, self.keys = allow, []

    # Records the key and answers like Cloudflare does, with {"success": ...}.
    # It is async because the real limiter is a call into Cloudflare.
    async def limit(self, options):
        self.keys.append(options["key"])
        return {"success": self.allow}


@pytest.fixture
def worker(monkeypatch):
    """Load worker.py with the fake `workers` module; returns (module, sent requests, reply setter)."""
    sent, reply = [], {"value": None}

    # Fake fetch(): records what would be sent to Anthropic and returns the reply set by the test.
    # This is how the test checks the request without calling the real API.
    async def fake_fetch(url, method, headers, body):
        sent.append({"url": url, "headers": headers, "body": json.loads(body)})
        return reply["value"]

    fake = types.ModuleType("workers")
    fake.Response, fake.WorkerEntrypoint, fake.fetch = FakeResponse, object, fake_fetch
    monkeypatch.setitem(sys.modules, "workers", fake)

    sys.path.insert(0, str(WEB))
    import bundle_core  # web/bundle_core.py: the same step wrangler runs before deploy

    bundle_core.main()  # main() from web/bundle_core.py: copies the checker into web/src/
    sys.path.insert(0, str(WEB / "src"))
    for name in ["worker", "kit_files", "bundle_core"]:
        sys.modules.pop(name, None)
    import worker as module  # web/src/worker.py, now using the fake workers module above

    sys.path.remove(str(WEB / "src"))
    sys.path.remove(str(WEB))
    monkeypatch.delenv("POLICY_KIT_DIR", raising=False)
    return module, sent, reply


# Creates the Worker with a fake env (API key, model, rate limiter) and sends it one request.
# Returns the FakeResponse so the test can check the status and JSON body.
def call(module, request, limiter=None):
    entry = module.Default()
    entry.env = types.SimpleNamespace(
        ANTHROPIC_API_KEY="test-key", ANTHROPIC_MODEL="claude-haiku-5-5", RATE_LIMITER=limiter or FakeLimiter()
    )
    return asyncio.run(entry.fetch(request))  # Default.fetch() from web/src/worker.py


# Builds a successful Messages API reply whose text is the given answer as JSON.
# Matches the shape of a structured-output reply from Claude.
def claude_reply(answer: dict) -> FakeHTTPReply:
    return FakeHTTPReply(200, {"stop_reason": "end_turn", "content": [{"type": "text", "text": json.dumps(answer)}]})


# Checks a good question goes to Claude with the key and schema, and comes back validated:
# the replaced clause MAP-3.2 is swapped for ADD-2 and its text is quoted.
def test_check_returns_validated_answer(worker):
    module, sent, reply = worker
    reply["value"] = claude_reply(
        {"verdict": "not_allowed", "cited_clauses": ["MAP-3.2"], "explanation": "No.", "escalate_to": "none"}
    )
    res = call(module, FakeRequest({"question": "Can I record a client call with MeetScribe?"}))

    assert res.status == 200
    assert res.data["verdict"] == "not_allowed"
    assert [c["id"] for c in res.data["citations"]] == ["ADD-2"]
    assert res.data["citations"][0]["text"]
    request = sent[0]
    assert request["url"] == "https://api.anthropic.com/v1/messages"
    assert request["headers"]["x-api-key"] == "test-key"
    assert request["body"]["model"] == "claude-haiku-5-5"
    assert request["body"]["output_config"]["format"]["type"] == "json_schema"
    assert "MeetScribe" in request["body"]["messages"][0]["content"]


# Checks an unclear answer carries the owner's name and contact from owners.csv,
# so the web page can show who the question was sent to.
def test_unclear_answer_is_escalated(worker):
    module, _, reply = worker
    reply["value"] = claude_reply(
        {"verdict": "unclear", "cited_clauses": [], "explanation": "Not settled.", "escalate_to": "legal"}
    )
    res = call(module, FakeRequest({"question": "Can I delete the MeetScribe transcript after 30 days?"}))
    assert res.data["escalated_to"]["topic"] == "legal"
    assert res.data["escalated_to"]["contact"]


# Checks empty, too long and non-JSON questions are refused with 400
# before anything is sent to the LLM.
@pytest.mark.parametrize("body", [{"question": "  "}, {"question": "x" * 501}, None])
def test_bad_questions_are_refused(worker, body):
    module, sent, _ = worker
    res = call(module, FakeRequest(body))
    assert res.status == 400 and "error" in res.data
    assert sent == []


# Checks a visitor over the rate limit gets 429 and no LLM call,
# and that the limiter is keyed by the visitor's IP.
def test_rate_limited(worker):
    module, sent, _ = worker
    limiter = FakeLimiter(allow=False)
    res = call(module, FakeRequest({"question": "Is Yak OK?"}), limiter)
    assert res.status == 429
    assert limiter.keys == ["1.2.3.4"] and sent == []


# Checks an overloaded Anthropic API (529) becomes a friendly 503,
# and a bad API key (401) becomes a 500 that does not leak the details.
@pytest.mark.parametrize("status, expected", [(529, 503), (401, 500)])
def test_llm_errors(worker, status, expected):
    module, _, reply = worker
    reply["value"] = FakeHTTPReply(status, {"error": {"type": "error", "message": "details"}})
    res = call(module, FakeRequest({"question": "Is Yak OK?"}))
    assert res.status == expected
    assert "details" not in res.data["error"]


# Checks GET /api/tools lists every tool from approved_tools.csv, with cleaned-up values
# (e.g. SheetSage's 'Approved'/'internal' become 'approved'/'Internal').
def test_tools_list(worker):
    module, sent, _ = worker
    res = call(module, FakeRequest(None, path="/api/tools", method="GET"))
    assert res.status == 200 and sent == []
    by_name = {t["name"]: t for t in res.data}
    assert len(by_name) == 11
    assert by_name["SheetSage"]["status"] == "approved" and by_name["SheetSage"]["max_data_class"] == "Internal"
    assert by_name["Yakbot"]["aliases"] == ["Yak", "Yak Bot"]


# Checks any other path or method gets a 404 that points to the real API.
def test_unknown_path(worker):
    module, _, _ = worker
    assert call(module, FakeRequest({}, path="/api/other")).status == 404
    assert call(module, FakeRequest(None, method="GET")).status == 404
    assert call(module, FakeRequest({}, path="/api/tools", method="POST")).status == 404
