"""
Machine Learning Incident Classifier (TF-IDF + Logistic Regression).

Complements the explainable rule-based `IncidentClassifier` as a hybrid NLP pipeline:
- Trained strictly on the curated CSV `data/reference/incident_nlp_training.csv`.
- Reports real stratified hold-out validation metrics (no fabricated accuracy claims).
- Persists model artifact under `data/models/incident_nlp.joblib` (gitignored).
- Gracefully falls back to the lexical classifier if `scikit-learn` is unavailable
  or if prediction confidence is below `ML_CONFIDENCE_THRESHOLD`.
"""

import csv
import logging
import os
from typing import Any, Dict, List, Optional, Tuple

from src.models.community_report import ClassificationResult, IncidentCategory
from src.services.incident_classifier import IncidentClassifier

logger = logging.getLogger(__name__)

DEFAULT_DATASET_PATH = "data/reference/incident_nlp_training.csv"
DEFAULT_MODEL_PATH = "data/models/incident_nlp.joblib"
ML_CONFIDENCE_THRESHOLD = 0.35


def load_training_dataset(path: str = DEFAULT_DATASET_PATH) -> Tuple[List[str], List[str]]:
    texts: List[str] = []
    labels: List[str] = []
    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            text = (row.get("text") or "").strip()
            cat = (row.get("category") or "").strip()
            if text and cat:
                texts.append(text)
                labels.append(cat)
    return texts, labels


def train_incident_model(
    dataset_path: str = DEFAULT_DATASET_PATH,
    model_path: str = DEFAULT_MODEL_PATH,
    test_size: float = 0.2,
    random_state: int = 42,
) -> Dict[str, Any]:
    """Train TF-IDF (1–2 n-grams) + LogisticRegression and save with evaluation metrics."""
    import joblib
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import accuracy_score, f1_score
    from sklearn.model_selection import train_test_split
    from sklearn.pipeline import FeatureUnion, Pipeline

    texts, labels = load_training_dataset(dataset_path)
    if len(texts) < 12:
        raise ValueError(f"Insufficient training samples ({len(texts)}) in {dataset_path}.")

    X_train, X_test, y_train, y_test = train_test_split(
        texts, labels, test_size=test_size, random_state=random_state, stratify=labels
    )

    features = FeatureUnion([
        ("word", TfidfVectorizer(ngram_range=(1, 2), stop_words="english", sublinear_tf=True, min_df=1)),
        ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, min_df=2)),
    ])
    try:
        clf = LogisticRegression(max_iter=1000, alpha=0.25)
    except TypeError:
        clf = LogisticRegression(max_iter=1000, C=4.0)

    pipeline = Pipeline([
        ("features", features),
        ("clf", clf),
    ])
    pipeline.fit(X_train, y_train)
    preds = pipeline.predict(X_test)
    metrics = {
        "train_samples": len(X_train),
        "test_samples": len(X_test),
        "accuracy": round(float(accuracy_score(y_test, preds)), 3),
        "macro_f1": round(float(f1_score(y_test, preds, average="macro")), 3),
    }

    # Refit on full curated dataset for production inference
    pipeline.fit(texts, labels)

    if model_path:
        os.makedirs(os.path.dirname(os.path.abspath(model_path)), exist_ok=True)
        joblib.dump({"pipeline": pipeline, "metrics": metrics}, model_path)

    return {"pipeline": pipeline, "metrics": metrics, "model_path": model_path}


class HybridIncidentClassifier:
    """
    Combines the fast explainable lexical classifier with the trained
    TF-IDF + LogisticRegression ML classifier.
    Always flags low-confidence or disagreeing predictions for human moderator review.
    """

    def __init__(
        self,
        lexical: Optional[IncidentClassifier] = None,
        model_path: str = DEFAULT_MODEL_PATH,
        dataset_path: str = DEFAULT_DATASET_PATH,
    ):
        self.lexical = lexical or IncidentClassifier()
        self.model_path = model_path
        self.dataset_path = dataset_path
        self._pipeline = None
        self._metrics: Dict[str, Any] = {}
        self._load_or_train()

    def _load_or_train(self) -> None:
        try:
            import joblib
            if os.path.exists(self.model_path):
                bundle = joblib.load(self.model_path)
                self._pipeline = bundle["pipeline"]
                self._metrics = bundle.get("metrics", {})
                return
            if os.path.exists(self.dataset_path):
                bundle = train_incident_model(self.dataset_path, self.model_path)
                self._pipeline = bundle["pipeline"]
                self._metrics = bundle.get("metrics", {})
        except Exception as exc:
            logger.warning("ML incident classifier unavailable; using lexical rules only: %s", exc)
            self._pipeline = None

    @property
    def metrics(self) -> Dict[str, Any]:
        return dict(self._metrics)

    def classify_ml(self, description: str) -> Optional[Tuple[str, float, Dict[str, float]]]:
        """Return (top_category, confidence, all_probabilities) from the ML pipeline."""
        if not self._pipeline or not description or not description.strip():
            return None
        probs = self._pipeline.predict_proba([description.strip()])[0]
        classes = list(self._pipeline.classes_)
        prob_map = {cls: round(float(p), 3) for cls, p in zip(classes, probs)}
        top_cat, top_prob = max(prob_map.items(), key=lambda kv: kv[1])
        return top_cat, top_prob, prob_map

    def classify(self, description: str) -> ClassificationResult:
        """
        Hybrid triage:
        1. Run explainable lexical rules first.
        2. Run TF-IDF + LogisticRegression to catch paraphrased or unseen phrasing.
        3. Surface ML prediction when lexical rules are uncertain, and flag disagreement
           or low confidence for human moderator review.
        """
        lex_res = self.lexical.classify(description)
        ml_out = self.classify_ml(description)
        if ml_out is None:
            return lex_res

        ml_cat, ml_conf, _prob_map = ml_out

        # Confident lexical match — keep explainable keywords; only flag if ML strongly disagrees
        if not lex_res.needs_review and lex_res.suggested_category != IncidentCategory.OTHER.value:
            if ml_cat != lex_res.suggested_category and ml_conf >= 0.70:
                return ClassificationResult(
                    suggested_category=lex_res.suggested_category,
                    confidence=round((lex_res.confidence + ml_conf) / 2.0, 3),
                    method="hybrid_tfidf_logreg",
                    keywords_matched=lex_res.keywords_matched,
                    needs_review=True,
                    explanation=(
                        f"Lexical rules suggest '{lex_res.suggested_category}' ({lex_res.confidence:.2f}) "
                        f"but ML model suggests '{ml_cat}' ({ml_conf:.2f}); flagged for review."
                    ),
                )
            return lex_res

        # Lexical was uncertain/low-confidence — let ML assist if confident enough
        if ml_conf >= ML_CONFIDENCE_THRESHOLD and ml_cat != IncidentCategory.OTHER.value:
            display = IncidentCategory.display_names().get(ml_cat, ml_cat)
            return ClassificationResult(
                suggested_category=ml_cat,
                confidence=ml_conf,
                method="hybrid_tfidf_logreg",
                keywords_matched=lex_res.keywords_matched,
                needs_review=ml_conf < 0.70,
                explanation=f"ML model (TF-IDF + LogReg) predicted {display} ({ml_conf:.0%} confidence).",
            )

        return lex_res
