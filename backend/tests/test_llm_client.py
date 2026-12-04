"""Mocked tests for strict JSON LLM requests and offline fallback behavior."""

import json

import httpx
import pytest
from pydantic import BaseModel, ConfigDict, Field

from app.llm import (
    LLMClient,
    LLMDisabledError,
    LLMInvalidResponse,
    LLMTimeoutError,
)


class ExampleReply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str = Field(min_length=3)


def settings(enabled=True):
    return {
        "enabled": enabled,
        "base_url": "https://llm.example.test/v1",
        "api_key": "test-key",
        "model": "test-model",
        "timeout_seconds": 1.5,
    }


def completion(content):
    return httpx.Response(
        200,
        json={"choices": [{"message": {"content": content}}]},
    )


def test_client_requests_json_mode_and_validates_pydantic_schema():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["headers"] = request.headers
        seen["body"] = json.loads(request.content)
        return completion('{"summary":"validated response"}')

    client = LLMClient(
        settings_provider=lambda: settings(),
        transport=httpx.MockTransport(handler),
    )
    result = client.complete_json(
        system_prompt="Return a short summary.",
        user_payload={"incident_id": 42},
        response_model=ExampleReply,
    )

    assert result.summary == "validated response"
    assert seen["url"] == "https://llm.example.test/v1/chat/completions"
    assert seen["headers"]["authorization"] == "Bearer test-key"
    assert seen["body"]["model"] == "test-model"
    assert seen["body"]["response_format"] == {"type": "json_object"}
    assert "JSON schema" in seen["body"]["messages"][0]["content"]
    assert json.loads(seen["body"]["messages"][1]["content"]) == {"incident_id": 42}


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        '{"summary":"ok","unexpected":"extra field"}',
        '{"summary":""}',
    ],
)
def test_client_rejects_invalid_json_or_schema(content):
    client = LLMClient(
        settings_provider=lambda: settings(),
        transport=httpx.MockTransport(lambda request: completion(content)),
    )
    with pytest.raises(LLMInvalidResponse):
        client.complete_json(
            system_prompt="Return JSON only.",
            user_payload={},
            response_model=ExampleReply,
        )


def test_client_converts_timeout_to_clear_timeout_error():
    def handler(request):
        raise httpx.ReadTimeout("timed out")

    client = LLMClient(
        settings_provider=lambda: settings(),
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(LLMTimeoutError):
        client.complete_json(
            system_prompt="Return JSON only.",
            user_payload={},
            response_model=ExampleReply,
        )


def test_disabled_client_never_calls_provider():
    def handler(request):
        raise AssertionError("Provider must not be called while LLM is disabled.")

    client = LLMClient(
        settings_provider=lambda: settings(enabled=False),
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(LLMDisabledError):
        client.complete_json(
            system_prompt="Return JSON only.",
            user_payload={},
            response_model=ExampleReply,
        )


def test_gemini_provider_uses_openai_compat_endpoint_bearer_and_json_schema():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["authorization"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return completion('{"summary":"Gemini structured response"}')

    gemini_settings = {
        "enabled": True,
        "provider": "gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "api_key": "AIza-mocked-gemini-key",
        "model": "gemini-3.8-flash",
        "timeout_seconds": 1.5,
    }
    client = LLMClient(
        settings_provider=lambda: gemini_settings,
        transport=httpx.MockTransport(handler),
    )

    result = client.complete_json(
        system_prompt="Return a short summary.",
        user_payload={"incident_id": 42},
        response_model=ExampleReply,
    )

    assert result.summary == "Gemini structured response"
    assert seen["url"] == "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    assert seen["authorization"] == "Bearer AIza-mocked-gemini-key"
    assert seen["body"]["model"] == "gemini-3.8-flash"
    response_format = seen["body"]["response_format"]
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["strict"] is True
    assert response_format["json_schema"]["schema"] == ExampleReply.model_json_schema()
    assert seen["body"]["reasoning_effort"] == "low"


def test_gemini_provider_error_is_reported_without_leaking_api_key():
    from app.llm import LLMRequestError

    secret = "AIza-this-is-a-test-secret-key-123456789"
    def handler(request):
        return httpx.Response(
            403,
            json=[{"error": {"message": f"API key {secret} is not authorized."}}],
        )

    gemini_settings = {
        "enabled": True,
        "provider": "gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "api_key": secret,
        "model": "gemini-3.8-flash",
        "timeout_seconds": 1.5,
    }
    client = LLMClient(
        settings_provider=lambda: gemini_settings,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(LLMRequestError) as raised:
        client.complete_json(
            system_prompt="Return JSON only.",
            user_payload={},
            response_model=ExampleReply,
        )
    assert "HTTP 403" in str(raised.value)
    assert "not authorized" in str(raised.value)
    assert secret not in str(raised.value)


def test_gemini_account_pool_rotates_after_quota_failure(monkeypatch):
    from itertools import count
    import app.llm.client as llm_client_module

    monkeypatch.setattr(llm_client_module, "_KEY_COUNTER", count())
    seen = []

    def handler(request):
        seen.append(request.headers.get("authorization"))
        if len(seen) == 1:
            return httpx.Response(429, json={"error": {"message": "quota exceeded"}})
        return completion('{"summary":"fallback account worked"}')

    pool_settings = {
        "enabled": True,
        "provider": "gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "api_keys": [
            {"id": "a", "label": "Account A", "api_key": "AIza-account-a-key-123456", "model": "gemini-3.8-flash"},
            {"id": "b", "label": "Account B", "api_key": "AIza-account-b-key-123456", "model": "gemini-3.8-flash"},
        ],
        "model": "gemini-3.8-flash",
        "timeout_seconds": 1.5,
    }
    client = LLMClient(settings_provider=lambda: pool_settings, transport=httpx.MockTransport(handler))
    result = client.complete_json(system_prompt="Return JSON only.", user_payload={}, response_model=ExampleReply)

    assert result.summary == "fallback account worked"
    assert seen == ["Bearer AIza-account-a-key-123456", "Bearer AIza-account-b-key-123456"]


def test_gemini_provider_error_redacts_aq_token_and_pool_credentials():
    from app.llm import LLMRequestError

    aq_secret = "AQ.test_token_redaction_check_0123456789abcdef"
    pool_secret = "AIza-pool-secondary-secret-key-987654321"

    def handler(request):
        return httpx.Response(
            403,
            json={"error": {"message": f"Invalid credentials: {aq_secret} / {pool_secret}"}},
        )

    pool_settings = {
        "enabled": True,
        "provider": "gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "api_keys": [
            {"id": "a", "label": "Account A", "api_key": aq_secret, "model": "gemini-3.8-flash"},
            {"id": "b", "label": "Account B", "api_key": pool_secret, "model": "gemini-3.8-flash"},
        ],
        "model": "gemini-3.8-flash",
        "timeout_seconds": 1.5,
    }
    client = LLMClient(settings_provider=lambda: pool_settings, transport=httpx.MockTransport(handler))
    with pytest.raises(LLMRequestError) as raised:
        client.complete_json(system_prompt="Return JSON only.", user_payload={}, response_model=ExampleReply)

    assert aq_secret not in str(raised.value)
    assert pool_secret not in str(raised.value)
    assert "[redacted]" in str(raised.value)
