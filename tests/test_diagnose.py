"""Spec D52, D54, D55: read-only diagnoses."""
from types import SimpleNamespace

import numpy as np
import pytest

from fpl.diagnose import bench_vice_value, price_flow_table, summarise_price_flow, triple_captain_table

POS = {1: 1, 2: 2, 3: 2, 4: 2, 5: 3, 6: 3, 7: 3, 8: 3, 9: 3, 10: 4, 11: 4, 12: 1, 13: 2, 14: 3, 15: 4}
STARTERS = list(range(1, 12))  # 1 GK, 3 DEF, 5 MID, 2 FWD
BENCH = [12, 13, 14, 15]  # GK, DEF, MID, FWD


def _samples(override=None):
    s = {pid: np.array([5.0, 5.0]) for pid in POS}
    s[12], s[13], s[14], s[15] = (np.array(x) for x in ([2.0, 2.0], [2.0, 2.0], [4.0, 4.0], [1.0, 1.0]))
    s.update({pid: np.array(v) for pid, v in (override or {}).items()})
    return s


def test_autosub_replaces_a_starter_who_scores_zero_only_with_a_legal_formation():
    # sim 0: DEF 2 scores 0. Only 3 defenders start, so the better bench MID (4) can't replace him;
    # the bench DEF (2) does. sim 1: MID 5 scores 0 and the bench MID (4) replaces him.
    out = bench_vice_value(_samples({2: [0.0, 5.0], 5: [5.0, 0.0]}), STARTERS, BENCH, captain=9, position=POS)
    assert out["autosub"] == pytest.approx((2.0 + 4.0) / 2)


def test_vice_adds_his_points_only_when_the_captain_scores_zero():
    # captain 9 scores 0 in sim 0 only; the vice is the best other starter by mean (pid 10, 5 and 5)
    s = _samples({9: [0.0, 6.0]})
    out = bench_vice_value(s, STARTERS, BENCH, captain=9, position=POS)
    assert out["vice"] == pytest.approx(2.5)


def test_planner_assumes_the_bench_weight_times_the_bench_points():
    out = bench_vice_value(_samples(), STARTERS, BENCH, captain=9, position=POS, bench_weight=0.05)
    assert out["planner_assumes"] == pytest.approx(0.05 * (2 + 2 + 4 + 1))


def test_triple_captain_table_is_the_captains_expected_points():
    plan = SimpleNamespace(captain={13: 7, 14: 8})
    proj = SimpleNamespace(gws=[13, 14], mean=lambda pid, gw: {(7, 13): 5.5, (8, 14): 6.0}[pid, gw])
    assert triple_captain_table(plan, proj) == {13: 5.5, 14: 6.0}


def _row(rnd, value, balance=0, selected=2000):
    return {"round": rnd, "value": value, "transfers_balance": balance, "selected": selected}


def test_price_flow_table_pairs_each_week_with_the_price_changes_around_it():
    raw = {"histories": {1: [_row(1, 50), _row(2, 51, balance=400), _row(3, 53)]}}
    rows = price_flow_table(raw)
    row = next(r for r in rows if r["gw"] == 2)
    assert row["flow"] == pytest.approx(400 / 1600) and row["change_same"] == 1 and row["change_next"] == 2
    assert [r["gw"] for r in rows] == [2]  # weeks 1 and 3 lack a neighbour on one side
    summary = summarise_price_flow(rows)
    assert summary[-1][0].startswith("≥") and summary[-1][1] == 1 and summary[-1][3] == 2.0


def test_captain_zero_is_the_share_of_sims_where_the_captain_scores_nothing():
    out = bench_vice_value(_samples({9: [0.0, 6.0]}), STARTERS, BENCH, captain=9, position=POS)
    assert out["captain_zero"] == 0.5


def test_a_squad_player_without_samples_scores_zero_instead_of_failing():
    s = _samples()
    del s[14]  # a blank week: the bench MID has no simulated points
    out = bench_vice_value(s, STARTERS, BENCH, captain=9, position=POS)
    assert out["planner_assumes"] == pytest.approx(0.05 * (2 + 2 + 0 + 1))


def _plan_inputs(samples):
    from fpl.planner import simulated_bench_extra

    ctx = SimpleNamespace(players={p: SimpleNamespace(position=q) for p, q in POS.items()})
    proj = SimpleNamespace(gws=[13], samples=samples)
    plan = SimpleNamespace(starters={13: STARTERS}, scoring_squads={13: STARTERS + BENCH}, captain={13: 9})
    return simulated_bench_extra(ctx, proj, plan)


def test_simulated_bench_weight_is_the_autosub_share_of_bench_points_and_never_below_the_default():
    quiet = _plan_inputs(_samples())  # nobody scores 0: no auto-subs, so the ratio floors at the default
    assert quiet["bench_weight"] == 0.05 and quiet["vice_zero_chance"] == 0.0
    busy = _plan_inputs(_samples({2: [0.0, 0.0]}))  # DEF 2 never plays: the bench DEF (2 points) replaces him
    assert busy["bench_weight"] == pytest.approx(2.0 / (2 + 2 + 4 + 1))
    assert busy["vice_zero_chance"] == 0.0


def _tc_inputs(used):
    from fpl.report import triple_captain_lines

    ctx = SimpleNamespace(
        bootstrap={"chips": [{"name": "3xc", "start_event": 1, "stop_event": 19},
                             {"name": "3xc", "start_event": 20, "stop_event": 38}]},
        players={7: SimpleNamespace(name="Haaland", team=1)}, teams={1: "MCI"},
    )
    proj = SimpleNamespace(gws=[18, 19, 20, 21], mean=lambda pid, gw: 6.0 + gw / 100)
    plan = SimpleNamespace(captain={18: 7, 19: 7, 20: 7, 21: 7})
    state = SimpleNamespace(chips_used=[{"name": "3xc", "event": e} for e in used])
    return triple_captain_lines(ctx, proj, plan, state)


def test_triple_captain_table_lists_the_open_windows_weeks_with_the_captains_points():
    lines = _tc_inputs(used=[3])  # first-half Triple Captain used in GW3; the GW1-19 window is gone
    text = "\n".join(lines)
    assert "GW20" in text and "GW21" in text and "GW18" not in text and "GW19" not in text
    assert "6.2" in text and "Haaland" in text


def test_triple_captain_table_is_empty_when_every_window_is_used():
    assert _tc_inputs(used=[3, 25]) == []
