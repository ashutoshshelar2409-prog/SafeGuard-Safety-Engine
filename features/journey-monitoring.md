# Journey monitoring and risk assessment

Location analysis compares GPS fixes with the planned route and destination. It detects deviation, minor drift, prolonged stationary periods, delay and arrival. Poor GPS accuracy pauses deviation classification. Defaults include an 80 m deviation threshold, 100 m poor-accuracy threshold, five stationary minutes and a 50 m arrival geofence.

The contextual risk assessment combines route exposure, night segment conditions, deviation, nearby new verified reports, stationary behavior, overdue check-ins and data freshness. It returns a risk level, contributing factors, explanation, recommendation and confidence. An optional Gemini explanation can be used with a deterministic fallback. Risk is an estimate and does not establish that a person is in danger.

Use `POST /api/journeys/{id}/location` and `GET /api/journeys/{id}/risk`. Implementation: `src/services/journey_deviation_service.py`, `journey_risk_service.py`, `frontend/src/components/JourneyRiskCard.jsx`.
