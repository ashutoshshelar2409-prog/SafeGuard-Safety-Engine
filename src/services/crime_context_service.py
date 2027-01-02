"""
NCRB City & State/UT Historical Crime Ratio & Context Service (2022–2024).

Reads verified aggregate datasets:
- `data/reference/ncrb_cities_detailed_2022_2024.csv` (19 metropolitan cities)
- `data/reference/ncrb_states_ut_crime_2022_2024.csv` (36 states & union territories)

Honesty guarantee:
These figures are **city-level / state-level aggregates per 1 lakh population**
(female population in lakhs for `crime_women_rate_2024`). They are NEVER
represented as street-level crime coordinates or injected as fake road pins.
"""

import csv
import logging
import os
from typing import Any, Dict, List, Optional, Tuple

from src.processing.route_processing import haversine_distance

logger = logging.getLogger(__name__)

DEFAULT_CITIES_CSV = "data/reference/ncrb_cities_detailed_2022_2024.csv"
DEFAULT_STATES_CSV = "data/reference/ncrb_states_ut_crime_2022_2024.csv"

# Approximate city-center coordinates + parent State/UT for the 19 NCRB metros
METRO_METADATA: Dict[str, Tuple[float, float, str]] = {
    "Ahmedabad": (23.0225, 72.5714, "Gujarat"),
    "Bengaluru": (12.9716, 77.5946, "Karnataka"),
    "Chennai": (13.0827, 80.2707, "Tamil Nadu"),
    "Coimbatore": (11.0168, 76.9558, "Tamil Nadu"),
    "Delhi": (28.6139, 77.2090, "Delhi"),
    "Ghaziabad": (28.6692, 77.4538, "Uttar Pradesh"),
    "Hyderabad": (17.3850, 78.4867, "Telangana"),
    "Indore": (22.7196, 75.8577, "Madhya Pradesh"),
    "Jaipur": (26.9124, 75.7873, "Rajasthan"),
    "Kanpur": (26.4499, 80.3319, "Uttar Pradesh"),
    "Kochi": (9.9312, 76.2673, "Kerala"),
    "Kolkata": (22.5726, 88.3639, "West Bengal"),
    "Kozhikode": (11.2588, 75.7804, "Kerala"),
    "Lucknow": (26.8467, 80.9462, "Uttar Pradesh"),
    "Mumbai": (19.0760, 72.8777, "Maharashtra"),
    "Nagpur": (21.1458, 79.0882, "Maharashtra"),
    "Patna": (25.5941, 85.1376, "Bihar"),
    "Pune": (18.5204, 73.8567, "Maharashtra"),
    "Surat": (21.1702, 72.8311, "Gujarat"),
}


def _to_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value: Any) -> Optional[int]:
    f = _to_float(value)
    return int(round(f)) if f is not None else None


def _pct_change(old_val: Optional[int], new_val: Optional[int]) -> Optional[float]:
    if old_val is None or new_val is None or old_val <= 0:
        return None
    return round(((new_val - old_val) / old_val) * 100.0, 1)


def _ratio(value: Optional[float], baseline: Optional[float]) -> Optional[float]:
    if value is None or baseline is None or baseline <= 0:
        return None
    return round(value / baseline, 2)


def _mean_non_null(values: List[Optional[float]]) -> Optional[float]:
    nums = [v for v in values if v is not None]
    if not nums:
        return None
    return round(sum(nums) / len(nums), 2)


class CrimeContextService:
    """Provides transparent NCRB 2022–2024 crime ratios and trends for cities & states."""

    def __init__(
        self,
        cities_csv: str = DEFAULT_CITIES_CSV,
        states_csv: str = DEFAULT_STATES_CSV,
    ):
        self.cities_csv = cities_csv
        self.states_csv = states_csv
        self._states: List[Dict[str, Any]] = []
        self._states_by_name: Dict[str, Dict[str, Any]] = {}
        self._cities: List[Dict[str, Any]] = []
        self._cities_by_name: Dict[str, Dict[str, Any]] = {}
        self._metro_averages: Dict[str, Optional[float]] = {}
        self._national_averages: Dict[str, Optional[float]] = {}
        self._load()

    def _load(self) -> None:
        raw_states: List[Dict[str, Any]] = []
        if os.path.exists(self.states_csv):
            with open(self.states_csv, "r", encoding="utf-8", newline="") as f:
                for row in csv.DictReader(f):
                    raw_states.append(row)

        self._national_averages = {
            "total_crime_rate_2024": _mean_non_null([_to_float(r.get("total_crime_rate_2024")) for r in raw_states]),
            "ipc_bns_rate_2024": _mean_non_null([_to_float(r.get("ipc_bns_rate_2024")) for r in raw_states]),
            "violent_rate_2024": _mean_non_null([_to_float(r.get("violent_rate_2024")) for r in raw_states]),
            "crime_women_rate_2024": _mean_non_null([_to_float(r.get("crime_women_rate_2024")) for r in raw_states]),
        }

        for r in raw_states:
            name = (r.get("state_ut") or "").strip()
            if not name:
                continue
            tot_rate = _to_float(r.get("total_crime_rate_2024"))
            ipc_rate = _to_float(r.get("ipc_bns_rate_2024"))
            vio_rate = _to_float(r.get("violent_rate_2024"))
            wom_rate = _to_float(r.get("crime_women_rate_2024"))
            rec = {
                "state_ut": name,
                "is_union_territory": str(r.get("is_union_territory", "0")) == "1",
                "population_lakh": _to_float(r.get("total_crime_population_lakh")),
                "total_crime_2022": _to_int(r.get("total_crime_2022")),
                "total_crime_2023": _to_int(r.get("total_crime_2023")),
                "total_crime_2024": _to_int(r.get("total_crime_2024")),
                "total_crime_rate_2024": tot_rate,
                "total_crime_ratio_vs_national_avg": _ratio(tot_rate, self._national_averages["total_crime_rate_2024"]),
                "total_crime_chargesheet_rate_2024": _to_float(r.get("total_crime_chargesheet_rate_2024")),
                "ipc_bns_2022": _to_int(r.get("ipc_bns_2022")),
                "ipc_bns_2023": _to_int(r.get("ipc_bns_2023")),
                "ipc_bns_2024_ipc": _to_int(r.get("ipc_bns_2024_ipc")),
                "ipc_bns_2024_bns": _to_int(r.get("ipc_bns_2024_bns")),
                "ipc_bns_2024": _to_int(r.get("ipc_bns_2024")),
                "ipc_bns_rate_2024": ipc_rate,
                "ipc_bns_ratio_vs_national_avg": _ratio(ipc_rate, self._national_averages["ipc_bns_rate_2024"]),
                "ipc_bns_chargesheet_rate_2024": _to_float(r.get("ipc_bns_chargesheet_rate_2024")),
                "sll_2024": _to_int(r.get("sll_2024")),
                "sll_rate_2024": _to_float(r.get("sll_rate_2024")),
                "violent_2022": _to_int(r.get("violent_2022")),
                "violent_2024": _to_int(r.get("violent_2024")),
                "violent_rate_2024": vio_rate,
                "violent_ratio_vs_national_avg": _ratio(vio_rate, self._national_averages["violent_rate_2024"]),
                "murder_2024": _to_int(r.get("murder_2024")),
                "murder_rate_2024": _to_float(r.get("murder_rate_2024")),
                "kidnapping_2024": _to_int(r.get("kidnapping_2024")),
                "kidnapping_rate_2024": _to_float(r.get("kidnapping_rate_2024")),
                "crime_women_2022": _to_int(r.get("crime_women_2022")),
                "crime_women_2024": _to_int(r.get("crime_women_2024")),
                "crime_women_population_lakh": _to_float(r.get("crime_women_population_lakh")),
                "crime_women_rate_2024": wom_rate,
                "crime_women_ratio_vs_national_avg": _ratio(wom_rate, self._national_averages["crime_women_rate_2024"]),
                "crime_children_2024": _to_int(r.get("crime_children_2024")),
                "crime_children_rate_2024": _to_float(r.get("crime_children_rate_2024")),
                "trends_2022_to_2024_pct": {
                    "total_crime": _pct_change(_to_int(r.get("total_crime_2022")), _to_int(r.get("total_crime_2024"))),
                    "ipc_bns": _pct_change(_to_int(r.get("ipc_bns_2022")), _to_int(r.get("ipc_bns_2024"))),
                    "violent": _pct_change(_to_int(r.get("violent_2022")), _to_int(r.get("violent_2024"))),
                    "crime_women": _pct_change(_to_int(r.get("crime_women_2022")), _to_int(r.get("crime_women_2024"))),
                },
            }
            self._states.append(rec)
            self._states_by_name[name.lower()] = rec

        raw_cities: List[Dict[str, Any]] = []
        if os.path.exists(self.cities_csv):
            with open(self.cities_csv, "r", encoding="utf-8", newline="") as f:
                for row in csv.DictReader(f):
                    raw_cities.append(row)

        self._metro_averages = {
            "total_crime_rate_2024": _mean_non_null([_to_float(r.get("total_crime_rate_2024")) for r in raw_cities]),
            "ipc_bns_rate_2024": _mean_non_null([_to_float(r.get("ipc_bns_rate_2024")) for r in raw_cities]),
            "violent_rate_2024": _mean_non_null([_to_float(r.get("violent_rate_2024")) for r in raw_cities]),
            "crime_women_rate_2024": _mean_non_null([_to_float(r.get("crime_women_rate_2024")) for r in raw_cities]),
        }

        for r in raw_cities:
            name = (r.get("city") or "").strip()
            if not name:
                continue
            lat, lon, state_name = METRO_METADATA.get(name, (None, None, ""))
            parent_state = self._states_by_name.get(state_name.lower()) if state_name else None

            tot_rate = _to_float(r.get("total_crime_rate_2024"))
            ipc_rate = _to_float(r.get("ipc_bns_rate_2024"))
            vio_rate = _to_float(r.get("violent_rate_2024"))
            wom_rate = _to_float(r.get("crime_women_rate_2024"))

            rec = {
                "city": name,
                "state_ut": state_name or None,
                "latitude": lat,
                "longitude": lon,
                "population_lakh": _to_float(r.get("total_crime_population_lakh")),
                "total_crime_2022": _to_int(r.get("total_crime_2022")),
                "total_crime_2023": _to_int(r.get("total_crime_2023")),
                "total_crime_2024": _to_int(r.get("total_crime_2024")),
                "total_crime_rate_2024": tot_rate,
                "total_crime_ratio_vs_metro_avg": _ratio(tot_rate, self._metro_averages["total_crime_rate_2024"]),
                "total_crime_ratio_vs_state": _ratio(tot_rate, parent_state["total_crime_rate_2024"]) if parent_state else None,
                "total_crime_chargesheet_rate_2024": _to_float(r.get("total_crime_chargesheet_rate_2024")),
                "ipc_bns_2022": _to_int(r.get("ipc_bns_2022")),
                "ipc_bns_2023": _to_int(r.get("ipc_bns_2023")),
                "ipc_bns_2024_ipc": _to_int(r.get("ipc_bns_2024_ipc")),
                "ipc_bns_2024_bns": _to_int(r.get("ipc_bns_2024_bns")),
                "ipc_bns_2024": _to_int(r.get("ipc_bns_2024")),
                "ipc_bns_rate_2024": ipc_rate,
                "ipc_bns_ratio_vs_metro_avg": _ratio(ipc_rate, self._metro_averages["ipc_bns_rate_2024"]),
                "ipc_bns_chargesheet_rate_2024": _to_float(r.get("ipc_bns_chargesheet_rate_2024")),
                "sll_2024": _to_int(r.get("sll_2024")),
                "sll_rate_2024": _to_float(r.get("sll_rate_2024")),
                "violent_2022": _to_int(r.get("violent_2022")),
                "violent_2024": _to_int(r.get("violent_2024")),
                "violent_rate_2024": vio_rate,
                "violent_ratio_vs_metro_avg": _ratio(vio_rate, self._metro_averages["violent_rate_2024"]),
                "murder_2024": _to_int(r.get("murder_2024")),
                "murder_rate_2024": _to_float(r.get("murder_rate_2024")),
                "kidnapping_2024": _to_int(r.get("kidnapping_2024")),
                "kidnapping_rate_2024": _to_float(r.get("kidnapping_rate_2024")),
                "crime_women_2022": _to_int(r.get("crime_women_2022")),
                "crime_women_2024": _to_int(r.get("crime_women_2024")),
                "crime_women_population_lakh": _to_float(r.get("crime_women_population_lakh")),
                "crime_women_rate_2024": wom_rate,
                "crime_women_ratio_vs_metro_avg": _ratio(wom_rate, self._metro_averages["crime_women_rate_2024"]),
                "crime_children_2024": _to_int(r.get("crime_children_2024")),
                "crime_children_chargesheet_rate_2024": _to_float(r.get("crime_children_chargesheet_rate_2024")),
                "trends_2022_to_2024_pct": {
                    "total_crime": _pct_change(_to_int(r.get("total_crime_2022")), _to_int(r.get("total_crime_2024"))),
                    "ipc_bns": _pct_change(_to_int(r.get("ipc_bns_2022")), _to_int(r.get("ipc_bns_2024"))),
                    "violent": _pct_change(_to_int(r.get("violent_2022")), _to_int(r.get("violent_2024"))),
                    "crime_women": _pct_change(_to_int(r.get("crime_women_2022")), _to_int(r.get("crime_women_2024"))),
                },
                "state_comparison": (
                    {
                        "state_ut": parent_state["state_ut"],
                        "total_crime_rate_2024": parent_state["total_crime_rate_2024"],
                        "ipc_bns_rate_2024": parent_state["ipc_bns_rate_2024"],
                        "violent_rate_2024": parent_state["violent_rate_2024"],
                        "crime_women_rate_2024": parent_state["crime_women_rate_2024"],
                    }
                    if parent_state
                    else None
                ),
                "granularity": "city_level_aggregate",
                "source_label": "NCRB Crime in India 2022–2024",
                "disclaimer": (
                    "City-level aggregate per 1 lakh population (female population in lakhs for crime against women). "
                    "Not street-level incident locations."
                ),
            }
            self._cities.append(rec)
            self._cities_by_name[name.lower()] = rec

    @property
    def metro_averages(self) -> Dict[str, Optional[float]]:
        return dict(self._metro_averages)

    @property
    def national_averages(self) -> Dict[str, Optional[float]]:
        return dict(self._national_averages)

    def list_cities(
        self,
        sort_by: str = "total_crime_rate_2024",
        descending: bool = True,
    ) -> List[Dict[str, Any]]:
        allowed = {
            "total_crime_rate_2024",
            "ipc_bns_rate_2024",
            "violent_rate_2024",
            "crime_women_rate_2024",
            "city",
        }
        key_field = sort_by if sort_by in allowed else "total_crime_rate_2024"
        if key_field == "city":
            return sorted(self._cities, key=lambda c: c["city"], reverse=descending)
        return sorted(
            self._cities,
            key=lambda c: (c.get(key_field) is None, -(c.get(key_field) or 0.0) if descending else (c.get(key_field) or 0.0)),
        )

    def get_city(self, city_name: str) -> Optional[Dict[str, Any]]:
        return self._cities_by_name.get((city_name or "").strip().lower())

    def list_states(
        self,
        union_territory_only: Optional[bool] = None,
        sort_by: str = "total_crime_rate_2024",
        descending: bool = True,
    ) -> List[Dict[str, Any]]:
        rows = self._states
        if union_territory_only is not None:
            rows = [r for r in rows if r["is_union_territory"] is union_territory_only]
        allowed = {
            "total_crime_rate_2024",
            "ipc_bns_rate_2024",
            "violent_rate_2024",
            "crime_women_rate_2024",
            "state_ut",
        }
        key_field = sort_by if sort_by in allowed else "total_crime_rate_2024"
        if key_field == "state_ut":
            return sorted(rows, key=lambda s: s["state_ut"], reverse=descending)
        return sorted(
            rows,
            key=lambda s: (s.get(key_field) is None, -(s.get(key_field) or 0.0) if descending else (s.get(key_field) or 0.0)),
        )

    def find_nearest_city_context(
        self,
        latitude: float,
        longitude: float,
        max_distance_km: float = 60.0,
    ) -> Optional[Dict[str, Any]]:
        best: Optional[Dict[str, Any]] = None
        best_dist = float("inf")
        for city in self._cities:
            c_lat = city.get("latitude")
            c_lon = city.get("longitude")
            if c_lat is None or c_lon is None:
                continue
            d = haversine_distance(float(latitude), float(longitude), float(c_lat), float(c_lon))
            if d < best_dist:
                best_dist = d
                best = city
        if best is None or best_dist > max_distance_km:
            return None
        return {**best, "distance_from_city_center_km": round(best_dist, 1)}
