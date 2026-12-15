"""Spec D51: the plan-level replay."""
import copy

from test_core import _toy_season

from fpl.data import build_context
from fpl.projection import Settings
from fpl.replay import (
    FormProjection, form_projection, next_free_transfers, replay, weekly_points,
)

S = Settings(sims=300)


def test_form_projection_is_last_five_average_times_games():
    raw = copy.deepcopy(_toy_season())
    for row, pts in zip(raw["histories"][1], (2, 4, 6, 8, 10, 12)):
        row["total_points"] = pts
    for fid, away in ((200, 2), (201, 3)):  # team 1 plays twice in week 7; team 4 not at all
        raw["fixtures"].append({"id": fid, "event": 7, "team_h": 1, "team_a": away, "finished": False,
                                "team_h_score": None, "team_a_score": None})
    proj = form_projection(build_context(raw), [7, 8])
    assert proj.per_game[1] == 8.0  # mean of 4, 6, 8, 10, 12
    assert proj.mean(1, 7) == 16.0 and proj.mean(1, 8) == 0.0
    assert proj.mean(13, 7) == 0.0  # team 4's keeper: a blank week
    assert isinstance(proj, FormProjection) and proj.gws == [7, 8]


def test_next_free_transfers_follows_the_rule():
    assert next_free_transfers(1, 0, 0) == 2
    assert next_free_transfers(1, 1, 0) == 1
    assert next_free_transfers(2, 3, 1) == 1
    assert next_free_transfers(5, 0, 0) == 5


def test_weekly_points_double_the_captain_and_score_a_missing_row_as_zero():
    raw = {"histories": {1: [{"round": 4, "total_points": 5}], 2: [{"round": 4, "total_points": 3},
                                                                   {"round": 4, "total_points": 2}]}}
    assert weekly_points(raw, 4, [1, 2, 3], 1) == 15  # starters 5 + (3 + 2) + 0, captain adds 5 again
    assert weekly_points(raw, 4, [1, 2, 3], 9) == 10  # a captain with no row adds nothing


def _big_toy(rounds=8, next_gw=9):
    """Six teams, six players each (1 GK, 2 DEF, 2 MID, 1 FWD): enough for a legal squad."""
    teams = list(range(1, 7))
    fixtures, fid = [], 0
    ring = teams[:]
    for g in range(1, rounds + 1):
        for i in range(3):
            fid += 1
            home, away = (ring[i], ring[5 - i]) if g % 2 else (ring[5 - i], ring[i])
            fixtures.append({"id": fid, "event": g, "team_h": home, "team_a": away, "finished": True,
                             "team_h_score": (g + i) % 3, "team_a_score": (g * 2 + i) % 3})
        ring = [ring[0], ring[-1], *ring[1:-1]]
    layout = (1, 2, 2, 3, 3, 4)
    elements, histories, pid = [], {}, 0
    for team in teams:
        for position in layout:
            pid += 1
            elements.append({
                "id": pid, "web_name": f"p{pid}", "team": team, "element_type": position,
                "now_cost": 45 + 3 * position + pid % 4, "cost_change_start": 0, "status": "a",
                "chance_of_playing_next_round": None, "news": "", "selected_by_percent": "5.0",
                "penalties_order": None, "minutes": 500,
            })
            histories[pid] = [{
                "round": f["event"], "fixture": f["id"], "was_home": f["team_h"] == team,
                "minutes": 90, "starts": 1, "expected_goals": str(0.04 * position + 0.01 * (pid % 7)),
                "expected_assists": "0.1", "defensive_contribution": 8, "saves": 3 * (position == 1),
                "bps": 15, "yellow_cards": 0, "goals_scored": pid % 2 * (f["event"] % 2), "assists": 0,
                "clean_sheets": 0, "goals_conceded": 1, "value": 45 + 3 * position + pid % 4 + f["event"],
                "total_points": 2 + (pid + f["event"]) % 5, "selected": 1000, "bonus": 0, "red_cards": 0,
                "own_goals": 0, "penalties_missed": 0, "penalties_saved": 0,
                "transfers_balance": 0,
            } for f in fixtures if team in (f["team_h"], f["team_a"])]
    from test_core import BOOTSTRAP

    bootstrap = dict(BOOTSTRAP)
    bootstrap.update({
        "elements": elements, "teams": [{"id": t, "short_name": f"T{t}"} for t in teams],
        "events": [{"id": g, "is_next": g == next_gw, "deadline_time": f"2026-09-{g:02d}T10:00:00Z"}
                   for g in range(1, 20)],
        "total_players": 100_000,
    })
    return {"bootstrap": bootstrap, "fixtures": fixtures, "histories": histories}


def test_replayed_squad_stays_legal_and_within_budget_after_price_rises():
    raw = _big_toy()
    result = replay(raw, 4, 7, "model", S, horizon=2)
    pos = {e["id"]: e["element_type"] for e in raw["bootstrap"]["elements"]}
    club = {e["id"]: e["team"] for e in raw["bootstrap"]["elements"]}
    assert len(result.squads) == 4
    for squad in result.squads:
        assert len(squad) == len(set(squad)) == 15
        assert sorted(pos[p] for p in squad).count(1) == 2 and sorted(pos[p] for p in squad).count(2) == 5
        assert max(sum(club[p] == t for p in squad) for t in set(club.values())) <= 3
    assert all(bank >= -1e-6 for bank in result.banks)  # every price rises 0.1 a week


def test_form_manager_replays_too_and_net_counts_hits():
    raw = _big_toy()
    result = replay(raw, 4, 6, "form", S, horizon=2)
    assert result.gws == [4, 5, 6] and len(result.points) == 3
    assert result.net == sum(result.points) - 4 * sum(result.hits)
    assert result.optimal is True  # every solve was exact (a time-limited solve would say False)


def test_compare_replays_gives_the_mean_and_standard_error_of_the_weekly_difference():
    from fpl.replay import ReplayResult, compare_replays

    a = ReplayResult("a", points=[10, 20, 30], hits=[0, 1, 0], gws=[1, 2, 3])  # net 10, 16, 30
    b = ReplayResult("b", points=[8, 10, 20], hits=[0, 0, 0], gws=[1, 2, 3])  # net 8, 10, 20
    mean_diff, se = compare_replays(a, b)
    assert mean_diff == 6.0 and abs(se - (4.0 / 3 ** 0.5)) < 1e-9  # diffs 2, 6, 10: sd 4


def test_the_replay_trades_at_the_deadline_price_of_the_week_not_the_week_before():
    from fpl.replay import with_deadline_prices

    raw = _big_toy()
    ctx = build_context(raw, as_of_gw=5)
    row5 = next(h for h in raw["histories"][1] if h["round"] == 5)
    assert ctx.players[1].price == next(h for h in raw["histories"][1] if h["round"] == 4)["value"] / 10
    with_deadline_prices(ctx, raw, 5)
    assert ctx.players[1].price == row5["value"] / 10


def test_the_replay_makes_transfers_and_sells_risen_players():
    raw = _big_toy()
    result = replay(raw, 4, 8, "model", S, horizon=2)
    moved = [set(b) - set(a) for a, b in zip(result.squads, result.squads[1:])]
    assert any(moved)  # otherwise the selling-price logic is never exercised


def test_replay_with_the_simulated_bench_runs_and_keeps_squads_legal():
    raw = _big_toy()
    result = replay(raw, 4, 6, "model", S, horizon=2, simulated_bench=True)
    assert result.optimal and len(result.squads) == 3
    assert all(len(set(squad)) == 15 for squad in result.squads)
