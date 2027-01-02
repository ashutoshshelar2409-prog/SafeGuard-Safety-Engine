"""
FastAPI Router for NCRB City & State/UT Crime Ratio Context Endpoints.
"""

from typing import Optional
from fastapi import APIRouter, Query, Request

from src.api.auth import ApiError

router = APIRouter()


@router.get("/crime-stats/cities")
def list_city_crime_stats(
    request: Request,
    sort_by: str = Query(default="total_crime_rate_2024"),
    order: str = Query(default="desc"),
):
    svc = request.app.state.crime_context_service
    descending = order.lower() != "asc"
    cities = svc.list_cities(sort_by=sort_by, descending=descending)
    return {
        "status": "success",
        "source_label": "NCRB Crime in India 2022–2024",
        "granularity": "city_level_aggregate",
        "metro_averages": svc.metro_averages,
        "count": len(cities),
        "cities": cities,
    }


@router.get("/crime-stats/cities/{city_name}")
def get_city_crime_stat(city_name: str, request: Request):
    svc = request.app.state.crime_context_service
    city = svc.get_city(city_name)
    if not city:
        raise ApiError(404, f"No NCRB crime context record found for city '{city_name}'.")
    return {
        "status": "success",
        "metro_averages": svc.metro_averages,
        "city": city,
    }


@router.get("/crime-stats/states")
def list_state_crime_stats(
    request: Request,
    ut: Optional[bool] = Query(default=None),
    sort_by: str = Query(default="total_crime_rate_2024"),
    order: str = Query(default="desc"),
):
    svc = request.app.state.crime_context_service
    descending = order.lower() != "asc"
    states = svc.list_states(union_territory_only=ut, sort_by=sort_by, descending=descending)
    return {
        "status": "success",
        "source_label": "NCRB Crime in India 2022–2024",
        "granularity": "state_ut_level_aggregate",
        "national_averages": svc.national_averages,
        "count": len(states),
        "states": states,
    }


@router.get("/crime-stats/nearest")
def get_nearest_city_crime_context(
    request: Request,
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    max_km: float = Query(default=60.0, gt=0.0, le=300.0),
):
    svc = request.app.state.crime_context_service
    ctx = svc.find_nearest_city_context(lat, lon, max_distance_km=max_km)
    return {
        "status": "success",
        "matched": ctx is not None,
        "metro_averages": svc.metro_averages,
        "city_crime_context": ctx,
    }
