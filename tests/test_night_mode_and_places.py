"""
Tests for night-mode safety weighting, nearest help spots, places search,
and presets endpoints supporting the SafeGuard frontend.
"""

import json
import unittest
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from src.api.app import create_app
from src.config.weights import FACTOR_WEIGHTS, NIGHT_FACTOR_WEIGHTS, get_weights
from src.models.route import Route
from src.providers.routing_provider import MockRoutingProvider
from src.services.places_service import get_presets, search_places
from src.services.route_annotations import annotate_route, find_nearest_help_spot
from src.services.routing_service import RoutingService
from src.services.safety_engine import SafetyEngine
from src.services.safety_engine_adapter import SafetyEngineAdapter


class TestNightModeAndPlaces(unittest.TestCase):
    def test_night_weights_sum_to_one_and_boost_lighting(self):
        self.assertAlmostEqual(sum(NIGHT_FACTOR_WEIGHTS.values()), 1.0, places=5)
        self.assertGreater(NIGHT_FACTOR_WEIGHTS["lighting"], FACTOR_WEIGHTS["lighting"])
        self.assertGreater(NIGHT_FACTOR_WEIGHTS["emergency_access"], FACTOR_WEIGHTS["emergency_access"])
        self.assertEqual(get_weights(False), FACTOR_WEIGHTS)
        self.assertEqual(get_weights(True), NIGHT_FACTOR_WEIGHTS)

    def test_safety_engine_respects_night_mode(self):
        engine = SafetyEngine(data_dir="data/raw")
        engine.load_data()
        route = Route(
            route_id="night_test",
            distance_km=1.2,
            duration_minutes=15.0,
            coordinates=[
                {"latitude": 12.9716, "longitude": 77.5946},
                {"latitude": 12.9780, "longitude": 77.6010},
            ],
        )
        day_res = engine.analyze_route(route, night_mode=False)
        night_res = engine.analyze_route(route, night_mode=True)

        self.assertFalse(day_res["night_mode"])
        self.assertTrue(night_res["night_mode"])
        self.assertEqual(day_res["weights"], FACTOR_WEIGHTS)
        self.assertEqual(night_res["weights"], NIGHT_FACTOR_WEIGHTS)

    def test_nearest_help_spot_and_walking_duration(self):
        coords = [
            {"latitude": 12.9716, "longitude": 77.5946},
            {"latitude": 12.9780, "longitude": 77.6010},
        ]
        emergency = [
            {"name": "Central Police Station", "type": "police", "latitude": 12.9725, "longitude": 77.5955},
            {"name": "Far Hospital", "type": "hospital", "latitude": 18.5196, "longitude": 73.8553},
        ]
        spot = find_nearest_help_spot(coords, emergency)
        self.assertIsNotNone(spot)
        self.assertEqual(spot["name"], "Central Police Station")
        self.assertEqual(spot["type"], "police")
        self.assertIn("Central Police Station", spot["label"])

        card = annotate_route(
            route_coords=coords,
            community_reports=[],
            distance_km=0.96,
            duration_minutes=62 + 3 / 60,
            walking=True,
            emergency_data=emergency,
        )
        self.assertEqual(card["walking_minutes"], 62 + 3 / 60)
        self.assertEqual(card["walking_duration_text"], "01:02:03")
        self.assertEqual(card["nearest_help_spot"]["name"], "Central Police Station")

    def test_places_search_and_presets(self):
        matches = search_places("University", allow_remote=False)
        self.assertTrue(any("University" in p["name"] for p in matches))

        presets = get_presets()
        self.assertGreaterEqual(len(presets), 3)
        self.assertIn("origin", presets[0])
        self.assertIn("destination", presets[0])
        self.assertIn("fallback_routes", presets[0])

    def test_api_places_and_night_mode_validation(self):
        route = Route(
            route_id="r_night_1",
            distance_km=1.0,
            duration_minutes=4.0,
            coordinates=[
                {"latitude": 12.9716, "longitude": 77.5946},
                {"latitude": 12.9780, "longitude": 77.6010},
            ],
        )
        service = RoutingService(
            provider=MockRoutingProvider(routes_to_return=[route]),
            adapter=SafetyEngineAdapter(data_dir="data/raw"),
        )
        client = TestClient(create_app(routing_service=service, enable_scheduler=False))

        # GET /api/places/search
        resp = client.get("/api/places/search?q=Market&remote=0")
        self.assertEqual(resp.status_code, 200)
        search_payload = resp.json()
        self.assertGreaterEqual(search_payload["count"], 1)

        # GET /api/places/presets
        resp2 = client.get("/api/places/presets")
        self.assertEqual(resp2.status_code, 200)
        presets_payload = resp2.json()
        self.assertGreaterEqual(presets_payload["count"], 3)

        # POST /api/routes/calculate with night_mode=True
        resp3 = client.post(
            "/api/routes/calculate",
            json={
                "origin": {"latitude": 12.9716, "longitude": 77.5946},
                "destination": {"latitude": 12.9780, "longitude": 77.6010},
                "night_mode": True,
            },
        )
        self.assertEqual(resp3.status_code, 200)
        calc_payload = resp3.json()
        self.assertTrue(calc_payload["query"]["night_mode"])
        self.assertIn("nearest_help_spot", calc_payload["routes"][0]["street_observation"])

    def test_static_frontend_index_served(self):
        client = TestClient(create_app(enable_scheduler=False))
        resp = client.get("/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("SafeGuard", resp.text)

    def test_admin_spa_route_and_check_endpoint(self):
        import os

        client = TestClient(create_app(enable_scheduler=False))

        # 1. GET /admin serves SPA index.html
        resp = client.get("/admin")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("SafeGuard", resp.text)

        # 2. GET /api/admin/check enforces X-Admin-Key
        orig_key = os.environ.get("SAFEGUARD_ADMIN_KEY")
        orig_dev = os.environ.get("SAFEGUARD_ALLOW_INSECURE_ADMIN")
        try:
            os.environ["SAFEGUARD_ADMIN_KEY"] = "secret-mod-key"
            os.environ.pop("SAFEGUARD_ALLOW_INSECURE_ADMIN", None)

            # Wrong key -> 401
            r_bad = client.get("/api/admin/check", headers={"X-Admin-Key": "wrong"})
            self.assertEqual(r_bad.status_code, 401)

            # Matching key -> 200 authorized
            r_ok = client.get("/api/admin/check", headers={"X-Admin-Key": "secret-mod-key"})
            self.assertEqual(r_ok.status_code, 200)
            self.assertTrue(r_ok.json()["authorized"])
        finally:
            if orig_key is None:
                os.environ.pop("SAFEGUARD_ADMIN_KEY", None)
            else:
                os.environ["SAFEGUARD_ADMIN_KEY"] = orig_key
            if orig_dev is None:
                os.environ.pop("SAFEGUARD_ALLOW_INSECURE_ADMIN", None)
            else:
                os.environ["SAFEGUARD_ALLOW_INSECURE_ADMIN"] = orig_dev


if __name__ == "__main__":
    unittest.main()
