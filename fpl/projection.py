"""Run the whole projection: ratings, profiles, availability, simulation."""
from dataclasses import dataclass

import numpy as np

from .availability import availability
from .data import Context
from .players import build_profiles
from .scoring import Scoring
from .simulate import Summary, simulate_gameweek, summarise
from .teams import TeamRatings, fit_ratings


@dataclass
class Settings:
    rate_half_life: float = 6.0
    minutes_half_life: float = 4.0
    team_half_life: float = 8.0
    sims: int = 10_000
    seed: int = 12


@dataclass
class Projection:
    gws: list
    ratings: TeamRatings
    profiles: dict
    summaries: dict  # (pid, gw) -> Summary
    samples: dict  # pid -> samples for the first gameweek (captaincy and risk)

    def mean(self, pid: int, gw: int) -> float:
        summary = self.summaries.get((pid, gw))
        return summary.mean if summary else 0.0


def project(
    ctx: Context, gws: list, settings: Settings, overrides: dict = None, use_flags: bool = True
) -> Projection:
    """use_flags=False ignores today's injury flags (the backtest must not see them)."""
    rng = np.random.default_rng(settings.seed)
    scoring = Scoring.from_bootstrap(ctx.bootstrap)
    ratings = fit_ratings(ctx, settings.team_half_life)
    profiles = build_profiles(ctx, settings.rate_half_life, settings.minutes_half_life)
    avail = {
        pid: availability(p, gws, ctx.bootstrap) if use_flags else {gw: 1.0 for gw in gws}
        for pid, p in ctx.players.items()
    }
    for pid, by_gw in (overrides or {}).items():
        avail[pid].update(by_gw)
    summaries, first_samples = {}, {}
    for gw in gws:
        samples = simulate_gameweek(ctx, gw, profiles, avail, ratings, scoring, rng, settings.sims)
        for pid, sample in samples.items():
            summaries[pid, gw] = summarise(sample)
        if gw == gws[0]:
            first_samples = samples
    return Projection(gws, ratings, profiles, summaries, first_samples)


__all__ = ["Projection", "Settings", "Summary", "project"]
