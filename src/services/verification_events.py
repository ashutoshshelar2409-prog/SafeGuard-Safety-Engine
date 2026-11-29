"""
Verification Event Service.

Generates privacy-safe, human-readable change descriptions when a moderator
updates a community report's review status.

Example outputs:
  "New verified lighting issue near the gate"
  "Road hazard report near Hadapsar main road was rejected"
  "Suspicious activity report near Kothrud bus depot marked as duplicate"

Privacy guarantees:
  - Reporter identity (IP, device, name, email) is NEVER included.
  - Only the category, a location hint from the description, and timestamps
    are surfaced.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from src.models.community_report import (
    CommunityReport,
    IncidentCategory,
    ReviewStatus,
)
from src.services.route_annotations import _extract_location_hint


# ---------------------------------------------------------------------------
# Human-readable category nouns (privacy-safe, no reporter info)
# ---------------------------------------------------------------------------

_CATEGORY_NOUNS: Dict[str, str] = {
    "poor_lighting": "lighting issue",
    "streetlight_failure": "lighting issue",
    "road_hazard": "road hazard report",
    "unsafe_road": "road hazard report",
    "infrastructure_problem": "infrastructure issue",
    "harassment": "safety concern",
    "suspicious_activity": "suspicious activity report",
    "other": "community observation",
}


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class VerificationEvent:
    """
    Immutable record describing a review-status transition in human terms.

    Fields are intentionally stripped of any reporter-identifying information.
    """
    report_id: str
    previous_status: str
    new_status: str
    category: str
    category_label: str
    location_hint: str
    report_time: Optional[str]
    event_timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    summary: str = ""
    is_newly_verified: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "report_id": self.report_id,
            "previous_status": self.previous_status,
            "new_status": self.new_status,
            "category": self.category,
            "category_label": self.category_label,
            "location_hint": self.location_hint,
            "report_time": self.report_time,
            "event_timestamp": self.event_timestamp,
            "summary": self.summary,
            "is_newly_verified": self.is_newly_verified,
        }


# ---------------------------------------------------------------------------
# Builder
# ---------------------------------------------------------------------------

def build_verification_event(
    report: CommunityReport,
    previous_status: ReviewStatus,
    new_status: ReviewStatus,
) -> VerificationEvent:
    """
    Create a :class:`VerificationEvent` from a report and a status transition.

    The *summary* field is a single human-readable sentence suitable for
    display on a route card or notification toast, e.g.:

        "New verified lighting issue near the gate"
        "Road hazard report near Hadapsar main road was rejected"
    """
    category_raw = report.category
    category_label = IncidentCategory.display_names().get(
        category_raw, "Other or uncertain"
    )
    category_noun = _CATEGORY_NOUNS.get(category_raw, "community observation")

    # Extract a short privacy-safe location hint from the description
    location_hint = _extract_location_hint(report.description)

    # Build the one-liner
    summary = _build_summary(
        category_noun=category_noun,
        location_hint=location_hint,
        previous_status=previous_status,
        new_status=new_status,
    )

    report_time = report.incident_time or report.submission_timestamp

    return VerificationEvent(
        report_id=report.report_id,
        previous_status=previous_status.value,
        new_status=new_status.value,
        category=category_raw,
        category_label=category_label,
        location_hint=location_hint,
        report_time=report_time,
        summary=summary,
        is_newly_verified=(new_status == ReviewStatus.VERIFIED and previous_status != new_status),
    )


def _build_summary(
    category_noun: str,
    location_hint: str,
    previous_status: ReviewStatus,
    new_status: ReviewStatus,
) -> str:
    """
    Compose a single human-readable sentence.

    Templates by transition:
      → verified:  "New verified {category_noun} {location_hint}"
      → rejected:  "{Category_noun} {location_hint} was rejected"
      → duplicate: "{Category_noun} {location_hint} marked as duplicate"
      → pending:   "{Category_noun} {location_hint} set back to pending review"
    """
    loc = f" {location_hint}" if location_hint else ""

    if previous_status == new_status:
        return f"Review status unchanged ({new_status.value})"
    if new_status == ReviewStatus.VERIFIED:
        return f"New verified {category_noun}{loc}"

    # Capitalise the noun when it starts the sentence
    noun_cap = category_noun[0].upper() + category_noun[1:]

    if new_status == ReviewStatus.REJECTED:
        return f"{noun_cap}{loc} was rejected"

    if new_status == ReviewStatus.DUPLICATE:
        return f"{noun_cap}{loc} marked as duplicate"

    # Fallback (e.g. verified → pending)
    return f"{noun_cap}{loc} set back to pending review"
