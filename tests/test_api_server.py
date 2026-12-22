"""
Integration and unit tests for SafeGuard FastAPI Server.
Covers routing endpoints, error handling, CORS, security headers, body limits,
and admin-key authorization.
"""

import os
import unittest
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from src.api.app import create_app
from src.providers.mock_routing_provider import MockRoutingProvider
from src.providers.routing_provider import (
    NoRouteFoundError,
    RoutingConnectionError,
    RoutingError,
)
from src.services.routing_service import RoutingService
from src.services.safety_engine_adapter import (
    SafetyEngineAdapter,
    SafetyEngineIntegrationError,
)
from src.storage.report_store import ReportStore


class TestAPIServer(unittest.TestCase):

    def setUp(self):
        self.provider = MockRoutingProvider()
        self.adapter = SafetyEngineAdapter(data_dir="data/raw")
        self.service = RoutingService(provider=self.provider, adapter=self.adapter)
        self.app = create_app(
            report_store=ReportStore(persistence_file=None, seed_file=None),
            routing_service=self.service,
            enable_scheduler=False,
        )
        self.client = TestClient(self.app)

    def test_health_check_get(self):
        resp = self.client.get("/api/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["status"], "healthy")
        self.assertEqual(data["framework"], "FastAPI")
        self.assertEqual(data["modules"]["routing"], "active")

    def test_health_check_alias_get(self):
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "healthy")

    def test_health_check_post_method_not_allowed(self):
        resp = self.client.post("/api/health", json={})
        self.assertEqual(resp.status_code, 405)
        self.assertEqual(resp.json()["status"], "error")

    def test_calculate_get_method_not_allowed(self):
        resp = self.client.get("/api/routes/calculate")
        self.assertEqual(resp.status_code, 405)
        self.assertEqual(resp.json()["status"], "error")

    def test_compare_get_method_not_allowed(self):
        resp = self.client.get("/api/routes/compare")
        self.assertEqual(resp.status_code, 405)
        self.assertEqual(resp.json()["status"], "error")

    def test_cors_options_allows_local_frontend_origin(self):
        resp = self.client.options(
            "/api/routes/calculate",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("access-control-allow-origin"), "http://localhost:5173")

    def test_cors_options_does_not_allow_unknown_origin(self):
        resp = self.client.options(
            "/api/routes/calculate",
            headers={
                "Origin": "https://evil.example.com",
                "Access-Control-Request-Method": "POST",
            },
        )
        self.assertIsNone(resp.headers.get("access-control-allow-origin"))

    def test_calculate_routes_post(self):
        payload = {
            "origin": {"latitude": 12.9716, "longitude": 77.5946},
            "destination": {"latitude": 12.9850, "longitude": 77.6100},
            "profile": "driving",
            "alternatives": True,
            "preferred_ranking": "safest",
        }
        resp = self.client.post("/api/routes/calculate", json=payload)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["status"], "success")
        self.assertGreaterEqual(len(data["routes"]), 1)

    def test_compare_with_no_coverage_keeps_only_fastest(self):
        route = {
            "route_id": "remote",
            "duration_minutes": 8,
            "distance_km": 2,
            "coordinates": [{"latitude": 0, "longitude": 0}],
        }
        resp = self.client.post("/api/routes/compare", json={"routes": [route]})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["recommendations"], {
            "fastest_route_id": "remote", "safest_route_id": None, "balanced_route_id": None
        })
        item = data["routes"][0]
        self.assertEqual(item["tags"], ["fastest"])
        self.assertIsNone(item["rankings"]["balanced_score"])
        self.assertIn("Insufficient", item["message"])

    def test_calculate_routes_post_trailing_slash(self):
        payload = {
            "origin": {"latitude": 12.9716, "longitude": 77.5946},
            "destination": {"latitude": 12.9850, "longitude": 77.6100},
        }
        resp = self.client.post("/api/routes/calculate/", json=payload)
        self.assertEqual(resp.status_code, 200)

    def test_calculate_routes_post_without_api_prefix(self):
        payload = {
            "origin": {"latitude": 12.9716, "longitude": 77.5946},
            "destination": {"latitude": 12.9850, "longitude": 77.6100},
        }
        resp = self.client.post("/routes/calculate", json=payload)
        self.assertEqual(resp.status_code, 200)

    def test_compare_routes_post(self):
        payload = {
            "routes": [
                {"route_id": "r1", "distance_km": 1.0, "duration_minutes": 12, "coordinates": [{"latitude": 12.9716, "longitude": 77.5946}, {"latitude": 12.9750, "longitude": 77.5980}]},
                {"route_id": "r2", "distance_km": 1.2, "duration_minutes": 15, "coordinates": [{"latitude": 12.9716, "longitude": 77.5946}, {"latitude": 12.9800, "longitude": 77.6000}]},
            ],
            "preferred_ranking": "balanced",
        }
        resp = self.client.post("/api/routes/compare", json=payload)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["total_routes_evaluated"], 2)

    def test_compare_routes_invalid_empty_routes(self):
        resp = self.client.post("/api/routes/compare", json={"routes": []})
        self.assertEqual(resp.status_code, 400)

    def test_calculate_rejects_excessive_max_alternatives(self):
        resp = self.client.post(
            "/api/routes/calculate",
            json={
                "origin": {"latitude": 12.9716, "longitude": 77.5946},
                "destination": {"latitude": 12.9850, "longitude": 77.6100},
                "max_alternatives": 99,
            },
        )
        self.assertEqual(resp.status_code, 400)

    def test_compare_rejects_route_with_too_many_coordinates(self):
        too_many = [{"latitude": 12.97, "longitude": 77.59}] * 501
        resp = self.client.post(
            "/api/routes/compare",
            json={"routes": [{"route_id": "r1", "distance_km": 1.0, "duration_minutes": 10, "coordinates": too_many}]},
        )
        self.assertEqual(resp.status_code, 400)

    def test_calculate_routes_invalid_body_missing_destination(self):
        resp = self.client.post("/api/routes/calculate", json={"origin": {"latitude": 12.97, "longitude": 77.59}})
        self.assertEqual(resp.status_code, 400)

    def test_calculate_routes_invalid_coordinates(self):
        resp = self.client.post(
            "/api/routes/calculate",
            json={"origin": {"latitude": 95.0, "longitude": 77.59}, "destination": {"latitude": 12.98, "longitude": 77.61}},
        )
        self.assertEqual(resp.status_code, 400)

    def test_calculate_routes_empty_payload(self):
        resp = self.client.post("/api/routes/calculate", content=b"", headers={"Content-Type": "application/json"})
        self.assertEqual(resp.status_code, 400)

    def test_calculate_routes_malformed_json(self):
        resp = self.client.post("/api/routes/calculate", content=b"{not json", headers={"Content-Type": "application/json"})
        self.assertEqual(resp.status_code, 400)

    def test_json_body_rejects_wrong_content_type(self):
        resp = self.client.post("/api/routes/calculate", content=b'{"a":1}', headers={"Content-Type": "text/plain"})
        self.assertEqual(resp.status_code, 415)

    def test_json_body_rejects_oversized_content_length(self):
        oversized = b"{" + b" " * (100 * 1024 + 5) + b"}"
        resp = self.client.post("/api/routes/calculate", content=oversized, headers={"Content-Type": "application/json"})
        self.assertEqual(resp.status_code, 413)

    def test_error_response_has_security_headers(self):
        resp = self.client.get("/api/routes/calculate")
        self.assertEqual(resp.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(resp.headers.get("referrer-policy"), "no-referrer")
        self.assertEqual(resp.headers.get("cache-control"), "no-store")

    def test_not_found_endpoint_get(self):
        resp = self.client.get("/api/does/not/exist")
        self.assertEqual(resp.status_code, 404)

    def test_not_found_endpoint_post(self):
        resp = self.client.post("/api/does/not/exist", json={})
        self.assertEqual(resp.status_code, 404)

    def test_unsupported_methods_put_delete(self):
        self.assertEqual(self.client.put("/api/routes/calculate", json={}).status_code, 405)
        self.assertEqual(self.client.delete("/api/routes/calculate").status_code, 405)

    def _with_mock_service(self, exc):
        mock_svc = MagicMock()
        mock_svc.calculate_routes.side_effect = exc
        app = create_app(
            report_store=ReportStore(persistence_file=None, seed_file=None),
            routing_service=mock_svc,
            enable_scheduler=False,
        )
        return TestClient(app, raise_server_exceptions=False)

    def test_provider_no_route_error_returns_404(self):
        c = self._with_mock_service(NoRouteFoundError("none"))
        resp = c.post("/api/routes/calculate", json={"origin": {"latitude": 12, "longitude": 77}, "destination": {"latitude": 13, "longitude": 78}})
        self.assertEqual(resp.status_code, 404)

    def test_provider_connection_error_returns_503(self):
        c = self._with_mock_service(RoutingConnectionError("down"))
        resp = c.post("/api/routes/calculate", json={"origin": {"latitude": 12, "longitude": 77}, "destination": {"latitude": 13, "longitude": 78}})
        self.assertEqual(resp.status_code, 503)

    def test_provider_api_error_returns_502(self):
        c = self._with_mock_service(RoutingError("bad gateway"))
        resp = c.post("/api/routes/calculate", json={"origin": {"latitude": 12, "longitude": 77}, "destination": {"latitude": 13, "longitude": 78}})
        self.assertEqual(resp.status_code, 502)

    def test_safety_adapter_error_returns_500(self):
        c = self._with_mock_service(SafetyEngineIntegrationError("broken"))
        resp = c.post("/api/routes/calculate", json={"origin": {"latitude": 12, "longitude": 77}, "destination": {"latitude": 13, "longitude": 78}})
        self.assertEqual(resp.status_code, 500)


class TestAPIServerLiveSocketIntegration(unittest.TestCase):
    """End-to-end FastAPI TestClient verification of core endpoints."""

    @classmethod
    def setUpClass(cls):
        service = RoutingService(provider=MockRoutingProvider(), adapter=SafetyEngineAdapter(data_dir="data/raw"))
        app = create_app(
            report_store=ReportStore(persistence_file=None, seed_file=None),
            routing_service=service,
            enable_scheduler=False,
        )
        cls.client = TestClient(app)

    def test_live_socket_health_endpoint(self):
        resp = self.client.get("/api/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "healthy")

    def test_live_socket_get_on_calculate_returns_405(self):
        resp = self.client.get("/api/routes/calculate")
        self.assertEqual(resp.status_code, 405)

    def test_live_socket_post_calculate_returns_200(self):
        resp = self.client.post(
            "/api/routes/calculate",
            json={
                "origin": {"latitude": 12.9716, "longitude": 77.5946},
                "destination": {"latitude": 12.9850, "longitude": 77.6100},
                "profile": "driving",
                "alternatives": True,
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["status"], "success")


class TestAdminKey(unittest.TestCase):
    """Admin-key checks for moderator endpoints (fail-closed)."""

    def setUp(self):
        self._orig_key = os.environ.get("SAFEGUARD_ADMIN_KEY")
        self._orig_dev = os.environ.get("SAFEGUARD_ALLOW_INSECURE_ADMIN")
        os.environ.pop("SAFEGUARD_ADMIN_KEY", None)
        os.environ.pop("SAFEGUARD_ALLOW_INSECURE_ADMIN", None)
        self.client = TestClient(
            create_app(
                report_store=ReportStore(persistence_file=None, seed_file=None),
                routing_provider=MockRoutingProvider(),
                enable_scheduler=False,
            )
        )

    def tearDown(self):
        if self._orig_key is None:
            os.environ.pop("SAFEGUARD_ADMIN_KEY", None)
        else:
            os.environ["SAFEGUARD_ADMIN_KEY"] = self._orig_key
        if self._orig_dev is None:
            os.environ.pop("SAFEGUARD_ALLOW_INSECURE_ADMIN", None)
        else:
            os.environ["SAFEGUARD_ALLOW_INSECURE_ADMIN"] = self._orig_dev

    def test_no_key_set_returns_503(self):
        self.assertEqual(self.client.get("/api/admin/check").status_code, 503)

    def test_placeholder_key_returns_503(self):
        os.environ["SAFEGUARD_ADMIN_KEY"] = "replace-with-random-64-char-hex-string"
        self.assertEqual(self.client.get("/api/admin/check", headers={"X-Admin-Key": "replace-with-random-64-char-hex-string"}).status_code, 503)

    def test_wrong_key_returns_401(self):
        os.environ["SAFEGUARD_ADMIN_KEY"] = "real-secret-key"
        self.assertEqual(self.client.get("/api/admin/check", headers={"X-Admin-Key": "wrong"}).status_code, 401)

    def test_correct_key_returns_true(self):
        os.environ["SAFEGUARD_ADMIN_KEY"] = "real-secret-key"
        resp = self.client.get("/api/admin/check", headers={"X-Admin-Key": "real-secret-key"})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["authorized"])

    def test_dev_flag_allows_access_with_no_key(self):
        os.environ["SAFEGUARD_ALLOW_INSECURE_ADMIN"] = "1"
        resp = self.client.get("/api/admin/check")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["authorized"])


if __name__ == "__main__":
    unittest.main()
