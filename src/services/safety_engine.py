"""
Safety Engine Service.
Main entry point for Member 1 safety processing pipeline.
Receives route object/dict and datasets, executes cleaning & normalization, calculates factor scores,
and generates transparent weighted final safety score output.
"""

import csv
import json
import os
import threading
from typing import Callable, Dict, Any, Optional, Union, List

try:
    import pandas as pd
    HAS_PANDAS = True
except ImportError:
    HAS_PANDAS = False

from src.models.route import Route
from src.processing.validation import (
    validate_crime_data,
    validate_lighting_data,
    validate_emergency_data,
    validate_infrastructure_data,
    validate_community_reports
)
from src.processing.cleaning import clean_dataset
from src.models.community_report import CommunityReport, ReviewStatus
from src.processing.route_processing import (
    downsample_coordinates,
    filter_data_near_route,
    filter_reports_near_route,
    route_length_km,
    segment_route_coordinates,
)
from src.scoring.crime_score import calculate_crime_score
from src.scoring.lighting_score import calculate_lighting_score
from src.scoring.emergency_score import calculate_emergency_score
from src.scoring.infrastructure_score import calculate_infrastructure_score
from src.scoring.community_score import calculate_community_score
from src.scoring.final_score import calculate_final_safety_score
from src.config.weights import FACTOR_WEIGHTS, get_weights, validate_weights


def load_csv_file(path: str) -> Any:
    """Helper to load CSV as DataFrame or List of Dicts depending on Pandas availability."""
    if not os.path.exists(path):
        return pd.DataFrame() if HAS_PANDAS else []

    if HAS_PANDAS:
        return pd.read_csv(path)

    rows = []
    with open(path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(row)
    return rows


class SafetyEngine:
    """
    Main Safety Score and Data Processing Engine for SafeGuard.
    """

    def __init__(
        self,
        data_dir: str = "data/raw",
        community_reports_provider: Optional[Callable[[], List[Dict[str, Any]]]] = None
    ):
        """
        Initialize SafetyEngine with default data directory path.

        Args:
            data_dir (str): Directory containing raw safety data files.
            community_reports_provider: Optional callable that returns a fresh list of
                verified community report dicts at analysis time. When provided the
                static JSON file is skipped in load_data() to avoid double-counting.
        """
        self.data_dir = data_dir
        self._community_reports_provider = community_reports_provider
        self._data_lock = threading.RLock()
        self.crime_df = pd.DataFrame() if HAS_PANDAS else []
        self.lighting_df = pd.DataFrame() if HAS_PANDAS else []
        self.emergency_df = pd.DataFrame() if HAS_PANDAS else []
        self.infrastructure_df = pd.DataFrame() if HAS_PANDAS else []
        self.community_reports = []  # used only when no provider is set

    def _current_reports(self) -> List[Dict[str, Any]]:
        """Returns the live community reports to use for scoring.

        If a provider callable was injected (live store path), call it fresh on
        every analysis so newly verified reports are included immediately.
        Otherwise fall back to the static list loaded from disk.
        """
        if self._community_reports_provider is not None:
            return self._community_reports_provider()
        return self.community_reports

    def reload_data(self) -> None:
        """Thread-safe hot-reload of raw safety datasets from disk."""
        with self._data_lock:
            self.load_data()

    def load_data(self) -> None:
        """Loads and validates default raw data files from the data directory."""
        with self._data_lock:
            self._load_data_unlocked()

    def _load_data_unlocked(self) -> None:
        crime_path = os.path.join(self.data_dir, "crime.csv")
        lighting_path = os.path.join(self.data_dir, "lighting.csv")
        emergency_path = os.path.join(self.data_dir, "emergency_services.csv")
        infra_path = os.path.join(self.data_dir, "infrastructure.csv")
        community_path = os.path.join(self.data_dir, "community_reports.json")

        if os.path.exists(crime_path):
            raw_crime = load_csv_file(crime_path)
            validate_crime_data(raw_crime)
            self.crime_df = clean_dataset(
                raw_crime,
                required_columns=["latitude", "longitude", "crime_count"],
                numeric_columns=["latitude", "longitude", "crime_count"],
                defaults={"crime_count": 0}
            )

        if os.path.exists(lighting_path):
            raw_lighting = load_csv_file(lighting_path)
            validate_lighting_data(raw_lighting)
            self.lighting_df = clean_dataset(
                raw_lighting,
                required_columns=["latitude", "longitude", "lighting_quality"],
                numeric_columns=["latitude", "longitude", "lighting_quality"],
                defaults={"lighting_quality": 50}
            )

        if os.path.exists(emergency_path):
            raw_emergency = load_csv_file(emergency_path)
            validate_emergency_data(raw_emergency)
            self.emergency_df = clean_dataset(
                raw_emergency,
                required_columns=["latitude", "longitude", "type"],
                numeric_columns=["latitude", "longitude"]
            )

        if os.path.exists(infra_path):
            raw_infra = load_csv_file(infra_path)
            validate_infrastructure_data(raw_infra)
            self.infrastructure_df = clean_dataset(
                raw_infra,
                required_columns=["latitude", "longitude", "road_condition", "pedestrian_access"],
                numeric_columns=["latitude", "longitude", "road_condition", "pedestrian_access"],
                defaults={"road_condition": 50, "pedestrian_access": 50}
            )

        # Only load community reports from disk when no live provider is injected.
        # With a provider the caller already owns the report store; loading from the
        # JSON file would double-count seed data.
        if self._community_reports_provider is None and os.path.exists(community_path):
            with open(community_path, "r", encoding="utf-8") as f:
                reports = json.load(f)
            validate_community_reports(reports)
            records = {row["report_id"]: CommunityReport.from_seed(row) for row in reports}
            self.community_reports = [
                report.to_safety_record() for report in records.values()
                if report.review_status == ReviewStatus.VERIFIED
            ]

    def analyze_route(
        self,
        route_input: Union[Route, Dict[str, Any], str],
        night_mode: bool = False,
        custom_weights: Optional[Dict[str, float]] = None,
        community_reports: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """
        Analyzes route safety and returns structured JSON output.

        Args:
            route_input (Route | dict | str): Route object, route dict, or path to route JSON file.

        Returns:
            Dict[str, Any]: Structured output dictionary containing route_id, safety_score, and factor breakdown.
        """
        # Parse route input into Route model
        if isinstance(route_input, Route):
            route = route_input
        elif isinstance(route_input, str):
            route = Route.from_json_file(route_input)
        elif isinstance(route_input, dict):
            route = Route.from_dict(route_input)
        else:
            raise ValueError("Invalid route_input provided. Expected Route object, dict, or JSON file path.")

        scoring_coords = downsample_coordinates(route.coordinates, max_points=80)
        reports_snapshot = community_reports if community_reports is not None else self._current_reports()

        with self._data_lock:
            # Ensure safety data is loaded
            is_empty = (self.crime_df.empty if HAS_PANDAS else len(self.crime_df) == 0)
            if is_empty and os.path.exists(os.path.join(self.data_dir, "crime.csv")):
                self.load_data()

            # Step 1: Filter safety data near the route buffer (with bbox pre-filter & downsampled polyline)
            nearby_crime = filter_data_near_route(scoring_coords, self.crime_df, radius_km=1.0)
            nearby_lighting = filter_data_near_route(scoring_coords, self.lighting_df, radius_km=1.0)
            nearby_infra = filter_data_near_route(scoring_coords, self.infrastructure_df, radius_km=1.0)
            nearby_community = filter_reports_near_route(scoring_coords, reports_snapshot, radius_km=1.0)
            emergency_df = self.emergency_df

        # Track data availability separately for each factor (do not assume missing data = safe)
        has_lighting = bool(not nearby_lighting.empty if hasattr(nearby_lighting, "empty") else len(nearby_lighting) > 0)
        has_crime = bool(not nearby_crime.empty if hasattr(nearby_crime, "empty") else len(nearby_crime) > 0)
        has_infra = bool(not nearby_infra.empty if hasattr(nearby_infra, "empty") else len(nearby_infra) > 0)
        has_community = bool(len(nearby_community) > 0)
        emergency_is_empty = (emergency_df.empty if hasattr(emergency_df, "empty") else len(emergency_df) == 0)
        has_emergency = not emergency_is_empty

        data_availability = {
            "lighting": has_lighting,
            "crime": has_crime,
            "emergency_access": has_emergency,
            "infrastructure": has_infra,
            "community": has_community
        }

        # Determine overall data quality indicator
        available_count = sum(1 for v in data_availability.values() if v)
        if available_count >= 4:
            data_quality = "sufficient_data"
            message = "Safety score calculated contextually based on available route safety parameters."
        elif available_count >= 2:
            data_quality = "limited_data"
            message = (
                "Safety score calculated with limited safety data coverage along this route. "
                "Missing factors use neutral defaults and do not reflect verified safety."
            )
        else:
            data_quality = "insufficient_data"
            message = (
                "Insufficient safety data available along this route. "
                "Scores are baseline estimates and do not reflect verified safety."
            )

        # Compute route length in km from coordinates (using sum of haversine distances)
        coords_len = route_length_km(route.coordinates)
        if coords_len <= 0.0 and getattr(route, "distance_km", 0.0) > 0.0:
            route_km = max(float(route.distance_km), 0.5)
        else:
            route_km = max(coords_len, 0.5)

        # Step 2: Calculate individual 0–100 factor scores (per-km for crime & community)
        breakdown = {
            "lighting": calculate_lighting_score(
                nearby_lighting,
                route_km=route_km,
                darkness_reports=nearby_community,
            ),
            "crime": calculate_crime_score(nearby_crime, route_km=route_km),
            "emergency_access": calculate_emergency_score(scoring_coords, emergency_df),
            "infrastructure": calculate_infrastructure_score(nearby_infra),
            "community": calculate_community_score(nearby_community, route_km=route_km)
        }

        # Step 3: Compute final weighted safety score
        if custom_weights is not None:
            validate_weights(custom_weights)
            active_weights = {k: float(custom_weights.get(k, 0.0)) for k in FACTOR_WEIGHTS}
            validate_weights(active_weights)
        else:
            active_weights = get_weights(night_mode=night_mode)
        final_score = calculate_final_safety_score(breakdown, active_weights)

        # Step 3b: Per-segment safety breakdown (300m sub-segments)
        segment_coords_list = segment_route_coordinates(route.coordinates, segment_length_km=0.3)
        segments: List[Dict[str, Any]] = []
        for idx, seg_coords in enumerate(segment_coords_list, start=1):
            seg_scoring_coords = downsample_coordinates(seg_coords, max_points=24)
            seg_len = max(route_length_km(seg_coords), 0.1)
            seg_crime = filter_data_near_route(seg_scoring_coords, nearby_crime, radius_km=0.4)
            seg_light = filter_data_near_route(seg_scoring_coords, nearby_lighting, radius_km=0.4)
            seg_infra = filter_data_near_route(seg_scoring_coords, nearby_infra, radius_km=0.4)
            seg_comm = filter_reports_near_route(seg_scoring_coords, nearby_community, radius_km=0.4)
            seg_breakdown = {
                "lighting": calculate_lighting_score(
                    seg_light,
                    route_km=seg_len,
                    darkness_reports=seg_comm,
                ),
                "crime": calculate_crime_score(seg_crime, route_km=max(seg_len, 0.5)),
                "emergency_access": calculate_emergency_score(seg_scoring_coords, emergency_df),
                "infrastructure": calculate_infrastructure_score(seg_infra),
                "community": calculate_community_score(seg_comm, route_km=max(seg_len, 0.5)),
            }
            seg_score = calculate_final_safety_score(seg_breakdown, active_weights)
            risk_level = "low" if seg_score >= 75 else ("moderate" if seg_score >= 50 else "high")
            segments.append({
                "segment_index": idx,
                "coordinates": seg_coords,
                "length_km": round(seg_len, 3),
                "safety_score": seg_score,
                "risk_level": risk_level,
            })

        weakest_segment = min(segments, key=lambda s: s["safety_score"]) if segments else None

        # Step 4: Return structured output format
        return {
            "route_id": route.route_id,
            "safety_score": final_score,
            "breakdown": breakdown,
            "weights": active_weights,
            "night_mode": night_mode,
            "data_availability": data_availability,
            "data_quality": data_quality,
            "segments": segments,
            "weakest_segment": (
                {
                    "segment_index": weakest_segment["segment_index"],
                    "safety_score": weakest_segment["safety_score"],
                    "risk_level": weakest_segment["risk_level"],
                }
                if weakest_segment
                else None
            ),
            "status": "success",
            "message": message
        }
