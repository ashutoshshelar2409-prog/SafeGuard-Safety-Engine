# Incident classification

Text triage suggests an incident category using lexical rules and a trained TF-IDF plus logistic regression classifier. The classification endpoint can return rule results, model probabilities and model metrics when available. Suggestions assist report entry and moderation. Human review determines verification.

Use `POST /api/reports/classify` with description text. Implementation: `src/services/incident_classifier.py`, `ml_incident_classifier.py`, `frontend/src/components/ReportModal.jsx`. Tests include `tests/test_incident_classifier.py` and `test_ml_incident_classifier.py`.
