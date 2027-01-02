"""
Unit and Integration Tests for RoutingService orchestrator (Member 2).
"""

import unittest
from src.models.route import Route
from src.models.route_request import Coordinate, RouteRequest
from src.providers.routing_provider import MockRoutingProvider
from src.services.safety_engine_adapter import SafetyEngineAdapter
from src.services.routing_service import RoutingService


class TestRoutingService(unittest.TestCase):

    def setUp(self):
        self.origin = Coordinate(12.9716, 77.5946)
        self.destination = Coordinate(12.9850, 77.6100)
        self.request = RouteRequest(origin=self.origin, destination=self.destination)

        # Define 2 test routes
        # Route 1: Faster (10 min), passes through higher crime area
        route1 = Route(
            route_id="route_1",
            distance_km=2.8,
            duration_minutes=10.0,
            coordinates=[
                {"latitude": 12.9716, "longitude": 77.5946},
                {"latitude": 12.9780, "longitude": 77.6010},
                {"latitude": 12.9850, "longitude": 77.6100}
            ]
        )
        # Route 2: Slower (16 min), avoids downtown
        route2 = Route(
            route_id="route_2",
            distance_km=3.9,
            duration_minutes=16.0,
            coordinates=[
                {"latitude": 12.9716, "longitude": 77.5946},
                {"latitude": 12.9700, "longitude": 77.5900},
                {"latitude": 12.9850, "longitude": 77.6100}
            ]
        )

        self.mock_provider = MockRoutingProvider(routes_to_return=[route1, route2])
        self.adapter = SafetyEngineAdapter(data_dir="data/raw")
        self.service = RoutingService(provider=self.mock_provider, adapter=self.adapter)

    def test_calculate_routes_end_to_end(self):
        result = self.service.calculate_routes(self.request, preferred_ranking="balanced")

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["total_routes_found"], 2)
        self.assertIn("recommendations", result)
        self.assertIn("fastest_route_id", result["recommendations"])
        self.assertIn("safest_route_id", result["recommendations"])
        self.assertIn("balanced_route_id", result["recommendations"])

        routes = result["routes"]
        self.assertEqual(len(routes), 2)
        for r in routes:
            self.assertIn("route_id", r)
            self.assertIn("safety_score", r)
            self.assertIn("breakdown", r)
            self.assertIn("rankings", r)
            self.assertIn("coordinates", r)
            self.assertTrue(0.0 <= r["safety_score"] <= 100.0)

    def test_calculate_routes_fastest_preference(self):
        result = self.service.calculate_routes(self.request, preferred_ranking="fastest")
        # Route 1 should be first because it is 10 min vs 16 min
        self.assertEqual(result["routes"][0]["route_id"], "route_1")

    def test_compare_custom_routes(self):
        custom_routes = [
            {
                "route_id": "custom_1",
                "distance_km": 2.0,
                "duration_minutes": 7.0,
                "coordinates": [{"latitude": 12.9716, "longitude": 77.5946}]
            },
            {
                "route_id": "custom_2",
                "distance_km": 4.0,
                "duration_minutes": 14.0,
                "coordinates": [{"latitude": 12.9850, "longitude": 77.6100}]
            }
        ]

        result = self.service.compare_custom_routes(custom_routes)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["total_routes_evaluated"], 2)

    def test_bbox_prefilter_and_downsampling_preserve_results(self):
        from src.processing.route_processing import downsample_coordinates, filter_data_near_route
        import pandas as pd

        dense = [{"latitude": 12.97 + i * 0.0002, "longitude": 77.59 + i * 0.0002} for i in range(250)]
        reduced = downsample_coordinates(dense, max_points=80)
        self.assertLessEqual(len(reduced), 80)
        self.assertEqual(reduced[0], dense[0])
        self.assertEqual(reduced[-1], dense[-1])

        df = pd.DataFrame([
            {"latitude": 12.9710, "longitude": 77.5910},  # near route
            {"latitude": 13.5000, "longitude": 78.2000},  # far away (must be excluded by bbox)
        ])
        near = filter_data_near_route(reduced, df, radius_km=1.0)
        self.assertEqual(len(near), 1)
        self.assertAlmostEqual(float(near.iloc[0]["latitude"]), 12.9710)

    def test_single_reports_provider_call_per_calculate(self):
        from src.services.safety_engine import SafetyEngine
        calls = {"n": 0}

        def counting_provider():
            calls["n"] += 1
            return []

        engine = SafetyEngine(data_dir="data/raw", community_reports_provider=counting_provider)
        svc = RoutingService(provider=self.mock_provider, adapter=SafetyEngineAdapter(engine=engine, data_dir="data/raw"))
        svc.calculate_routes(self.request, preferred_ranking="safest")
        self.assertEqual(calls["n"], 1)


if __name__ == "__main__":
    unittest.main()
