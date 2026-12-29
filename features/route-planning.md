# Route planning and comparison

Users choose an origin and destination and request alternative routes. The backend fetches route geometry through the routing provider, evaluates candidates and returns ranked results. Custom coordinate routes can also be compared through the API.

Fastest ranks by duration, then distance. Safest ranks supported routes by safety score. Balanced combines safety with normalized travel time. Sparse routes do not receive safest or balanced ranks. Route cards expose distance, duration, score and recommendation badges.

Use `POST /api/routes/calculate` or `POST /api/routes/compare`. The request can include night mode, ranking preference and custom weights. Provider errors and no-route results are surfaced to the caller.

Implementation: `src/services/routing_service.py`, `route_ranking.py`, `src/providers/routing_provider.py`, `src/api/routes_routing.py`, `frontend/src/components/RouteCard.jsx`.
