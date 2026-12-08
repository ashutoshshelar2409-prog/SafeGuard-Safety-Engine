"""
Automated Dataset Validation, Cleaning, Deduplication & Atomic Persistence.

Reuses `src.processing.validation` and `src.processing.cleaning` to merge newly
collected OpenStreetMap/Overpass records with existing datasets, deduplicate
spatially, persist atomically, and maintain `dataset_metadata.json` freshness.
"""

import csv
import json
import logging
import os
import tempfile
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from src.processing.cleaning import clean_dataset
from src.processing.validation import (
    validate_emergency_data,
    validate_infrastructure_data,
    validate_lighting_data,
)
from src.providers.overpass_provider import OverpassFetchResult, OverpassProvider

logger = logging.getLogger(__name__)

METADATA_FILENAME = "dataset_metadata.json"

DATASET_SCHEMAS: Dict[str, Dict[str, Any]] = {
    "lighting": {
        "filename": "lighting.csv",
        "columns": ["area", "latitude", "longitude", "lighting_quality", "osm_id"],
        "required": ["latitude", "longitude", "lighting_quality"],
        "numeric": ["latitude", "longitude", "lighting_quality"],
        "defaults": {"area": "Unknown"},
        "validator": validate_lighting_data,
    },
    "emergency_services": {
        "filename": "emergency_services.csv",
        "columns": ["name", "type", "latitude", "longitude", "osm_id"],
        "required": ["latitude", "longitude", "type"],
        "numeric": ["latitude", "longitude"],
        "defaults": {"name": "Emergency Facility"},
        "validator": validate_emergency_data,
    },
    "infrastructure": {
        "filename": "infrastructure.csv",
        "columns": ["area", "latitude", "longitude", "road_condition", "pedestrian_access", "osm_id"],
        "required": ["latitude", "longitude", "road_condition", "pedestrian_access"],
        "numeric": ["latitude", "longitude", "road_condition", "pedestrian_access"],
        "defaults": {"area": "Unknown"},
        "validator": validate_infrastructure_data,
    },
}


def _read_existing_csv(path: str) -> List[Dict[str, Any]]:
    if not os.path.exists(path):
        return []
    rows: List[Dict[str, Any]] = []
    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(dict(row))
    return rows


def _dedup_key(dataset_name: str, row: Dict[str, Any]) -> Tuple[Any, ...]:
    """Spatial + semantic key (~11m grid at 4 decimal places) to deduplicate records."""
    lat = round(float(row["latitude"]), 4)
    lon = round(float(row["longitude"]), 4)
    if dataset_name == "emergency_services":
        return (lat, lon, str(row.get("type", "")).strip().lower(), str(row.get("name", "")).strip().lower())
    return (lat, lon, str(row.get("area", "")).strip().lower())


def deduplicate_rows(dataset_name: str, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Keep unique records, preferring later (newer) rows when spatial keys collide."""
    merged: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
    for row in rows:
        try:
            key = _dedup_key(dataset_name, row)
        except (KeyError, TypeError, ValueError):
            continue
        feature_id = row.get("osm_id")
        if feature_id:
            # A mapped feature may move or be renamed between refreshes.
            merged.pop(key, None)
            key = ("osm", feature_id)
        merged[key] = row
    return list(merged.values())


def _atomic_write_csv(path: str, columns: List[str], rows: List[Dict[str, Any]]) -> None:
    """Write CSV atomically using a temporary file and os.replace."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", suffix=".csv", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                writer.writerow({col: row.get(col, "") for col in columns})
        os.replace(tmp_path, path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise


def _atomic_write_json(path: str, payload: Dict[str, Any]) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
        os.replace(tmp_path, path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise


def load_dataset_metadata(data_dir: str = "data/raw") -> Dict[str, Any]:
    """Read dataset freshness metadata, synthesizing from file mtimes if missing."""
    meta_path = os.path.join(data_dir, METADATA_FILENAME)
    if os.path.exists(meta_path):
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception as exc:
            logger.warning("Failed to read %s: %s", meta_path, exc)

    # Local seed files have no verified fetch or observation time.
    datasets: Dict[str, Any] = {}
    for name, spec in DATASET_SCHEMAS.items():
        csv_path = os.path.join(data_dir, spec["filename"])
        if os.path.exists(csv_path):
            rows = _read_existing_csv(csv_path)
            datasets[name] = {
                "last_updated": None,
                "observed_at": None,
                "last_successful_fetch": None,
                "record_count": len(rows),
                "source": "local_seed",
                "status": "loaded",
            }
    return {"datasets": datasets, "last_sync_attempt": None, "last_sync_status": "idle"}


def compute_freshness_summary(data_dir: str = "data/raw") -> Dict[str, Any]:
    """Return human-readable freshness & age info for API responses."""
    meta = load_dataset_metadata(data_dir)
    datasets = meta.get("datasets", {})
    now = datetime.now(timezone.utc)
    ages: List[float] = []
    out_datasets: Dict[str, Any] = {}

    for name, info in datasets.items():
        last_iso = None
        if info.get("source") == "openstreetmap_overpass":
            last_iso = info.get("last_successful_fetch") or info.get("last_updated")
        age_seconds: Optional[float] = None
        freshness_state = "unknown"
        if last_iso:
            try:
                dt = datetime.fromisoformat(last_iso.replace("Z", "+00:00"))
                age_seconds = max(0.0, (now - dt).total_seconds())
                ages.append(age_seconds)
                if age_seconds <= 7200:
                    freshness_state = "fresh"
                elif age_seconds <= 86400:
                    freshness_state = "aging"
                else:
                    freshness_state = "stale"
            except ValueError:
                pass
        out_datasets[name] = {
            **info,
            "last_successful_fetch": last_iso,
            "observed_at": info.get("observed_at"),
            "age_seconds": round(age_seconds, 1) if age_seconds is not None else None,
            "freshness": freshness_state,
        }

    overall_age = max(ages) if ages else None
    if meta.get("last_sync_status") == "error":
        overall_status = "fallback"
    elif meta.get("last_sync_status") == "partial_error" or (ages and len(ages) < len(DATASET_SCHEMAS)):
        overall_status = "partial"
    elif overall_age is None:
        overall_status = "unknown"
    elif overall_age <= 7200:
        overall_status = "fresh"
    elif overall_age <= 86400:
        overall_status = "aging"
    else:
        overall_status = "stale"

    return {
        "overall_status": overall_status,
        "max_age_seconds": round(overall_age, 1) if overall_age is not None else None,
        "last_sync_attempt": meta.get("last_sync_attempt"),
        "last_sync_status": meta.get("last_sync_status", "idle"),
        "datasets": out_datasets,
    }


class DatasetUpdater:
    """
    Coordinates Overpass collection -> validation -> cleaning -> deduplication -> atomic save.
    """

    def __init__(
        self,
        data_dir: str = "data/raw",
        provider: Optional[OverpassProvider] = None,
    ):
        self.data_dir = data_dir
        self.provider = provider or OverpassProvider()

    def _clean_and_merge(
        self,
        dataset_name: str,
        incoming_rows: List[Dict[str, Any]],
    ) -> Tuple[List[Dict[str, Any]], bool]:
        """Validate, clean, merge with existing CSV, and deduplicate. Returns (rows, changed)."""
        spec = DATASET_SCHEMAS[dataset_name]
        csv_path = os.path.join(self.data_dir, spec["filename"])
        existing_rows = _read_existing_csv(csv_path)

        if not incoming_rows:
            return existing_rows, False

        combined = existing_rows + incoming_rows
        cleaned = clean_dataset(
            combined,
            required_columns=spec["required"],
            numeric_columns=spec["numeric"],
            defaults=spec["defaults"],
        )
        if hasattr(cleaned, "to_dict"):
            cleaned_rows = cleaned.to_dict(orient="records")
        else:
            cleaned_rows = list(cleaned)

        deduped = deduplicate_rows(dataset_name, cleaned_rows)
        spec["validator"](deduped)

        changed = len(deduped) != len(existing_rows) or bool(incoming_rows)
        return deduped, changed

    def run_update(self) -> Dict[str, Any]:
        """
        Execute one full update cycle.
        Never overwrites existing files if Overpass yields no valid data.
        """
        now_iso = datetime.now(timezone.utc).isoformat()
        meta = load_dataset_metadata(self.data_dir)
        meta["last_sync_attempt"] = now_iso

        fetch_result: OverpassFetchResult = self.provider.collect_city_data()
        updated_datasets: List[str] = []

        mapping = {
            "lighting": fetch_result.lighting,
            "emergency_services": fetch_result.emergency_services,
            "infrastructure": fetch_result.infrastructure,
        }

        for name, incoming in mapping.items():
            if not incoming:
                continue
            spec = DATASET_SCHEMAS[name]
            csv_path = os.path.join(self.data_dir, spec["filename"])
            try:
                merged_rows, changed = self._clean_and_merge(name, incoming)
                if changed and merged_rows:
                    _atomic_write_csv(csv_path, spec["columns"], merged_rows)
                    updated_datasets.append(name)
                    meta.setdefault("datasets", {})[name] = {
                        "last_updated": now_iso,
                        "last_successful_fetch": now_iso,
                        "observed_at": None,
                        "record_count": len(merged_rows),
                        "source": fetch_result.source,
                        "status": "fresh",
                    }
            except Exception as exc:
                msg = f"{name} merge/validation failed: {exc}"
                fetch_result.errors.append(msg)
                logger.error("Dataset update error for %s: %s", name, exc)

        if updated_datasets:
            meta["last_sync_status"] = "partial_error" if fetch_result.errors else "success"
        elif fetch_result.errors:
            meta["last_sync_status"] = "error"
        else:
            meta["last_sync_status"] = "no_changes"

        if fetch_result.errors:
            meta["last_errors"] = fetch_result.errors[-5:]
        else:
            meta.pop("last_errors", None)

        _atomic_write_json(os.path.join(self.data_dir, METADATA_FILENAME), meta)

        return {
            "status": meta["last_sync_status"],
            "updated_datasets": updated_datasets,
            "errors": fetch_result.errors,
            "timestamp": now_iso,
        }
