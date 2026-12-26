"""
Tests for upgraded Street Lighting Analysis (#11):
- Light-density weighting per 100 m
- Fusion with active verified darkness reports (respecting 15-day expiry & Fixed votes)
- Backwards compatibility with legacy callers
"""

from datetime import datetime, timedelta, timezone

from src.scoring.lighting_score import calculate_lighting_score


def test_light_density_per_100m_distinguishes_sparse_vs_well_lit():
    one_lamp = [{"lighting_quality": 85.0}]
    twenty_lamps = [{"lighting_quality": 85.0} for _ in range(20)]

    score_one = calculate_lighting_score(one_lamp, route_km=1.0)
    score_twenty = calculate_lighting_score(twenty_lamps, route_km=1.0)

    assert score_twenty == 85.0
    assert score_one < 40.0
    assert score_twenty > score_one


def test_verified_darkness_reports_reduce_lighting_score():
    now = datetime(2026, 12, 23, 0, 0, tzinfo=timezone.utc)
    lamps = [{"lighting_quality": 85.0} for _ in range(20)]

    base = calculate_lighting_score(lamps, route_km=1.0, now=now)
    dark_report = [{
        "report_type": "poor_lighting",
        "severity": 3,
        "timestamp": now.isoformat(),
    }]
    with_dark = calculate_lighting_score(lamps, route_km=1.0, darkness_reports=dark_report, now=now)
    assert with_dark < base

    # Expired (>15 days) and resolved reports do not reduce lighting score
    expired = [{"report_type": "poor_lighting", "severity": 5, "timestamp": (now - timedelta(days=20)).isoformat()}]
    resolved = [{"report_type": "streetlight_failure", "severity": 5, "timestamp": now.isoformat(), "fixed_votes": 3, "still_issue_votes": 0}]
    assert calculate_lighting_score(lamps, route_km=1.0, darkness_reports=expired, now=now) == base
    assert calculate_lighting_score(lamps, route_km=1.0, darkness_reports=resolved, now=now) == base


def test_legacy_call_without_kwargs_unchanged():
    assert calculate_lighting_score([{"lighting_quality": 70.0}]) == 70.0
    assert calculate_lighting_score([]) == 50.0
