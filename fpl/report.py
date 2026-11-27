"""Write the plan as a Markdown report (spec D14)."""
from .data import Context
from .optimise import Plan
from .planner import Scenarios, Team
from .prices import price_watch
from .projection import Projection
from .risk import compare, field_risk

POSITION_NAMES = {1: "GKP", 2: "DEF", 3: "MID", 4: "FWD"}
CAPTAIN_ROWS = 6


def _name(ctx: Context, pid: int) -> str:
    p = ctx.players[pid]
    return f"{p.name} ({ctx.teams[p.team]})"


def _opponents(ctx: Context, team: int, gw: int) -> str:
    out = []
    for f in ctx.fixtures_in(gw):
        if f.home == team:
            out.append(ctx.teams[f.away] + " (H)")
        elif f.away == team:
            out.append(ctx.teams[f.home] + " (A)")
    return ", ".join(out) or "no game"


def squad_table(ctx: Context, proj: Projection, plan: Plan, team: Team) -> list:
    gw = proj.gws[0]
    lines = [
        f"| Pos | Player | Price | GW{gw} | GW{gw} range (10th–90th) | GW{gw}–{proj.gws[-1]} total | Role GW{gw} |",
        "|---|---|---|---|---|---|---|",
    ]
    squad = sorted(plan.squads[gw], key=lambda p: (ctx.players[p].position, -proj.mean(p, gw)))
    for pid in squad:
        p = ctx.players[pid]
        s = proj.summaries.get((pid, gw))
        role = "captain" if pid == plan.captain[gw] else "starts" if pid in plan.starters[gw] else "bench"
        price = team.selling.get(pid, p.price)
        total = sum(proj.mean(pid, w) for w in proj.gws)
        rng = f"{s.p10:.0f}–{s.p90:.0f}" if s else "–"
        lines.append(
            f"| {POSITION_NAMES[p.position]} | {_name(ctx, pid)} v {_opponents(ctx, p.team, gw)} | £{price:.1f}m "
            f"| {proj.mean(pid, gw):.1f} | {rng} | {total:.1f} | {role} |"
        )
    return lines


def changes_vs(ctx: Context, plan: Plan, draft: list, gw: int) -> str:
    """Draft players out and plan players in, paired within each position."""
    pairs = []
    for position in POSITION_NAMES:
        by_price = lambda pid: -ctx.players[pid].price
        out = sorted((p for p in draft if p not in plan.squads[gw] and ctx.players[p].position == position), key=by_price)
        into = sorted((p for p in plan.squads[gw] if p not in draft and ctx.players[p].position == position), key=by_price)
        pairs += [f"{_name(ctx, a)} → {_name(ctx, b)}" for a, b in zip(out, into)]
    return "; ".join(pairs) or "no changes"


def weekly_table(ctx: Context, proj: Projection, plan: Plan) -> list:
    lines = ["| GW | Transfers | Hits | Captain | Chip | Expected pts |", "|---|---|---|---|---|---|"]
    for gw in proj.gws:
        moves = plan.transfers.get(gw)
        text = "wildcard (this week)" if moves is None else (
            "; ".join(f"{_name(ctx, a)} → {_name(ctx, b)}" for a, b in zip(*moves)) or "roll"
        )
        chip = "Bench Boost" if gw == plan.bench_boost_gw else ""
        lines.append(
            f"| {gw} | {text} | {plan.hits.get(gw, 0)} | {_name(ctx, plan.captain[gw])} | {chip} | {plan.expected[gw]:.1f} |"
        )
    return lines


def captain_table(ctx: Context, proj: Projection, plan: Plan) -> list:
    gw = proj.gws[0]
    lines = [
        "| Player | Expected pts | Chance of 10+ | Ownership |",
        "|---|---|---|---|",
    ]
    ranked = sorted(plan.starters[gw], key=lambda p: -proj.mean(p, gw))[:CAPTAIN_ROWS]
    for pid in ranked:
        s = proj.summaries[pid, gw]
        lines.append(
            f"| {_name(ctx, pid)} | {s.mean:.1f} | {s.p_double_digits:.0%} | {ctx.players[pid].ownership:.1f}% |"
        )
    return lines


def scenario_table(ctx: Context, proj: Projection, sc: Scenarios, team: Team) -> list:
    gw = proj.gws[0]
    rows = [("Best squad", sc.best), ("Template core (all >50% owned)", sc.template)]
    rows += [("Your draft (GW12 as is, later weeks planned)", sc.draft)]
    rows += [(f"Draft with {k} changes", plan) for k, plan in sc.fewest_changes.items()]
    lines = [
        f"| Scenario | Planner score GW{gw}–{proj.gws[-1]} | GW{gw} vs your draft (mean ± sd) | GW{gw} chance to beat draft | GW{gw} spread vs field | Changes from draft |",
        "|---|---|---|---|---|---|",
    ]
    for label, plan in rows:
        c = compare(proj, plan, sc.draft)
        r = field_risk(ctx, proj, plan.starters[gw], plan.captain[gw])
        lines.append(
            f"| {label} | {plan.objective:.1f} | {c.mean_gain:+.1f} ± {c.sd_gain:.1f} | {c.p_better:.0%} "
            f"| {r.sd_vs_field:.1f} | {changes_vs(ctx, plan, team.draft, gw)} |"
        )
    return lines


def price_lines(ctx: Context, plan: Plan, team: Team, gw: int) -> list:
    relevant = set(plan.squads[gw]) | set(team.draft)
    moves = [m for m in price_watch([ctx.players[p] for p in relevant])]
    if not moves:
        return ["No projected price changes tonight for these players."]
    lines = ["| Player | Direction | FPL progress now | Projected by tonight's update |", "|---|---|---|---|"]
    for m in moves:
        lines.append(
            f"| {_name(ctx, m.player.id)} | {m.direction} | {m.percent_now:.0f}% | {m.projected_tonight:.0f}% |"
        )
    return lines


def render(ctx: Context, proj: Projection, sc: Scenarios, team: Team, generated: str) -> str:
    gw = proj.gws[0]
    best = sc.best
    fh = max(sc.free_hit.items(), key=lambda kv: kv[1]) if sc.free_hit else None
    parts = [
        f"# FPL plan — GW{gw}–{proj.gws[-1]}",
        "",
        f"Generated {generated}. Budget £{team.budget:.1f}m (selling prices + £{team.bank:.1f}m bank).",
        "",
        "## Scenarios",
        "",
        *scenario_table(ctx, proj, sc, team),
        "",
        "The planner score is expected points with later weeks discounted (×0.9 a week) and costs for hits and transfers. Use it to compare rows, not as a points forecast. 'vs your draft' compares GW12 XIs on the same simulated matches. 'Spread vs field' is how far your GW12 score can swing against an estimated average manager: lower means closer to the crowd (safer for rank). The field estimate is rough (captaincy isn't public).",
        "",
        f"## Best squad for GW{gw}",
        "",
        *squad_table(ctx, proj, best, team),
        "",
        "## Week by week",
        "",
        *weekly_table(ctx, proj, best),
        "",
        f"Free Hit: best week is GW{fh[0]}, worth about {fh[1]:.1f} pts over the planned XI." if fh else "",
        "",
        f"## Captain options GW{gw}",
        "",
        *captain_table(ctx, proj, best),
        "",
        "## Price changes tonight",
        "",
        *price_lines(ctx, best, team, gw),
        "",
    ]
    return "\n".join(parts)
