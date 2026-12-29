# Verified reports and feedback

The community view lists verified reports with search and category filtering. Map popups and report cards allow feedback such as Still an issue or Fixed. Votes update resolution state and affect report influence on route scores.

Community scoring decays report impact over time with a 7.5-day half-life and 15-day expiry. Verified lighting reports also influence the lighting factor. Votes use `POST /api/reports/{report_id}/vote`; summary data is available from `GET /api/reports/summary`.

Implementation: `src/scoring/community_score.py`, `lighting_score.py`, `src/services/community_service.py`, `frontend/src/components/ReportCard.jsx`, `RouteMap.jsx`.
