"""
Integration tests for SafeGuard Community Reporting API Endpoints (Member 4).
"""

import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.api.app import create_app
from src.api.auth import ClerkUser
from src.models.community_report import IncidentCategory, ReviewStatus
from src.services.community_service import CommunityReportService
from src.storage.report_store import ReportStore


class TestReportAPI(unittest.TestCase):

    def setUp(self):
        def _test_auth(_request, required=True, include_profile=False):
            return ClerkUser(user_id="user_test_1", name="Test Walker", email="walker@example.com")

        self.store = ReportStore(persistence_file=None, seed_file=None)
        self.service = CommunityReportService(store=self.store)
        self.client = TestClient(
            create_app(report_service=self.service, auth_verifier=_test_auth, enable_scheduler=False)
        )
        self._orig_allow_insecure = os.environ.get("SAFEGUARD_ALLOW_INSECURE_ADMIN")
        os.environ["SAFEGUARD_ALLOW_INSECURE_ADMIN"] = "1"

    def tearDown(self):
        if self._orig_allow_insecure is None:
            os.environ.pop("SAFEGUARD_ALLOW_INSECURE_ADMIN", None)
        else:
            os.environ["SAFEGUARD_ALLOW_INSECURE_ADMIN"] = self._orig_allow_insecure

    def test_evidence_reads_require_moderator_credentials_at_every_status(self):
        import base64
        minimal_png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        png_data_uri = "data:image/png;base64," + base64.b64encode(minimal_png).decode("ascii")
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
                "SAFEGUARD_UPLOADS_DIR": folder, "SAFEGUARD_ADMIN_KEY": "test-key", "SAFEGUARD_ALLOW_INSECURE_ADMIN": "0"}):
            report, _ = self.service.submit_report({
                "description": "Broken lamp near the gate", "latitude": 12, "longitude": 77,
                "image_data": png_data_uri})
            for status in ("pending", "verified", "rejected"):
                self.service.update_review_status(report.report_id, status)
                public = self.client.get(report.image_url)
                self.assertEqual(public.status_code, 401)
                admin = self.client.get(report.image_url, headers={"X-Admin-Key": "test-key"})
                self.assertEqual(admin.status_code, 200)
                self.assertEqual(admin.content, minimal_png)

    def test_submit_report_rejects_disguised_non_image_bytes_400(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"SAFEGUARD_UPLOADS_DIR": folder}):
            resp = self.client.post("/api/reports", json={
                "description": "Broken lamp near the hostel gate",
                "latitude": 12.9716,
                "longitude": 77.5946,
                "image_data": "data:image/png;base64,aGVsbG8=",
            })
            self.assertEqual(resp.status_code, 400)
            res = resp.json()
            self.assertEqual(res["status"], "error")
            self.assertTrue(any("format" in err.lower() for err in res["errors"]))

    def test_classify_report_endpoint_validation_and_success(self):
        bad = self.client.post("/api/reports/classify", json={})
        self.assertEqual(bad.status_code, 400)

        ok = self.client.post("/api/reports/classify", json={"description": "Pitch dark alley with broken streetlights"})
        self.assertEqual(ok.status_code, 200)
        body = ok.json()
        self.assertEqual(body["status"], "success")
        self.assertEqual(body["classification"]["suggested_category"], IncidentCategory.POOR_LIGHTING.value)

    def test_submit_report_success_201(self):
        payload = {
            "description": "Pitch dark alley with broken streetlights near metro station",
            "latitude": 12.9716,
            "longitude": 77.5946,
            "severity": 2
        }
        resp = self.client.post("/api/reports", json=payload)
        self.assertEqual(resp.status_code, 201)
        res = resp.json()
        self.assertEqual(res["status"], "success")
        self.assertEqual(res["report"]["category"], IncidentCategory.POOR_LIGHTING.value)
        self.assertEqual(res["report"]["review_status"], ReviewStatus.PENDING.value)
        self.assertFalse(res["report"]["is_verified"])
        self.assertIn("disclaimer", res["report"])

    def test_submit_report_validation_failure_400(self):
        payload = {
            "description": "Broken road barrier",
            "latitude": 95.0,
            "longitude": 77.5946
        }
        resp = self.client.post("/api/reports", json=payload)
        self.assertEqual(resp.status_code, 400)
        res = resp.json()
        self.assertEqual(res["status"], "error")
        self.assertEqual(res["code"], 400)
        self.assertTrue(any("out of range" in err for err in res["errors"]))

    def test_submit_report_malformed_json_400(self):
        resp = self.client.post(
            "/api/reports",
            content=b"{bad json:",
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(resp.status_code, 400)
        res = resp.json()
        self.assertEqual(res["status"], "error")
        self.assertIn("Malformed JSON", res["message"])

    def test_list_reports_get_200(self):
        report, _ = self.service.submit_report({
            "description": "Open manhole on pedestrian path",
            "category": "infrastructure_problem",
            "latitude": 12.9716,
            "longitude": 77.5946
        })

        resp = self.client.get("/api/reports")
        self.assertEqual(resp.status_code, 200)
        res = resp.json()
        self.assertEqual(res["status"], "success")
        self.assertEqual(res["reports"], [])

        queue = self.client.get("/api/admin/reports")
        self.assertEqual(queue.json()["count"], 1)

        self.service.update_review_status(report.report_id, "verified")
        resp2 = self.client.get("/api/reports")
        res2 = resp2.json()
        self.assertEqual(res2["count"], 1)
        self.assertEqual(res2["reports"][0]["category"], IncidentCategory.INFRASTRUCTURE_PROBLEM.value)

    def test_moderator_queue_requires_key(self):
        with patch.dict(os.environ, {"SAFEGUARD_ADMIN_KEY": "test-key", "SAFEGUARD_ALLOW_INSECURE_ADMIN": "0"}):
            for headers, expected in [({}, 401), ({"X-Admin-Key": "test-key"}, 200)]:
                queue = self.client.get("/api/admin/reports", headers=headers)
                self.assertEqual(queue.status_code, expected)

    def test_reports_summary_get_200(self):
        self.service.submit_report({
            "description": "Harassment near park entrance",
            "category": "harassment",
            "latitude": 12.9716,
            "longitude": 77.5946
        })

        resp = self.client.get("/api/reports/summary")
        self.assertEqual(resp.status_code, 200)
        res = resp.json()
        self.assertEqual(res["status"], "success")
        summary = res["summary"]
        self.assertEqual(summary["total_reports"], 0)
        self.assertEqual(summary["verification_summary"]["unverified_count"], 0)

        private = self.client.get("/api/admin/reports/summary")
        self.assertEqual(private.json()["summary"]["total_reports"], 1)
        self.assertIn("disclaimer", summary)

    def test_single_report_get_200_and_404(self):
        rep, _ = self.service.submit_report({
            "description": "Deep pothole causing accidents",
            "category": "road_hazard",
            "latitude": 12.9716,
            "longitude": 77.5946
        })

        for status in ("pending", "rejected"):
            self.service.update_review_status(rep.report_id, status)
            hidden = self.client.get(f"/api/reports/{rep.report_id}")
            self.assertEqual(hidden.status_code, 404)

        self.service.update_review_status(rep.report_id, "verified")
        resp = self.client.get(f"/api/reports/{rep.report_id}")
        self.assertEqual(resp.status_code, 200)

        resp404 = self.client.get("/api/reports/rep_nonexistent_99")
        self.assertEqual(resp404.status_code, 404)

    def test_update_review_status_post_and_patch(self):
        rep, _ = self.service.submit_report({
            "description": "Suspicious group casing cars",
            "category": "suspicious_activity",
            "latitude": 12.9716,
            "longitude": 77.5946
        })

        resp_post = self.client.post(f"/api/reports/{rep.report_id}/review", json={"status": "verified"})
        self.assertEqual(resp_post.status_code, 200)
        res_post = resp_post.json()
        self.assertEqual(res_post["report"]["review_status"], "verified")
        self.assertTrue(res_post["report"]["is_verified"])

        resp_patch = self.client.patch(f"/api/reports/{rep.report_id}/review", json={"status": "duplicate"})
        self.assertEqual(resp_patch.status_code, 200)
        res_patch = resp_patch.json()
        self.assertEqual(res_patch["report"]["review_status"], "duplicate")

    def test_method_not_allowed_405(self):
        resp = self.client.get("/api/reports/rep_01/review")
        self.assertEqual(resp.status_code, 405)

        resp_summary = self.client.post("/api/reports/summary", json={"dummy": 1})
        self.assertEqual(resp_summary.status_code, 405)


if __name__ == "__main__":
    unittest.main()
