"""Points against the field for one gameweek (spec D9, revised by A3: D21-D24).

The field's score is the sum of every player's simulated points weighted by effective ownership.
With the field sample (fpl.field) that ownership is the sample's mean pick multiplier, captains
included. Without it (`--no-field`), the old estimate is used: ownership x 11/15, with captaincy
shared among the ten most-owned attackers by ownership times expected points.
"""
from dataclasses import dataclass

import numpy as np

from .data import Context
from .projection import Projection

CAPTAIN_CANDIDATES = 10
STARTING_SHARE = 11 / 15  # owners bench some of their 15; assume an even 11 in 15 start


@dataclass
class Comparison:
    mean_gain: float
    sd_gain: float
    p_better: float


def _xi_points(proj: Projection, starters: list, captain: int):
    samples = proj.samples
    zero = np.zeros(len(next(iter(samples.values()))))
    return sum(samples.get(p, zero) for p in starters) + samples.get(captain, zero)


def _scorers(plan, gw: int) -> list:
    """Players whose points count this week: the XI, or all 15 under Bench Boost."""
    return plan.scoring_squads[gw] if gw in plan.bench_boost_gws else plan.starters[gw]


def compare(proj: Projection, plan_a, plan_b) -> Comparison:
    """First-gameweek points of plan A minus plan B, on the same simulated matches."""
    gw = proj.gws[0]
    a = _xi_points(proj, _scorers(plan_a, gw), plan_a.captain[gw])
    b = _xi_points(proj, _scorers(plan_b, gw), plan_b.captain[gw])
    diff = a - b
    return Comparison(float(diff.mean()), float(diff.std()), float((diff > 0).mean()))


@dataclass
class FieldRisk:
    mean_vs_field: float
    sd_vs_field: float
    p_beat_field: float


def effective_ownership(ctx: Context, proj: Projection, gw: int) -> dict:
    eo = {pid: p.ownership / 100 * STARTING_SHARE for pid, p in ctx.players.items()}
    attackers = sorted(
        (p for p in ctx.players.values() if p.position >= 3),
        key=lambda p: -p.ownership,
    )[:CAPTAIN_CANDIDATES]
    appeal = {p.id: p.ownership * proj.mean(p.id, gw) for p in attackers}
    total = sum(appeal.values()) or 1.0
    for pid, value in appeal.items():
        eo[pid] += value / total
    return eo


def field_risk(ctx: Context, proj: Projection, starters: list, captain: int, eo: dict = None) -> FieldRisk:
    """`eo`: effective ownership from the field sample (spec D22); without it, the estimate."""
    gw = proj.gws[0]
    eo = eo if eo is not None else effective_ownership(ctx, proj, gw)
    mine = _xi_points(proj, starters, captain)
    field = sum(eo.get(p, 0.0) * proj.samples[p] for p in proj.samples)
    diff = mine - field
    return FieldRisk(float(diff.mean()), float(diff.std()), float((diff > 0).mean()))
