"""Tests for the parts where a quiet bug gives a plausible wrong answer (spec D15)."""
import numpy as np

from fpl.availability import availability
from fpl.budget import selling_price
from fpl.data import Player
from fpl.optimise import CLUB_LIMIT, FORMATION, SQUAD, Problem, solve
from fpl.scoring import Scoring
from fpl.simulate import _allocate, add_bonus
from fpl.weights import recency_weight


def make_player(pid, position, team, price=5.0, **kw):
    defaults = dict(
        name=f"p{pid}", start_price=price, status="a", chance_next=None, news="",
        ownership=1.0, penalties_order=None,
    )
    defaults.update(kw)
    return Player(id=pid, team=team, position=position, price=price, **defaults)


BOOTSTRAP = {
    "events": [
        {"id": gw, "deadline_time": f"2026-12-{gw:02d}T18:30:00Z"} for gw in range(1, 20)
    ],
    "game_config": {
        "scoring": {
            "short_play": 1, "long_play": 2,
            "goals_scored": {"GKP": 10, "DEF": 6, "MID": 5, "FWD": 4},
            "assists": 3,
            "clean_sheets": {"GKP": 4, "DEF": 4, "MID": 1, "FWD": 0},
            "goals_conceded": {"GKP": -1, "DEF": -1, "MID": 0, "FWD": 0},
            "saves": 1,
            "defensive_contribution": {"GKP": 0, "DEF": 2, "MID": 2, "FWD": 2},
            "bonus": 1,
        }
    },
}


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


def test_allocate_hands_out_every_event():
    rng = np.random.default_rng(0)
    weights = np.array([[0.5] * 1000, [0.3] * 1000, [0.2] * 1000])
    events = rng.poisson(2.0, 1000)
    counts = _allocate(weights, events, rng)
    assert counts.shape == (2, 1000)
    assert (counts.sum(axis=0) <= events).all()
    share = counts[0].sum() / events.sum()
    assert 0.45 < share < 0.55


def test_bonus_goes_to_top_three_bps():
    points = [np.zeros((4, 1))]
    bps = [np.array([[30.0], [10.0], [20.0], [-np.inf]])]
    result = add_bonus(points, bps)
    assert result[:, 0].tolist() == [3.0, 1.0, 2.0, 0.0]


def _toy_problem(gws, **extra):
    players, ev, cost = [], {}, {}
    pid = 0
    for position, count in SQUAD.items():
        for i in range(count * 3):
            pid += 1
            team = pid % 10 + 1
            players.append(make_player(pid, position, team, price=4.0 + i * 0.5))
            for gw in gws:
                ev[pid, gw] = 1.0 + i * 0.4 + (0.3 if gw % 2 else 0)
            cost[pid] = 4.0 + i * 0.5
    return Problem(players=players, ev=ev, cost=cost, gws=gws, budget=100.0, **extra)


def test_optimiser_respects_squad_rules():
    gws = [12, 13, 14]
    problem = _toy_problem(gws)
    plan = solve(problem)
    by_id = {p.id: p for p in problem.players}
    for gw in gws:
        squad = plan.squads[gw]
        assert len(squad) == 15
        assert sum(problem.cost[p] for p in squad) <= problem.budget + 1e-6
        for position, count in SQUAD.items():
            assert sum(by_id[p].position == position for p in squad) == count
            low, high = FORMATION[position]
            assert low <= sum(by_id[p].position == position for p in plan.starters[gw]) <= high
        clubs = [by_id[p].team for p in squad]
        assert max(clubs.count(c) for c in set(clubs)) <= CLUB_LIMIT
        assert len(plan.starters[gw]) == 11 and plan.captain[gw] in plan.starters[gw]
    assert plan.bench_boost_gw in (None, 13, 14)  # never in the wildcard week


def test_optimiser_keeps_draft_when_asked():
    gws = [12, 13]
    problem = _toy_problem(gws)
    free = solve(problem)
    by_id = {p.id: p for p in problem.players}
    draft = list(free.squads[12])
    for position in (2, 3):  # swap one defender and one midfielder for a legal cheaper spare
        out = max((p for p in draft if by_id[p].position == position), key=lambda p: by_id[p].price)
        kept_clubs = [by_id[p].team for p in draft if p != out]
        spare = next(
            p
            for p in problem.players
            if p.position == position
            and p.id not in draft
            and p.price <= by_id[out].price
            and kept_clubs.count(p.team) < CLUB_LIMIT
        )
        draft[draft.index(out)] = spare.id
    plan = solve(_toy_problem(gws, keep=tuple(draft), keep_min=15))
    assert sorted(plan.squads[12]) == sorted(draft)
    assert plan.objective <= free.objective + 1e-6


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


def _toy_season(rounds=6, next_gw=7):
    """Four teams, four players each, a full set of history rows (enough to run project)."""
    rng = np.random.default_rng(3)
    pairs = [((1, 2), (3, 4)), ((1, 3), (2, 4)), ((1, 4), (2, 3))]
    fixtures, fid = [], 0
    for g in range(1, rounds + 1):
        for home, away in pairs[(g - 1) % 3]:
            fid += 1
            fixtures.append({
                "id": fid, "event": g, "team_h": home, "team_a": away, "finished": True,
                "team_h_score": int(rng.integers(0, 4)), "team_a_score": int(rng.integers(0, 3)),
            })
    elements, histories, pid = [], {}, 0
    for team in (1, 2, 3, 4):
        for position in (1, 2, 3, 4):
            pid += 1
            elements.append({
                "id": pid, "web_name": f"p{pid}", "team": team, "element_type": position,
                "now_cost": 50 + 5 * position, "cost_change_start": 0, "status": "a",
                "chance_of_playing_next_round": None, "news": "", "selected_by_percent": "5.0",
                "penalties_order": None, "minutes": 500,
            })
            rows = []
            for f in fixtures:
                if team not in (f["team_h"], f["team_a"]):
                    continue
                rows.append({
                    "round": f["event"], "fixture": f["id"], "was_home": f["team_h"] == team,
                    "minutes": 90, "starts": 1, "expected_goals": str(0.1 * position),
                    "expected_assists": "0.1", "defensive_contribution": 8, "saves": 3 * (position == 1),
                    "bps": 15, "yellow_cards": 0, "goals_scored": 0, "assists": 0,
                    "clean_sheets": 0, "goals_conceded": 1, "value": 45 + 5 * position + f["event"],
                    "total_points": 2, "selected": 1000, "bonus": 0, "red_cards": 0,
                    "own_goals": 0, "penalties_missed": 0, "penalties_saved": 0,
                })
            histories[pid] = rows
    bootstrap = dict(BOOTSTRAP)
    bootstrap.update({
        "elements": elements,
        "teams": [{"id": t, "short_name": f"T{t}"} for t in (1, 2, 3, 4)],
        "events": [{"id": g, "is_next": g == next_gw, "deadline_time": f"2026-09-{g:02d}T10:00:00Z"}
                   for g in range(1, 20)],
        "total_players": 100_000,
    })
    return {"bootstrap": bootstrap, "fixtures": fixtures, "histories": histories}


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


def test_predicted_sources_add_up_to_the_projection():
    from fpl.data import build_context
    from fpl.projection import Settings, project

    ctx = build_context(_toy_season(), as_of_gw=5)
    proj = project(ctx, [5], Settings(sims=2000), use_flags=False)
    assert proj.sources
    for key, parts in proj.sources.items():
        assert abs(sum(parts.values()) - proj.summaries[key].mean) < 1e-9
        assert parts["bonus"] >= 0


# ---- A5: team state and the normal-week planner (D27-D29) ----------------------------


def _history(rows):
    """rows: (event, transfers, cost) -> entry history 'current' rows."""
    return [{"event": e, "event_transfers": t, "event_transfers_cost": c, "bank": 0} for e, t, c in rows]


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


def _toy_normal(gws, start_ev=1.0, others_ev=None):
    """15 owned players plus 15 better spares; ev per (pid, gw)."""
    players, ev, cost, pid = [], {}, {}, 0
    owned = []
    for group in ("owned", "spare"):
        for position, count in SQUAD.items():
            for i in range(count):
                pid += 1
                players.append(make_player(pid, position, team=pid, price=5.0))
                cost[pid] = 5.0
                for gw in gws:
                    if group == "owned":
                        ev[pid, gw] = start_ev
                    else:
                        ev[pid, gw] = (others_ev or {}).get(gw, 0.5)
                if group == "owned":
                    owned.append(pid)
    return players, ev, cost, tuple(owned)


def test_first_week_uses_free_transfers_and_charges_hits():
    gws = [13, 14]
    players, ev, cost, owned = _toy_normal(gws, start_ev=1.0, others_ev={13: 9.0, 14: 9.0})
    problem = Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0,
                      start_squad=owned, free_transfers=1, chip_windows={})
    plan = solve(problem)
    outs, ins = plan.transfers[13]
    assert len(ins) == len(outs) >= 2  # gains of ~8 a week beat a 4-point hit
    assert plan.hits[13] == len(ins) - 1  # one was free
    roll = solve(Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0,
                         start_squad=owned, free_transfers=1, chip_windows={}, no_moves=(13,)))
    assert roll.transfers[13] == ([], []) and roll.hits[13] == 0


def test_free_hit_squad_reverts_and_never_shares_a_week_with_bench_boost():
    gws = [13, 14, 15]
    players, ev, cost, owned = _toy_normal(gws, start_ev=2.0, others_ev={13: 9.0, 14: 0.1, 15: 0.1})
    windows = {"freehit": [set(gws)], "bboost": [set(gws)]}
    plan = solve(Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0,
                         start_squad=owned, free_transfers=1, chip_windows=windows))
    assert plan.free_hit_gw == 13
    assert set(plan.scoring_squads[13]).isdisjoint(owned)  # a whole new team for one week
    assert sorted(plan.squads[13]) == sorted(owned)  # the real squad is untouched
    assert sorted(plan.squads[14]) == sorted(owned) and plan.transfers[13] == ([], [])
    assert plan.bench_boost_gw in (14, 15)
    forced = solve(Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0,
                           start_squad=owned, free_transfers=1, chip_windows=windows,
                           force_chips={13: "bboost"}))
    assert forced.bench_boost_gw == 13 and forced.free_hit_gw != 13


def test_chips_stay_inside_their_windows():
    gws = [18, 19, 20]
    players, ev, cost, owned = _toy_normal(gws, start_ev=2.0, others_ev={18: 0.1, 19: 0.1, 20: 0.1})
    plan = solve(Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0, start_squad=owned,
                         free_transfers=1, chip_windows={"bboost": [{20}], "freehit": []}))
    assert plan.bench_boost_gw == 20 and plan.free_hit_gw is None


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


def test_roll_means_no_transfers_and_no_chip_and_plans_report_optimality():
    gws = [13, 14]
    players, ev, cost, owned = _toy_normal(gws, start_ev=2.0, others_ev={13: 9.0, 14: 0.1})
    windows = {"freehit": [set(gws)], "bboost": [set(gws)]}
    roll = solve(Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0, start_squad=owned,
                         free_transfers=1, chip_windows=windows, no_moves=(13,), no_chips=(13,)))
    assert roll.chip(13) == "" and roll.transfers[13] == ([], [])
    assert roll.optimal


def test_free_hit_week_is_found_by_trying_each_week():
    """Spec D28 (revised): one solve per Free Hit week, keep the best."""
    from fpl.optimise import solve_best_free_hit

    gws = [13, 14, 15]
    players, ev, cost, owned = _toy_normal(gws, start_ev=2.0, others_ev={13: 0.1, 14: 9.0, 15: 3.0})
    problem = Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0, start_squad=owned,
                      free_transfers=1, chip_windows={"freehit": [set(gws)], "bboost": []})
    plan, options = solve_best_free_hit(problem, workers=1)
    assert plan.free_hit_gw == 14
    assert set(options) == {None, 13, 14, 15}
    assert options[14] == max(options.values()) == plan.objective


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


def test_compare_reports_the_a5_bar_measures():
    from fpl.backtest import compare_settings
    from fpl.projection import Settings

    out = compare_settings(_toy_season(), [5, 6], Settings(sims=500), {"attack_ridge": 8.0}, seeds=(12,))
    assert {"corr", "mae", "corr_change", "mae_change", "mse_change", "slope", "team_slope", "assists"} <= set(out)


def test_assist_position_factor_uses_only_data_before_the_cutoff():
    """Spec D31 candidate C1: FPL assists per xA by position, relative to all positions."""
    import copy

    from fpl.data import build_context
    from fpl.simulate import assist_position_factor

    raw = copy.deepcopy(_toy_season())
    for pid, rows in raw["histories"].items():
        for row in rows:
            row["assists"] = 1 if (pid - 1) % 4 == 3 and row["round"] < 5 else 0  # only forwards
            if row["round"] >= 5:
                row["assists"] = 5  # later rows must not count
    factor = assist_position_factor(build_context(raw, as_of_gw=5))
    assert factor[4] > factor[3] and factor[4] > factor[2]


def test_assist_factor_moves_assists_towards_forwards():
    """Spec D31: with the position factor, forwards get a bigger share of assists."""
    import copy

    from fpl.data import build_context
    from fpl.projection import Settings, project

    raw = copy.deepcopy(_toy_season())
    for pid, rows in raw["histories"].items():
        for row in rows:
            row["assists"] = 1 if (pid - 1) % 4 == 3 else 0  # forwards out-earn their xA
    ctx = build_context(raw, as_of_gw=5)
    fwd = [pid for pid, p in ctx.players.items() if p.position == 4]
    assists = lambda proj: sum(proj.sources[pid, 5]["assists"] for pid in fwd)
    off = project(ctx, [5], Settings(sims=4000, assist_position_factor=0.0), use_flags=False)
    on = project(ctx, [5], Settings(sims=4000), use_flags=False)
    assert assists(on) > 1.5 * assists(off)


def test_free_hit_search_skips_the_wildcard_week():
    """No other chip in a wildcard week, so the Free Hit search mustn't force one there."""
    from fpl.optimise import free_hit_options, solve_best_free_hit

    gws = [12, 13]
    problem = _toy_problem(gws, chip_windows={"freehit": [set(gws)], "bboost": [set(gws)]})
    assert free_hit_options(problem) == [None, 13]
    plan, _ = solve_best_free_hit(problem, workers=1)
    assert 12 not in plan.free_hit_gws + plan.bench_boost_gws


def test_negative_binomial_goals_keep_the_mean_and_widen_the_spread():
    """Spec D35 candidate 1: same mean as Poisson, more zeros, P(0) matches the formula."""
    from fpl.teams import draw_goals, p_zero

    rng = np.random.default_rng(3)
    lam = np.array([1.4])
    poisson = draw_goals(lam, None, rng, 200_000)[0]
    nb = draw_goals(lam, 4.0, rng, 200_000)[0]
    assert abs(poisson.mean() - 1.4) < 0.02 and abs(nb.mean() - 1.4) < 0.02
    assert nb.var() > poisson.var() + 0.3  # NB variance = mean + mean^2 / shape = 1.89
    assert abs((poisson == 0).mean() - p_zero(1.4, None)) < 0.005
    assert abs((nb == 0).mean() - p_zero(1.4, 4.0)) < 0.005
    assert p_zero(1.4, 4.0) > p_zero(1.4, None)


def test_compare_reports_the_d35_measures():
    from fpl.backtest import compare_settings
    from fpl.projection import Settings

    out = compare_settings(_toy_season(), [5, 6], Settings(sims=500), {"goals_shape": 4.0}, seeds=(12,))
    assert {"cs", "defcon", "saves", "p_zero", "goals", "team_parts"} <= set(out)
    assert set(out["cs"]) == {"GKP", "DEF"}
    assert len(out["p_zero"]) == 2 and len(out["goals"]) == 2  # predicted, actual


def test_defcon_shape_adds_hits_above_the_mean_and_scale_moves_the_level():
    """Spec D35 candidate 3: an NB defcon count with the same mean gives more threshold hits when
    the threshold is above the mean; the scale multiplies the rate."""
    from fpl.simulate import draw_counts

    rng = np.random.default_rng(5)
    rate = np.full((1, 1), 7.5)
    frac = np.ones((1, 200_000))
    poisson = draw_counts(rate * frac, None, rng)
    nb = draw_counts(rate * frac, 15.0, rng)
    assert abs(poisson.mean() - 7.5) < 0.03 and abs(nb.mean() - 7.5) < 0.03
    assert (nb >= 10).mean() > (poisson >= 10).mean() + 0.01


def test_bias_gate_fails_only_when_a_position_moves_away_from_zero_by_more_than_one_se():
    """Spec D34 (revised 1 Dec 2026): MAE is replaced by a bias gate for A6."""
    from fpl.backtest import bias_gate

    before = {"GKP": (-0.30, 0.20), "DEF": (-0.05, 0.08)}
    assert bias_gate(before, {"GKP": (-0.05, 0.2), "DEF": (0.02, 0.08)})  # |0.02| - |0.05| < 0
    assert bias_gate(before, {"GKP": (0.10, 0.2), "DEF": (0.12, 0.08)})  # DEF 0.12 - 0.05 = 0.07 < 0.08
    assert not bias_gate(before, {"GKP": (0.10, 0.2), "DEF": (0.15, 0.08)})  # DEF 0.10 > 0.08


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


def test_other_share_gives_players_everything_but_a_fixed_share():
    """Spec D35 candidate 4: with other_share set, a missing starter's share goes to the players
    on the pitch, and 'someone else' gets the fixed share."""
    from fpl.simulate import goal_weights

    w = np.array([[0.5, 0.0], [0.3, 0.3]])  # player 1 missing in sim 2
    out = goal_weights(w, 0.04)
    assert np.allclose(out.sum(axis=0), 1.0)
    assert np.allclose(out[-1], 0.04)
    assert np.isclose(out[1, 1], 0.96)
    old = goal_weights(w, None)  # today's rule: other = max(0.05, 1 - sum)
    assert np.isclose(old[-1, 1], 0.7)


def test_measured_own_goal_share_uses_only_games_before_the_cutoff():
    """Spec D35 candidate 4: the walk-forward own-goal share ignores later games."""
    import copy

    from fpl.data import build_context
    from fpl.simulate import own_goal_share

    raw = _toy_season()
    share = own_goal_share(build_context(raw, as_of_gw=5))
    later = copy.deepcopy(raw)
    for rows in later["histories"].values():
        for h in rows:
            if h["round"] >= 5:
                h["own_goals"] = 3
    assert own_goal_share(build_context(later, as_of_gw=5)) == share
    assert 0.0 <= share <= 1.0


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


def test_field_ownership_is_the_mean_multiplier_and_skips_missing_managers():
    """Spec D22: bench 0, starter 1, captain 2, triple captain 3; managers without picks skipped."""
    from fpl.field import as_picked, effective_ownership

    pick = lambda e, m, c=False: {"element": e, "multiplier": m, "is_captain": c, "is_vice_captain": False}
    a = {"picks": [pick(1, 2, True), pick(2, 1), pick(3, 0)], "active_chip": None}
    b = {"picks": [pick(1, 3, True), pick(3, 1)], "active_chip": "3xc"}
    eo = effective_ownership([a, b, None])
    assert eo == {1: 2.5, 2: 0.5, 3: 0.5}
    assert as_picked({1: 2, 2: 1}, {1: 5.0, 2: 1.0, 3: 9.0}) == 11.0


def test_field_coverage_rows_measure_manager_minus_field():
    """Spec D23: predicted mean and 10-90% range of (manager - field) on the same simulations."""
    from fpl.field import coverage_rows

    rng = np.random.default_rng(1)
    samples = {1: rng.normal(5, 2, 20_000), 2: rng.normal(3, 1, 20_000)}
    rows = coverage_rows([{1: 2}], {1: 1.0, 2: 1.0}, samples, {1: 6.0, 2: 2.0})
    actual, mean_, lo, hi = rows[0]
    assert actual == 12.0 - 8.0
    assert abs(mean_ - (10 - 8)) < 0.1 and lo < mean_ < hi


def test_field_pages_sit_in_the_band_and_are_redrawn_each_week():
    from fpl.field import BAND, PAGE_SIZE, PAGES, sample_pages

    pages = sample_pages(2_500_000, 13)
    assert len(pages) == PAGES == len(set(pages))
    assert all(2_500_000 * BAND[0] / PAGE_SIZE - 1 <= p <= 2_500_000 * BAND[1] / PAGE_SIZE for p in pages)
    assert sample_pages(2_500_000, 13) == pages and sample_pages(2_500_000, 14) != pages


def test_field_multipliers_undo_auto_subs_and_the_vice_captain_switch():
    """The API reports picks after auto-subs; the field must use them as the manager made them."""
    from fpl.field import multipliers

    pick = lambda e, m, c=False, v=False: {"element": e, "multiplier": m, "is_captain": c, "is_vice_captain": v}
    # 165 (captain) didn't play: 236 came on, the vice 411 took the armband.
    after = {
        "picks": [pick(411, 2, v=True), pick(236, 1), pick(165, 0, c=True), pick(7, 1), pick(9, 0)],
        "automatic_subs": [{"element_in": 236, "element_out": 165}],
    }
    assert multipliers(after) == {411: 1, 165: 2, 7: 1}
    tc = {"picks": [pick(1, 3, c=True), pick(2, 1, v=True), pick(3, 0)], "automatic_subs": [], "active_chip": "3xc"}
    assert multipliers(tc) == {1: 3, 2: 1}
    # Captain and vice both blank: the API shows no armband; as picked the captain had it.
    blank = {"picks": [pick(1, 0, c=True), pick(2, 0, v=True), pick(3, 1)], "automatic_subs": [], "active_chip": None}
    assert multipliers(blank) == {1: 2, 3: 1}
    bb = {"picks": [pick(1, 2, c=True), pick(2, 1), pick(3, 0)], "automatic_subs": [], "active_chip": "bboost"}
    assert multipliers(bb) == {1: 2, 2: 1, 3: 1}


def test_risk_setting_shields_or_chases_the_field_captain_and_keeps_the_score_in_points():
    """Spec D24: with equal expected points, risk > 0 matches the field's captain, risk < 0 avoids
    it, and the reported objective is expected points (the penalty is kept apart)."""
    gws = [13]
    players, ev, cost, owned = _toy_normal(gws, start_ev=2.0, others_ev={13: 0.1})
    base = dict(players=players, ev=ev, cost=cost, gws=gws, budget=75.0, start_squad=owned,
                free_transfers=1, chip_windows={}, no_moves=(13,),
                field_eo={5: 2.0}, variance={p.id: 9.0 for p in players})
    plain = solve(Problem(**base))
    shield = solve(Problem(**base, risk=0.1))
    chase = solve(Problem(**base, risk=-0.1))
    assert shield.captain[13] == 5 and chase.captain[13] != 5
    assert abs(shield.objective - plain.objective) < 1e-6 and abs(chase.objective - plain.objective) < 1e-6
    assert shield.risk_penalty / 0.1 < chase.risk_penalty / -0.1  # variance v field: 54 v 126


def test_defcon_rises_under_pressure_and_with_less_of_the_ball():
    """Spec D44: a defender's defcon hits rise with the opponent's expected goals (pressure > 0)
    and fall with his own team's (own < 0); both 0 leaves today's model."""
    from fpl.data import Player
    from fpl.players import Minutes, Profile
    from fpl.scoring import Scoring
    from fpl.simulate import League, simulate_side

    player = make_player(1, 2, team=1)
    rates = dict(goal_share=0.0, assist_share=0.0, defcon=9.0, saves=0.0, bps_base=0.0, yellows=0.0)
    prof = Profile(player, rates, Minutes(1.0, 1.0, 90.0, 0.0, 0.0), 10.0)
    scoring = Scoring.from_bootstrap(BOOTSTRAP)
    zeros = np.zeros(20_000, dtype=int)

    def hits(lam_against, lam_for, pressure, own):
        league = League(1.4, 0.7, None, None, 1.0, None, pressure, own)
        rng = np.random.default_rng(3)
        _, _, means = simulate_side(([prof], [1.0]), zeros, zeros, lam_against, league, scoring, rng,
                                    20_000, lam_for=lam_for)
        return means["defcon"][0]

    assert hits(2.0, 1.4, 0.0, 0.0) == hits(1.4, 1.4, 0.0, 0.0)
    assert hits(2.0, 1.4, 0.2, 0.0) > hits(1.4, 1.4, 0.2, 0.0) + 0.05
    assert hits(1.4, 0.8, 0.0, -0.17) > hits(1.4, 2.0, 0.0, -0.17) + 0.05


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


def test_a_match_with_a_provisional_result_counts_as_played():
    """FPL keeps `finished` False until bonus is confirmed; the score and xG are already real."""
    from fpl.data import build_context

    raw = _toy_season()
    for f in raw["fixtures"]:
        if f["event"] == 6:
            f.update(finished=False, finished_provisional=True)
    ctx = build_context(raw)
    assert all(f.finished for f in ctx.fixtures if f.gw == 6)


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


def test_bench_boost_uplift_is_what_the_four_benched_players_add():
    """The bench's expected points in a Bench Boost week: all 15 minus the best legal XI."""
    from fpl.optimise import Plan, bench_uplift

    gws = [14]
    players, ev, cost, owned = _toy_normal(gws)
    values = [5, 1] + [4, 4, 4, 2, 1] + [4, 4, 3, 2, 1] + [4, 3, 1]  # GKP, DEF, MID, FWD
    for pid, value in zip(owned, values):
        ev[pid, 14] = float(value)
    problem = Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0)
    plan = Plan(objective=0.0, squads={14: list(owned)}, bench_boost_gws=[14])
    # best XI keeps GK 5, DEF 4,4,4,2, MID 4,4,3,2, FWD 4,3; the bench is GK 1, DEF 1, MID 1, FWD 1
    assert bench_uplift(plan, problem) == 4.0
    assert bench_uplift(Plan(objective=0.0, squads={14: list(owned)}), problem) is None


def test_bench_boost_timing_prices_each_week_and_shows_what_the_bench_adds():
    from fpl.optimise import bench_boost_timing

    gws = [13, 14, 15]
    players, ev, cost, owned = _toy_normal(gws, start_ev=1.0, others_ev={13: 0.1, 14: 0.1, 15: 0.1})
    for pid in owned:
        ev[pid, 14] = 5.0  # a week when even the four benched players are worth 5 each
    problem = Problem(players=players, ev=ev, cost=cost, gws=gws, budget=75.0, start_squad=owned,
                      free_transfers=1, chip_windows={"bboost": [set(gws)], "freehit": []})
    timing = bench_boost_timing(problem, workers=1)
    assert set(timing) == {None, 13, 14, 15}
    assert max(timing, key=lambda week: timing[week][0]) == 14
    assert timing[None][1] is None
    assert np.isclose(timing[14][1], 20.0)
    assert np.isclose(timing[13][1], 4.0)


def test_bench_boost_table_marks_the_best_week_and_skips_when_there_is_nothing_to_compare():
    from fpl.planner import Scenarios
    from fpl.report import bench_boost_lines

    sc = Scenarios(best=None, bench_boost_scores={None: (10.0, None), 14: (12.0, 20.0), 16: (11.5, 15.0)})
    text = "\n".join(bench_boost_lines(sc))
    assert "## Bench Boost timing" in text
    assert "| GW14 | 12.0 | +0.0 | 20.0 |" in text
    assert "| GW16 | 11.5 | -0.5 | 15.0 |" in text
    assert "| none | 10.0 | -2.0 | – |" in text
    assert bench_boost_lines(Scenarios(best=None, bench_boost_scores={None: (10.0, None)})) == []
    assert bench_boost_lines(Scenarios(best=None)) == []
