"""Turn raw API JSON into the plain structures the model uses."""
from dataclasses import dataclass, field


@dataclass
class Player:
    id: int
    name: str
    team: int
    position: int  # 1 GKP, 2 DEF, 3 MID, 4 FWD
    price: float  # current price in £m
    start_price: float
    status: str
    chance_next: object  # int percentage or None
    news: str
    ownership: float  # selected_by_percent
    penalties_order: object
    history: list = field(default_factory=list)  # games before the cutoff, oldest first
    raw: dict = field(default_factory=dict)


@dataclass
class Fixture:
    id: int
    gw: int
    home: int
    away: int
    finished: bool
    home_goals: object
    away_goals: object


@dataclass
class Context:
    as_of_gw: int  # first gameweek being predicted; only data before it is used
    players: dict
    teams: dict  # id -> short name
    fixtures: list
    bootstrap: dict

    def fixtures_in(self, gw: int) -> list:
        return [f for f in self.fixtures if f.gw == gw]

    def team_matches_before(self, team: int, gw: int) -> list:
        return [
            f for f in self.fixtures if f.gw is not None and f.gw < gw and team in (f.home, f.away)
        ]


def next_gw(bootstrap: dict) -> int:
    return next(e["id"] for e in bootstrap["events"] if e["is_next"])


def build_context(raw: dict, as_of_gw: int = 0) -> Context:
    bootstrap = raw["bootstrap"]
    as_of = as_of_gw or next_gw(bootstrap)
    players = {}
    for e in bootstrap["elements"]:
        history = [h for h in raw["histories"].get(e["id"], []) if h["round"] < as_of]
        players[e["id"]] = Player(
            id=e["id"],
            name=e["web_name"],
            team=e["team"],
            position=e["element_type"],
            price=e["now_cost"] / 10,
            start_price=(e["now_cost"] - e["cost_change_start"]) / 10,
            status=e["status"],
            chance_next=e["chance_of_playing_next_round"],
            news=e["news"],
            ownership=float(e["selected_by_percent"]),
            penalties_order=e["penalties_order"],
            history=sorted(history, key=lambda h: h["round"]),
            raw=e,
        )
    fixtures = [
        Fixture(
            id=f["id"],
            gw=f["event"],
            home=f["team_h"],
            away=f["team_a"],
            finished=bool(f["finished"]) and f["event"] is not None and f["event"] < as_of,
            home_goals=f["team_h_score"],
            away_goals=f["team_a_score"],
        )
        for f in raw["fixtures"]
    ]
    teams = {t["id"]: t["short_name"] for t in bootstrap["teams"]}
    return Context(as_of, players, teams, fixtures, bootstrap)
