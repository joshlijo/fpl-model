"""Multi-week squad, XI, captain, transfer and Bench Boost planner (spec D10)."""
from dataclasses import dataclass, field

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


@dataclass
class Problem:
    players: list  # Player objects in the pool
    ev: dict  # (pid, gw) -> expected points
    cost: dict  # pid -> price used for budgeting
    gws: list
    budget: float
    bench_boost: bool = True
    keep: tuple = ()  # player ids from the current draft
    keep_min: int = 0
    force: tuple = ()
    ban: tuple = ()


@dataclass
class Plan:
    objective: float
    squads: dict = field(default_factory=dict)  # gw -> [pid]
    starters: dict = field(default_factory=dict)
    captain: dict = field(default_factory=dict)
    bench_boost_gw: object = None
    transfers: dict = field(default_factory=dict)  # gw -> (out ids, in ids)
    hits: dict = field(default_factory=dict)
    expected: dict = field(default_factory=dict)  # gw -> expected XI points incl. captain/chip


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


def solve(problem: Problem) -> Plan:
    v = Vars()
    P = [p.id for p in problem.players]
    pos = {p.id: p.position for p in problem.players}
    club = {p.id: p.team for p in problem.players}
    G = problem.gws
    x, s, c, b, tin, tout = ({} for _ in range(6))
    for w in G:
        for p in P:
            x[p, w], s[p, w], c[p, w], b[p, w] = v.add(), v.add(), v.add(), v.add()
            if w != G[0]:
                tin[p, w], tout[p, w] = v.add(), v.add()
    bb = {w: v.add(upper=1.0 if (problem.bench_boost and w != G[0]) else 0.0) for w in G}
    ft = {w: v.add(1, MAX_FREE_TRANSFERS) for w in G[1:]}
    hits = {w: v.add(0, 15) for w in G[1:]}

    rows, lo, hi = [], [], []

    def constrain(coeffs: dict, low: float, high: float):
        rows.append(coeffs)
        lo.append(low)
        hi.append(high)

    for w in G:
        for position, count in SQUAD.items():
            constrain({x[p, w]: 1 for p in P if pos[p] == position}, count, count)
            low, high = FORMATION[position]
            constrain({s[p, w]: 1 for p in P if pos[p] == position}, low, high)
        for team in set(club.values()):
            constrain({x[p, w]: 1 for p in P if club[p] == team}, 0, CLUB_LIMIT)
        constrain({x[p, w]: problem.cost[p] for p in P}, 0, problem.budget)
        constrain({s[p, w]: 1 for p in P}, XI, XI)
        constrain({c[p, w]: 1 for p in P}, 1, 1)
        for p in P:
            constrain({s[p, w]: 1, x[p, w]: -1}, -1, 0)
            constrain({c[p, w]: 1, s[p, w]: -1}, -1, 0)
            constrain({b[p, w]: 1, x[p, w]: -1, s[p, w]: 1}, -1, 0)
            constrain({b[p, w]: 1, bb[w]: -1}, -1, 0)
    constrain({bb[w]: 1 for w in G}, 0, 1)
    for i, w in enumerate(G[1:], start=1):
        prev = G[i - 1]
        for p in P:
            constrain({x[p, w]: 1, x[p, prev]: -1, tin[p, w]: -1, tout[p, w]: 1}, 0, 0)
            constrain({tin[p, w]: 1, tout[p, w]: 1}, 0, 1)
        moves = {tin[p, w]: 1 for p in P}
        constrain({**moves, hits[w]: -1, ft[w]: -1}, -np.inf, 0)
        if i == 1:
            constrain({ft[w]: 1}, FT_AFTER_WILDCARD, FT_AFTER_WILDCARD)
        if i + 1 < len(G):
            nxt = G[i + 1]
            # next week's free transfers: unused ones roll over, plus one new
            constrain({ft[nxt]: 1, ft[w]: -1, **{tin[p, w]: 1 for p in P}, hits[w]: -1}, -np.inf, 1)
    if problem.keep:
        constrain({x[p, G[0]]: 1 for p in problem.keep if p in pos}, problem.keep_min, SQUAD_SIZE)
    for p in problem.force:
        constrain({x[p, G[0]]: 1}, 1, 1)
    for p in problem.ban:
        if p in pos:
            constrain({x[p, w]: 1 for w in G}, 0, 0)

    objective = np.zeros(v.size)
    for i, w in enumerate(G):
        decay = WEEK_DECAY**i
        for p in P:
            ev = problem.ev.get((p, w), 0.0) * decay
            objective[s[p, w]] -= ev * (1 - BENCH_WEIGHT)
            objective[x[p, w]] -= ev * BENCH_WEIGHT
            objective[c[p, w]] -= ev
            objective[b[p, w]] -= ev * (1 - BENCH_WEIGHT)
        if w in hits:
            objective[hits[w]] += HIT_COST * decay
            for p in P:
                objective[tin[p, w]] += TRANSFER_FRICTION * decay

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
    return _read_plan(result, problem, x, s, c, b, bb, tin, tout, hits)


SQUAD_SIZE = sum(SQUAD.values())


def _read_plan(result, problem, x, s, c, b, bb, tin, tout, hits) -> Plan:
    on = lambda idx: result.x[idx] > 0.5
    P = [p.id for p in problem.players]
    plan = Plan(objective=-result.fun)
    for w in problem.gws:
        plan.squads[w] = [p for p in P if on(x[p, w])]
        plan.starters[w] = [p for p in P if on(s[p, w])]
        plan.captain[w] = next(p for p in P if on(c[p, w]))
        boosted = on(bb[w])
        if boosted:
            plan.bench_boost_gw = w
        scorers = plan.squads[w] if boosted else plan.starters[w]
        plan.expected[w] = sum(problem.ev.get((p, w), 0.0) for p in scorers) + problem.ev.get(
            (plan.captain[w], w), 0.0
        )
        if w in hits:
            plan.transfers[w] = ([p for p in P if on(tout[p, w])], [p for p in P if on(tin[p, w])])
            plan.hits[w] = int(round(result.x[hits[w]]))
    return plan
