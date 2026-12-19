"""Multi-week squad, XI, captain, transfer and chip planner (spec D10, revised by A5: D28).

The first week either starts from the current squad (free transfers and hits apply) or, with
no `start_squad`, is a wildcard (free squad choice). Bench Boost and Free Hit are chosen inside
the plan, only in their windows and never in the same week. A Free Hit week has its own
one-week squad; the real squad doesn't change that week and its moves use no free transfers.
"""
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field, replace

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix

SQUAD = {1: 2, 2: 5, 3: 5, 4: 3}
FORMATION = {1: (1, 1), 2: (3, 5), 3: (2, 5), 4: (1, 3)}
XI = 11
CLUB_LIMIT = 3
HIT_COST = 4
MAX_FREE_TRANSFERS = 5
FT_AFTER_WILDCARD = 1
BENCH_WEIGHT = 0.05  # bench cover is worth a little even without Bench Boost
TRANSFER_FRICTION = 0.5  # a transfer must beat the noise in the projections
WEEK_DECAY = 0.9
TIME_LIMIT_SECONDS = 240
CHIP_NAMES = {"bboost": "Bench Boost", "freehit": "Free Hit"}
# A Free Hit squad is picked from a per-week pool: the best players by expected points and by
# points per £, plus the cheapest, so a squad within budget always exists. Enough for any
# realistic one-week team, and it keeps the solve inside the time limit (spec D28).
FREE_HIT_POOL = {1: 4, 2: 10, 3: 10, 4: 6}


def _free_hit_pool(P, pos, problem, w) -> set:
    pool = set()
    for position, size in FREE_HIT_POOL.items():
        group = [q for q in P if pos[q] == position]
        ev = lambda q: problem.ev.get((q, w), 0.0)
        pool |= set(sorted(group, key=lambda q: -ev(q))[:size])
        pool |= set(sorted(group, key=lambda q: -ev(q) / max(problem.cost[q], 4.0))[:size])
        pool |= set(sorted(group, key=lambda q: problem.cost[q])[: SQUAD[position] + 2])
    return pool


@dataclass
class Problem:
    players: list  # Player objects in the pool
    ev: dict  # (pid, gw) -> expected points
    cost: dict  # pid -> price used for budgeting
    gws: list
    budget: float
    bench_boost: bool = True  # wildcard mode only: allow Bench Boost after the first week
    keep: tuple = ()  # player ids from the current draft
    keep_min: int = 0
    force: tuple = ()
    ban: tuple = ()
    start_squad: tuple = ()  # the current 15; empty means the first week is a wildcard
    free_transfers: int = FT_AFTER_WILDCARD  # first week's (or, after a wildcard, the next week's)
    chip_windows: dict = None  # name -> [set of gameweeks per unused chip]; None = old behaviour
    force_chips: dict = field(default_factory=dict)  # gw -> chip name that must be played
    no_moves: tuple = ()  # gameweeks with no transfers (e.g. "roll this week")
    no_chips: tuple = ()  # gameweeks where no chip may be played
    # Spec D24 (Joshua, 2 Dec 2026): first-week risk against the field. The objective loses
    # risk x sum over players of (multiplier - field ownership)^2 x variance, the variance of
    # (your points - the field's) if players' points were independent. 0 = expected points only;
    # above 0 shields, below 0 chases.
    risk: float = 0.0
    field_eo: dict = None  # pid -> effective ownership in the field sample (spec D22)
    variance: dict = None  # pid -> variance of the first week's points
    # Spec D53 (A7): the planner's constants as settings, so the replay can vary them.
    week_decay: float = WEEK_DECAY
    transfer_friction: float = TRANSFER_FRICTION
    bench_weight: float = BENCH_WEIGHT
    # Spec D52: chance the captain doesn't play; the vice-captain then gets the armband. 0 = no vice value.
    vice_zero_chance: float = 0.0


@dataclass
class Plan:
    objective: float
    optimal: bool = True  # False if the solver stopped at its time limit
    squads: dict = field(default_factory=dict)  # gw -> [pid], the real squad
    scoring_squads: dict = field(default_factory=dict)  # gw -> [pid], the Free Hit squad that week
    starters: dict = field(default_factory=dict)
    captain: dict = field(default_factory=dict)
    bench_boost_gws: list = field(default_factory=list)
    free_hit_gws: list = field(default_factory=list)
    transfers: dict = field(default_factory=dict)  # gw -> (out ids, in ids)
    hits: dict = field(default_factory=dict)
    free_transfers: dict = field(default_factory=dict)  # gw -> free transfers available
    expected: dict = field(default_factory=dict)  # gw -> expected XI points incl. captain/chip
    vice: dict = field(default_factory=dict)  # gw -> vice-captain (only when vice_zero_chance > 0)
    risk_penalty: float = 0.0  # spec D24: the risk term the solver subtracted (objective excludes it)

    @property
    def score(self) -> float:
        """What the solver maximised: expected points less the risk penalty (spec A8 D72, review S3-1).
        `objective` has the penalty added back so reports show points; choosing between plans must not."""
        return self.objective - self.risk_penalty

    @property
    def bench_boost_gw(self):
        return self.bench_boost_gws[0] if self.bench_boost_gws else None

    @property
    def free_hit_gw(self):
        return self.free_hit_gws[0] if self.free_hit_gws else None

    def chip(self, gw: int) -> str:
        if gw in self.bench_boost_gws:
            return CHIP_NAMES["bboost"]
        return CHIP_NAMES["freehit"] if gw in self.free_hit_gws else ""


class Vars:
    def __init__(self):
        self.size = 0
        self.integer = []
        self.lower = []
        self.upper = []

    def add(self, lower=0.0, upper=1.0, integer=True) -> int:
        self.size += 1
        self.integer.append(1 if integer else 0)
        self.lower.append(lower)
        self.upper.append(upper)
        return self.size - 1


def _windows(problem: Problem, wildcard: bool) -> dict:
    G = problem.gws
    if problem.chip_windows is None:  # stage 1 behaviour: Bench Boost any week after the first
        windows = {"bboost": [set(G)] if problem.bench_boost else [], "freehit": []}
    else:
        windows = {name: [set(w) for w in problem.chip_windows.get(name, [])] for name in CHIP_NAMES}
    if wildcard:  # no other chip in the wildcard week
        windows = {name: [w - {G[0]} for w in ws] for name, ws in windows.items()}
    return windows


def solve(problem: Problem) -> Plan:
    v = Vars()
    P = [p.id for p in problem.players]
    pos = {p.id: p.position for p in problem.players}
    club = {p.id: p.team for p in problem.players}
    G = problem.gws
    wildcard = not problem.start_squad
    start = set(problem.start_squad)
    windows = _windows(problem, wildcard)
    allowed = {name: set().union(*ws) for name, ws in windows.items()}
    moving = G[1:] if wildcard else G  # weeks with transfer accounting
    fh_pool = {w: _free_hit_pool(P, pos, problem, w) for w in allowed["freehit"]}
    x, y, z, s, c, b, tin, tout, vv = ({} for _ in range(9))
    for w in G:
        for p in P:
            x[p, w], s[p, w], c[p, w], b[p, w] = v.add(), v.add(), v.add(), v.add()
            if problem.vice_zero_chance:
                vv[p, w] = v.add()
            if w in allowed["freehit"]:
                z[p, w] = v.add()
                if p in fh_pool[w]:
                    y[p, w] = v.add()
            else:
                z[p, w] = x[p, w]
            if w in moving:
                tin[p, w], tout[p, w] = v.add(), v.add()

    def chip_var(name, w):
        forced = problem.force_chips.get(w) == name
        possible = w in allowed[name] and w not in problem.no_chips
        return v.add(lower=1.0 if forced else 0.0, upper=1.0 if possible else 0.0)

    bb = {w: chip_var("bboost", w) for w in G}
    fh = {w: chip_var("freehit", w) for w in G}
    ft = {w: v.add(1, MAX_FREE_TRANSFERS) for w in moving}
    hits = {w: v.add(0, 15) for w in moving}

    rows, lo, hi = [], [], []

    def constrain(coeffs: dict, low: float, high: float):
        rows.append(coeffs)
        lo.append(low)
        hi.append(high)

    def squad_rules(var, w):
        members = [p for p in P if (p, w) in var]
        for position, count in SQUAD.items():
            constrain({var[p, w]: 1 for p in members if pos[p] == position}, count, count)
        for team in {club[p] for p in members}:
            constrain({var[p, w]: 1 for p in members if club[p] == team}, 0, CLUB_LIMIT)
        constrain({var[p, w]: problem.cost[p] for p in members}, 0, problem.budget)

    for w in G:
        squad_rules(x, w)
        if w in allowed["freehit"]:
            squad_rules(y, w)
            for p in P:  # z = y in a Free Hit week (0 outside the Free Hit pool), else x
                constrain({z[p, w]: 1, x[p, w]: -1, fh[w]: -1}, -np.inf, 0)
                constrain({z[p, w]: 1, x[p, w]: -1, fh[w]: 1}, 0, np.inf)
                if (p, w) in y:
                    constrain({z[p, w]: 1, y[p, w]: -1, fh[w]: 1}, -np.inf, 1)
                    constrain({z[p, w]: 1, y[p, w]: -1, fh[w]: -1}, -1, np.inf)
                else:
                    constrain({z[p, w]: 1, fh[w]: 1}, -np.inf, 1)
        for position in SQUAD:
            low, high = FORMATION[position]
            constrain({s[p, w]: 1 for p in P if pos[p] == position}, low, high)
        constrain({s[p, w]: 1 for p in P}, XI, XI)
        constrain({c[p, w]: 1 for p in P}, 1, 1)
        if problem.vice_zero_chance:  # spec D52: one vice-captain, a starter and not the captain
            constrain({vv[p, w]: 1 for p in P}, 1, 1)
        for p in P:
            constrain({s[p, w]: 1, z[p, w]: -1}, -1, 0)
            constrain({c[p, w]: 1, s[p, w]: -1}, -1, 0)
            if problem.vice_zero_chance:
                constrain({vv[p, w]: 1, s[p, w]: -1}, -1, 0)
                constrain({vv[p, w]: 1, c[p, w]: 1}, 0, 1)
            constrain({b[p, w]: 1, z[p, w]: -1, s[p, w]: 1}, -1, 0)
            constrain({b[p, w]: 1, bb[w]: -1}, -1, 0)
            # Spec A8 D72 (S3-3): in a Bench Boost week every benched player scores, so b is 1. Without
            # this lower bound a large risk term could set b to 0 and drop his points and variance.
            constrain({b[p, w]: 1, bb[w]: -1, z[p, w]: -1, s[p, w]: 1}, -1, np.inf)
        constrain({bb[w]: 1, fh[w]: 1}, 0, 1)
    for name, chip in (("bboost", bb), ("freehit", fh)):
        for weeks in windows[name]:
            constrain({chip[w]: 1 for w in G if w in weeks}, 0, 1)

    for i, w in enumerate(G):
        if w not in moving:
            continue
        prev = G[i - 1] if i > 0 else None
        for p in P:
            if prev is None:  # first week: moves from the current squad
                constrain({x[p, w]: 1, tin[p, w]: -1, tout[p, w]: 1}, int(p in start), int(p in start))
            else:
                constrain({x[p, w]: 1, x[p, prev]: -1, tin[p, w]: -1, tout[p, w]: 1}, 0, 0)
            constrain({tin[p, w]: 1, tout[p, w]: 1}, 0, 1)
        moves = {tin[p, w]: 1 for p in P}
        constrain({**moves, hits[w]: -1, ft[w]: -1}, -np.inf, 0)
        # Spec D56 (F41): hits are exactly max(0, moves - free transfers), so a plan can't pay 4
        # points to buy a free transfer for next week. `over` = 1 when moves exceed the free ones.
        over = v.add()  # must stay integer: a fraction would let `hits` exceed moves - free transfers
        constrain({hits[w]: 1, over: -SQUAD_SIZE}, -np.inf, 0)
        constrain({hits[w]: 1, **{k: -1 for k in moves}, ft[w]: 1, over: SQUAD_SIZE}, -np.inf, SQUAD_SIZE)
        constrain({**moves, ft[w]: -1, over: -SQUAD_SIZE}, -np.inf, 0)
        if w in problem.no_moves:
            constrain(moves, 0, 0)
        if w in allowed["freehit"]:  # the real squad stands still in a Free Hit week
            constrain({**moves, fh[w]: SQUAD_SIZE}, -np.inf, SQUAD_SIZE)
        if w == moving[0]:
            constrain({ft[w]: 1}, problem.free_transfers, problem.free_transfers)
        if i + 1 < len(G):
            nxt = G[i + 1]
            # next week: unused free transfers roll over plus one new; a Free Hit keeps them
            coeffs = {ft[nxt]: 1, ft[w]: -1, **moves, hits[w]: -1, fh[w]: 1}
            constrain(coeffs, -np.inf, 1)
    if problem.keep:
        constrain({x[p, G[0]]: 1 for p in problem.keep if p in pos}, problem.keep_min, SQUAD_SIZE)
    for p in problem.force:
        constrain({x[p, G[0]]: 1}, 1, 1)
    for p in problem.ban:
        if p in pos:
            constrain({x[p, w]: 1 for w in G}, 0, 0)

    objective = np.zeros(v.size)
    for i, w in enumerate(G):
        decay = problem.week_decay**i
        for p in P:
            ev = problem.ev.get((p, w), 0.0) * decay
            objective[s[p, w]] -= ev * (1 - problem.bench_weight)
            objective[z[p, w]] -= ev * problem.bench_weight
            objective[c[p, w]] -= ev
            objective[b[p, w]] -= ev * (1 - problem.bench_weight)
            if problem.vice_zero_chance:
                objective[vv[p, w]] -= ev * problem.vice_zero_chance
        if i == 0 and problem.risk and problem.field_eo is not None:
            # multiplier m = s + c + b (they can't overlap), so m^2 = s + 3c + b and
            # (m - e)^2 = (1 - 2e)s + (3 - 2e)c + (1 - 2e)b + e^2 (the constant is left out).
            for p in P:
                e = problem.field_eo.get(p, 0.0)
                var = problem.variance.get(p, 0.0) * problem.risk
                objective[s[p, w]] += var * (1 - 2 * e)
                objective[c[p, w]] += var * (3 - 2 * e)
                objective[b[p, w]] += var * (1 - 2 * e)
        if w in hits:
            objective[hits[w]] += HIT_COST * decay
            for p in P:
                objective[tin[p, w]] += problem.transfer_friction * decay

    r_idx, c_idx, values = [], [], []
    for r, coeffs in enumerate(rows):
        for col, value in coeffs.items():
            r_idx.append(r)
            c_idx.append(col)
            values.append(value)
    matrix = coo_matrix((values, (r_idx, c_idx)), shape=(len(rows), v.size)).tocsr()
    result = milp(
        objective,
        constraints=LinearConstraint(matrix, lo, hi),
        integrality=np.array(v.integer),
        bounds=Bounds(np.array(v.lower), np.array(v.upper)),
        options={"time_limit": TIME_LIMIT_SECONDS, "mip_rel_gap": 0.001},
    )
    if result.x is None:
        raise RuntimeError(f"no plan found: {result.message}")
    return _read_plan(result, problem, x, z, s, c, bb, fh, tin, tout, hits, ft, vv)


SQUAD_SIZE = sum(SQUAD.values())


def free_hit_options(problem: Problem) -> list:
    """Free Hit weeks to try: None (no Free Hit) and each allowed week (spec D28)."""
    windows = _windows(problem, wildcard=not problem.start_squad)["freehit"]
    weeks = sorted(set().union(*windows)) if windows else []
    forced = [w for w, name in problem.force_chips.items() if name == "freehit"]
    if forced:
        return forced[:1]
    return [None] + [w for w in weeks if w not in problem.no_chips and w not in problem.force_chips]


def _with_free_hit(problem: Problem, week) -> Problem:
    # Spec A8 D72 (S3-8): with `chip_windows=None` Bench Boost is allowed in any week; start from that
    # rather than from an empty dict, which silently switched Bench Boost off.
    windows = (dict(problem.chip_windows) if problem.chip_windows is not None
               else _windows(problem, wildcard=not problem.start_squad))
    windows["freehit"] = [{week}] if week is not None else []
    force = dict(problem.force_chips)
    if week is not None:
        force[week] = "freehit"
    return replace(problem, chip_windows=windows, force_chips=force)


def solve_best_free_hit(problem: Problem, workers: int = None) -> tuple:
    """Solving with the Free Hit week left open is intractable (gap 40% after 240 s, 30 Nov);
    with it fixed a solve is exact in about 20 s. So try each option and keep the best.
    Returns (best plan, {week or None: planner score})."""
    options = free_hit_options(problem)
    variants = [_with_free_hit(problem, w) for w in options]
    if workers == 1 or len(variants) == 1:
        plans = [_solve_or_none(v) for v in variants]
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            plans = list(pool.map(_solve_or_none, variants))
    found = [(w, p) for w, p in zip(options, plans) if p is not None]
    if not found:
        raise RuntimeError("no plan found for any Free Hit option")
    scores = {w: (p.score if p is not None else float("nan")) for w, p in zip(options, plans)}
    best = max(found, key=lambda wp: wp[1].score)[1]  # spec A8 D72 (S3-1): risk-adjusted, as solved
    best.optimal = all(p.optimal for _, p in found)
    return best, scores


def bench_uplift(plan: Plan, problem: Problem):
    """What Bench Boost adds in its week: the expected points of all 15 minus the best legal XI
    (captain left out of both). None if the plan plays no Bench Boost."""
    if not plan.bench_boost_gws:
        return None
    gw = plan.bench_boost_gws[0]
    position = {p.id: p.position for p in problem.players}
    values = {
        pos: sorted((problem.ev.get((pid, gw), 0.0) for pid in plan.squads[gw] if position[pid] == pos),
                    reverse=True)
        for pos in SQUAD
    }
    best = 0.0
    for defenders in range(FORMATION[2][0], FORMATION[2][1] + 1):
        for midfielders in range(FORMATION[3][0], FORMATION[3][1] + 1):
            forwards = XI - 1 - defenders - midfielders
            if not FORMATION[4][0] <= forwards <= FORMATION[4][1]:
                continue
            if len(values[2]) < defenders or len(values[3]) < midfielders or len(values[4]) < forwards:
                continue
            best = max(best, values[1][0] + sum(values[2][:defenders]) + sum(values[3][:midfielders])
                       + sum(values[4][:forwards]))
    return sum(sum(v) for v in values.values()) - best


def bench_boost_options(problem: Problem) -> list:
    """Bench Boost weeks to try: None (no Bench Boost) and each allowed week."""
    windows = _windows(problem, wildcard=not problem.start_squad)["bboost"]
    weeks = sorted(set().union(*windows)) if windows else []
    return [None] + [w for w in weeks if w in problem.gws and w not in problem.no_chips]


def bench_boost_timing(problem: Problem, workers: int = None) -> dict:
    """Bench Boost week (None = none) -> (planner score, what the bench adds that week). Each
    option is solved in full, with transfers and the Free Hit left open (the same idea as the
    Free Hit timing)."""
    windows = _windows(problem, wildcard=not problem.start_squad)
    options = bench_boost_options(problem)
    if len(options) == 1:
        return {}
    timing = {}
    for week in options:
        if week is None:
            variant = replace(problem, chip_windows={**windows, "bboost": []})
        else:
            variant = replace(problem, chip_windows=windows,
                              force_chips={**problem.force_chips, week: "bboost"})
        plan, _ = solve_best_free_hit(variant, workers)
        timing[week] = (plan.score, bench_uplift(plan, variant))
    return timing


def _solve_or_none(problem: Problem):
    """A forced Free Hit week can be infeasible (e.g. no squad fits); skip it, don't fail."""
    try:
        return solve(problem)
    except RuntimeError:
        if any(name == "freehit" for name in problem.force_chips.values()):
            return None
        raise


def _read_plan(result, problem, x, z, s, c, bb, fh, tin, tout, hits, ft, vv=None) -> Plan:
    on = lambda idx: result.x[idx] > 0.5
    P = [p.id for p in problem.players]
    plan = Plan(objective=-result.fun, optimal=result.status == 0)
    for w in problem.gws:
        plan.squads[w] = [p for p in P if on(x[p, w])]
        plan.scoring_squads[w] = [p for p in P if on(z[p, w])]
        plan.starters[w] = [p for p in P if on(s[p, w])]
        plan.captain[w] = next(p for p in P if on(c[p, w]))
        if vv:
            plan.vice[w] = next(p for p in P if on(vv[p, w]))
        if on(bb[w]):
            plan.bench_boost_gws.append(w)
        if on(fh[w]):
            plan.free_hit_gws.append(w)
        scorers = plan.scoring_squads[w] if on(bb[w]) else plan.starters[w]
        plan.expected[w] = sum(problem.ev.get((p, w), 0.0) for p in scorers) + problem.ev.get(
            (plan.captain[w], w), 0.0
        )
        if w in hits:
            plan.transfers[w] = ([p for p in P if on(tout[p, w])], [p for p in P if on(tin[p, w])])
            plan.hits[w] = int(round(result.x[hits[w]]))
            plan.free_transfers[w] = int(round(result.x[ft[w]]))
    if problem.risk and problem.field_eo is not None:
        w = problem.gws[0]
        bench_boost = w in plan.bench_boost_gws
        mult = lambda p: (p in plan.starters[w]) + (p == plan.captain[w]) + (
            bench_boost and p in plan.scoring_squads[w] and p not in plan.starters[w]
        )
        plan.risk_penalty = problem.risk * sum(
            problem.variance.get(p, 0.0) * ((mult(p) - problem.field_eo.get(p, 0.0)) ** 2
                                            - problem.field_eo.get(p, 0.0) ** 2)
            for p in P
        )
        plan.objective += plan.risk_penalty  # report expected points; the penalty is kept apart
    return plan
