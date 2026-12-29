# Contextual safety scoring

The engine calculates a 0–100 weighted score from lighting, historical crime, emergency access, infrastructure and verified community reports. Higher scores indicate more favorable contextual signals. The score does not predict crime or guarantee safety.

Default weights in factor order are 25%, 25%, 15%, 15%, 20%. Night weights are 35%, 20%, 20%, 10%, 15%. Users can supply custom factor weights between 0 and 1 that sum to 1. The engine returns factor breakdowns alongside the aggregate. Coverage and freshness affect confidence.

Implementation: `src/scoring/`, `src/config/weights.py`, `src/services/safety_engine.py`, `safety_engine_adapter.py`. Tests include `tests/test_scoring.py` and `tests/test_safety_engine.py`.
