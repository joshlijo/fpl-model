"""Build the optimiser inputs from a projection and Joshua's team, and run the scenarios.

Normal week (spec D28, D29): start from the current squad with the free transfers, bank and
chips from the API (fpl.state), and compare the best plan with rolling this week and with each
chip played this week. Wildcard week (`--wildcard`, as in GW12): the first week is a free squad
choice, compared with Joshua's draft.
"""
import time
from dataclasses import dataclass, field

from .data import Context
from .optimise import BENCH_WEIGHT, Plan, Problem, bench_boost_timing, solve_best_free_hit
from .projection import Projection
from .state import TeamState

POOL_SIZE = {1: 14, 2: 45, 3: 55, 4: 28}  # best players per position kept for the optimiser
CHANGE_COUNTS = (2, 3, 4, 5)  # wildcard mode: "fewest changes" variants to report
TEMPLATE_OWNERSHIP = 50.0  # wildcard mode: players above this ownership form the "template"
LOWER_RISK = 0.02  # spec D24: risk for the report's lower-risk plan (Claude's call, 2 Dec 2026)


@dataclass
class Scenarios:
    best: Plan
    alternatives: dict = field(default_factory=dict)  # label -> Plan (normal week)
    draft: Plan = None  # wildcard mode
    template: Plan = None  # wildcard mode: best plan owning every player above TEMPLATE_OWNERSHIP
    fewest_changes: dict = field(default_factory=dict)  # wildcard mode: changes -> Plan
    solve_seconds: dict = field(default_factory=dict)  # label -> seconds
    free_hit_scores: dict = field(default_factory=dict)  # Free Hit week (None = none) -> score
    bench_boost_scores: dict = field(default_factory=dict)  # Bench Boost week (None = none) -> (score, bench adds)


def build_problem(ctx: Context, proj: Projection, state: TeamState, include=(), **extra) -> Problem:
    horizon_total = {pid: sum(proj.mean(pid, gw) for gw in proj.gws) for pid in ctx.players}
    chosen = set(state.squad) | set(include) | set(extra.get("force", ()))
    for position, size in POOL_SIZE.items():
        ranked = sorted(
            (p for p in ctx.players.values() if p.position == position),
            key=lambda p: -horizon_total[p.id] / max(p.price, 4.0) ** 0.5,
        )
        best_raw = sorted(ranked, key=lambda p: -horizon_total[p.id])
        chosen |= {p.id for p in ranked[: size // 2]} | {p.id for p in best_raw[:size]}
    players = [ctx.players[pid] for pid in sorted(chosen)]
    ev = {(p.id, gw): proj.mean(p.id, gw) for p in players for gw in proj.gws}
    cost = {p.id: state.selling.get(p.id, p.price) for p in players}
    extra.setdefault("chip_windows", state.chips)
    extra.setdefault("free_transfers", state.free_transfers)
    return Problem(players=players, ev=ev, cost=cost, gws=proj.gws, budget=state.budget, **extra)


def buy_back_shortfalls(plan: Plan, state: TeamState, prices: dict) -> dict:
    """Players the plan sells and buys back, with how much dearer he is now than his selling price
    (spec A8 D74, S3-7). The solver gives each player one cost, so a re-bought player is priced at
    his selling price instead of today's; this lists the understatement. Only positive gaps."""
    held = set(state.squad)
    gone, out = set(), {}
    for gw in sorted(plan.squads):
        squad = set(plan.squads[gw])
        for pid in held - squad:
            gone.add(pid)
        for pid in gone & squad:
            gap = round(prices[pid] - state.selling.get(pid, prices[pid]), 1)
            if gap > 0:
                out[pid] = gap
        gone -= squad
        held = squad
    return out


def _timed(scenarios: Scenarios, label: str, problem: Problem) -> Plan:
    start = time.time()
    plan, scores = solve_best_free_hit(problem)
    scenarios.solve_seconds[label] = time.time() - start
    if label == "best":
        scenarios.free_hit_scores = scores
    return plan


def risk_inputs(proj: Projection, eo: dict, risk: float) -> dict:
    """Optimiser inputs for the D24 risk setting: field ownership and first-week variances."""
    if not eo or not risk:  # spec A8 D72 (S3-10): an empty field (no picks fetched) is no field
        return {}
    gw = proj.gws[0]
    variance = {pid: s.sd**2 for (pid, w), s in proj.summaries.items() if w == gw}
    return {"risk": risk, "field_eo": eo, "variance": variance}


def simulated_bench_extra(ctx: Context, proj: Projection, plan: Plan) -> dict:
    """Problem fields for spec D52 from the first week's simulated points: the bench's worth is
    what auto-subs add divided by the bench's expected points (never below the old flat 5%), and
    the vice-captain is worth the chance the captain scores 0. Later weeks are assumed to match."""
    from .diagnose import bench_vice_value

    gw = proj.gws[0]
    starters = plan.starters[gw]
    bench = [p for p in plan.scoring_squads[gw] if p not in starters]
    out = bench_vice_value(
        proj.samples, starters, bench, plan.captain[gw], {p: q.position for p, q in ctx.players.items()}
    )
    bench_points = sum(float(proj.samples[p].mean()) for p in bench if p in proj.samples)
    ratio = out["autosub"] / bench_points if bench_points else BENCH_WEIGHT
    return {"bench_weight": min(max(ratio, BENCH_WEIGHT), 1.0), "vice_zero_chance": out["captain_zero"]}


def run_normal(
    ctx: Context, proj: Projection, state: TeamState, eo: dict = None, risk: float = 0.0,
    simulated_bench: bool = False,
) -> Scenarios:
    """Best plan from the current squad, plus rolling this week and each chip played now, and
    with a field sample (spec D24) a lower-risk plan. `risk` applies to the best plan and the
    other alternatives (default 0: expected points only)."""
    gw = proj.gws[0]
    squad = tuple(state.squad)
    extra = risk_inputs(proj, eo, risk)
    sc = Scenarios(best=None)
    sc.best = _timed(sc, "best", build_problem(ctx, proj, state, start_squad=squad, **extra))
    bench_extra = {}
    if simulated_bench:  # spec D52: a second pass with the bench and vice worth what the simulation says
        bench_extra = simulated_bench_extra(ctx, proj, sc.best)
        extra = {**extra, **bench_extra}
        sc.best = _timed(sc, "best", build_problem(ctx, proj, state, start_squad=squad, **extra))
    sc.alternatives["Roll this week"] = _timed(
        sc, "roll",
        build_problem(ctx, proj, state, start_squad=squad, no_moves=(gw,), no_chips=(gw,), **extra),
    )
    for name, label in (("bboost", "Bench Boost this week"), ("freehit", "Free Hit this week")):
        if any(gw in weeks for weeks in state.chips.get(name, [])):
            sc.alternatives[label] = _timed(
                sc, name,
                build_problem(ctx, proj, state, start_squad=squad, force_chips={gw: name}, **extra),
            )
    start = time.time()
    sc.bench_boost_scores = bench_boost_timing(build_problem(ctx, proj, state, start_squad=squad, **extra))
    sc.solve_seconds["bench boost timing"] = time.time() - start
    if eo and risk < LOWER_RISK:  # spec A8 D72 (S3-2, S3-10): same bench and vice values as the best plan
        sc.alternatives["Lower-risk plan"] = _timed(
            sc, "lower risk",
            build_problem(ctx, proj, state, start_squad=squad, **risk_inputs(proj, eo, LOWER_RISK), **bench_extra),
        )
    return sc


def run_wildcard(ctx: Context, proj: Projection, state: TeamState, draft: list) -> Scenarios:
    """The first week is a wildcard: best squad, the draft as is, template, fewest changes."""
    sc = Scenarios(best=None)
    sc.best = _timed(sc, "best", build_problem(ctx, proj, state, include=draft))
    sc.draft = _timed(
        sc, "draft", build_problem(ctx, proj, state, include=draft, keep=tuple(draft), keep_min=15)
    )
    template_ids = tuple(p.id for p in ctx.players.values() if p.ownership > TEMPLATE_OWNERSHIP)
    try:
        sc.template = _timed(
            sc, "template", build_problem(ctx, proj, state, include=draft, force=template_ids)
        )
    except RuntimeError:  # spec A8 D76 (S3-6): the popular players may not fit one squad; skip the row
        sc.template = None
    for changes in CHANGE_COUNTS:
        problem = build_problem(
            ctx, proj, state, include=draft, keep=tuple(draft), keep_min=15 - changes
        )
        sc.fewest_changes[changes] = _timed(sc, f"{changes} changes", problem)
    return sc
