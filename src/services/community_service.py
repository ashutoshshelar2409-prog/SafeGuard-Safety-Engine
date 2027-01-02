"""
Community Report Service (Member 4).
Orchestrates validation, AI classification, duplicate detection, persistence,
and summary aggregation for community incident reporting.
"""

import base64
import logging
import os
import re
from typing import Dict, Any, List, Optional, Tuple

from src.models.community_report import (
    CommunityReport,
    ReviewStatus,
    IncidentCategory,
    ClassificationResult
)
from src.processing.report_validation import (
    validate_report_dict,
    ReportValidationError,
    normalize_category
)
from src.services.incident_classifier import IncidentClassifier
from src.services.ml_incident_classifier import HybridIncidentClassifier
from src.services.report_analysis import DuplicateDetector, ReportAggregator
from src.storage.report_store import ReportStore, DuplicateReportIdError
from src.services.verification_events import build_verification_event, VerificationEvent

logger = logging.getLogger(__name__)


class CommunityReportService:
    """
    Core service coordinating the community reporting pipeline for Member 4.
    """

    def __init__(
        self,
        store: Optional[ReportStore] = None,
        classifier: Optional[Any] = None,
        duplicate_detector: Optional[DuplicateDetector] = None
    ):
        self.store = store or ReportStore()
        self.classifier = classifier or HybridIncidentClassifier()
        self.duplicate_detector = duplicate_detector or DuplicateDetector()

    def submit_report(
        self,
        payload: Dict[str, Any],
        *,
        reporter: Optional[Dict[str, Optional[str]]] = None,
    ) -> Tuple[CommunityReport, Dict[str, Any]]:
        """
        Validates, classifies, checks duplicates, and stores a new community incident report.

        Args:
            payload: Incoming JSON request body.

        Returns:
            Tuple of (stored CommunityReport, submission_metadata_dict).

        Raises:
            ReportValidationError: When inputs fail coordinate, text, or schema validation.
        """
        # Step 1: Validate payload schema, coordinates, text length, timestamps
        sanitized_data, validation_errors = validate_report_dict(payload, require_all=True)
        if validation_errors:
            raise ReportValidationError(validation_errors)

        description = sanitized_data["description"]
        provided_category = sanitized_data.get("category", IncidentCategory.OTHER.value)

        # Step 2: Run lightweight NLP text classification
        clf_result = self.classifier.classify(description)

        # Step 3: Resolve category
        # If user left category as default/other, use AI suggestion if confident
        effective_category = provided_category
        if (
            provided_category == IncidentCategory.OTHER.value
            and clf_result.suggested_category != IncidentCategory.OTHER.value
            and not clf_result.needs_review
        ):
            effective_category = clf_result.suggested_category

        # Optional photo attachment (base64 data URI)
        image_url: Optional[str] = None
        raw_image = payload.get("image_data")
        if isinstance(raw_image, str) and raw_image.strip():
            image_url = self._save_report_image(raw_image.strip())

        # Step 4: Construct candidate report object (reporter identity comes strictly from verified auth)
        reporter_info = reporter or {}
        report = CommunityReport(
            report_id=CommunityReport.generate_id(),
            description=description,
            category=effective_category,
            latitude=sanitized_data["latitude"],
            longitude=sanitized_data["longitude"],
            incident_time=sanitized_data.get("incident_time"),
            submission_timestamp=sanitized_data["submission_timestamp"],
            review_status=ReviewStatus.PENDING,
            severity=sanitized_data.get("severity", 1),
            classification_result=clf_result,
            image_url=image_url,
            reporter_user_id=reporter_info.get("user_id") or None,
            reporter_name=reporter_info.get("name") or None,
            reporter_email=reporter_info.get("email") or None,
        )

        # Step 5: Duplicate detection against existing reports
        existing_reports = self.store.list_reports()
        dup_id, dup_confidence, dup_reason = self.duplicate_detector.find_duplicate(report, existing_reports)

        duplicate_detected = bool(dup_id)
        if duplicate_detected:
            report.possible_duplicate_of = dup_id
            # Flag review status as duplicate if high-confidence match
            if dup_confidence >= 0.85:
                report.review_status = ReviewStatus.DUPLICATE
            logger.info("Report %s flagged as possible duplicate of %s: %s", report.report_id, dup_id, dup_reason)

        # Step 6: Store report
        stored_report = self.store.add_report(report)

        submission_meta = {
            "duplicate_detected": duplicate_detected,
            "possible_duplicate_of": dup_id,
            "duplicate_confidence": dup_confidence,
            "duplicate_reason": dup_reason,
            "classification": clf_result.to_dict(),
        }

        return stored_report, submission_meta

    _IMAGE_DATA_RE = re.compile(r"^data:image/(jpeg|jpg|png|webp);base64,([A-Za-z0-9+/=\s]+)$", re.IGNORECASE)
    _MAX_IMAGE_BYTES = 1500 * 1024

    @staticmethod
    def _has_valid_image_signature(raw_bytes: bytes, ext: str) -> bool:
        """Verify actual file magic bytes match the declared image extension."""
        if ext == "jpg":
            return raw_bytes.startswith(b"\xff\xd8\xff")
        if ext == "png":
            return raw_bytes.startswith(b"\x89PNG\r\n\x1a\n")
        if ext == "webp":
            return len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP"
        return False

    def _save_report_image(self, data_uri: str) -> str:
        """Validates a base64 image data URI (MIME, size, magic bytes) and writes it to data/uploads/."""
        match = self._IMAGE_DATA_RE.match(data_uri)
        if not match:
            raise ReportValidationError(["Attached image must be a valid JPEG, PNG, or WebP file."])
        ext = match.group(1).lower()
        if ext == "jpeg":
            ext = "jpg"
        try:
            raw_bytes = base64.b64decode(match.group(2), validate=True)
        except Exception:
            raise ReportValidationError(["Attached image is corrupted or invalid base64."])
        if len(raw_bytes) == 0 or len(raw_bytes) > self._MAX_IMAGE_BYTES:
            raise ReportValidationError(["Attached image must be smaller than 1.5 MB."])
        if not self._has_valid_image_signature(raw_bytes, ext):
            raise ReportValidationError(["Attached image content does not match its declared JPEG, PNG, or WebP format."])

        uploads_dir = os.environ.get("SAFEGUARD_UPLOADS_DIR") or "data/uploads"
        os.makedirs(uploads_dir, exist_ok=True)
        filename = f"{CommunityReport.generate_id()}.{ext}"
        dest_path = os.path.join(uploads_dir, filename)
        with open(dest_path, "wb") as f:
            f.write(raw_bytes)
        return f"/api/uploads/{filename}"

    def get_public_reports(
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
        """Retrieves public-facing sanitized reports (never includes reporter PII)."""
        return self.store.list_public_reports(
            status=status,
            category=category,
            lat=lat,
            lon=lon,
            radius_km=radius_km,
            time_window=time_window,
            since_iso=since_iso,
            viewer_user_id=viewer_user_id,
        )

    def get_admin_reports(
        self,
        status: Optional[str] = None,
        category: Optional[str] = None,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
        radius_km: Optional[float] = None,
        time_window: Optional[str] = None,
        since_iso: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Retrieves moderator reports including attached evidence photo URLs and reporter identity."""
        rows = self.store.list_reports(
            status=status,
            category=category,
            lat=lat,
            lon=lon,
            radius_km=radius_km,
            time_window=time_window,
            since_iso=since_iso
        )
        return [r.to_admin_dict() for r in rows]

    def get_report(self, report_id: str) -> Optional[Dict[str, Any]]:
        """Retrieves a single public-sanitized report by ID."""
        rep = self.store.get_report(report_id)
        return rep.to_public_dict() if rep else None

    def get_summary(
        self,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
        radius_km: Optional[float] = None
    ) -> Dict[str, Any]:
        """Calculates aggregate counts, categories, and review statuses."""
        return self.store.get_summary(lat=lat, lon=lon, radius_km=radius_km)

    def get_public_summary(self, **area):
        reports = self.store.list_reports(status=ReviewStatus.VERIFIED.value)
        return ReportAggregator.generate_summary(reports, **area)

    def update_review_status(
        self, report_id: str, new_status_str: str, *, category=None, severity=None
    ) -> Optional[Tuple[Dict[str, Any], VerificationEvent]]:
        """
        Updates review status (e.g., 'verified', 'rejected', 'duplicate').

        Returns:
            A tuple of (public_report_dict, verification_event) on success,
            or None if the report was not found.
        """
        try:
            status_enum = ReviewStatus(new_status_str.lower().strip())
        except ValueError:
            valid = sorted([s.value for s in ReviewStatus])
            raise ReportValidationError([f"Invalid review status: '{new_status_str}'. Must be one of {valid}."])

        if category is not None and category not in [c.value for c in IncidentCategory]:
            raise ReportValidationError(["Invalid incident category."])
        if severity is not None and (type(severity) is not int or not 1 <= severity <= 5):
            raise ReportValidationError(["Severity must be an integer from 1 to 5."])
        updated = self.store.update_review_status(report_id, status_enum, category=category, severity=severity)
        if updated is None:
            return None

        # Build a privacy-safe verification event describing the change
        previous_status = getattr(updated, "previous_review_status", ReviewStatus.PENDING)
        event = build_verification_event(updated, previous_status, status_enum)

        return updated.to_public_dict(), event

    def vote_on_report(self, report_id: str, vote: str, *, user_id: str) -> Optional[Tuple[Dict[str, Any], bool]]:
        """Record or switch a single community 'still_issue' or 'fixed' vote for a signed-in user."""
        if not user_id:
            raise ReportValidationError(["Sign in is required to vote."])
        normalized = (vote or "").strip().lower()
        if normalized not in ("still_issue", "fixed"):
            raise ReportValidationError(["Vote must be 'still_issue' or 'fixed'."])
        existing = self.store.get_report(report_id)
        if not existing or existing.review_status != ReviewStatus.VERIFIED:
            return None
        updated = self.store.record_vote(report_id, normalized, user_id=user_id)
        if not updated:
            return None
        changed = bool(getattr(updated, "vote_changed", True))
        return updated.to_public_dict(user_vote=normalized), changed

    def export_verified_reports_for_safety_engine(self) -> List[Dict[str, Any]]:
        """
        Export helper designed for Member 1 integration.
        Returns only human-verified reports in the schema expected by SafetyEngine.
        """
        verified_reports = self.store.list_reports(status=ReviewStatus.VERIFIED.value)
        return [report.to_safety_record() for report in verified_reports]
