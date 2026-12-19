"""Write the plan as a Markdown report (spec D14, revised by A5: D29)."""
from .data import Context
from .optimise import CHIP_NAMES, WEEK_DECAY, Plan
from .planner import LOWER_RISK, Scenarios
from .prices import price_watch
from .projection import Projection
from .risk import _scorers, compare, field_risk
from .state import TeamState, _unused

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


def _moves(ctx: Context, plan: Plan, gw: int) -> str:
    moves = plan.transfers.get(gw)
    if moves is None:
        return "wildcard"
    if gw in plan.free_hit_gws:
        return "Free Hit (squad returns next week)"
    pairs = []
    for position in POSITION_NAMES:
        outs = [p for p in moves[0] if ctx.players[p].position == position]
        ins = [p for p in moves[1] if ctx.players[p].position == position]
        pairs += [f"{_name(ctx, a)} → {_name(ctx, b)}" for a, b in zip(outs, ins)]
    return "; ".join(pairs) or "roll"


def _chip_weeks(plan: Plan) -> str:
    weeks = [f"{CHIP_NAMES['bboost']} GW{w}" for w in plan.bench_boost_gws]
    weeks += [f"{CHIP_NAMES['freehit']} GW{w}" for w in plan.free_hit_gws]
    return ", ".join(weeks) or "none"


def squad_table(ctx: Context, proj: Projection, plan: Plan, state: TeamState) -> list:
    gw = proj.gws[0]
    lines = [
        f"| Pos | Player | Price | GW{gw} | GW{gw} range (10th–90th) | FPL's ep_next | GW{gw}–{proj.gws[-1]} total "
        f"| Role GW{gw} |",
        "|---|---|---|---|---|---|---|---|",
    ]
    squad = sorted(plan.scoring_squads[gw], key=lambda p: (ctx.players[p].position, -proj.mean(p, gw)))
    boosted = gw in plan.bench_boost_gws
    for pid in squad:
        p = ctx.players[pid]
        s = proj.summaries.get((pid, gw))
        role = "captain" if pid == plan.captain[gw] else "starts" if pid in plan.starters[gw] else (
            "bench (counts: Bench Boost)" if boosted else "bench"
        )
        price = state.selling.get(pid, p.price)
        total = sum(proj.mean(pid, w) for w in proj.gws)
        rng = f"{s.p10:.0f}–{s.p90:.0f}" if s else "–"
        no_data = not p.history  # spec A8 D68 (S2-5): a 0.0 here means "never played", not "expected nothing"
        now, whole = ("no data", "no data") if no_data else (f"{proj.mean(pid, gw):.1f}", f"{total:.1f}")
        lines.append(
            f"| {POSITION_NAMES[p.position]} | {_name(ctx, pid)} v {_opponents(ctx, p.team, gw)} "
            f"| £{price:.1f}m | {now} | {'–' if no_data else rng} | {p.raw.get('ep_next') or '–'} | {whole} "
            f"| {role} |"
        )
    return lines


def weekly_table(ctx: Context, proj: Projection, plan: Plan) -> list:
    lines = [
        "| GW | Transfers | Free transfers | Hits | Captain | Chip | Expected pts |",
        "|---|---|---|---|---|---|---|",
    ]
    for gw in proj.gws:
        ft = plan.free_transfers.get(gw)
        lines.append(
            f"| {gw} | {_moves(ctx, plan, gw)} | {'–' if ft is None else ft} | {plan.hits.get(gw, 0)} "
            f"| {_name(ctx, plan.captain[gw])} | {plan.chip(gw)} | {plan.expected[gw]:.1f} |"
        )
    return lines


ROTATION_RETEST_GW = 19  # spec D41: rotation after short gaps is retested from here


def score_note(gw: int) -> str:
    """The note under the plan table; reads WEEK_DECAY so it can't drift from the planner (spec A8 D76)."""
    deferred = f"deferred to GW{ROTATION_RETEST_GW}" if gw < ROTATION_RETEST_GW else "still deferred"
    return (
        f"The planner score is expected points with later weeks discounted (×{WEEK_DECAY} a week), minus hits "
        "and a small cost per transfer. Compare rows with it; it isn't a points forecast. "
        f"'vs best' compares GW{gw} on the same simulated matches. Scores within about 0.5 are a tie: "
        "the solver stops within 0.1% of the best possible. FPL's ep_next is shown for comparison "
        "only; it isn't used (it has no history to test). This week's start chances use the net "
        "transfers so far for players without injury news (spec D42). Rotation after short gaps "
        f"(festive fixtures, European weeks) isn't modelled yet (spec D41, {deferred})."
    )


def captain_table(ctx: Context, proj: Projection, plan: Plan, eo: dict = None) -> list:
    gw = proj.gws[0]
    field_col = " Field effective ownership |" if eo is not None else ""
    lines = [f"| Player | Expected pts | Chance of 10+ | Ownership |{field_col}",
             "|---|---|---|---|" + ("---|" if eo is not None else "")]
    for pid in sorted(plan.starters[gw], key=lambda p: -proj.mean(p, gw))[:CAPTAIN_ROWS]:
        s = proj.summaries.get((pid, gw))  # spec A8 D76 (S4-5): a player with no summary shows dashes
        field_cell = f" {eo.get(pid, 0.0):.0%} |" if eo is not None else ""
        mean_cell, ten_cell = (f"{s.mean:.1f}", f"{s.p_double_digits:.0%}") if s else ("–", "–")
        lines.append(
            f"| {_name(ctx, pid)} | {mean_cell} | {ten_cell} | {ctx.players[pid].ownership:.1f}% |" + field_cell
        )
    return lines


def alternatives_table(ctx: Context, proj: Projection, sc: Scenarios, eo: dict = None) -> list:
    gw = proj.gws[0]
    field_head = f" GW{gw} v field (mean ± sd) | Chance to beat field |" if eo is not None else ""
    lines = [
        f"| Plan | Planner score GW{gw}–{proj.gws[-1]} | vs best | GW{gw} expected | GW{gw} vs best (mean ± sd) "
        f"|{field_head} This week | Chips |",
        "|---|---|---|---|---|" + ("---|---|" if eo is not None else "") + "---|---|",
    ]
    for label, plan in [("Best plan", sc.best), *sc.alternatives.items()]:
        c = compare(proj, plan, sc.best)
        field_cells = ""
        if eo is not None:
            r = field_risk(ctx, proj, _scorers(plan, gw), plan.captain[gw], eo)
            field_cells = f" {r.mean_vs_field:+.1f} ± {r.sd_vs_field:.1f} | {r.p_beat_field:.0%} |"
        lines.append(
            f"| {label} | {plan.objective:.1f} | {plan.objective - sc.best.objective:+.1f} | {plan.expected[gw]:.1f} "
            f"| {c.mean_gain:+.1f} ± {c.sd_gain:.1f} |{field_cells} {_moves(ctx, plan, gw)} | {_chip_weeks(plan)} |"
        )
    return lines


def draft_table(ctx: Context, proj: Projection, sc: Scenarios, draft: list, eo: dict = None) -> list:
    gw = proj.gws[0]
    rows = [("Best squad", sc.best)]
    if sc.template is not None:  # spec A8 D76 (S3-6): no row when that squad could not be built
        rows.append(("Template core (all >50% owned)", sc.template))
    rows += [("Your draft as is", sc.draft)]
    rows += [(f"Draft with {k} changes", plan) for k, plan in sc.fewest_changes.items()]
    lines = [
        f"| Scenario | Planner score GW{gw}–{proj.gws[-1]} | GW{gw} vs your draft (mean ± sd) | Chance to beat draft "
        f"| Spread vs field | Chips | Changes from draft |",
        "|---|---|---|---|---|---|---|",
    ]
    for label, plan in rows:
        c = compare(proj, plan, sc.draft)
        r = field_risk(ctx, proj, _scorers(plan, gw), plan.captain[gw], eo)
        changes = []
        for position in POSITION_NAMES:
            outs = [p for p in draft if p not in plan.squads[gw] and ctx.players[p].position == position]
            ins = [p for p in plan.squads[gw] if p not in draft and ctx.players[p].position == position]
            changes += [f"{_name(ctx, a)} → {_name(ctx, b)}" for a, b in zip(outs, ins)]
        lines.append(
            f"| {label} | {plan.objective:.1f} | {c.mean_gain:+.1f} ± {c.sd_gain:.1f} | {c.p_better:.0%} "
            f"| {r.sd_vs_field:.1f} | {_chip_weeks(plan)} | {'; '.join(changes) or 'no changes'} |"
        )
    return lines


def price_lines(ctx: Context, plan: Plan, state: TeamState, gw: int) -> list:
    relevant = set(plan.squads[gw]) | set(state.squad)
    moves = list(price_watch([ctx.players[p] for p in relevant]))
    if not moves:
        return ["No projected price changes tonight for these players."]
    lines = ["| Player | Direction | FPL progress now | Projected by tonight's update |", "|---|---|---|---|"]
    for m in moves:
        lines.append(
            f"| {_name(ctx, m.player.id)} | {m.direction} | {m.percent_now:.0f}% | {m.projected_tonight:.0f}% |"
        )
    return lines


def _chips_left(state: TeamState) -> str:
    parts = []
    for name, windows in state.chips.items():
        for weeks in windows:
            parts.append(f"{CHIP_NAMES[name]} (planned within GW{min(weeks)}–{max(weeks)})")
    parts += [f"{CHIP_NAMES[name]} (kept: its window ends after this plan)" for name in state.chips_kept]
    return ", ".join(parts) or "none"


def free_hit_lines(sc: Scenarios) -> list:
    if len(sc.free_hit_scores) <= 1:
        return []
    best = max(v for v in sc.free_hit_scores.values() if v == v)
    lines = ["| Free Hit week | Planner score | vs best |", "|---|---|---|"]
    for week, score in sc.free_hit_scores.items():
        label = "none" if week is None else f"GW{week}"
        if score != score:  # NaN: no feasible plan with the Free Hit that week
            lines.append(f"| {label} | not possible | – |")
        else:
            lines.append(f"| {label} | {score:.1f} | {score - best:+.1f} |")
    return ["## Free Hit timing", "", "Each option solved in full (transfers and Bench Boost free).", "",
            *lines, ""]


def bench_boost_lines(sc: Scenarios) -> list:
    if len(sc.bench_boost_scores) <= 1:
        return []
    best = max(score for score, _ in sc.bench_boost_scores.values())
    lines = ["| Bench Boost week | Planner score | vs best | Bench adds (expected pts) |", "|---|---|---|---|"]
    for week, (score, uplift) in sc.bench_boost_scores.items():
        label = "none" if week is None else f"GW{week}"
        adds = "–" if uplift is None else f"{uplift:.1f}"
        lines.append(f"| {label} | {score:.1f} | {score - best:+.1f} | {adds} |")
    return ["## Bench Boost timing", "",
            "Each option solved in full (transfers and Free Hit free). The planner counts each later "
            f"week at {WEEK_DECAY} times the week before, which favours early weeks; the last column is "
            "not discounted. Weeks within about 2 points of the best are close calls, not clear wins.", "",
            *lines, ""]


def triple_captain_lines(ctx: Context, proj: Projection, plan: Plan, state: TeamState) -> list:
    """Spec D54 (Joshua, 15 Dec 2026): what a Triple Captain would add in each week of an unused
    window inside the plan. A table for the call, not planned by the optimiser."""
    windows = [w for w in ctx.bootstrap.get("chips", []) if w["name"] == "3xc"]
    weeks = sorted({
        gw for w in _unused(windows, state.chips_used)
        for gw in proj.gws if w["start_event"] <= gw <= w["stop_event"]
    })
    if not weeks:
        return []
    lines = ["| Week | Captain | Triple Captain adds (expected pts) |", "|---|---|---|"]
    for gw in weeks:
        lines.append(f"| GW{gw} | {_name(ctx, plan.captain[gw])} | {proj.mean(plan.captain[gw], gw):.1f} |")
    return ["## Triple Captain timing", "",
            "What the chip adds is the captain's expected points a second time. The weeks look alike "
            "because the plan sees only eight; a double gameweek later may be worth more, and the "
            "planner doesn't weigh saving the chip.", "", *lines, ""]


def render(ctx: Context, proj: Projection, sc: Scenarios, state: TeamState, generated: str,
           draft: list = None, eo: dict = None, risk: float = 0.0, field_size: int = 0) -> str:
    gw = proj.gws[0]
    best = sc.best
    wildcard = draft is not None
    head = [
        f"# FPL plan — GW{gw}–{proj.gws[-1]}",
        "",
        f"Generated {generated}. Budget £{state.budget:.1f}m (selling prices + £{state.bank:.1f}m bank). "
        f"Free transfers: {'wildcard this week' if wildcard else state.free_transfers}. "
        f"Chips left: {_chips_left(state)}.",
        "",
        f"## This week (GW{gw})",
        "",
        f"- Transfers: {_moves(ctx, best, gw)}"
        + (f" (hits: {best.hits.get(gw, 0)})" if not wildcard else ""),
        f"- Chip: {best.chip(gw) or 'none'}",
        f"- Captain: {_name(ctx, best.captain[gw])}",
        f"- Expected points: {best.expected[gw]:.1f}",
        "",
    ]
    if wildcard:
        compare_part = ["## Scenarios", "", *draft_table(ctx, proj, sc, draft, eo), ""]
    else:
        compare_part = ["## Alternatives", "", *alternatives_table(ctx, proj, sc, eo), ""]
    if eo is not None:
        compare_part += [
            f"The field is {field_size:,} managers near your overall rank, with their picks from last "
            "week (this week's are private until the deadline; spec D21–D23). Last week's picks "
            "under-state the field by about 1.2 points a week (GW9–12 check: 85% of results inside the "
            "predicted 10–90% range), the same for every plan, so compare plans rather than reading the "
            "mean on its own. That check used other managers' teams; yours is chosen by this model, so "
            "its mean may run a little high (not measured). Players' points are treated as independent: teammates' shared goals and "
            "clean sheets aren't, so the spread is a little narrow for stacked teams. "
            f"The lower-risk plan uses risk {LOWER_RISK} (spec D24)"
            + (f"; this report's plans use risk {risk}." if risk else "; the others use 0 (expected points only)."),
            "",
        ]
    note = score_note(gw)
    timing = ", ".join(f"{k} {v:.0f} s" for k, v in sc.solve_seconds.items())
    plans = [("best", sc.best), *sc.alternatives.items(), ("draft", sc.draft), ("template", sc.template),
             *[(f"{k} changes", p) for k, p in sc.fewest_changes.items()]]
    stopped = [label for label, p in plans if p is not None and not p.optimal]
    warning = (
        [f"**Warning:** the solver hit its time limit for: {', '.join(stopped)}. Those plans may not be "
         "the best possible; don't trust small differences between them.", ""]
        if stopped else []
    )
    parts = [
        *head,
        *warning,
        *compare_part,
        note,
        "",
        f"## Squad for GW{gw}",
        "",
        *squad_table(ctx, proj, best, state),
        "",
        "## Week by week",
        "",
        *weekly_table(ctx, proj, best),
        "",
        f"## Captain options GW{gw}",
        "",
        *captain_table(ctx, proj, best, eo),
        "",
        *free_hit_lines(sc),
        *bench_boost_lines(sc),
        *triple_captain_lines(ctx, proj, best, state),
        "## Price changes tonight",
        "",
        *price_lines(ctx, best, state, gw),
        "",
        f"Solve times: {timing}.",
        "",
    ]
    return "\n".join(parts)
