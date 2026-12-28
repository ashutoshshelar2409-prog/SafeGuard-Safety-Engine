"""
Safe Journey Guardian Orchestration Service.

Coordinates journey creation, hashed capability/sharing tokens, expiry checks,
GPS updates, route deviation detection, hybrid AI contextual risk scoring,
check-in intervals with grace-period escalation, SOS alerts, controlled demo
simulation, and retention cleanup. Never logs precise coordinates.
"""

from datetime import datetime, timedelta, timezone
import hmac
import logging
import threading
from typing import Any, Callable, Dict, List, Optional
from uuid import uuid4

from src.models.journey import (
    CheckInRequest,
    CheckInStatus,
    CreateJourneyRequest,
    JourneyStatus,
    LocationUpdateRequest,
    SOSRequest,
    SimulateEventRequest,
    generate_secure_token,
    hash_token,
)
from src.processing.dataset_updater import compute_freshness_summary
from src.services.event_bus import EventBus
from src.services.journey_alert_service import JourneyAlertService, get_emergency_number
from src.services.journey_deviation_service import analyze_journey_position
from src.services.journey_risk_service import LLMCaller, assess_journey_risk
from src.storage.sqlite_journey_store import SqliteJourneyStore

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


class JourneyAuthError(PermissionError):
    """Raised when a journey owner token or sharing token is invalid/missing."""


class JourneyNotFoundError(LookupError):
    """Raised when a journey does not exist."""


class JourneyExpiredError(ValueError):
    """Raised when attempting to update a completed, cancelled, or expired journey."""


class JourneyService:
    """High-level orchestration service for Safe Journey Guardian."""

    def __init__(
        self,
        store: Optional[SqliteJourneyStore] = None,
        alert_service: Optional[JourneyAlertService] = None,
        event_bus: Optional[EventBus] = None,
        verified_reports_provider: Optional[Callable[[], List[Dict[str, Any]]]] = None,
        data_dir: str = "data/raw",
        llm_caller: Optional[LLMCaller] = None,
    ):
        self._checkin_lock = threading.RLock()
        self.store = store or SqliteJourneyStore()
        self.alert_service = alert_service or JourneyAlertService()
        self.event_bus = event_bus
        self._verified_reports_provider = verified_reports_provider
        self.data_dir = data_dir
        self._llm_caller = llm_caller

    def _current_verified_reports(self) -> List[Dict[str, Any]]:
        if self._verified_reports_provider is None:
            return []
        try:
            return self._verified_reports_provider() or []
        except Exception:
            return []

    def _freshness(self) -> Dict[str, Any]:
        try:
            return compute_freshness_summary(self.data_dir)
        except Exception:
            return {"overall_status": "unknown"}

    def _publish_privacy_safe_event(self, journey_id: str, event_type: str, status: str) -> None:
        if self.event_bus is not None:
            # Never broadcast precise coordinates over the global SSE bus
            self.event_bus.publish(
                "journey_updated",
                {"journey_id": journey_id, "event": event_type, "status": status},
            )

    def _enforce_expiry(self, journey: Dict[str, Any], now: Optional[datetime] = None) -> Dict[str, Any]:
        ref = now or _utc_now()
        exp = _parse_iso(journey.get("expires_at"))
        if journey["status"] == JourneyStatus.ACTIVE.value and exp and ref >= exp:
            self.store.revoke_all_contacts(journey["id"])
            updated = self.store.update_journey_status(journey["id"], JourneyStatus.EXPIRED, completed_at=ref.isoformat())
            self.store.prune_completed_locations(journey["id"])
            return updated or journey
        return journey

    def _require_owner(self, journey_id: str, raw_owner_token: str) -> Dict[str, Any]:
        journey = self.store.get_journey(journey_id)
        if not journey:
            raise JourneyNotFoundError(f"Journey '{journey_id}' not found.")
        if not raw_owner_token:
            raise JourneyAuthError("Missing X-Journey-Token header.")
        candidate_hash = hash_token(raw_owner_token)
        if not hmac.compare_digest(candidate_hash.encode("utf-8"), journey["owner_token_hash"].encode("utf-8")):
            raise JourneyAuthError("Invalid X-Journey-Token header.")
        return self._enforce_expiry(journey)

    def _require_active(self, journey: Dict[str, Any]) -> None:
        if journey["status"] != JourneyStatus.ACTIVE.value:
            raise JourneyExpiredError(f"Journey is no longer active (status: {journey['status']}).")

    def _evaluate_overdue_checkin(self, journey: Dict[str, Any], now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
        # Serialize evaluations from polling, GPS updates and the background monitor.
        with self._checkin_lock:
            return self._evaluate_overdue_checkin_locked(journey, now)

    def evaluate_active_checkins(self, now: Optional[datetime] = None) -> None:
        """Evaluate due check-ins even when the walker has closed the page."""
        ref = now or _utc_now()
        for journey_id in self.store.list_active_journey_ids():
            try:
                with self._checkin_lock:
                    journey = self.store.get_journey(journey_id)
                    if journey:
                        journey = self._enforce_expiry(journey, ref)
                        self._evaluate_overdue_checkin_locked(journey, ref)
            except Exception:
                logger.exception("Could not evaluate journey check-in %s", journey_id)

    def _evaluate_overdue_checkin_locked(self, journey: Dict[str, Any], now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
        if journey["status"] != JourneyStatus.ACTIVE.value:
            return self.store.get_latest_checkin(journey["id"])
        ref = now or _utc_now()
        checkin = self.store.get_latest_checkin(journey["id"])
        if not checkin or checkin["status"] != CheckInStatus.PENDING.value:
            return checkin

        grace_dt = _parse_iso(checkin.get("grace_until"))
        if grace_dt and ref >= grace_dt:
            updated = self.store.update_checkin(checkin["id"], status=CheckInStatus.MISSED)
            contacts = [c for c in self.store.list_contacts(journey["id"], include_details=False) if c["is_active"]]
            latest_loc = self.store.get_latest_location(journey["id"])
            msg = (
                "A scheduled check-in remained unanswered after the grace period. "
                "This is not proof of an emergency; consider checking in with the traveler."
            )
            delivery = self.alert_service.deliver_alert(
                journey_id=journey["id"],
                alert_type="missed_checkin",
                severity="moderate",
                message=msg,
                has_contacts=bool(contacts),
                is_simulated=journey["is_simulated"],
                latest_location=latest_loc,
            )
            self.store.add_alert(
                journey_id=journey["id"],
                alert_type="missed_checkin",
                severity="moderate",
                message=msg,
                delivery_status=delivery,
                is_simulated=journey["is_simulated"],
            )
            self._publish_privacy_safe_event(journey["id"], "missed_checkin", journey["status"])
            return updated
        return checkin

    @staticmethod
    def _sanitize_journey(journey: Dict[str, Any]) -> Dict[str, Any]:
        return {k: v for k, v in journey.items() if k != "owner_token_hash"}

    def start_journey(self, req: CreateJourneyRequest, now: Optional[datetime] = None) -> Dict[str, Any]:
        if not req.consent_given:
            raise ValueError("Explicit location-tracking consent is required to start Safe Journey Guardian.")

        ref = now or _utc_now()
        duration_min = float(req.estimated_duration_minutes or req.selected_route.duration_minutes)
        eta_dt = ref + timedelta(minutes=duration_min)
        expires_dt = ref + timedelta(minutes=max(duration_min * 2.0, 60.0))

        journey_id = f"jrn_{uuid4().hex[:12]}"
        owner_token = generate_secure_token()
        route_dict = req.selected_route.model_dump()

        journey = self.store.create_journey(
            journey_id=journey_id,
            owner_token_hash=hash_token(owner_token),
            origin=req.origin.model_dump(),
            destination=req.destination.model_dump(),
            selected_route=route_dict,
            base_safety_score=req.selected_route.safety_score,
            expected_arrival_at=eta_dt.isoformat(),
            expires_at=expires_dt.isoformat(),
            checkin_interval_minutes=req.checkin_interval_minutes,
            grace_period_seconds=req.grace_period_seconds,
            deviation_threshold_m=req.deviation_threshold_m,
            night_mode=req.night_mode,
            is_simulated=req.is_simulated,
            user_id=req.user_id,
            started_at=ref.isoformat(),
        )

        # Schedule first check-in
        due_dt = ref + timedelta(minutes=req.checkin_interval_minutes)
        grace_dt = due_dt + timedelta(seconds=req.grace_period_seconds)
        checkin = self.store.create_checkin(
            journey_id=journey_id,
            due_at=due_dt.isoformat(),
            grace_until=grace_dt.isoformat(),
        )

        # Create hashed sharing token for optional trusted contact
        raw_sharing_token = None
        share_path = None
        contact_record = None
        if req.trusted_contact is not None:
            raw_sharing_token = generate_secure_token()
            contact_record = self.store.add_contact(
                journey_id=journey_id,
                contact_name=req.trusted_contact.contact_name,
                contact_details=req.trusted_contact.contact_details,
                sharing_token_hash=hash_token(raw_sharing_token),
                token_expiry=expires_dt.isoformat(),
            )
            share_path = f"/shared/journey/{raw_sharing_token}"

        # Initial baseline risk assessment
        risk = assess_journey_risk(
            journey=journey,
            latest_location=None,
            deviation=None,
            verified_reports=self._current_verified_reports(),
            latest_checkin=checkin,
            freshness_summary=self._freshness(),
            llm_caller=self._llm_caller,
            now=ref,
        )
        saved_risk = self.store.record_risk_assessment(
            journey_id=journey_id,
            risk_score=risk["risk_score"],
            risk_level=risk["risk_level"],
            contributing_factors=risk["contributing_factors"],
            explanation=risk["explanation"],
            recommendation=risk["recommendation"],
            provider=risk["provider"],
            data_freshness=risk["data_freshness"],
            assessed_at=risk["assessed_at"],
        )

        logger.info("Journey %s started (simulated=%s, has_contact=%s)", journey_id, req.is_simulated, bool(contact_record))
        self._publish_privacy_safe_event(journey_id, "started", journey["status"])

        return {
            "journey": self._sanitize_journey(journey),
            "owner_token": owner_token,
            "sharing_token": raw_sharing_token,
            "share_path": share_path,
            "contacts": self.store.list_contacts(journey_id),
            "latest_checkin": checkin,
            "latest_risk": saved_risk,
            "emergency_number": get_emergency_number(),
        }

    def get_journey_state(self, journey_id: str, owner_token: str, now: Optional[datetime] = None) -> Dict[str, Any]:
        journey = self._require_owner(journey_id, owner_token)
        checkin = self._evaluate_overdue_checkin(journey, now=now)
        locations = self.store.list_locations(journey_id, limit=120)
        latest_loc = locations[-1] if locations else None
        deviation = None
        if latest_loc:
            deviation = analyze_journey_position(
                route_coords=journey["selected_route"]["coordinates"],
                destination=journey["destination"],
                latest_location=latest_loc,
                recent_locations=locations,
                expected_arrival_at=journey["expected_arrival_at"],
                deviation_threshold_m=journey["deviation_threshold_m"],
                now=now,
            )
        return {
            "journey": self._sanitize_journey(journey),
            "contacts": self.store.list_contacts(journey_id),
            "locations": locations,
            "latest_location": latest_loc,
            "deviation": deviation,
            "latest_checkin": checkin,
            "latest_risk": self.store.get_latest_risk(journey_id),
            "alerts": self.store.list_alerts(journey_id),
            "emergency_number": get_emergency_number(),
        }

    def record_location(
        self,
        journey_id: str,
        owner_token: str,
        req: LocationUpdateRequest,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        ref = now or _utc_now()
        journey = self._require_owner(journey_id, owner_token)
        self._require_active(journey)

        saved_loc = self.store.record_location(
            journey_id=journey_id,
            latitude=req.latitude,
            longitude=req.longitude,
            accuracy=req.accuracy,
            is_simulated=req.is_simulated or journey["is_simulated"],
            recorded_at=ref.isoformat(),
        )
        locations = self.store.list_locations(journey_id, limit=60)
        deviation = analyze_journey_position(
            route_coords=journey["selected_route"]["coordinates"],
            destination=journey["destination"],
            latest_location=saved_loc,
            recent_locations=locations,
            expected_arrival_at=journey["expected_arrival_at"],
            deviation_threshold_m=journey["deviation_threshold_m"],
            now=ref,
        )

        # Record calm deviation alert (deduplicated within 3 minutes)
        if deviation["is_deviated"]:
            recent_alerts = self.store.list_alerts(journey_id, limit=5)
            already_alerted = any(
                a["alert_type"] == "route_deviation"
                and (ref - (_parse_iso(a["created_at"]) or ref)).total_seconds() < 180
                for a in recent_alerts
            )
            if not already_alerted:
                contacts = [c for c in self.store.list_contacts(journey_id, include_details=False) if c["is_active"]]
                delivery = self.alert_service.deliver_alert(
                    journey_id=journey_id,
                    alert_type="route_deviation",
                    severity="moderate",
                    message=deviation["prompt_message"] or "Route deviation detected.",
                    has_contacts=bool(contacts),
                    is_simulated=saved_loc["is_simulated"],
                    latest_location=saved_loc,
                )
                self.store.add_alert(
                    journey_id=journey_id,
                    alert_type="route_deviation",
                    severity="moderate",
                    message=deviation["prompt_message"] or "Route deviation detected.",
                    delivery_status=delivery,
                    is_simulated=saved_loc["is_simulated"],
                    created_at=ref.isoformat(),
                )

        checkin = self._evaluate_overdue_checkin(journey, now=ref)
        risk = assess_journey_risk(
            journey=journey,
            latest_location=saved_loc,
            deviation=deviation,
            verified_reports=self._current_verified_reports(),
            latest_checkin=checkin,
            freshness_summary=self._freshness(),
            llm_caller=self._llm_caller,
            now=ref,
        )
        saved_risk = self.store.record_risk_assessment(
            journey_id=journey_id,
            risk_score=risk["risk_score"],
            risk_level=risk["risk_level"],
            contributing_factors=risk["contributing_factors"],
            explanation=risk["explanation"],
            recommendation=risk["recommendation"],
            provider=risk["provider"],
            data_freshness=risk["data_freshness"],
            assessed_at=risk["assessed_at"],
        )
        self._publish_privacy_safe_event(journey_id, "location_updated", journey["status"])

        return {
            "location": saved_loc,
            "deviation": deviation,
            "risk": saved_risk,
            "latest_checkin": checkin,
            "alerts": self.store.list_alerts(journey_id),
        }

    def get_risk(self, journey_id: str, owner_token: str, now: Optional[datetime] = None) -> Dict[str, Any]:
        ref = now or _utc_now()
        journey = self._require_owner(journey_id, owner_token)
        locations = self.store.list_locations(journey_id, limit=60)
        latest_loc = locations[-1] if locations else None
        deviation = (
            analyze_journey_position(
                route_coords=journey["selected_route"]["coordinates"],
                destination=journey["destination"],
                latest_location=latest_loc,
                recent_locations=locations,
                expected_arrival_at=journey["expected_arrival_at"],
                deviation_threshold_m=journey["deviation_threshold_m"],
                now=ref,
            )
            if latest_loc
            else None
        )
        checkin = self._evaluate_overdue_checkin(journey, now=ref)
        risk = assess_journey_risk(
            journey=journey,
            latest_location=latest_loc,
            deviation=deviation,
            verified_reports=self._current_verified_reports(),
            latest_checkin=checkin,
            freshness_summary=self._freshness(),
            llm_caller=self._llm_caller,
            now=ref,
        )
        return self.store.record_risk_assessment(
            journey_id=journey_id,
            risk_score=risk["risk_score"],
            risk_level=risk["risk_level"],
            contributing_factors=risk["contributing_factors"],
            explanation=risk["explanation"],
            recommendation=risk["recommendation"],
            provider=risk["provider"],
            data_freshness=risk["data_freshness"],
            assessed_at=risk["assessed_at"],
        )

    def submit_checkin(
        self,
        journey_id: str,
        owner_token: str,
        req: CheckInRequest,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        ref = now or _utc_now()
        journey = self._require_owner(journey_id, owner_token)
        self._require_active(journey)

        current = self.store.get_latest_checkin(journey_id)
        status_map = {
            "safe": CheckInStatus.SAFE,
            "need_assistance": CheckInStatus.NEED_ASSISTANCE,
            "sos": CheckInStatus.SOS,
        }
        chosen_status = status_map[req.response]
        if current:
            responded = self.store.update_checkin(
                current["id"],
                status=chosen_status,
                responded_at=ref.isoformat(),
                note=req.note,
            )
        else:
            responded = self.store.create_checkin(
                journey_id=journey_id,
                due_at=ref.isoformat(),
                grace_until=ref.isoformat(),
                status=chosen_status,
            )

        alert = None
        if chosen_status in (CheckInStatus.NEED_ASSISTANCE, CheckInStatus.SOS):
            contacts = [c for c in self.store.list_contacts(journey_id, include_details=False) if c["is_active"]]
            latest_loc = self.store.get_latest_location(journey_id)
            a_type = "sos" if chosen_status == CheckInStatus.SOS else "assistance_requested"
            sev = "critical" if chosen_status == CheckInStatus.SOS else "high"
            msg = (
                "Emergency SOS triggered from check-in."
                if chosen_status == CheckInStatus.SOS
                else "Traveler requested assistance during check-in."
            )
            delivery = self.alert_service.deliver_alert(
                journey_id=journey_id,
                alert_type=a_type,
                severity=sev,
                message=msg,
                has_contacts=bool(contacts),
                is_simulated=journey["is_simulated"],
                latest_location=latest_loc,
            )
            alert = self.store.add_alert(
                journey_id=journey_id,
                alert_type=a_type,
                severity=sev,
                message=msg,
                delivery_status=delivery,
                is_simulated=journey["is_simulated"],
                created_at=ref.isoformat(),
            )

        # Schedule the next check-in
        next_due = ref + timedelta(minutes=journey["checkin_interval_minutes"])
        next_grace = next_due + timedelta(seconds=journey["grace_period_seconds"])
        next_checkin = self.store.create_checkin(
            journey_id=journey_id,
            due_at=next_due.isoformat(),
            grace_until=next_grace.isoformat(),
        )
        self._publish_privacy_safe_event(journey_id, f"checkin_{req.response}", journey["status"])
        return {"responded_checkin": responded, "next_checkin": next_checkin, "alert": alert}

    def trigger_sos(
        self,
        journey_id: str,
        owner_token: str,
        req: SOSRequest,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        if not req.confirmed:
            raise ValueError("Explicit confirmation is required to trigger SOS.")
        ref = now or _utc_now()
        journey = self._require_owner(journey_id, owner_token)
        self._require_active(journey)

        latest_loc = self.store.get_latest_location(journey_id)
        if req.latitude is not None and req.longitude is not None:
            latest_loc = self.store.record_location(
                journey_id=journey_id,
                latitude=req.latitude,
                longitude=req.longitude,
                accuracy=req.accuracy,
                is_simulated=req.is_simulated or journey["is_simulated"],
                recorded_at=ref.isoformat(),
            )

        contacts = [c for c in self.store.list_contacts(journey_id, include_details=False) if c["is_active"]]
        sim = req.is_simulated or journey["is_simulated"]
        msg = req.note.strip() if req.note and req.note.strip() else "Traveler activated Emergency SOS."
        delivery = self.alert_service.deliver_alert(
            journey_id=journey_id,
            alert_type="sos",
            severity="critical",
            message=msg,
            has_contacts=bool(contacts),
            is_simulated=sim,
            latest_location=latest_loc,
        )
        alert = self.store.add_alert(
            journey_id=journey_id,
            alert_type="sos",
            severity="critical",
            message=msg,
            delivery_status=delivery,
            is_simulated=sim,
            created_at=ref.isoformat(),
        )
        logger.warning("SOS alert recorded for journey %s (delivery=%s, simulated=%s)", journey_id, delivery, sim)
        self._publish_privacy_safe_event(journey_id, "sos", journey["status"])
        return {
            "alert": alert,
            "delivery_status": delivery,
            "emergency_number": get_emergency_number(),
            "emergency_services_contacted": False,
        }

    def complete_journey(self, journey_id: str, owner_token: str, reason: str = "arrived") -> Dict[str, Any]:
        ref = _utc_now()
        journey = self._require_owner(journey_id, owner_token)
        contacts = [c for c in self.store.list_contacts(journey_id, include_details=False) if c["is_active"]]
        delivery = self.alert_service.deliver_alert(
            journey_id=journey_id,
            alert_type="journey_completed",
            severity="info",
            message=f"Journey completed ({reason}). Location sharing has ended.",
            has_contacts=bool(contacts),
            is_simulated=journey["is_simulated"],
            latest_location=None,
        )
        self.store.add_alert(
            journey_id=journey_id,
            alert_type="journey_completed",
            severity="info",
            message=f"Journey completed ({reason}). Sharing link revoked.",
            delivery_status=delivery,
            is_simulated=journey["is_simulated"],
            created_at=ref.isoformat(),
        )
        updated = self.store.update_journey_status(journey_id, JourneyStatus.COMPLETED, completed_at=ref.isoformat())
        self.store.revoke_all_contacts(journey_id)
        self.store.prune_completed_locations(journey_id)
        self.store.cleanup_expired_records(now=ref)
        self._publish_privacy_safe_event(journey_id, "completed", JourneyStatus.COMPLETED.value)
        return {"journey": self._sanitize_journey(updated), "sharing_revoked": True, "delivery_status": delivery}

    def cancel_journey(self, journey_id: str, owner_token: str) -> Dict[str, Any]:
        ref = _utc_now()
        journey = self._require_owner(journey_id, owner_token)
        updated = self.store.update_journey_status(journey_id, JourneyStatus.CANCELLED, completed_at=ref.isoformat())
        self.store.revoke_all_contacts(journey_id)
        self.store.prune_completed_locations(journey_id)
        self._publish_privacy_safe_event(journey_id, "cancelled", JourneyStatus.CANCELLED.value)
        return {"journey": self._sanitize_journey(updated), "sharing_revoked": True}

    def revoke_contact(self, journey_id: str, owner_token: str, contact_id: str) -> Dict[str, Any]:
        self._require_owner(journey_id, owner_token)
        revoked = self.store.revoke_contact(journey_id, contact_id)
        if not revoked:
            raise JourneyNotFoundError("Trusted contact not found for this journey.")
        return {"revoked": True, "contacts": self.store.list_contacts(journey_id)}

    def simulate_event(
        self,
        journey_id: str,
        owner_token: str,
        req: SimulateEventRequest,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Controlled hackathon demo helper. Always tags records as `is_simulated=True`."""
        ref = now or _utc_now()
        journey = self._require_owner(journey_id, owner_token)
        self._require_active(journey)
        coords = journey["selected_route"]["coordinates"]
        mid = coords[len(coords) // 2]

        if req.scenario == "on_route":
            return self.record_location(
                journey_id,
                owner_token,
                LocationUpdateRequest(
                    latitude=float(mid["latitude"]),
                    longitude=float(mid["longitude"]),
                    accuracy=12.0,
                    is_simulated=True,
                ),
                now=ref,
            )

        if req.scenario == "deviation":
            import math
            mid_idx = len(coords) // 2
            p_prev = coords[max(0, mid_idx - 1)]
            p_next = coords[min(len(coords) - 1, mid_idx + 1)]
            dlat = float(p_next["latitude"]) - float(p_prev["latitude"])
            dlon = float(p_next["longitude"]) - float(p_prev["longitude"])
            norm = math.hypot(dlat, dlon) or 1.0
            # Perpendicular normal vector so deviation always moves sideways off any route bearing
            perp_lat, perp_lon = -dlon / norm, dlat / norm
            offset_deg = (max(journey["deviation_threshold_m"], 80.0) + 120.0) / 111_000.0
            cos_lat = max(0.2, math.cos(math.radians(float(mid["latitude"]))))
            return self.record_location(
                journey_id,
                owner_token,
                LocationUpdateRequest(
                    latitude=round(float(mid["latitude"]) + perp_lat * offset_deg, 6),
                    longitude=round(float(mid["longitude"]) + (perp_lon * offset_deg) / cos_lat, 6),
                    accuracy=12.0,
                    is_simulated=True,
                ),
                now=ref,
            )

        if req.scenario == "stationary":
            earlier = ref - timedelta(minutes=7)
            self.store.record_location(
                journey_id=journey_id,
                latitude=float(mid["latitude"]),
                longitude=float(mid["longitude"]),
                accuracy=10.0,
                is_simulated=True,
                recorded_at=earlier.isoformat(),
            )
            return self.record_location(
                journey_id,
                owner_token,
                LocationUpdateRequest(
                    latitude=float(mid["latitude"]),
                    longitude=float(mid["longitude"]),
                    accuracy=10.0,
                    is_simulated=True,
                ),
                now=ref,
            )

        if req.scenario == "overdue_checkin":
            current = self.store.get_latest_checkin(journey_id)
            past_due = (ref - timedelta(minutes=5)).isoformat()
            past_grace = (ref - timedelta(minutes=1)).isoformat()
            if current:
                self.store.update_checkin(current["id"], status=CheckInStatus.PENDING, due_at=past_due, grace_until=past_grace)
            else:
                self.store.create_checkin(journey_id=journey_id, due_at=past_due, grace_until=past_grace)
            checkin = self._evaluate_overdue_checkin(journey, now=ref)
            return {"latest_checkin": checkin, "alerts": self.store.list_alerts(journey_id), "is_simulated": True}

        # arrival
        dest = journey["destination"]
        return self.record_location(
            journey_id,
            owner_token,
            LocationUpdateRequest(
                latitude=float(dest["latitude"]),
                longitude=float(dest["longitude"]),
                accuracy=10.0,
                is_simulated=True,
            ),
            now=ref,
        )

    def get_shared_journey(self, raw_sharing_token: str, now: Optional[datetime] = None) -> Dict[str, Any]:
        """Privacy-scoped read-only view for a trusted contact via hashed token."""
        if not raw_sharing_token or len(raw_sharing_token) < 16:
            raise JourneyAuthError("Invalid sharing token.")
        contact = self.store.get_contact_by_token(raw_sharing_token)
        if not contact:
            raise JourneyAuthError("Sharing link is invalid.")
        if contact.get("revoked_at"):
            raise JourneyAuthError("Sharing link has been revoked.")

        ref = now or _utc_now()
        exp = _parse_iso(contact.get("token_expiry"))
        if exp and ref >= exp:
            raise JourneyAuthError("Sharing link has expired.")

        journey = self.store.get_journey(contact["journey_id"])
        if not journey:
            raise JourneyNotFoundError("Journey not found.")
        journey = self._enforce_expiry(journey, now=ref)
        checkin = self._evaluate_overdue_checkin(journey, now=ref)
        latest_loc = self.store.get_latest_location(journey["id"])

        return {
            "status": journey["status"],
            "is_simulated": journey["is_simulated"],
            "contact_name": contact["contact_name"],
            "origin": journey["origin"],
            "destination": journey["destination"],
            "planned_route": {
                "route_id": journey["selected_route"].get("route_id"),
                "label": journey["selected_route"].get("label"),
                "coordinates": journey["selected_route"].get("coordinates", []),
                "safety_score": journey["base_safety_score"],
            },
            "started_at": journey["started_at"],
            "expected_arrival_at": journey["expected_arrival_at"],
            "completed_at": journey["completed_at"],
            "latest_location": latest_loc,
            "checkin_status": checkin,
            "latest_risk": self.store.get_latest_risk(journey["id"]),
            "alerts": self.store.list_alerts(journey["id"], limit=15),
        }
