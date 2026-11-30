"""Joshua's team state for the coming gameweek, from the FPL API (spec D27).

Free transfers follow FPL's rules (spec F15): one new free transfer each gameweek from GW2,
at most MAX_FREE_TRANSFERS held, each transfer beyond them costs a 4-point hit. When a
Wildcard or Free Hit is played, the transfers held that week are kept for the next week,
with no new one added (FPL since 2024/25; fits Joshua's GW12 -> GW13).
"""
from dataclasses import dataclass, field

from .budget import squad_selling_prices, total_budget
from .data import Context

MAX_FREE_TRANSFERS = 5
HIT_COST = 4
TRANSFER_CHIPS = ("wildcard", "freehit")
PLANNED_CHIPS = ("bboost", "freehit")  # chips the planner may choose (spec D28)


def free_transfers(history: list, chips: list, next_gw: int) -> int:
    """Free transfers available in `next_gw`, replaying the season's transfers."""
    chip_weeks = {c["event"]: c["name"] for c in chips}
    rows = {r["event"]: r for r in history}
    first = min(rows) if rows else next_gw
    held = 1  # going into the first week after the squad was picked
    for gw in range(first + 1, next_gw):
        row = rows.get(gw, {"event_transfers": 0, "event_transfers_cost": 0})
        if chip_weeks.get(gw) in TRANSFER_CHIPS:
            continue  # held transfers are kept, no new one
        paid = row["event_transfers_cost"] // HIT_COST
        used_free = row["event_transfers"] - paid
        held = min(max(held - used_free, 0) + 1, MAX_FREE_TRANSFERS)
    return held


def _unused(windows: list, used: list) -> list:
    out = []
    for window in windows:
        span = range(window["start_event"], window["stop_event"] + 1)
        if not any(c["name"] == window["name"] and c["event"] in span for c in used):
            out.append(window)
    return out


def chips_left(windows: list, used: list, gws: list) -> dict:
    """chip name -> one set of plannable gameweeks per unused chip (spec F16).

    A chip is planned only if its window ends inside the horizon. Otherwise the plan would see
    only the start of the window and spend the chip there as if it cost nothing (spec D28)."""
    left = {}
    for window in _unused(windows, used):
        name = window["name"]
        if name not in PLANNED_CHIPS or window["stop_event"] > max(gws):
            continue
        weeks = set(gws) & set(range(window["start_event"], window["stop_event"] + 1))
        if weeks:
            left.setdefault(name, []).append(weeks)
    for name in left:
        left[name].sort(key=min)
    return left


def chips_kept(windows: list, used: list, gws: list) -> list:
    """Unused plannable chips whose window ends after the horizon: kept for later."""
    return sorted(
        w["name"] for w in _unused(windows, used)
        if w["name"] in PLANNED_CHIPS and w["stop_event"] > max(gws) and w["start_event"] <= max(gws)
    )


@dataclass
class TeamState:
    next_gw: int
    squad: list  # the 15 going into next_gw (before a Free Hit week reverts, the real squad)
    selling: dict  # pid -> selling price
    bank: float
    budget: float
    free_transfers: int
    chips: dict = field(default_factory=dict)  # name -> [set of gameweeks per unused chip]
    chips_used: list = field(default_factory=list)
    chips_kept: list = field(default_factory=list)  # unused chips whose window ends after the horizon


def load_state(ctx: Context, raw: dict, gws: list, overrides: dict = None) -> TeamState:
    """Team state for the first planned week. `overrides` may set free_transfers or chips."""
    overrides = overrides or {}
    history = raw["entry_history"]["current"]
    used = raw["entry_history"].get("chips", [])
    picks = raw.get("picks_squad") or raw["picks_current"]
    squad = [p["element"] for p in picks["picks"]]
    selling = squad_selling_prices(ctx, squad, raw["transfers"])
    bank = history[-1]["bank"] / 10 if history else 0.0
    ft = overrides.get("free_transfers", free_transfers(history, used, ctx.as_of_gw))
    windows = raw["bootstrap"].get("chips", [])
    chips = chips_left(windows, used, gws)
    kept = chips_kept(windows, used, gws)
    if "chips" in overrides:  # e.g. {"bboost": [[13, 19]], "freehit": []} as [first, last]
        chips = {
            k: [set(range(a, b + 1)) & set(gws) for a, b in v] for k, v in overrides["chips"].items()
        }
    budget = total_budget(selling, bank)
    return TeamState(ctx.as_of_gw, squad, selling, bank, budget, ft, chips, used, kept)
