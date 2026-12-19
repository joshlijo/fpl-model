"""Tests: players (split from test_core.py, spec D59)."""
from fpl.weights import recency_weight
from helpers import _toy_season, make_player


def test_start_chance_is_shrunk_towards_the_position_rate():
    """Spec D26: p_start = (weighted starts + k x base) / (weighted games + k)."""
    from types import SimpleNamespace

    from fpl.players import StartBase, minutes_model

    ctx = SimpleNamespace(as_of_gw=10)
    rows = lambda starts: [
        {"round": g, "starts": s, "minutes": 70 if s else 0} for g, s in zip((7, 8, 9), starts)
    ]
    w = sum(recency_weight(g, 10, 2.0) for g in (7, 8, 9))
    base = StartBase(rate=0.4, p_sixty=0.85, minutes=80.0)
    nailed = make_player(1, 3, 1, history=rows([1, 1, 1]))
    benched = make_player(2, 3, 1, history=rows([0, 0, 0]))
    assert minutes_model(ctx, nailed, 2.0).p_start == 1.0
    shrunk = minutes_model(ctx, nailed, 2.0, start_prior=0.5, start_base=base)
    assert abs(shrunk.p_start - (w + 0.2) / (w + 0.5)) < 1e-12
    assert shrunk.p_sixty_if_start == 1.0 and shrunk.start_minutes == 70  # own starts kept
    low = minutes_model(ctx, benched, 2.0, start_prior=0.5, start_base=base)
    assert abs(low.p_start - 0.2 / (w + 0.5)) < 1e-12
    # no starts of his own: a start looks like the position's starters (spec D26, revised)
    assert low.p_sixty_if_start == 0.85 and low.start_minutes == 80.0


def test_start_base_rates_use_only_rows_before_the_cutoff():
    from fpl.data import build_context
    from fpl.players import start_base_rates

    raw = _toy_season()
    for rows in raw["histories"].values():
        for row in rows:
            if row["round"] >= 5:
                row.update(starts=0, minutes=10)
    bases = start_base_rates(build_context(raw, as_of_gw=5))
    assert {pos: (b.rate, b.p_sixty, b.minutes) for pos, b in bases.items()} == {
        pos: (1.0, 1.0, 90.0) for pos in (1, 2, 3, 4)
    }


def test_defcon_prior_changes_only_the_defcon_shrinkage():
    """Spec D35 candidate 3: defcon gets its own prior weight; other rates keep prior_nineties."""
    from fpl.data import build_context
    from fpl.players import build_profiles

    ctx = build_context(_toy_season(), as_of_gw=7)
    base = build_profiles(ctx, 6.0, 2.0, 4.0, 0.5)
    light = build_profiles(ctx, 6.0, 2.0, 4.0, 0.5, defcon_prior=0.5)
    pid = next(p for p in base if base[p].nineties > 1)
    assert base[pid].rates["goal_share"] == light[pid].rates["goal_share"]
    assert build_profiles(ctx, 6.0, 2.0, 4.0, 0.5, defcon_prior=4.0)[pid].rates == base[pid].rates
    heavy = build_profiles(ctx, 6.0, 2.0, 4.0, 0.5, saves_prior=1e6)  # spec D35 candidate 6
    assert heavy[pid].rates["defcon"] == base[pid].rates["defcon"]
    assert heavy[pid].rates["goal_share"] == base[pid].rates["goal_share"]


def test_crowd_shifts_only_the_coming_weeks_start_chance():
    """Spec D42: heavy selling lowers the start chance, buying raises it, on the logit scale."""
    from fpl.players import crowd_flow, with_crowd

    assert crowd_flow(-500, 1500) == -0.25 and crowd_flow(10, 10) == 0.01  # owners floor 1,000
    from fpl.players import Minutes, Profile

    pid = 1
    profiles = {pid: Profile(make_player(pid, 3, team=1), {}, Minutes(0.6, 0.9, 85.0, 0.3, 20.0), 5.0)}
    base = profiles[pid].minutes.p_start
    down = with_crowd(profiles, {pid: -0.5}, 2.0)[pid].minutes.p_start
    up = with_crowd(profiles, {pid: 0.5}, 2.0)[pid].minutes.p_start
    assert down < base < up and profiles[pid].minutes.p_start == base  # originals untouched


def test_live_crowd_skips_players_with_injury_news():
    """Spec D42 (Joshua, 2 Dec 2026): flagged players' news isn't counted twice."""
    from fpl.players import live_crowd

    e = lambda i, status, news, tin, tout: {"id": i, "status": status, "news": news, "transfers_in_event": tin,
                                             "transfers_out_event": tout, "selected_by_percent": "10.0"}
    boot = {"total_players": 100_000, "elements": [e(1, "a", "", 0, 5000), e(2, "d", "Knock - 75%", 0, 5000),
                                                   e(3, "a", "Ankle - 75%", 0, 5000)]}
    flows = live_crowd(boot)
    assert set(flows) == {1} and abs(flows[1] - (-5000 / 15000)) < 1e-9


def test_a_player_whose_only_match_has_no_team_xg_gets_the_prior_not_a_huge_share():
    """Saliba, 4 Dec 2026: one 90 in a match missing from the team xG divided his xG by 1e-6
    (goal share 42,193) and made him the captain pick."""
    from fpl.data import build_context
    from fpl.players import build_profiles
    from fpl.projection import Settings

    raw = _toy_season()
    for f in raw["fixtures"]:
        if f["event"] == 6:
            f.update(finished=False)  # no result yet, so no team xG for the match
    raw["histories"][4] = [row for row in raw["histories"][4] if row["round"] == 6]
    settings = Settings()
    profiles = build_profiles(
        build_context(raw), settings.rate_half_life, settings.minutes_half_life,
        settings.prior_nineties, settings.start_prior,
    )
    assert profiles[4].rates["goal_share"] < 1.0
    assert profiles[4].rates["assist_share"] < 1.0
