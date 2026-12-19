"""Tests: state (split from test_core.py, spec D59)."""

from helpers import _history


def test_free_transfers_follow_the_season_history():
    """Spec F15/D27: +1 a week, at most 5, hits for the rest; a chip keeps what was held."""
    from fpl.state import free_transfers

    season = _history([
        (1, 0, 0), (2, 0, 0), (3, 2, 0), (4, 2, 4), (5, 1, 0), (6, 1, 0), (7, 1, 0),
        (8, 1, 0), (9, 1, 0), (10, 1, 0), (11, 2, 4), (12, 0, 0),
    ])
    chips = [{"name": "3xc", "event": 3}, {"name": "wildcard", "event": 12}]
    assert free_transfers(season, chips, next_gw=3) == 2  # GW2 rolled
    assert free_transfers(season, chips, next_gw=5) == 1  # GW4: 2 moves, one paid
    assert free_transfers(season, chips, next_gw=13) == 1  # matches Joshua's Transfers page

    banked = _history([(1, 0, 0), (2, 0, 0), (3, 0, 0), (4, 0, 0), (5, 0, 0)])
    assert free_transfers(banked, [], next_gw=6) == 5  # capped at 5
    assert free_transfers(banked, [{"name": "freehit", "event": 4}], next_gw=5) == 3  # held, no +1
    assert free_transfers(banked, [{"name": "freehit", "event": 4}], next_gw=6) == 4


def test_chips_left_respect_windows_and_use():
    from fpl.state import chips_kept, chips_left

    windows = [
        {"name": "wildcard", "start_event": 2, "stop_event": 19},
        {"name": "freehit", "start_event": 2, "stop_event": 19},
        {"name": "bboost", "start_event": 1, "stop_event": 19},
        {"name": "3xc", "start_event": 1, "stop_event": 19},
        {"name": "bboost", "start_event": 20, "stop_event": 38},
        {"name": "freehit", "start_event": 20, "stop_event": 38},
    ]
    used = [{"name": "3xc", "event": 3}, {"name": "wildcard", "event": 12}]
    left = chips_left(windows, used, gws=list(range(13, 21)))
    # second-half chips run past the horizon (GW20-38), so they're kept, not planned (D28)
    assert left == {"bboost": [set(range(13, 20))], "freehit": [set(range(13, 20))]}
    assert chips_kept(windows, used, gws=list(range(13, 21))) == ["bboost", "freehit"]
