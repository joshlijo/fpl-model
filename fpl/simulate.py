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
from .teams import TeamRatings, blend_odds, draw_goals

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
    # Spec A8 D67 (S2-3): a 60+ start lasts as long as his 60+ starts did; short starts are drawn apart below
    full = np.clip(m.start_minutes if m.sixty_minutes is None else m.sixty_minutes, LONG_PLAY_MINUTES, FULL_GAME)
    mins = np.where(sixty, full, 0.0)
    mins = np.where(starts & ~sixty, PARTIAL_START_MINUTES, mins)
    return np.where(cameo, min(m.cameo_minutes, LONG_PLAY_MINUTES - 1), mins)


def draw_counts(mean, shape, rng) -> np.ndarray:
    """Counts with the given means: Poisson if `shape` is None, else negative binomial with that
    shape (gamma-scaled Poisson; spec D35 candidate 3, defcon counts are wider than Poisson)."""
    if not shape:
        return rng.poisson(mean)
    return rng.poisson(mean * rng.gamma(shape, 1.0 / shape, np.shape(mean)))


def goal_weights(w: np.ndarray, other_share) -> np.ndarray:
    """Goal-share weights (players x sims) plus a last 'someone else' row. `other_share` None:
    someone else gets max(OTHER_SHARE_FLOOR, 1 - sum), so a missing starter's share goes to
    nobody. A number: someone else gets exactly that (own goals) and the players on the pitch
    split the rest in proportion (spec D35 candidate 4)."""
    total = w.sum(axis=0, keepdims=True)
    if other_share is None:
        return np.vstack([w, np.maximum(OTHER_SHARE_FLOOR, 1 - total)])
    scaled = np.where(total > 0, w / np.maximum(total, 1e-12) * (1 - other_share), 0.0)
    return np.vstack([scaled, np.where(total > 0, other_share, 1.0)])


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


@dataclass
class League:
    avg_goals: float
    assist_rate: float  # FPL assists per goal
    assist_factor: dict = None  # position -> multiplier on assist weights (spec D31)
    defcon_shape: float = None  # spec D35 candidate 3: None = Poisson defcon counts
    defcon_scale: float = 1.0  # spec D35 candidate 3: multiplier on the defcon rate
    other_share: float = None  # spec D35 candidate 4: None = today's goal share-out
    defcon_pressure: float = 0.0  # spec D44: exponent on the opponent's expected goals / average
    defcon_own: float = 0.0  # spec D44: exponent on the team's own expected goals / average
    clean_on_pitch: float = 0.0  # spec D57 (a): 1 = a clean sheet needs no goals while the player is on
    other_cards: float = 0.0  # spec D57 (b): 1 = red cards and own goals cost points


def assist_position_factor(ctx: Context) -> dict:
    """FPL assists per xA by position, relative to all positions, before the cutoff (D31).
    Forwards earn about 3x the FPL assists their xA implies (F14), so xA shares alone give
    them about half their assists."""
    assists, xa = {}, {}
    for p in ctx.players.values():
        for row in p.history:
            assists[p.position] = assists.get(p.position, 0) + row["assists"]
            xa[p.position] = xa.get(p.position, 0.0) + float(row["expected_assists"])
    total = sum(assists.values()) / max(sum(xa.values()), 1e-6)
    return {
        pos: (assists.get(pos, 0) / xa[pos] / total) if xa.get(pos, 0) > 1 and total > 0 else 1.0
        for pos in (1, 2, 3, 4)
    }


def simulate_side(
    side, goals_for, goals_against, lam_against, league, scoring, rng, sims, bps_noise=BPS_NOISE, lam_for=None,
):
    """Points and BPS arrays for one team's players in one fixture, plus each player's mean
    points by source (spec D25)."""
    profiles, available = side
    n = len(profiles)
    mins = np.array([_minutes(p, a, rng, sims) for p, a in zip(profiles, available)]).reshape(n, sims)
    frac = mins / FULL_GAME
    played = mins > 0

    pos = np.array([p.player.position for p in profiles]).reshape(n, 1)

    def assist_shares():
        """xA shares scaled by the position's FPL-assists-per-xA factor (spec D31)."""
        base = np.array([p.rates["assist_share"] for p in profiles]).reshape(n, 1)
        factor = np.vectorize(league.assist_factor.get)(pos, 1.0) if league.assist_factor else 1.0
        w = base * factor * frac
        return np.vstack([w, np.full((1, sims), OTHER_SHARE_FLOOR)])

    # Goal shares are absolute (they sum to about 1 across a side). FPL gives far more
    # assists than xA implies, so assist shares only rank who gets the assist.
    goal_w = np.array([p.rates["goal_share"] for p in profiles]).reshape(n, 1) * frac
    goals = _allocate(goal_weights(goal_w, league.other_share), goals_for, rng)
    avg_goals, assist_rate = league.avg_goals, league.assist_rate
    assist_events = rng.binomial(goals_for, assist_rate)
    assists = _allocate(assist_shares(), assist_events, rng)
    conceded_on_pitch = rng.binomial(goals_against[None, :].repeat(n, 0), np.clip(frac, 0, 1))
    conceded_now = conceded_on_pitch if league.clean_on_pitch else goals_against[None, :]
    clean = (mins >= LONG_PLAY_MINUTES) & (conceded_now == 0)
    rate = lambda key: np.array([p.rates[key] for p in profiles]).reshape(n, 1)
    saves = rng.poisson(rate("saves") * frac * lam_against / avg_goals) * (pos == 1)
    # Spec D44: more defensive actions under pressure and with less of the ball.
    match = (lam_against / league.avg_goals) ** league.defcon_pressure
    if lam_for is not None:
        match *= (lam_for / league.avg_goals) ** league.defcon_own
    defcon_mean = rate("defcon") * league.defcon_scale * match * frac
    defcon_count = draw_counts(defcon_mean, league.defcon_shape, rng)
    defcon_hit = defcon_count >= np.vectorize(DEFCON_THRESHOLD.get)(pos)
    yellow = rng.random((n, sims)) < rate("yellows") * frac
    cards = yellow * float(scoring.yellow)  # spec A8 D76 (S2-8): the game's value, not a fixed -1
    if league.other_cards:  # drawn last, so the other draws match today's when this is off
        red = rng.random((n, sims)) < rate("reds") * frac
        own = rng.poisson(rate("own_goals") * frac)
        cards = cards + red * scoring.red + own * scoring.own_goal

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
        "cards_other": cards,
    }
    points = sum(parts[key] for key in SOURCES)
    bps = rate("bps_base") * frac + goals * by_pos(BPS_GOAL) + assists * BPS_ASSIST
    bps = bps + clean * by_pos(BPS_CLEAN_SHEET) + saves * BPS_SAVE
    bps = bps + conceded_on_pitch * by_pos(BPS_CONCEDED) + rng.normal(0, bps_noise, (n, sims))
    bps = np.where(played, bps, -np.inf)
    means = {key: parts[key].mean(axis=1) for key in SOURCES}
    return points.astype(float), bps, means


def own_goal_share(ctx: Context) -> float:
    """Own goals as a share of all goals before the cutoff (spec D35 candidate 4)."""
    own = sum(r.get("own_goals", 0) for p in ctx.players.values() for r in p.history)
    goals = sum((f.home_goals or 0) + (f.away_goals or 0) for f in ctx.fixtures if f.finished)
    return own / goals if goals else OTHER_SHARE_FLOOR


def league_assist_rate(ctx: Context) -> float:
    """FPL assists per team goal so far this season (FPL is generous with assists). Own goals
    count as team goals but never earn an assist, so they stay in the denominator (A8 S2-8)."""
    goals = sum(r["goals_scored"] + r.get("own_goals", 0) for p in ctx.players.values() for r in p.history)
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
    bps_noise=BPS_NOISE, sources=None, assist_strength=1.0, goals_shape=None,
    defcon_shape=None, defcon_scale=1.0, other_share=None, other_share_measured=False,
    defcon_pressure=0.0, defcon_own=0.0, odds=None, odds_weight=0.0,
    clean_on_pitch=0.0, other_cards=0.0,
):
    """player id -> points samples for this gameweek (players without a game get zeros).
    If `sources` is a dict, it is filled with player id -> mean points by source."""
    factor = (
        {pos: f**assist_strength for pos, f in assist_position_factor(ctx).items()}
        if assist_strength else None
    )
    league = League(
        float(np.exp(ratings.mu + ratings.home / 2)), league_assist_rate(ctx), factor,
        defcon_shape, defcon_scale, own_goal_share(ctx) if other_share_measured else other_share,
        defcon_pressure, defcon_own, clean_on_pitch, other_cards,
    )
    samples = {}
    for fixture in ctx.fixtures_in(gw):
        lam = {
            fixture.home: ratings.expected_goals(fixture.home, fixture.away, True),
            fixture.away: ratings.expected_goals(fixture.away, fixture.home, False),
        }
        if odds_weight and odds and fixture.id in odds:  # spec D45
            home, away = odds[fixture.id]
            lam = {
                fixture.home: blend_odds(lam[fixture.home], home, odds_weight),
                fixture.away: blend_odds(lam[fixture.away], away, odds_weight),
            }
        goals = {team: draw_goals(lam[team], goals_shape, rng, sims)[0] for team in lam}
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
                side, goals[team], goals[opp], lam[opp], league, scoring, rng, sims, bps_noise,
                lam_for=lam[team],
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
