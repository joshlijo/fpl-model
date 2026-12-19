"""Multi-week-ahead backtest (spec A7, D50).

The plan sums eight weeks of projections, but the backtest scores one. For each week `w` this
projects weeks w to w+k-1 from data before `w` (flags off, as in D19) and scores the sum.
"""
from statistics import mean

from .backtest import POOL_LOOKBACK, LAST_N, POSITIONS, Row, metrics, pool, slope, week_crowd
from .data import build_context
from .projection import Settings, project


def _finished(full, gw: int) -> bool:
    fixtures = full.fixtures_in(gw)
    return bool(fixtures) and all(f.finished for f in fixtures)


def horizon_rows(raw: dict, week: int, k: int, settings: Settings, full=None) -> list:
    """One Row per player with a history row in weeks week..week+k-1; empty if any of those
    weeks is not finished. `model` is the summed projection; the baselines are per-game means
    times the games the player's team has in those weeks."""
    full = full or build_context(raw)
    gws = list(range(week, week + k))
    if not all(_finished(full, g) for g in gws):
        return []
    ctx = build_context(raw, as_of_gw=week)
    crowd = week_crowd(raw, week) if settings.crowd_weight else None
    proj = project(ctx, gws, settings, use_flags=False, crowd=crowd, odds=raw.get("odds"))
    games = {
        team: sum(1 for g in gws for f in ctx.fixtures_in(g) if team in (f.home, f.away))
        for team in ctx.teams
    }
    rows = []
    for pid, player in ctx.players.items():
        in_horizon = [h for h in raw["histories"].get(pid, []) if h["round"] in gws]
        if not in_horizon:
            continue
        before = player.history
        points = [h["total_points"] for h in before]
        n = games[player.team]
        rows.append(Row(
            pid=pid, gw=week, position=player.position, price=player.price,
            in_pool=any(h["minutes"] > 0 and h["round"] >= week - POOL_LOOKBACK for h in before),
            played=any(h["minutes"] > 0 for h in in_horizon),
            actual=float(sum(h["total_points"] for h in in_horizon)),
            model=sum(proj.mean(pid, g) for g in gws),
            last5=n * (mean(points[-LAST_N:]) if points else 0.0),
            season=n * (mean(points) if points else 0.0),
        ))
    return rows


def run_horizon(raw: dict, gws: list, k: int, settings: Settings) -> list:
    full = build_context(raw)
    return [row for gw in gws for row in horizon_rows(raw, gw, k, settings, full)]


def format_horizon(rows_by_k: dict) -> str:
    lines = [
        "| Weeks ahead | Start weeks | Player-games | Model corr | Last-5 corr | Season corr "
        "| Model bias (actual − predicted) | Slope " + " | Slope ".join(POSITIONS.values()) + " |",
        "|" + "---|" * (7 + len(POSITIONS)),
    ]
    for k, rows in rows_by_k.items():
        p = pool(rows)
        if len(p) < 3:
            lines.append(f"| {k} | 0 | 0 |" + " – |" * (4 + len(POSITIONS)))
            continue
        m = {name: metrics(p, name) for name in ("model", "last5", "season")}
        slopes = " | ".join(f"{slope([r for r in p if r.position == pos]):.2f}" for pos in POSITIONS)
        lines.append(
            f"| {k} | {len({r.gw for r in p})} | {len(p)} | {m['model'].corr:.3f} | {m['last5'].corr:.3f} "
            f"| {m['season'].corr:.3f} | {m['model'].bias:+.2f} | {slopes} |"
        )
    return "\n".join(lines)
