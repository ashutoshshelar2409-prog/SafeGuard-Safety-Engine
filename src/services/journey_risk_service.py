"""
Hybrid Contextual Journey Risk Assessment Service (Layers 2 & 3).

Layer 2 — Explainable deterministic scoring formula (0–100, higher = more risk):
    risk = base_route_exposure (0..50)
         + night_segment_delta (0..12)    # ONLY when after dark on a weaker segment (no double-count)
         + deviation_delta     (0..18)    # proportional to off-route distance vs threshold
         + realtime_report_delta (0..10)  # ONLY newly verified reports nearby after journey start
         + behavioral_delta    (0..10)    # prolonged stationary (0..5) + overdue check-in (0..5)
         + staleness_delta     (0..5)     # uncertainty adjustment for sparse/stale datasets

Layer 3 — Optional validated LLM explanation (Gemini API):
    Runs ONLY when `GEMINI_API_KEY` is configured and `SAFEGUARD_DISABLE_JOURNEY_LLM != "1"`.
    Receives ONLY structured, validated risk metrics (never raw PII, contacts, or street names).
    Strictly falls back to deterministic explanations on error, timeout, missing key, or invalid JSON.
"""

from datetime import datetime, timezone
import json
import logging
import os
from typing import Any, Callable, Dict, List, Optional
import urllib.error
import urllib.request

from src.utils.http_ssl import get_ssl_context

from src.models.journey import RiskLevel
from src.processing.route_processing import haversine_distance

logger = logging.getLogger(__name__)

LLMCaller = Callable[[Dict[str, Any]], Optional[Dict[str, str]]]


def _parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _risk_level_for_score(score: float) -> str:
    if score >= 75:
        return RiskLevel.CRITICAL.value
    if score >= 50:
        return RiskLevel.HIGH.value
    if score >= 25:
        return RiskLevel.MODERATE.value
    return RiskLevel.LOW.value


def _find_current_segment(route_segments: List[Dict[str, Any]], lat: float, lon: float) -> Optional[Dict[str, Any]]:
    if not route_segments:
        return None
    best_seg = None
    best_dist = float("inf")
    for seg in route_segments:
        for pt in seg.get("coordinates", []) or []:
            d = haversine_distance(lat, lon, float(pt["latitude"]), float(pt["longitude"]))
            if d < best_dist:
                best_dist = d
                best_seg = seg
    return best_seg if best_dist <= 0.6 else None


def _deterministic_explanation(
    *,
    risk_level: str,
    base_safety_score: Optional[float],
    data_coverage: str,
    is_night: bool,
    current_segment: Optional[Dict[str, Any]],
    deviation: Optional[Dict[str, Any]],
    new_verified_reports_nearby: int,
    overdue_checkin: bool,
    is_stale: bool,
) -> Dict[str, str]:
    reasons: List[str] = []
    if data_coverage == "sparse" or base_safety_score is None:
        reasons.append("local safety dataset coverage along this route is limited")
    elif base_safety_score >= 75:
        reasons.append(f"your selected route has a strong baseline safety score ({round(base_safety_score)}/100)")
    elif base_safety_score >= 50:
        reasons.append(f"your selected route has a moderate baseline safety score ({round(base_safety_score)}/100)")
    else:
        reasons.append(f"your selected route has a lower baseline safety score ({round(base_safety_score)}/100)")

    if deviation and deviation.get("is_deviated"):
        reasons.append(
            f"your location is about {round(deviation['distance_from_route_m'])} m off the planned route"
        )
    if deviation and deviation.get("is_stationary"):
        reasons.append(
            f"movement appears stationary for ~{deviation.get('stationary_duration_minutes', 0):.0f} minutes"
        )
    if is_night and current_segment and float(current_segment.get("safety_score", 60)) < 60:
        reasons.append(
            f"you are near a lower-scoring night segment (segment {current_segment.get('segment_index')})"
        )
    if new_verified_reports_nearby > 0:
        noun = "report was" if new_verified_reports_nearby == 1 else "reports were"
        reasons.append(f"{new_verified_reports_nearby} newly verified community {noun} added nearby")
    if overdue_checkin:
        reasons.append("your scheduled check-in is awaiting a response")
    if is_stale:
        reasons.append("background safety datasets may be older than the preferred refresh window")

    explanation = "Contextual estimate: " + "; ".join(reasons[:3]) + "."
    explanation = explanation[0].upper() + explanation[1:]

    if risk_level == RiskLevel.CRITICAL.value:
        recommendation = (
            "Pause in a well-lit public place if safe to do so, confirm your check-in, and consider contacting "
            "your trusted contact or local emergency services directly if you feel unsafe."
        )
    elif risk_level == RiskLevel.HIGH.value:
        recommendation = (
            "Stay alert, return to the planned route or move toward a busier well-lit road, and respond to "
            "your check-in or reach out to your trusted contact if you want support."
        )
    elif risk_level == RiskLevel.MODERATE.value:
        recommendation = (
            "Stay on your planned route where possible, keep an eye on upcoming segments, and check in as scheduled."
        )
    else:
        recommendation = (
            "Continue along your planned route and respond to check-in reminders as scheduled. "
            "Remember that estimates cannot guarantee personal safety."
        )

    return {"explanation": explanation, "recommendation": recommendation}


def _default_gemini_caller(structured_summary: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """
    Optional Gemini REST call using structured non-PII risk JSON only.
    Returns validated {"explanation": str, "recommendation": str} or None.
    """
    if os.environ.get("SAFEGUARD_DISABLE_JOURNEY_LLM", "").lower() in ("1", "true", "yes"):
        return None
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None

    model = os.environ.get("SAFEGUARD_GEMINI_MODEL", "gemini-2.0-flash").strip() or "gemini-2.0-flash"
    prompt = (
        "You explain contextual walking-route risk for Safora. "
        "Use ONLY the structured JSON facts provided. Never invent incidents, locations, crime data, or police contact claims. "
        "Never claim safety is guaranteed. Return strict JSON with keys 'explanation' (max 2 sentences) "
        "and 'recommendation' (max 2 calm sentences).\n\nFACTS:\n"
        + json.dumps(structured_summary, separators=(",", ":"))
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=4.5, context=get_ssl_context()) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        text = raw["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(text)
        if not isinstance(parsed, dict):
            return None
        exp = str(parsed.get("explanation", "")).strip()
        rec = str(parsed.get("recommendation", "")).strip()
        if not exp or not rec or len(exp) > 400 or len(rec) > 400:
            return None
        return {"explanation": exp, "recommendation": rec}
    except (urllib.error.URLError, TimeoutError, KeyError, IndexError, ValueError, json.JSONDecodeError) as exc:
        logger.debug("Optional LLM explanation skipped; using deterministic fallback: %s", type(exc).__name__)
        return None


def assess_journey_risk(
    *,
    journey: Dict[str, Any],
    latest_location: Optional[Dict[str, Any]] = None,
    deviation: Optional[Dict[str, Any]] = None,
    verified_reports: Optional[List[Dict[str, Any]]] = None,
    latest_checkin: Optional[Dict[str, Any]] = None,
    freshness_summary: Optional[Dict[str, Any]] = None,
    llm_caller: Optional[LLMCaller] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Produce an explainable 0–100 contextual journey risk assessment reusing
    SafeGuard's existing route score while adding real-time context without double-counting.
    """
    ref_now = now or datetime.now(timezone.utc)
    route = journey.get("selected_route") or {}
    base_safety_raw = journey.get("base_safety_score")
    if base_safety_raw is None:
        base_safety_raw = route.get("safety_score")
    data_coverage = str(route.get("data_coverage") or ("supported" if base_safety_raw is not None else "sparse"))
    base_safety_score = float(base_safety_raw) if base_safety_raw is not None else None

    # 1. Base route exposure (0..50 points) — neutral 25 when score is missing
    if base_safety_score is None or data_coverage == "sparse":
        base_exposure = 25.0
    else:
        base_exposure = round(((100.0 - max(0.0, min(100.0, base_safety_score))) / 100.0) * 50.0, 1)

    # 2. Dynamic night segment delta (0..12 points) — only on weaker-than-average segments after dark
    is_night = bool(journey.get("night_mode")) or ref_now.hour >= 18 or ref_now.hour < 6
    current_segment = None
    night_segment_delta = 0.0
    if latest_location:
        current_segment = _find_current_segment(
            route.get("segments") or [],
            float(latest_location["latitude"]),
            float(latest_location["longitude"]),
        )
        if is_night and current_segment is not None:
            seg_score = float(current_segment.get("safety_score", 60.0))
            baseline = base_safety_score if base_safety_score is not None else 60.0
            if seg_score < min(baseline, 65.0):
                deficit = min(40.0, min(baseline, 65.0) - seg_score)
                night_segment_delta = round((deficit / 40.0) * 12.0, 1)

    # 3. Deviation delta (0..18 points) — suppressed when GPS accuracy is poor
    deviation_delta = 0.0
    if deviation and not deviation.get("gps_accuracy_poor"):
        dist_m = float(deviation.get("distance_from_route_m", 0.0))
        thresh_m = max(20.0, float(deviation.get("deviation_threshold_m", 80.0)))
        if dist_m > thresh_m:
            ratio = min(1.0, (dist_m - thresh_m) / (thresh_m * 2.0))
            deviation_delta = round(8.0 + ratio * 10.0, 1)

    # 4. Real-time newly verified reports within 350 m after journey start (0..10 points)
    started_dt = _parse_iso(journey.get("started_at"))
    new_verified_nearby = 0
    if latest_location and verified_reports:
        u_lat = float(latest_location["latitude"])
        u_lon = float(latest_location["longitude"])
        for rep in verified_reports:
            try:
                d_km = haversine_distance(u_lat, u_lon, float(rep["latitude"]), float(rep["longitude"]))
            except (KeyError, TypeError, ValueError):
                continue
            if d_km > 0.35:
                continue
            rep_ts = _parse_iso(rep.get("verified_at") or rep.get("submission_timestamp"))
            if started_dt and rep_ts and rep_ts >= started_dt:
                new_verified_nearby += 1
    realtime_report_delta = min(10.0, new_verified_nearby * 5.0)

    # 5. Behavioral delta: stationary (0..5) + overdue check-in (0..5)
    stationary_delta = 5.0 if (deviation and deviation.get("is_stationary")) else 0.0
    overdue_checkin = False
    if latest_checkin and latest_checkin.get("status") in ("pending", "missed"):
        due_dt = _parse_iso(latest_checkin.get("due_at"))
        if (due_dt and ref_now > due_dt) or latest_checkin.get("status") == "missed":
            overdue_checkin = True
    checkin_delta = 5.0 if overdue_checkin else 0.0

    # 6. Freshness / sparse uncertainty adjustment (0..5)
    freshness_status = str((freshness_summary or {}).get("overall_status") or "unknown")
    is_stale = freshness_status in ("stale", "outdated")
    staleness_delta = 5.0 if is_stale else (3.0 if data_coverage == "sparse" else 0.0)

    total_risk = max(
        0.0,
        min(
            100.0,
            round(
                base_exposure
                + night_segment_delta
                + deviation_delta
                + realtime_report_delta
                + stationary_delta
                + checkin_delta
                + staleness_delta,
                1,
            ),
        ),
    )
    risk_level = _risk_level_for_score(total_risk)

    contributing_factors = {
        "historical_indicators": {
            "base_route_safety_score": round(base_safety_score, 1) if base_safety_score is not None else None,
            "base_route_risk_points": base_exposure,
            "data_coverage": data_coverage,
            "data_freshness": freshness_status,
        },
        "realtime_observations": {
            "night_conditions": is_night,
            "night_segment_risk_points": night_segment_delta,
            "current_segment_index": current_segment.get("segment_index") if current_segment else None,
            "current_segment_score": current_segment.get("safety_score") if current_segment else None,
            "deviation_risk_points": deviation_delta,
            "distance_from_route_m": deviation.get("distance_from_route_m") if deviation else None,
            "new_verified_reports_nearby": new_verified_nearby,
            "realtime_report_risk_points": realtime_report_delta,
            "stationary_risk_points": stationary_delta,
            "overdue_checkin_risk_points": checkin_delta,
            "staleness_risk_points": staleness_delta,
        },
    }

    deterministic = _deterministic_explanation(
        risk_level=risk_level,
        base_safety_score=base_safety_score,
        data_coverage=data_coverage,
        is_night=is_night,
        current_segment=current_segment,
        deviation=deviation,
        new_verified_reports_nearby=new_verified_nearby,
        overdue_checkin=overdue_checkin,
        is_stale=is_stale,
    )

    caller = llm_caller if llm_caller is not None else _default_gemini_caller
    llm_input = {
        "risk_score": total_risk,
        "risk_level": risk_level,
        "base_safety_score": base_safety_score,
        "night_conditions": is_night,
        "distance_from_route_m": deviation.get("distance_from_route_m") if deviation else None,
        "is_deviated": bool(deviation.get("is_deviated")) if deviation else False,
        "is_stationary": bool(deviation.get("is_stationary")) if deviation else False,
        "new_verified_reports_nearby": new_verified_nearby,
        "overdue_checkin": overdue_checkin,
        "data_coverage": data_coverage,
        "data_freshness": freshness_status,
    }
    llm_result = None
    try:
        llm_result = caller(llm_input)
    except Exception:
        llm_result = None

    if llm_result and isinstance(llm_result, dict) and llm_result.get("explanation") and llm_result.get("recommendation"):
        explanation = str(llm_result["explanation"]).strip()[:400]
        recommendation = str(llm_result["recommendation"]).strip()[:400]
        provider = "gemini_validated"
    else:
        explanation = deterministic["explanation"]
        recommendation = deterministic["recommendation"]
        provider = "deterministic"

    confidence = "medium" if (data_coverage == "supported" and not is_stale) else "low"

    return {
        "risk_score": total_risk,
        "risk_level": risk_level,
        "contributing_factors": contributing_factors,
        "explanation": explanation,
        "recommendation": recommendation,
        "provider": provider,
        "data_freshness": freshness_status,
        "confidence": confidence,
        "is_estimate_disclaimer": "Contextual estimate only; never guarantees personal safety.",
        "assessed_at": ref_now.isoformat(),
    }
