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
