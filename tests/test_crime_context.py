"""
Tests for NCRB 2022–2024 City & State/UT Crime Ratio Context Service and API.
"""

import csv
from fastapi.testclient import TestClient

from src.api.app import create_app
from src.models.route import Route
from src.providers.routing_provider import MockRoutingProvider
from src.services.crime_context_service import (
    CrimeContextService,
    DEFAULT_CITIES_CSV,
    DEFAULT_STATES_CSV,
)
from src.services.routing_service import RoutingService
from src.services.safety_engine_adapter import SafetyEngineAdapter


def test_ncrb_csv_counts_and_arithmetic_integrity():
    with open(DEFAULT_STATES_CSV, encoding="utf-8", newline="") as f:
        states = list(csv.DictReader(f))
    with open(DEFAULT_CITIES_CSV, encoding="utf-8", newline="") as f:
        cities = list(csv.DictReader(f))

    assert len(states) == 36
    assert len(cities) == 19

    for row in cities:
        assert int(row["ipc_bns_2024_ipc"]) + int(row["ipc_bns_2024_bns"]) == int(row["ipc_bns_2024"])
        assert int(row["ipc_bns_2024"]) + int(row["sll_2024"]) == int(row["total_crime_2024"])


def test_city_ratios_trends_and_nearest_lookup():
    svc = CrimeContextService()

    pune = svc.get_city("Pune")
    assert pune is not None
    assert pune["total_crime_rate_2024"] == 367.5
    assert pune["total_crime_ratio_vs_metro_avg"] is not None
    assert pune["state_comparison"]["state_ut"] == "Maharashtra"
    assert pune["granularity"] == "city_level_aggregate"

    # Pune FC Road matches Pune
    near_pune = svc.find_nearest_city_context(18.5236, 73.8401)
    assert near_pune is not None
    assert near_pune["city"] == "Pune"

    # Remote ocean coordinate returns None (no fabricated data)
    assert svc.find_nearest_city_context(0.0, 0.0) is None


def test_crime_stats_api_and_routing_integration():
    route = Route(
        route_id="r_pune",
        distance_km=1.1,
        duration_minutes=14.0,
        coordinates=[
            {"latitude": 18.5236, "longitude": 73.8401},
            {"latitude": 18.5308, "longitude": 73.8474},
        ],
    )
    routing = RoutingService(
        provider=MockRoutingProvider(routes_to_return=[route]),
        adapter=SafetyEngineAdapter(data_dir="data/raw"),
    )
    client = TestClient(create_app(routing_service=routing, enable_scheduler=False))

    cities_res = client.get("/api/crime-stats/cities?sort_by=total_crime_rate_2024&order=desc")
    assert cities_res.status_code == 200
    cities_data = cities_res.json()
    assert cities_data["count"] == 19
    assert cities_data["cities"][0]["city"] == "Delhi"

    pune_res = client.get("/api/crime-stats/cities/Pune")
    assert pune_res.status_code == 200
    assert pune_res.json()["city"]["ipc_bns_2024"] == 13708

    assert client.get("/api/crime-stats/cities/UnknownCity").status_code == 404

    states_res = client.get("/api/crime-stats/states?ut=true")
    assert states_res.status_code == 200
    assert states_res.json()["count"] == 8

    nearest_res = client.get("/api/crime-stats/nearest?lat=19.0596&lon=72.8295")
    assert nearest_res.status_code == 200
    assert nearest_res.json()["city_crime_context"]["city"] == "Mumbai"

    # Routing endpoint attaches city_crime_context without breaking existing fields
    calc = client.post(
        "/api/routes/calculate",
        json={
            "origin": {"latitude": 18.5236, "longitude": 73.8401},
            "destination": {"latitude": 18.5308, "longitude": 73.8474},
        },
    )
    assert calc.status_code == 200
    payload = calc.json()
    assert payload["city_crime_context"]["city"] == "Pune"
