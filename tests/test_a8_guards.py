"""Spec A8 D76: crash guards and report text, no model output change
(code review S1-3, S1-7, S2-8, S2-9, S2-10, S3-6, S4-2, S4-5 to S4-8, S4-10)."""
from argparse import Namespace
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from helpers import BOOTSTRAP, _toy_season, make_player

from fpl import __main__ as cli
from fpl import archive, backtest, planner, report
from fpl.projection import Settings


# ---- S1-3: a blank odds row is skipped, not fatal ----------------------------------------------------


def test_odds_rows_with_no_teams_or_no_prices_are_skipped():
    from fpl.odds import match_odds

    boot = {"teams": [{"id": 1, "name": "Spurs"}, {"id": 2, "name": "Man Utd"}]}
    fixtures = [{"id": 7, "team_h": 1, "team_a": 2}]
    row = {"Div": "E0", "HomeTeam": "Tottenham", "AwayTeam": "Man United", "AvgH": "2.0", "AvgD": "3.5",
           "AvgA": "3.8", "Avg>2.5": "1.8", "Avg<2.5": "2.0"}
    blank_teams = {"Div": "E0", "HomeTeam": "", "AwayTeam": ""}
    no_prices = {**row, "AvgH": "", "B365H": "", "AvgD": "", "B365D": ""}
    assert set(match_odds([blank_teams, no_prices, row], boot, fixtures)) == {7}


# ---- S1-7: the price direction follows the likelihood -------------------------------------------------


def test_price_direction_follows_a_likely_fall_even_if_the_percent_is_positive():
    from fpl.prices import FALL, RISE, price_watch

    def player(likelihood, percent):
        return make_player(1, 3, 1, raw={
            "price_change_projections": [{"offset": 0, "likelihood": likelihood, "projected_percent": percent}],
            "transfers_in_event": 0, "transfers_out_event": 0})

    assert price_watch([player(-5, 30)])[0].direction == FALL
    assert price_watch([player(5, -30)])[0].direction == RISE
    assert price_watch([player(0, 120)])[0].direction == RISE  # no strong likelihood: the percent decides
    assert price_watch([player(0, -120)])[0].direction == FALL


# ---- S2-8: the yellow card costs what the game says -----------------------------------------------------


def test_yellow_card_uses_the_scoring_value():
    from fpl.players import Minutes, Profile
    from fpl.scoring import Scoring
    from fpl.simulate import League, simulate_side

    rates = dict(goal_share=0.0, assist_share=0.0, defcon=0.0, saves=0.0, bps_base=0.0, yellows=1.0)
    prof = Profile(make_player(1, 2, 1), rates, Minutes(1.0, 1.0, 90.0, 0.0, 0.0), 10.0)
    scoring = replace(Scoring.from_bootstrap(BOOTSTRAP), yellow=-3)
    zeros = np.zeros(50, dtype=int)
    league = League(1.4, 0.7, None, None, 1.0, None, 0.0, 0.0)
    _, _, means = simulate_side(([prof], [1.0]), zeros, zeros, 1.4, league, scoring,
                                np.random.default_rng(1), 50)
    assert means["cards_other"][0] == -3.0


# ---- S2-9: a history row for a fixture we don't have fails with its name ---------------------------------


def test_history_row_with_an_unknown_fixture_names_it():
    from fpl.data import build_context
    from fpl.players import _team_of_row

    ctx = build_context(_toy_season())
    with pytest.raises(ValueError, match="987654"):
        _team_of_row(ctx, {"fixture": 987654, "was_home": True})


# ---- S2-10: a rearranged fixture can't count for more than a match just played ---------------------------


def test_recency_weight_is_clamped_at_one():
    from fpl.weights import recency_weight

    assert recency_weight(8, 6, 2.0) == 1.0
    assert recency_weight(5, 6, 2.0) == 0.5 ** 0.5


# ---- S3-6: an infeasible wildcard template is skipped -----------------------------------------------------


def test_wildcard_skips_a_template_that_cannot_be_built(monkeypatch):
    ctx = SimpleNamespace(players={1: SimpleNamespace(id=1, ownership=60.0)})
    monkeypatch.setattr(planner, "build_problem", lambda ctx, proj, state, **kw: SimpleNamespace(**kw))

    def solve(problem):
        if getattr(problem, "force", None):
            raise RuntimeError("no plan found: infeasible")
        return "plan", {}

    monkeypatch.setattr(planner, "solve_best_free_hit", solve)
    sc = planner.run_wildcard(ctx, None, None, [1])
    assert sc.template is None and sc.best == "plan" and sc.draft == "plan"


# ---- S4-2, S4-7, S4-8: empty ranges stop with a message ---------------------------------------------------


def test_compare_seasons_with_none_usable_exits_with_a_message(monkeypatch):
    monkeypatch.setattr(cli, "season_raw", lambda season: _toy_season())
    monkeypatch.setattr(cli, "season_check", lambda season, raw: False)
    args = Namespace(set=["ridge=1"], seeds="12", sims=100)
    with pytest.raises(SystemExit, match="no usable season"):
        cli.run_season_compare(["2024-25"], args)


def test_season_backtest_with_no_played_weeks_exits_with_a_message(monkeypatch):
    monkeypatch.setattr(cli, "season_raw", lambda season: _toy_season())
    monkeypatch.setattr(cli, "season_check", lambda season, raw: True)
    monkeypatch.setattr(archive, "played_weeks", lambda raw: [])
    with pytest.raises(SystemExit, match="no weeks"):
        cli.run_season_backtest("2024-25", Namespace(sims=100))


def test_field_check_with_no_weeks_exits_with_a_message():
    with pytest.raises(SystemExit, match="no weeks"):  # the toy season is before GW9
        cli.run_field_check(_toy_season(), Namespace(day="", sims=100))


def test_replay_with_no_weeks_exits_with_a_message():
    args = Namespace(first=7, sims=Settings.sims, horizon=None, manager="model", set=[])
    with pytest.raises(SystemExit, match="no weeks"):  # first week = the coming week
        cli.run_replay(_toy_season(), args)


# ---- S4-5: the captain table tolerates a missing summary --------------------------------------------------


def test_captain_table_shows_a_dash_for_a_player_with_no_summary():
    ctx = SimpleNamespace(players={1: make_player(1, 3, 1)}, teams={1: "TOT"})
    proj = SimpleNamespace(gws=[7], summaries={}, mean=lambda pid, gw: 0.0)
    plan = SimpleNamespace(starters={7: [1]})
    lines = report.captain_table(ctx, proj, plan)
    assert "p1 (TOT)" in lines[2] and "–" in lines[2]


# ---- S4-6: the report text reads the constant -------------------------------------------------------------


def test_report_note_reads_the_week_decay_constant(monkeypatch):
    monkeypatch.setattr(report, "WEEK_DECAY", 0.8)
    assert "×0.8 a week" in report.score_note(10) and "×0.9" not in report.score_note(10)


def test_report_note_stops_saying_the_rotation_retest_is_ahead_once_it_is_due():
    assert "deferred to GW19" in report.score_note(17)
    assert "deferred to GW19" not in report.score_note(20)


# ---- S4-10: the team slopes are computed once ------------------------------------------------------------


def test_bar_measures_computes_team_slopes_once(monkeypatch):
    calls = []

    def slopes(rows):
        calls.append(1)
        return {"xg": 1.0, "attack": 1.0, "defence": 1.0, "home": 1.0}

    monkeypatch.setattr(backtest, "team_slopes", slopes)
    team_rows = [SimpleNamespace(p_zero=0.2, goals=1, predicted=1.3)]
    backtest._bar_measures([], team_rows)
    assert len(calls) == 1
