"""Tests: teams (split from test_core.py, spec D59)."""
import copy

from fpl.weights import recency_weight
from helpers import _toy_season


def test_team_rows_score_ratings_fitted_before_each_week():
    """Spec D30: team-goal calibration rows use ratings from data before the week only."""
    import copy

    from fpl.backtest import team_week_rows
    from fpl.projection import Settings

    raw = _toy_season()
    rows = team_week_rows(raw, 5, Settings())
    assert len(rows) == 4  # 2 fixtures, 2 sides
    assert all(r.predicted > 0 and r.gw == 5 for r in rows)
    later = copy.deepcopy(raw)
    for f in later["fixtures"]:
        if f["event"] >= 5:
            f.update(team_h_score=9, team_a_score=9)
    again = team_week_rows(later, 5, Settings())
    assert [r.predicted for r in rows] == [r.predicted for r in again]
    assert [r.goals for r in again] == [9, 9, 9, 9]


def test_separate_attack_and_defence_ridges_shrink_each_side():
    """Spec D30 candidates: a bigger ridge on one side pulls only that side towards average."""
    from fpl.data import build_context
    from fpl.teams import fit_ratings

    ctx = build_context(_toy_season(), as_of_gw=7)
    base = fit_ratings(ctx, 8.0, 1.0, 0.7)
    attack_shrunk = fit_ratings(ctx, 8.0, 1.0, 0.7, attack_ridge=50.0)
    spread = lambda d: max(d.values()) - min(d.values())
    assert spread(attack_shrunk.attack) < spread(base.attack) / 2
    assert abs(spread(attack_shrunk.defence) - spread(base.defence)) < spread(base.defence) / 2


def test_goal_level_moves_the_league_rate_towards_actual_goals():
    """Spec D35 candidate 4: with goal_level 1 the recency-weighted mean fitted rate equals the
    weighted mean of actual goals (0: of the xG/goals blend); team strengths are unchanged."""
    from fpl.data import build_context
    from fpl.teams import fit_ratings
    from fpl.weights import recency_weight

    ctx = build_context(_toy_season(), as_of_gw=7)
    base = fit_ratings(ctx, 8.0, 1.0, 0.7)
    full = fit_ratings(ctx, 8.0, 1.0, 0.7, goal_level=1.0)
    assert base.attack == full.attack and base.defence == full.defence and base.home == full.home
    w_sum = rate_sum = goal_sum = 0.0
    for f in ctx.fixtures:
        if f.finished:
            w = recency_weight(f.gw, ctx.as_of_gw, 8.0)
            for team, opp, home, goals in ((f.home, f.away, True, f.home_goals), (f.away, f.home, False, f.away_goals)):
                w_sum += w
                rate_sum += w * full.expected_goals(team, opp, home)
                goal_sum += w * goals
    assert abs(rate_sum / w_sum - goal_sum / w_sum) < 1e-6


def test_ppg_weight_lifts_winning_teams_attack_using_only_past_results():
    """Spec D37: attack gets weight x (points per game - league mean) from games before the cutoff."""
    import copy

    from fpl.data import build_context
    from fpl.teams import fit_ratings

    raw = _toy_season()
    ctx = build_context(raw, as_of_gw=5)
    base = fit_ratings(ctx, 8.0, 1.0, 0.7)
    lifted = fit_ratings(ctx, 8.0, 1.0, 0.7, ppg_weight=0.2)
    moved = {t: lifted.attack[t] - base.attack[t] for t in base.attack}
    assert abs(sum(moved.values())) < 1e-9  # centred on the league mean
    assert lifted.defence == base.defence
    later = copy.deepcopy(raw)
    for f in later["fixtures"]:
        if f["event"] >= 5:
            f.update(team_h_score=9, team_a_score=0)
    again = fit_ratings(build_context(later, as_of_gw=5), 8.0, 1.0, 0.7, ppg_weight=0.2)
    assert again.attack == lifted.attack


# ---- Spec A8 D69 (code review S2-2) ----


def _without_fixture_rows(raw, fixture_id):
    out = copy.deepcopy(raw)
    for pid, rows in out["histories"].items():
        out["histories"][pid] = [r for r in rows if r["fixture"] != fixture_id]
    return out


def test_a_finished_side_with_no_xg_is_fitted_on_its_goals_and_counted():
    import pytest
    from fpl.data import build_context
    from fpl.teams import fit_ratings

    raw = _toy_season()
    fixture = next(f for f in raw["fixtures"] if f["event"] == 2)
    full = fit_ratings(build_context(raw, as_of_gw=7), 8.0, 1.0, 0.7)
    assert full.missing_xg == 0
    gone = fit_ratings(build_context(_without_fixture_rows(raw, fixture["id"]), as_of_gw=7), 8.0, 1.0, 0.7)
    assert gone.missing_xg == 2  # both sides of the fixture
    # Same fit as a fixture whose players' xG add up to the goals, not the old target of 0.3 x goals.
    same = copy.deepcopy(raw)
    goals = {fixture["team_h"]: fixture["team_h_score"], fixture["team_a"]: fixture["team_a_score"]}
    for rows in same["histories"].values():
        for r in rows:
            if r["fixture"] == fixture["id"]:
                team = fixture["team_h"] if r["was_home"] else fixture["team_a"]
                r["expected_goals"] = goals[team] / 4  # four players a side in the toy league
    equal = fit_ratings(build_context(same, as_of_gw=7), 8.0, 1.0, 0.7)
    assert equal.missing_xg == 0
    assert gone.mu == pytest.approx(equal.mu) and gone.attack == pytest.approx(equal.attack)
