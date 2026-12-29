"""
Honest Trusted-Contact Alert Delivery Service.

Never claims SMS, email, police, or emergency services were contacted unless an
actual verified external provider confirmed delivery. Supports an optional
webhook (`SAFEGUARD_ALERT_WEBHOOK_URL`) and records truthful delivery status.
"""

import json
import logging
import os
from typing import Any, Callable, Dict, Optional
import urllib.error
import urllib.request

from src.utils.http_ssl import get_ssl_context

logger = logging.getLogger(__name__)

WebhookSender = Callable[[str, Dict[str, Any]], bool]


def get_emergency_number() -> str:
    """Regional emergency call number displayed as a `tel:` link (never auto-dialed)."""
    return os.environ.get("SAFEGUARD_EMERGENCY_NUMBER", "112").strip() or "112"


class JourneyAlertService:
    """Delivers privacy-scoped safety alerts via optional webhook with honest status tracking."""

    def __init__(self, webhook_sender: Optional[WebhookSender] = None):
        self._webhook_sender = webhook_sender

    def _send_webhook(self, url: str, payload: Dict[str, Any]) -> bool:
        if self._webhook_sender is not None:
            return bool(self._webhook_sender(url, payload))
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "Safora-Guardian/1.0"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=4.0, context=get_ssl_context()) as resp:
                return 200 <= resp.status < 300
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            logger.warning("Alert webhook delivery failed: %s", type(exc).__name__)
            return False

    def deliver_alert(
        self,
        *,
        journey_id: str,
        alert_type: str,
        severity: str,
        message: str,
        has_contacts: bool,
        is_simulated: bool = False,
        latest_location: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Attempt alert delivery and return truthful delivery status:
        - `simulated_not_sent`: explicit hackathon demo simulation
        - `no_contacts_configured`: no trusted contact attached
        - `webhook_delivered`: external webhook confirmed HTTP 2xx
        - `delivery_failed`: external webhook failed or errored
        - `in_app_only`: recorded on shared link; no external SMS/push provider configured
        """
        if is_simulated:
            return "simulated_not_sent"
        if not has_contacts:
            return "no_contacts_configured"

        webhook_url = os.environ.get("SAFEGUARD_ALERT_WEBHOOK_URL", "").strip()
        if not webhook_url:
            return "in_app_only"

        # Never log precise coordinates; send only inside explicit outbound alert payload
        payload = {
            "journey_id": journey_id,
            "alert_type": alert_type,
            "severity": severity,
            "message": message,
            "has_location": bool(latest_location),
            "location": (
                {
                    "latitude": latest_location["latitude"],
                    "longitude": latest_location["longitude"],
                    "accuracy": latest_location.get("accuracy"),
                    "recorded_at": latest_location.get("recorded_at"),
                }
                if latest_location
                else None
            ),
        }
        ok = self._send_webhook(webhook_url, payload)
        return "webhook_delivered" if ok else "delivery_failed"
