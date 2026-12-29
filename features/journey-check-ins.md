# Journey safety check-ins

The guardian schedules check-ins during an active journey. The walker can respond Safe, Need assistance or SOS. The interface displays the next check-in or a prompt when a response is due. A missed check-in contributes to contextual risk and can generate a journey alert.

Setup defaults to a 10-minute interval and 120-second grace period. Submit responses with `POST /api/journeys/{id}/check-in`. Implementation: `frontend/src/components/JourneyCheckIn.jsx`, `src/services/journey_service.py`, `src/models/journey.py`.

The server also evaluates pending check-ins every 15 seconds while the application scheduler is enabled. This requires a running server. The monitor records missed check-ins once per pending check-in. Multi-worker deployments need a single coordinated monitor to prevent duplicate processing.
