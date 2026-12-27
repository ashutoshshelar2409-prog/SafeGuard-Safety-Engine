"""
Tests for the Hybrid ML NLP Incident Classifier (TF-IDF + LogisticRegression).
"""

from fastapi.testclient import TestClient

from src.api.app import create_app
from src.services.ml_incident_classifier import (
    DEFAULT_DATASET_PATH,
    HybridIncidentClassifier,
    train_incident_model,
)
from src.storage.report_store import ReportStore


def test_train_incident_model_produces_metrics_and_artifact(tmp_path):
    model_file = str(tmp_path / "incident_nlp.joblib")
    bundle = train_incident_model(dataset_path=DEFAULT_DATASET_PATH, model_path=model_file)
    metrics = bundle["metrics"]

    assert metrics["train_samples"] > 0
    assert metrics["test_samples"] > 0
    assert 0.5 <= metrics["accuracy"] <= 1.0
    assert 0.5 <= metrics["macro_f1"] <= 1.0


def test_hybrid_classifier_predicts_unseen_paraphrase(tmp_path):
    model_file = str(tmp_path / "incident_nlp.joblib")
    clf = HybridIncidentClassifier(model_path=model_file, dataset_path=DEFAULT_DATASET_PATH)

    # Paraphrase with no exact PHRASE_PATTERNS match
    res = clf.classify("The footpath outside the college wall feels completely unilluminated tonight")
    assert res.suggested_category == "poor_lighting"
    assert res.confidence >= 0.45

    # Neutral non-safety text stays uncertain / other
    neutral = clf.classify("Picked up groceries and met my friend at the bakery")
    assert neutral.suggested_category == "other"
    assert neutral.needs_review is True


def test_api_classify_endpoint_returns_ml_probabilities_and_metrics():
    app = create_app(
        report_store=ReportStore(persistence_file=None, seed_file=None),
        enable_scheduler=False,
    )
    client = TestClient(app)

    bad = client.post("/api/reports/classify", json={"description": "   "})
    assert bad.status_code == 400

    resp = client.post(
        "/api/reports/classify",
        json={"description": "A stranger kept trailing me near the auto stand after dark"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["classification"]["suggested_category"] in ("harassment", "suspicious_activity")
    assert "ml_probabilities" in data
    assert "model_metrics" in data
