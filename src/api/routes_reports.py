"""
FastAPI Router for Community Incident Reports, Moderator Review, and Evidence Uploads.
"""

import os
import re
from typing import Optional
from fastapi import APIRouter, Request
from fastapi.responses import FileResponse

from src.api.auth import (
    ApiError,
    is_admin_authorized,
    optional_clerk_user,
    require_clerk_user,
)
from src.api.routes_routing import _read_json_object
from src.processing.report_validation import ReportValidationError
from src.services.report_analysis import find_duplicate_clusters

router = APIRouter()

_MAX_REPORT_BODY_BYTES = 2 * 1024 * 1024  # 2 MB for optional base64 photo attachment
_UPLOAD_NAME_RE = re.compile(r"^(rep_[a-zA-Z0-9]+\.(?:jpg|png|webp))$")


def _parse_spatial_params(request: Request) -> tuple[Optional[float], Optional[float], Optional[float]]:
    params = request.query_params
    try:
        lat = float(params["lat"]) if "lat" in params else None
        lon = float(params["lon"]) if "lon" in params else None
        radius_km = float(params["radius_km"]) if "radius_km" in params else None
    except (ValueError, TypeError) as exc:
        raise ApiError(400, f"Invalid query parameter value: {exc}")
    return lat, lon, radius_km


@router.get("/admin/check")
def admin_check(request: Request):
    is_admin_authorized(request)
    return {"status": "ok", "authorized": True}


@router.get("/admin/reports")
def list_admin_reports(request: Request):
    is_admin_authorized(request)
    report_svc = request.app.state.report_service
    params = request.query_params
    lat, lon, radius_km = _parse_spatial_params(request)
    reports = report_svc.get_admin_reports(
        status=params.get("status"),
        category=params.get("category"),
        lat=lat,
        lon=lon,
        radius_km=radius_km,
        time_window=params.get("time_window"),
    )
    clusters = find_duplicate_clusters(reports)
    return {
        "status": "success",
        "count": len(reports),
        "reports": reports,
        "duplicate_clusters": clusters,
    }


@router.get("/admin/reports/summary")
def admin_reports_summary(request: Request):
    is_admin_authorized(request)
    report_svc = request.app.state.report_service
    lat, lon, radius_km = _parse_spatial_params(request)
    return {"status": "success", "summary": report_svc.get_summary(lat=lat, lon=lon, radius_km=radius_km)}


@router.get("/reports/summary")
def public_reports_summary(request: Request):
    report_svc = request.app.state.report_service
    lat, lon, radius_km = _parse_spatial_params(request)
    return {"status": "success", "summary": report_svc.get_public_summary(lat=lat, lon=lon, radius_km=radius_km)}


@router.post("/reports/classify")
async def classify_report_text(request: Request):
    """Run hybrid lexical + TF-IDF/LogisticRegression triage on report text."""
    body = await _read_json_object(request, max_bytes=16 * 1024)
    text = str(body.get("description") or body.get("text") or "").strip()
    if not text:
        raise ApiError(400, "Missing required 'description' field.")
    report_svc = request.app.state.report_service
    clf = report_svc.classifier
    res = clf.classify(text)
    payload = {"status": "success", "classification": res.to_dict()}
    if hasattr(clf, "classify_ml"):
        ml_out = clf.classify_ml(text)
        if ml_out is not None:
            payload["ml_probabilities"] = ml_out[2]
        if getattr(clf, "metrics", None):
            payload["model_metrics"] = clf.metrics
    return payload


@router.get("/reports")
def list_public_reports(request: Request):
    report_svc = request.app.state.report_service
    viewer = optional_clerk_user(request)
    params = request.query_params
    lat, lon, radius_km = _parse_spatial_params(request)
    reports = report_svc.get_public_reports(
        status="verified",
        category=params.get("category"),
        lat=lat,
        lon=lon,
        radius_km=radius_km,
        time_window=params.get("time_window"),
        viewer_user_id=viewer.user_id if viewer else None,
    )
    return {"status": "success", "count": len(reports), "reports": reports}


@router.post("/reports", status_code=201)
async def submit_report(request: Request):
    user = require_clerk_user(request, include_profile=True)
    limiter = getattr(request.app.state, "report_limiter", None)
    if limiter is not None:
        limiter.check(f"user:{user.user_id}", "report submissions", limit=5, window_seconds=600.0)
        client_host = request.client.host if request.client else "unknown"
        limiter.check(f"ip:{client_host}", "report submissions", limit=10, window_seconds=600.0)

    body = await _read_json_object(request, max_bytes=_MAX_REPORT_BODY_BYTES)
    report_svc = request.app.state.report_service
    try:
        report, meta = report_svc.submit_report(body, reporter=user.to_reporter_dict())
    except ReportValidationError as exc:
        raise ApiError(400, str(exc), errors=exc.errors)
    return {
        "status": "success",
        "message": "Community incident report submitted successfully.",
        "report": report.to_public_dict(),
        "metadata": meta,
    }


@router.get("/reports/{report_id}")
def get_public_report(report_id: str, request: Request):
    report_svc = request.app.state.report_service
    report = report_svc.get_report(report_id)
    if not report or not report.get("is_verified"):
        raise ApiError(404, f"Report '{report_id}' not found.")
    return {"status": "success", "report": report}


@router.post("/reports/{report_id}/review")
@router.patch("/reports/{report_id}/review")
async def review_report(report_id: str, request: Request):
    is_admin_authorized(request)
    body = await _read_json_object(request, max_bytes=100 * 1024)
    report_svc = request.app.state.report_service

    new_status = body.get("status") or body.get("review_status")
    if not new_status:
        raise ApiError(400, "Missing required 'status' field in review payload.")

    try:
        result = report_svc.update_review_status(
            report_id,
            str(new_status),
            category=body.get("category"),
            severity=body.get("severity"),
        )
    except ReportValidationError as exc:
        raise ApiError(400, str(exc), errors=exc.errors)

    if not result:
        raise ApiError(404, f"Report '{report_id}' not found.")

    updated, event = result
    routing_svc = getattr(request.app.state, "routing_service", None)
    if routing_svc is not None:
        routing_svc.invalidate_cache()
    event_bus = getattr(request.app.state, "event_bus", None)
    if event_bus is not None:
        event_bus.publish("report_verified", event.to_dict())

    return {
        "status": "success",
        "message": f"Report '{report_id}' review status updated to '{new_status}'.",
        "report": updated,
        "verification_event": event.to_dict(),
    }


@router.post("/reports/{report_id}/vote")
async def vote_report(report_id: str, request: Request):
    user = require_clerk_user(request, include_profile=False)
    limiter = getattr(request.app.state, "report_limiter", None)
    if limiter is not None:
        limiter.check(f"user:{user.user_id}", "votes", limit=20, window_seconds=60.0)

    body = await _read_json_object(request, max_bytes=4096)
    report_svc = request.app.state.report_service
    try:
        result = report_svc.vote_on_report(report_id, str(body.get("vote", "")), user_id=user.user_id)
    except ReportValidationError as exc:
        raise ApiError(400, str(exc), errors=exc.errors)
    if not result:
        raise ApiError(404, f"Verified report '{report_id}' not found.")

    updated, vote_changed = result
    if vote_changed:
        routing_svc = getattr(request.app.state, "routing_service", None)
        if routing_svc is not None:
            routing_svc.invalidate_cache()
        event_bus = getattr(request.app.state, "event_bus", None)
        if event_bus is not None:
            status_note = "marked resolved by walkers" if updated.get("is_resolved") else "community vote updated"
            event_bus.publish("report_verified", {
                "report_id": report_id,
                "summary": f"{updated.get('category_label', 'Report')} {status_note}",
                "is_resolved": bool(updated.get("is_resolved")),
            })

    return {
        "status": "success",
        "report": updated,
        "vote_changed": vote_changed,
        "user_vote": updated.get("user_vote"),
    }


@router.get("/uploads/{filename}")
def get_upload(filename: str, request: Request):
    is_admin_authorized(request)
    match = _UPLOAD_NAME_RE.match(filename)
    if not match:
        raise ApiError(404, "Uploaded image not found.")
    uploads_dir = os.path.abspath(os.environ.get("SAFEGUARD_UPLOADS_DIR") or "data/uploads")
    target = os.path.abspath(os.path.join(uploads_dir, match.group(1)))
    if not target.startswith(uploads_dir + os.sep) or not os.path.isfile(target):
        raise ApiError(404, "Uploaded image not found.")
    return FileResponse(target)
