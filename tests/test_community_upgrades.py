"""
Tests for Community Safety Report upgrades (#14):
- Report expiry & exponential recency decay
- "Still an issue" / "Fixed" voting & automatic resolution
- Automatic duplicate clustering alerts for moderators
"""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from src.api.app import create_app
from src.api.auth import ClerkUser
from src.scoring.community_score import calculate_community_score, recency_weight
from src.services.report_analysis import find_duplicate_clusters
from src.storage.sqlite_report_store import SqliteReportStore


def _header_test_auth(request, required=True, include_profile=False):
    uid = request.headers.get("X-Test-User")
    if not uid:
        return None
    return ClerkUser(user_id=uid, name=f"User {uid}", email=f"{uid}@example.com")


def test_recency_decay_and_expiry():
    now = datetime(2026, 12, 23, 0, 0, tzinfo=timezone.utc)
    fresh = {"severity": 4, "timestamp": now.isoformat()}
    mid_age = {"severity": 4, "timestamp": (now - timedelta(days=7.5)).isoformat()}
    expired = {"severity": 4, "timestamp": (now - timedelta(days=16)).isoformat()}
    resolved = {"severity": 4, "timestamp": now.isoformat(), "fixed_votes": 3, "still_issue_votes": 0}

    assert abs(recency_weight(fresh, now=now) - 1.0) < 1e-3
    assert abs(recency_weight(mid_age, now=now) - 0.5) < 1e-3
    assert recency_weight(expired, now=now) == 0.0
    assert recency_weight(resolved, now=now) == 0.0

    # Expired & resolved reports no longer penalize score below baseline 50.0
    assert calculate_community_score([expired], route_km=1.0, now=now) == 50.0
    assert calculate_community_score([resolved], route_km=1.0, now=now) == 50.0
    assert calculate_community_score([fresh], route_km=1.0, now=now) < calculate_community_score([mid_age], route_km=1.0, now=now)


def test_vote_endpoint_and_resolution_persists_in_sqlite(tmp_path, monkeypatch):
    monkeypatch.setenv("SAFEGUARD_ADMIN_KEY", "mod-secret")
    monkeypatch.setenv("SAFEGUARD_ALLOW_INSECURE_ADMIN", "0")
    db_file = str(tmp_path / "reports.db")
    store = SqliteReportStore(db_path=db_file, seed_file=None)
    client = TestClient(create_app(report_store=store, auth_verifier=_header_test_auth, enable_scheduler=False))

    rep_id = client.post(
        "/api/reports",
        json={
            "category": "poor_lighting",
            "description": "Streetlight out near park entrance",
            "latitude": 18.5200,
            "longitude": 73.8500,
            "severity": 4,
        },
        headers={"X-Test-User": "u1"},
    ).json()["report"]["report_id"]

    # Unverified report cannot be voted on -> 404
    assert client.post(f"/api/reports/{rep_id}/vote", json={"vote": "fixed"}, headers={"X-Test-User": "u1"}).status_code == 404

    # Verify as moderator
    assert client.patch(
        f"/api/reports/{rep_id}/review",
        json={"status": "verified"},
        headers={"X-Admin-Key": "mod-secret"},
    ).status_code == 200

    # Cast invalid vote -> 400
    assert client.post(f"/api/reports/{rep_id}/vote", json={"vote": "invalid"}, headers={"X-Test-User": "u1"}).status_code == 400

    # 1 "still_issue" (u1) + 3 distinct "fixed" voters (u2, u3, u4) resolves the report (3 > 1 * 1.5)
    assert client.post(f"/api/reports/{rep_id}/vote", json={"vote": "still_issue"}, headers={"X-Test-User": "u1"}).status_code == 200
    assert client.post(f"/api/reports/{rep_id}/vote", json={"vote": "fixed"}, headers={"X-Test-User": "u2"}).status_code == 200
    assert client.post(f"/api/reports/{rep_id}/vote", json={"vote": "fixed"}, headers={"X-Test-User": "u3"}).status_code == 200
    r3 = client.post(f"/api/reports/{rep_id}/vote", json={"vote": "fixed"}, headers={"X-Test-User": "u4"}).json()["report"]
    assert r3["still_issue_votes"] == 1
    assert r3["fixed_votes"] == 3
    assert r3["is_resolved"] is True

    # Reloaded store retains votes and per-user mapping
    reloaded = SqliteReportStore(db_path=db_file, seed_file=None)
    assert reloaded.get_report(rep_id) is not None and reloaded.get_report(rep_id).is_resolved is True
    assert reloaded.get_user_vote(rep_id, "u4") == "fixed"


def test_duplicate_clustering_alerts_in_admin_reports(tmp_path, monkeypatch):
    monkeypatch.setenv("SAFEGUARD_ADMIN_KEY", "mod-secret")
    monkeypatch.setenv("SAFEGUARD_ALLOW_INSECURE_ADMIN", "0")
    store = SqliteReportStore(db_path=str(tmp_path / "r.db"), seed_file=None)
    client = TestClient(create_app(report_store=store, auth_verifier=_header_test_auth, enable_scheduler=False))

    # Two nearby lighting reports within ~100m -> should cluster
    client.post(
        "/api/reports",
        json={
            "category": "poor_lighting",
            "description": "Lamp broken outside gate A",
            "latitude": 18.5200,
            "longitude": 73.8500,
        },
        headers={"X-Test-User": "u1"},
    )
    client.post(
        "/api/reports",
        json={
            "category": "poor_lighting",
            "description": "Very dark stretch at gate A",
            "latitude": 18.5206,
            "longitude": 73.8504,
        },
        headers={"X-Test-User": "u2"},
    )
    # One far-away report -> separate
    client.post(
        "/api/reports",
        json={
            "category": "poor_lighting",
            "description": "Dark bus stop far away",
            "latitude": 18.5500,
            "longitude": 73.8800,
        },
        headers={"X-Test-User": "u3"},
    )

    resp = client.get("/api/admin/reports", headers={"X-Admin-Key": "mod-secret"})
    assert resp.status_code == 200
    clusters = resp.json()["duplicate_clusters"]
    assert len(clusters) == 1
    assert clusters[0]["count"] == 2
    assert clusters[0]["category"] == "poor_lighting"
