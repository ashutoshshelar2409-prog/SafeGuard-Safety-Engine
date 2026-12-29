# Journey demonstration simulation

The active journey includes explicitly labeled demonstration controls. Scenarios cover on-route travel, deviation, stationary behavior, an overdue check-in and arrival. The simulation endpoint tags generated records as simulated and does not send real alerts.

Use `POST /api/journeys/{id}/simulate`. Implementation: `frontend/src/components/ActiveJourney.jsx`, `src/services/journey_service.py`, `src/models/journey.py`. Simulation is for demonstrations and must not be presented as real tracking.
