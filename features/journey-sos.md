# Journey SOS and alerts

The active journey provides an SOS action with confirmation and optional location context. The UI provides a regional emergency-number call link that the user can choose to open. SOS requests use `POST /api/journeys/{id}/sos`.

Alerts are recorded for shared viewing. An optional configured webhook can attempt external delivery. Status distinguishes in-app only, delivered webhook, failed delivery, no contacts and simulation. The system does not automatically call emergency services or guarantee SMS or email delivery. The emergency number defaults to 112 and is configurable.

Implementation: `frontend/src/components/JourneySOS.jsx`, `src/services/journey_alert_service.py`, `journey_service.py`.
