"""
Persistent SQLite Store for Safe Journey Guardian.

Creates isolated journey tables and indexes inside the configured SQLite
database (`SAFEGUARD_DB_PATH`, default `data/reports.db`). Never stores
raw owner tokens or raw sharing tokens — only SHA-256 hashes.
"""

from datetime import datetime, timedelta, timezone
import json
import logging
import os
import sqlite3
import threading
from typing import Any, Dict, List, Optional
from uuid import uuid4

from src.models.journey import CheckInStatus, JourneyStatus, hash_token

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


class SqliteJourneyStore:
    """Thread-safe SQLite repository for Safe Journey Guardian entities."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or os.environ.get("SAFEGUARD_DB_PATH") or "data/reports.db"
        self.max_location_points = int(os.environ.get("SAFEGUARD_LOCATION_MAX_POINTS", "500"))
        self.retention_hours = float(os.environ.get("SAFEGUARD_JOURNEY_RETENTION_HOURS", "24"))
        self._lock = threading.RLock()
        self._conn = self._connect()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        if self.db_path != ":memory:":
            parent = os.path.dirname(os.path.abspath(self.db_path))
            if parent:
                os.makedirs(parent, exist_ok=True)
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS journeys (
                    id TEXT PRIMARY KEY,
                    user_id TEXT,
                    owner_token_hash TEXT NOT NULL,
                    origin_json TEXT NOT NULL,
                    destination_json TEXT NOT NULL,
                    selected_route_id TEXT NOT NULL,
                    selected_route_json TEXT NOT NULL,
                    base_safety_score REAL,
                    status TEXT NOT NULL,
                    night_mode INTEGER NOT NULL DEFAULT 0,
                    is_simulated INTEGER NOT NULL DEFAULT 0,
                    checkin_interval_minutes INTEGER NOT NULL DEFAULT 10,
                    grace_period_seconds INTEGER NOT NULL DEFAULT 120,
                    deviation_threshold_m REAL NOT NULL DEFAULT 80.0,
                    started_at TEXT NOT NULL,
                    expected_arrival_at TEXT NOT NULL,
                    completed_at TEXT,
                    expires_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS journey_contacts (
                    id TEXT PRIMARY KEY,
                    journey_id TEXT NOT NULL,
                    contact_name TEXT NOT NULL,
                    contact_details TEXT NOT NULL,
                    sharing_token_hash TEXT NOT NULL UNIQUE,
                    token_expiry TEXT NOT NULL,
                    revoked_at TEXT,
                    FOREIGN KEY (journey_id) REFERENCES journeys(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS journey_locations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    journey_id TEXT NOT NULL,
                    latitude REAL NOT NULL,
                    longitude REAL NOT NULL,
                    accuracy REAL,
                    is_simulated INTEGER NOT NULL DEFAULT 0,
                    recorded_at TEXT NOT NULL,
                    FOREIGN KEY (journey_id) REFERENCES journeys(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS journey_checkins (
                    id TEXT PRIMARY KEY,
                    journey_id TEXT NOT NULL,
                    due_at TEXT NOT NULL,
                    grace_until TEXT NOT NULL,
                    responded_at TEXT,
                    status TEXT NOT NULL,
                    note TEXT,
                    FOREIGN KEY (journey_id) REFERENCES journeys(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS journey_alerts (
                    id TEXT PRIMARY KEY,
                    journey_id TEXT NOT NULL,
                    alert_type TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    message TEXT NOT NULL,
                    delivery_status TEXT NOT NULL,
                    is_simulated INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (journey_id) REFERENCES journeys(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS journey_risk_assessments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    journey_id TEXT NOT NULL,
                    risk_score REAL NOT NULL,
                    risk_level TEXT NOT NULL,
                    contributing_factors_json TEXT NOT NULL,
                    explanation TEXT NOT NULL,
                    recommendation TEXT NOT NULL,
                    provider TEXT NOT NULL DEFAULT 'deterministic',
                    data_freshness TEXT,
                    assessed_at TEXT NOT NULL,
                    FOREIGN KEY (journey_id) REFERENCES journeys(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_journeys_status_expires ON journeys(status, expires_at);
                CREATE INDEX IF NOT EXISTS idx_contacts_journey ON journey_contacts(journey_id);
                CREATE INDEX IF NOT EXISTS idx_contacts_token_hash ON journey_contacts(sharing_token_hash);
                CREATE INDEX IF NOT EXISTS idx_locations_journey_time ON journey_locations(journey_id, recorded_at DESC);
                CREATE INDEX IF NOT EXISTS idx_checkins_journey_due ON journey_checkins(journey_id, due_at DESC);
                CREATE INDEX IF NOT EXISTS idx_alerts_journey_time ON journey_alerts(journey_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_risk_journey_time ON journey_risk_assessments(journey_id, assessed_at DESC);
                """
            )
            self._conn.commit()

    def _row_to_journey(self, row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "user_id": row["user_id"],
            "owner_token_hash": row["owner_token_hash"],
            "origin": json.loads(row["origin_json"]),
            "destination": json.loads(row["destination_json"]),
            "selected_route_id": row["selected_route_id"],
            "selected_route": json.loads(row["selected_route_json"]),
            "base_safety_score": row["base_safety_score"],
            "status": row["status"],
            "night_mode": bool(row["night_mode"]),
            "is_simulated": bool(row["is_simulated"]),
            "checkin_interval_minutes": int(row["checkin_interval_minutes"]),
            "grace_period_seconds": int(row["grace_period_seconds"]),
            "deviation_threshold_m": float(row["deviation_threshold_m"]),
            "started_at": row["started_at"],
            "expected_arrival_at": row["expected_arrival_at"],
            "completed_at": row["completed_at"],
            "expires_at": row["expires_at"],
        }

    def create_journey(
        self,
        *,
        journey_id: str,
        owner_token_hash: str,
        origin: Dict[str, Any],
        destination: Dict[str, Any],
        selected_route: Dict[str, Any],
        base_safety_score: Optional[float],
        expected_arrival_at: str,
        expires_at: str,
        checkin_interval_minutes: int,
        grace_period_seconds: int,
        deviation_threshold_m: float,
        night_mode: bool,
        is_simulated: bool,
        user_id: Optional[str] = None,
        started_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        ts = started_at or _utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO journeys (
                    id, user_id, owner_token_hash, origin_json, destination_json,
                    selected_route_id, selected_route_json, base_safety_score,
                    status, night_mode, is_simulated, checkin_interval_minutes,
                    grace_period_seconds, deviation_threshold_m,
                    started_at, expected_arrival_at, completed_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
                """,
                (
                    journey_id,
                    user_id,
                    owner_token_hash,
                    json.dumps(origin),
                    json.dumps(destination),
                    str(selected_route.get("route_id", "route")),
                    json.dumps(selected_route),
                    base_safety_score,
                    JourneyStatus.ACTIVE.value,
                    1 if night_mode else 0,
                    1 if is_simulated else 0,
                    int(checkin_interval_minutes),
                    int(grace_period_seconds),
                    float(deviation_threshold_m),
                    ts,
                    expected_arrival_at,
                    expires_at,
                ),
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM journeys WHERE id = ?", (journey_id,)).fetchone()
            return self._row_to_journey(row)

    def list_active_journey_ids(self) -> List[str]:
        """Return active journeys for periodic check-in evaluation."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT id FROM journeys WHERE status = ?", (JourneyStatus.ACTIVE.value,)
            ).fetchall()
        return [row["id"] for row in rows]

    def get_journey(self, journey_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM journeys WHERE id = ?", (journey_id,)).fetchone()
            if not row:
                return None
            return self._row_to_journey(row)

    def update_journey_status(
        self,
        journey_id: str,
        status: JourneyStatus,
        *,
        completed_at: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            self._conn.execute(
                "UPDATE journeys SET status = ?, completed_at = COALESCE(?, completed_at) WHERE id = ?",
                (status.value, completed_at, journey_id),
            )
            self._conn.commit()
            return self.get_journey(journey_id)

    def add_contact(
        self,
        *,
        journey_id: str,
        contact_name: str,
        contact_details: str,
        sharing_token_hash: str,
        token_expiry: str,
    ) -> Dict[str, Any]:
        cid = f"cnt_{uuid4().hex[:12]}"
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO journey_contacts (
                    id, journey_id, contact_name, contact_details,
                    sharing_token_hash, token_expiry, revoked_at
                ) VALUES (?, ?, ?, ?, ?, ?, NULL)
                """,
                (cid, journey_id, contact_name, contact_details, sharing_token_hash, token_expiry),
            )
            self._conn.commit()
        return {
            "id": cid,
            "journey_id": journey_id,
            "contact_name": contact_name,
            "contact_details": contact_details,
            "token_expiry": token_expiry,
            "revoked_at": None,
        }

    def list_contacts(self, journey_id: str, include_details: bool = True) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, journey_id, contact_name, contact_details, token_expiry, revoked_at FROM journey_contacts WHERE journey_id = ?",
                (journey_id,),
            ).fetchall()
        out = []
        for r in rows:
            item = {
                "id": r["id"],
                "journey_id": r["journey_id"],
                "contact_name": r["contact_name"],
                "token_expiry": r["token_expiry"],
                "revoked_at": r["revoked_at"],
                "is_active": r["revoked_at"] is None,
            }
            if include_details:
                item["contact_details"] = r["contact_details"]
            out.append(item)
        return out

    def get_contact_by_token(self, raw_token: str) -> Optional[Dict[str, Any]]:
        token_digest = hash_token(raw_token)
        with self._lock:
            row = self._conn.execute(
                "SELECT id, journey_id, contact_name, sharing_token_hash, token_expiry, revoked_at FROM journey_contacts WHERE sharing_token_hash = ?",
                (token_digest,),
            ).fetchone()
            return dict(row) if row else None

    def revoke_contact(self, journey_id: str, contact_id: str) -> bool:
        now_iso = _utc_now_iso()
        with self._lock:
            cur = self._conn.execute(
                "UPDATE journey_contacts SET revoked_at = COALESCE(revoked_at, ?) WHERE journey_id = ? AND id = ?",
                (now_iso, journey_id, contact_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def revoke_all_contacts(self, journey_id: str) -> int:
        now_iso = _utc_now_iso()
        with self._lock:
            cur = self._conn.execute(
                "UPDATE journey_contacts SET revoked_at = COALESCE(revoked_at, ?) WHERE journey_id = ?",
                (now_iso, journey_id),
            )
            self._conn.commit()
            return cur.rowcount

    def record_location(
        self,
        *,
        journey_id: str,
        latitude: float,
        longitude: float,
        accuracy: Optional[float] = None,
        is_simulated: bool = False,
        recorded_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        ts = recorded_at or _utc_now_iso()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO journey_locations (journey_id, latitude, longitude, accuracy, is_simulated, recorded_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (journey_id, float(latitude), float(longitude), accuracy, 1 if is_simulated else 0, ts),
            )
            # Cap retained points per journey to enforce location-retention bounds
            self._conn.execute(
                """
                DELETE FROM journey_locations
                WHERE journey_id = ? AND id NOT IN (
                    SELECT id FROM journey_locations
                    WHERE journey_id = ?
                    ORDER BY recorded_at DESC, id DESC
                    LIMIT ?
                )
                """,
                (journey_id, journey_id, self.max_location_points),
            )
            self._conn.commit()
            return {
                "id": cur.lastrowid,
                "journey_id": journey_id,
                "latitude": float(latitude),
                "longitude": float(longitude),
                "accuracy": accuracy,
                "is_simulated": bool(is_simulated),
                "recorded_at": ts,
            }

    def list_locations(self, journey_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, journey_id, latitude, longitude, accuracy, is_simulated, recorded_at
                FROM journey_locations
                WHERE journey_id = ?
                ORDER BY recorded_at DESC, id DESC
                LIMIT ?
                """,
                (journey_id, max(1, min(500, limit))),
            ).fetchall()
        out = [
            {
                "id": r["id"],
                "journey_id": r["journey_id"],
                "latitude": float(r["latitude"]),
                "longitude": float(r["longitude"]),
                "accuracy": r["accuracy"],
                "is_simulated": bool(r["is_simulated"]),
                "recorded_at": r["recorded_at"],
            }
            for r in rows
        ]
        out.reverse()
        return out

    def get_latest_location(self, journey_id: str) -> Optional[Dict[str, Any]]:
        locs = self.list_locations(journey_id, limit=1)
        return locs[0] if locs else None

    def create_checkin(
        self,
        *,
        journey_id: str,
        due_at: str,
        grace_until: str,
        status: CheckInStatus = CheckInStatus.PENDING,
    ) -> Dict[str, Any]:
        cid = f"chk_{uuid4().hex[:12]}"
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO journey_checkins (id, journey_id, due_at, grace_until, responded_at, status, note)
                VALUES (?, ?, ?, ?, NULL, ?, NULL)
                """,
                (cid, journey_id, due_at, grace_until, status.value),
            )
            self._conn.commit()
        return {
            "id": cid,
            "journey_id": journey_id,
            "due_at": due_at,
            "grace_until": grace_until,
            "responded_at": None,
            "status": status.value,
            "note": None,
        }

    def get_latest_checkin(self, journey_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT id, journey_id, due_at, grace_until, responded_at, status, note
                FROM journey_checkins
                WHERE journey_id = ?
                ORDER BY rowid DESC
                LIMIT 1
                """,
                (journey_id,),
            ).fetchone()
            return dict(row) if row else None

    def list_checkins(self, journey_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, journey_id, due_at, grace_until, responded_at, status, note
                FROM journey_checkins
                WHERE journey_id = ?
                ORDER BY due_at DESC, rowid DESC
                LIMIT ?
                """,
                (journey_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def update_checkin(
        self,
        checkin_id: str,
        *,
        status: CheckInStatus,
        responded_at: Optional[str] = None,
        note: Optional[str] = None,
        due_at: Optional[str] = None,
        grace_until: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            self._conn.execute(
                """
                UPDATE journey_checkins
                SET status = ?,
                    responded_at = COALESCE(?, responded_at),
                    note = COALESCE(?, note),
                    due_at = COALESCE(?, due_at),
                    grace_until = COALESCE(?, grace_until)
                WHERE id = ?
                """,
                (status.value, responded_at, note, due_at, grace_until, checkin_id),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT id, journey_id, due_at, grace_until, responded_at, status, note FROM journey_checkins WHERE id = ?",
                (checkin_id,),
            ).fetchone()
            return dict(row) if row else None

    def add_alert(
        self,
        *,
        journey_id: str,
        alert_type: str,
        severity: str,
        message: str,
        delivery_status: str,
        is_simulated: bool = False,
        created_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        aid = f"alt_{uuid4().hex[:12]}"
        ts = created_at or _utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO journey_alerts (id, journey_id, alert_type, severity, message, delivery_status, is_simulated, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (aid, journey_id, alert_type, severity, message, delivery_status, 1 if is_simulated else 0, ts),
            )
            self._conn.commit()
        return {
            "id": aid,
            "journey_id": journey_id,
            "alert_type": alert_type,
            "severity": severity,
            "message": message,
            "delivery_status": delivery_status,
            "is_simulated": bool(is_simulated),
            "created_at": ts,
        }

    def list_alerts(self, journey_id: str, limit: int = 30) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, journey_id, alert_type, severity, message, delivery_status, is_simulated, created_at
                FROM journey_alerts
                WHERE journey_id = ?
                ORDER BY created_at DESC, rowid DESC
                LIMIT ?
                """,
                (journey_id, limit),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "journey_id": r["journey_id"],
                "alert_type": r["alert_type"],
                "severity": r["severity"],
                "message": r["message"],
                "delivery_status": r["delivery_status"],
                "is_simulated": bool(r["is_simulated"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def record_risk_assessment(
        self,
        *,
        journey_id: str,
        risk_score: float,
        risk_level: str,
        contributing_factors: Dict[str, Any],
        explanation: str,
        recommendation: str,
        provider: str = "deterministic",
        data_freshness: Optional[str] = None,
        assessed_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        ts = assessed_at or _utc_now_iso()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO journey_risk_assessments (
                    journey_id, risk_score, risk_level, contributing_factors_json,
                    explanation, recommendation, provider, data_freshness, assessed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    journey_id,
                    round(float(risk_score), 1),
                    risk_level,
                    json.dumps(contributing_factors),
                    explanation,
                    recommendation,
                    provider,
                    data_freshness,
                    ts,
                ),
            )
            self._conn.commit()
        return {
            "id": cur.lastrowid,
            "journey_id": journey_id,
            "risk_score": round(float(risk_score), 1),
            "risk_level": risk_level,
            "contributing_factors": contributing_factors,
            "explanation": explanation,
            "recommendation": recommendation,
            "provider": provider,
            "data_freshness": data_freshness,
            "assessed_at": ts,
        }

    def get_latest_risk(self, journey_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM journey_risk_assessments
                WHERE journey_id = ?
                ORDER BY assessed_at DESC, id DESC
                LIMIT 1
                """,
                (journey_id,),
            ).fetchone()
            if not row:
                return None
            return {
                "id": row["id"],
                "journey_id": row["journey_id"],
                "risk_score": float(row["risk_score"]),
                "risk_level": row["risk_level"],
                "contributing_factors": json.loads(row["contributing_factors_json"]),
                "explanation": row["explanation"],
                "recommendation": row["recommendation"],
                "provider": row["provider"],
                "data_freshness": row["data_freshness"],
                "assessed_at": row["assessed_at"],
            }

    def prune_completed_locations(self, journey_id: str) -> int:
        """Retain only the final location point after a journey finishes/cancels."""
        with self._lock:
            cur = self._conn.execute(
                """
                DELETE FROM journey_locations
                WHERE journey_id = ? AND id NOT IN (
                    SELECT id FROM journey_locations
                    WHERE journey_id = ?
                    ORDER BY recorded_at DESC, id DESC
                    LIMIT 1
                )
                """,
                (journey_id, journey_id),
            )
            self._conn.commit()
            return cur.rowcount

    def cleanup_expired_records(self, now: Optional[datetime] = None) -> int:
        """Delete precise location rows for journeys past the retention window."""
        ref = now or datetime.now(timezone.utc)
        cutoff = ref - timedelta(hours=self.retention_hours)
        removed = 0
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, status, completed_at, expires_at FROM journeys"
            ).fetchall()
            for r in rows:
                end_dt = _parse_iso(r["completed_at"] or r["expires_at"])
                if end_dt and end_dt < cutoff:
                    cur = self._conn.execute("DELETE FROM journey_locations WHERE journey_id = ?", (r["id"],))
                    removed += cur.rowcount
            self._conn.commit()
        return removed
