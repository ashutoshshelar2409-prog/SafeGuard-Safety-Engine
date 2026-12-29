# Safety data processing and refresh

The pipeline validates dataset schemas and coordinate bounds, cleans missing values and duplicates, and normalizes metrics to a 0–100 scale. Route processing selects nearby records using spatial distance and a route buffer. Inputs include crime, lighting, emergency services, infrastructure and community reports.

A scheduled Overpass refresh retrieves supported OpenStreetMap data and processes updates with deduplication and atomic writes. Scheduler availability depends on server configuration and upstream access.

Implementation: `src/processing/`, `src/providers/overpass_provider.py`, `src/services/scheduler_service.py`. Tests include `tests/test_continuous_updates.py`.
