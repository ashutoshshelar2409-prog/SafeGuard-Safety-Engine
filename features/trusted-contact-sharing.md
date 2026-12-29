# Trusted contact sharing

A journey can include a trusted contact and generate a read-only sharing link. The shared view displays journey status, route, latest location and safety alerts within the shared scope. The walker can revoke a contact link from the active journey.

The shared data endpoint is `GET /api/shared/journeys/{token}`. Revocation uses `POST /api/journeys/{id}/contacts/{contact_id}/revoke`. Sharing a link is a separate action from delivering an external notification.

Implementation: `frontend/src/components/TrustedContactView.jsx`, `ActiveJourney.jsx`, `src/services/journey_service.py`, `src/api/routes_journeys.py`.
