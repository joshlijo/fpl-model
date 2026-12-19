"""A8 D74 (S3-7): a player sold and bought back is priced at today's price, not his selling price.
The solver gives each player one cost, so a re-bought player is understated; the plan is flagged."""
from types import SimpleNamespace

from fpl.optimise import Plan


def _state(squad, selling):
    return SimpleNamespace(squad=tuple(squad), selling=selling)


def test_a_player_sold_then_bought_back_is_flagged_with_the_price_gap():
    from fpl.planner import buy_back_shortfalls

    plan = Plan(objective=0, squads={16: [1, 3], 17: [2, 3], 18: [1, 3]})
    state = _state([1, 3], {1: 5.0, 3: 6.0})
    assert buy_back_shortfalls(plan, state, {1: 5.4, 2: 5.0, 3: 6.5}) == {1: 0.4}


def test_no_buy_back_means_no_flag():
    from fpl.planner import buy_back_shortfalls

    plan = Plan(objective=0, squads={16: [1, 3], 17: [2, 3], 18: [2, 3]})
    assert buy_back_shortfalls(plan, _state([1, 3], {1: 5.0, 3: 6.0}), {1: 5.4, 2: 5.0, 3: 6.5}) == {}


def test_a_buy_back_at_no_price_gap_is_not_flagged():
    from fpl.planner import buy_back_shortfalls

    plan = Plan(objective=0, squads={16: [3, 2], 17: [3, 4], 18: [3, 2]})
    assert buy_back_shortfalls(plan, _state([3, 2], {3: 6.0, 2: 5.0}), {2: 5.0, 3: 6.0, 4: 5.0}) == {}
