"""Backtest and tuning (spec D11, revised by A1: D16-D19).

For each finished gameweek from FIRST_GW, rebuild the model from data before it, predict,
and compare with actual points against two baselines. Tuning varies one setting at a time
and keeps a change only if it wins walk-forward checks by more than the week-to-week noise.
"""
import dataclasses
from dataclasses import dataclass, field, replace
from statistics import mean, stdev

import numpy as np

from .data import build_context
from .players import crowd_flow
from .projection import Settings, project
from .scoring import (
    DEFCON_THRESHOLD,
    GOALS_PER_CONCEDED_POINT,
    LONG_PLAY_MINUTES,
    SAVES_PER_POINT,
    Scoring,
)
from .simulate import SOURCES
from .teams import blend_odds, fit_ratings, match_xg, p_zero

FIRST_GW = 4
POOL_LOOKBACK = 3  # pool: played in any of the 3 gameweeks before (known in advance)
LAST_N = 5
CHECK_WEEKS = 5  # walk-forward checks on the last 5 weeks (spec D34: GW8-12; was 4 to A5)
GRID = {
    "rate_half_life": (3.0, 4.5, 6.0, 9.0, 13.0, 20.0),
    "minutes_half_life": (1.0, 1.5, 2.0, 3.0, 4.0),
    "team_half_life": (4.0, 6.0, 8.0, 12.0, 20.0),
    "prior_nineties": (1.0, 2.0, 4.0, 6.0, 9.0),
    "attack_ridge": (8.0, 16.0, 32.0, 64.0),  # replaced `ridge` (spec D30)
    "defence_ridge": (1.0, 2.0, 4.0, 8.0),
    "xg_blend": (0.4, 0.55, 0.7, 0.85, 1.0),
    "bps_noise": (2.0, 3.0, 4.0, 6.0, 8.0),
}
POSITIONS = {1: "GKP", 2: "DEF", 3: "MID", 4: "FWD"}
PRICE_BANDS = ((0, 5, "under £5m"), (5, 7, "£5–6.9m"), (7, 9, "£7–8.9m"), (9, 99, "£9m+"))
CALIBRATION_EDGES = (0, 1, 2, 3, 4, 5, 6, 99)
METHODS = ("model", "last5", "season")
METHOD_NAMES = {"model": "Model", "last5": "Last-5 pts/game", "season": "Season pts/game"}
GROUP_SIZE = 30  # spec D20: top MID/FWD by xG + xA per 90 before the week
GROUP_MIN_MINUTES = 450
ALL_SOURCES = (*SOURCES, "bonus")
SOURCE_NAMES = {
    "appearance": "Appearance", "goals": "Goals", "assists": "Assists", "bonus": "Bonus",
    "clean_sheets": "Clean sheets", "conceded_saves": "Conceded and saves", "defcon": "Defcon",
    "cards_other": "Cards, own goals, penalties",
}


@dataclass
class Row:
    pid: int
    gw: int
    position: int
    price: float  # at the time
    in_pool: bool
    played: bool
    actual: float
    model: float
    last5: float
    season: float
    in_group: bool = False  # spec D20 attacker group
    pred_sources: dict = field(default_factory=dict)
    act_sources: dict = field(default_factory=dict)


def actual_sources(row: dict, position: int, scoring: Scoring) -> dict:
    """FPL points in one history row split by source; adds up to `total_points` (spec D25)."""
    minutes = row["minutes"]
    conceded = (row["goals_conceded"] // GOALS_PER_CONCEDED_POINT) * scoring.conceded[position]
    return {
        "appearance": (
            scoring.long_play if minutes >= LONG_PLAY_MINUTES else scoring.short_play if minutes else 0
        ),
        "goals": row["goals_scored"] * scoring.goal[position],
        "assists": row["assists"] * scoring.assist,
        "clean_sheets": row["clean_sheets"] * scoring.clean_sheet[position],
        "conceded_saves": conceded + (row["saves"] // SAVES_PER_POINT) * scoring.save,
        "defcon": scoring.defcon[position]
        * (row.get("defensive_contribution", 0) >= DEFCON_THRESHOLD[position]),
        "cards_other": row["yellow_cards"] * scoring.yellow
        + row["red_cards"] * scoring.red
        + row["own_goals"] * scoring.own_goal
        + row["penalties_saved"] * scoring.penalty_saved
        + row["penalties_missed"] * scoring.penalty_missed,
        "bonus": row["bonus"] * scoring.bonus,
    }


def attacker_group(ctx) -> set:
    """Spec D20: the 30 MID/FWD with the highest xG + xA per 90, 450+ minutes before the week."""
    ranked = []
    for pid, player in ctx.players.items():
        minutes = sum(h["minutes"] for h in player.history)
        if player.position in (3, 4) and minutes >= GROUP_MIN_MINUTES:
            xgi = sum(
                float(h["expected_goals"]) + float(h["expected_assists"]) for h in player.history
            )
            ranked.append((xgi / minutes * 90, pid))
    return {pid for _, pid in sorted(ranked, reverse=True)[:GROUP_SIZE]}


def week_crowd(raw: dict, gw: int) -> dict:
    """Spec D42: each player's net transfers / owners in the window before week `gw`'s deadline.
    The history row for `gw` holds that window's transfers, all made before the deadline."""
    out = {}
    for pid, rows in raw["histories"].items():
        for h in rows:
            if h["round"] == gw and "transfers_balance" in h:
                out[pid] = crowd_flow(h["transfers_balance"], h["selected"])
                break
    return out


def week_rows(raw: dict, gw: int, settings: Settings) -> list:
    ctx = build_context(raw, as_of_gw=gw)
    crowd = week_crowd(raw, gw) if settings.crowd_weight else None
    proj = project(ctx, [gw], settings, use_flags=False, crowd=crowd, odds=raw.get("odds"))
    scoring = Scoring.from_bootstrap(ctx.bootstrap)
    group = attacker_group(ctx)
    rows = []
    for pid, player in ctx.players.items():
        this_week = [h for h in raw["histories"].get(pid, []) if h["round"] == gw]
        if not this_week:
            continue
        before = player.history
        games = len(this_week)  # fixtures that week (known from the schedule)
        points = [h["total_points"] for h in before]
        act_sources = dict.fromkeys(ALL_SOURCES, 0.0)
        for h in this_week:
            for key, value in actual_sources(h, player.position, scoring).items():
                act_sources[key] += value
        rows.append(Row(
            pid=pid,
            gw=gw,
            position=player.position,
            price=player.price,
            in_pool=any(h["minutes"] > 0 and h["round"] >= gw - POOL_LOOKBACK for h in before),
            played=any(h["minutes"] > 0 for h in this_week),
            actual=float(sum(h["total_points"] for h in this_week)),
            model=proj.mean(pid, gw),
            last5=games * (mean(points[-LAST_N:]) if points else 0.0),
            season=games * (mean(points) if points else 0.0),
            in_group=pid in group,
            pred_sources=proj.sources.get((pid, gw), dict.fromkeys(ALL_SOURCES, 0.0)),
            act_sources=act_sources,
        ))
    return rows


@dataclass
class TeamRow:
    """One side of one fixture: goals predicted from ratings fitted before the week (D30)."""
    gw: int
    team: int
    opponent: int
    home: bool
    predicted: float
    attack: float  # the team's attack rating (log scale)
    defence: float  # the opponent's defence rating (log scale)
    home_term: float
    xg: float
    goals: int
    p_zero: float = 0.0  # predicted chance of 0 goals (spec D35)


def team_week_rows(raw: dict, gw: int, settings: Settings, full=None) -> list:
    ctx = build_context(raw, as_of_gw=gw)
    r = fit_ratings(
        ctx, settings.team_half_life, settings.ridge, settings.xg_blend,
        settings.attack_ridge, settings.defence_ridge, settings.goal_level, settings.ppg_weight,
    )
    full = full or build_context(raw)  # only to score the week afterwards
    xg = match_xg(full)
    rows = []
    for f in full.fixtures_in(gw):
        if not f.finished:
            continue
        sides = ((f.home, f.away, True, f.home_goals), (f.away, f.home, False, f.away_goals))
        for team, opp, home, goals in sides:
            predicted = r.expected_goals(team, opp, home)
            if settings.odds_weight and f.id in raw.get("odds", {}):  # spec D45
                predicted = blend_odds(predicted, raw["odds"][f.id][0 if home else 1], settings.odds_weight)
            rows.append(TeamRow(
                gw=gw, team=team, opponent=opp, home=home,
                predicted=predicted, p_zero=p_zero(predicted, settings.goals_shape),
                attack=r.attack[team], defence=r.defence[opp], home_term=r.home if home else 0.0,
                xg=xg.get((f.id, team), 0.0), goals=goals or 0,
            ))
    return rows


def run_teams(raw: dict, gws: list, settings: Settings) -> list:
    full = build_context(raw)
    return [row for gw in gws for row in team_week_rows(raw, gw, settings, full)]


def team_slopes(rows: list) -> dict:
    """Slope of actual on predicted team goals (1 = calibrated, below 1 = too spread out), and
    per rating part: log(xG) regressed on attack, -defence and home (1 = right size)."""
    pred = np.array([r.predicted for r in rows])
    xg = np.array([r.xg for r in rows])
    goals = np.array([r.goals for r in rows])
    X = np.column_stack([np.ones(len(rows)), [r.attack for r in rows], [-r.defence for r in rows],
                         [r.home_term for r in rows]])
    parts = np.linalg.lstsq(X, np.log(np.maximum(xg, 0.05)), rcond=None)[0]
    return {
        "xg": float(np.polyfit(pred, xg, 1)[0]),
        "goals": float(np.polyfit(pred, goals, 1)[0]),
        "attack": float(parts[1]),
        "defence": float(parts[2]),
        "home": float(parts[3]),
    }


def run(raw: dict, gws: list, settings: Settings) -> list:
    return [row for gw in gws for row in week_rows(raw, gw, settings)]


@dataclass
class Metrics:
    n: int
    corr: float
    mae: float
    bias: float  # actual minus predicted
    mse: float = float("nan")  # mean squared error: lowest at the true mean (MAE: at the median)


def metrics(rows: list, method: str) -> Metrics:
    if len(rows) < 2:
        return Metrics(len(rows), float("nan"), float("nan"), float("nan"), float("nan"))
    pred = np.array([getattr(r, method) for r in rows])
    actual = np.array([r.actual for r in rows])
    corr = float(np.corrcoef(pred, actual)[0, 1]) if pred.std() > 0 else float("nan")
    return Metrics(
        len(rows), corr, float(np.abs(pred - actual).mean()), float((actual - pred).mean()),
        float(((pred - actual) ** 2).mean()),
    )


def pool(rows: list) -> list:
    return [r for r in rows if r.in_pool]


def by_week(rows: list, method: str = "model") -> dict:
    gws = sorted({r.gw for r in rows})
    return {gw: metrics([r for r in pool(rows) if r.gw == gw], method) for gw in gws}


# ---- tuning -------------------------------------------------------------------------


@dataclass
class Verdict:
    name: str
    default: float
    picks: dict  # check week -> value chosen on the weeks before it
    gains: list  # correlation gain over default, one per check week
    mae_changes: list  # mean error change (positive = worse), one per check week
    best_overall: float
    keep: bool

    @property
    def mean_gain(self) -> float:
        return mean(self.gains)

    @property
    def se_gain(self) -> float:
        return _se(self.gains)

    @property
    def mean_mae_change(self) -> float:
        return mean(self.mae_changes)

    @property
    def se_mae(self) -> float:
        return _se(self.mae_changes)


def _se(values: list) -> float:
    return stdev(values) / len(values) ** 0.5 if len(values) > 1 else float("inf")


def walk_forward(name: str, scores: dict, default: float, check_weeks: list) -> Verdict:
    """scores: value -> {gw: Metrics}. Spec D17's rule.

    For each check week c, choose the value with the best mean correlation on the weeks
    before c, then score week c against the default. Keep a change only if the mean gain
    beats one standard error and mean error gets no worse by more than one standard error.
    """
    picks, gains, mae_changes = {}, [], []

    def mean_corr(metrics) -> float:  # a week with no correlation (NaN) is left out, not allowed to win
        found = [m.corr for m in metrics if m.corr == m.corr]
        return mean(found) if found else float("-inf")

    for c in check_weeks:
        pick = max(scores, key=lambda v: mean_corr(m for gw, m in scores[v].items() if gw < c))
        picks[c] = pick
        gain = scores[pick][c].corr - scores[default][c].corr
        if gain == gain:  # no gain to count when either week has no correlation
            gains.append(gain)
            mae_changes.append(scores[pick][c].mae - scores[default][c].mae)
    best = max(scores, key=lambda v: mean_corr(scores[v].values()))
    gain_ok = mean(gains) > _se(gains)
    mae_ok = mean(mae_changes) <= _se(mae_changes)
    return Verdict(name, default, picks, gains, mae_changes, best, gain_ok and mae_ok and best != default)


def tune(raw: dict, gws: list, base: Settings, grid: dict = GRID, log=print) -> list:
    check_weeks = gws[-CHECK_WEEKS:]
    verdicts = []
    for name, values in grid.items():
        default = getattr(base, name)
        scores = {}
        for value in sorted(set(values) | {default}):
            scores[value] = by_week(run(raw, gws, replace(base, **{name: value})))
            log(f"{name}={value}: mean corr {mean(m.corr for m in scores[value].values()):.4f}")
        verdicts.append(walk_forward(name, scores, default, check_weeks))
    return verdicts


# ---- comparing settings (spec A5 bar) ---------------------------------------------


def _assist_ratio(rows: list, position: int) -> float:
    group = [r for r in rows if r.position == position]
    pred = sum(r.pred_sources.get("assists", 0.0) for r in group)
    act = sum(r.act_sources.get("assists", 0.0) for r in group)
    return pred / act if act else float("nan")


def _source_means(rows: list, position: int, key: str) -> tuple:
    """(predicted, actual) mean points per player-game from one source (spec D35)."""
    group = [r for r in rows if r.position == position]
    if not group:
        return (float("nan"), float("nan"))
    return (mean(r.pred_sources.get(key, 0.0) for r in group),
            mean(r.act_sources.get(key, 0.0) for r in group))


def _bar_measures(rows: list, team_rows: list) -> dict:
    p = pool(rows)
    m = metrics(p, "model")
    played = [r for r in p if r.played]
    slopes = team_slopes(team_rows) if team_rows else {}  # spec A8 D76 (S4-10): once, not four times
    return {
        "corr": m.corr,
        "mae": m.mae,
        "slope": {name: slope([r for r in p if r.position == pos]) for pos, name in POSITIONS.items()},
        "team_slope": slopes["xg"] if team_rows else float("nan"),
        "team_parts": {k: slopes[k] for k in ("attack", "defence", "home")} if team_rows else {},
        "assists": {name: _assist_ratio(p, pos) for pos, name in POSITIONS.items() if pos > 1},
        # Spec D35: keeper and defender levels by source, and team goals at 0.
        "played_slope": {name: slope([r for r in played if r.position == pos])
                         for pos, name in POSITIONS.items() if pos <= 2},
        "cs": {name: _source_means(p, pos, "clean_sheets") for pos, name in POSITIONS.items() if pos <= 2},
        "defcon": {name: _source_means(p, pos, "defcon") for pos, name in ((2, "DEF"), (3, "MID"))},
        "saves": {"GKP": _source_means(p, 1, "conceded_saves")},
        "p_zero": (mean(r.p_zero for r in team_rows), mean(r.goals == 0 for r in team_rows))
        if team_rows else (float("nan"), float("nan")),
        "goals": (mean(r.predicted for r in team_rows), mean(r.goals for r in team_rows))
        if team_rows else (float("nan"), float("nan")),
    }


def position_bias(rows: list) -> dict:
    """Position -> (mean of predicted − actual, its standard error), pool rows (spec D34 revised)."""
    out = {}
    for pos, name in POSITIONS.items():
        diffs = [r.model - r.actual for r in pool(rows) if r.position == pos]
        if len(diffs) > 1:
            out[name] = (mean(diffs), stdev(diffs) / len(diffs) ** 0.5)
    return out


def bias_gate(before: dict, after: dict) -> bool:
    """Spec D34 (revised 1 Dec 2026): no position's total bias moves away from 0 by more than
    1 se. MAE is no longer a gate: FPL points are skewed, so MAE is lowest at the median and
    rejects any fix that moves a mean towards the truth."""
    return all(abs(after[k][0]) - abs(before[k][0]) <= before[k][1] for k in before if k in after)


def compare_settings(raw: dict, gws: list, base: Settings, changes: dict, seeds=(12, 1),
                     check_weeks: int = CHECK_WEEKS) -> dict:
    """Changed settings against `base`, on each seed: the A5 bar measures (spec D30, D31).

    corr_change / mae_change: per seed, mean and standard error over the last CHECK_WEEKS weeks
    of (changed − base). Other measures are for the changed settings, averaged over seeds."""
    checks = gws[-check_weeks:]
    per_seed = []
    for seed in seeds:
        before = run(raw, gws, replace(base, seed=seed))
        changed_settings = replace(base, seed=seed, **changes)
        after = run(raw, gws, changed_settings)
        wb, wa = by_week(before), by_week(after)
        corr_d = [wa[c].corr - wb[c].corr for c in checks]
        mae_d = [wa[c].mae - wb[c].mae for c in checks]
        mse_d = [wa[c].mse - wb[c].mse for c in checks]
        measures = _bar_measures(after, run_teams(raw, gws, changed_settings))
        measures["corr_diffs"], measures["mse_diffs"] = corr_d, mse_d  # spec D64: pooled across seasons
        measures["corr_change"] = (mean(corr_d), _se(corr_d))
        measures["mae_change"] = (mean(mae_d), _se(mae_d))
        measures["mse_change"] = (mean(mse_d), _se(mse_d))
        measures["bias_before"], measures["bias"] = position_bias(before), position_bias(after)
        measures["corr_ok"] = mean(corr_d) >= -_se(corr_d)
        measures["bias_ok"] = bias_gate(measures["bias_before"], measures["bias"])
        per_seed.append(measures)
    out = dict(per_seed[0])
    out["seeds"] = per_seed
    return out


def pool_changes(outs: list) -> list:
    """Per seed, every checked week of every season together (spec D64): mean ± se of the change in
    correlation and squared error, and how many weeks that is."""
    pooled = []
    for i in range(len(outs[0]["seeds"])):
        corr = [d for out in outs for d in out["seeds"][i]["corr_diffs"]]
        mse = [d for out in outs for d in out["seeds"][i]["mse_diffs"]]
        pooled.append({"corr_change": (mean(corr), _se(corr)), "mse_change": (mean(mse), _se(mse)),
                       "weeks": len(corr)})
    return pooled


def format_comparison(changes: dict, out: dict) -> str:
    lines = [f"Settings changed: {changes or 'none'}"]
    for seed_out in out["seeds"]:
        c, cs = seed_out["corr_change"]
        m, ms = seed_out["mae_change"]
        q, qs = seed_out["mse_change"]
        slopes = " ".join(f"{k} {v:.2f}" for k, v in seed_out["slope"].items())
        assists = " ".join(f"{k} {v:.2f}" for k, v in seed_out["assists"].items())
        pair = lambda d: " ".join(f"{k} {v[0]:.3f}/{v[1]:.3f}" for k, v in d.items())
        played = " ".join(f"{k} {v:.2f}" for k, v in seed_out["played_slope"].items())
        lines.append(
            f"  corr {seed_out['corr']:.4f} MAE {seed_out['mae']:.4f} | check weeks: corr {c:+.4f} ± {cs:.4f}, "
            f"MAE {m:+.4f} ± {ms:.4f}, MSE {q:+.4f} ± {qs:.4f} | slopes {slopes} | team xG slope {seed_out['team_slope']:.2f} "
            f"| assists predicted/actual {assists}"
        )
        lines.append(
            f"    D35, predicted/actual per game: clean sheets {pair(seed_out['cs'])} | defcon "
            f"{pair(seed_out['defcon'])} | conceded+saves {pair(seed_out['saves'])} | team P(0 goals) "
            f"{seed_out['p_zero'][0]:.3f}/{seed_out['p_zero'][1]:.3f} | team goals "
            f"{seed_out['goals'][0]:.3f}/{seed_out['goals'][1]:.3f} | slopes among played {played} "
            f"| log xG on rating parts " + " ".join(f"{k} {v:.2f}" for k, v in seed_out["team_parts"].items())
        )
        bias = " ".join(
            f"{k} {seed_out['bias_before'][k][0]:+.3f}→{v[0]:+.3f} (se {seed_out['bias_before'][k][1]:.3f})"
            for k, v in seed_out["bias"].items()
        )
        verdict = lambda ok: "pass" if ok else "FAIL"
        lines.append(
            f"    D34 gates: correlation {verdict(seed_out['corr_ok'])}, bias {verdict(seed_out['bias_ok'])} "
            f"| bias predicted − actual, all weeks: {bias}"
        )
    return "\n".join(lines)


# ---- the field (spec A3, D23) ------------------------------------------------------


@dataclass
class FieldCheck:
    gw: int
    managers: int
    coverage: float  # share of actual results inside the predicted 10-90% range (target about 0.8)
    bias: float  # mean of actual - predicted (manager minus field)
    bias_se: float
    width: float  # mean 10-90% range
    autosub_gap: float  # mean of FPL points minus points as picked (auto-subs, not modelled)


def field_check(raw: dict, gws: list, settings: Settings, field_picks: dict) -> list:
    """D23 (with Joshua's 2 Dec choices): for each week w, predict each sampled manager's points
    minus the field's, the field being the sample's week w-1 picks (as the planner sees it), and
    score it against the real week-w field. Everything is scored as picked; the auto-sub gap is
    reported beside it. Ratings and rates come only from data before w (D19)."""
    from .field import as_picked, coverage_rows, effective_ownership, multipliers

    out = []
    for gw in gws:
        ctx = build_context(raw, as_of_gw=gw)
        proj = project(ctx, [gw], settings, use_flags=False)
        actual = {}
        for pid, rows in raw["histories"].items():
            for h in rows:
                if h["round"] == gw:
                    actual[pid] = actual.get(pid, 0.0) + h["total_points"]
        present = [p for p in field_picks[gw] if p]
        mults = [multipliers(p) for p in present]
        rows = coverage_rows(mults, effective_ownership(field_picks[gw - 1]), proj.samples, actual)
        # Score against the real week-w field instead of the w-1 proxy.
        shift = as_picked(effective_ownership(field_picks[gw - 1]), actual) - as_picked(
            effective_ownership(field_picks[gw]), actual
        )
        rows = [(a + shift, m, lo, hi) for a, m, lo, hi in rows]
        inside = [lo <= a <= hi for a, _, lo, hi in rows]
        errors = [a - m for a, m, _, _ in rows]
        gaps = [p["entry_history"]["points"] - as_picked(m, actual) for p, m in zip(present, mults)]
        out.append(FieldCheck(
            gw=gw, managers=len(rows), coverage=mean(inside), bias=mean(errors),
            bias_se=stdev(errors) / len(errors) ** 0.5, width=mean(hi - lo for _, _, lo, hi in rows),
            autosub_gap=mean(gaps),
        ))
    return out


def format_field_check(checks: list) -> str:
    lines = [
        "| Week | Managers | Inside 10–90% | Bias, actual − predicted (± se) | Mean 10–90% width | Auto-sub gap |",
        "|---|---|---|---|---|---|",
    ]
    for c in checks:
        lines.append(
            f"| GW{c.gw} | {c.managers} | {c.coverage:.1%} | {c.bias:+.2f} ± {c.bias_se:.2f} "
            f"| {c.width:.1f} | {c.autosub_gap:+.2f} |"
        )
    n = sum(c.managers for c in checks)
    cover = sum(c.coverage * c.managers for c in checks) / n
    lines.append(f"| All | {n} | {cover:.1%} | {mean(c.bias for c in checks):+.2f} (mean of weeks) | | |")
    return "\n".join(lines)


# ---- report -------------------------------------------------------------------------


def _fmt(x: float, digits: int = 2) -> str:
    return "–" if x != x else f"{x:.{digits}f}"


def _compare_table(groups: list) -> list:
    """groups: (label, rows). One line per group: n, then corr / MAE for each method."""
    head = "| Group | Player-games | " + " | ".join(
        f"{METHOD_NAMES[m]} corr | {METHOD_NAMES[m]} MAE" for m in METHODS
    ) + " | Model bias (actual − predicted) |"
    lines = [head, "|" + "---|" * (3 + 2 * len(METHODS))]
    for label, rows in groups:
        ms = {m: metrics(rows, m) for m in METHODS}
        cells = " | ".join(f"{_fmt(ms[m].corr)} | {_fmt(ms[m].mae)}" for m in METHODS)
        lines.append(f"| {label} | {ms['model'].n} | {cells} | {_fmt(ms['model'].bias)} |")
    return lines


def _calibration(rows: list) -> list:
    lines = ["| Predicted band | Player-games | Mean predicted | Mean actual |", "|---|---|---|---|"]
    for lo, hi in zip(CALIBRATION_EDGES, CALIBRATION_EDGES[1:]):
        band = [r for r in rows if lo <= r.model < hi]
        if not band:
            continue
        label = f"{lo}+" if hi == 99 else f"{lo}–{hi}"
        lines.append(
            f"| {label} | {len(band)} | {mean(r.model for r in band):.2f} | {mean(r.actual for r in band):.2f} |"
        )
    return lines


def _sources_table(groups: list) -> list:
    """Spec D25: mean predicted and actual points per player-game, by source."""
    labels = [f"{label} predicted | {label} actual | {label} gap" for label, _ in groups]
    head = "| Source | " + " | ".join(labels) + " |"
    lines = [head, "|" + "---|" * (1 + 3 * len(groups))]
    for key in (*ALL_SOURCES, "total"):
        cells = []
        for _, rows in groups:
            if key == "total":
                pred, act = mean(r.model for r in rows), mean(r.actual for r in rows)
            else:
                pred = mean(r.pred_sources.get(key, 0.0) for r in rows)
                act = mean(r.act_sources.get(key, 0.0) for r in rows)
            cells.append(f"{pred:.2f} | {act:.2f} | {act - pred:+.2f}")
        name = "**Total**" if key == "total" else SOURCE_NAMES[key]
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    counts = [cell for _, rows in groups for cell in (str(len(rows)), "", "")]
    lines.append("| Player-games | " + " | ".join(counts) + " |")
    return lines


def slope(rows: list) -> float:
    """Slope of actual on predicted points: 1 is calibrated, below 1 means over-spread."""
    if len(rows) < 3:
        return float("nan")
    return float(np.polyfit([r.model for r in rows], [r.actual for r in rows], 1)[0])


def _slope_table(rows: list) -> list:
    lines = [
        "| Position | Player-games | Slope (actual on predicted) | Mean predicted | Mean actual |",
        "|---|---|---|---|---|",
    ]
    for pos, name in POSITIONS.items():
        group = [r for r in rows if r.position == pos]
        if group:
            lines.append(
                f"| {name} | {len(group)} | {_fmt(slope(group))} "
                f"| {mean(r.model for r in group):.2f} | {mean(r.actual for r in group):.2f} |"
            )
    return lines


def _team_section(team_rows: list) -> list:
    sl = team_slopes(team_rows)
    lines = [
        "## Team goals calibration (spec D30)",
        "",
        f"Each side of each fixture, {len(team_rows)} in all, with ratings fitted only on matches before "
        "the week. Slope of actual on predicted goals: 1 is calibrated; below 1 means the ratings "
        "are too spread out.",
        "",
        "| Measure | Slope |",
        "|---|---|",
        f"| Team xG on predicted goals | {sl['xg']:.2f} |",
        f"| Team goals on predicted goals | {sl['goals']:.2f} |",
        f"| log xG on the attack rating | {sl['attack']:.2f} |",
        f"| log xG on the opponent's defence rating | {sl['defence']:.2f} |",
        f"| log xG on home advantage | {sl['home']:.2f} |",
        "",
        "| Predicted goals | Sides | Mean predicted | Mean xG | Mean goals |",
        "|---|---|---|---|---|",
    ]
    for lo, hi in ((0, 1.0), (1.0, 1.4), (1.4, 1.8), (1.8, 99)):
        band = [r for r in team_rows if lo <= r.predicted < hi]
        if band:
            label = f"{lo:.1f}+" if hi == 99 else f"{lo:.1f}–{hi:.1f}"
            lines.append(
                f"| {label} | {len(band)} | {mean(r.predicted for r in band):.2f} "
                f"| {mean(r.xg for r in band):.2f} | {mean(r.goals for r in band):.2f} |"
            )
    return lines


def settings_table(settings: Settings) -> list:
    """Every projection setting and its value, read from the dataclass so adoptions can't be missed.
    `simulated_bench` is a planner choice (spec D52) and doesn't touch projections."""
    names = [f.name for f in dataclasses.fields(settings) if f.name != "simulated_bench"]
    return ["| Setting | Value |", "|---|---|", *[f"| `{n}` | {getattr(settings, n)} |" for n in names]]


def render(rows: list, settings: Settings, stamp: str, data_day: str, verdicts: list = None,
           team_rows: list = None) -> str:
    gws = sorted({r.gw for r in rows})
    p = pool(rows)
    out = [
        "# Backtest results",
        "",
        f"Generated by `python -m fpl backtest` on {stamp} from the API cache of {data_day}. "
        f"Gameweeks GW{gws[0]}–{gws[-1]}. Spec D11, D16–D19.",
        "",
        "## How to read this",
        "",
        "- Each week is predicted only from data before it (spec D19). Injury flags from the time "
        "aren't in the API, so the model and both baselines treat everyone as available.",
        f"- **Pool** (headline): players with a fixture that week who played in any of the "
        f"{POOL_LOOKBACK} gameweeks before it. **Played** view: pool players who got minutes.",
        "- Baselines: mean points over the player's last 5 fixtures, and over all fixtures so "
        "far, both counting games where they didn't play.",
        "- corr = correlation with actual points (higher is better). MAE = mean absolute error "
        "in points (lower is better).",
        "",
        "## By week (pool)",
        "",
        *_compare_table([(f"GW{gw}", [r for r in p if r.gw == gw]) for gw in gws]),
        "",
        "## All weeks together",
        "",
        *_compare_table([
            ("Pool", p),
            ("Played", [r for r in p if r.played]),
            ("Everyone with a fixture", rows),
        ]),
        "",
        "## Calibration (pool)",
        "",
        *_calibration(p),
        "",
        "## By position (pool)",
        "",
        *_compare_table([(name, [r for r in p if r.position == pos]) for pos, name in POSITIONS.items()]),
        "",
        "## By price at the time (pool)",
        "",
        *_compare_table([(label, [r for r in p if lo <= r.price < hi]) for lo, hi, label in PRICE_BANDS]),
        "",
        "## Calibration slope by position (pool)",
        "",
        "Slope of actual on predicted points. 1 is calibrated; below 1 means the predictions are "
        "too spread out (the top ones too high, the bottom ones too low). Spec D26.",
        "",
        *_slope_table(p),
        "",
        "## Points by source (pool)",
        "",
        f"Mean points per player-game. Attacker group (spec D20): each week, the {GROUP_SIZE} "
        f"midfielders and forwards with the highest xG + xA per 90 and {GROUP_MIN_MINUTES}+ "
        "minutes before it. Gap = actual − predicted. Bonus predicted = the total minus the "
        "other sources.",
        "",
        *_sources_table([
            ("Group", [r for r in p if r.in_group]),
            ("Other MID/FWD", [r for r in p if not r.in_group and r.position in (3, 4)]),
            ("Everyone", p),
        ]),
        "",
        *(_team_section(team_rows) + [""] if team_rows else []),
        "## Settings used",
        "",
        *settings_table(settings),
    ]
    if verdicts:
        out += ["", *_tuning_section(verdicts)]
    return "\n".join(out) + "\n"


def _tuning_section(verdicts: list) -> list:
    checks = list(verdicts[0].picks)
    lines = [
        "## Tuning (spec D17, D18)",
        "",
        f"One setting at a time. For each check week (GW{checks[0]}–{checks[-1]}), the value with the "
        "best mean correlation on the earlier weeks is scored against the default. A change is kept "
        "only if its mean correlation gain beats one standard error and mean error gets no worse by "
        "more than one standard error.",
        "",
        "| Setting | Default | Value picked per check week | Corr gain (mean ± se) | MAE change (mean ± se) | Best on all weeks | Keep? |",
        "|---|---|---|---|---|---|---|",
    ]
    for v in verdicts:
        picks = ", ".join(f"GW{c}: {value:g}" for c, value in v.picks.items())
        lines.append(
            f"| `{v.name}` | {v.default:g} | {picks} | {v.mean_gain:+.4f} ± {v.se_gain:.4f} "
            f"| {v.mean_mae_change:+.4f} ± {v.se_mae:.4f} | {v.best_overall:g} | {'yes' if v.keep else 'no'} |"
        )
    return lines
