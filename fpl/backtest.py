"""Backtest and tuning (spec D11, revised by A1: D16-D19).

For each finished gameweek from FIRST_GW, rebuild the model from data before it, predict,
and compare with actual points against two baselines. Tuning varies one setting at a time
and keeps a change only if it wins walk-forward checks by more than the week-to-week noise.
"""
from dataclasses import dataclass, replace
from statistics import mean, stdev

import numpy as np

from .data import build_context
from .projection import Settings, project

FIRST_GW = 4
POOL_LOOKBACK = 3  # pool: played in any of the 3 gameweeks before (known in advance)
LAST_N = 5
CHECK_WEEKS = 4  # walk-forward checks on the last 4 weeks
GRID = {
    "rate_half_life": (3.0, 4.5, 6.0, 9.0, 13.0, 20.0),
    "minutes_half_life": (1.0, 1.5, 2.0, 3.0, 4.0),
    "team_half_life": (4.0, 6.0, 8.0, 12.0, 20.0),
    "prior_nineties": (1.0, 2.0, 4.0, 6.0, 9.0),
    "ridge": (0.25, 0.5, 1.0, 2.0, 4.0),
    "xg_blend": (0.4, 0.55, 0.7, 0.85, 1.0),
    "bps_noise": (2.0, 3.0, 4.0, 6.0, 8.0),
}
POSITIONS = {1: "GKP", 2: "DEF", 3: "MID", 4: "FWD"}
PRICE_BANDS = ((0, 5, "under £5m"), (5, 7, "£5–6.9m"), (7, 9, "£7–8.9m"), (9, 99, "£9m+"))
CALIBRATION_EDGES = (0, 1, 2, 3, 4, 5, 6, 99)
METHODS = ("model", "last5", "season")
METHOD_NAMES = {"model": "Model", "last5": "Last-5 pts/game", "season": "Season pts/game"}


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


def week_rows(raw: dict, gw: int, settings: Settings) -> list:
    ctx = build_context(raw, as_of_gw=gw)
    proj = project(ctx, [gw], settings, use_flags=False)
    rows = []
    for pid, player in ctx.players.items():
        this_week = [h for h in raw["histories"].get(pid, []) if h["round"] == gw]
        if not this_week:
            continue
        before = player.history
        games = len(this_week)  # fixtures that week (known from the schedule)
        points = [h["total_points"] for h in before]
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
        ))
    return rows


def run(raw: dict, gws: list, settings: Settings) -> list:
    return [row for gw in gws for row in week_rows(raw, gw, settings)]


@dataclass
class Metrics:
    n: int
    corr: float
    mae: float
    bias: float  # actual minus predicted


def metrics(rows: list, method: str) -> Metrics:
    if len(rows) < 2:
        return Metrics(len(rows), float("nan"), float("nan"), float("nan"))
    pred = np.array([getattr(r, method) for r in rows])
    actual = np.array([r.actual for r in rows])
    corr = float(np.corrcoef(pred, actual)[0, 1]) if pred.std() > 0 else float("nan")
    return Metrics(len(rows), corr, float(np.abs(pred - actual).mean()), float((actual - pred).mean()))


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
    for c in check_weeks:
        def earlier(value):
            return mean(m.corr for gw, m in scores[value].items() if gw < c)

        pick = max(scores, key=earlier)
        picks[c] = pick
        gains.append(scores[pick][c].corr - scores[default][c].corr)
        mae_changes.append(scores[pick][c].mae - scores[default][c].mae)
    best = max(scores, key=lambda v: mean(m.corr for m in scores[v].values()))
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


def render(rows: list, settings: Settings, stamp: str, data_day: str, verdicts: list = None) -> str:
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
        "## Settings used",
        "",
        "| Setting | Value |",
        "|---|---|",
        *[f"| `{name}` | {getattr(settings, name)} |" for name in (*GRID, "sims", "seed")],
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
