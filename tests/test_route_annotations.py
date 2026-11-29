"""
Unit tests for Route Annotation Service.
"""

import unittest
from src.services.route_annotations import (
    annotate_route,
    annotate_routes,
    _extract_location_hint,
    _pick_best_report,
    _reports_near_route,
    DEFAULT_OBSERVATION,
    ROUTE_LABELS,
)


# -- Reusable fixtures -------------------------------------------------------

ROUTE_COORDS_BANGALORE = [
    {"latitude": 12.9716, "longitude": 77.5946},
    {"latitude": 12.9750, "longitude": 77.5980},
    {"latitude": 12.9780, "longitude": 77.6010},
]

REPORT_BROKEN_LIGHT = {
    "report_id": "rep_001",
    "report_type": "streetlight_failure",
    "latitude": 12.9720,
    "longitude": 77.5950,
    "severity": 2,
    "timestamp": "2026-09-30T12:00:00Z",
    "verified_at": "2026-10-01T20:30:00Z",
    "description": "Broken street lamp near bus stand",
}

REPORT_HARASSMENT = {
    "report_id": "rep_002",
    "report_type": "harassment",
    "latitude": 12.9752,
    "longitude": 77.5982,
    "severity": 4,
    "timestamp": "2026-10-03T22:15:00Z",
    "description": "Catcalling reported near park entrance",
}

REPORT_FAR_AWAY = {
    "report_id": "rep_mum_001",
    "report_type": "harassment",
    "latitude": 19.0376,
    "longitude": 72.8563,
    "severity": 4,
    "timestamp": "2026-10-14T21:45:00Z",
    "description": "Harassment near Dharavi",
}


class TestRouteAnnotations(unittest.TestCase):
    """Core annotation logic."""

    # ----- annotate_route with observations ----------------------------------

    def test_route_with_nearby_lighting_report(self):
        """Route near a broken-light report gets an informative observation."""
        result = annotate_route(
            route_coords=ROUTE_COORDS_BANGALORE,
            community_reports=[REPORT_BROKEN_LIGHT, REPORT_FAR_AWAY],
            route_label="A",
            duration_minutes=9.0,
        )
        self.assertEqual(result["label"], "Route A")
        self.assertEqual(result["duration_text"], "00:09:00")
        self.assertTrue(result["has_observation"])
        self.assertIn("near bus stand", result["observation"])
        self.assertEqual(result["observation_verified_at"], "2026-10-01T20:30:00Z")

    def test_mid_segment_report_and_unknown_verification_date(self):
        from src.processing.route_processing import filter_data_near_route
        start = {"latitude": 0, "longitude": 179.98}
        end = {"latitude": 0, "longitude": -179.98}
        report = dict(REPORT_HARASSMENT, latitude=0, longitude=180)
        for coords in ([start, end], [start, report, end]):
            self.assertEqual(filter_data_near_route(coords, [report]), [report])
            card = annotate_route(coords, [report])
            lighting_card = annotate_route(coords, [], lighting_data=[report])
            self.assertIn("Lighting data available", lighting_card["observation"])
            self.assertTrue(card["has_observation"])
            self.assertIsNone(card["observation_verified_at"])

    def test_route_without_reports_shows_lighting_unknown(self):
        """Route with no nearby reports returns the default fallback."""
        result = annotate_route(
            route_coords=ROUTE_COORDS_BANGALORE,
            community_reports=[REPORT_FAR_AWAY],
            route_label="B",
            duration_minutes=12.0,
        )
        self.assertEqual(result["label"], "Route B")
        self.assertEqual(result["duration_text"], "00:12:00")
        self.assertFalse(result["has_observation"])
        self.assertEqual(result["observation"], DEFAULT_OBSERVATION)
        self.assertIsNone(result["observation_verified_at"])

    def test_route_with_no_reports_at_all(self):
        result = annotate_route(
            route_coords=ROUTE_COORDS_BANGALORE,
            community_reports=[],
            route_label="C",
            duration_minutes=0.0,
        )
        self.assertFalse(result["has_observation"])
        self.assertEqual(result["observation"], DEFAULT_OBSERVATION)
        self.assertEqual(result["duration_text"], "00:00:00")

    def test_condition_report_prioritized_over_harassment(self):
        """Street-condition category should be chosen over non-condition categories."""
        # Both are nearby; street_light should win
        result = annotate_route(
            route_coords=ROUTE_COORDS_BANGALORE,
            community_reports=[REPORT_HARASSMENT, REPORT_BROKEN_LIGHT],
            route_label="A",
            duration_minutes=9.0,
        )
        self.assertIn("near bus stand", result["observation"])

    # ----- annotate_routes (batch) -------------------------------------------

    def test_annotate_routes_labels(self):
        """Each route in a batch gets a sequential label (A, B, …)."""

        class FakeEvaluatedRoute:
            def __init__(self, coords, dur):
                self.route = type("R", (), {"coordinates": coords})()
                self.duration_minutes = dur

        routes = [
            FakeEvaluatedRoute(ROUTE_COORDS_BANGALORE, 9),
            FakeEvaluatedRoute(ROUTE_COORDS_BANGALORE, 12),
        ]
        annotations = annotate_routes(routes, [REPORT_BROKEN_LIGHT])
        self.assertEqual(annotations[0]["label"], "Route A")
        self.assertEqual(annotations[1]["label"], "Route B")
        # Attribute also stashed on the objects
        self.assertIsNotNone(routes[0].street_observation)

    # ----- _extract_location_hint -------------------------------------------

    def test_extract_near_hint(self):
        hint = _extract_location_hint("Broken street lamp near bus stand")
        self.assertIn("near bus stand", hint)

    def test_extract_on_hint(self):
        hint = _extract_location_hint("Large pothole on Hadapsar main road causing accidents")
        self.assertIn("on Hadapsar main road", hint)

    def test_extract_no_hint(self):
        hint = _extract_location_hint("Something with no location keyword")
        self.assertEqual(hint, "")

    # ----- _pick_best_report ------------------------------------------------

    def test_pick_best_prefers_condition(self):
        nearby = [
            (REPORT_HARASSMENT, 0.1),
            (REPORT_BROKEN_LIGHT, 0.2),
        ]
        best = _pick_best_report(nearby)
        self.assertEqual(best["report_id"], "rep_001")

    def test_pick_best_falls_back_to_nearest(self):
        nearby = [(REPORT_HARASSMENT, 0.1)]
        best = _pick_best_report(nearby)
        self.assertEqual(best["report_id"], "rep_002")

    def test_pick_best_empty_returns_none(self):
        self.assertIsNone(_pick_best_report([]))


class TestEvaluatedRouteDictIncludesObservation(unittest.TestCase):
    """Verify that EvaluatedRoute.to_dict() includes street_observation when set."""

    def test_to_dict_includes_observation(self):
        from src.models.route import Route
        from src.models.route_request import EvaluatedRoute

        route = Route(
            route_id="test_1",
            distance_km=1.5,
            duration_minutes=9.0,
            coordinates=ROUTE_COORDS_BANGALORE,
        )
        ev = EvaluatedRoute(
            route=route,
            safety_score=72.0,
            breakdown={"lighting": 60},
            weights={"lighting": 0.3},
        )
        ev.street_observation = {
            "label": "Route A",
            "duration_text": "9 min",
            "observation": "Broken light verified near bus stand",
            "observation_verified_at": "2026-10-01T20:30:00Z",
            "has_observation": True,
        }
        d = ev.to_dict()
        self.assertIn("street_observation", d)
        self.assertEqual(d["street_observation"]["label"], "Route A")

    def test_to_dict_omits_observation_when_none(self):
        from src.models.route import Route
        from src.models.route_request import EvaluatedRoute

        route = Route(
            route_id="test_2",
            distance_km=2.0,
            duration_minutes=12.0,
            coordinates=ROUTE_COORDS_BANGALORE,
        )
        ev = EvaluatedRoute(
            route=route,
            safety_score=65.0,
            breakdown={},
            weights={},
        )
        d = ev.to_dict()
        self.assertNotIn("street_observation", d)


if __name__ == "__main__":
    unittest.main()
