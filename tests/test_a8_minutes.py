"""Spec A8 D67: a 60+ start is simulated at the mean of his 60+ starts (code review S2-3)."""
from types import SimpleNamespace

import numpy as np
from helpers import make_player

from fpl.players import Minutes, minutes_model
from fpl.simulate import _minutes


def _rows(minutes):
    return [{"round": 9 - i, "starts": 1 if m >= 45 else 0, "minutes": m} for i, m in enumerate(minutes)]


def test_minutes_model_keeps_the_mean_of_60_plus_starts_apart_from_all_starts():
    player = make_player(1, 3, 1, history=_rows([90, 90, 45, 90]))  # one short start
    m = minutes_model(SimpleNamespace(as_of_gw=10), player, 1e9)  # no decay: plain means
    assert abs(m.start_minutes - 78.75) < 1e-6  # all four starts, as before
    assert abs(m.sixty_minutes - 90.0) < 1e-6  # the three 60+ starts


def test_a_player_with_no_60_plus_start_falls_back_to_his_start_minutes():
    player = make_player(1, 3, 1, history=_rows([45, 50]))
    m = minutes_model(SimpleNamespace(as_of_gw=10), player, 1e9)
    assert m.sixty_minutes == m.start_minutes


def test_a_60_plus_start_is_simulated_at_the_60_plus_mean():
    m = Minutes(p_start=1.0, p_sixty_if_start=1.0, start_minutes=75.0, p_cameo=0.0, cameo_minutes=0.0,
                sixty_minutes=88.0)
    mins = _minutes(SimpleNamespace(minutes=m), 1.0, np.random.default_rng(1), 100)
    assert set(mins) == {88.0}  # was 75.0, the mean of all his starts


def test_minutes_built_without_a_60_plus_mean_behave_as_before():
    m = Minutes(1.0, 1.0, 75.0, 0.0, 0.0)
    assert set(_minutes(SimpleNamespace(minutes=m), 1.0, np.random.default_rng(1), 50)) == {75.0}


def test_sixty_mean_setting_switches_back_to_the_old_rule():
    from fpl.players import Profile, use_sixty_mean

    m = Minutes(1.0, 1.0, 75.0, 0.0, 0.0, sixty_minutes=88.0)
    profiles = {1: Profile(make_player(1, 3, 1), {}, m, 5.0)}
    assert use_sixty_mean(profiles, 1.0) is profiles  # on: untouched
    assert use_sixty_mean(profiles, 0.0)[1].minutes.sixty_minutes is None  # off: back to start_minutes
    assert profiles[1].minutes.sixty_minutes == 88.0  # the input is not changed


def test_sixty_mean_is_on_by_default():
    from fpl.projection import Settings

    assert Settings().sixty_mean == 1.0

