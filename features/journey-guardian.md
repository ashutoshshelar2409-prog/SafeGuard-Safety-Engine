# Safe Journey Guardian

A walker can start a journey from a selected route after giving consent. Setup captures the route snapshot, estimated duration, optional trusted contact, check-in interval and night mode. The active journey view displays the route, current location, journey status and event log.

Location updates are recorded during the active journey. The walker can complete or cancel the journey. Journey state is handled by the journey service and exposed under `/api/journeys`. The UI retains the local session needed to reopen the active journey.

Implementation: `frontend/src/components/JourneyModal.jsx`, `ActiveJourney.jsx`, `frontend/src/services/journeyApi.js`, `src/models/journey.py`, `src/services/journey_service.py`, `src/api/routes_journeys.py`. Tests include `tests/test_journey_guardian.py`.
