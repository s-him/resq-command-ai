"""Read-only aggregate status plus local, process-memory Gemini configuration."""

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
from app.llm.client import LLMClient, LLMError, LLMTimeoutError

router = APIRouter(prefix="/api/system", tags=["System"])


class GeminiConfigurationRequest(BaseModel):
    """Secret-bearing request accepted only by the local configuration endpoint."""

    model_config = ConfigDict(extra="forbid")
    api_key: str = Field(min_length=16, max_length=512)
    model: str = Field(default="gemini-3.8-flash", min_length=3, max_length=100)


class _ConnectionReply(BaseModel):
    connected: bool


def _verify_gemini_connection(api_key: str, model: str) -> None:
    """Send one small structured-output request; never include the key in errors."""
    settings = {
        "enabled": True,
        "configured": True,
        "provider": "gemini",
        "base_url": GEMINI_OPENAI_BASE_URL,
        "api_key": api_key,
        "model": model,
        # First-time Gemini model startup can exceed the normal interactive timeout.
        "timeout_seconds": 45.0,
    }
    result = LLMClient(settings_provider=lambda: settings).complete_json(
        system_prompt=(
            "This is a connection check. Return only the required JSON object "
            "with connected set to true. Do not include any other content."
        ),
        user_payload={"check": "Gemini connection test", "expected": {"connected": True}},
        response_model=_ConnectionReply,
    )
    if not result.connected:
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
            detail="Gemini did not respond before the timeout. Check the model and try again.",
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
