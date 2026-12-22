"""
SafeGuard API Package (FastAPI).
Exposes HTTP endpoints for route calculation, safety scoring, community reports,
and real-time SSE updates.
"""

from src.api.app import create_app
from src.api.server import app, run_server

__all__ = ["app", "create_app", "run_server"]
