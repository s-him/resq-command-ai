"""Read-only aggregate status plus local, process-memory Gemini configuration."""

import re

import httpx
from pydantic import BaseModel, ConfigDict, Field
from fastapi import APIRouter, HTTPException, Request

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
        "contents": [{"role": "user", "parts": [{"text": "Reply with OK."}]}],
        "generationConfig": {
            "temperature": 0,
            "maxOutputTokens": 8,
            # Keep this tiny health probe out of Gemini 3.x default medium
            # reasoning; no structured-output schema is needed to verify access.
            "thinkingConfig": {"thinkingLevel": "LOW"},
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
        provider_message = re.sub(r"(?:AIza|AQ\.)[0-9A-Za-z_.-]{20,}", "[redacted]", provider_message)
        raise LLMRequestError(
            f"Gemini returned HTTP {exc.response.status_code}: "
            f"{provider_message or 'No provider error message supplied.'}"
        ) from exc
    except httpx.RequestError as exc:
        raise LLMRequestError(
            f"Gemini connection failed ({type(exc).__name__}). Check network access and try again."
        ) from exc

    # HTTP 200 from generateContent plus a candidate is sufficient to prove
    # the API key and model are usable. Do not parse generated prose/JSON: model
    # output formatting must never decide whether a credential is accepted.
    try:
        body = response.json()
        candidates = body.get("candidates")
    except (ValueError, AttributeError, TypeError) as exc:
        raise LLMError("Gemini returned an unreadable connection response.") from exc
    if not isinstance(candidates, list) or not candidates:
        prompt_feedback = body.get("promptFeedback", {})
        block_reason = prompt_feedback.get("blockReason") if isinstance(prompt_feedback, dict) else None
        if block_reason:
            raise LLMRequestError(f"Gemini blocked the connection-check prompt ({block_reason}).")
        raise LLMError("Gemini accepted the request but returned no response candidate.")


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
        "llm_accounts": [
            {"id": str(account.get("id", f"account-{index + 1}")),
             "label": str(account.get("label", f"Gemini account {index + 1}")),
             "model": str(account.get("model", llm["model"])),
             "source": str(account.get("source", "environment"))}
            for index, account in enumerate(llm.get("api_keys", []))
            if isinstance(account, dict)
        ],
        "llm_account_count": len(llm.get("api_keys", [])) or (1 if llm.get("configured") and llm.get("provider") == "gemini" else 0),
        "llm_credential_source": llm.get("credential_source", "runtime" if llm.get("provider") == "gemini" and llm.get("configured") else "environment"),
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


_LOCAL_CLIENT_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


def _require_local_client(request: Request) -> None:
    """Restrict unauthenticated runtime key configuration to local clients only."""
    host = request.client.host if request.client else None
    if host and host not in _LOCAL_CLIENT_HOSTS:
        raise HTTPException(
            status_code=403,
            detail="Gemini runtime configuration is restricted to local development clients.",
        )


@router.post("/llm/gemini")
def configure_gemini_llm(payload: GeminiConfigurationRequest, request: Request) -> dict:
    """Verify and configure Gemini for this backend process without persisting its key."""
    _require_local_client(request)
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
            "api_keys": [],
            "model": model,
            "credential_source": "runtime",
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
def clear_gemini_llm(request: Request) -> dict:
    """Clear a UI-configured Gemini key from memory; environment settings may still apply."""
    _require_local_client(request)
    clear_runtime_llm_settings()
    settings = get_llm_settings()
    return {
        "configured": bool(settings.get("configured", settings["api_key"])),
        "enabled": bool(settings["enabled"]),
        "provider": settings.get("provider", "openai-compatible"),
        "model": settings["model"] or None,
        "message": "The in-memory Gemini configuration was cleared. Environment settings, if present, remain active.",
    }
