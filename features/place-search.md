# Place search and presets

The route planner offers autocomplete for starting points and destinations. Curated landmarks and night-walk presets cover Bengaluru, Pune and Mumbai. Search can use remote place lookup when enabled, with local curated results available as well. Users can select a suggestion or load a preset.

Endpoints are `GET /api/places/search?q=...` and `GET /api/places/presets`. Results supply names and coordinates for route requests.

Implementation: `src/services/places_service.py`, `frontend/src/App.jsx`. Tests include `tests/test_night_mode_and_places.py`.
