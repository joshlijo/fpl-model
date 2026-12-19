"""Spec A8 D68: priors, empty history, missing manager count (code review S2-4, S2-5, S2-7)."""
from types import SimpleNamespace

from helpers import make_player

from fpl import players, report


def _raw(nineties_by_id):
    return {pid: ({"team_xg": 5.0}, n) for pid, n in nineties_by_id.items()}


# ---- S2-4: a player is not his own peer; an empty price band falls back to the position -----------------


def test_a_player_is_left_out_of_his_own_prior():
    me = make_player(1, 3, 1, price=8.0)
    other = make_player(2, 3, 2, price=8.5)
    ctx = SimpleNamespace(players={1: me, 2: other})
    peers = players.prior_peers(ctx, me, _raw({1: 10.0, 2: 10.0}))
    assert [q.id for q in peers] == [2]


def test_an_empty_price_band_uses_the_position():
    me = make_player(1, 3, 1, price=13.0)  # nobody else within £1.0m
    mid = make_player(2, 3, 2, price=7.0)
    keeper = make_player(3, 1, 2, price=13.0)  # right price, wrong position
    ctx = SimpleNamespace(players={1: me, 2: mid, 3: keeper})
    peers = players.prior_peers(ctx, me, _raw({1: 10.0, 2: 10.0, 3: 10.0}))
    assert [q.id for q in peers] == [2]


def test_a_band_with_peers_ignores_the_rest_of_the_position():
    me = make_player(1, 3, 1, price=8.0)
    near = make_player(2, 3, 2, price=8.5)
    far = make_player(3, 3, 3, price=5.0)
    ctx = SimpleNamespace(players={1: me, 2: near, 3: far})
    assert [q.id for q in players.prior_peers(ctx, me, _raw({1: 10.0, 2: 10.0, 3: 10.0}))] == [2]


# ---- S2-5: a player with no history is labelled, not shown as a silent 0.0 ---------------------------------


def test_squad_table_says_no_data_for_a_player_with_no_history():
    keeper = make_player(1, 1, 1, history=[])
    ctx = SimpleNamespace(players={1: keeper}, teams={1: "TOT"}, fixtures_in=lambda gw: [])
    proj = SimpleNamespace(gws=[7, 8], summaries={}, mean=lambda pid, gw: 0.0)
    plan = SimpleNamespace(scoring_squads={7: [1]}, captain={7: 1}, starters={7: [1]}, bench_boost_gws=[])
    state = SimpleNamespace(selling={})
    row = report.squad_table(ctx, proj, plan, state)[2]
    assert "no data" in row and "0.0" not in row


# ---- S2-7: a missing manager count gives no crowd signal -----------------------------------------------------


def test_live_crowd_is_empty_without_the_manager_count():
    element = {"id": 1, "status": "a", "news": "", "transfers_in_event": 5000, "transfers_out_event": 0,
               "selected_by_percent": "10.0"}
    assert players.live_crowd({"elements": [element]}) == {}
    assert players.live_crowd({"elements": [element], "total_players": 0}) == {}
    assert 1 in players.live_crowd({"elements": [element], "total_players": 10_000_000})
