"""Spec A8 D75: tooling for the retests, no model output change (code review S4-1, S4-3, S4-4, S4-9)."""
from argparse import Namespace

import pytest
from helpers import _toy_season

from fpl import __main__ as cli
from fpl import replay as replay_module
from fpl.backtest import Metrics, walk_forward
from fpl.projection import Settings


# ---- S4-3: --set casts to each setting's type and rejects seed --------------------------------------


def test_set_casts_sims_to_int_and_the_rest_to_float():
    assert cli.parse_setting("sims=500") == ("sims", 500) and isinstance(cli.parse_setting("sims=500")[1], int)
    assert cli.parse_setting("goals_shape=15") == ("goals_shape", 15.0)
    assert cli.parse_setting("defcon_prior=none") == ("defcon_prior", None)


def test_set_rejects_seed_and_unknown_names():
    with pytest.raises(SystemExit, match="seed"):
        cli.parse_setting("seed=3")
    with pytest.raises(SystemExit, match="nonsense"):
        cli.parse_setting("nonsense=1")
    with pytest.raises(SystemExit, match="name=value"):
        cli.parse_setting("goals_shape")


def test_compare_changes_use_the_same_parser():
    assert cli._changes(Namespace(set=["sims=200", "ridge=none"])) == {"sims": 200, "ridge": None}


# ---- S4-4: odds are converted with the goals_shape the run will use ---------------------------------


def test_odds_shape_follows_a_set_goals_shape():
    assert cli.effective_goals_shape(Namespace(set=["goals_shape=12"])) == 12.0
    assert cli.effective_goals_shape(Namespace(set=[])) == Settings.goals_shape


# ---- S4-1: the replay baseline uses the same simulated bench as the default plan -------------------


def test_replay_baseline_uses_the_default_simulated_bench(monkeypatch, capsys):
    calls = []

    class _Result:
        optimal, net = True, 0.0

        def weekly_net(self):
            return [0.0] * 10

    def fake_replay(raw, first, last, manager, settings, horizon=8, planner=None, simulated_bench=False):
        calls.append((settings, simulated_bench))
        return _Result()

    monkeypatch.setattr(replay_module, "replay", fake_replay)
    monkeypatch.setattr(replay_module, "compare_replays", lambda a, b: (0.0, 0.0))
    raw = _toy_season()
    raw["entry_history"] = {"current": []}
    args = Namespace(first=2, sims=Settings.sims, horizon=None, manager="model", set=["simulated_bench=0"])
    cli.run_replay(raw, args)
    changed, baseline = calls
    assert changed[1] is False and baseline[1] is True


# ---- S4-9: a week with no correlation cannot decide --tune ------------------------------------------


def test_nan_week_does_not_pick_a_value():
    nan = float("nan")
    scores = {
        2: {gw: Metrics(300, nan if gw == 4 else 0.39, 1.6, 0.0) for gw in range(4, 12)},
        1: {gw: Metrics(300, 0.40, 1.6, 0.0) for gw in range(4, 12)},
    }
    verdict = walk_forward("x", scores, default=1, check_weeks=[8, 9, 10, 11])
    assert verdict.best_overall == 1
    assert all(p == 1 for p in verdict.picks.values())
