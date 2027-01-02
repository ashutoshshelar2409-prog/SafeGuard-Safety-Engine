"""
Persistent SQLite Report Store (Free, Serverless, Zero-Config).

Replaces ephemeral in-memory storage as the default local/single-node backend
so submitted community reports, photo URLs, and moderator reviews survive
server restarts while preserving the exact `ReportStore` contract.
"""

import json
import logging  
import os
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.models.community_report import CommunityReport, ReviewStatus
from src.services.report_analysis import ReportAggregator
from src.storage.report_store import DuplicateReportIdError

logger = logging.getLogger(__name__)


class SqliteReportStore:
    """Thread-safe SQLite repository for community incident reports."""

    def __init__(
        self,
        db_path: Optional[str] = None,
        seed_file: Optional[str] = "data/raw/community_reports.json",
    ):
        self.db_path = db_path or os.environ.get("SAFEGUARD_DB_PATH") or "data/reports.db"
        self.seed_file = seed_file
        self._lock = threading.RLock()
        self._conn = self._connect()
        self._init_schema()
        self._seed_if_empty()

    def _connect(self) -> sqlite3.Connection:
        if self.db_path != ":memory:":
            parent = os.path.dirname(os.path.abspath(self.db_path))
            if parent:
                os.makedirs(parent, exist_ok=True)
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS community_reports (
                    report_id TEXT PRIMARY KEY,
                    submission_timestamp TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS report_votes (
                    report_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    vote TEXT NOT NULL CHECK (vote IN ('still_issue', 'fixed')),
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (report_id, user_id),
                    FOREIGN KEY (report_id) REFERENCES community_reports(report_id) ON DELETE CASCADE
                )
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_report_votes_report_id ON report_votes (report_id)"
            )
            self._conn.commit()

    def _seed_if_empty(self) -> None:
        if not self.seed_file or not os.path.exists(self.seed_file):
            return
        with self._lock:
            cur = self._conn.execute("SELECT COUNT(*) FROM community_reports")
            if cur.fetchone()[0] > 0:
                return
            try:
                with open(self.seed_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, list):
                    for item in data:
                        if isinstance(item, dict):
                            report = CommunityReport.from_seed(item)
                            self._insert_unlocked(report)
                    self._conn.commit()
                    logger.info("Seeded %d reports into SQLite store %s", len(data), self.db_path)
            except Exception as exc:
                logger.warning("Failed to seed SQLite store from '%s': %s", self.seed_file, exc)

    def _insert_unlocked(self, report: CommunityReport) -> None:
        self._conn.execute(
            "INSERT INTO community_reports (report_id, submission_timestamp, payload_json) VALUES (?, ?, ?)",
            (
                report.report_id,
                report.submission_timestamp or "",
                json.dumps(report.to_dict()),
            ),
        )

    def _all_reports_unlocked(self) -> List[CommunityReport]:
        cur = self._conn.execute("SELECT payload_json FROM community_reports")
        return [CommunityReport.from_dict(json.loads(row["payload_json"])) for row in cur.fetchall()]

    def add_report(self, report: CommunityReport) -> CommunityReport:
        with self._lock:
            existing = self._conn.execute(
                "SELECT 1 FROM community_reports WHERE report_id = ?",
                (report.report_id,),
            ).fetchone()
            if existing:
                raise DuplicateReportIdError(report.report_id)
            self._insert_unlocked(report)
            self._conn.commit()
            return report

    def get_report(self, report_id: str) -> Optional[CommunityReport]:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload_json FROM community_reports WHERE report_id = ?",
                (report_id,),
            ).fetchone()
            if not row:
                return None
            return CommunityReport.from_dict(json.loads(row["payload_json"]))

    def list_reports(
        self,
        status: Optional[str] = None,
        category: Optional[str] = None,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
        radius_km: Optional[float] = None,
        time_window: Optional[str] = None,
        since_iso: Optional[str] = None,
    ) -> List[CommunityReport]:
        with self._lock:
            all_reports = self._all_reports_unlocked()
            return ReportAggregator.filter_reports(
                all_reports,
                status=status,
                category=category,
                lat=lat,
                lon=lon,
                radius_km=radius_km,
                time_window=time_window,
                since_iso=since_iso,
            )

    def list_public_reports(
        self,
        status: Optional[str] = None,
        category: Optional[str] = None,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
        radius_km: Optional[float] = None,
        time_window: Optional[str] = None,
        since_iso: Optional[str] = None,
        viewer_user_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        reports = self.list_reports(
            status=status,
            category=category,
            lat=lat,
            lon=lon,
            radius_km=radius_km,
            time_window=time_window,
            since_iso=since_iso,
        )
        votes_map = self.get_user_votes_map(viewer_user_id) if viewer_user_id else {}
        return [r.to_public_dict(user_vote=votes_map.get(r.report_id)) for r in reports]

    def get_user_votes_map(self, user_id: str) -> Dict[str, str]:
        """Return `{report_id: vote}` for a signed-in user in one indexed query."""
        if not user_id:
            return {}
        with self._lock:
            rows = self._conn.execute(
                "SELECT report_id, vote FROM report_votes WHERE user_id = ?",
                (user_id,),
            ).fetchall()
            return {row["report_id"]: row["vote"] for row in rows}

    def get_user_vote(self, report_id: str, user_id: str) -> Optional[str]:
        if not user_id:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT vote FROM report_votes WHERE report_id = ? AND user_id = ?",
                (report_id, user_id),
            ).fetchone()
            return row["vote"] if row else None

    def update_review_status(
        self,
        report_id: str,
        new_status: ReviewStatus,
        *,
        category=None,
        severity=None,
    ) -> Optional[CommunityReport]:
        with self._lock:
            report = self.get_report(report_id)
            if not report:
                return None
            if category is not None:
                report.category = category
            if severity is not None:
                report.severity = severity
            report.apply_review(new_status)
            self._conn.execute(
                "UPDATE community_reports SET payload_json = ? WHERE report_id = ?",
                (json.dumps(report.to_dict()), report_id),
            )
            self._conn.commit()
            return report

    def record_vote(self, report_id: str, vote: str, user_id: str) -> Optional[CommunityReport]:
        """
        Atomically record or switch a signed-in user's single vote ('still_issue' or 'fixed').
        Idempotent when repeating the same vote so rapid clicking never inflates counts.
        """
        if not user_id:
            raise ValueError("A signed-in user_id is required to vote.")
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            report = self.get_report(report_id)
            if not report:
                return None
            existing_row = self._conn.execute(
                "SELECT vote FROM report_votes WHERE report_id = ? AND user_id = ?",
                (report_id, user_id),
            ).fetchone()
            prev_vote = existing_row["vote"] if existing_row else None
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

            self._conn.execute(
                """
                INSERT INTO report_votes (report_id, user_id, vote, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(report_id, user_id)
                DO UPDATE SET vote = excluded.vote, updated_at = excluded.updated_at
                """,
                (report_id, user_id, vote, now_iso),
            )
            self._conn.execute(
                "UPDATE community_reports SET payload_json = ? WHERE report_id = ?",
                (json.dumps(report.to_dict()), report_id),
            )
            self._conn.commit()
            report.vote_changed = True
            return report

    def get_summary(
        self,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
        radius_km: Optional[float] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            return ReportAggregator.generate_summary(
                self._all_reports_unlocked(),
                lat=lat,
                lon=lon,
                radius_km=radius_km,
            )

    def count(self) -> int:
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) FROM community_reports").fetchone()[0])

    def clear(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM report_votes")
            self._conn.execute("DELETE FROM community_reports")
            self._conn.commit()
