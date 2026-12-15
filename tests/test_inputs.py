"""Tests: inputs (split from test_core.py, spec D59)."""
import numpy as np
from fpl.availability import availability
from fpl.budget import selling_price
from fpl.scoring import Scoring
from fpl.weights import recency_weight
from helpers import BOOTSTRAP, make_player


def test_selling_price_keeps_half_the_rise_rounded_down():
    assert selling_price(5.0, 5.3) == 5.1
    assert selling_price(15.5, 15.7) == 15.6
    assert selling_price(7.9, 8.3) == 8.1
    assert selling_price(6.0, 5.8) == 5.8  # a fall is passed on in full


def test_scoring_reads_api_table():
    s = Scoring.from_bootstrap(BOOTSTRAP)
    assert s.goal == {1: 10, 2: 6, 3: 5, 4: 4}
    assert s.clean_sheet[3] == 1 and s.conceded[2] == -1


def test_recency_weight_halves_each_half_life():
    assert recency_weight(12, 12, 6) == 1.0
    assert abs(recency_weight(6, 12, 6) - 0.5) < 1e-12


def test_availability_flags():
    gws = [12, 13, 14, 15]
    fit = make_player(1, 3, 1)
    assert availability(fit, gws, BOOTSTRAP) == {12: 1.0, 13: 1.0, 14: 1.0, 15: 1.0}
    doubt = make_player(2, 3, 1, status="d", chance_next=75)
    assert availability(doubt, gws, BOOTSTRAP)[12] == 0.75
    assert availability(doubt, gws, BOOTSTRAP)[13] == 1.0
    gone = make_player(3, 3, 1, status="u", chance_next=0)
    assert set(availability(gone, gws, BOOTSTRAP).values()) == {0.0}
    banned = make_player(4, 2, 1, status="s", chance_next=0, news="Suspended until 14 Dec")
    result = availability(banned, gws, BOOTSTRAP)
    assert result[12] == 0.0 and result[13] == 0.0 and result[14] == 1.0


def test_yellow_ban_risk_follows_the_five_by_nineteen_rule():
    """Spec D43: on 4 yellows with q per match, the ban falls in match k+1 with chance
    (1-q)^(k-1) q; nothing after the club's 19th match; 5+ yellows are left to the flags."""
    import math
    from types import SimpleNamespace

    from fpl.availability import yellow_ban_risk
    from fpl.data import Fixture
    from fpl.players import Minutes, Profile

    fixtures = [Fixture(i, gw, 1, 2, gw < 13, 0, 0) for i, gw in enumerate(range(1, 25))]
    ctx = SimpleNamespace(as_of_gw=13, fixtures=fixtures, players={},
                          team_matches_before=lambda t, gw: [f for f in fixtures if f.gw < gw])
    q = 1 - math.exp(-0.4)
    profiles = {}
    for pid, yellows in ((1, 4), (2, 5), (3, 1)):
        ctx.players[pid] = SimpleNamespace(team=1, history=[{"yellow_cards": yellows}])
        profiles[pid] = Profile(ctx.players[pid], {"yellows": 0.4}, Minutes(1.0, 1.0, 90.0, 0.0, 0.0), 10.0)
    risk = yellow_ban_risk(ctx, profiles, list(range(13, 25)))
    assert 2 not in risk  # 5+ already: left to the flags
    assert sum(risk[3].values()) < 0.25 < sum(risk[1].values())  # 1 yellow needs 4 more in 7 matches
    assert abs(risk[1][14] - q) < 1e-9 and abs(risk[1][15] - (1 - q) * q) < 1e-9
    assert max(risk[1]) == 20  # fifth yellow in match 19 (GW19) -> ban in GW20, nothing later


def test_penalty_taker_change_is_read_from_snapshots_and_moves_a_fading_share(tmp_path):
    """Spec D39: a change between daily snapshots moves the penalty share from old to new taker,
    scaled by the share of the old taker's weighted history from before the change."""
    import json
    from types import SimpleNamespace

    from fpl.players import Minutes, Profile
    from fpl.takers import PENALTY_SHARE, apply_taker_changes, taker_changes

    def snap(day, taker, gw):
        (tmp_path / day).mkdir()
        boot = {"events": [{"id": gw, "is_next": True}],
                "elements": [{"id": 1, "team": 5, "penalties_order": 1 if taker == 1 else 2},
                             {"id": 2, "team": 5, "penalties_order": 1 if taker == 2 else 2}]}
        (tmp_path / day / "bootstrap-static.json").write_text(json.dumps(boot))
    snap("2026-11-27", 1, 13)
    snap("2026-12-01", 2, 13)
    changes = taker_changes(tmp_path)
    assert changes == {5: (1, 2, 13)}
    assert taker_changes(tmp_path, until_day="2026-11-30") == {}

    history = [{"round": r, "minutes": 90} for r in range(1, 13)]
    ctx = SimpleNamespace(as_of_gw=13, players={1: SimpleNamespace(history=history)})
    prof = lambda pid, share: Profile(make_player(pid, 4, 5), {"goal_share": share}, Minutes(1, 1, 90, 0, 0), 10.0)
    moved = apply_taker_changes(ctx, {1: prof(1, 0.3), 2: prof(2, 0.1)}, changes, 6.0)
    assert abs(moved[1].rates["goal_share"] - (0.3 - PENALTY_SHARE)) < 1e-9  # all history before GW13
    assert abs(moved[2].rates["goal_share"] - (0.1 + PENALTY_SHARE)) < 1e-9
    later = apply_taker_changes(SimpleNamespace(as_of_gw=19, players={1: SimpleNamespace(
        history=history + [{"round": r, "minutes": 90} for r in range(13, 19)])}),
        {1: prof(1, 0.3), 2: prof(2, 0.1)}, changes, 6.0)
    assert 0 < 0.3 - later[1].rates["goal_share"] < PENALTY_SHARE  # fades as new weeks come in


def test_odds_inversion_recovers_expected_goals_and_blend_is_geometric():
    """Spec D45: market chances made from known expected goals give those goals back."""
    from fpl.odds import _pmf, implied_goals
    from fpl.teams import blend_odds

    for shape in (None, 20.0):
        ph, pa = _pmf(1.9, shape), _pmf(0.8, shape)
        grid = np.outer(ph, pa)
        totals = np.add.outer(np.arange(len(ph)), np.arange(len(pa)))
        home, away = implied_goals(np.tril(grid, -1).sum(), np.triu(grid, 1).sum(), grid[totals >= 3].sum(), shape)
        assert abs(home - 1.9) < 0.01 and abs(away - 0.8) < 0.01
    assert abs(blend_odds(1.0, 4.0, 0.5) - 2.0) < 1e-12 and blend_odds(1.3, 9.0, 0.0) == 1.3


def test_odds_rows_map_to_fpl_fixtures_and_unknown_names_fail():
    from fpl.odds import match_odds

    boot = {"teams": [{"id": 1, "name": "Spurs"}, {"id": 2, "name": "Man Utd"}]}
    fixtures = [{"id": 7, "team_h": 1, "team_a": 2}]
    row = {"Div": "E0", "HomeTeam": "Tottenham", "AwayTeam": "Man United", "AvgH": "2.0", "AvgD": "3.5",
           "AvgA": "3.8", "Avg>2.5": "1.8", "Avg<2.5": "2.0"}
    out = match_odds([row, {**row, "Div": "E1"}], boot, fixtures)
    assert set(out) == {7} and out[7][0] > out[7][1]
    try:
        match_odds([{**row, "HomeTeam": "Wrexham"}], boot, fixtures)
        assert False, "an unknown team must fail loudly"
    except ValueError:
        pass


def test_snapshot_saves_only_the_days_bootstrap_and_reports_whether_it_was_new(monkeypatch, tmp_path):
    """Spec D59: a daily snapshot needs no team id, so injury flags and penalty takers accumulate."""
    from fpl import api
    from fpl.__main__ import take_snapshot

    calls = []

    def fake_fetch(endpoint, day="", refresh=False, cache_name=""):
        calls.append((endpoint, day, refresh))
        return {"elements": [1, 2, 3]}

    monkeypatch.setattr(api, "DATA_DIR", tmp_path)
    monkeypatch.setattr("fpl.__main__.fetch_json", fake_fetch)
    (tmp_path / "2026-12-16").mkdir()
    (tmp_path / "2026-12-16" / "bootstrap-static.json").write_text("{}")
    assert take_snapshot("2026-12-16") == "already saved"
    assert take_snapshot("2026-12-17") == "saved 3 players"
    assert calls == [("bootstrap-static/", "2026-12-17", False)]
