"""FPL scoring rules, read from the API's own table (spec D6)."""
from dataclasses import dataclass

POSITIONS = {1: "GKP", 2: "DEF", 3: "MID", 4: "FWD"}
GOALS_PER_CONCEDED_POINT = 2
SAVES_PER_POINT = 3
LONG_PLAY_MINUTES = 60
# Defensive contribution thresholds (CBIT for defenders, CBIRT for others).
DEFCON_THRESHOLD = {1: 10**6, 2: 10, 3: 12, 4: 12}


@dataclass(frozen=True)
class Scoring:
    short_play: int
    long_play: int
    goal: dict
    assist: int
    clean_sheet: dict
    conceded: dict
    save: int
    defcon: dict
    bonus: int
    # Only used to split actual points by source (spec D25); FPL defaults if absent.
    yellow: int = -1
    red: int = -3
    own_goal: int = -2
    penalty_saved: int = 5
    penalty_missed: int = -2

    @classmethod
    def from_bootstrap(cls, bootstrap: dict) -> "Scoring":
        raw = bootstrap["game_config"]["scoring"]

        def by_type(table: dict) -> dict:
            return {code: table[name] for code, name in POSITIONS.items()}

        return cls(
            short_play=raw["short_play"],
            long_play=raw["long_play"],
            goal=by_type(raw["goals_scored"]),
            assist=raw["assists"],
            clean_sheet=by_type(raw["clean_sheets"]),
            conceded=by_type(raw["goals_conceded"]),
            save=raw["saves"],
            defcon=by_type(raw["defensive_contribution"]),
            bonus=raw["bonus"],
            yellow=raw.get("yellow_cards", -1),
            red=raw.get("red_cards", -3),
            own_goal=raw.get("own_goals", -2),
            penalty_saved=raw.get("penalties_saved", 5),
            penalty_missed=raw.get("penalties_missed", -2),
        )
