"""Monte Carlo of every fixture, scoring each player with FPL's rules (spec D6-D8)."""
from dataclasses import dataclass

import numpy as np

from .data import Context
from .players import BPS_ASSIST, BPS_CLEAN_SHEET, BPS_CONCEDED, BPS_GOAL, BPS_SAVE, Profile
from .scoring import (
    DEFCON_THRESHOLD,
    GOALS_PER_CONCEDED_POINT,
    LONG_PLAY_MINUTES,
    SAVES_PER_POINT,
    Scoring,
)
from .teams import TeamRatings

FULL_GAME = 90
PARTIAL_START_MINUTES = 45
OTHER_SHARE_FLOOR = 0.05  # own goals and players outside the pool
BPS_NOISE = 4.0  # spread of the BPS a player earns beyond the modelled events
BONUS_POINTS = (3, 2, 1)
MIN_EXPECTED_MINUTES = 5
DEFAULT_ASSISTS_PER_GOAL = 0.75
# Point sources for the backtest split (spec D25); bonus is the total minus these.
SOURCES = (
    "appearance", "goals", "assists", "clean_sheets", "conceded_saves", "defcon", "cards_other"
)


@dataclass
class Summary:
    mean: float
    sd: float
    p10: float
    p90: float
    p_double_digits: float


def _minutes(profile: Profile, available: float, rng, sims: int) -> np.ndarray:
    m = profile.minutes
    is_available = rng.random(sims) < available
    starts = is_available & (rng.random(sims) < m.p_start)
    sixty = starts & (rng.random(sims) < m.p_sixty_if_start)
    cameo = is_available & ~starts & (rng.random(sims) < m.p_cameo)
    full = np.clip(m.start_minutes, LONG_PLAY_MINUTES, FULL_GAME)
    mins = np.where(sixty, full, 0.0)
    mins = np.where(starts & ~sixty, PARTIAL_START_MINUTES, mins)
    return np.where(cameo, min(m.cameo_minutes, LONG_PLAY_MINUTES - 1), mins)


def _allocate(weights: np.ndarray, events: np.ndarray, rng) -> np.ndarray:
    """Share each sim's events out by weight; the last row is 'someone else'."""
    counts = np.zeros_like(weights)
    cum = np.cumsum(weights / weights.sum(axis=0), axis=0)
    for k in range(int(events.max(initial=0))):
        pick = (rng.random(weights.shape[1]) > cum).sum(axis=0)
        pick = np.minimum(pick, weights.shape[0] - 1)
        live = events > k
        counts[pick[live], np.nonzero(live)[0]] += 1
    return counts[:-1]


def simulate_side(side, goals_for, goals_against, lam_against, league, scoring, rng, sims, bps_noise=BPS_NOISE):
    """Points and BPS arrays for one team's players in one fixture, plus each player's mean
    points by source (spec D25)."""
    profiles, available = side
    n = len(profiles)
    mins = np.array([_minutes(p, a, rng, sims) for p, a in zip(profiles, available)]).reshape(n, sims)
    frac = mins / FULL_GAME
    played = mins > 0

    def shares(key, absolute):
        w = np.array([p.rates[key] for p in profiles]).reshape(n, 1) * frac
        other = np.full((1, sims), OTHER_SHARE_FLOOR)
        if absolute:
            other = np.maximum(other, 1 - w.sum(axis=0, keepdims=True))
        return np.vstack([w, other])

    # Goal shares are absolute (they sum to about 1 across a side). FPL gives far more
    # assists than xA implies, so assist shares only rank who gets the assist.
    goals = _allocate(shares("goal_share", True), goals_for, rng)
    avg_goals, assist_rate = league
    assist_events = rng.binomial(goals_for, assist_rate)
    assists = _allocate(shares("assist_share", False), assist_events, rng)
    conceded_on_pitch = rng.binomial(goals_against[None, :].repeat(n, 0), np.clip(frac, 0, 1))
    pos = np.array([p.player.position for p in profiles]).reshape(n, 1)
    clean = (mins >= LONG_PLAY_MINUTES) & (goals_against[None, :] == 0)
    rate = lambda key: np.array([p.rates[key] for p in profiles]).reshape(n, 1)
    saves = rng.poisson(rate("saves") * frac * lam_against / avg_goals) * (pos == 1)
    defcon_hit = rng.poisson(rate("defcon") * frac) >= np.vectorize(DEFCON_THRESHOLD.get)(pos)
    yellow = rng.random((n, sims)) < rate("yellows") * frac

    by_pos = lambda table: np.vectorize(table.get)(pos)
    parts = {
        "appearance": np.where(
            mins >= LONG_PLAY_MINUTES, scoring.long_play, np.where(played, scoring.short_play, 0)
        ),
        "goals": goals * by_pos(scoring.goal),
        "assists": assists * scoring.assist,
        "clean_sheets": clean * by_pos(scoring.clean_sheet),
        "conceded_saves": (conceded_on_pitch // GOALS_PER_CONCEDED_POINT) * by_pos(scoring.conceded)
        + (saves // SAVES_PER_POINT) * scoring.save,
        "defcon": defcon_hit * by_pos(scoring.defcon),
        "cards_other": -yellow.astype(float),
    }
    points = sum(parts[key] for key in SOURCES)
    bps = rate("bps_base") * frac + goals * by_pos(BPS_GOAL) + assists * BPS_ASSIST
    bps = bps + clean * by_pos(BPS_CLEAN_SHEET) + saves * BPS_SAVE
    bps = bps + conceded_on_pitch * by_pos(BPS_CONCEDED) + rng.normal(0, bps_noise, (n, sims))
    bps = np.where(played, bps, -np.inf)
    means = {key: parts[key].mean(axis=1) for key in SOURCES}
    return points.astype(float), bps, means


def league_assist_rate(ctx: Context) -> float:
    """FPL assists per goal so far this season (FPL is generous with assists)."""
    goals = sum(r["goals_scored"] for p in ctx.players.values() for r in p.history)
    assists = sum(r["assists"] for p in ctx.players.values() for r in p.history)
    return min(assists / goals, 1.0) if goals else DEFAULT_ASSISTS_PER_GOAL


def add_bonus(points_list, bps_list):
    """Give 3/2/1 to the top BPS in the fixture (ties ignored)."""
    points = np.vstack(points_list)
    bps = np.vstack(bps_list)
    order = np.argsort(-bps, axis=0)
    cols = np.arange(bps.shape[1])
    for rank, bonus in enumerate(BONUS_POINTS):
        winners = order[rank]
        valid = np.isfinite(bps[winners, cols])
        points[winners[valid], cols[valid]] += bonus
    return points


def simulate_gameweek(
    ctx, gw, profiles, avail, ratings: TeamRatings, scoring, rng, sims,
    bps_noise=BPS_NOISE, sources=None,
):
    """player id -> points samples for this gameweek (players without a game get zeros).
    If `sources` is a dict, it is filled with player id -> mean points by source."""
    league = (float(np.exp(ratings.mu + ratings.home / 2)), league_assist_rate(ctx))
    samples = {}
    for fixture in ctx.fixtures_in(gw):
        lam = {
            fixture.home: ratings.expected_goals(fixture.home, fixture.away, True),
            fixture.away: ratings.expected_goals(fixture.away, fixture.home, False),
        }
        goals = {team: rng.poisson(lam[team], sims) for team in lam}
        points_list, bps_list, ids, means_list = [], [], [], []
        for team, opp in ((fixture.home, fixture.away), (fixture.away, fixture.home)):
            squad = [
                p
                for p in profiles.values()
                if p.player.team == team
                and p.minutes.expected * avail[p.player.id][gw] >= MIN_EXPECTED_MINUTES
            ]
            if not squad:
                continue
            side = (squad, [avail[p.player.id][gw] for p in squad])
            pts, bps, means = simulate_side(
                side, goals[team], goals[opp], lam[opp], league, scoring, rng, sims, bps_noise
            )
            points_list.append(pts)
            means_list.append(means)
            bps_list.append(bps)
            ids += [p.player.id for p in squad]
        if not ids:
            continue
        before_bonus = np.vstack(points_list)
        with_bonus = add_bonus(points_list, bps_list)
        for pid, row in zip(ids, with_bonus):
            samples[pid] = samples.get(pid, 0) + row
        if sources is not None:
            means = {key: np.concatenate([m[key] for m in means_list]) for key in SOURCES}
            bonus = (with_bonus - before_bonus).mean(axis=1)
            for i, pid in enumerate(ids):
                acc = sources.setdefault(pid, dict.fromkeys((*SOURCES, "bonus"), 0.0))
                for key in SOURCES:
                    acc[key] += float(means[key][i])
                acc["bonus"] += float(bonus[i])
    return samples


def summarise(sample) -> Summary:
    arr = np.asarray(sample, dtype=float)
    if arr.ndim == 0:
        return Summary(0.0, 0.0, 0.0, 0.0, 0.0)
    return Summary(
        mean=float(arr.mean()),
        sd=float(arr.std()),
        p10=float(np.percentile(arr, 10)),
        p90=float(np.percentile(arr, 90)),
        p_double_digits=float((arr >= 10).mean()),
    )
