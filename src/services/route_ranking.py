"""
Route Ranking Service (Member 2).
Provides transparent, multi-criteria route comparison and ranking:
- Fastest: prioritizes lowest travel duration.
- Safest-scoring: prioritizes highest valid SafetyEngine safety score.
- Balanced: normalized composite comparison between travel time and safety.
"""

from typing import List, Optional
from src.models.route_request import EvaluatedRoute


class RouteRankingService:
    """
    Ranks evaluated routes according to Fastest, Safest, and Balanced criteria.
    Maintains complete separation from Member 1's factor scoring logic.
    """

    def __init__(
        self,
        balanced_safety_weight: float = 0.5,
        balanced_time_weight: float = 0.5
    ):
        """
        Initialize RouteRankingService.

        Args:
            balanced_safety_weight (float): Relative weight of safety score in balanced ranking (0.0 to 1.0).
            balanced_time_weight (float): Relative weight of normalized time score in balanced ranking.
        """
        if abs((balanced_safety_weight + balanced_time_weight) - 1.0) > 1e-5:
            raise ValueError("Balanced weights must sum to 1.0.")
        self.w_safety = balanced_safety_weight
        self.w_time = balanced_time_weight

    def rank_routes(
        self,
        evaluated_routes: List[EvaluatedRoute]
    ) -> List[EvaluatedRoute]:
        """
        Computes and assigns Fastest, Safest, and Balanced rankings across candidate routes.
        Mutates the rank fields and tags of each EvaluatedRoute, and returns the list.
        """
        if not evaluated_routes:
            return []

        eligible = [r for r in evaluated_routes if r.data_coverage == "supported"]
        if len(eligible) < 2 and len(evaluated_routes) > 1:
            eligible = []
        for route in evaluated_routes:
            route.rank_safest = route.rank_balanced = route.balanced_score = None

        if eligible:
            durations = [r.duration_minutes for r in eligible]
            shortest, longest = min(durations), max(durations)
            for route in eligible:
                time_score = 100.0
                if longest > shortest:
                    time_score *= (longest - route.duration_minutes) / (longest - shortest)
                route.balanced_score = round(self.w_safety * route.safety_score + self.w_time * time_score, 2)
                if len(evaluated_routes) == 1:
                    route.balanced_score = route.safety_score

        # 2. Assign Fastest Ranks (duration ascending, then distance ascending, then safety descending)
        sorted_by_fastest = sorted(
            evaluated_routes,
            key=lambda r: (r.duration_minutes, r.distance_km, r.route.route_id)
        )
        for rank_idx, r in enumerate(sorted_by_fastest, start=1):
            r.rank_fastest = rank_idx

        # 3. Assign Safest Ranks (safety score descending, then duration ascending)
        sorted_by_safest = sorted(
            eligible,
            key=lambda r: (-r.safety_score, r.duration_minutes, r.distance_km)
        )
        for rank_idx, r in enumerate(sorted_by_safest, start=1):
            r.rank_safest = rank_idx

        # 4. Assign Balanced Ranks (balanced score descending, then safety descending, then duration ascending)
        sorted_by_balanced = sorted(
            eligible,
            key=lambda r: (-r.balanced_score, -r.safety_score, r.duration_minutes)
        )
        for rank_idx, r in enumerate(sorted_by_balanced, start=1):
            r.rank_balanced = rank_idx

        # 5. Assign Recommendation Badges / Tags
        for route in evaluated_routes:
            route.tags = [tag for tag, rank in (
                ("fastest", route.rank_fastest), ("safest", route.rank_safest),
                ("balanced", route.rank_balanced)
            ) if rank == 1]

        return evaluated_routes

    def get_ranked_by_criterion(
        self,
        evaluated_routes: List[EvaluatedRoute],
        criterion: str = "balanced"
    ) -> List[EvaluatedRoute]:
        """
        Returns routes ordered according to the chosen ranking criterion.

        Args:
            evaluated_routes: List of already-ranked routes.
            criterion: 'fastest', 'safest', or 'balanced' (default).
        """
        criterion_lower = criterion.lower()
        if criterion_lower == "fastest":
            return sorted(evaluated_routes, key=lambda r: r.rank_fastest)
        if criterion_lower == "safest":
            return sorted(evaluated_routes, key=lambda r: (r.rank_safest or float("inf"), r.rank_fastest))
        if criterion_lower == "balanced":
            return sorted(evaluated_routes, key=lambda r: (r.rank_balanced or float("inf"), r.rank_fastest))
        raise ValueError(f"Unknown ranking criterion: '{criterion}'. Choose 'fastest', 'safest', or 'balanced'.")
