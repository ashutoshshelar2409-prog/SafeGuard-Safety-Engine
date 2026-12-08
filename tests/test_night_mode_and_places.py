"""
Tests for night-mode safety weighting, nearest help spots, places search,
and presets endpoints supporting the SafeGuard frontend.
"""

import json
import unittest
from unittest.mock import MagicMock

from src.api.server import SafeGuardRequestHandler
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
        for result, base in [(day_res, FACTOR_WEIGHTS), (night_res, NIGHT_FACTOR_WEIGHTS)]:
            observed = result["data_availability"]
            total = sum(weight for factor, weight in base.items() if observed[factor])
            for factor, weight in result["weights"].items():
                self.assertAlmostEqual(weight, base[factor] / total if observed[factor] else 0)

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

    def test_places_search_has_no_synthetic_seed_data(self):
        matches = search_places("University", allow_remote=False)
        self.assertEqual(matches, [])
        presets = get_presets()
        self.assertEqual(presets, [])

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
        SafeGuardRequestHandler.routing_service = service

        # GET /api/places/search
        handler = SafeGuardRequestHandler.__new__(SafeGuardRequestHandler)
        handler.command = "GET"
        handler.path = "/api/places/search?q=Market&remote=0"
        handler.request_version = "HTTP/1.1"
        handler.headers = {}
        handler.wfile = __import__("io").BytesIO()
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        handler.send_response.assert_called_with(200)
        search_payload = json.loads(handler.wfile.getvalue().decode("utf-8"))
        self.assertEqual(search_payload["count"], 0)

        # GET /api/places/presets
        handler2 = SafeGuardRequestHandler.__new__(SafeGuardRequestHandler)
        handler2.command = "GET"
        handler2.path = "/api/places/presets"
        handler2.request_version = "HTTP/1.1"
        handler2.headers = {}
        handler2.wfile = __import__("io").BytesIO()
        handler2.send_response = MagicMock()
        handler2.send_header = MagicMock()
        handler2.end_headers = MagicMock()
        handler2.do_GET()
        handler2.send_response.assert_called_with(200)
        presets_payload = json.loads(handler2.wfile.getvalue().decode("utf-8"))
        self.assertEqual(presets_payload["count"], 0)

        # POST /api/routes/calculate with night_mode=True
        body_bytes = json.dumps({
            "origin": {"latitude": 12.9716, "longitude": 77.5946},
            "destination": {"latitude": 12.9780, "longitude": 77.6010},
            "night_mode": True,
        }).encode("utf-8")
        handler3 = SafeGuardRequestHandler.__new__(SafeGuardRequestHandler)
        handler3.command = "POST"
        handler3.path = "/api/routes/calculate"
        handler3.request_version = "HTTP/1.1"
        handler3.headers = {"Content-Length": str(len(body_bytes)), "Content-Type": "application/json"}
        handler3.rfile = __import__("io").BytesIO(body_bytes)
        handler3.wfile = __import__("io").BytesIO()
        handler3.send_response = MagicMock()
        handler3.send_header = MagicMock()
        handler3.end_headers = MagicMock()
        handler3.do_POST()
        handler3.send_response.assert_called_with(200)
        calc_payload = json.loads(handler3.wfile.getvalue().decode("utf-8"))
        self.assertTrue(calc_payload["query"]["night_mode"])
        self.assertIn("nearest_help_spot", calc_payload["routes"][0]["street_observation"])

    def test_static_frontend_index_served(self):
        handler = SafeGuardRequestHandler.__new__(SafeGuardRequestHandler)
        handler.command = "GET"
        handler.path = "/"
        handler.request_version = "HTTP/1.1"
        handler.headers = {}
        handler.wfile = __import__("io").BytesIO()
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        handler.send_response.assert_called_with(200)
        body = handler.wfile.getvalue().decode("utf-8")
        self.assertIn("SafeGuard", body)

    def test_admin_spa_route_and_check_endpoint(self):
        import os

        # 1. GET /admin serves SPA index.html
        handler = SafeGuardRequestHandler.__new__(SafeGuardRequestHandler)
        handler.command = "GET"
        handler.path = "/admin"
        handler.request_version = "HTTP/1.1"
        handler.headers = {}
        handler.wfile = __import__("io").BytesIO()
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        handler.send_response.assert_called_with(200)
        self.assertIn("SafeGuard", handler.wfile.getvalue().decode("utf-8"))

        # 2. GET /api/admin/check enforces X-Admin-Key
        orig_key = os.environ.get("SAFEGUARD_ADMIN_KEY")
        orig_dev = os.environ.get("SAFEGUARD_ALLOW_INSECURE_ADMIN")
        try:
            os.environ["SAFEGUARD_ADMIN_KEY"] = "secret-mod-key"
            os.environ.pop("SAFEGUARD_ALLOW_INSECURE_ADMIN", None)

            # Wrong key -> 401
            h_bad = SafeGuardRequestHandler.__new__(SafeGuardRequestHandler)
            h_bad.command = "GET"
            h_bad.path = "/api/admin/check"
            h_bad.request_version = "HTTP/1.1"
            h_bad.headers = {"X-Admin-Key": "wrong"}
            h_bad.wfile = __import__("io").BytesIO()
            h_bad.send_response = MagicMock()
            h_bad.send_header = MagicMock()
            h_bad.end_headers = MagicMock()
            h_bad.do_GET()
            h_bad.send_response.assert_called_with(401)

            # Matching key -> 200 authorized
            h_ok = SafeGuardRequestHandler.__new__(SafeGuardRequestHandler)
            h_ok.command = "GET"
            h_ok.path = "/api/admin/check"
            h_ok.request_version = "HTTP/1.1"
            h_ok.headers = {"X-Admin-Key": "secret-mod-key"}
            h_ok.wfile = __import__("io").BytesIO()
            h_ok.send_response = MagicMock()
            h_ok.send_header = MagicMock()
            h_ok.end_headers = MagicMock()
            h_ok.do_GET()
            h_ok.send_response.assert_called_with(200)
            ok_payload = json.loads(h_ok.wfile.getvalue().decode("utf-8"))
            self.assertTrue(ok_payload["authorized"])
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
