# Night mode and route preferences

The planner offers a night-mode toggle, ranking controls and custom safety-factor weights. Night mode increases emphasis on lighting and emergency access. Custom weights are validated by the API and passed through to scoring. The interface remembers relevant preferences locally.

Users can swap origin and destination and select a route for a journey. The planner exposes loading and error states for route requests.

Implementation: `frontend/src/App.jsx`, `src/config/weights.py`, `src/api/routes_routing.py`, `src/services/route_ranking.py`.
