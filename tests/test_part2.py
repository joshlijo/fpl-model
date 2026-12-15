"""Spec A7 part 2 (D57): clean sheets on the pitch, red cards and own goals, compare windows."""
import numpy as np
import pytest

from test_core import BOOTSTRAP, make_player

from fpl.players import Minutes, Profile
from fpl.scoring import Scoring
from fpl.simulate import League, simulate_side

SIMS = 20_000


def _side(start_minutes=90.0, rates=None, **league_kw):
    base = dict(goal_share=0.0, assist_share=0.0, defcon=0.0, saves=0.0, bps_base=0.0, yellows=0.0,
                reds=0.0, own_goals=0.0)
    base.update(rates or {})
    prof = Profile(make_player(1, 2, team=1), base, Minutes(1.0, 1.0, start_minutes, 0.0, 0.0), 10.0)
    league = League(1.4, 0.7, None, None, 1.0, None, 0.0, 0.0, **league_kw)
    zeros, ones = np.zeros(SIMS, dtype=int), np.ones(SIMS, dtype=int)
    rng = np.random.default_rng(3)
    _, _, means = simulate_side(([prof], [1.0]), zeros, ones, 1.4, league, Scoring.from_bootstrap(BOOTSTRAP),
                                rng, SIMS, lam_for=1.4)
    return means


def test_a_defender_who_leaves_before_the_goal_keeps_the_clean_sheet_only_when_on():
    # the team always concedes once; a defender on for 75 of 90 minutes was off for it 1 time in 6
    assert _side(75.0)["clean_sheets"][0] == 0.0
    on = _side(75.0, clean_on_pitch=1.0)["clean_sheets"][0]
    assert on == pytest.approx(4 * (1 - 75 / 90), abs=0.12)
    assert _side(90.0, clean_on_pitch=1.0)["clean_sheets"][0] == 0.0  # on for every minute: conceded


def test_red_cards_and_own_goals_cost_points_only_when_on():
    rates = {"reds": 0.1, "own_goals": 0.05}
    off = _side(90.0, rates)["cards_other"][0]
    on = _side(90.0, rates, other_cards=1.0)["cards_other"][0]
    assert off == 0.0
    assert on == pytest.approx(-3 * 0.1 - 2 * 0.05, abs=0.05)


def test_parse_weeks_reads_a_range_and_rejects_nonsense():
    from fpl.__main__ import parse_weeks

    assert parse_weeks("4-6") == [4, 5, 6] and parse_weeks("") == []
    with pytest.raises(SystemExit):
        parse_weeks("six")
