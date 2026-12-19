"""Offline request-contract checks using the actual pinned OpenAI SDK."""
import json
from pathlib import Path
import sys
from unittest.mock import Mock

import httpx
import pytest
from openai import OpenAI

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from score import score, HOSTED_MODEL

SOURCES = [{"url": "https://example.com/policy", "status": "ok",
            "text": "Customer data is deleted after 30 days."}]


@pytest.mark.parametrize("configured,explicit,expected", [
    (None, None, "gpt-6-luna"), ("gpt-6-luna", None, "gpt-6-luna"),
    ("gpt-6.1-terra", None, "gpt-6.1-terra"),
    ("gpt-4o-mini", HOSTED_MODEL, "gpt-6-luna"),
])
def test_sdk_serializes_bounded_json_request(monkeypatch, configured, explicit, expected):
    if configured is None:
        monkeypatch.delenv("OPENAI_MODEL", raising=False)
    else:
        monkeypatch.setenv("OPENAI_MODEL", configured)
    seen = []

    def respond(request):
        assert request.url.path == "/v1/chat/completions"
        seen.append(json.loads(request.content))
        return httpx.Response(200, headers={"x-request-id": "offline-request"}, json={
            "id": "offline-review", "object": "chat.completion", "created": 0,
            "model": expected, "choices": [{"index": 0, "finish_reason": "stop",
            "message": {"role": "assistant", "content": '{"findings":[]}'}}]
        })

    with OpenAI(api_key="offline-only", base_url="https://example.invalid/v1",
                max_retries=0, http_client=httpx.Client(
                    transport=httpx.MockTransport(respond))) as client:
        findings, metadata = score(SOURCES, client=client, return_metadata=True, model=explicit)
    assert len(seen) == 1
    body = seen[0]
    assert body["model"] == expected
    assert body["reasoning_effort"] == "none"
    assert body["temperature"] == 0
    assert body["max_completion_tokens"] == 1800
    assert "max_tokens" not in body
    assert body["response_format"] == {"type": "json_object"}
    assert metadata["model"] == expected
    assert metadata["response_id"] == "offline-review"
    assert metadata["request_id"] == "offline-request"
    assert len(findings) == 8
    assert all(f.status == "unknown" for f in findings)


@pytest.mark.parametrize("old", [
    "gpt-4o", "gpt-4o-mini", "gpt-4.1", "gpt-4.1-mini",
    "gpt-4o-mini-2024-07-18", "gpt-6.2-sol", "",
])
def test_unapproved_local_config_never_calls_api(monkeypatch, old):
    monkeypatch.setenv("OPENAI_MODEL", old)
    client = Mock()
    with pytest.raises(ValueError, match="OPENAI_MODEL"):
        score(SOURCES, client=client)
    client.chat.completions.create.assert_not_called()
