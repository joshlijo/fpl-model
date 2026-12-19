"""Plan-level replay (spec A7, D51; baseline and chips chosen by Joshua, Q12).

Replays the planner week by week from `first_gw`: a £100m squad picked at that week's prices,
then each week the best transfers (free transfers and hits as FPL counts them, no chips) from
the model's projections, or from last-5 points per game (the form manager). Scored as picked:
the XI and captain, no auto-subs and no vice-captain, the same for both managers. A sanity
check with its standard error, not a gate.
"""
from dataclasses import dataclass, field
from statistics import mean, stdev

from .backtest import week_crowd
from .budget import selling_price, total_budget
from .data import build_context
from .optimise import FT_AFTER_WILDCARD, HIT_COST, MAX_FREE_TRANSFERS, solve
from .planner import build_problem, simulated_bench_extra
from .projection import Settings, project
from .state import TeamState

FORM_GAMES = 5
START_BUDGET = 100.0


@dataclass
class FormProjection:
    """Quacks like `Projection` for `build_problem`: expected points = per-game form x games."""
    gws: list
    per_game: dict
    games: dict  # (pid, gw) -> fixtures that week

    def mean(self, pid: int, gw: int) -> float:
        return self.per_game.get(pid, 0.0) * self.games.get((pid, gw), 0)


def form_projection(ctx, gws: list) -> FormProjection:
    per_game, games = {}, {}
    for pid, player in ctx.players.items():
        points = [h["total_points"] for h in player.history]
        per_game[pid] = mean(points[-FORM_GAMES:]) if points else 0.0
        for gw in gws:
            games[pid, gw] = sum(1 for f in ctx.fixtures_in(gw) if player.team in (f.home, f.away))
    return FormProjection(list(gws), per_game, games)


def weekly_points(raw: dict, week: int, starters: list, captain: int) -> float:
    """Points of the XI plus the captain once more; a player with no history row scores 0."""
    def points(pid):
        return float(sum(h["total_points"] for h in raw["histories"].get(pid, []) if h["round"] == week))

    return sum(points(p) for p in starters) + points(captain)


def next_free_transfers(held: int, moves: int, hits: int) -> int:
    """Free transfers next week: unused ones roll over, plus one, up to the cap."""
    return min(max(held - (moves - hits), 0) + 1, MAX_FREE_TRANSFERS)


@dataclass
class ReplayResult:
    manager: str
    points: list = field(default_factory=list)  # gross points per week, as picked
    hits: list = field(default_factory=list)
    gws: list = field(default_factory=list)
    squads: list = field(default_factory=list)  # the 15 after each week's transfers
    banks: list = field(default_factory=list)
    optimal: bool = True  # False if any weekly solve stopped at its time limit

    @property
    def net(self) -> float:
        return sum(self.points) - HIT_COST * sum(self.hits)

    def weekly_net(self) -> list:
        return [p - HIT_COST * h for p, h in zip(self.points, self.hits)]


def _projection(raw, ctx, gws, manager, settings):
    if manager == "form":
        return form_projection(ctx, gws)
    crowd = week_crowd(raw, gws[0]) if settings.crowd_weight else None
    return project(ctx, gws, settings, use_flags=False, crowd=crowd, odds=raw.get("odds"))


def with_deadline_prices(ctx, raw: dict, week: int) -> None:
    """Set each player's price to his week-`week` history value: the price at that deadline, known
    when the plan is made. `build_context` gives the week before's, which would let the replay buy
    risers at yesterday's price (the model manager reads the crowd, so it would gain most)."""
    for pid, player in ctx.players.items():
        row = next((h for h in raw["histories"].get(pid, []) if h["round"] == week and "value" in h), None)
        if row is not None:
            player.price = row["value"] / 10


def replay(
    raw: dict, first_gw: int, last_gw: int, manager: str, settings: Settings,
    horizon: int = 8, planner: dict = None, simulated_bench: bool = False,
) -> ReplayResult:
    """`planner`: Problem field overrides, e.g. {"week_decay": 0.8} (D53)."""
    planner = planner or {}
    result = ReplayResult(manager)

    def solve_week(ctx, proj, state, **kw):
        plan = solve(build_problem(ctx, proj, state, **planner, **kw))
        if simulated_bench and manager == "model":  # spec D52: second pass
            extra = simulated_bench_extra(ctx, proj, plan)
            plan = solve(build_problem(ctx, proj, state, **{**planner, **extra}, **kw))
        return plan

    paid, squad, bank, held = {}, [], 0.0, FT_AFTER_WILDCARD
    for w in range(first_gw, last_gw + 1):
        ctx = build_context(raw, as_of_gw=w)
        proj = _projection(raw, ctx, list(range(w, w + horizon)), manager, settings)
        with_deadline_prices(ctx, raw, w)  # after projecting: the projection sees the same prices as the backtest
        price = lambda pid: ctx.players[pid].price
        if not squad:  # the first week is a free squad choice for START_BUDGET
            state = TeamState(w, [], {}, 0.0, START_BUDGET, held, {})
            plan = solve_week(ctx, proj, state)
            hits = 0
            paid = {pid: price(pid) for pid in plan.squads[w]}
            bank = round(START_BUDGET - sum(paid.values()), 1)
        else:
            selling = {pid: selling_price(paid[pid], price(pid)) for pid in squad}
            state = TeamState(w, list(squad), selling, bank, total_budget(selling, bank), held, {})
            plan = solve_week(ctx, proj, state, start_squad=tuple(squad))
            outs, ins = plan.transfers[w]
            hits = plan.hits[w]
            bank = round(bank + sum(selling[p] for p in outs) - sum(price(p) for p in ins), 1)
            paid.update({p: price(p) for p in ins})
            held = next_free_transfers(held, len(ins), hits)
        result.optimal = result.optimal and plan.optimal
        squad = list(plan.squads[w])
        result.gws.append(w)
        result.hits.append(hits)
        result.squads.append(squad)
        result.banks.append(bank)
        result.points.append(weekly_points(raw, w, plan.starters[w], plan.captain[w]))
    return result


def compare_replays(a: ReplayResult, b: ReplayResult) -> tuple:
    """Mean and standard error of the weekly net-points difference a - b."""
    diffs = [x - y for x, y in zip(a.weekly_net(), b.weekly_net())]
    return mean(diffs), (stdev(diffs) / len(diffs) ** 0.5 if len(diffs) > 1 else float("inf"))
