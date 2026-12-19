"""Recency weighting shared by the team and player models (spec D3, D5)."""


def recency_weight(gw: int, as_of_gw: int, half_life: float) -> float:
    """A game played `half_life` gameweeks before the cutoff counts half as much."""
    return 0.5 ** (max(0, as_of_gw - gw) / half_life)  # a rearranged fixture counts as this week at most
