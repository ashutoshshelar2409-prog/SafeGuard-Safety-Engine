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


def downsample_coordinates(
    route_coords: List[Dict[str, float]],
    max_points: int = 80,
) -> List[Dict[str, float]]:
    """
    Downsample dense polylines for spatial scoring while preserving start, end,
    and overall route shape. Original coordinates stay untouched for map display.
    """
    if not route_coords or len(route_coords) <= max_points or max_points < 2:
        return route_coords
    step = (len(route_coords) - 1) / float(max_points - 1)
    indices = sorted({min(len(route_coords) - 1, int(round(i * step))) for i in range(max_points)})
    if indices[0] != 0:
        indices.insert(0, 0)
    if indices[-1] != len(route_coords) - 1:
        indices.append(len(route_coords) - 1)
    return [route_coords[i] for i in indices]


def _route_bounding_box(
    route_coords: List[Dict[str, float]],
    radius_km: float,
) -> Tuple[float, float, float, float]:
    """Compute a conservative lat/lon bounding box expanded by `radius_km`.
    Disables longitude clamping when a route crosses the antimeridian or nears a pole.
    """
    lats = [float(p["latitude"]) for p in route_coords]
    lons = [float(p["longitude"]) for p in route_coords]
    min_lat, max_lat = min(lats), max(lats)
    min_lon, max_lon = min(lons), max(lons)
    # 1 deg latitude ~ 111.0 km; use generous padding (1.1x) so edge points never drop
    pad_lat = (radius_km / 110.5) * 1.1
    out_min_lat = max(-90.0, min_lat - pad_lat)
    out_max_lat = min(90.0, max_lat + pad_lat)
    if (max_lon - min_lon) > 180.0 or out_max_lat > 85.0 or out_min_lat < -85.0:
        return out_min_lat, out_max_lat, -180.0, 180.0
    mid_lat = (min_lat + max_lat) * 0.5
    cos_lat = max(0.01, abs(math.cos(math.radians(mid_lat))))
    pad_lon = (radius_km / (111.0 * cos_lat)) * 1.1
    return out_min_lat, out_max_lat, min_lon - pad_lon, max_lon + pad_lon


def filter_data_near_route(
    route_coords: List[Dict[str, float]],
    data: Union[Any, List[Dict[str, Any]]],
    radius_km: float = 1.0,
    lat_col: str = "latitude",
    lon_col: str = "longitude"
) -> Union[Any, List[Dict[str, Any]]]:
    """
    Filters rows/items that are within `radius_km` of any point along the route.
    Applies a fast bounding-box pre-filter before exact great-circle distance checks.
    """
    if not route_coords:
        return data.iloc[0:0].copy() if (HAS_PANDAS and isinstance(data, pd.DataFrame)) else []

    min_lat, max_lat, min_lon, max_lon = _route_bounding_box(route_coords, radius_km)

    if HAS_PANDAS and isinstance(data, pd.DataFrame):
        if data.empty:
            return data.copy()

        mask = (
            (data[lat_col] >= min_lat)
            & (data[lat_col] <= max_lat)
            & (data[lon_col] >= min_lon)
            & (data[lon_col] <= max_lon)
        )
        candidates = data.loc[mask]
        if candidates.empty:
            return candidates.copy()

        nearby_indices = []
        for idx, lat, lon in zip(candidates.index, candidates[lat_col].to_numpy(), candidates[lon_col].to_numpy()):
            if find_minimum_distance_to_route(route_coords, float(lat), float(lon)) <= radius_km:
                nearby_indices.append(idx)

        return candidates.loc[nearby_indices].reset_index(drop=True)

    # Pure Python list of dicts fallback with fast bbox pre-check
    if isinstance(data, list):
        nearby_items = []
        for item in data:
            lat = float(item[lat_col])
            lon = float(item[lon_col])
            if lat < min_lat or lat > max_lat or lon < min_lon or lon > max_lon:
                continue
            if find_minimum_distance_to_route(route_coords, lat, lon) <= radius_km:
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


def segment_route_coordinates(
    route_coords: List[Dict[str, float]],
    segment_length_km: float = 0.3,
    max_segments: int = 20,
) -> List[List[Dict[str, float]]]:
    """
    Divide a route polyline into consecutive sub-segments of roughly `segment_length_km`
    for granular per-segment safety scoring and bottleneck detection.
    """
    if not route_coords:
        return []
    if len(route_coords) == 1:
        return [[dict(route_coords[0]), dict(route_coords[0])]]

    total_km = route_length_km(route_coords)
    if total_km <= 0.0:
        return [[dict(p) for p in route_coords]]

    effective_len = max(segment_length_km, total_km / max(1, max_segments))
    segments: List[List[Dict[str, float]]] = []
    current: List[Dict[str, float]] = [{"latitude": float(route_coords[0]["latitude"]), "longitude": float(route_coords[0]["longitude"])}]
    accumulated = 0.0

    for idx in range(len(route_coords) - 1):
        p1 = current[-1]
        p2 = {"latitude": float(route_coords[idx + 1]["latitude"]), "longitude": float(route_coords[idx + 1]["longitude"])}
        leg_km = haversine_distance(p1["latitude"], p1["longitude"], p2["latitude"], p2["longitude"])

        while leg_km > 1e-6 and (accumulated + leg_km) >= effective_len:
            needed = effective_len - accumulated
            ratio = needed / leg_km
            interp = {
                "latitude": round(p1["latitude"] + (p2["latitude"] - p1["latitude"]) * ratio, 6),
                "longitude": round(p1["longitude"] + (p2["longitude"] - p1["longitude"]) * ratio, 6),
            }
            current.append(interp)
            segments.append(current)
            current = [dict(interp)]
            p1 = interp
            leg_km = haversine_distance(p1["latitude"], p1["longitude"], p2["latitude"], p2["longitude"])
            accumulated = 0.0

        current.append(p2)
        accumulated += leg_km

    if len(current) >= 2:
        segments.append(current)
    elif segments and current:
        segments[-1].append(current[0])

    return segments or [[dict(p) for p in route_coords]]
