"""
Central place for application settings.

Keeping settings in one file means the rest of the code never hard-codes
names, versions or file paths. If something needs to change, change it here.
"""

import os
from pathlib import Path

# Folder that contains this backend (the "backend/" directory).
BASE_DIR = Path(__file__).resolve().parent.parent

APP_NAME = "Autonomous Multi-Agent Disaster Relief & Emergency Dispatch Engine"
APP_VERSION = "0.12.0"
APP_DESCRIPTION = (
    "Academic prototype for a college mini-project. "
    "Uses manually entered reports and read-only public alerts from GDACS and USGS. "
    "It is NOT a real emergency system, does not connect to emergency services "
    "or dispatch systems, and does not predict disasters. A human operator "
    "must review external alerts before promotion. MANUAL mode is the default and requires operator review; approval reserves virtual stock in the simulation ledger without verifying operator identity or dispatching real resources."
)

# SQLite database file (project-relative by default; overridable via RELIEF_DATABASE_PATH).
DATA_DIR = BASE_DIR / "data"
DATABASE_PATH = Path(os.environ.get("RELIEF_DATABASE_PATH", DATA_DIR / "relief.db"))

# Credentials configured from the local UI live only in backend process memory.
# They are deliberately never written to .env, SQLite, or browser storage.
_RUNTIME_LLM_SETTINGS: dict[str, object] | None = None
GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"


def set_runtime_llm_settings(settings: dict[str, object]) -> None:
    """Replace process-local provider settings with a defensive copy."""
    global _RUNTIME_LLM_SETTINGS
    _RUNTIME_LLM_SETTINGS = dict(settings)


def clear_runtime_llm_settings() -> None:
    """Forget process-local credentials and fall back to environment settings."""
    global _RUNTIME_LLM_SETTINGS
    _RUNTIME_LLM_SETTINGS = None



def _read_bool(name: str, default: bool) -> bool:
    """Read a conventional environment boolean without failing app startup."""
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _read_positive_int(name: str, default: int, minimum: int = 30) -> int:
    """Read a positive interval; invalid or too-small values fall back safely."""
    try:
        value = int(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default
    return value if value >= minimum else default


# Background provider refresh is OFF by default so a normal local start makes no
# automatic requests to GDACS/USGS. Opt in with RESQ_ALERT_AUTO_SYNC_ENABLED=true.
ALERT_AUTO_SYNC_ENABLED = _read_bool("RESQ_ALERT_AUTO_SYNC_ENABLED", False)
GDACS_SYNC_INTERVAL_SECONDS = _read_positive_int(
    "RESQ_GDACS_SYNC_INTERVAL_SECONDS", 360
)
USGS_SYNC_INTERVAL_SECONDS = _read_positive_int(
    "RESQ_USGS_SYNC_INTERVAL_SECONDS", 60
)


def auto_dispatch_allowed() -> bool:
    """AUTO simulation skips human review, so it is off unless explicitly enabled.

    Read at call time so the setting can be changed in tests.
    """
    return _read_bool("RESQ_ALLOW_AUTO_DISPATCH", False)


def _read_positive_float(name: str, default: float, minimum: float = 0.1) -> float:
    """Read a positive float; malformed or unsafe values use the default."""
    try:
        value = float(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default
    return value if value >= minimum else default


def get_llm_settings() -> dict[str, object]:
    """Return live LLM settings; local UI credentials override env for this process."""
    environment_settings: dict[str, object] = {
        "enabled": _read_bool("LLM_ENABLED", False),
        "configured": bool(os.environ.get("LLM_API_KEY", "").strip()),
        "provider": os.environ.get("LLM_PROVIDER", "openai-compatible").strip() or "openai-compatible",
        "base_url": os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1").strip(),
        "api_key": os.environ.get("LLM_API_KEY", "").strip(),
        "model": os.environ.get("LLM_MODEL", "gpt-4o-mini").strip(),
        "timeout_seconds": _read_positive_float("LLM_TIMEOUT_SECONDS", 8.0),
    }
    if _RUNTIME_LLM_SETTINGS is None:
        return environment_settings
    return {**environment_settings, **_RUNTIME_LLM_SETTINGS}
