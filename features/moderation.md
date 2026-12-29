# Report moderation

The moderator portal at `/admin` presents a report queue, map, summary and duplicate clusters. Moderators can filter reports and review them as verified, rejected or duplicate, including category and severity adjustments. Review changes invalidate cached route evaluations and can publish an update event.

Relevant endpoints include `GET /api/admin/reports`, `GET /api/admin/reports/summary` and `POST /api/reports/{report_id}/review`. Implementation: `frontend/src/components/AdminPortal.jsx`, `src/api/routes_reports.py`, `src/services/community_service.py`, `report_analysis.py`.
