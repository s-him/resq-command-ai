"""Read-only aggregate status plus local, process-memory Gemini configuration."""

import json
import re

import httpx
from pydantic import BaseModel, ConfigDict, Field
from fastapi import APIRouter, HTTPException

from app import alert_service, dispatch_settings_repository
from app.config import (
    APP_VERSION,
    GEMINI_OPENAI_BASE_URL,
    auto_dispatch_allowed,
    clear_runtime_llm_settings,
    get_llm_settings,
    set_runtime_llm_settings,
)
from app.llm.client import LLMError, LLMRequestError, LLMTimeoutError

router = APIRouter(prefix="/api/system", tags=["System"])


class GeminiConfigurationRequest(BaseModel):
    """Secret-bearing request accepted only by the local configuration endpoint."""

    model_config = ConfigDict(extra="forbid")
    api_key: str = Field(min_length=16, max_length=512)
    model: str = Field(default="gemini-3.8-flash", min_length=3, max_length=100)


def _verify_gemini_connection(api_key: str, model: str) -> None:
    """Verify the key/model through Gemini's native API with a tiny request.

    The OpenAI-compatible endpoint is used for normal agent completions, but
    using its JSON-schema + reasoning compatibility layer for a connection
    check added unnecessary failure modes. A native generateContent request
    gives a direct, low-token credential/model check and clearer provider errors.
    """
    if not re.fullmatch(r"[A-Za-z0-9._-]+", model):
        raise LLMRequestError("Model name contains unsupported characters.")

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    request_body = {
        "contents": [{"role": "user", "parts": [{"text": 'Return exactly {"connected":true}.'}]}],
        "generationConfig": {
            "temperature": 0,
            "maxOutputTokens": 16,
            # Keep this tiny health probe out of Gemini 3.x default medium
            # reasoning; provider guidance recommends LOW for short JSON tasks.
            "thinkingConfig": {"thinkingLevel": "LOW"},
            "responseMimeType": "application/json",
            "responseSchema": {
                "type": "OBJECT",
                "properties": {"connected": {"type": "BOOLEAN"}},
                "required": ["connected"],
            },
        },
    }
    try:
        with httpx.Client(timeout=httpx.Timeout(60.0, connect=12.0)) as client:
            response = client.post(
                url,
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json=request_body,
            )
            response.raise_for_status()
    except httpx.TimeoutException as exc:
        raise LLMTimeoutError("Gemini native connection check timed out after 60 seconds.") from exc
    except httpx.HTTPStatusError as exc:
        try:
            provider_message = str(exc.response.json().get("error", {}).get("message", ""))
        except (ValueError, AttributeError):
            provider_message = ""
        provider_message = provider_message[:350].replace(api_key, "[redacted]")
        provider_message = re.sub(r"AIza[0-9A-Za-z_-]{20,}", "[redacted]", provider_message)
        raise LLMRequestError(
            f"Gemini returned HTTP {exc.response.status_code}: "
            f"{provider_message or 'No provider error message supplied.'}"
        ) from exc
    except httpx.RequestError as exc:
        raise LLMRequestError(
            f"Gemini connection failed ({type(exc).__name__}). Check network access and try again."
        ) from exc

    try:
        body = response.json()
        text = body["candidates"][0]["content"]["parts"][0]["text"]
        result = json.loads(text)
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise LLMError("Gemini responded, but the connection-check response was invalid.") from exc
    if not isinstance(result, dict) or result.get("connected") is not True:
        raise LLMError("Gemini returned an unsuccessful connection response.")


@router.get("/status")
def get_system_status() -> dict:
    """Expose operational flags without exposing secrets or provider error details."""
    llm = get_llm_settings()
    dispatch = dispatch_settings_repository.get_dispatch_settings()
    providers = alert_service.list_source_statuses()
    return {
        "llm_enabled": bool(llm["enabled"]),
        "llm_configured": bool(llm.get("configured", llm["api_key"])),
        "llm_provider": llm.get("provider", "openai-compatible"),
        "llm_model": llm["model"] or None,
        "feed_providers": [
            {
                "source": item["source"],
                "status": item.get("status", "unknown"),
                "automatic_sync_enabled": bool(item.get("automatic_sync_enabled", False)),
            }
            for item in providers
        ],
        "auto_dispatch_allowed": bool(auto_dispatch_allowed()),
        "dispatch_mode": dispatch["mode"].upper(),
        "dispatch_paused": bool(dispatch["paused"]),
        "app_version": APP_VERSION,
    }


@router.post("/llm/gemini")
def configure_gemini_llm(payload: GeminiConfigurationRequest) -> dict:
    """Verify and configure Gemini for this backend process without persisting its key."""
    api_key = payload.api_key.strip()
    model = payload.model.strip()
    if not api_key or not model or any(character in api_key for character in "\r\n"):
        raise HTTPException(status_code=422, detail="Enter a valid Gemini API key and model name.")
    try:
        _verify_gemini_connection(api_key, model)
    except LLMTimeoutError as exc:
        raise HTTPException(
            status_code=504,
            detail=(
                "Gemini connection check timed out after 60 seconds. The key/model request reached "
                "Gemini but no complete response arrived; this can indicate provider-side latency or "
                "Free-tier capacity. Try again later or use a less-loaded supported model."
            ),
        ) from exc
    except LLMError as exc:
        # LLMClient sanitizes provider messages and redacts credentials. Return
        # that safe detail so invalid keys/models and unsupported parameters
        # are distinguishable from timeouts.
        raise HTTPException(status_code=502, detail=str(exc)[:500]) from exc

    set_runtime_llm_settings(
        {
            "enabled": True,
            "configured": True,
            "provider": "gemini",
            "base_url": GEMINI_OPENAI_BASE_URL,
            "api_key": api_key,
            "model": model,
            # Gemini generation can be slower than the default 8-second timeout.
            "timeout_seconds": 30.0,
        }
    )
    return {
        "configured": True,
        "enabled": True,
        "provider": "gemini",
        "model": model,
        "storage": "backend-memory-until-restart",
        "message": "Gemini connection verified. The key is active in backend memory until the backend restarts.",
    }


@router.delete("/llm/gemini")
def clear_gemini_llm() -> dict:
    """Clear a UI-configured Gemini key from memory; environment settings may still apply."""
    clear_runtime_llm_settings()
    settings = get_llm_settings()
    return {
        "configured": bool(settings.get("configured", settings["api_key"])),
        "enabled": bool(settings["enabled"]),
        "provider": settings.get("provider", "openai-compatible"),
        "model": settings["model"] or None,
        "message": "The in-memory Gemini configuration was cleared. Environment settings, if present, remain active.",
    }
