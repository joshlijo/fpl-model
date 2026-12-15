"""Shared toy data for the tests (spec D15)."""
import numpy as np
from fpl.data import Player
from fpl.optimise import SQUAD, Problem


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

def _history(rows):
    """rows: (event, transfers, cost) -> entry history 'current' rows."""
    return [{"event": e, "event_transfers": t, "event_transfers_cost": c, "bank": 0} for e, t, c in rows]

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
