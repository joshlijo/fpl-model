"""Run the whole projection: ratings, profiles, availability, simulation."""
from dataclasses import dataclass

import numpy as np

from .availability import availability, yellow_ban_risk
from .data import Context
from . import simulate, teams
from .players import PRIOR_NINETIES, START_PRIOR, build_profiles, use_sixty_mean, with_crowd
from .scoring import Scoring
from .simulate import Summary, simulate_gameweek, summarise
from .takers import apply_taker_changes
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
    # Spec D35 candidate 1 (adopted 1 Dec 2026, retested on the new base): team goals are negative
    # binomial; shape 20 passed the D34 gates on both seeds (4-15 failed correlation).
    goals_shape: float = 20.0
    # Spec D35 candidate 3 (adopted 1 Dec 2026): defcon counts are wider than Poisson; NB shape 30
    # passed the D34 gates on both seeds (the likelihood prefers 15-20, which failed correlation).
    defcon_shape: float = 30.0
    defcon_scale: float = 1.0  # spec D35 candidate 3: multiplier on each player's defcon rate
    defcon_prior: float = None  # spec D35 candidate 3: prior 90s for defcon only (None = prior_nineties)
    # Spec D35 candidate 6 (adopted 1 Dec 2026): a keeper's own saves rate barely predicts his saves
    # (coefficient 0.14 v 1.0 used), so it is pulled hard towards the price-band prior.
    saves_prior: float = 32.0
    goal_level: float = 0.0  # spec D35 candidate 4 (not adopted): rate towards actual goals (0 off, 1 full)
    other_share: float = None  # spec D35 candidate 4: fixed 'someone else' goal share (None = today)
    ppg_weight: float = 0.0  # spec D37 (not adopted): attack + weight x (points per game - league mean)
    # Spec D35 candidate 4 (adopted 1 Dec 2026): 'someone else' gets the own-goal share measured
    # before the cutoff and players on the pitch split the rest; it used to get about 11% v 4%.
    other_share_measured: float = 1.0
    defcon_pressure: float = 0.0  # spec D44: defcon x (opponent's expected goals / average)^this
    defcon_own: float = 0.0  # spec D44: defcon x (own expected goals / average)^this
    # Spec D42 (adopted 2 Dec 2026): the coming week's start chance moves on the logit scale by this x
    # net transfers / owners before the deadline (fitted 5.09). Live plans apply it to unflagged players.
    crowd_weight: float = 5.0
    yellow_bans: float = 1.0  # spec D43 (2 Dec 2026): 1 = chance of a 5-yellow ban lowers availability
    sixty_mean: float = 1.0  # spec A8 D67: 1 = a 60+ start lasts his 60+ mean; 0 = the all-starts mean (old)
    penalty_moves: float = 1.0  # spec D39: 1 = move penalty share to a new first-choice taker (live only)
    # Spec D52 (Joshua, 15 Dec 2026): value the bench and the vice-captain from the simulation (plan only).
    # Spec D57 (adopted 15 Dec 2026 on branch a7-part1; passed D34 on GW4-12 and the GW13-15 holdout, both seeds):
    clean_on_pitch: float = 0.0  # (a) 1 = a clean sheet needs no goals while the player is on the pitch. Adopted 15 Dec, then switched off the same day (Joshua): 105 past weeks, +0.0010 ± 0.0002 corr with it off (spec A7 part 3)
    other_cards: float = 1.0  # (b) red cards and own goals cost points
    simulated_bench: float = 1.0  # adopted on branch a7-part1 (replay: +4.67 ± 3.03 / −0.58 ± 0.79 a week); merge after GW16
    odds_weight: float = 0.0  # spec D45 (rejected 2 Dec 2026, retest after GW19): odds' weight, log scale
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
    ctx: Context, gws: list, settings: Settings, overrides: dict = None, use_flags: bool = True,
    crowd: dict = None, taker_changes: dict = None, odds: dict = None,
) -> Projection:
    """use_flags=False ignores today's injury flags (the backtest must not see them). `crowd`:
    player id -> net transfers / owners in the open window, used for the first week (spec D42).
    `taker_changes`: team -> (old, new, gameweek) penalty-taker changes (spec D39, live only).
    `odds`: fixture id -> (home, away) odds-implied expected goals (spec D45)."""
    rng = np.random.default_rng(settings.seed)
    scoring = Scoring.from_bootstrap(ctx.bootstrap)
    ratings = fit_ratings(
        ctx, settings.team_half_life, settings.ridge, settings.xg_blend,
        settings.attack_ridge, settings.defence_ridge, settings.goal_level, settings.ppg_weight,
    )
    profiles = build_profiles(
        ctx,
        settings.rate_half_life,
        settings.minutes_half_life,
        settings.prior_nineties,
        settings.start_prior,
        settings.defcon_prior,
        settings.saves_prior,
    )
    profiles = use_sixty_mean(profiles, settings.sixty_mean)
    if use_flags and taker_changes and settings.penalty_moves:
        profiles = apply_taker_changes(ctx, profiles, taker_changes, settings.rate_half_life)
    kickoffs = ctx.kickoffs() if use_flags else None
    avail = {
        pid: availability(p, gws, ctx.bootstrap, kickoffs) if use_flags else {gw: 1.0 for gw in gws}
        for pid, p in ctx.players.items()
    }
    if use_flags and settings.yellow_bans:  # spec D43: live plans only (no history to backtest)
        for pid, by_gw in yellow_ban_risk(ctx, profiles, gws).items():
            for gw, chance in by_gw.items():
                avail[pid][gw] *= 1 - chance
    for pid, by_gw in (overrides or {}).items():
        avail[pid].update(by_gw)
    summaries, first_samples, sources = {}, {}, {}
    first_profiles = (
        with_crowd(profiles, crowd, settings.crowd_weight) if crowd and settings.crowd_weight else profiles
    )
    for gw in gws:
        by_source = {}
        samples = simulate_gameweek(
            ctx, gw, first_profiles if gw == gws[0] else profiles, avail, ratings, scoring, rng, settings.sims, settings.bps_noise,
            sources=by_source,
            assist_strength=settings.assist_position_factor,
            goals_shape=settings.goals_shape,
            defcon_shape=settings.defcon_shape,
            defcon_scale=settings.defcon_scale,
            other_share=settings.other_share,
            other_share_measured=bool(settings.other_share_measured),
            defcon_pressure=settings.defcon_pressure,
            defcon_own=settings.defcon_own,
            odds=odds,
            odds_weight=settings.odds_weight,
            clean_on_pitch=settings.clean_on_pitch,
            other_cards=settings.other_cards,
        )
        for pid, sample in samples.items():
            summaries[pid, gw] = summarise(sample)
        for pid, parts in by_source.items():
            sources[pid, gw] = parts
        if gw == gws[0]:
            first_samples = samples
    return Projection(gws, ratings, profiles, summaries, first_samples, sources)


__all__ = ["Projection", "Settings", "Summary", "project"]
