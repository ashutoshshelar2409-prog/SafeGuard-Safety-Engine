"""
Tests for Route Segmentation (#16) and Configurable Safety Weights (#18).
"""

from fastapi.testclient import TestClient

from src.api.app import create_app
from src.processing.route_processing import segment_route_coordinates
from src.providers.mock_routing_provider import MockRoutingProvider
from src.services.safety_engine import SafetyEngine
from src.storage.report_store import ReportStore


def test_segment_route_coordinates_splits_into_subsegments():
    coords = [
        {"latitude": 12.9716, "longitude": 77.5946},
        {"latitude": 12.9816, "longitude": 77.6046},
    ]
    segments = segment_route_coordinates(coords, segment_length_km=0.3)
    assert len(segments) >= 4
    for seg in segments:
        assert len(seg) >= 2
        assert "latitude" in seg[0] and "longitude" in seg[0]


def test_safety_engine_returns_segments_and_respects_custom_weights():
    engine = SafetyEngine(data_dir="data/raw")
    engine.load_data()

    route = {
        "route_id": "seg_test",
        "coordinates": [
            {"latitude": 12.9716, "longitude": 77.5946},
            {"latitude": 12.9780, "longitude": 77.6010},
        ],
    }

    custom = {
        "lighting": 0.60,
        "crime": 0.10,
        "emergency_access": 0.10,
        "infrastructure": 0.10,
        "community": 0.10,
    }
    res = engine.analyze_route(route, custom_weights=custom)
    assert res["weights"] == custom
    assert len(res["segments"]) >= 2
    assert res["weakest_segment"] is not None
    assert res["weakest_segment"]["risk_level"] in ("low", "moderate", "high")


def test_api_accepts_custom_weights_and_rejects_invalid_weights():
    app = create_app(
        report_store=ReportStore(persistence_file=None, seed_file=None),
        routing_provider=MockRoutingProvider(),
        enable_scheduler=False,
    )
    client = TestClient(app)

    # Valid custom weights
    ok_resp = client.post(
        "/api/routes/calculate",
        json={
            "origin": {"latitude": 12.9716, "longitude": 77.5946},
            "destination": {"latitude": 12.9780, "longitude": 77.6010},
            "weights": {
                "lighting": 0.5,
                "crime": 0.2,
                "emergency_access": 0.1,
                "infrastructure": 0.1,
                "community": 0.1,
            },
        },
    )
    assert ok_resp.status_code == 200
    data = ok_resp.json()
    assert data["routes"][0]["weights"]["lighting"] == 0.5
    assert len(data["routes"][0]["segments"]) >= 1

    # Invalid sum (!= 1.0) -> 400
    bad_sum = client.post(
        "/api/routes/calculate",
        json={
            "origin": {"latitude": 12.9716, "longitude": 77.5946},
            "destination": {"latitude": 12.9780, "longitude": 77.6010},
            "weights": {"lighting": 0.9, "crime": 0.9},
        },
    )
    assert bad_sum.status_code == 400

    # Unknown factor -> 400
    bad_key = client.post(
        "/api/routes/compare",
        json={
            "routes": [{
                "route_id": "r1",
                "distance_km": 1.0,
                "duration_minutes": 10,
                "coordinates": [{"latitude": 12.9716, "longitude": 77.5946}, {"latitude": 12.9750, "longitude": 77.5980}],
            }],
            "weights": {"lighting": 0.5, "unknown_factor": 0.5},
        },
    )
    assert bad_key.status_code == 400
