# Community incident reporting

Walkers can submit a location-based report with a description, category and optional photo. Categories are poor lighting, road hazard, harassment, suspicious activity, infrastructure problem and other. The form can use a picked map location or available GPS.

The backend validates report fields and handles photo attachments. New reports enter review; public listings and scoring use verified reports. Submission returns report metadata that can include classification suggestions.

Use `POST /api/reports` to submit and `GET /api/reports` to list verified reports. Implementation: `frontend/src/components/ReportModal.jsx`, `src/services/community_service.py`, `src/processing/report_validation.py`, `src/models/community_report.py`.
