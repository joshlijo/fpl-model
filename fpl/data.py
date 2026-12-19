"""Turn raw API JSON into the plain structures the model uses."""
from datetime import datetime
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
    kickoff: object = None  # datetime (UTC) or None; spec A8 D70, for comparing return dates with match days


@dataclass
class Context:
    as_of_gw: int  # first gameweek being predicted; only data before it is used
    players: dict
    teams: dict  # id -> short name
    fixtures: list
    bootstrap: dict

    def fixture(self, fixture_id: int):
        """One fixture by id (spec A8 D76, S2-9): a dict built once, rebuilt if the list changes."""
        cache = self.__dict__.get("_by_id")
        if cache is None or cache[0] != len(self.fixtures):
            cache = self.__dict__["_by_id"] = (len(self.fixtures), {f.id: f for f in self.fixtures})
        try:
            return cache[1][fixture_id]
        except KeyError:
            raise ValueError(f"history row for fixture {fixture_id}, which is not in the fixture list") from None

    def kickoffs(self) -> dict:
        """(team, gameweek) -> earliest kickoff, for fixtures that have a time (spec A8 D70, S1-6)."""
        out = {}
        for f in self.fixtures:
            if f.kickoff is None or f.gw is None:
                continue
            for team in (f.home, f.away):
                out[team, f.gw] = min(out.get((team, f.gw), f.kickoff), f.kickoff)
        return out

    def fixtures_in(self, gw: int) -> list:
        return [f for f in self.fixtures if f.gw == gw]

    def team_matches_before(self, team: int, gw: int) -> list:
        return [
            f for f in self.fixtures if f.gw is not None and f.gw < gw and team in (f.home, f.away)
        ]


def _kickoff(fixture: dict):
    text = fixture.get("kickoff_time")
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")) if text else None
    except ValueError:
        return None


def next_gw(bootstrap: dict) -> int:
    upcoming = next((e["id"] for e in bootstrap["events"] if e.get("is_next")), None)
    if upcoming is None:  # spec A8 D71 (S1-4)
        raise SystemExit("no upcoming gameweek in the FPL data: the season is over")
    return upcoming


def build_context(raw: dict, as_of_gw: int = 0) -> Context:
    """Only data before `as_of_gw` is used. For a past gameweek (a backtest), price, team and
    ownership come from the player's last history row before it, and today's flags are
    dropped (spec D19)."""
    bootstrap = raw["bootstrap"]
    upcoming = next_gw(bootstrap)
    as_of = as_of_gw or upcoming
    past = as_of < upcoming
    home_away = {f["id"]: (f["team_h"], f["team_a"]) for f in raw["fixtures"]}
    total_managers = bootstrap.get("total_players") or 1
    players = {}
    for e in bootstrap["elements"]:
        history = sorted(
            (h for h in raw["histories"].get(e["id"], []) if h["round"] < as_of),
            key=lambda h: (h["round"], h.get("kickoff_time") or ""),
        )
        player = Player(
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
            history=history,
            raw=e,
        )
        if past:
            _as_of_then(player, history, home_away, total_managers)
        players[e["id"]] = player
    fixtures = [
        Fixture(
            id=f["id"],
            gw=f["event"],
            home=f["team_h"],
            away=f["team_a"],
            # FPL keeps `finished` False until bonus is confirmed, but the score and xG are real
            finished=bool(f["finished"] or f.get("finished_provisional")) and _before(f, as_of),
            home_goals=f["team_h_score"] if _before(f, as_of) else None,
            away_goals=f["team_a_score"] if _before(f, as_of) else None,
            kickoff=_kickoff(f),
        )
        for f in raw["fixtures"]
    ]
    teams = {t["id"]: t["short_name"] for t in bootstrap["teams"]}
    return Context(as_of, players, teams, fixtures, bootstrap)


def _before(fixture: dict, as_of: int) -> bool:
    return fixture["event"] is not None and fixture["event"] < as_of


def _as_of_then(player: Player, history: list, home_away: dict, total_managers: int) -> None:
    """Replace today's price, team, ownership and flags with what was known before the cutoff."""
    player.status, player.chance_next, player.news = "a", None, ""
    if not history:
        player.price = player.start_price
        player.team = player.raw.get("team_at_start", player.team)  # archives only (spec A8 D77)
        return
    last = history[-1]
    player.price = last["value"] / 10 if "value" in last else player.start_price
    if "was_home" in last:
        home, away = home_away[last["fixture"]]
        player.team = home if last["was_home"] else away
    player.ownership = 100 * last.get("selected", 0) / total_managers  # approximate: total grows
