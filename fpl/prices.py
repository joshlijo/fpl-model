"""Likely price moves tonight, from the API's own projection fields (spec D13)."""
from dataclasses import dataclass

from .data import Player

RISE, FALL = "rise", "fall"
# FPL's projection is progress towards a change: 100% means the price moves.
CHANGE_AT_PERCENT = 100.0
LIKELY = 4  # the API's likelihood runs from -5 (fall) to 5 (rise)


@dataclass
class PriceMove:
    player: Player
    direction: str
    percent_now: float
    projected_tonight: float
    net_transfers_this_week: int


def price_watch(players: list) -> list:
    """Players FPL projects to change price at tonight's update (offset 0)."""
    moves = []
    for p in players:
        projections = p.raw.get("price_change_projections") or []
        tonight = next((x for x in projections if x.get("offset") == 0), None)
        if not tonight:
            continue
        likelihood = tonight.get("likelihood") or 0
        projected = float(tonight.get("projected_percent") or 0)
        if abs(likelihood) < LIKELY and abs(projected) < CHANGE_AT_PERCENT:
            continue
        moves.append(
            PriceMove(
                player=p,
                direction=RISE if (likelihood if abs(likelihood) >= LIKELY else projected) > 0 else FALL,
                percent_now=float(p.raw.get("price_change_percent") or 0),
                projected_tonight=projected,
                net_transfers_this_week=p.raw["transfers_in_event"] - p.raw["transfers_out_event"],
            )
        )
    return sorted(moves, key=lambda m: -abs(m.projected_tonight))
