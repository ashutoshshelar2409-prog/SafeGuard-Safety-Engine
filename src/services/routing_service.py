"""
Routing Service Orchestrator (Member 2).
Coordinates external route generation, coordinate normalization,
safety score analysis via Member 1's SafetyEngine, and multi-criteria route ranking.
"""

import logging
import os
import threading
import time
from typing import Dict, Any, List, Optional, Tuple, Union

from src.models.route import Route
from src.models.route_request import Coordinate, RouteRequest, EvaluatedRoute
from src.providers.routing_provider import RoutingProvider, OSRMProvider
from src.services.safety_engine_adapter import SafetyEngineAdapter
from src.services.route_ranking import RouteRankingService
from src.services.route_annotations import annotate_routes
from src.services.crime_context_service import CrimeContextService
from src.processing.dataset_updater import compute_freshness_summary

logger = logging.getLogger(__name__)


class RoutingService:
    """
    High-level facade orchestrating Member 2 routing operations:
    1. Fetches candidate routes from real routing provider (OSRM).
    2. Sends routes through Member 1's SafetyEngine via adapter.
    3. Ranks routes by Fastest, Safest, and Balanced criteria.
    4. Formats clean, transparent output for API and React SafeRoute frontend.
    """

    def __init__(
        self,
        provider: Optional[RoutingProvider] = None,
        adapter: Optional[SafetyEngineAdapter] = None,
        ranking_service: Optional[RouteRankingService] = None,
        data_dir: str = "data/raw"
    ):
        """
        Initialize RoutingService with dependencies (supporting dependency injection).

        Args:
            provider (RoutingProvider, optional): Routing provider instance. Defaults to OSRMProvider.
            adapter (SafetyEngineAdapter, optional): Adapter for SafetyEngine.
            ranking_service (RouteRankingService, optional): Ranking service.
            data_dir (str): Data directory for SafetyEngine if adapter not provided.
        """
        self.provider = provider or OSRMProvider()
        self.walking_provider = provider or OSRMProvider(
            base_url=os.environ.get("OSRM_WALKING_BASE_URL") or "https://routing.openstreetmap.de/routed-foot",
            supported_profiles=["walking", "foot"],
            timeout_seconds=3.5,
            detour_timeout_seconds=1.8,
            overview="simplified",
        )
        self.adapter = adapter or SafetyEngineAdapter(data_dir=data_dir)
        self.ranking_service = ranking_service or RouteRankingService()
        self._route_cache_lock = threading.Lock()
        self._route_cache: Dict[Tuple, Tuple[float, List[Route]]] = {}
        self._route_cache_ttl = 600.0
        self._freshness_cache: Tuple[float, Optional[Dict[str, Any]]] = (0.0, None)
        self._freshness_cache_ttl = 60.0
        self.crime_context_service = CrimeContextService()

    def invalidate_cache(self) -> None:
        """Clear cached OSRM/route results and freshness summary when safety data changes."""
        with self._route_cache_lock:
            self._route_cache.clear()
            self._freshness_cache = (0.0, None)

    def _get_freshness_fast(self) -> Dict[str, Any]:
        """Cache dataset freshness metadata for 60s to avoid disk reads on every route request."""
        now = time.monotonic()
        with self._route_cache_lock:
            ts, cached = self._freshness_cache
            if cached is not None and (now - ts) < self._freshness_cache_ttl:
                return cached
        fresh = compute_freshness_summary(self.adapter.data_dir)
        with self._route_cache_lock:
            self._freshness_cache = (now, fresh)
        return fresh

    @staticmethod
    def _build_confidence_indicator(
        evaluated_routes: List[EvaluatedRoute],
        freshness: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Derive a transparent confidence indicator from coverage + dataset freshness."""
        coverages = [r.data_coverage for r in evaluated_routes]
        has_supported = any(c == "supported" for c in coverages)
        freshness_status = freshness.get("overall_status", "unknown")

        if has_supported and freshness_status == "fresh":
            level, label = "medium", "OSM data recently fetched (observation date unknown)"
        elif has_supported:
            level, label = "medium", "Curated data (observation date unknown)" if freshness_status == "unknown" else "Partial or older data coverage"
        else:
            level, label = "low", "Limited coverage · Baseline estimate"

        return {
            "level": level,
            "label": label,
            "freshness_status": freshness_status,
            "max_age_seconds": freshness.get("max_age_seconds"),
        }

    def _get_routes_fast(self, provider: RoutingProvider, request: RouteRequest) -> List[Route]:
        """Fetch routes from provider, caching live OSRM geometry for 2 minutes so
        ranking/night-mode toggles and repeat queries return instantaneously."""
        if not isinstance(provider, OSRMProvider):
            return provider.get_routes(request)

        key = (
            provider.base_url,
            round(request.origin.latitude, 4),
            round(request.origin.longitude, 4),
            round(request.destination.latitude, 4),
            round(request.destination.longitude, 4),
            request.profile,
            bool(request.alternatives),
            request.max_alternatives,
        )
        now = time.monotonic()
        with self._route_cache_lock:
            entry = self._route_cache.get(key)
            if entry and (now - entry[0]) < self._route_cache_ttl:
                return entry[1]

        routes = provider.get_routes(request)
        if routes:
            with self._route_cache_lock:
                if len(self._route_cache) > 512:
                    self._route_cache.clear()
                self._route_cache[key] = (now, routes)
        return routes

    def calculate_routes(
        self,
        request_input: Union[RouteRequest, Dict[str, Any]],
        preferred_ranking: str = "balanced"
    ) -> Dict[str, Any]:
        """
        End-to-end route calculation, safety analysis, and ranking.

        Args:
            request_input: RouteRequest instance or raw dictionary payload.
            preferred_ranking: 'balanced' (default), 'fastest', or 'safest'.

        Returns:
            Dict[str, Any]: Structured output dictionary for API / frontend consumers.
        """
        # Step 1: Parse and validate request
        if isinstance(request_input, RouteRequest):
            request = request_input
        elif isinstance(request_input, dict):
            request = RouteRequest.from_dict(request_input)
        else:
            raise TypeError(f"Expected RouteRequest or dict, got {type(request_input)}")

        # Step 2: Fetch real routes from provider (with short-lived geometry cache)
        walking = request.profile in ("walking", "foot")
        provider = self.walking_provider if walking else self.provider
        routes = self._get_routes_fast(provider, request)
        if not routes:
            raise ValueError("No routes returned by provider.")

        # Step 3: Fetch verified community reports once, then analyze each route
        community_reports = self.adapter.engine._current_reports()
        evaluated_routes: List[EvaluatedRoute] = []
        for route in routes:
            kwargs: Dict[str, Any] = {"community_reports": community_reports}
            if request.night_mode:
                kwargs["night_mode"] = True
            if request.weights is not None:
                kwargs["custom_weights"] = request.weights
            safety_output = self.adapter.analyze_route(route, **kwargs)
            evaluated = EvaluatedRoute(
                route=route,
                safety_score=safety_output.get("safety_score", 0.0),
                breakdown=safety_output.get("breakdown", {}),
                weights=safety_output.get("weights", {}),
                status=safety_output.get("status", "success"),
                message=safety_output.get("message", ""),
                data_coverage=safety_output.get("data_coverage", "sparse"),
                segments=safety_output.get("segments", []),
                weakest_segment=safety_output.get("weakest_segment"),
            )
            evaluated_routes.append(evaluated)

        # Step 4: Multi-criteria ranking (Fastest, Safest, Balanced)
        ranked_routes = self.ranking_service.rank_routes(evaluated_routes)

        # Step 5: Sort routes by the preferred ranking criterion
        ordered_routes = self.ranking_service.get_ranked_by_criterion(
            ranked_routes,
            criterion=preferred_ranking
        )

        # Step 6: Annotate routes reusing the single verified report snapshot
        lighting_data = getattr(self.adapter.engine, "lighting_df", None)
        emergency_data = getattr(self.adapter.engine, "emergency_df", None)
        annotate_routes(ordered_routes, community_reports, lighting_data, emergency_data=emergency_data,
                        walking=walking and not provider.is_demo)

        # Step 7: Identify designated winners for frontend badges
        freshness = self._get_freshness_fast()
        confidence = self._build_confidence_indicator(ordered_routes, freshness)
        city_crime_context = self.crime_context_service.find_nearest_city_context(
            request.origin.latitude,
            request.origin.longitude,
        )
        return {
            "status": "success",
            "query": {
                "origin": request.origin.to_dict(),
                "destination": request.destination.to_dict(),
                "profile": request.profile,
                "is_demo": provider.is_demo,
                "alternatives_requested": request.alternatives,
                "preferred_ranking": preferred_ranking,
                "night_mode": request.night_mode,
            },
            "total_routes_found": len(ranked_routes),
            "recommendations": {
                f"{tag}_route_id": next((r.route.route_id for r in ranked_routes if tag in r.tags), None)
                for tag in ("fastest", "safest", "balanced")
            },
            "data_freshness": freshness,
            "confidence": confidence,
            "city_crime_context": city_crime_context,
            "disclaimer": (
                "SafeGuard safety scores are contextual analytical estimates based on available historical "
                "and environmental datasets and do not guarantee personal safety."
            ),
            "routes": [r.to_dict() for r in ordered_routes]
        }

    def compare_custom_routes(
        self,
        routes: List[Union[Route, Dict[str, Any]]],
        preferred_ranking: str = "balanced",
        night_mode: bool = False,
        weights: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        """
        Takes already generated or custom routes, runs them through the SafetyEngine,
        and provides comparative ranking.
        """
        if not routes:
            raise ValueError("Route list cannot be empty.")

        parsed_routes: List[Route] = []
        for r in routes:
            if isinstance(r, Route):
                parsed_routes.append(r)
            elif isinstance(r, dict):
                parsed_routes.append(Route.from_dict(r))
            else:
                raise TypeError(f"Invalid route type: {type(r)}")

        community_reports = self.adapter.engine._current_reports()
        evaluated_routes: List[EvaluatedRoute] = []
        for route in parsed_routes:
            kwargs: Dict[str, Any] = {"community_reports": community_reports}
            if night_mode:
                kwargs["night_mode"] = True
            if weights is not None:
                kwargs["custom_weights"] = weights
            safety_output = self.adapter.analyze_route(route, **kwargs)
            evaluated = EvaluatedRoute(
                route=route,
                safety_score=safety_output.get("safety_score", 0.0),
                breakdown=safety_output.get("breakdown", {}),
                weights=safety_output.get("weights", {}),
                status=safety_output.get("status", "success"),
                message=safety_output.get("message", ""),
                data_coverage=safety_output.get("data_coverage", "sparse"),
                segments=safety_output.get("segments", []),
                weakest_segment=safety_output.get("weakest_segment"),
            )
            evaluated_routes.append(evaluated)

        ranked_routes = self.ranking_service.rank_routes(evaluated_routes)
        ordered_routes = self.ranking_service.get_ranked_by_criterion(
            ranked_routes,
            criterion=preferred_ranking
        )

        # Annotate routes reusing the single verified report snapshot
        lighting_data = getattr(self.adapter.engine, "lighting_df", None)
        emergency_data = getattr(self.adapter.engine, "emergency_df", None)
        annotate_routes(ordered_routes, community_reports, lighting_data, emergency_data=emergency_data)

        freshness = self._get_freshness_fast()
        confidence = self._build_confidence_indicator(ordered_routes, freshness)
        return {
            "status": "success",
            "total_routes_evaluated": len(ranked_routes),
            "recommendations": {
                f"{tag}_route_id": next((r.route.route_id for r in ranked_routes if tag in r.tags), None)
                for tag in ("fastest", "safest", "balanced")
            },
            "data_freshness": freshness,
            "confidence": confidence,
            "disclaimer": (
                "SafeGuard safety scores are contextual analytical estimates based on available historical "
                "and environmental datasets and do not guarantee personal safety."
            ),
            "routes": [r.to_dict() for r in ordered_routes]
        }
