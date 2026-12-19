"""Team attack and defence ratings fitted to match xG (spec D5)."""
from collections import defaultdict
from dataclasses import dataclass

import numpy as np

from .data import Context
from .weights import recency_weight

XG_BLEND = 0.7  # target = 70% xG + 30% actual goals: xG is steadier, goals keep it honest
RIDGE = 1.0  # pulls ratings towards average; tuned 27 Nov 2026 (spec D18), was 4
# Separate pulls (spec D30, 30 Nov 2026): attack ratings were 5x too spread out, defence 2x.
ATTACK_RIDGE = 16.0  # spec A8 D66 (19 Dec 2026), was 32 (A5): passed D34, slope, group gap and holdout
DEFENCE_RIDGE = 4.0
NEWTON_STEPS = 50
MAX_STEP = 0.5  # damp Newton steps so early iterations cannot overflow


@dataclass
class TeamRatings:
    mu: float
    home: float
    attack: dict
    defence: dict
    missing_xg: int = 0  # finished sides fitted on goals because no player xG was loaded (spec A8 D69)

    def expected_goals(self, team: int, opponent: int, at_home: bool) -> float:
        log_rate = self.mu + self.attack[team] - self.defence[opponent]
        return float(np.exp(log_rate + (self.home if at_home else 0.0)))


def match_xg(ctx: Context) -> dict:
    """(fixture id, team id) -> summed player xG for finished fixtures."""
    by_fixture = {f.id: f for f in ctx.fixtures if f.finished}
    totals = defaultdict(float)
    for player in ctx.players.values():
        for row in player.history:
            fixture = by_fixture.get(row["fixture"])
            if fixture is None:
                continue
            team = fixture.home if row["was_home"] else fixture.away
            totals[(fixture.id, team)] += float(row["expected_goals"])
    return totals


def fit_ratings(
    ctx: Context,
    half_life: float,
    ridge: float = RIDGE,
    xg_blend: float = XG_BLEND,
    attack_ridge: float = None,
    defence_ridge: float = None,
    goal_level: float = 0.0,
    ppg_weight: float = 0.0,
) -> TeamRatings:
    """Poisson ratings with a ridge pulling each side towards average. `attack_ridge` and
    `defence_ridge` override `ridge` for one side (spec D30 candidates). `goal_level` moves the
    league rate from the blended target's level towards actual goals (0 = off, 1 = all the way;
    spec D35 candidate 4: goals have run at about 0.95 of xG). `ppg_weight` adds weight x (points
    per game - league mean) to each attack (spec D37)."""
    teams = sorted(ctx.teams)
    index = {t: i for i, t in enumerate(teams)}
    n = len(teams)
    xg = match_xg(ctx)
    rows, targets, weights, goal_list = [], [], [], []
    missing = 0
    for f in ctx.fixtures:
        if not f.finished:
            continue
        w = recency_weight(f.gw, ctx.as_of_gw, half_life)
        for team, opp, at_home, goals in (
            (f.home, f.away, 1.0, f.home_goals),
            (f.away, f.home, 0.0, f.away_goals),
        ):
            x = np.zeros(2 + 2 * n)
            x[0], x[1] = 1.0, at_home
            x[2 + index[team]] = 1.0
            x[2 + n + index[opp]] = -1.0
            rows.append(x)
            if (f.id, team) in xg:
                targets.append(xg_blend * xg[(f.id, team)] + (1 - xg_blend) * (goals or 0))
            else:  # spec A8 D69 (S2-2): no player xG loaded yet (e.g. right after a weekend); 0 would
                missing += 1  # have made the target 0.3 x goals and pulled every rating down
                targets.append(float(goals or 0))
            goal_list.append(goals or 0)
            weights.append(w)
    X, y, w = np.array(rows), np.array(targets), np.array(weights)
    goals = np.array(goal_list, dtype=float)
    beta = np.zeros(2 + 2 * n)
    beta[0] = np.log(max(np.average(y, weights=w), 0.1))
    penalty = np.full(2 + 2 * n, ridge)
    penalty[:2] = 0.0
    penalty[2 : 2 + n] = ridge if attack_ridge is None else attack_ridge
    penalty[2 + n :] = ridge if defence_ridge is None else defence_ridge
    for _ in range(NEWTON_STEPS):
        rate = np.exp(X @ beta)
        gradient = X.T @ (w * (y - rate)) - penalty * beta
        hessian = (X * (w * rate)[:, None]).T @ X + np.diag(penalty)
        step = np.linalg.solve(hessian, gradient)
        beta += step / max(1.0, np.abs(step).max() / MAX_STEP)
    if goal_level:
        beta[0] += goal_level * np.log(max(w @ goals, 1e-6) / max(w @ y, 1e-6))
    attack = {t: float(beta[2 + index[t]]) for t in teams}
    if ppg_weight:
        ppg = points_per_game(ctx)
        league = float(np.mean(list(ppg.values())))
        attack = {t: a + ppg_weight * (ppg.get(t, league) - league) for t, a in attack.items()}
    defence = {t: float(beta[2 + n + index[t]]) for t in teams}
    return TeamRatings(mu=float(beta[0]), home=float(beta[1]), attack=attack, defence=defence, missing_xg=missing)


def blend_odds(lam: float, odds_lam: float, weight: float) -> float:
    """Expected goals from ratings and from the odds, blended on the log scale (spec D45)."""
    return float(np.exp((1 - weight) * np.log(lam) + weight * np.log(odds_lam)))


def points_per_game(ctx: Context) -> dict:
    """Team -> league points per game from finished fixtures before the cutoff (spec D37)."""
    points, games = defaultdict(float), defaultdict(int)
    for f in ctx.fixtures:
        if not f.finished:
            continue
        for team, gf, ga in ((f.home, f.home_goals, f.away_goals), (f.away, f.away_goals, f.home_goals)):
            points[team] += 3 if gf > ga else 1 if gf == ga else 0
            games[team] += 1
    return {t: points[t] / games[t] for t in games}


def draw_goals(lam, shape, rng, sims: int) -> np.ndarray:
    """Team goals for each sim. `shape` None: Poisson. A number: negative binomial with the same
    mean and variance mean + mean^2 / shape, drawn as a Poisson with a gamma-scaled rate (spec
    D35: Poisson gives too few 0-goal games, 0.240 predicted v 0.289 actual)."""
    lam = np.asarray(lam, dtype=float).reshape(-1, 1)
    if not shape:
        return rng.poisson(lam, (lam.shape[0], sims))
    return rng.poisson(lam * rng.gamma(shape, 1.0 / shape, (lam.shape[0], sims)))


def p_zero(lam: float, shape) -> float:
    """Chance of 0 goals under `draw_goals`."""
    return float(np.exp(-lam)) if not shape else float((shape / (shape + lam)) ** shape)
