# Route segment analysis

Routes are split into approximately 300 m segments for local safety evaluation. The response includes segment scores and a weakest segment so a favorable overall score does not hide a lower-scoring stretch. Segment scoring uses spatially relevant observations around the route.

The map and proportional segment bar show segment-level information. Selecting a segment lets the user inspect its location and score.

Implementation: `src/processing/route_processing.py`, `src/services/safety_engine.py`, `frontend/src/components/SegmentBar.jsx`, `RouteMap.jsx`. Tests include `tests/test_segmentation_and_weights.py`.
