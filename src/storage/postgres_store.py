"""PostgreSQL report storage. The database must have PostGIS enabled."""
import os
import threading
from contextlib import contextmanager
from datetime import timezone

import psycopg2
from psycopg2.extras import Json, RealDictCursor

from src.models.community_report import CommunityReport, ReviewStatus
from src.services.report_analysis import ReportAggregator
from src.storage.report_store import DuplicateReportIdError, ReportStore


_COLUMNS = """report_id, description, category, latitude, longitude, incident_time,
              submission_timestamp, review_status, severity, classification_result,
              possible_duplicate_of, metadata, verified_at, image_url,
              still_issue_votes, fixed_votes, reporter_user_id, reporter_name, reporter_email"""


class PostgresReportStore(ReportStore):
    def __init__(self, dsn=None, **kwargs):
        dsn = dsn or os.environ.get("SAFEGUARD_DB_DSN")
        if not dsn:
            raise ValueError("PostgresReportStore requires SAFEGUARD_DB_DSN")
        self._lock = threading.RLock()
        self._conn = psycopg2.connect(dsn)
        try:
            self._initialize()
        except Exception:
            self.close()
            raise

    @contextmanager
    def _cursor(self):
        # The HTTP server uses threads. Each operation owns its full transaction.
        with self._lock, self._conn, self._conn.cursor(cursor_factory=RealDictCursor) as cur:
            yield cur

    def _initialize(self):
        with self._cursor() as cur:
            cur.execute("SET TIME ZONE 'UTC'")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS reports (
                    report_id TEXT PRIMARY KEY, description TEXT NOT NULL,
                    category VARCHAR(40) NOT NULL, latitude DOUBLE PRECISION NOT NULL,
                    longitude DOUBLE PRECISION NOT NULL, incident_time TIMESTAMPTZ,
                    submission_timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    review_status VARCHAR(20) NOT NULL DEFAULT 'pending',
                    severity INTEGER NOT NULL DEFAULT 1, classification_result JSONB,
                    possible_duplicate_of TEXT, metadata JSONB DEFAULT '{}'::jsonb,
                    verified_at TIMESTAMPTZ, the_geom geometry(Point, 4326)
                )
            """)
            # Keep existing UUIDs as their canonical strings when upgrading.
            for column in ("report_id", "possible_duplicate_of"):
                cur.execute("""SELECT data_type FROM information_schema.columns
                               WHERE table_schema = current_schema() AND table_name = 'reports'
                               AND column_name = %s""", (column,))
                if cur.fetchone()["data_type"] == "uuid":
                    cur.execute(f"ALTER TABLE reports ALTER COLUMN {column} TYPE TEXT USING {column}::text")
            cur.execute("ALTER TABLE reports ADD COLUMN IF NOT EXISTS image_url TEXT")
            cur.execute("ALTER TABLE reports ADD COLUMN IF NOT EXISTS verified_at TIMESTAMPTZ")
            cur.execute("ALTER TABLE reports ADD COLUMN IF NOT EXISTS still_issue_votes INTEGER NOT NULL DEFAULT 0")
            cur.execute("ALTER TABLE reports ADD COLUMN IF NOT EXISTS fixed_votes INTEGER NOT NULL DEFAULT 0")
            cur.execute("ALTER TABLE reports ADD COLUMN IF NOT EXISTS reporter_user_id TEXT")
            cur.execute("ALTER TABLE reports ADD COLUMN IF NOT EXISTS reporter_name TEXT")
            cur.execute("ALTER TABLE reports ADD COLUMN IF NOT EXISTS reporter_email TEXT")
            cur.execute("ALTER TABLE reports ADD COLUMN IF NOT EXISTS the_geom geometry(Point,4326)")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS report_votes (
                    report_id TEXT NOT NULL REFERENCES reports(report_id) ON DELETE CASCADE,
                    user_id TEXT NOT NULL,
                    vote VARCHAR(20) NOT NULL CHECK (vote IN ('still_issue', 'fixed')),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (report_id, user_id)
                )
            """)
            cur.execute("""CREATE INDEX IF NOT EXISTS reports_geography_idx
                           ON reports USING gist ((the_geom::geography))""")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_reports_review_status ON reports (review_status)")

    @staticmethod
    def _decode(row):
        if row is None:
            return None
        data = dict(row)
        for field in ("incident_time", "submission_timestamp", "verified_at"):
            stamp = data.get(field)
            if stamp is not None:
                if stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=timezone.utc)
                data[field] = stamp.isoformat()
        return CommunityReport.from_dict(data)

    def add_report(self, report):
        classification = report.classification_result
        with self._cursor() as cur:
            cur.execute(f"""
                INSERT INTO reports ({_COLUMNS}, the_geom)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                        ST_SetSRID(ST_MakePoint(%s,%s),4326))
                ON CONFLICT (report_id) DO NOTHING RETURNING report_id
            """, (report.report_id, report.description, report.category, report.latitude,
                  report.longitude, report.incident_time, report.submission_timestamp,
                  report.review_status.value, report.severity,
                  Json(classification.to_dict()) if classification else None,
                  report.possible_duplicate_of, Json(report.metadata), report.verified_at, report.image_url,
                  int(report.still_issue_votes), int(report.fixed_votes),
                  report.reporter_user_id, report.reporter_name, report.reporter_email,
                  report.longitude, report.latitude))
            if cur.fetchone() is None:
                raise DuplicateReportIdError(report.report_id)
        return report

    def get_report(self, report_id):
        with self._cursor() as cur:
            cur.execute(f"SELECT {_COLUMNS} FROM reports WHERE report_id = %s", (report_id,))
            return self._decode(cur.fetchone())

    def list_reports(self, status=None, category=None, lat=None, lon=None, radius_km=None,
                     time_window=None, since_iso=None):
        conditions, params = [], []
        if status and status.strip().lower() != "all":
            conditions.append("review_status = %s")
            params.append(status.strip().lower())
        if category:
            conditions.append("category = %s")
            params.append(category.strip().lower())
        if lat is not None and lon is not None and radius_km and radius_km > 0:
            conditions.append("""ST_DWithin(the_geom::geography,
                              ST_SetSRID(ST_MakePoint(%s,%s),4326)::geography,%s)""")
            params.extend((lon, lat, radius_km * 1000))
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        with self._cursor() as cur:
            cur.execute(f"SELECT {_COLUMNS} FROM reports{where} ORDER BY submission_timestamp, report_id", params)
            reports = [self._decode(row) for row in cur.fetchall()]
        return ReportAggregator.filter_reports(reports, time_window=time_window, since_iso=since_iso)

    def update_review_status(self, report_id, new_status: ReviewStatus, *, category=None, severity=None):
        with self._cursor() as cur:
            cur.execute(f"SELECT {_COLUMNS} FROM reports WHERE report_id = %s FOR UPDATE", (report_id,))
            report = self._decode(cur.fetchone())
            if report is None:
                return None
            if category is not None:
                report.category = category
            if severity is not None:
                report.severity = severity
            report.apply_review(new_status)
            cur.execute("UPDATE reports SET review_status = %s, verified_at = %s, category = %s, severity = %s WHERE report_id = %s",
                        (new_status.value, report.verified_at, report.category, report.severity, report_id))
            return report

    def get_summary(self, lat=None, lon=None, radius_km=None):
        return ReportAggregator.generate_summary(self.list_reports(), lat=lat, lon=lon, radius_km=radius_km)

    def count(self):
        with self._cursor() as cur:
            cur.execute("SELECT COUNT(*) AS total FROM reports")
            return cur.fetchone()["total"]

    def list_public_reports(self, status=None, category=None, lat=None, lon=None, radius_km=None,
                            time_window=None, since_iso=None, viewer_user_id=None):
        reports = self.list_reports(status=status, category=category, lat=lat, lon=lon,
                                    radius_km=radius_km, time_window=time_window, since_iso=since_iso)
        votes_map = self.get_user_votes_map(viewer_user_id) if viewer_user_id else {}
        return [r.to_public_dict(user_vote=votes_map.get(r.report_id)) for r in reports]

    def get_user_votes_map(self, user_id):
        if not user_id:
            return {}
        with self._cursor() as cur:
            cur.execute("SELECT report_id, vote FROM report_votes WHERE user_id = %s", (user_id,))
            return {row["report_id"]: row["vote"] for row in cur.fetchall()}

    def get_user_vote(self, report_id, user_id):
        if not user_id:
            return None
        with self._cursor() as cur:
            cur.execute("SELECT vote FROM report_votes WHERE report_id = %s AND user_id = %s",
                        (report_id, user_id))
            row = cur.fetchone()
            return row["vote"] if row else None

    def record_vote(self, report_id, vote, user_id):
        if not user_id:
            raise ValueError("A signed-in user_id is required to vote.")
        with self._cursor() as cur:
            cur.execute(f"SELECT {_COLUMNS} FROM reports WHERE report_id = %s FOR UPDATE", (report_id,))
            report = self._decode(cur.fetchone())
            if report is None:
                return None
            cur.execute("SELECT vote FROM report_votes WHERE report_id = %s AND user_id = %s FOR UPDATE",
                        (report_id, user_id))
            prev_row = cur.fetchone()
            prev_vote = prev_row["vote"] if prev_row else None
            if prev_vote == vote:
                report.vote_changed = False
                return report
            if prev_vote == "fixed":
                report.fixed_votes = max(0, int(report.fixed_votes) - 1)
            elif prev_vote == "still_issue":
                report.still_issue_votes = max(0, int(report.still_issue_votes) - 1)
            if vote == "fixed":
                report.fixed_votes = int(report.fixed_votes) + 1
            else:
                report.still_issue_votes = int(report.still_issue_votes) + 1
            cur.execute("""
                INSERT INTO report_votes (report_id, user_id, vote, updated_at)
                VALUES (%s, %s, %s, NOW())
                ON CONFLICT (report_id, user_id)
                DO UPDATE SET vote = EXCLUDED.vote, updated_at = NOW()
            """, (report_id, user_id, vote))
            cur.execute("UPDATE reports SET still_issue_votes = %s, fixed_votes = %s WHERE report_id = %s",
                        (report.still_issue_votes, report.fixed_votes, report_id))
            report.vote_changed = True
            return report

    def clear(self):
        with self._cursor() as cur:
            cur.execute("DELETE FROM report_votes")
            cur.execute("DELETE FROM reports")

    def close(self):
        with self._lock:
            self._conn.close()


def create_report_store(dsn=None, **kwargs):
    dsn = dsn or os.environ.get("SAFEGUARD_DB_DSN")
    return PostgresReportStore(dsn, **kwargs) if dsn else ReportStore(**kwargs)
