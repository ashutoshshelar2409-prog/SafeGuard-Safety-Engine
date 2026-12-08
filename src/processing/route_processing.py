"""
Route Processing Module.
Calculates spatial proximity between route coordinates and safety data points using Haversine distance.
"""

import math
from typing import List, Dict, Any, Union, Tuple

try:
    import pandas as pd
    HAS_PANDAS = True
except ImportError:
    HAS_PANDAS = False


def haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """
    Calculates the great-circle distance between two points on the Earth's surface in kilometers.

    Args:
        lat1, lon1: Coordinates of point 1 in degrees.
        lat2, lon2: Coordinates of point 2 in degrees.

    Returns:
        float: Distance in kilometers.
    """
    R = 6371.0  # Earth's radius in kilometers

    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)

    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) *
         math.sin(dlon / 2) ** 2)
    a = min(1.0, max(0.0, a))
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    return R * c


def route_length_km(
    coordinates: List[Union[Dict[str, float], Tuple[float, float], List[float]]]
) -> float:
    """
    Computes total route distance in kilometers as the sum of Haversine distances
    between consecutive coordinate points.

    Args:
        coordinates: List of geographical coordinate points.

    Returns:
        float: Total length of the route in kilometers.
    """
    if not coordinates or len(coordinates) < 2:
        return 0.0

    total_km = 0.0
    for i in range(len(coordinates) - 1):
        p1 = coordinates[i]
        p2 = coordinates[i + 1]

        # Extract lat/lon for point 1
        if isinstance(p1, dict):
            lat1 = float(p1.get("latitude", p1.get("lat", 0.0)))
            lon1 = float(p1.get("longitude", p1.get("lng", p1.get("lon", 0.0))))
        elif isinstance(p1, (list, tuple)) and len(p1) >= 2:
            lat1, lon1 = float(p1[0]), float(p1[1])
        else:
            continue

        # Extract lat/lon for point 2
        if isinstance(p2, dict):
            lat2 = float(p2.get("latitude", p2.get("lat", 0.0)))
            lon2 = float(p2.get("longitude", p2.get("lng", p2.get("lon", 0.0))))
        elif isinstance(p2, (list, tuple)) and len(p2) >= 2:
            lat2, lon2 = float(p2[0]), float(p2[1])
        else:
            continue

        total_km += haversine_distance(lat1, lon1, lat2, lon2)

    return float(round(total_km, 4))


def find_minimum_distance_to_route(
    route_coords: List[Dict[str, float]],
    target_lat: float,
    target_lon: float
) -> float:
    """
    Finds the minimum distance in km from a target coordinate to any point on the route.
    """
    if not route_coords:
        return math.inf

    def bearing(start, lat, lon):
        phi = math.radians(start["latitude"])
        end_phi = math.radians(lat)
        delta = math.radians(lon - start["longitude"])
        return math.atan2(math.sin(delta) * math.cos(end_phi),
                          math.cos(phi) * math.sin(end_phi)
                          - math.sin(phi) * math.cos(end_phi) * math.cos(delta))

    previous = route_coords[0]
    start_distance = haversine_distance(previous["latitude"], previous["longitude"], target_lat, target_lon)
    nearest = start_distance
    for end in route_coords[1:]:
        lat, lon = end["latitude"], end["longitude"]
        length = haversine_distance(previous["latitude"], previous["longitude"], lat, lon)
        end_distance = haversine_distance(lat, lon, target_lat, target_lon)
        nearest = min(nearest, end_distance)
        # Project onto the great-circle arc; outside the arc an endpoint is closest.
        angle = start_distance / 6371.0
        delta = bearing(previous, target_lat, target_lon) - bearing(previous, lat, lon)
        along = math.atan2(math.sin(angle) * math.cos(delta), math.cos(angle)) * 6371.0
        if 0 < along < length:
            cross = math.sin(angle) * math.sin(delta)
            nearest = min(nearest, abs(math.asin(max(-1.0, min(1.0, cross)))) * 6371.0)
        previous, start_distance = end, end_distance
    return nearest


def filter_data_near_route(
    route_coords: List[Dict[str, float]],
    data: Union[Any, List[Dict[str, Any]]],
    radius_km: float = 1.0,
    lat_col: str = "latitude",
    lon_col: str = "longitude"
) -> Union[Any, List[Dict[str, Any]]]:
    """
    Filters rows/items that are within `radius_km` of any point along the route.
    """
    if HAS_PANDAS and isinstance(data, pd.DataFrame):
        if data.empty:
            return data.copy()

        nearby_indices = []
        for idx, row in data.iterrows():
            min_dist = find_minimum_distance_to_route(route_coords, row[lat_col], row[lon_col])
            if min_dist <= radius_km:
                nearby_indices.append(idx)

        return data.loc[nearby_indices].reset_index(drop=True)

    # Pure Python list of dicts fallback
    if isinstance(data, list):
        nearby_items = []
        for item in data:
            lat = item[lat_col]
            lon = item[lon_col]
            min_dist = find_minimum_distance_to_route(route_coords, lat, lon)
            if min_dist <= radius_km:
                nearby_items.append(item)
        return nearby_items

    return data


def filter_reports_near_route(
    route_coords: List[Dict[str, float]],
    reports: List[Dict[str, Any]],
    radius_km: float = 1.0
) -> List[Dict[str, Any]]:
    """
    Filters community report JSON objects that fall within `radius_km` of the route.
    """
    return filter_data_near_route(route_coords, reports, radius_km=radius_km)


def route_evidence(coordinates, observations, radius_km):
    """Estimate length coverage at midpoints spaced at most 75 metres apart."""
    core = {"lighting", "crime", "infrastructure"}
    points = {}
    for factor, rows in observations.items():
        records = rows.to_dict("records") if hasattr(rows, "to_dict") else rows
        points[factor] = {(float(r["latitude"]), float(r["longitude"])) for r in records}
    lengths = dict.fromkeys(points, 0.0)
    supported = total = 0.0
    for start, end in zip(coordinates, coordinates[1:]):
        lat, lon = start["latitude"], start["longitude"]
        dy, dx = end["latitude"] - lat, end["longitude"] - lon
        length = haversine_distance(lat, lon, end["latitude"], end["longitude"])
        steps = max(1, math.ceil(length / 0.075))
        for step in range(steps):
            t = (step + 0.5) / steps
            matched = {factor for factor, locations in points.items()
                       if any(haversine_distance(lat + t * dy, lon + t * dx, y, x) <= radius_km
                              for y, x in locations)}
            for factor in matched:
                lengths[factor] += length / steps
            if len(core & matched) >= 2:
                supported += length / steps
        total += length
    return {"radius_m": int(radius_km * 1000),
            "supported_percent": round(100 * supported / total, 2) if total else 0,
            "eligible": total > 0 and supported >= total / 2,
            "map_points": [{"factor": factor, "latitude": lat, "longitude": lon}
                           for factor in ("lighting", "crime", "infrastructure")
                           for lat, lon in sorted(points.get(factor, ()))],
            "factors": {k: {"sites": len(points[k]),
                            "percent": round(100 * v / total, 1) if total else 0}
                        for k, v in lengths.items()}}
