"""
Authentication, Clerk Session Verification & Rate Limiting for FastAPI.

- Preserves fail-closed moderator key verification (`hmac.compare_digest`).
- Verifies signed-in Clerk user session JWTs cryptographically using RS256 + JWKS
  (never trusting unsigned headers or unverified JWT payloads).
- Fetches reporter profile (name & email) only on report submission so moderators
  can identify submitters while public endpoints never expose reporter PII.
- Provides a thread-safe in-memory sliding-window rate limiter.
"""

import base64
from collections import defaultdict, deque
from dataclasses import dataclass
import hmac
import logging
import os
import threading
import time
from typing import Any, Deque, Dict, Optional, Tuple

import httpx
from fastapi import Request
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)

_ADMIN_KEY_PLACEHOLDERS = {
    "",
    "replace-with-random-64-char-hex-string",
    "change-me",
    "your-admin-key-here",
}

_CLERK_KEY_PLACEHOLDERS = {
    "",
    "sk_test_replace_me",
    "sk_live_replace_me",
    "your-clerk-secret-key",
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


@dataclass(frozen=True)
class ClerkUser:
    """Verified identity extracted from a Clerk session JWT (and optional Backend API lookup)."""

    user_id: str
    name: Optional[str] = None
    email: Optional[str] = None
    session_id: Optional[str] = None

    def to_reporter_dict(self) -> Dict[str, Optional[str]]:
        return {
            "user_id": self.user_id,
            "name": self.name,
            "email": self.email,
        }


class SlidingWindowLimiter:
    """Thread-safe in-memory sliding-window rate limiter."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: Dict[Tuple[str, str], Deque[float]] = defaultdict(deque)

    def check(self, key: str, bucket: str, limit: int, window_seconds: float = 60.0) -> None:
        now = time.monotonic()
        with self._lock:
            q = self._buckets[(key, bucket)]
            cutoff = now - window_seconds
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                raise ApiError(
                    429,
                    f"Too many requests for {bucket}. Please wait a moment and try again.",
                )
            q.append(now)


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


# ── Clerk RS256 JWKS Verification & Profile Cache ────────────────────────────

_JWKS_TTL_SECONDS = 3600.0
_JWKS_MIN_REFRESH_INTERVAL = 30.0
_PROFILE_TTL_SECONDS = 300.0

_jwks_lock = threading.Lock()
_jwks_cache: Dict[str, Any] = {"url": "", "keys": [], "fetched_at": 0.0}

_profile_lock = threading.Lock()
_profile_cache: Dict[str, Tuple[Optional[str], Optional[str], float]] = {}


def _derive_issuer_from_publishable_key(pub_key: str) -> Optional[str]:
    """Decode Clerk's publishable key (`pk_test_<base64>`) into its issuer origin."""
    raw = (pub_key or "").strip()
    for prefix in ("pk_test_", "pk_live_"):
        if raw.startswith(prefix):
            b64 = raw[len(prefix):]
            padded = b64 + "=" * (-len(b64) % 4)
            try:
                host = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8").rstrip("$").strip()
            except Exception:
                return None
            if host and "." in host and "/" not in host and " " not in host:
                return f"https://{host}"
    return None


def _get_clerk_issuer() -> Optional[str]:
    explicit = os.environ.get("CLERK_ISSUER", "").strip().rstrip("/")
    if explicit:
        return explicit
    pub_key = (
        os.environ.get("CLERK_PUBLISHABLE_KEY")
        or os.environ.get("VITE_CLERK_PUBLISHABLE_KEY")
        or ""
    ).strip()
    return _derive_issuer_from_publishable_key(pub_key)


def _fetch_jwks(secret_key: str, *, force_refresh: bool = False) -> list[dict]:
    """Fetch and cache Clerk's RS256 JWKS (supports explicit URL, issuer, or Backend API)."""
    explicit_url = os.environ.get("CLERK_JWKS_URL", "").strip()
    issuer = _get_clerk_issuer()
    if explicit_url:
        jwks_url = explicit_url
        headers: Dict[str, str] = {}
    elif issuer:
        jwks_url = f"{issuer}/.well-known/jwks.json"
        headers = {}
    else:
        jwks_url = "https://api.clerk.com/v1/jwks"
        headers = {"Authorization": f"Bearer {secret_key}"}

    now = time.monotonic()
    with _jwks_lock:
        cache_hit = (
            _jwks_cache["url"] == jwks_url
            and _jwks_cache["keys"]
            and (now - _jwks_cache["fetched_at"] < _JWKS_TTL_SECONDS)
        )
        if cache_hit and not force_refresh:
            return list(_jwks_cache["keys"])
        if (
            force_refresh
            and _jwks_cache["url"] == jwks_url
            and _jwks_cache["keys"]
            and (now - _jwks_cache["fetched_at"] < _JWKS_MIN_REFRESH_INTERVAL)
        ):
            return list(_jwks_cache["keys"])

    try:
        resp = httpx.get(jwks_url, headers=headers, timeout=5.0)
        resp.raise_for_status()
        keys = resp.json().get("keys", [])
        if not isinstance(keys, list) or not keys:
            raise ValueError("JWKS response contained no signing keys.")
    except Exception as exc:
        logger.warning("Failed to fetch Clerk JWKS from %s: %s", jwks_url, type(exc).__name__)
        raise ApiError(503, "Could not verify sign-in credentials right now. Please try again.")

    with _jwks_lock:
        _jwks_cache["url"] = jwks_url
        _jwks_cache["keys"] = list(keys)
        _jwks_cache["fetched_at"] = time.monotonic()
    return list(keys)


def _fetch_clerk_user_profile(user_id: str, secret_key: str) -> Tuple[Optional[str], Optional[str]]:
    """Fetch (display_name, primary_email) from Clerk Backend API with short TTL cache."""
    now = time.monotonic()
    with _profile_lock:
        cached = _profile_cache.get(user_id)
        if cached and (now - cached[2] < _PROFILE_TTL_SECONDS):
            return cached[0], cached[1]

    name: Optional[str] = None
    email: Optional[str] = None
    try:
        resp = httpx.get(
            f"https://api.clerk.com/v1/users/{user_id}",
            headers={"Authorization": f"Bearer {secret_key}"},
            timeout=5.0,
        )
        if resp.status_code == 200:
            data = resp.json()
            parts = [str(data.get("first_name") or "").strip(), str(data.get("last_name") or "").strip()]
            full_name = " ".join(p for p in parts if p).strip()
            name = full_name or (str(data.get("username") or "").strip() or None)

            primary_id = data.get("primary_email_address_id")
            emails = data.get("email_addresses") or []
            if isinstance(emails, list):
                for item in emails:
                    if isinstance(item, dict) and item.get("id") == primary_id and item.get("email_address"):
                        email = str(item["email_address"]).strip()
                        break
                if not email:
                    for item in emails:
                        if isinstance(item, dict) and item.get("email_address"):
                            email = str(item["email_address"]).strip()
                            break
        else:
            logger.warning("Clerk user lookup returned HTTP %s for %s", resp.status_code, user_id)
    except Exception as exc:
        logger.warning("Clerk user profile lookup failed for %s: %s", user_id, type(exc).__name__)
        return None, None

    with _profile_lock:
        if len(_profile_cache) > 500:
            _profile_cache.clear()
        _profile_cache[user_id] = (name, email, time.monotonic())
    return name, email


def _extract_bearer_token(request: Request) -> Optional[str]:
    auth_header = request.headers.get("Authorization", "").strip()
    if not auth_header:
        return None
    parts = auth_header.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        return ""
    return parts[1].strip()


def _verify_clerk_jwt(token: str, secret_key: str, *, include_profile: bool = False) -> ClerkUser:
    import jwt
    from jwt.algorithms import RSAAlgorithm

    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError:
        raise ApiError(401, "Invalid sign-in token. Please sign in again.")

    kid = header.get("kid")
    alg = header.get("alg")
    if alg != "RS256" or not kid:
        raise ApiError(401, "Unsupported or malformed sign-in token. Please sign in again.")

    keys = _fetch_jwks(secret_key, force_refresh=False)
    jwk = next((k for k in keys if k.get("kid") == kid), None)
    if jwk is None:
        # Handle key rotation by refreshing JWKS once
        keys = _fetch_jwks(secret_key, force_refresh=True)
        jwk = next((k for k in keys if k.get("kid") == kid), None)
    if jwk is None:
        raise ApiError(401, "Sign-in token could not be verified. Please sign in again.")

    try:
        public_key = RSAAlgorithm.from_jwk(jwk)
    except Exception:
        raise ApiError(503, "Invalid Clerk signing key configuration.")

    issuer = _get_clerk_issuer()
    decode_kwargs: Dict[str, Any] = {
        "algorithms": ["RS256"],
        "leeway": 10,
        "options": {"require": ["exp", "sub"], "verify_aud": False},
    }
    if issuer:
        decode_kwargs["issuer"] = issuer

    try:
        claims = jwt.decode(token, public_key, **decode_kwargs)
    except jwt.ExpiredSignatureError:
        raise ApiError(401, "Your sign-in session expired. Please sign in again.")
    except jwt.PyJWTError:
        raise ApiError(401, "Invalid sign-in token. Please sign in again.")

    user_id = str(claims.get("sub") or "").strip()
    if not user_id:
        raise ApiError(401, "Sign-in token is missing a user identity.")

    allowed_azp = os.environ.get("CLERK_AUTHORIZED_PARTIES", "").strip()
    if allowed_azp:
        allowed_set = {p.strip().rstrip("/") for p in allowed_azp.split(",") if p.strip()}
        azp = str(claims.get("azp") or "").strip().rstrip("/")
        if allowed_set and azp and azp not in allowed_set:
            raise ApiError(401, "Sign-in token was issued for an unauthorized origin.")

    name: Optional[str] = None
    email: Optional[str] = None
    if include_profile:
        name, email = _fetch_clerk_user_profile(user_id, secret_key)

    return ClerkUser(
        user_id=user_id,
        name=name,
        email=email,
        session_id=str(claims.get("sid") or "") or None,
    )


def require_clerk_user(request: Request, *, include_profile: bool = False) -> ClerkUser:
    """
    Require a verified signed-in Clerk user.
    Uses `app.state.auth_verifier` when injected (e.g. unit tests); otherwise verifies
    the RS256 Bearer token against Clerk JWKS (fail-closed with 503 if unconfigured).
    """
    verifier = getattr(request.app.state, "auth_verifier", None)
    if verifier is not None:
        user = verifier(request, required=True, include_profile=include_profile)
        if user is None:
            raise ApiError(401, "Please sign in to continue.")
        return user

    if os.environ.get("SAFEGUARD_ALLOW_INSECURE_AUTH", "").lower() in ("1", "true", "yes"):
        return ClerkUser(user_id="local_dev_user", name="Local Dev User", email=None)

    secret_key = os.environ.get("CLERK_SECRET_KEY", "").strip()
    if secret_key.lower() in _CLERK_KEY_PLACEHOLDERS:
        raise ApiError(
            503,
            "User sign-in verification is disabled until CLERK_SECRET_KEY is configured.",
        )

    token = _extract_bearer_token(request)
    if not token:
        raise ApiError(401, "Please sign in to continue.")

    return _verify_clerk_jwt(token, secret_key, include_profile=include_profile)


def optional_clerk_user(request: Request) -> Optional[ClerkUser]:
    """
    Return the verified ClerkUser when a valid Bearer token is sent, else None.
    Never blocks unauthenticated read-only endpoints.
    """
    verifier = getattr(request.app.state, "auth_verifier", None)
    if verifier is not None:
        try:
            return verifier(request, required=False, include_profile=False)
        except ApiError:
            return None

    token = _extract_bearer_token(request)
    if not token:
        return None

    secret_key = os.environ.get("CLERK_SECRET_KEY", "").strip()
    if secret_key.lower() in _CLERK_KEY_PLACEHOLDERS:
        return None

    try:
        return _verify_clerk_jwt(token, secret_key, include_profile=False)
    except ApiError:
        return None
