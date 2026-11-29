"""
SQLite Database for Official Reporter Accounts (Clerk), Rewards, Leaderboard,
and Top-10 Discount Coupons.

Stores:
- users: Clerk-authenticated user profiles, points, report counts, and rank tier
- report_authors: Maps report_id -> clerk_user_id (kept private from public /api/reports)
- coupons: Discount coupon codes issued to Top-10 leaderboard contributors
"""

from datetime import datetime, timedelta, timezone
import os
import sqlite3
import threading
import uuid
from typing import Any, Dict, List, Optional


RANK_TIERS = [
    (600, "City Protector"),
    (300, "Night Sentinel"),
    (150, "Guardian"),
    (50, "Pathfinder"),
    (0, "Scout"),
]

POINTS_SUBMIT = 10
POINTS_PHOTO_BONUS = 15
POINTS_VERIFIED_BONUS = 40


def compute_rank_tier(points: int) -> str:
    for threshold, title in RANK_TIERS:
        if points >= threshold:
            return title
    return "Scout"


class RewardsDatabase:
    """Thread-safe SQLite store for users, report attribution, leaderboard, and coupons."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or os.environ.get("SAFEGUARD_DB_PATH") or "data/safeguard.db"
        self._lock = threading.RLock()
        self._conn = self._connect()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        if self.db_path != ":memory:":
            parent = os.path.dirname(self.db_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    clerk_user_id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    email TEXT DEFAULT '',
                    avatar_url TEXT DEFAULT '',
                    points INTEGER NOT NULL DEFAULT 0,
                    reports_submitted INTEGER NOT NULL DEFAULT 0,
                    reports_verified INTEGER NOT NULL DEFAULT 0,
                    photos_attached INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS report_authors (
                    report_id TEXT PRIMARY KEY,
                    clerk_user_id TEXT NOT NULL,
                    has_photo INTEGER NOT NULL DEFAULT 0,
                    verified_awarded INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS coupons (
                    code TEXT PRIMARY KEY,
                    clerk_user_id TEXT NOT NULL,
                    rank_position INTEGER NOT NULL,
                    discount_percent INTEGER NOT NULL,
                    issued_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def upsert_user(
        self,
        clerk_user_id: str,
        display_name: Optional[str] = None,
        email: Optional[str] = None,
        avatar_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Creates or updates a Clerk user profile without resetting their earned points."""
        uid = (clerk_user_id or "").strip()
        if not uid:
            raise ValueError("clerk_user_id is required")
        now = datetime.now(timezone.utc).isoformat()
        clean_name = (display_name or "").strip() or "Verified Walker"
        clean_email = (email or "").strip()
        clean_avatar = (avatar_url or "").strip()

        with self._lock:
            existing = self._conn.execute(
                "SELECT * FROM users WHERE clerk_user_id = ?", (uid,)
            ).fetchone()
            if existing is None:
                self._conn.execute(
                    """
                    INSERT INTO users (
                        clerk_user_id, display_name, email, avatar_url,
                        points, reports_submitted, reports_verified, photos_attached, updated_at
                    ) VALUES (?, ?, ?, ?, 0, 0, 0, 0, ?)
                    """,
                    (uid, clean_name, clean_email, clean_avatar, now),
                )
            else:
                self._conn.execute(
                    """
                    UPDATE users
                    SET display_name = ?,
                        email = COALESCE(NULLIF(?, ''), email),
                        avatar_url = COALESCE(NULLIF(?, ''), avatar_url),
                        updated_at = ?
                    WHERE clerk_user_id = ?
                    """,
                    (clean_name, clean_email, clean_avatar, now, uid),
                )
            self._conn.commit()
            return self.get_user_stats(uid)

    def record_submission(
        self,
        report_id: str,
        clerk_user_id: str,
        display_name: Optional[str] = None,
        email: Optional[str] = None,
        avatar_url: Optional[str] = None,
        has_photo: bool = False,
    ) -> Dict[str, Any]:
        """Links a submitted report to a Clerk user and awards submission points."""
        self.upsert_user(
            clerk_user_id=clerk_user_id,
            display_name=display_name,
            email=email,
            avatar_url=avatar_url,
        )
        now = datetime.now(timezone.utc).isoformat()
        earned = POINTS_SUBMIT + (POINTS_PHOTO_BONUS if has_photo else 0)
        with self._lock:
            existing = self._conn.execute(
                "SELECT report_id FROM report_authors WHERE report_id = ?", (report_id,)
            ).fetchone()
            if existing is None:
                self._conn.execute(
                    """
                    INSERT INTO report_authors (report_id, clerk_user_id, has_photo, verified_awarded, created_at)
                    VALUES (?, ?, ?, 0, ?)
                    """,
                    (report_id, clerk_user_id, 1 if has_photo else 0, now),
                )
                self._conn.execute(
                    """
                    UPDATE users
                    SET points = points + ?,
                        reports_submitted = reports_submitted + 1,
                        photos_attached = photos_attached + ?,
                        updated_at = ?
                    WHERE clerk_user_id = ?
                    """,
                    (earned, 1 if has_photo else 0, now, clerk_user_id),
                )
                self._conn.commit()
        stats = self.get_user_stats(clerk_user_id)
        stats["points_earned_now"] = earned
        return stats

    def award_verification_bonus(self, report_id: str) -> Optional[Dict[str, Any]]:
        """Awards verification bonus points once when a moderator verifies the report."""
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            row = self._conn.execute(
                "SELECT clerk_user_id, verified_awarded FROM report_authors WHERE report_id = ?",
                (report_id,),
            ).fetchone()
            if row is None or int(row["verified_awarded"]) == 1:
                return None
            uid = row["clerk_user_id"]
            self._conn.execute(
                "UPDATE report_authors SET verified_awarded = 1 WHERE report_id = ?",
                (report_id,),
            )
            self._conn.execute(
                """
                UPDATE users
                SET points = points + ?,
                    reports_verified = reports_verified + 1,
                    updated_at = ?
                WHERE clerk_user_id = ?
                """,
                (POINTS_VERIFIED_BONUS, now, uid),
            )
            self._conn.commit()
            return self.get_user_stats(uid)

    def get_leaderboard(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Returns top contributors sorted by points, then verified reports."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT clerk_user_id, display_name, avatar_url, points,
                       reports_submitted, reports_verified, photos_attached
                FROM users
                ORDER BY points DESC, reports_verified DESC, reports_submitted DESC, updated_at ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

        board: List[Dict[str, Any]] = []
        for idx, r in enumerate(rows, start=1):
            pts = int(r["points"])
            board.append({
                "rank": idx,
                "clerk_user_id": r["clerk_user_id"],
                "display_name": r["display_name"],
                "avatar_url": r["avatar_url"],
                "points": pts,
                "tier": compute_rank_tier(pts),
                "reports_submitted": int(r["reports_submitted"]),
                "reports_verified": int(r["reports_verified"]),
                "photos_attached": int(r["photos_attached"]),
                "coupon_eligible": idx <= 10 and pts > 0,
            })
        return board

    def get_user_stats(self, clerk_user_id: str) -> Dict[str, Any]:
        """Returns a user's points, tier, global leaderboard rank, and coupon if Top 10."""
        with self._lock:
            user = self._conn.execute(
                "SELECT * FROM users WHERE clerk_user_id = ?", (clerk_user_id,)
            ).fetchone()
            if user is None:
                return {
                    "clerk_user_id": clerk_user_id,
                    "display_name": "Verified Walker",
                    "points": 0,
                    "tier": "Scout",
                    "rank": None,
                    "reports_submitted": 0,
                    "reports_verified": 0,
                    "photos_attached": 0,
                    "coupon_eligible": False,
                    "coupon": None,
                }

            all_ordered = self._conn.execute(
                """
                SELECT clerk_user_id FROM users
                ORDER BY points DESC, reports_verified DESC, reports_submitted DESC, updated_at ASC
                """
            ).fetchall()
            rank_pos = next(
                (i for i, r in enumerate(all_ordered, start=1) if r["clerk_user_id"] == clerk_user_id),
                None,
            )
            pts = int(user["points"])
            eligible = bool(rank_pos is not None and rank_pos <= 10 and pts > 0)
            coupon_row = self._conn.execute(
                "SELECT * FROM coupons WHERE clerk_user_id = ? ORDER BY issued_at DESC LIMIT 1",
                (clerk_user_id,),
            ).fetchone()
            coupon = dict(coupon_row) if coupon_row else None

            return {
                "clerk_user_id": user["clerk_user_id"],
                "display_name": user["display_name"],
                "avatar_url": user["avatar_url"],
                "points": pts,
                "tier": compute_rank_tier(pts),
                "rank": rank_pos,
                "reports_submitted": int(user["reports_submitted"]),
                "reports_verified": int(user["reports_verified"]),
                "photos_attached": int(user["photos_attached"]),
                "coupon_eligible": eligible,
                "coupon": coupon,
            }

    def claim_top10_coupon(self, clerk_user_id: str) -> Dict[str, Any]:
        """Issues (or returns existing) discount coupon for a Top-10 ranked contributor."""
        stats = self.get_user_stats(clerk_user_id)
        if not stats["coupon_eligible"]:
            raise PermissionError("Top 10 rank with at least 1 report is required to claim a coupon.")

        if stats["coupon"]:
            return stats["coupon"]

        rank_pos = stats["rank"]
        discount = 25 if rank_pos == 1 else 20 if rank_pos <= 3 else 15
        code = f"SAFORA-T{rank_pos}-{uuid.uuid4().hex[:6].upper()}"
        now = datetime.now(timezone.utc)
        expires = now + timedelta(days=30)

        with self._lock:
            self._conn.execute(
                """
                INSERT INTO coupons (code, clerk_user_id, rank_position, discount_percent, issued_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (code, clerk_user_id, rank_pos, discount, now.isoformat(), expires.isoformat()),
            )
            self._conn.commit()
        return {
            "code": code,
            "clerk_user_id": clerk_user_id,
            "rank_position": rank_pos,
            "discount_percent": discount,
            "issued_at": now.isoformat(),
            "expires_at": expires.isoformat(),
        }
