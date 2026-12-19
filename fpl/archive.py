"""Past seasons from the vaastav archive, read-only (spec A7 D61-D64).

The archive's code is MIT; its data belongs to the FPL site and Understat, so files are kept only
under data/archive/ (git-ignored) and never redistributed. The `xP` column is never read: it is
scraped after the match. Each season is converted to the API's shape so the model runs unchanged.
"""
import copy
import csv
import json
import os
import time
import urllib.request
from pathlib import Path

ARCHIVE_DIR = Path(__file__).resolve().parent.parent / "data" / "archive"
ARCHIVE_URL = "https://raw.githubusercontent.com/vaastav/Fantasy-Premier-League/master/data/"
SEASONS = ("2022-23", "2023-24", "2024-25", "2025-26")  # D61: xG, xA and starts exist from 2022-23
USER_AGENT = "Mozilla/5.0 (fpl-model)"
PAUSE_SECONDS = 0.15


def _fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        body = response.read()
    time.sleep(PAUSE_SECONDS)
    return body


def download_season(season: str, fetch=_fetch) -> str:
    """Save one season's teams, fixtures and weekly rows; "already saved" when all three exist.
    Nothing is written unless all three downloads succeed."""
    if season not in SEASONS:
        raise SystemExit(f"season {season!r} is outside spec D61; choose from {', '.join(SEASONS)}")
    folder = ARCHIVE_DIR / season
    names = ("teams.csv", "fixtures.csv", "merged_gws.csv")
    # An empty file is what an interrupted download leaves behind: it counts as missing (spec A8 D71, S1-8).
    if all((folder / name).exists() and (folder / name).stat().st_size > 0 for name in names):
        return "already saved"
    base = f"{ARCHIVE_URL}{season}/"
    weekly = None
    for candidate in ("gws/merged_gw.csv", "gws/merged_gws.csv"):  # the archive's own docs disagree
        try:
            weekly = fetch(base + candidate)
            break
        except OSError:
            continue
    if weekly is None:
        raise SystemExit(f"{season}: no merged weekly file found in the archive")
    bodies = {"teams.csv": fetch(base + "teams.csv"), "fixtures.csv": fetch(base + "fixtures.csv"),
              "merged_gws.csv": weekly}
    folder.mkdir(parents=True, exist_ok=True)
    for name, body in bodies.items():  # each file is whole or absent: write beside it, then rename
        temp = folder / (name + ".tmp")
        temp.write_bytes(body)
        os.replace(temp, folder / name)
    return "saved"


POSITION_CODES = {"GK": 1, "GKP": 1, "DEF": 2, "MID": 3, "FWD": 4}  # the archive says GK; "AM" (managers) is skipped
DEFCON_FROM = "2025-26"  # the first season whose points include defensive contributions
TOTAL_MANAGERS = 10_000_000  # approximate; only scales ownership and the crowd signal
INT_FIELDS = ("minutes", "starts", "goals_scored", "assists", "clean_sheets", "goals_conceded", "own_goals",
              "penalties_saved", "penalties_missed", "yellow_cards", "red_cards", "saves", "bonus", "bps",
              "total_points", "value", "selected", "transfers_balance", "transfers_in", "transfers_out",
              "defensive_contribution", "team_h_score", "team_a_score", "opponent_team", "fixture", "round")
FLOAT_FIELDS = ("expected_goals", "expected_assists", "expected_goals_conceded")


def _read(season: str, name: str) -> list:
    with open(ARCHIVE_DIR / season / name, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _number(text, cast):
    """Archive cells can be empty or the word None; both are no data, so 0."""
    try:
        return cast(float(text))
    except (TypeError, ValueError):
        return cast(0)


def _score(text):
    return int(float(text)) if text not in ("", None, "None") else None


def load_season(season: str, game_config: dict) -> dict:
    """One archived season in the API's shape (spec D62). `game_config` is the live scoring table;
    defensive contributions are zeroed before 2025-26 because those seasons never scored them (D63)."""
    teams = _read(season, "teams.csv")
    team_ids = {t["name"]: int(t["id"]) for t in teams}
    fixtures = [{
        "id": int(f["id"]), "event": _score(f["event"]), "team_h": int(f["team_h"]), "team_a": int(f["team_a"]),
        "team_h_score": _score(f["team_h_score"]), "team_a_score": _score(f["team_a_score"]),
        "finished": f["finished"] == "True", "finished_provisional": f["finished_provisional"] == "True",
        "kickoff_time": f["kickoff_time"],
    } for f in _read(season, "fixtures.csv")]
    histories, elements, first_rows = {}, {}, {}  # first_rows: pid -> (round, kickoff, value, team id), spec A8 D77
    for row in _read(season, "merged_gws.csv"):
        code = POSITION_CODES.get(row["position"])
        if code is None or row["team"] not in team_ids:
            continue
        pid = int(row["element"])
        entry = {k: _number(row.get(k), int) for k in INT_FIELDS}
        entry.update({k: _number(row.get(k), float) for k in FLOAT_FIELDS})
        entry["was_home"] = row["was_home"] == "True"
        entry["kickoff_time"] = row["kickoff_time"]
        histories.setdefault(pid, []).append(entry)
        stamp = (entry["round"], row["kickoff_time"])
        if pid not in first_rows or stamp < first_rows[pid][:2]:
            first_rows[pid] = (*stamp, entry["value"], team_ids[row["team"]])
        elements[pid] = {
            "id": pid, "web_name": row["name"], "element_type": code, "team": team_ids[row["team"]],
            # D77 (review S1-5): a player with no rows before a backtest's cutoff is priced, and placed,
            # as at his first row. The season's last price and club would be a look-ahead.
            "now_cost": entry["value"], "cost_change_start": entry["value"] - first_rows[pid][2],
            "team_at_start": first_rows[pid][3], "status": "a", "news": "",
            "chance_of_playing_next_round": None, "penalties_order": None, "selected_by_percent": "0",
            "transfers_in_event": 0, "transfers_out_event": 0,
        }
    weeks = sorted({f["event"] for f in fixtures if f["event"]})
    done = {w: all(f["finished"] or f["finished_provisional"] for f in fixtures if f["event"] == w) for w in weeks}
    events = [{"id": w, "finished": done.get(w, False), "is_next": False, "is_current": False}
              for w in range(1, weeks[-1] + 1)]  # a week with no fixtures yet counts as not finished
    upcoming = next((e for e in events if not e["finished"] and e["id"] in done), None)  # skip cancelled weeks
    if upcoming is None:  # a finished season: a pretend week after the last, so every real week is "past"
        upcoming = {"id": weeks[-1] + 1, "finished": False, "is_next": False, "is_current": False}
        events.append(upcoming)
    upcoming["is_next"] = True
    finished = [e for e in events if e["finished"]]
    if finished:
        finished[-1]["is_current"] = True
    config = copy.deepcopy(game_config)
    table = config.get("scoring", {}).get("defensive_contribution")
    if table and season < DEFCON_FROM:
        config["scoring"]["defensive_contribution"] = {k: 0 for k in table}
    bootstrap = {"teams": [{"id": int(t["id"]), "name": t["name"], "short_name": t["short_name"]} for t in teams],
                 "elements": [elements[p] for p in sorted(elements)], "events": events,
                 "game_config": config, "total_players": TOTAL_MANAGERS}
    return {"bootstrap": bootstrap, "fixtures": fixtures, "histories": histories}


def reconcile(raw: dict, scoring, min_players: int = 20) -> dict:
    """Spec D63: do the archive's rows add up? `points_mismatch` counts rows whose point sources
    (the D25 split) differ from `total_points`; `score_mismatch` counts finished fixtures whose
    scoreline differs from the players' goals plus the other side's own goals. `starts_missing_weeks`
    are weeks with `min_players`+ players on 60+ minutes where nobody has `starts` above 0: the column
    was not recorded then (2022-23 before GW16), and the model would read it as nobody starting."""
    from .backtest import actual_sources

    position = {e["id"]: e["element_type"] for e in raw["bootstrap"]["elements"]}
    home_away = {f["id"]: (f["team_h"], f["team_a"]) for f in raw["fixtures"]}
    points_bad = rows = 0
    long_play, started = {}, {}  # week -> players on 60+ minutes / of them, with starts above 0
    goals = {}  # (fixture, side) -> goals the rows say that side scored
    for pid, history in raw["histories"].items():
        for row in history:
            rows += 1
            if row["minutes"] >= 60:
                long_play[row["round"]] = long_play.get(row["round"], 0) + 1
                started[row["round"]] = started.get(row["round"], 0) + (row["starts"] > 0)
            if sum(actual_sources(row, position[pid], scoring).values()) != row["total_points"]:
                points_bad += 1
            side = 0 if row["was_home"] else 1
            goals[(row["fixture"], side)] = goals.get((row["fixture"], side), 0) + row["goals_scored"]
            goals[(row["fixture"], 1 - side)] = goals.get((row["fixture"], 1 - side), 0) + row["own_goals"]
    score_bad = sum(
        1 for f in raw["fixtures"]
        if f["team_h_score"] is not None and f["id"] in home_away
        and any((f["id"], side) in goals for side in (0, 1))
        and (goals.get((f["id"], 0), 0), goals.get((f["id"], 1), 0)) != (f["team_h_score"], f["team_a_score"])
    )
    return {"rows": rows, "points_mismatch": points_bad, "score_mismatch": score_bad,
            "starts_missing_weeks": sorted(w for w, n in long_play.items() if n >= min_players and not started[w]),
            "weeks": len({f["event"] for f in raw["fixtures"] if f["event"]})}


def live_game_config() -> dict:
    """The newest cached live `bootstrap-static` scoring table: past seasons are scored with it."""
    from . import api

    days = sorted(d for d in api.DATA_DIR.iterdir() if (d / "bootstrap-static.json").exists())
    return json.loads((days[-1] / "bootstrap-static.json").read_text())["game_config"]


def parse_seasons(text: str) -> list:
    """'2023-24,2024-25' -> a list; '' -> every season in spec D61."""
    seasons = [s for s in text.split(",") if s] or list(SEASONS)
    for season in seasons:
        if season not in SEASONS:
            raise SystemExit(f"season {season!r} is outside spec D61; choose from {', '.join(SEASONS)}")
    return seasons


def played_weeks(raw: dict) -> list:
    """Gameweeks that have fixtures (a cancelled week, such as GW7 of 2022-23, has none)."""
    return sorted({f["event"] for f in raw["fixtures"] if f["event"]})


def usable(raw: dict, scoring) -> tuple:
    """Spec D63: (True, "") when the season reconciles, else (False, the reason). A season that
    fails is left out of pooled results and the reason is printed."""
    out = reconcile(raw, scoring)
    if out["points_mismatch"]:
        return False, f"{out['points_mismatch']} rows whose points do not add up"
    if out["starts_missing_weeks"]:
        weeks = out["starts_missing_weeks"]
        return False, f"starts not recorded in GW{weeks[0]}-{weeks[-1]} ({len(weeks)} weeks)"
    if out["score_mismatch"] > 0.01 * max(out["weeks"] * 10, 1):  # a 1% tolerance of the season's fixtures
        return False, f"{out['score_mismatch']} fixtures whose scoreline disagrees with the goals"
    return True, ""
