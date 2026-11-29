"""Set SAFEGUARD_TEST_POSTGIS_DSN to a test database with PostGIS enabled."""
import os
from contextlib import closing
from uuid import uuid4

import pytest

from src.services.community_service import CommunityReportService
from src.storage.report_store import DuplicateReportIdError


@pytest.mark.skipif(not os.environ.get("SAFEGUARD_TEST_POSTGIS_DSN"), reason="requires PostGIS test database")
def test_postgis_review_restart_and_spatial_filter(monkeypatch, tmp_path):
    import psycopg2
    from src.storage.postgres_store import PostgresReportStore

    monkeypatch.setenv("SAFEGUARD_UPLOADS_DIR", str(tmp_path))
    base_dsn = os.environ["SAFEGUARD_TEST_POSTGIS_DSN"]
    schema = "sg_test_" + uuid4().hex
    connect = psycopg2.connect
    with closing(connect(base_dsn)) as admin, admin, admin.cursor() as cur:
        cur.execute(f"CREATE SCHEMA {schema}")

    def connect_in_schema(dsn):
        conn = connect(dsn)
        with conn, conn.cursor() as cur:
            cur.execute(f"SET search_path TO {schema}, public")
        return conn

    monkeypatch.setattr(psycopg2, "connect", connect_in_schema)
    try:
        with closing(PostgresReportStore(base_dsn)) as store:
            service = CommunityReportService(store=store)
            report, _ = service.submit_report({
                "description": "Broken streetlight near the gate",
                "image_data": "data:image/png;base64,aGVsbG8=",
                    "latitude": 12.0, "longitude": 77.0, "severity": 2})
            verified, _ = service.update_review_status(report.report_id, "verified")
            with pytest.raises(DuplicateReportIdError):
                store.add_report(report)
            assert verified["verified_at"]
        with closing(PostgresReportStore(base_dsn)) as store:
            service = CommunityReportService(store=store)
            assert store.get_report(report.report_id).image_url == report.image_url
            assert report.image_url
            row, event = service.update_review_status(report.report_id, "verified")
            assert not event.is_newly_verified
            assert row["verified_at"] == verified["verified_at"]
            assert store.count() == 1
            assert len(store.list_public_reports(lat=12, lon=77, radius_km=1)) == 1
            assert store.list_public_reports(lat=13, lon=77, radius_km=1) == []
            assert service.export_verified_reports_for_safety_engine()[0]["verified_at"] == row["verified_at"]
    finally:
        with closing(connect(base_dsn)) as admin, admin, admin.cursor() as cur:
            cur.execute(f"DROP SCHEMA {schema} CASCADE")
