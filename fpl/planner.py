"""Build the optimiser inputs from a projection and Joshua's team, and run the scenarios."""
from dataclasses import dataclass, field

from .budget import squad_selling_prices, total_budget
from .data import Context
from .optimise import Plan, Problem, solve
from .projection import Projection

POOL_SIZE = {1: 14, 2: 45, 3: 55, 4: 28}  # best players per position kept for the optimiser
CHANGE_COUNTS = (2, 3, 4, 5)  # "fewest changes" variants to report
TEMPLATE_OWNERSHIP = 50.0  # players above this ownership form the "template" scenario


@dataclass
class Team:
    current: list  # last gameweek's 15 (selling prices come from these)
    draft: list  # the wildcard draft being compared
    selling: dict
    bank: float
    budget: float


@dataclass
class Scenarios:
    best: Plan
    draft: Plan
    template: Plan = None  # best plan that owns every player above TEMPLATE_OWNERSHIP
    fewest_changes: dict = field(default_factory=dict)  # changes -> Plan
    free_hit: dict = field(default_factory=dict)  # gw -> expected gain over the plan's XI


def load_team(ctx: Context, raw: dict, draft: list) -> Team:
    current = [p["element"] for p in raw["picks_current"]["picks"]]
    selling = squad_selling_prices(ctx, current, raw["transfers"])
    bank = raw["entry_history"]["current"][-1]["bank"] / 10
    return Team(current, draft, selling, bank, total_budget(selling, bank))


def build_problem(ctx: Context, proj: Projection, team: Team, **extra) -> Problem:
    horizon_total = {pid: sum(proj.mean(pid, gw) for gw in proj.gws) for pid in ctx.players}
    chosen = set(team.current) | set(team.draft) | set(extra.get("force", ()))
    for position, size in POOL_SIZE.items():
        ranked = sorted(
            (p for p in ctx.players.values() if p.position == position),
            key=lambda p: -horizon_total[p.id] / max(p.price, 4.0) ** 0.5,
        )
        best_raw = sorted(ranked, key=lambda p: -horizon_total[p.id])
        chosen |= {p.id for p in ranked[: size // 2]} | {p.id for p in best_raw[:size]}
    players = [ctx.players[pid] for pid in sorted(chosen)]
    ev = {(p.id, gw): proj.mean(p.id, gw) for p in players for gw in proj.gws}
    cost = {p.id: team.selling.get(p.id, p.price) for p in players}
    return Problem(players=players, ev=ev, cost=cost, gws=proj.gws, budget=team.budget, **extra)


def run_scenarios(ctx: Context, proj: Projection, team: Team) -> Scenarios:
    best = solve(build_problem(ctx, proj, team))
    draft = solve(build_problem(ctx, proj, team, keep=tuple(team.draft), keep_min=15))
    template_ids = tuple(p.id for p in ctx.players.values() if p.ownership > TEMPLATE_OWNERSHIP)
    template = solve(build_problem(ctx, proj, team, force=template_ids))
    scenarios = Scenarios(best=best, draft=draft, template=template)
    for changes in CHANGE_COUNTS:
        problem = build_problem(ctx, proj, team, keep=tuple(team.draft), keep_min=15 - changes)
        scenarios.fewest_changes[changes] = solve(problem)
    scenarios.free_hit = free_hit_gains(ctx, proj, team, best)
    return scenarios


def free_hit_gains(ctx: Context, proj: Projection, team: Team, plan: Plan) -> dict:
    """Free Hit gain per week: best one-week squad minus the plan's XI that week."""
    gains = {}
    for gw in proj.gws[1:]:
        if gw == plan.bench_boost_gw:
            continue
        problem = build_problem(ctx, proj, team, bench_boost=False)
        problem.gws = [gw]
        one_week = solve(problem)
        gains[gw] = one_week.expected[gw] - plan.expected[gw]
    return gains
