"""
Unit tests for Verification Event Service.
"""

import unittest
from src.models.community_report import CommunityReport, ReviewStatus, IncidentCategory
from src.services.verification_events import (
    build_verification_event,
    VerificationEvent,
    _build_summary,
)


class TestBuildSummary(unittest.TestCase):
    """Test the human-readable one-liner generator."""

    def test_verified_lighting(self):
        msg = _build_summary("lighting issue", "near the gate", ReviewStatus.PENDING, ReviewStatus.VERIFIED)
        self.assertEqual(msg, "New verified lighting issue near the gate")

    def test_verified_no_location(self):
        msg = _build_summary("road hazard report", "", ReviewStatus.PENDING, ReviewStatus.VERIFIED)
        self.assertEqual(msg, "New verified road hazard report")

    def test_rejected(self):
        msg = _build_summary("safety concern", "near park entrance", ReviewStatus.PENDING, ReviewStatus.REJECTED)
        self.assertEqual(msg, "Safety concern near park entrance was rejected")

    def test_duplicate(self):
        msg = _build_summary("suspicious activity report", "near Kothrud bus depot",
                             ReviewStatus.PENDING, ReviewStatus.DUPLICATE)
        self.assertEqual(msg, "Suspicious activity report near Kothrud bus depot marked as duplicate")

    def test_set_back_to_pending(self):
        msg = _build_summary("lighting issue", "near bus stand", ReviewStatus.VERIFIED, ReviewStatus.PENDING)
        self.assertEqual(msg, "Lighting issue near bus stand set back to pending review")


class TestBuildVerificationEvent(unittest.TestCase):
    """Test the full event builder with real CommunityReport objects."""

    def _make_report(self, **kwargs):
        defaults = {
            "report_id": "rep_test_001",
            "description": "Broken street lamp near bus stand",
            "category": IncidentCategory.POOR_LIGHTING.value,
            "latitude": 12.9720,
            "longitude": 77.5950,
            "submission_timestamp": "2026-10-01T20:30:00Z",
        }
        defaults.update(kwargs)
        return CommunityReport(**defaults)

    def test_verified_event_fields(self):
        report = self._make_report()
        event = build_verification_event(report, ReviewStatus.PENDING, ReviewStatus.VERIFIED)

        self.assertIsInstance(event, VerificationEvent)
        self.assertEqual(event.report_id, "rep_test_001")
        self.assertEqual(event.previous_status, "pending")
        self.assertEqual(event.new_status, "verified")
        self.assertEqual(event.category, "poor_lighting")
        self.assertEqual(event.category_label, "Poor lighting")
        self.assertTrue(event.is_newly_verified)
        self.assertIn("near bus stand", event.location_hint)
        self.assertIn("New verified lighting issue", event.summary)
        self.assertIn("near bus stand", event.summary)
        self.assertEqual(event.report_time, "2026-10-01T20:30:00Z")

    def test_rejected_event(self):
        report = self._make_report(
            description="Catcalling reported near park entrance",
            category=IncidentCategory.HARASSMENT.value,
        )
        event = build_verification_event(report, ReviewStatus.PENDING, ReviewStatus.REJECTED)

        self.assertFalse(event.is_newly_verified)
        self.assertIn("was rejected", event.summary)
        self.assertIn("near park entrance", event.summary)

    def test_duplicate_event(self):
        report = self._make_report(
            description="Suspicious individuals loitering near Kothrud bus depot",
            category=IncidentCategory.SUSPICIOUS_ACTIVITY.value,
        )
        event = build_verification_event(report, ReviewStatus.PENDING, ReviewStatus.DUPLICATE)

        self.assertFalse(event.is_newly_verified)
        self.assertIn("marked as duplicate", event.summary)

    def test_no_location_hint(self):
        report = self._make_report(description="Deep pothole causing accidents")
        event = build_verification_event(report, ReviewStatus.PENDING, ReviewStatus.VERIFIED)

        self.assertEqual(event.location_hint, "")
        # Summary should still be readable
        self.assertEqual(event.summary, "New verified lighting issue")

    def test_to_dict_has_no_private_fields(self):
        """Serialized event must not leak reporter identity."""
        report = self._make_report()
        report.metadata = {"reporter_ip": "192.168.1.1", "device": "iPhone"}
        event = build_verification_event(report, ReviewStatus.PENDING, ReviewStatus.VERIFIED)
        d = event.to_dict()

        # Must NOT contain any private metadata
        self.assertNotIn("reporter_ip", str(d))
        self.assertNotIn("device", str(d))
        self.assertNotIn("192.168", str(d))
        self.assertNotIn("iPhone", str(d))

        # Must contain expected public fields
        self.assertIn("summary", d)
        self.assertIn("is_newly_verified", d)
        self.assertIn("event_timestamp", d)

    def test_event_uses_incident_time_when_available(self):
        report = self._make_report(incident_time="2026-09-28T18:00:00Z")
        event = build_verification_event(report, ReviewStatus.PENDING, ReviewStatus.VERIFIED)
        self.assertEqual(event.report_time, "2026-09-28T18:00:00Z")


class TestVerificationEventIntegrationWithService(unittest.TestCase):
    """
    End-to-end: submit a report via CommunityReportService, verify it,
    and check the returned event.
    """

    def test_service_returns_event_on_verify(self):
        from src.services.community_service import CommunityReportService
        from src.storage.report_store import ReportStore

        store = ReportStore(persistence_file=None, seed_file=None)
        service = CommunityReportService(store=store)

        rep, _ = service.submit_report({
            "description": "Broken street lamp near bus stand",
            "category": "poor_lighting",
            "latitude": 12.9720,
            "longitude": 77.5950,
        })

        result = service.update_review_status(rep.report_id, "verified")
        self.assertIsNotNone(result)
        updated_dict, event = result

        # Report dict is correct
        self.assertEqual(updated_dict["review_status"], "verified")
        self.assertTrue(updated_dict["is_verified"])

        # Event is correct
        self.assertIsInstance(event, VerificationEvent)
        self.assertTrue(event.is_newly_verified)
        self.assertEqual(event.previous_status, "pending")
        self.assertEqual(event.new_status, "verified")
        self.assertIn("New verified", event.summary)
        self.assertIn("near bus stand", event.summary)

    def test_service_returns_event_on_reject(self):
        from src.services.community_service import CommunityReportService
        from src.storage.report_store import ReportStore

        store = ReportStore(persistence_file=None, seed_file=None)
        service = CommunityReportService(store=store)

        rep, _ = service.submit_report({
            "description": "Deep pothole on sidewalk near metro station",
            "latitude": 12.9780,
            "longitude": 77.6010,
        })

        result = service.update_review_status(rep.report_id, "rejected")
        self.assertIsNotNone(result)
        updated_dict, event = result

        self.assertFalse(event.is_newly_verified)
        self.assertIn("was rejected", event.summary)

    def test_service_returns_none_for_missing_report(self):
        from src.services.community_service import CommunityReportService
        from src.storage.report_store import ReportStore

        store = ReportStore(persistence_file=None, seed_file=None)
        service = CommunityReportService(store=store)

        result = service.update_review_status("nonexistent_id", "verified")
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
