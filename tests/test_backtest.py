"""Tests: backtest (split from test_core.py, spec D59)."""
from fpl.scoring import Scoring
from helpers import BOOTSTRAP, _toy_season


def test_context_never_sees_the_future():
    from fpl.data import build_context

    element = {
        "id": 1, "web_name": "p1", "team": 1, "element_type": 4, "now_cost": 60,
        "cost_change_start": 0, "status": "a", "chance_of_playing_next_round": None,
        "news": "", "selected_by_percent": "1.0", "penalties_order": None, "minutes": 180,
    }
    raw = {
        "bootstrap": {
            "elements": [element],
            "teams": [{"id": 1, "short_name": "AAA"}, {"id": 2, "short_name": "BBB"}],
            "events": [{"id": 12, "is_next": True}],
        },
        "fixtures": [
            {"id": g, "event": g, "team_h": 1, "team_a": 2, "finished": True,
             "team_h_score": 1, "team_a_score": 0}
            for g in (9, 10, 11)
        ],
        "histories": {1: [{"round": g, "fixture": g} for g in (9, 10, 11)]},
    }
    ctx = build_context(raw, as_of_gw=10)
    assert [h["round"] for h in ctx.players[1].history] == [9]
    assert [f.gw for f in ctx.fixtures if f.finished] == [9]


def test_backtest_projection_ignores_everything_from_the_cutoff_on():
    """Spec D19: rows from the cutoff on, and today's prices, flags and teams, change nothing."""
    import copy

    from fpl.data import build_context
    from fpl.projection import Settings, project

    raw = _toy_season()
    cutoff = 5
    ctx = build_context(raw, as_of_gw=cutoff)
    # price and team come from the last row before the cutoff, not from today
    assert ctx.players[3].price == raw["histories"][3][cutoff - 2]["value"] / 10
    before = project(ctx, [cutoff], Settings(sims=2000), use_flags=False)

    future = copy.deepcopy(raw)
    for rows in future["histories"].values():
        for row in rows:
            if row["round"] >= cutoff:
                row.update(expected_goals="2.5", goals_scored=3, bps=80, minutes=10, total_points=20)
    for e in future["bootstrap"]["elements"]:
        e.update(now_cost=e["now_cost"] + 30, status="i", chance_of_playing_next_round=0,
                 team=5 - e["team"], selected_by_percent="60.0")
    for f in future["fixtures"]:
        if f["event"] >= cutoff:
            f.update(team_h_score=7, team_a_score=7)
    after = project(build_context(future, as_of_gw=cutoff), [cutoff], Settings(sims=2000), use_flags=False)

    assert before.summaries.keys() == after.summaries.keys()
    for key, summary in before.summaries.items():
        assert summary.mean == after.summaries[key].mean


def test_walk_forward_keeps_only_changes_that_beat_noise():
    """Spec D17: pick on earlier weeks, score on the check week, keep only gains above 1 se."""
    from fpl.backtest import Metrics, walk_forward

    def weeks(corrs, mae=1.5):
        return {gw: Metrics(300, c, mae, 0.0) for gw, c in zip(range(4, 12), corrs)}

    steady = {  # value 2 is better every week by about 0.02
        1: weeks([0.40] * 8),
        2: weeks([0.42, 0.43, 0.42, 0.41, 0.42, 0.43, 0.42, 0.42]),
    }
    verdict = walk_forward("x", steady, default=1, check_weeks=[8, 9, 10, 11])
    assert verdict.picks == {8: 2, 9: 2, 10: 2, 11: 2}
    assert verdict.keep and verdict.best_overall == 2

    noisy = {  # value 2 wins early, then swings either side of the default
        1: weeks([0.40] * 8),
        2: weeks([0.45, 0.45, 0.45, 0.45, 0.30, 0.47, 0.33, 0.46]),
    }
    assert not walk_forward("x", noisy, default=1, check_weeks=[8, 9, 10, 11]).keep

    worse_error = {  # better ranking but clearly worse mean error
        1: weeks([0.40] * 8, mae=1.5),
        2: {gw: Metrics(300, 0.42 + 0.001 * gw, 1.6 + 0.001 * gw, 0.0) for gw in range(4, 12)},
    }
    assert not walk_forward("x", worse_error, default=1, check_weeks=[8, 9, 10, 11]).keep


def test_actual_sources_add_up_to_total_points():
    """Spec D20/D25: the actual split must reconcile with FPL's own total."""
    from fpl.backtest import actual_sources

    scoring = Scoring.from_bootstrap(BOOTSTRAP)
    row = {
        "minutes": 90, "goals_scored": 1, "assists": 2, "bonus": 3, "clean_sheets": 1,
        "goals_conceded": 3, "saves": 0, "defensive_contribution": 11, "yellow_cards": 1,
        "red_cards": 0, "own_goals": 1, "penalties_missed": 0, "penalties_saved": 0,
    }
    # DEF: 2 + 6 + 6 + 3 + 4 - 1 (3 conceded) + 2 (defcon 11 >= 10) - 1 - 2 = 19
    parts = actual_sources(row, 2, scoring)
    assert sum(parts.values()) == 19
    assert parts["defcon"] == 2 and parts["cards_other"] == -3


def test_compare_reports_the_a5_bar_measures():
    from fpl.backtest import compare_settings
    from fpl.projection import Settings

    out = compare_settings(_toy_season(), [5, 6], Settings(sims=500), {"attack_ridge": 8.0}, seeds=(12,))
    assert {"corr", "mae", "corr_change", "mae_change", "mse_change", "slope", "team_slope", "assists"} <= set(out)


def test_compare_reports_the_d35_measures():
    from fpl.backtest import compare_settings
    from fpl.projection import Settings

    out = compare_settings(_toy_season(), [5, 6], Settings(sims=500), {"goals_shape": 4.0}, seeds=(12,))
    assert {"cs", "defcon", "saves", "p_zero", "goals", "team_parts"} <= set(out)
    assert set(out["cs"]) == {"GKP", "DEF"}
    assert len(out["p_zero"]) == 2 and len(out["goals"]) == 2  # predicted, actual


def test_bias_gate_fails_only_when_a_position_moves_away_from_zero_by_more_than_one_se():
    """Spec D34 (revised 1 Dec 2026): MAE is replaced by a bias gate for A6."""
    from fpl.backtest import bias_gate

    before = {"GKP": (-0.30, 0.20), "DEF": (-0.05, 0.08)}
    assert bias_gate(before, {"GKP": (-0.05, 0.2), "DEF": (0.02, 0.08)})  # |0.02| - |0.05| < 0
    assert bias_gate(before, {"GKP": (0.10, 0.2), "DEF": (0.12, 0.08)})  # DEF 0.12 - 0.05 = 0.07 < 0.08
    assert not bias_gate(before, {"GKP": (0.10, 0.2), "DEF": (0.15, 0.08)})  # DEF 0.10 > 0.08


def test_a_match_with_a_provisional_result_counts_as_played():
    """FPL keeps `finished` False until bonus is confirmed; the score and xG are already real."""
    from fpl.data import build_context

    raw = _toy_season()
    for f in raw["fixtures"]:
        if f["event"] == 6:
            f.update(finished=False, finished_provisional=True)
    ctx = build_context(raw)
    assert all(f.finished for f in ctx.fixtures if f.gw == 6)


def test_the_results_file_lists_every_projection_setting():
    """Spec D59 (review R14): the settings table was a hand-kept list that fell behind adoptions."""
    import dataclasses

    from fpl.backtest import settings_table
    from fpl.projection import Settings

    text = "\n".join(settings_table(Settings()))
    for field in dataclasses.fields(Settings):
        if field.name != "simulated_bench":  # a planner choice, not a projection setting
            assert f"`{field.name}`" in text, field.name
    assert "simulated_bench" not in text
