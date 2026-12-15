"""Spec D50: the multi-week-ahead backtest."""
import copy

from test_core import _toy_season

from fpl.backtest import week_rows
from fpl.horizon import horizon_rows
from fpl.projection import Settings

S = Settings(sims=500)


def _by_pid(rows):
    return {r.pid: r for r in rows}


def test_horizon_one_matches_the_single_week_backtest():
    raw = _toy_season()
    one = _by_pid(horizon_rows(raw, 4, 1, S))
    single = _by_pid(week_rows(raw, 4, S))
    assert one.keys() == single.keys() and one
    for pid, row in one.items():
        assert row.model == single[pid].model and row.actual == single[pid].actual


def test_horizon_past_the_last_finished_week_is_skipped():
    raw = _toy_season()  # weeks 1-6 finished, 7 is next
    assert horizon_rows(raw, 5, 3, S) == []
    assert horizon_rows(raw, 5, 2, S)


def test_a_blank_week_gives_the_baselines_zero_games():
    raw = copy.deepcopy(_toy_season())
    gone = next(f for f in raw["fixtures"] if f["event"] == 5 and f["team_h"] == 1)  # teams 1 and 3 blank
    raw["fixtures"].remove(gone)
    for rows in raw["histories"].values():
        rows[:] = [r for r in rows if r["fixture"] != gone["id"]]
    rows = _by_pid(horizon_rows(raw, 4, 2, S))
    assert rows[1].last5 == 2.0 and rows[1].season == 2.0  # one game, 2 points a game
    assert rows[5].last5 == 4.0  # team 2 plays both weeks (pid 5 is team 2's keeper)


def test_a_double_gameweek_sums_actual_points_and_games():
    raw = copy.deepcopy(_toy_season())
    raw["fixtures"].append({"id": 100, "event": 4, "team_h": 1, "team_a": 2, "finished": True,
                            "team_h_score": 1, "team_a_score": 1})
    extra = dict(raw["histories"][1][0], round=4, fixture=100, total_points=7)
    raw["histories"][1].append(extra)
    rows = _by_pid(horizon_rows(raw, 4, 1, S))
    assert rows[1].actual == 2 + 7  # the normal week-4 row (2) plus the extra fixture (7)
    assert rows[1].last5 == 2 * 2.0  # two games at 2 a game
