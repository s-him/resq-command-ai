"""Vercel FastAPI entry point for the combined frontend/API deployment."""

import sys
from pathlib import Path

backend_dir = Path(__file__).resolve().parent / "backend"
sys.path.insert(0, str(backend_dir))

from app.main import app  # noqa: E402
