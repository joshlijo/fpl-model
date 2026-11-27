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
                    "total_points": 2, "selected": 1000,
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
