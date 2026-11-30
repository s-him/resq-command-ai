"""Read-only aggregate application configuration and provider status."""

from fastapi import APIRouter

from app import alert_service, dispatch_settings_repository
from app.config import APP_VERSION, auto_dispatch_allowed, get_llm_settings

router = APIRouter(prefix="/api/system", tags=["System"] )


@router.get("/status")
def get_system_status() -> dict:
    """Expose operational flags without exposing secrets or provider error details."""
    llm = get_llm_settings()
    dispatch = dispatch_settings_repository.get_dispatch_settings()
    providers = alert_service.list_source_statuses()
    return {
        "llm_enabled": bool(llm["enabled"]),
        "llm_configured": bool(llm["api_key"]),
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
