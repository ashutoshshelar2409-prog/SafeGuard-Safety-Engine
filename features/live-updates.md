# Live verification updates

Server-sent events deliver report review and feedback updates to connected clients. The frontend can show a verification banner and refresh report data. Event summaries describe changes without exposing reporter personal information.

The event stream is `GET /api/events`. The event bus provides in-process publish/subscribe behavior. Implementation: `src/api/routes_events.py`, `src/services/event_bus.py`, `verification_events.py`, `frontend/src/App.jsx`.
