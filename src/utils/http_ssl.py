"""Shared SSL context helper for stdlib urllib requests."""

from functools import lru_cache
import ssl
from typing import Optional


@lru_cache(maxsize=1)
def get_ssl_context() -> Optional[ssl.SSLContext]:
    """Return an SSLContext backed by certifi's CA bundle when available."""
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return None
