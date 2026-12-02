"""Penalty-taker changes (spec D39; Q8: a change only, not a boost).

A player's goal share comes from his own xG history, which includes the penalties he took. When
FPL's first-choice penalty taker for a team changes, the new taker's history lacks those penalties
and the old taker's still has them. Who took past penalties isn't in the API (history rows only
have penalties missed and saved), so changes are read from the daily bootstrap snapshots in the
API cache: the first day a team's first choice differs from the day before.

The share moved is a team's penalty xG per game as a share of its xG: about 0.25 penalties a match
(Opta Analyst: 0.28 in 2023/24, 0.23 in a 2024/25 mid-season count), so 0.125 a team, at Opta's
0.79 xG each, over about 1.50 team xG a game (this season, GW1-12). It fades with the share of the
old taker's recency-weighted history that comes from before the change.
"""
import json
from dataclasses import replace
from pathlib import Path

from .weights import recency_weight

PENALTIES_PER_TEAM_GAME = 0.125
PENALTY_XG = 0.79
TEAM_XG_PER_GAME = 1.50
PENALTY_SHARE = PENALTIES_PER_TEAM_GAME * PENALTY_XG / TEAM_XG_PER_GAME  # about 0.066


def _snapshot(path: Path) -> tuple:
    """(gameweek being planned, {team: first-choice penalty taker id}) from one cached bootstrap."""
    boot = json.loads(path.read_text())
    upcoming = next((e["id"] for e in boot["events"] if e.get("is_next")), None)
    takers = {e["team"]: e["id"] for e in boot["elements"] if e.get("penalties_order") == 1}
    return upcoming, takers


def taker_changes(raw_dir: Path, until_day: str = "") -> dict:
    """Team -> (old taker id, new taker id, gameweek of the change), from the cached snapshots up to
    `until_day` (inclusive). Only the latest change per team is kept."""
    days = sorted(p.name for p in raw_dir.iterdir() if (p / "bootstrap-static.json").exists())
    days = [d for d in days if not until_day or d <= until_day]
    changes, previous = {}, None
    for day in days:
        gw, takers = _snapshot(raw_dir / day / "bootstrap-static.json")
        if previous is not None:
            for team, new in takers.items():
                old = previous.get(team)
                if old is not None and old != new:
                    changes[team] = (old, new, gw)
        previous = takers
    return changes


def apply_taker_changes(ctx, profiles: dict, changes: dict, half_life: float) -> dict:
    """Profiles with goal share moved from the old taker to the new one (spec D39)."""
    out = dict(profiles)
    for team, (old, new, change_gw) in changes.items():
        if old not in profiles or new not in profiles or change_gw is None:
            continue
        rows = [h for h in ctx.players[old].history if h["minutes"] > 0]
        total = sum(recency_weight(h["round"], ctx.as_of_gw, half_life) for h in rows)
        before = sum(recency_weight(h["round"], ctx.as_of_gw, half_life) for h in rows if h["round"] < change_gw)
        amount = min(PENALTY_SHARE * (before / total if total else 0.0), profiles[old].rates["goal_share"])
        if amount <= 0:
            continue
        for pid, sign in ((old, -1), (new, 1)):
            rates = dict(out[pid].rates)
            rates["goal_share"] += sign * amount
            out[pid] = replace(out[pid], rates=rates)
    return out
