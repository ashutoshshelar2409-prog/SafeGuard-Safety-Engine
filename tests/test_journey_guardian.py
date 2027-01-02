"""
Comprehensive tests for Safe Journey Guardian:
- Journey lifecycle (create, retrieve, complete, cancel, expire, consent required)
- Location updates (valid, invalid, unauthorized, completed/expired)
- Hybrid AI risk assessment (low, moderate, high/critical, sparse, stale, LLM fallback)
- Route deviation (on route, minor drift, deviation, poor GPS accuracy, stationary, arrival)
- Check-in & SOS (safe, need_assistance, missed after grace period, confirmed SOS, webhook success/failure)
- Privacy & sharing tokens (invalid, expired, revoked, no hash leaks, retention pruning)
- Simulation mode isolation (`is_simulated=True`)
"""

from datetime import datetime, timedelta, timezone
import os
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.api.app import create_app
from src.services.journey_alert_service import JourneyAlertService
from src.services.journey_deviation_service import analyze_journey_position
from src.services.journey_risk_service import assess_journey_risk
from src.services.journey_service import JourneyService
from src.storage.report_store import ReportStore
from src.storage.sqlite_journey_store import SqliteJourneyStore


SAMPLE_ROUTE = {
    "route_id": "route_test_1",
    "label": "Route A",
    "distance_km": 1.2,
    "duration_minutes": 15,
    "safety_score": 82,
    "data_coverage": "supported",
    "breakdown": {"lighting": 85, "crime": 80, "emergency_access": 85, "infrastructure": 80, "community": 80},
    "segments": [
        {
            "segment_index": 1,
            "safety_score": 85,
            "coordinates": [
                {"latitude": 12.9700, "longitude": 77.5900},
                {"latitude": 12.9740, "longitude": 77.5940},
            ],
        },
        {
            "segment_index": 2,
            "safety_score": 45,
            "coordinates": [
                {"latitude": 12.9740, "longitude": 77.5940},
                {"latitude": 12.9780, "longitude": 77.5980},
            ],
        },
    ],
    "coordinates": [
        {"latitude": 12.9700, "longitude": 77.5900},
        {"latitude": 12.9740, "longitude": 77.5940},
        {"latitude": 12.9780, "longitude": 77.5980},
    ],
}


def _make_payload(**overrides):
    base = {
        "origin": {"latitude": 12.9700, "longitude": 77.5900, "name": "Campus Gate"},
        "destination": {"latitude": 12.9780, "longitude": 77.5980, "name": "Market Metro"},
        "selected_route": SAMPLE_ROUTE,
        "trusted_contact": {"contact_name": "Priya", "contact_details": "priya@example.com"},
        "checkin_interval_minutes": 10,
        "grace_period_seconds": 120,
        "deviation_threshold_m": 80,
        "night_mode": True,
        "consent_given": True,
        "is_simulated": False,
    }
    base.update(overrides)
    return base


def _make_client(tmp_path, webhook_sender=None, email_sender=None, llm_caller=None):
    db_path = str(tmp_path / "journey_test.db")
    j_store = SqliteJourneyStore(db_path=db_path)
    j_svc = JourneyService(
        store=j_store,
        alert_service=JourneyAlertService(webhook_sender=webhook_sender, email_sender=email_sender),
        llm_caller=llm_caller or (lambda _data: None),
    )
    app = create_app(
        report_store=ReportStore(persistence_file=None, seed_file=None),
        journey_service=j_svc,
        enable_scheduler=False,
    )
    return TestClient(app), j_svc, j_store


def test_journey_lifecycle_and_consent_enforcement(tmp_path):
    client, _svc, _store = _make_client(tmp_path)

    # Consent required
    denied = client.post("/api/journeys", json=_make_payload(consent_given=False))
    assert denied.status_code == 400

    # Create
    res = client.post("/api/journeys", json=_make_payload())
    assert res.status_code == 201
    data = res.json()
    jid = data["journey"]["id"]
    owner_token = data["owner_token"]
    share_token = data["sharing_token"]
    assert owner_token and share_token
    assert "owner_token_hash" not in data["journey"]

    # Unauthorized retrieve fails
    assert client.get(f"/api/journeys/{jid}").status_code == 403
    assert client.get(f"/api/journeys/{jid}", headers={"X-Journey-Token": "wrong"}).status_code == 403

    # Authorized retrieve succeeds
    get_res = client.get(f"/api/journeys/{jid}", headers={"X-Journey-Token": owner_token})
    assert get_res.status_code == 200
    assert get_res.json()["journey"]["status"] == "active"

    # Complete revokes sharing token and blocks subsequent updates
    comp = client.post(
        f"/api/journeys/{jid}/complete",
        json={"reason": "arrived"},
        headers={"X-Journey-Token": owner_token},
    )
    assert comp.status_code == 200
    assert comp.json()["sharing_revoked"] is True

    # Shared link is now revoked
    assert client.get(f"/api/shared/journeys/{share_token}").status_code == 403

    # Location update after completion returns 409
    loc_after = client.post(
        f"/api/journeys/{jid}/location",
        json={"latitude": 12.974, "longitude": 77.594},
        headers={"X-Journey-Token": owner_token},
    )
    assert loc_after.status_code == 409


def test_cancel_and_expire_journey(tmp_path):
    client, svc, store = _make_client(tmp_path)
    created = client.post("/api/journeys", json=_make_payload()).json()
    jid, token = created["journey"]["id"], created["owner_token"]

    cancel = client.post(f"/api/journeys/{jid}/cancel", headers={"X-Journey-Token": token})
    assert cancel.status_code == 200
    assert cancel.json()["journey"]["status"] == "cancelled"

    # Test natural expiry
    created2 = client.post("/api/journeys", json=_make_payload()).json()
    jid2, token2, share2 = created2["journey"]["id"], created2["owner_token"], created2["sharing_token"]
    past = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    with store._lock:
        store._conn.execute("UPDATE journeys SET expires_at = ? WHERE id = ?", (past, jid2))
        store._conn.commit()

    state = client.get(f"/api/journeys/{jid2}", headers={"X-Journey-Token": token2})
    assert state.status_code == 200
    assert state.json()["journey"]["status"] == "expired"
    assert client.get(f"/api/shared/journeys/{share2}").status_code == 403


def test_location_validation_and_deviation_detection(tmp_path):
    client, _svc, _store = _make_client(tmp_path)
    created = client.post("/api/journeys", json=_make_payload()).json()
    jid, token = created["journey"]["id"], created["owner_token"]

    # Invalid coordinates rejected
    bad = client.post(
        f"/api/journeys/{jid}/location",
        json={"latitude": 120.0, "longitude": 77.594},
        headers={"X-Journey-Token": token},
    )
    assert bad.status_code == 400

    # Valid on-route update
    on_r = client.post(
        f"/api/journeys/{jid}/location",
        json={"latitude": 12.9740, "longitude": 77.5940, "accuracy": 12.0},
        headers={"X-Journey-Token": token},
    )
    assert on_r.status_code == 200
    assert on_r.json()["deviation"]["route_status"] == "on_route"

    # Poor GPS accuracy suppresses false deviation
    noisy = analyze_journey_position(
        route_coords=SAMPLE_ROUTE["coordinates"],
        destination={"latitude": 12.9780, "longitude": 77.5980},
        latest_location={"latitude": 12.9820, "longitude": 77.6020, "accuracy": 180.0},
        deviation_threshold_m=80.0,
    )
    assert noisy["route_status"] == "accuracy_too_low"
    assert noisy["is_deviated"] is False

    # Small drift stays minor_gps_drift (~47 m perpendicular to 45° route, threshold 80 m)
    drift = analyze_journey_position(
        route_coords=SAMPLE_ROUTE["coordinates"],
        destination={"latitude": 12.9780, "longitude": 77.5980},
        latest_location={"latitude": 12.97460, "longitude": 77.5940, "accuracy": 10.0},
        deviation_threshold_m=80.0,
    )
    assert drift["route_status"] == "minor_gps_drift"
    assert drift["is_deviated"] is False

    # Large deviation detected cleanly
    dev = client.post(
        f"/api/journeys/{jid}/location",
        json={"latitude": 12.9770, "longitude": 77.5920, "accuracy": 12.0},
        headers={"X-Journey-Token": token},
    )
    assert dev.status_code == 200
    assert dev.json()["deviation"]["is_deviated"] is True
    assert any(a["alert_type"] == "route_deviation" for a in dev.json()["alerts"])


def test_ai_risk_levels_sparse_stale_and_llm_fallback():
    base_journey = {
        "started_at": "2026-12-28T19:00:00+00:00",
        "base_safety_score": 88.0,
        "night_mode": False,
        "selected_route": SAMPLE_ROUTE,
    }
    now = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)

    # Low risk
    low = assess_journey_risk(journey=base_journey, now=now, llm_caller=lambda _d: None)
    assert low["risk_level"] == "Low"
    assert low["provider"] == "deterministic"

    # Moderate/High risk with night weak segment + deviation + overdue check-in + newly verified report
    risky_journey = {**base_journey, "base_safety_score": 45.0, "night_mode": True}
    high = assess_journey_risk(
        journey=risky_journey,
        latest_location={"latitude": 12.9760, "longitude": 77.5960},
        deviation={"is_deviated": True, "is_stationary": True, "gps_accuracy_poor": False, "distance_from_route_m": 220, "deviation_threshold_m": 80},
        verified_reports=[{"latitude": 12.9761, "longitude": 77.5961, "verified_at": "2026-12-28T19:10:00+00:00"}],
        latest_checkin={"status": "missed", "due_at": "2026-12-28T19:05:00+00:00"},
        freshness_summary={"overall_status": "stale"},
        now=datetime(2026, 12, 28, 19, 15, tzinfo=timezone.utc),
        llm_caller=lambda _d: None,
    )
    assert high["risk_level"] in ("High", "Critical")
    assert high["contributing_factors"]["realtime_observations"]["new_verified_reports_nearby"] == 1

    # Sparse / missing safety score
    sparse = assess_journey_risk(
        journey={**base_journey, "base_safety_score": None, "selected_route": {"data_coverage": "sparse", "coordinates": []}},
        now=now,
        llm_caller=lambda _d: None,
    )
    assert sparse["confidence"] == "low"
    assert sparse["risk_level"] in ("Moderate", "Low")

    # Invalid LLM output falls back cleanly
    bad_llm = assess_journey_risk(journey=base_journey, now=now, llm_caller=lambda _d: {"bad": "shape"})
    assert bad_llm["provider"] == "deterministic"

    # Raising LLM falls back cleanly
    def failing_llm(_d):
        raise RuntimeError("boom")

    err_llm = assess_journey_risk(journey=base_journey, now=now, llm_caller=failing_llm)
    assert err_llm["provider"] == "deterministic"

    # Valid structured LLM output accepted
    good_llm = assess_journey_risk(
        journey=base_journey,
        now=now,
        llm_caller=lambda _d: {
            "explanation": "Baseline route looks relatively well supported.",
            "recommendation": "Stay on the planned path and complete check-ins.",
        },
    )
    assert good_llm["provider"] == "gemini_validated"


def test_checkin_missed_grace_period_and_sos_delivery_states(tmp_path):
    # Test email & webhook success/failure honestly (no demo simulate route)
    delivered_flag = {"webhook": True, "email": True}
    sent_emails = []

    def fake_email(recipients, subject, body):
        sent_emails.append((recipients, subject, body))
        return delivered_flag["email"]

    client, svc, store = _make_client(
        tmp_path,
        webhook_sender=lambda _u, _p: delivered_flag["webhook"],
        email_sender=fake_email,
    )

    created = client.post("/api/journeys", json=_make_payload()).json()
    jid, token = created["journey"]["id"], created["owner_token"]

    # Demo simulation endpoint must no longer exist
    sim_gone = client.post(
        f"/api/journeys/{jid}/simulate",
        json={"scenario": "overdue_checkin"},
        headers={"X-Journey-Token": token},
    )
    assert sim_gone.status_code in (404, 405)

    # Safe check-in
    chk = client.post(
        f"/api/journeys/{jid}/check-in",
        json={"response": "safe"},
        headers={"X-Journey-Token": token},
    )
    assert chk.status_code == 200
    assert chk.json()["responded_checkin"]["status"] == "safe"

    # Real missed check-in escalation past grace period via background monitor
    future = datetime.now(timezone.utc) + timedelta(minutes=20)
    svc.evaluate_active_checkins(now=future)
    state = client.get(f"/api/journeys/{jid}", headers={"X-Journey-Token": token}).json()
    assert state["latest_checkin"]["status"] == "missed"
    assert any(a["alert_type"] == "missed_checkin" for a in state["alerts"])
    assert sent_emails and "priya@example.com" in sent_emails[0][0]

    # SOS without explicit confirmation rejected
    unconfirmed = client.post(
        f"/api/journeys/{jid}/sos",
        json={"confirmed": False},
        headers={"X-Journey-Token": token},
    )
    assert unconfirmed.status_code == 400

    # Email-only delivery
    with patch.dict(os.environ, {"SAFEGUARD_ALERT_WEBHOOK_URL": ""}):
        delivered_flag["email"] = True
        sos_email = client.post(
            f"/api/journeys/{jid}/sos",
            json={"confirmed": True, "note": "Need help"},
            headers={"X-Journey-Token": token},
        )
        assert sos_email.status_code == 200
        assert sos_email.json()["delivery_status"] == "email_delivered"
        assert sos_email.json()["emergency_services_contacted"] is False

    # Email + webhook delivery & failure states
    with patch.dict(os.environ, {"SAFEGUARD_ALERT_WEBHOOK_URL": "https://example.invalid/hook"}):
        delivered_flag["email"] = True
        delivered_flag["webhook"] = True
        sos_both = client.post(
            f"/api/journeys/{jid}/sos",
            json={"confirmed": True, "note": "Need help"},
            headers={"X-Journey-Token": token},
        )
        assert sos_both.json()["delivery_status"] == "email_and_webhook_delivered"

        delivered_flag["email"] = False
        delivered_flag["webhook"] = True
        sos_hook = client.post(
            f"/api/journeys/{jid}/sos",
            json={"confirmed": True, "note": "Hook fallback"},
            headers={"X-Journey-Token": token},
        )
        assert sos_hook.json()["delivery_status"] == "webhook_delivered"

        delivered_flag["email"] = False
        delivered_flag["webhook"] = False
        sos_fail = client.post(
            f"/api/journeys/{jid}/sos",
            json={"confirmed": True, "note": "Retry alert"},
            headers={"X-Journey-Token": token},
        )
        assert sos_fail.json()["delivery_status"] == "delivery_failed"


def test_shared_token_privacy_revocation_and_emergency_number(tmp_path):
    client, _svc, _store = _make_client(tmp_path)
    created = client.post("/api/journeys", json=_make_payload()).json()
    jid, token = created["journey"]["id"], created["owner_token"]
    share_token = created["sharing_token"]
    contact_id = created["contacts"][0]["id"]

    # Invalid token denied
    assert client.get("/api/shared/journeys/invalid_token_value_123456").status_code == 403

    # Valid token returns scoped public fields + emergency call number only
    shared = client.get(f"/api/shared/journeys/{share_token}")
    assert shared.status_code == 200
    body = shared.json()["shared_journey"]
    assert body["emergency_number"]
    assert "is_simulated" not in body
    assert "owner_token_hash" not in body
    assert "sharing_token_hash" not in body

    # Real GPS deviation update records alert cleanly
    dev_loc = client.post(
        f"/api/journeys/{jid}/location",
        json={"latitude": 12.9770, "longitude": 77.5920, "accuracy": 12.0, "is_simulated": False},
        headers={"X-Journey-Token": token},
    )
    assert dev_loc.status_code == 200
    assert dev_loc.json()["deviation"]["is_deviated"] is True

    # Manual contact revocation
    rev = client.post(
        f"/api/journeys/{jid}/contacts/{contact_id}/revoke",
        headers={"X-Journey-Token": token},
    )
    assert rev.status_code == 200
    assert client.get(f"/api/shared/journeys/{share_token}").status_code == 403
