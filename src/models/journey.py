"""
Pydantic models and enums for Safe Journey Guardian.
All inputs are strictly validated before reaching services or SQLite storage.
"""

from enum import Enum
import hashlib
import secrets
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, field_validator


class JourneyStatus(str, Enum):
    ACTIVE = "active"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class CheckInStatus(str, Enum):
    PENDING = "pending"
    SAFE = "safe"
    NEED_ASSISTANCE = "need_assistance"
    SOS = "sos"
    MISSED = "missed"


class RiskLevel(str, Enum):
    LOW = "Low"
    MODERATE = "Moderate"
    HIGH = "High"
    CRITICAL = "Critical"


def generate_secure_token() -> str:
    """Generate a cryptographically secure, URL-safe, unguessable token."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Hash a capability/sharing token using SHA-256 for storage."""
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


class JourneyCoord(BaseModel):
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    name: Optional[str] = Field(default=None, max_length=160)


class JourneyRoutePoint(BaseModel):
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)


class TrustedContactInput(BaseModel):
    contact_name: str = Field(..., min_length=1, max_length=100)
    contact_details: str = Field(..., min_length=3, max_length=160)

    @field_validator("contact_name", "contact_details")
    @classmethod
    def strip_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned


class SelectedRouteSnapshot(BaseModel):
    route_id: str = Field(..., min_length=1, max_length=120)
    label: Optional[str] = Field(default=None, max_length=80)
    distance_km: float = Field(default=0.0, ge=0.0, le=500.0)
    duration_minutes: float = Field(..., gt=0.0, le=1440.0)
    safety_score: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    data_coverage: Literal["supported", "sparse"] = "supported"
    breakdown: Dict[str, float] = Field(default_factory=dict)
    segments: List[Dict[str, Any]] = Field(default_factory=list, max_length=40)
    coordinates: List[JourneyRoutePoint] = Field(..., min_length=2, max_length=600)


class CreateJourneyRequest(BaseModel):
    origin: JourneyCoord
    destination: JourneyCoord
    selected_route: SelectedRouteSnapshot
    estimated_duration_minutes: Optional[float] = Field(default=None, gt=0.0, le=1440.0)
    trusted_contact: Optional[TrustedContactInput] = None
    checkin_interval_minutes: int = Field(default=10, ge=1, le=120)
    grace_period_seconds: int = Field(default=120, ge=30, le=900)
    deviation_threshold_m: float = Field(default=80.0, ge=20.0, le=500.0)
    night_mode: bool = False
    consent_given: bool
    is_simulated: bool = False
    user_id: Optional[str] = Field(default=None, max_length=128)


class LocationUpdateRequest(BaseModel):
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    accuracy: Optional[float] = Field(default=None, ge=0.0, le=50000.0)
    is_simulated: bool = False


class CheckInRequest(BaseModel):
    response: Literal["safe", "need_assistance", "sos"]
    note: Optional[str] = Field(default=None, max_length=240)


class SOSRequest(BaseModel):
    confirmed: bool
    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    accuracy: Optional[float] = Field(default=None, ge=0.0, le=50000.0)
    note: Optional[str] = Field(default=None, max_length=240)
    is_simulated: bool = False


class CompleteJourneyRequest(BaseModel):
    reason: Optional[str] = Field(default="arrived", max_length=120)


class SimulateEventRequest(BaseModel):
    scenario: Literal["on_route", "deviation", "stationary", "overdue_checkin", "arrival"]
