"""Minimal, provider-agnostic client for OpenAI-compatible JSON chat completions.

No SDK is required. The caller supplies a Pydantic model; every response is
parsed and validated before it can be consumed by an agent.
"""

import json
import re
import threading
from itertools import count
from typing import Any, Callable, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.config import get_llm_settings

T = TypeVar("T", bound=BaseModel)
_KEY_COUNTER = count()
_KEY_COUNTER_LOCK = threading.Lock()


def _select_credentials(settings: dict[str, Any]) -> list[dict[str, Any]]:
    accounts = settings.get("api_keys")
    if isinstance(accounts, list) and accounts:
        valid = [item for item in accounts if isinstance(item, dict) and str(item.get("api_key", "")).strip()]
        if valid:
            with _KEY_COUNTER_LOCK:
                start = next(_KEY_COUNTER) % len(valid)
            return valid[start:] + valid[:start]
    return [{"api_key": settings.get("api_key", ""), "model": settings.get("model", "")}]


class LLMError(RuntimeError):
    """Base error for optional LLM failures."""


class LLMDisabledError(LLMError):
    """Raised when LLM use is disabled by configuration."""


class LLMRequestError(LLMError):
    """Raised when the configured LLM endpoint cannot complete a request."""


class LLMTimeoutError(LLMRequestError):
    """Raised when an LLM request exceeds its configured timeout."""


class LLMInvalidResponse(LLMError):
    """Raised when the endpoint response is not valid JSON for the requested schema."""


class LLMClient:
    """Call an OpenAI-compatible /chat/completions endpoint with JSON-mode output."""

    def __init__(
        self,
        settings_provider: Callable[[], dict[str, Any]] = get_llm_settings,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._settings_provider = settings_provider
        self._transport = transport

    @property
    def enabled(self) -> bool:
        """Return the current runtime setting, rather than a cached import-time value."""
        return bool(self._settings_provider().get("enabled", False))

    @staticmethod
    def _endpoint(base_url: str) -> str:
        base = base_url.strip().rstrip("/")
        if not base:
            raise LLMRequestError("LLM_BASE_URL is empty.")
        if base.endswith("/chat/completions"):
            return base
        return f"{base}/chat/completions"

    def complete_json(
        self,
        *,
        system_prompt: str,
        user_payload: dict[str, Any],
        response_model: type[T],
    ) -> T:
        """Request one JSON object and validate it against response_model.

        The JSON schema is sent in the system prompt and JSON-object response
        mode is requested from compatible providers. Pydantic validation remains
        mandatory because compatible servers do not all enforce the same schema.
        """
        settings = self._settings_provider()
        if not settings.get("enabled", False):
            raise LLMDisabledError("LLM_ENABLED is false; use deterministic rules.")
        model = str(settings.get("model", "")).strip()
        if not model:
            raise LLMRequestError("LLM_MODEL is not configured.")

        timeout_seconds = float(settings.get("timeout_seconds", 8.0))
        if timeout_seconds <= 0:
            raise LLMRequestError("LLM_TIMEOUT_SECONDS must be greater than zero.")

        schema = response_model.model_json_schema()
        strict_prompt = (
            f"{system_prompt.strip()}\n\n"
            "Return exactly one JSON object. Do not include Markdown fences, "
            "comments, or prose outside JSON. The object must satisfy this "
            f"JSON schema:\n{json.dumps(schema, ensure_ascii=False)}"
        )
        response_format: dict[str, Any]
        if str(settings.get("provider", "")).strip().lower() == "gemini":
            # Gemini's OpenAI-compatible API supports JSON Schema structured output.
            response_format = {
                "type": "json_schema",
                "json_schema": {
                    "name": response_model.__name__.lower(),
                    "strict": True,
                    "schema": schema,
                },
            }
        else:
            response_format = {"type": "json_object"}

        payload = {
            "model": model,
            "temperature": 0,
            "response_format": response_format,
            "messages": [
                {"role": "system", "content": strict_prompt},
                {
                    "role": "user",
                    "content": json.dumps(user_payload, ensure_ascii=False, default=str),
                },
            ],
        }
        if str(settings.get("provider", "")).strip().lower() == "gemini":
            payload["reasoning_effort"] = "low"
        url = self._endpoint(str(settings.get("base_url", "")))
        credentials = _select_credentials(settings)
        response = None
        api_key = ""
        try:
            with httpx.Client(
                timeout=timeout_seconds,
                transport=self._transport,
            ) as client:
                last_error = None
                for credential in credentials:
                    api_key = str(credential.get("api_key", "")).strip()
                    request_payload = {**payload, "model": str(credential.get("model") or model)}
                    headers = {"Content-Type": "application/json"}
                    if api_key:
                        headers["Authorization"] = f"Bearer {api_key}"
                    try:
                        response = client.post(url, headers=headers, json=request_payload)
                        response.raise_for_status()
                        break
                    except httpx.HTTPStatusError as exc:
                        last_error = exc
                        # Rotate only for quota/rate-limit or credential-specific
                        # failures. Other request errors are not helped by another key.
                        if exc.response.status_code not in {401, 403, 429, 503} or credential is credentials[-1]:
                            raise
                if response is None and last_error is not None:
                    raise last_error
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(
                f"LLM request timed out after {timeout_seconds:g} seconds."
            ) from exc
        except httpx.HTTPStatusError as exc:
            # Provider responses are useful for diagnosis, but credentials must
            # never be reflected back to the settings page or into an error.
            try:
                error_body = exc.response.json()
                # Gemini's compatibility endpoint can return its error as a
                # one-element JSON array rather than the usual OpenAI object.
                if isinstance(error_body, list) and error_body:
                    error_body = error_body[0]
                provider_error = error_body.get("error", {}) if isinstance(error_body, dict) else {}
                provider_message = provider_error.get("message", "") if isinstance(provider_error, dict) else ""
            except ValueError:
                provider_message = ""
            safe_message = str(provider_message or "No provider error message supplied.")[:400]
            for credential in credentials:
                candidate_key = str(credential.get("api_key", "")).strip()
                if candidate_key:
                    safe_message = safe_message.replace(candidate_key, "[redacted]")
            if api_key:
                safe_message = safe_message.replace(api_key, "[redacted]")
            safe_message = re.sub(r"(?:AIza|AQ\.)[0-9A-Za-z_.-]{20,}", "[redacted]", safe_message)
            raise LLMRequestError(
                f"Gemini returned HTTP {exc.response.status_code}: {safe_message}"
            ) from exc
        except httpx.RequestError as exc:
            raise LLMRequestError(
                f"Connection to the LLM provider failed ({type(exc).__name__})."
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMRequestError(
                f"LLM request failed ({type(exc).__name__})."
            ) from exc

        try:
            body = response.json()
            content = body["choices"][0]["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                raise ValueError("The assistant message content was empty.")
            return response_model.model_validate_json(content)
        except (ValueError, KeyError, IndexError, TypeError, ValidationError) as exc:
            raise LLMInvalidResponse(
                "The LLM response was not valid JSON for the requested schema."
            ) from exc
