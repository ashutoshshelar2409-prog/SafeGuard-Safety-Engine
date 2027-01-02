"""
Tests for Continuous Safety Updates:
- Overpass API parsing, retries, mirror fallback, and circuit breaker
- Dataset validation, cleaning, deduplication, atomic writes & recovery
- APScheduler periodic update execution & hot-reload
- Dynamic safety score recalculation
- SSE EventBus & privacy-safe notifications
- Data freshness & confidence indicators
"""

import json
import shutil
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from src.api.app import create_app
from src.api.auth import ClerkUser
from src.models.community_report import CommunityReport, ReviewStatus
from src.processing.dataset_updater import DatasetUpdater, compute_freshness_summary, deduplicate_rows
from src.providers.mock_routing_provider import MockRoutingProvider
from src.providers.overpass_provider import (
    OverpassError,
    OverpassProvider,
    parse_emergency_elements,
    parse_infrastructure_elements,
    parse_lighting_elements,
)
from src.services.event_bus import EventBus, format_sse_message
from src.services.safety_engine import SafetyEngine
from src.services.scheduler_service import SafetyUpdateScheduler
from src.storage.report_store import ReportStore
from src.storage.sqlite_report_store import SqliteReportStore


def _seed_temp_data_dir(tmp_path: Path) -> Path:
    raw = tmp_path / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    for fname in ("crime.csv", "lighting.csv", "emergency_services.csv", "infrastructure.csv", "community_reports.json"):
        src_file = Path("data/raw") / fname
        if src_file.exists():
            shutil.copy(src_file, raw / fname)
    return raw


def test_overpass_element_parsers():
    lighting = parse_lighting_elements("Pune", [
        {"type": "node", "id": 1, "lat": 18.52, "lon": 73.85, "tags": {"highway": "street_lamp"}},
        {"type": "way", "id": 2, "center": {"lat": 18.521, "lon": 73.851}, "tags": {"lit": "no"}},
    ])
    assert len(lighting) == 2
    assert lighting[0]["lighting_quality"] == 85.0
    assert lighting[1]["lighting_quality"] == 15.0

    emergency = parse_emergency_elements("Pune", [
        {"type": "node", "id": 3, "lat": 18.522, "lon": 73.852, "tags": {"amenity": "police", "name": "Shivajinagar PS"}},
    ])
    assert emergency[0]["type"] == "police"
    assert emergency[0]["name"] == "Shivajinagar PS"

    infra = parse_infrastructure_elements("Pune", [
        {"type": "way", "id": 4, "center": {"lat": 18.523, "lon": 73.853}, "tags": {"highway": "footway", "surface": "paved", "sidewalk": "yes"}},
    ])
    assert infra[0]["road_condition"] == 80.0
    assert infra[0]["pedestrian_access"] == 85.0


def test_overpass_circuit_breaker_and_mirror_fallback():
    calls = []

    def flaky_post(url, data, timeout):
        calls.append(url)
        if "primary" in url:
            raise TimeoutError("timed out")
        return {"elements": [{"type": "node", "id": 1, "lat": 18.5, "lon": 73.8, "tags": {"highway": "street_lamp"}}]}

    provider = OverpassProvider(
        endpoints=("https://primary.test", "https://mirror.test"),
        max_retries=0,
        http_post=flaky_post,
    )
    res = provider.query("[out:json];node;out;")
    assert len(res["elements"]) == 1
    assert calls == ["https://primary.test", "https://mirror.test"]

    def always_fail(url, data, timeout):
        raise ConnectionError("down")

    broken = OverpassProvider(
        endpoints=("https://broken.test",),
        max_retries=0,
        circuit_breaker_threshold=2,
        circuit_breaker_cooldown=60.0,
        http_post=always_fail,
    )
    with pytest.raises(OverpassError):
        broken.query("q1")
    assert not broken.is_circuit_open()
    with pytest.raises(OverpassError):
        broken.query("q2")
    assert broken.is_circuit_open()
    with pytest.raises(OverpassError, match="circuit breaker is open"):
        broken.query("q3")


def test_dataset_updater_dedup_atomic_and_recovery(tmp_path):
    raw_dir = _seed_temp_data_dir(tmp_path)
    before_lighting = (raw_dir / "lighting.csv").read_text(encoding="utf-8")

    # 1. Failing Overpass preserves existing files & marks error status
    failing_provider = OverpassProvider(
        endpoints=("https://down.test",),
        max_retries=0,
        http_post=lambda u, d, t: (_ for _ in ()).throw(ConnectionError("offline")),
    )
    updater_fail = DatasetUpdater(data_dir=str(raw_dir), provider=failing_provider)
    fail_summary = updater_fail.run_update()
    assert fail_summary["status"] == "error"
    assert fail_summary["updated_datasets"] == []
    assert (raw_dir / "lighting.csv").read_text(encoding="utf-8") == before_lighting
    assert compute_freshness_summary(str(raw_dir))["overall_status"] == "fallback"

    # 2. Successful Overpass merges, deduplicates, and updates freshness to "fresh"
    def good_post(url, data, timeout):
        q = data.decode("utf-8")
        if "street_lamp" in q:
            return {"elements": [
                {"type": "node", "id": 10, "lat": 18.5200, "lon": 73.8500, "tags": {"highway": "street_lamp"}},
                {"type": "node", "id": 11, "lat": 18.52001, "lon": 73.85001, "tags": {"highway": "street_lamp"}},  # spatial dup
            ]}
        if "police" in q:
            return {"elements": [
                {"type": "node", "id": 20, "lat": 18.5210, "lon": 73.8510, "tags": {"amenity": "police", "name": "Test Station"}},
            ]}
        return {"elements": [
            {"type": "way", "id": 30, "center": {"lat": 18.5220, "lon": 73.8520}, "tags": {"highway": "footway", "surface": "paved"}},
        ]}

    ok_provider = OverpassProvider(endpoints=("https://ok.test",), max_retries=0, http_post=good_post)
    updater_ok = DatasetUpdater(data_dir=str(raw_dir), provider=ok_provider)
    ok_summary = updater_ok.run_update()
    assert ok_summary["status"] == "success"
    assert set(ok_summary["updated_datasets"]) == {"lighting", "emergency_services", "infrastructure"}
    freshness = compute_freshness_summary(str(raw_dir))
    assert freshness["overall_status"] == "fresh"

    # Verify deduplication collapsed near-identical coordinates
    deduped = deduplicate_rows("lighting", [
        {"area": "Pune", "latitude": 18.52001, "longitude": 73.85001, "lighting_quality": 50},
        {"area": "Pune", "latitude": 18.52002, "longitude": 73.85002, "lighting_quality": 85},
    ])
    assert len(deduped) == 1
    assert deduped[0]["lighting_quality"] == 85


def test_scheduler_reloads_engine_and_recalculates_score(tmp_path):
    raw_dir = _seed_temp_data_dir(tmp_path)
    engine = SafetyEngine(data_dir=str(raw_dir))
    engine.load_data()

    route = {
        "route_id": "pune_test",
        "coordinates": [
            {"latitude": 18.5200, "longitude": 73.8500},
            {"latitude": 18.5240, "longitude": 73.8540},
        ],
    }
    score_before = engine.analyze_route(route)
    assert score_before["data_availability"]["lighting"] is False

    def osm_lighting_post(url, data, timeout):
        q = data.decode("utf-8")
        if "street_lamp" in q:
            return {"elements": [
                {"type": "node", "id": 100, "lat": 18.5210, "lon": 73.8510, "tags": {"highway": "street_lamp"}},
            ]}
        return {"elements": []}

    bus = EventBus()
    sub = bus.subscribe()
    provider = OverpassProvider(endpoints=("https://ok.test",), max_retries=0, http_post=osm_lighting_post)
    scheduler = SafetyUpdateScheduler(
        updater=DatasetUpdater(data_dir=str(raw_dir), provider=provider),
        on_datasets_updated=lambda _r: engine.reload_data(),
        event_bus=bus,
        interval_minutes=30,
    )
    res = scheduler.run_once()
    assert "lighting" in res["updated_datasets"]

    score_after = engine.analyze_route(route)
    assert score_after["data_availability"]["lighting"] is True
    assert score_after["safety_score"] != score_before["safety_score"]

    evt = sub.get_nowait()
    assert evt["type"] == "dataset_updated"
    assert "lighting" in evt["data"]["updated_datasets"]

    scheduler.start(run_immediately=False)
    assert scheduler.status()["running"] is True
    scheduler.stop()
    assert scheduler.status()["running"] is False


def test_event_bus_and_sse_formatting():
    bus = EventBus(max_queue_size=2)
    q = bus.subscribe()
    assert bus.subscriber_count() == 1
    bus.publish("e1", {"n": 1})
    bus.publish("e2", {"n": 2})
    bus.publish("e3", {"n": 3})  # drops oldest e1
    assert q.get_nowait()["type"] == "e2"
    assert q.get_nowait()["type"] == "e3"
    bus.unsubscribe(q)
    assert bus.subscriber_count() == 0

    encoded = format_sse_message("report_verified", {"summary": "New verified lighting issue"})
    assert encoded.startswith(b"event: report_verified\ndata: ")
    assert encoded.endswith(b"\n\n")


def test_server_freshness_confidence_and_sse_on_verification(monkeypatch):
    monkeypatch.setenv("SAFEGUARD_ADMIN_KEY", "test-admin-secret")
    app = create_app(
        report_store=ReportStore(persistence_file=None, seed_file=None),
        routing_provider=MockRoutingProvider(),
        auth_verifier=lambda _req, required=True, include_profile=False: ClerkUser(
            user_id="user_sse_1", name="SSE Tester", email="sse@example.com"
        ),
        enable_scheduler=False,
    )
    client = TestClient(app)

    # 1. Health includes FastAPI metadata, data_freshness & sse_events module
    health_resp = client.get("/api/health")
    assert health_resp.status_code == 200
    health = health_resp.json()
    assert health["framework"] == "FastAPI"
    assert health["modules"]["sse_events"] == "active"
    assert "data_freshness" in health

    # 2. Route comparison includes data_freshness & confidence
    compare_resp = client.post(
        "/api/routes/compare",
        json={
            "routes": [{
                "route_id": "r1",
                "distance_km": 1.2,
                "duration_minutes": 15,
                "coordinates": [{"latitude": 12.9716, "longitude": 77.5946}, {"latitude": 12.9750, "longitude": 77.5980}],
            }]
        },
    )
    assert compare_resp.status_code == 200
    compared = compare_resp.json()
    assert "data_freshness" in compared
    assert compared["confidence"]["level"] in ("high", "medium", "low")

    # 3. Moderator verification publishes privacy-safe SSE event
    sub = app.state.event_bus.subscribe()
    rep_resp = client.post(
        "/api/reports",
        json={
            "category": "poor_lighting",
            "description": "Dark alley near library gate",
            "latitude": 12.972,
            "longitude": 77.595,
            "severity": 3,
        },
    )
    assert rep_resp.status_code == 201
    rep_id = rep_resp.json()["report"]["report_id"]

    rev_resp = client.patch(
        f"/api/reports/{rep_id}/review",
        json={"status": "verified"},
        headers={"X-Admin-Key": "test-admin-secret"},
    )
    assert rev_resp.status_code == 200

    sse_evt = sub.get(timeout=2)
    assert sse_evt["type"] == "report_verified"
    assert sse_evt["data"]["report_id"] == rep_id


def test_sqlite_report_store_persists_across_restarts(tmp_path):
    db_file = str(tmp_path / "reports.db")
    store1 = SqliteReportStore(db_path=db_file, seed_file=None)
    rep = CommunityReport(
        report_id="rep_persist_1",
        description="Broken streetlight outside campus gate",
        category="poor_lighting",
        latitude=18.52,
        longitude=73.85,
        severity=4,
    )
    store1.add_report(rep)
    store1.update_review_status("rep_persist_1", ReviewStatus.VERIFIED)

    # Re-open a fresh SqliteReportStore pointing at the same SQLite file
    store2 = SqliteReportStore(db_path=db_file, seed_file=None)
    loaded = store2.get_report("rep_persist_1")
    assert loaded is not None
    assert loaded.review_status == ReviewStatus.VERIFIED
    assert loaded.description == "Broken streetlight outside campus gate"

def test_new_seed_checkout_has_unknown_observation_date(tmp_path):
    from types import SimpleNamespace
    from src.services.routing_service import RoutingService
    summary = compute_freshness_summary(str(_seed_temp_data_dir(tmp_path)))
    assert summary["overall_status"] == "unknown"
    assert all(row["last_successful_fetch"] is None for row in summary["datasets"].values())
    confidence = RoutingService._build_confidence_indicator([SimpleNamespace(data_coverage="supported")], summary)
    assert confidence["label"] == "Curated data (observation date unknown)"


def test_geometry_cache_respects_requested_count(monkeypatch):
    from src.models.route_request import RouteRequest
    from src.services.routing_service import RoutingService
    from src.providers.routing_provider import OSRMProvider
    provider = OSRMProvider()
    service = RoutingService(provider=provider)
    monkeypatch.setattr(provider, "get_routes", lambda request: list(range(request.max_alternatives)))
    for limit in (1, 3, 1):
        request = RouteRequest(origin=(12, 77), destination=(13, 77), max_alternatives=limit)
        assert len(service._get_routes_fast(provider, request)) == limit
