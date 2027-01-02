"""
Real-World Trusted-Contact Alert Delivery Service.

Supports two verified outbound channels using Python stdlib (zero paid SDKs):
1. SMTP email (`SAFEGUARD_SMTP_HOST`, `SAFEGUARD_SMTP_PORT`, `SAFEGUARD_SMTP_USER`,
   `SAFEGUARD_SMTP_PASSWORD`, `SAFEGUARD_SMTP_FROM`) to trusted contacts with email addresses.
2. HTTP webhook (`SAFEGUARD_ALERT_WEBHOOK_URL`) for SMS/WhatsApp/Slack/push automation bridges.

Never claims SMS, email, police, or emergency services were contacted unless an
actual verified channel returned success. Never logs emails, phone numbers, or
precise GPS coordinates.
"""

from email.message import EmailMessage
import json
import logging
import os
import re
import smtplib
import ssl
from typing import Any, Callable, Dict, List, Optional
import urllib.error
import urllib.request

logger = logging.getLogger(__name__)

WebhookSender = Callable[[str, Dict[str, Any]], bool]
EmailSender = Callable[[List[str], str, str], bool]

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def get_emergency_number() -> str:
    """Regional emergency call number displayed as a `tel:` link (never auto-dialed)."""
    return os.environ.get("SAFEGUARD_EMERGENCY_NUMBER", "112").strip() or "112"


def _extract_email_recipients(contacts: Optional[List[Dict[str, Any]]]) -> List[str]:
    if not contacts:
        return []
    out: List[str] = []
    for c in contacts:
        raw = str(c.get("contact_details") or "").strip()
        if raw and _EMAIL_RE.match(raw) and raw not in out:
            out.append(raw)
    return out


class JourneyAlertService:
    """Delivers privacy-scoped real-world safety alerts via SMTP email and/or webhook."""

    def __init__(
        self,
        webhook_sender: Optional[WebhookSender] = None,
        email_sender: Optional[EmailSender] = None,
    ):
        self._webhook_sender = webhook_sender
        self._email_sender = email_sender

    def _smtp_configured(self) -> bool:
        if self._email_sender is not None:
            return True
        host = os.environ.get("SAFEGUARD_SMTP_HOST", "").strip()
        sender = (os.environ.get("SAFEGUARD_SMTP_FROM") or os.environ.get("SAFEGUARD_SMTP_USER") or "").strip()
        return bool(host and sender)

    def _send_email(self, recipients: List[str], subject: str, body: str) -> bool:
        if self._email_sender is not None:
            return bool(self._email_sender(recipients, subject, body))

        host = os.environ.get("SAFEGUARD_SMTP_HOST", "").strip()
        port_str = os.environ.get("SAFEGUARD_SMTP_PORT", "587").strip()
        port = int(port_str) if port_str.isdigit() else 587
        user = os.environ.get("SAFEGUARD_SMTP_USER", "").strip()
        password = os.environ.get("SAFEGUARD_SMTP_PASSWORD", "")
        from_addr = (os.environ.get("SAFEGUARD_SMTP_FROM") or user).strip()
        use_ssl = os.environ.get("SAFEGUARD_SMTP_SSL", "").lower() in ("1", "true", "yes") or port == 465

        if not host or not from_addr or not recipients:
            return False

        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = from_addr
        msg["To"] = ", ".join(recipients)
        msg.set_content(body)

        try:
            ctx = ssl.create_default_context()
            if use_ssl:
                with smtplib.SMTP_SSL(host, port, timeout=8.0, context=ctx) as server:
                    if user and password:
                        server.login(user, password)
                    server.send_message(msg)
            else:
                with smtplib.SMTP(host, port, timeout=8.0) as server:
                    server.ehlo()
                    server.starttls(context=ctx)
                    server.ehlo()
                    if user and password:
                        server.login(user, password)
                    server.send_message(msg)
            return True
        except Exception as exc:
            logger.warning("Alert email delivery failed: %s", type(exc).__name__)
            return False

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
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                return 200 <= resp.status < 300
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            logger.warning("Alert webhook delivery failed: %s", type(exc).__name__)
            return False

    @staticmethod
    def _build_email_content(
        *,
        alert_type: str,
        severity: str,
        message: str,
        traveler_label: Optional[str],
        latest_location: Optional[Dict[str, Any]],
    ) -> tuple[str, str]:
        label = alert_type.replace("_", " ").title()
        who = traveler_label.strip() if traveler_label and traveler_label.strip() else "A Safora traveler"
        subject = f"[Safora Safety Alert · {severity.upper()}] {label}"
        lines = [
            f"{who} triggered a Safe Journey Guardian alert ({label}).",
            "",
            message,
        ]
        if latest_location:
            lat = latest_location["latitude"]
            lon = latest_location["longitude"]
            recorded_at = latest_location.get("recorded_at") or "unknown time"
            acc = latest_location.get("accuracy")
            acc_text = f" (±{int(round(acc))} m)" if isinstance(acc, (int, float)) else ""
            lines.extend([
                "",
                f"Last known location: https://maps.google.com/?q={lat},{lon}{acc_text}",
                f"Recorded at: {recorded_at}",
            ])
        lines.extend([
            "",
            f"If you believe there is immediate danger, call emergency services ({get_emergency_number()}) directly.",
            "Note: Safora does not automatically contact police or emergency services.",
        ])
        return subject, "\n".join(lines)

    def deliver_alert(
        self,
        *,
        journey_id: str,
        alert_type: str,
        severity: str,
        message: str,
        has_contacts: bool,
        contacts: Optional[List[Dict[str, Any]]] = None,
        traveler_label: Optional[str] = None,
        is_simulated: bool = False,
        latest_location: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Attempt real alert delivery via configured channels and return truthful status:
        - `no_contacts_configured`: no trusted contact attached
        - `email_and_webhook_delivered`: both SMTP email and webhook succeeded
        - `email_delivered`: SMTP email sent to trusted contact email(s)
        - `webhook_delivered`: external webhook confirmed HTTP 2xx
        - `delivery_failed`: configured channel(s) attempted delivery and all failed
        - `in_app_only`: recorded on shared link; no SMTP/webhook provider configured
        """
        if not has_contacts:
            return "no_contacts_configured"

        email_recipients = _extract_email_recipients(contacts)
        smtp_ready = self._smtp_configured() and bool(email_recipients)
        webhook_url = os.environ.get("SAFEGUARD_ALERT_WEBHOOK_URL", "").strip()

        if not smtp_ready and not webhook_url:
            return "in_app_only"

        email_ok = False
        webhook_ok = False

        if smtp_ready:
            subject, body = self._build_email_content(
                alert_type=alert_type,
                severity=severity,
                message=message,
                traveler_label=traveler_label,
                latest_location=latest_location,
            )
            email_ok = self._send_email(email_recipients, subject, body)

        if webhook_url:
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
            webhook_ok = self._send_webhook(webhook_url, payload)

        if email_ok and webhook_ok:
            return "email_and_webhook_delivered"
        if email_ok:
            return "email_delivered"
        if webhook_ok:
            return "webhook_delivered"
        return "delivery_failed"
