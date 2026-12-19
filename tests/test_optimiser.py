"""Tests: optimiser (split from test_core.py, spec D59)."""
import numpy as np
import pytest
from fpl.optimise import CLUB_LIMIT, FORMATION, SQUAD, Problem, solve
from helpers import _toy_normal, _toy_problem, make_player


def test_optimiser_respects_squad_rules():
    gws = [12, 13, 14]
    problem = _toy_problem(gws)
    plan = solve(problem)
    by_id = {p.id: p for p in problem.players}
    for gw in gws:
        squad = plan.squads[gw]
        assert len(squad) == 15
        assert sum(problem.cost[p] for p in squad) <= problem.budget + 1e-6
        for position, count in SQUAD.items():
            assert sum(by_id[p].position == position for p in squad) == count
            low, high = FORMATION[position]
            assert low <= sum(by_id[p].position == position for p in plan.starters[gw]) <= high
        clubs = [by_id[p].team for p in squad]
        assert max(clubs.count(c) for c in set(clubs)) <= CLUB_LIMIT
        assert len(plan.starters[gw]) == 11 and plan.captain[gw] in plan.starters[gw]
    assert plan.bench_boost_gw in (None, 13, 14)  # never in the wildcard week


def test_optimiser_keeps_draft_when_asked():
    gws = [12, 13]
    problem = _toy_problem(gws)
    free = solve(problem)
    by_id = {p.id: p for p in problem.players}
    draft = list(free.squads[12])
    for position in (2, 3):  # swap one defender and one midfielder for a legal cheaper spare
        out = max((p for p in draft if by_id[p].position == position), key=lambda p: by_id[p].price)
        kept_clubs = [by_id[p].team for p in draft if p != out]
        spare = next(
            p
            for p in problem.players
            if p.position == position
            and p.id not in draft
            and p.price <= by_id[out].price
            and kept_clubs.count(p.team) < CLUB_LIMIT
        )
        draft[draft.index(out)] = spare.id
    plan = solve(_toy_problem(gws, keep=tuple(draft), keep_min=15))
    assert sorted(plan.squads[12]) == sorted(draft)
    assert plan.objective <= free.objective + 1e-6


def test_first_week_uses_free_transfers_and_charges_hits():
    gws = [13, 14]
    players, ev, cost, owned = _toy_normal(gws, start_ev=1.0, others_ev={13: 9.0, 14: 9.0})
    problem = Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0,
                      start_squad=owned, free_transfers=1, chip_windows={})
    plan = solve(problem)
    outs, ins = plan.transfers[13]
    assert len(ins) == len(outs) >= 2  # gains of ~8 a week beat a 4-point hit
    assert plan.hits[13] == len(ins) - 1  # one was free
    roll = solve(Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0,
                         start_squad=owned, free_transfers=1, chip_windows={}, no_moves=(13,)))
    assert roll.transfers[13] == ([], []) and roll.hits[13] == 0


def test_free_hit_squad_reverts_and_never_shares_a_week_with_bench_boost():
    gws = [13, 14, 15]
    players, ev, cost, owned = _toy_normal(gws, start_ev=2.0, others_ev={13: 9.0, 14: 0.1, 15: 0.1})
    windows = {"freehit": [set(gws)], "bboost": [set(gws)]}
    plan = solve(Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0,
                         start_squad=owned, free_transfers=1, chip_windows=windows))
    assert plan.free_hit_gw == 13
    assert set(plan.scoring_squads[13]).isdisjoint(owned)  # a whole new team for one week
    assert sorted(plan.squads[13]) == sorted(owned)  # the real squad is untouched
    assert sorted(plan.squads[14]) == sorted(owned) and plan.transfers[13] == ([], [])
    assert plan.bench_boost_gw in (14, 15)
    forced = solve(Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0,
                           start_squad=owned, free_transfers=1, chip_windows=windows,
                           force_chips={13: "bboost"}))
    assert forced.bench_boost_gw == 13 and forced.free_hit_gw != 13


def test_chips_stay_inside_their_windows():
    gws = [18, 19, 20]
    players, ev, cost, owned = _toy_normal(gws, start_ev=2.0, others_ev={18: 0.1, 19: 0.1, 20: 0.1})
    plan = solve(Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0, start_squad=owned,
                         free_transfers=1, chip_windows={"bboost": [{20}], "freehit": []}))
    assert plan.bench_boost_gw == 20 and plan.free_hit_gw is None


def test_roll_means_no_transfers_and_no_chip_and_plans_report_optimality():
    gws = [13, 14]
    players, ev, cost, owned = _toy_normal(gws, start_ev=2.0, others_ev={13: 9.0, 14: 0.1})
    windows = {"freehit": [set(gws)], "bboost": [set(gws)]}
    roll = solve(Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0, start_squad=owned,
                         free_transfers=1, chip_windows=windows, no_moves=(13,), no_chips=(13,)))
    assert roll.chip(13) == "" and roll.transfers[13] == ([], [])
    assert roll.optimal


def test_free_hit_week_is_found_by_trying_each_week():
    """Spec D28 (revised): one solve per Free Hit week, keep the best."""
    from fpl.optimise import solve_best_free_hit

    gws = [13, 14, 15]
    players, ev, cost, owned = _toy_normal(gws, start_ev=2.0, others_ev={13: 0.1, 14: 9.0, 15: 3.0})
    problem = Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0, start_squad=owned,
                      free_transfers=1, chip_windows={"freehit": [set(gws)], "bboost": []})
    plan, options = solve_best_free_hit(problem, workers=1)
    assert plan.free_hit_gw == 14
    assert set(options) == {None, 13, 14, 15}
    assert options[14] == max(options.values()) == plan.objective


def test_free_hit_search_skips_the_wildcard_week():
    """No other chip in a wildcard week, so the Free Hit search mustn't force one there."""
    from fpl.optimise import free_hit_options, solve_best_free_hit

    gws = [12, 13]
    problem = _toy_problem(gws, chip_windows={"freehit": [set(gws)], "bboost": [set(gws)]})
    assert free_hit_options(problem) == [None, 13]
    plan, _ = solve_best_free_hit(problem, workers=1)
    assert 12 not in plan.free_hit_gws + plan.bench_boost_gws


def test_risk_setting_shields_or_chases_the_field_captain_and_keeps_the_score_in_points():
    """Spec D24: with equal expected points, risk > 0 matches the field's captain, risk < 0 avoids
    it, and the reported objective is expected points (the penalty is kept apart)."""
    gws = [13]
    players, ev, cost, owned = _toy_normal(gws, start_ev=2.0, others_ev={13: 0.1})
    base = dict(players=players, ev=ev, cost=cost, gws=gws, budget=75.0, start_squad=owned,
                free_transfers=1, chip_windows={}, no_moves=(13,),
                field_eo={5: 2.0}, variance={p.id: 9.0 for p in players})
    plain = solve(Problem(**base))
    shield = solve(Problem(**base, risk=0.1))
    chase = solve(Problem(**base, risk=-0.1))
    assert shield.captain[13] == 5 and chase.captain[13] != 5
    assert abs(shield.objective - plain.objective) < 1e-6 and abs(chase.objective - plain.objective) < 1e-6
    assert shield.risk_penalty / 0.1 < chase.risk_penalty / -0.1  # variance v field: 54 v 126


def test_bench_boost_uplift_is_what_the_four_benched_players_add():
    """The bench's expected points in a Bench Boost week: all 15 minus the best legal XI."""
    from fpl.optimise import Plan, bench_uplift

    gws = [14]
    players, ev, cost, owned = _toy_normal(gws)
    values = [5, 1] + [4, 4, 4, 2, 1] + [4, 4, 3, 2, 1] + [4, 3, 1]  # GKP, DEF, MID, FWD
    for pid, value in zip(owned, values):
        ev[pid, 14] = float(value)
    problem = Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0)
    plan = Plan(objective=0.0, squads={14: list(owned)}, bench_boost_gws=[14])
    # best XI keeps GK 5, DEF 4,4,4,2, MID 4,4,3,2, FWD 4,3; the bench is GK 1, DEF 1, MID 1, FWD 1
    assert bench_uplift(plan, problem) == 4.0
    assert bench_uplift(Plan(objective=0.0, squads={14: list(owned)}), problem) is None


def test_bench_boost_timing_prices_each_week_and_shows_what_the_bench_adds():
    from fpl.optimise import bench_boost_timing

    gws = [13, 14, 15]
    players, ev, cost, owned = _toy_normal(gws, start_ev=1.0, others_ev={13: 0.1, 14: 0.1, 15: 0.1})
    for pid in owned:
        ev[pid, 14] = 5.0  # a week when even the four benched players are worth 5 each
    problem = Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0, start_squad=owned,
                      free_transfers=1, chip_windows={"bboost": [set(gws)], "freehit": []})
    timing = bench_boost_timing(problem, workers=1)
    assert set(timing) == {None, 13, 14, 15}
    assert max(timing, key=lambda week: timing[week][0]) == 14
    assert timing[None][1] is None
    assert np.isclose(timing[14][1], 20.0)
    assert np.isclose(timing[13][1], 4.0)


def test_bench_boost_table_marks_the_best_week_and_skips_when_there_is_nothing_to_compare():
    from fpl.planner import Scenarios
    from fpl.report import bench_boost_lines

    sc = Scenarios(best=None, bench_boost_scores={None: (10.0, None), 14: (12.0, 20.0), 16: (11.5, 15.0)})
    text = "\n".join(bench_boost_lines(sc))
    assert "## Bench Boost timing" in text
    assert "| GW14 | 12.0 | +0.0 | 20.0 |" in text
    assert "| GW16 | 11.5 | -0.5 | 15.0 |" in text
    assert "| none | 10.0 | -2.0 | – |" in text
    assert bench_boost_lines(Scenarios(best=None, bench_boost_scores={None: (10.0, None)})) == []
    assert bench_boost_lines(Scenarios(best=None)) == []


def _brute_force_best(players, ev, cost, budget, squad_rules, formation, xi, club_limit, bench_weight):
    """Best value over every legal squad, XI and captain, by enumeration (a tiny league)."""
    import itertools

    by_pos = {pos: [p for p in players if p.position == pos] for pos in squad_rules}
    best = float("-inf")
    for picks in itertools.product(*(itertools.combinations(by_pos[pos], n) for pos, n in squad_rules.items())):
        squad = [p for group in picks for p in group]
        clubs = [p.team for p in squad]
        if max(clubs.count(c) for c in set(clubs)) > club_limit or sum(cost[p.id] for p in squad) > budget:
            continue
        for eleven in itertools.combinations(squad, xi):
            if any(not formation[pos][0] <= sum(p.position == pos for p in eleven) <= formation[pos][1]
                   for pos in squad_rules):
                continue
            starters = sum(ev[p.id, 1] for p in eleven)
            bench = sum(ev[p.id, 1] for p in squad) - starters
            best = max(best, starters + bench_weight * bench + max(ev[p.id, 1] for p in eleven))
    return best


def test_the_solver_finds_the_best_squad_on_a_tiny_league(monkeypatch):
    """The real rules need 15 players, which can't be enumerated; shrink them and compare with brute force."""
    import random

    from fpl import optimise

    rules = {1: 1, 2: 2, 3: 2, 4: 1}
    formation = {1: (1, 1), 2: (1, 2), 3: (1, 2), 4: (1, 1)}
    monkeypatch.setattr(optimise, "SQUAD", rules)
    monkeypatch.setattr(optimise, "FORMATION", formation)
    monkeypatch.setattr(optimise, "XI", 5)
    monkeypatch.setattr(optimise, "SQUAD_SIZE", 6)
    monkeypatch.setattr(optimise, "CLUB_LIMIT", 2)
    for seed in (1, 2, 3):
        rng = random.Random(seed)
        layout = [1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4]
        players = [make_player(i + 1, pos, team=1 + i % 4, price=round(rng.uniform(4.0, 9.0), 1))
                   for i, pos in enumerate(layout)]
        ev = {(p.id, 1): round(rng.uniform(1.0, 8.0), 1) for p in players}
        cost = {p.id: p.price for p in players}
        budget = round(sum(sorted(cost.values())[:6]) * 1.5, 1)  # binding but feasible
        plan = optimise.solve(Problem(players=players, ev=ev, cost=cost, gws=[1], budget=budget))
        best = _brute_force_best(players, ev, cost, budget, rules, formation, 5, 2, optimise.BENCH_WEIGHT)
        assert plan.optimal and plan.objective == pytest.approx(best, rel=1e-3), (seed, plan.objective, best)


# ---- Spec A8 D72 (code review S3-1, S3-3, S3-8) ----------------------------------------------


def test_a_boosted_bench_player_counts_in_full_even_when_the_risk_term_would_rather_drop_him():
    """S3-3: the Bench Boost variable only had upper bounds, so a big risk term could set it to 0 for a
    benched player and the solver then under-counted him. With the bound, one boosted week's reported
    objective equals the expected points of all 15 plus the captain."""
    gws = [14]
    players, ev, cost, owned = _toy_normal(gws, start_ev=1.0, others_ev={14: 0.1})
    problem = Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0, start_squad=owned,
                      free_transfers=1, chip_windows={"bboost": [set(gws)], "freehit": []},
                      force_chips={14: "bboost"}, no_moves=(14,), risk=2.0,
                      field_eo={p.id: 0.0 for p in players}, variance={p.id: 50.0 for p in players})
    plan = solve(problem)
    assert plan.bench_boost_gws == [14]
    assert plan.objective == pytest.approx(plan.expected[14], abs=1e-6)


def test_the_free_hit_week_is_chosen_on_the_risk_adjusted_score():
    """S3-1: `Plan.objective` has the risk penalty added back, so choosing on it ignored risk."""
    from fpl.optimise import Plan

    assert Plan(objective=10.0, risk_penalty=3.0).score == 7.0
    assert Plan(objective=10.0).score == 10.0


def test_a_free_hit_variant_of_a_problem_without_chip_windows_keeps_the_old_bench_boost_window():
    """S3-8: `chip_windows=None` meant Bench Boost in any week; the Free Hit variants dropped it."""
    from fpl.optimise import _windows, _with_free_hit

    gws = [13, 14]
    players, ev, cost, owned = _toy_normal(gws)
    problem = Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0, start_squad=owned,
                      chip_windows=None, bench_boost=True)
    variant = _with_free_hit(problem, 14)
    assert _windows(variant, wildcard=False)["bboost"] == [set(gws)]
    assert _windows(variant, wildcard=False)["freehit"] == [{14}]
