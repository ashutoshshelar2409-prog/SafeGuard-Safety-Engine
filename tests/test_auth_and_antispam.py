"""
Security & Anti-Spam tests for Clerk authentication, per-user single voting,
moderator-only reporter identity, and rate limiting.
"""

from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import jwt
from jwt.algorithms import RSAAlgorithm

from src.api import auth as auth_module
from src.api.app import create_app
from src.api.auth import ClerkUser
from src.storage.report_store import ReportStore
from src.storage.sqlite_report_store import SqliteReportStore


def _header_user_verifier(request, required=True, include_profile=False):
    uid = request.headers.get("X-Test-User")
    if not uid:
        return None
    name = request.headers.get("X-Test-Name") if include_profile else None
    email = request.headers.get("X-Test-Email") if include_profile else None
    return ClerkUser(user_id=uid, name=name, email=email)


def _create_verified_report(client, *, user_id="u_alice", name="Alice Verma", email="alice@example.com"):
    submit = client.post(
        "/api/reports",
        json={
            "category": "poor_lighting",
            "description": "Unlit stretch outside metro exit gate",
            "latitude": 18.5204,
            "longitude": 73.8567,
            "severity": 4,
            # Attempted spoofing must be ignored
            "reporter_user_id": "spoofed_id",
            "reporter_email": "spoof@evil.test",
        },
        headers={
            "X-Test-User": user_id,
            "X-Test-Name": name,
            "X-Test-Email": email,
        },
    )
    assert submit.status_code == 201
    rep_id = submit.json()["report"]["report_id"]
    rev = client.patch(
        f"/api/reports/{rep_id}/review",
        json={"status": "verified"},
        headers={"X-Admin-Key": "mod-key"},
    )
    assert rev.status_code == 200
    return rep_id, submit.json()["report"]


def test_unauthenticated_report_and_vote_return_401(tmp_path, monkeypatch):
    monkeypatch.setenv("CLERK_SECRET_KEY", "sk_test_real_looking_key")
    monkeypatch.setenv("SAFEGUARD_ALLOW_INSECURE_AUTH", "0")
    store = SqliteReportStore(db_path=str(tmp_path / "r.db"), seed_file=None)
    client = TestClient(create_app(report_store=store, enable_scheduler=False))

    # Even with an unsigned X-User-Id header, unauthenticated requests must fail with 401
    r_submit = client.post(
        "/api/reports",
        json={
            "category": "poor_lighting",
            "description": "Dark lane near bus stop",
            "latitude": 18.52,
            "longitude": 73.85,
        },
        headers={"X-User-Id": "attacker_spoof"},
    )
    assert r_submit.status_code == 401

    r_vote = client.post(
        "/api/reports/rep_any/vote",
        json={"vote": "still_issue"},
        headers={"X-User-Id": "attacker_spoof"},
    )
    assert r_vote.status_code == 401


def test_missing_clerk_secret_fails_closed_503(tmp_path, monkeypatch):
    monkeypatch.setenv("CLERK_SECRET_KEY", "")
    monkeypatch.setenv("SAFEGUARD_ALLOW_INSECURE_AUTH", "0")
    store = SqliteReportStore(db_path=str(tmp_path / "r.db"), seed_file=None)
    client = TestClient(create_app(report_store=store, enable_scheduler=False))

    r_submit = client.post(
        "/api/reports",
        json={
            "category": "poor_lighting",
            "description": "Dark lane near bus stop",
            "latitude": 18.52,
            "longitude": 73.85,
        },
        headers={"Authorization": "Bearer fake.jwt.token"},
    )
    assert r_submit.status_code == 503

    r_vote = client.post(
        "/api/reports/rep_any/vote",
        json={"vote": "fixed"},
        headers={"Authorization": "Bearer fake.jwt.token"},
    )
    assert r_vote.status_code == 503


def test_real_rs256_jwt_verification_with_jwks(tmp_path, monkeypatch):
    # Generate ephemeral RSA keypair simulating Clerk RS256 JWKS
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_jwk = json.loads(RSAAlgorithm.to_jwk(private_key.public_key()))
    public_jwk["kid"] = "kid_test_1"
    public_jwk["use"] = "sig"
    public_jwk["alg"] = "RS256"

    issuer = "https://unit-test.clerk.accounts.dev"
    monkeypatch.setenv("CLERK_SECRET_KEY", "sk_test_dummy")
    monkeypatch.setenv("CLERK_ISSUER", issuer)
    monkeypatch.setenv("SAFEGUARD_ALLOW_INSECURE_AUTH", "0")
    monkeypatch.setenv("SAFEGUARD_ADMIN_KEY", "mod-key")
    monkeypatch.setenv("SAFEGUARD_ALLOW_INSECURE_ADMIN", "0")

    # Reset caches for clean test isolation
    auth_module._jwks_cache.update({"url": "", "keys": [], "fetched_at": 0.0})
    auth_module._profile_cache.clear()

    def fake_httpx_get(url, headers=None, timeout=5.0):
        if url.endswith("/.well-known/jwks.json"):
            return SimpleNamespace(
                status_code=200,
                raise_for_status=lambda: None,
                json=lambda: {"keys": [public_jwk]},
            )
        if url.endswith("/v1/users/user_jwt_1"):
            assert headers == {"Authorization": "Bearer sk_test_dummy"}
            return SimpleNamespace(
                status_code=200,
                raise_for_status=lambda: None,
                json=lambda: {
                    "first_name": "Riya",
                    "last_name": "Patil",
                    "primary_email_address_id": "em_1",
                    "email_addresses": [{"id": "em_1", "email_address": "riya@example.com"}],
                },
            )
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(auth_module.httpx, "get", fake_httpx_get)

    store = SqliteReportStore(db_path=str(tmp_path / "jwt.db"), seed_file=None)
    client = TestClient(create_app(report_store=store, enable_scheduler=False))

    now = datetime.now(timezone.utc)
    valid_token = jwt.encode(
        {
            "sub": "user_jwt_1",
            "sid": "sess_1",
            "iss": issuer,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "kid_test_1"},
    )
    expired_token = jwt.encode(
        {
            "sub": "user_jwt_1",
            "iss": issuer,
            "exp": int((now - timedelta(minutes=5)).timestamp()),
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "kid_test_1"},
    )
    wrong_iss_token = jwt.encode(
        {
            "sub": "user_jwt_1",
            "iss": "https://evil.example.com",
            "exp": int((now + timedelta(minutes=5)).timestamp()),
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "kid_test_1"},
    )

    assert client.post(
        "/api/reports",
        json={"description": "Broken streetlamp at square", "latitude": 18.5, "longitude": 73.8},
        headers={"Authorization": f"Bearer {expired_token}"},
    ).status_code == 401
    assert client.post(
        "/api/reports",
        json={"description": "Broken streetlamp at square", "latitude": 18.5, "longitude": 73.8},
        headers={"Authorization": f"Bearer {wrong_iss_token}"},
    ).status_code == 401

    ok = client.post(
        "/api/reports",
        json={"category": "poor_lighting", "description": "Broken streetlamp at square", "latitude": 18.5, "longitude": 73.8},
        headers={"Authorization": f"Bearer {valid_token}"},
    )
    assert ok.status_code == 201
    admin_rep = client.get("/api/admin/reports", headers={"X-Admin-Key": "mod-key"}).json()["reports"][0]
    assert admin_rep["reporter"] == {
        "user_id": "user_jwt_1",
        "name": "Riya Patil",
        "email": "riya@example.com",
    }


def test_single_user_cannot_spam_vote_and_can_switch_sqlite(tmp_path, monkeypatch):
    monkeypatch.setenv("SAFEGUARD_ADMIN_KEY", "mod-key")
    monkeypatch.setenv("SAFEGUARD_ALLOW_INSECURE_ADMIN", "0")
    db_file = str(tmp_path / "votes.db")
    store = SqliteReportStore(db_path=db_file, seed_file=None)
    app = create_app(report_store=store, auth_verifier=_header_user_verifier, enable_scheduler=False)
    client = TestClient(app)

    rep_id, _ = _create_verified_report(client)
    sub = app.state.event_bus.subscribe()

    # Spamming 'still_issue' 10 times from the same user keeps count strictly at 1
    first = client.post(
        f"/api/reports/{rep_id}/vote",
        json={"vote": "still_issue"},
        headers={"X-Test-User": "user_a"},
    ).json()
    assert first["vote_changed"] is True
    assert first["report"]["still_issue_votes"] == 1
    assert first["report"]["user_vote"] == "still_issue"

    for _ in range(9):
        dup = client.post(
            f"/api/reports/{rep_id}/vote",
            json={"vote": "still_issue"},
            headers={"X-Test-User": "user_a"},
        ).json()
        assert dup["vote_changed"] is False
        assert dup["report"]["still_issue_votes"] == 1
        assert dup["report"]["fixed_votes"] == 0

    # Only 1 SSE event emitted for the first vote (not 10!)
    assert sub.qsize() == 1

    # Switching from 'still_issue' -> 'fixed' decrements still_issue and increments fixed
    switched = client.post(
        f"/api/reports/{rep_id}/vote",
        json={"vote": "fixed"},
        headers={"X-Test-User": "user_a"},
    ).json()
    assert switched["vote_changed"] is True
    assert switched["report"]["still_issue_votes"] == 0
    assert switched["report"]["fixed_votes"] == 1
    assert switched["report"]["user_vote"] == "fixed"

    # A second signed-in user voting 'fixed' increments to 2
    second = client.post(
        f"/api/reports/{rep_id}/vote",
        json={"vote": "fixed"},
        headers={"X-Test-User": "user_b"},
    ).json()
    assert second["report"]["fixed_votes"] == 2

    # Signed-in GET /api/reports shows user_a's own vote; anonymous GET shows None
    signed_list = client.get("/api/reports", headers={"X-Test-User": "user_a"}).json()["reports"]
    assert signed_list[0]["user_vote"] == "fixed"
    anon_list = client.get("/api/reports").json()["reports"]
    assert anon_list[0]["user_vote"] is None

    # Persists across SQLite restart
    reloaded = SqliteReportStore(db_path=db_file, seed_file=None)
    assert reloaded.get_user_vote(rep_id, "user_a") == "fixed"
    assert reloaded.get_report(rep_id).fixed_votes == 2
    assert reloaded.get_report(rep_id).still_issue_votes == 0


def test_single_user_cannot_spam_vote_in_memory_store(monkeypatch):
    monkeypatch.setenv("SAFEGUARD_ADMIN_KEY", "mod-key")
    monkeypatch.setenv("SAFEGUARD_ALLOW_INSECURE_ADMIN", "0")
    store = ReportStore(persistence_file=None, seed_file=None)
    client = TestClient(create_app(report_store=store, auth_verifier=_header_user_verifier, enable_scheduler=False))

    rep_id, _ = _create_verified_report(client)
    for _ in range(5):
        res = client.post(
            f"/api/reports/{rep_id}/vote",
            json={"vote": "still_issue"},
            headers={"X-Test-User": "user_mem_1"},
        ).json()
        assert res["report"]["still_issue_votes"] == 1
    switched = client.post(
        f"/api/reports/{rep_id}/vote",
        json={"vote": "fixed"},
        headers={"X-Test-User": "user_mem_1"},
    ).json()
    assert switched["report"]["still_issue_votes"] == 0
    assert switched["report"]["fixed_votes"] == 1


def test_reporter_identity_private_in_public_and_visible_to_admin(tmp_path, monkeypatch):
    monkeypatch.setenv("SAFEGUARD_ADMIN_KEY", "mod-key")
    monkeypatch.setenv("SAFEGUARD_ALLOW_INSECURE_ADMIN", "0")
    store = SqliteReportStore(db_path=str(tmp_path / "pii.db"), seed_file=None)
    client = TestClient(create_app(report_store=store, auth_verifier=_header_user_verifier, enable_scheduler=False))

    rep_id, created_public = _create_verified_report(
        client,
        user_id="user_secret_42",
        name="Alice Verma",
        email="alice.verma@example.com",
    )

    public_list = client.get("/api/reports").json()["reports"][0]
    public_single = client.get(f"/api/reports/{rep_id}").json()["report"]
    for payload in (created_public, public_list, public_single):
        serialized = json.dumps(payload)
        assert "reporter" not in payload
        assert "reporter_user_id" not in payload
        assert "reporter_email" not in payload
        assert "votes_by_user" not in payload
        assert "user_secret_42" not in serialized
        assert "Alice Verma" not in serialized
        assert "alice.verma@example.com" not in serialized

    admin_list = client.get("/api/admin/reports", headers={"X-Admin-Key": "mod-key"}).json()["reports"][0]
    assert admin_list["reporter"] == {
        "user_id": "user_secret_42",
        "name": "Alice Verma",
        "email": "alice.verma@example.com",
    }


def test_rate_limiting_returns_429_on_reports_and_votes(tmp_path, monkeypatch):
    monkeypatch.setenv("SAFEGUARD_ADMIN_KEY", "mod-key")
    monkeypatch.setenv("SAFEGUARD_ALLOW_INSECURE_ADMIN", "0")
    store = SqliteReportStore(db_path=str(tmp_path / "rl.db"), seed_file=None)
    client = TestClient(create_app(report_store=store, auth_verifier=_header_user_verifier, enable_scheduler=False))

    # 5 submissions allowed per 10 minutes per user; 6th returns 429
    rep_id = None
    for i in range(5):
        r = client.post(
            "/api/reports",
            json={
                "category": "road_hazard",
                "description": f"Pothole hazard number {i} on main road",
                "latitude": 18.52 + i * 0.01,
                "longitude": 73.85 + i * 0.01,
            },
            headers={"X-Test-User": "spammer_1"},
        )
        assert r.status_code == 201
        if rep_id is None:
            rep_id = r.json()["report"]["report_id"]

    blocked_report = client.post(
        "/api/reports",
        json={
            "category": "road_hazard",
            "description": "Sixth rapid report attempt",
            "latitude": 18.60,
            "longitude": 73.90,
        },
        headers={"X-Test-User": "spammer_1"},
    )
    assert blocked_report.status_code == 429

    client.patch(
        f"/api/reports/{rep_id}/review",
        json={"status": "verified"},
        headers={"X-Admin-Key": "mod-key"},
    )

    # 20 vote requests allowed per 60s per user; 21st returns 429
    for _ in range(20):
        assert client.post(
            f"/api/reports/{rep_id}/vote",
            json={"vote": "still_issue"},
            headers={"X-Test-User": "voter_spammer"},
        ).status_code == 200

    blocked_vote = client.post(
        f"/api/reports/{rep_id}/vote",
        json={"vote": "still_issue"},
        headers={"X-Test-User": "voter_spammer"},
    )
    assert blocked_vote.status_code == 429
