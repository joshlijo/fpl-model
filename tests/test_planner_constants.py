"""Spec D53 (planner constants as settings) and D56 (the free-transfer roll-over)."""
import pytest

from helpers import _toy_normal

from fpl.optimise import BENCH_WEIGHT, TRANSFER_FRICTION, WEEK_DECAY, Problem, solve


def _problem(gws, start_ev=1.0, others_ev=None, **kw):
    players, ev, cost, owned = _toy_normal(gws, start_ev=start_ev, others_ev=others_ev)
    return Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0, start_squad=owned,
                   free_transfers=1, chip_windows={}, **kw)


def test_defaults_leave_the_plan_unchanged():
    base = solve(_problem([13, 14], others_ev={13: 5.0, 14: 5.0}))
    explicit = solve(_problem([13, 14], others_ev={13: 5.0, 14: 5.0}, week_decay=WEEK_DECAY,
                              transfer_friction=TRANSFER_FRICTION, bench_weight=BENCH_WEIGHT))
    assert explicit.objective == base.objective and explicit.squads == base.squads


def test_week_decay_zero_ignores_later_weeks():
    two = solve(_problem([13, 14], others_ev={13: 3.0, 14: 9.0}, week_decay=0.0))
    one = solve(_problem([13], others_ev={13: 3.0}))
    assert two.objective == pytest.approx(one.objective, rel=1e-3)


def test_bench_weight_raises_the_value_of_bench_points():
    low = solve(_problem([13], bench_weight=0.05)).objective
    high = solve(_problem([13], bench_weight=0.5)).objective
    assert high > low


def test_zero_friction_moves_when_the_gain_is_tiny_and_high_friction_does_not():
    kw = dict(others_ev={13: 1.3, 14: 1.3})
    moves = lambda f: len(solve(_problem([13, 14], transfer_friction=f, **kw)).transfers[13][1])
    assert moves(0.0) > moves(2.0) == 0


def _hits_are_exact(plan):
    for w, (outs, ins) in plan.transfers.items():
        assert plan.hits[w] == max(0, len(ins) - plan.free_transfers[w]), (w, plan.hits, plan.free_transfers)


def test_a_plan_cannot_pay_a_hit_to_buy_a_free_transfer():
    """F41: `hits` was only bounded from below in the roll-over. Buying a free transfer costs 4
    now and saves at most 4 later: a tie the solver took at week_decay 1 (28 of 40 random problems)."""
    import random

    rng = random.Random(1)
    for _ in range(12):
        gws = [13, 14, 15, 16]
        players, ev, cost, owned = _toy_normal(gws, start_ev=1.0)
        for key in ev:
            ev[key] = rng.choice([1, 1, 2, 3]) if key[0] in owned else rng.choice([0.5, 1, 1, 2, 5, 9])
        problem = Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0, start_squad=owned,
                          free_transfers=rng.choice([1, 2, 3]), chip_windows={}, week_decay=1.0,
                          transfer_friction=0.0)
        _hits_are_exact(solve(problem))


def _vice_problem(q):
    players, ev, cost, owned = _toy_normal([13])
    ev[owned[2], 13], ev[owned[3], 13], ev[owned[4], 13] = 9.0, 7.0, 5.0  # captain, vice, next
    return Problem(players=players, ev=ev, cost=cost, gws=[13], budget=75.0, start_squad=owned,
                   free_transfers=1, chip_windows={}, vice_zero_chance=q), ev


def test_vice_is_the_best_other_starter_and_adds_chance_times_points():
    problem, ev = _vice_problem(0.1)
    plan = solve(problem)
    plain = solve(_vice_problem(0.0)[0])
    vice = plan.vice[13]
    assert vice in plan.starters[13] and vice != plan.captain[13]
    assert ev[vice, 13] == max(ev[p, 13] for p in plan.starters[13] if p != plan.captain[13])
    assert plan.objective - plain.objective == pytest.approx(0.1 * ev[vice, 13], rel=1e-3)


def test_zero_vice_chance_changes_nothing():
    plan = solve(_vice_problem(0.0)[0])
    assert plan.vice == {}


# ---- Spec A8 D72 (code review S3-2, S3-10) ----------------------------------------------------


def test_an_empty_field_is_no_field():
    """S3-10: `{}` (no manager's picks could be fetched) passed the `is None` check, so the risk term
    ran with every ownership at 0 and "risk against the field" became plain variance minimising."""
    from fpl.planner import risk_inputs

    class Proj:
        gws = [16]
        summaries = {}

    assert risk_inputs(Proj, {}, 0.02) == {}
    assert risk_inputs(Proj, None, 0.02) == {}
    assert risk_inputs(Proj, {5: 0.4}, 0.02)["risk"] == 0.02


def test_the_lower_risk_plan_gets_the_same_bench_and_vice_values_as_the_best_plan(monkeypatch):
    """S3-2: with the simulated bench on, the best plan and the other plans use the D52 bench weight and
    vice value; the lower-risk plan fell back to the flat 5% and no vice, so the two were compared on
    different assumptions (a spurious -21 in the GW16 report)."""
    from fpl import planner
    from fpl.optimise import Plan

    seen = {}

    def fake_timed(scenarios, label, problem):
        seen[label] = problem
        return Plan(objective=1.0)

    monkeypatch.setattr(planner, "_timed", fake_timed)
    monkeypatch.setattr(planner, "bench_boost_timing", lambda problem: {})
    monkeypatch.setattr(planner, "simulated_bench_extra", lambda ctx, proj, plan: {"bench_weight": 0.2, "vice_zero_chance": 0.1})
    monkeypatch.setattr(planner, "build_problem", lambda ctx, proj, state, **kw: type("P", (), kw)())

    class Proj:
        gws = [16]
        summaries = {}

    class State:
        squad = [1, 2]
        chips = {}

    planner.run_normal(None, Proj, State, eo={7: 0.3}, risk=0.0, simulated_bench=True)
    assert seen["best"].bench_weight == 0.2 and seen["roll"].bench_weight == 0.2
    assert seen["lower risk"].bench_weight == 0.2 and seen["lower risk"].vice_zero_chance == 0.1
    assert seen["lower risk"].risk == planner.LOWER_RISK
