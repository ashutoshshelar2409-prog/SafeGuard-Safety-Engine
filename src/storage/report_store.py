"""
Community Report Storage & Persistence Module (Member 4).

Storage Architecture & Limitations:
-----------------------------------
This module provides thread-safe in-memory and local JSON file persistence for
community incident reports.

Limitations:
- Designed for lightweight local development, prototype testing, and frontend pairing.
- Does not offer distributed ACID transaction locking or spatial indexing.
- For production enterprise deployment, replace this layer with PostgreSQL + PostGIS
  or an equivalent spatial database.

Privacy Safeguards:
-------------------
- Submitter identity (`reporter_user_id`, `reporter_name`, `reporter_email`) is stored strictly
  for authorized moderator accountability and anti-spam enforcement.
- Public query endpoints exclusively export sanitized dictionaries via `to_public_dict()`.
"""

from copy import copy
import tempfile
import json
import logging
import os
import threading
from typing import Dict, List, Optional, Any

from src.models.community_report import CommunityReport, ReviewStatus, IncidentCategory
from src.services.report_analysis import ReportAggregator

logger = logging.getLogger(__name__)


class DuplicateReportIdError(ValueError):
    """Raised when attempting to add a report whose ID already exists in the store."""
    def __init__(self, report_id: str):
        super().__init__(f"Report ID already exists: '{report_id}'.")
        self.report_id = report_id



class ReportStore:
    """
    Thread-safe repository for community reports with optional JSON file backup.
    """

    def __init__(self, persistence_file: Optional[str] = None, seed_file: Optional[str] = "data/raw/community_reports.json"):
        self._lock = threading.RLock()
        self._reports: Dict[str, CommunityReport] = {}
        self.persistence_file = persistence_file
        self.seed_file = seed_file

        # Load seed data or existing persisted data
        self._initialize()

    def _initialize(self):
        """Loads existing persisted data or initial seed data if available."""
        with self._lock:
            # 1. Attempt to load from persistence file first
            if self.persistence_file and os.path.exists(self.persistence_file):
                try:
                    with open(self.persistence_file, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    if isinstance(data, list):
                        for item in data:
                            if isinstance(item, dict):
                                report = CommunityReport.from_dict(item)
                                self._reports[report.report_id] = report
                        logger.info("Loaded %d reports from persistence file %s", len(self._reports), self.persistence_file)
                        return
                except Exception as exc:
                    logger.warning("Failed to load persistence file '%s': %s", self.persistence_file, exc)

            # 2. Fall back to loading seed data if persistence file did not populate
            if self.seed_file and os.path.exists(self.seed_file):
                try:
                    with open(self.seed_file, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    if isinstance(data, list):
                        for item in data:
                            if isinstance(item, dict):
                                report = CommunityReport.from_seed(item)
                                self._reports[report.report_id] = report
                        logger.info("Loaded %d seed reports from %s", len(self._reports), self.seed_file)
                except Exception as exc:
                    logger.warning("Failed to load seed reports '%s': %s", self.seed_file, exc)

    def _commit_unlocked(self, reports):
        """Publish a new snapshot only after its on-disk replacement succeeds."""
        if self.persistence_file:
            directory = os.path.dirname(os.path.abspath(self.persistence_file))
            os.makedirs(directory, exist_ok=True)
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory,
                                                 delete=False) as out:
                    temporary = out.name
                    json.dump([r.to_dict() for r in reports.values()], out, indent=2)
                    out.flush()
                    os.fsync(out.fileno())
                os.replace(temporary, self.persistence_file)
            finally:
                if temporary and os.path.exists(temporary):
                    os.unlink(temporary)
        self._reports = reports

    def add_report(self, report: CommunityReport) -> CommunityReport:
        """Adds a new community report to the store and persists if enabled.

        Raises:
            DuplicateReportIdError: If a report with the same ID already exists.
        """
        with self._lock:
            if report.report_id in self._reports:
                raise DuplicateReportIdError(report.report_id)
            self._commit_unlocked({**self._reports, report.report_id: report})
            return report

    def get_report(self, report_id: str) -> Optional[CommunityReport]:
        """Retrieves a single report by unique report_id."""
        with self._lock:
            return self._reports.get(report_id)

    def list_reports(
        self,
        status: Optional[str] = None,
        category: Optional[str] = None,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
        radius_km: Optional[float] = None,
        time_window: Optional[str] = None,
        since_iso: Optional[str] = None
    ) -> List[CommunityReport]:
        """Lists reports matching optional filters."""
        with self._lock:
            all_reports = list(self._reports.values())
            return ReportAggregator.filter_reports(
                all_reports,
                status=status,
                category=category,
                lat=lat,
                lon=lon,
                radius_km=radius_km,
                time_window=time_window,
                since_iso=since_iso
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
        """Lists public-sanitized reports ensuring reporter privacy."""
        reports = self.list_reports(
            status=status,
            category=category,
            lat=lat,
            lon=lon,
            radius_km=radius_km,
            time_window=time_window,
            since_iso=since_iso
        )
        return [r.to_public_dict(viewer_user_id=viewer_user_id) for r in reports]

    def update_review_status(self, report_id: str, new_status: ReviewStatus, *, category=None, severity=None) -> Optional[CommunityReport]:
        """Updates the review status of an existing report.

        Returns the updated report, or None if the report_id was not found.
        The previous review status is accessible via ``report.previous_review_status``
        (set as a transient attribute on the returned object).
        """
        with self._lock:
            report = self._reports.get(report_id)
            if not report:
                return None
            report = copy(report)
            if category is not None:
                report.category = category
            if severity is not None:
                report.severity = severity
            report.apply_review(new_status)
            self._commit_unlocked({**self._reports, report_id: report})
            return report

    def get_user_votes_map(self, user_id: str) -> Dict[str, str]:
        """Return `{report_id: vote}` for a specific signed-in user."""
        if not user_id:
            return {}
        with self._lock:
            out: Dict[str, str] = {}
            for rid, rep in self._reports.items():
                v = rep.votes_by_user.get(user_id)
                if v:
                    out[rid] = v
            return out

    def get_user_vote(self, report_id: str, user_id: str) -> Optional[str]:
        if not user_id:
            return None
        with self._lock:
            rep = self._reports.get(report_id)
            return rep.votes_by_user.get(user_id) if rep else None

    def record_vote(self, report_id: str, vote: str, user_id: str) -> Optional[CommunityReport]:
        """
        Record or switch a user's single vote ('still_issue' or 'fixed').
        Idempotent when the user clicks the same option repeatedly (prevents vote spam).
        Sets transient `vote_changed` attribute on the returned report.
        """
        if not user_id:
            raise ValueError("A signed-in user_id is required to vote.")
        with self._lock:
            report = self._reports.get(report_id)
            if not report:
                return None
            report = copy(report)
            report.votes_by_user = dict(report.votes_by_user)
            prev_vote = report.votes_by_user.get(user_id)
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
            report.votes_by_user[user_id] = vote
            report.vote_changed = True
            self._commit_unlocked({**self._reports, report_id: report})
            return report

    def get_summary(
        self,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
        radius_km: Optional[float] = None
    ) -> Dict[str, Any]:
        """Generates aggregate summary statistics over stored reports."""
        with self._lock:
            all_reports = list(self._reports.values())
            return ReportAggregator.generate_summary(all_reports, lat=lat, lon=lon, radius_km=radius_km)

    def count(self) -> int:
        """Returns total count of stored reports."""
        with self._lock:
            return len(self._reports)

    def clear(self):
        """Clears all stored reports (primarily for unit tests)."""
        with self._lock:
            self._commit_unlocked({})
