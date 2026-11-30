"""Run the whole projection: ratings, profiles, availability, simulation."""
from dataclasses import dataclass

import numpy as np

from .availability import availability
from .data import Context
from . import simulate, teams
from .players import PRIOR_NINETIES, START_PRIOR, build_profiles
from .scoring import Scoring
from .simulate import Summary, simulate_gameweek, summarise
from .teams import TeamRatings, fit_ratings


@dataclass
class Settings:
    rate_half_life: float = 6.0
    minutes_half_life: float = 2.0  # tuned 27 Nov 2026 (spec D18), was 4
    team_half_life: float = 8.0
    prior_nineties: float = PRIOR_NINETIES
    start_prior: float = START_PRIOR  # spec D26; not in the D18 grid
    ridge: float = teams.RIDGE
    attack_ridge: float = teams.ATTACK_RIDGE  # spec D30; None = ridge
    defence_ridge: float = teams.DEFENCE_RIDGE
    xg_blend: float = teams.XG_BLEND
    bps_noise: float = simulate.BPS_NOISE
    assist_position_factor: float = 1.0  # spec D31 (30 Nov 2026): 0 off, 1 full position factor
    sims: int = 10_000
    seed: int = 12


@dataclass
class Projection:
    gws: list
    ratings: TeamRatings
    profiles: dict
    summaries: dict  # (pid, gw) -> Summary
    samples: dict  # pid -> samples for the first gameweek (captaincy and risk)
    sources: dict  # (pid, gw) -> mean points by source (spec D25)

    def mean(self, pid: int, gw: int) -> float:
        summary = self.summaries.get((pid, gw))
        return summary.mean if summary else 0.0


def project(
    ctx: Context, gws: list, settings: Settings, overrides: dict = None, use_flags: bool = True
) -> Projection:
    """use_flags=False ignores today's injury flags (the backtest must not see them)."""
    rng = np.random.default_rng(settings.seed)
    scoring = Scoring.from_bootstrap(ctx.bootstrap)
    ratings = fit_ratings(
        ctx, settings.team_half_life, settings.ridge, settings.xg_blend,
        settings.attack_ridge, settings.defence_ridge,
    )
    profiles = build_profiles(
        ctx,
        settings.rate_half_life,
        settings.minutes_half_life,
        settings.prior_nineties,
        settings.start_prior,
    )
    avail = {
        pid: availability(p, gws, ctx.bootstrap) if use_flags else {gw: 1.0 for gw in gws}
        for pid, p in ctx.players.items()
    }
    for pid, by_gw in (overrides or {}).items():
        avail[pid].update(by_gw)
    summaries, first_samples, sources = {}, {}, {}
    for gw in gws:
        by_source = {}
        samples = simulate_gameweek(
            ctx, gw, profiles, avail, ratings, scoring, rng, settings.sims, settings.bps_noise,
            sources=by_source,
            assist_strength=settings.assist_position_factor,
        )
        for pid, sample in samples.items():
            summaries[pid, gw] = summarise(sample)
        for pid, parts in by_source.items():
            sources[pid, gw] = parts
        if gw == gws[0]:
            first_samples = samples
    return Projection(gws, ratings, profiles, summaries, first_samples, sources)


__all__ = ["Projection", "Settings", "Summary", "project"]
