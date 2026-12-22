"""
Authentication & Admin Authorization Dependencies for FastAPI.

Preserves fail-closed admin key verification using constant-time comparison
(`hmac.compare_digest`), with explicit local-dev opt-in (`SAFEGUARD_ALLOW_INSECURE_ADMIN=1`).
"""

import hmac
import os
from fastapi import Request
from fastapi.responses import JSONResponse

_ADMIN_KEY_PLACEHOLDERS = {
    "",
    "replace-with-random-64-char-hex-string",
    "change-me",
    "your-admin-key-here",
}


class ApiError(Exception):
    """Structured API error rendered as `{"status": "error", "message": ...}`."""

    def __init__(self, status_code: int, message: str, errors=None):
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.errors = errors

    def to_response(self) -> JSONResponse:
        payload = {"status": "error", "code": self.status_code, "message": self.message}
        if self.errors:
            payload["errors"] = self.errors
        return JSONResponse(status_code=self.status_code, content=payload)


def is_admin_authorized(request: Request) -> bool:
    """
    Validate `X-Admin-Key` against `SAFEGUARD_ADMIN_KEY`.
    Raises `ApiError(503)` when no key is configured (unless insecure dev flag is set)
    and `ApiError(401)` on mismatch.
    """
    if os.environ.get("SAFEGUARD_ALLOW_INSECURE_ADMIN", "").lower() in ("1", "true", "yes"):
        return True

    expected_key = os.environ.get("SAFEGUARD_ADMIN_KEY", "").strip()
    if expected_key.lower() in _ADMIN_KEY_PLACEHOLDERS:
        raise ApiError(
            503,
            "Moderator review endpoint is disabled until SAFEGUARD_ADMIN_KEY is configured.",
        )

    provided_key = request.headers.get("X-Admin-Key", "")
    if not hmac.compare_digest(provided_key.encode("utf-8"), expected_key.encode("utf-8")):
        raise ApiError(401, "Invalid or missing X-Admin-Key header.")
    return True
