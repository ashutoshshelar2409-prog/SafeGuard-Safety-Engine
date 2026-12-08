from src.processing.dataset_updater import deduplicate_rows
from src.processing.route_processing import route_evidence
from src.services.places_service import search_places


def test_coverage_depends_on_length_and_separate_indicators():
    middle = {"latitude": 12.97, "longitude": 77.59}
    records = {"crime": [middle, middle], "lighting": [middle]}
    short = [middle, {**middle, "longitude": 77.591}]
    covered = route_evidence(short, records, 0.15)
    assert covered["eligible"]
    assert covered["supported_percent"] == 100
    assert covered["factors"]["crime"]["sites"] == 1
    long = [middle, {**middle, "longitude": 77.62}]
    assert not route_evidence(long, records, 0.15)["eligible"]
    assert not route_evidence(short, {"crime": [middle, middle]}, 0.15)["eligible"]


def test_osm_refresh_updates_moved_feature():
    old = {"osm_id": "way/123", "latitude": 12.97, "longitude": 77.59}
    new = {**old, "latitude": 12.971}
    assert deduplicate_rows("infrastructure", [old, new]) == [new]


def test_local_search_returns_distinct_bengaluru_destinations():
    places = search_places("Cubbon Park", allow_remote=False)
    assert places[0]["name"] == "Cubbon Park"
    assert all(p["source"].startswith("https://www.openstreetmap.org/node/") for p in places)
    assert len({p["id"] for p in places}) == len(places)
    assert search_places("Mumbai", allow_remote=False) == []
