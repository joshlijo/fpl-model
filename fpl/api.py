"""Fetch and cache the public FPL API (spec D2)."""
import json
import os
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

BASE_URL = "https://fantasy.premierleague.com/api/"
USER_AGENT = "Mozilla/5.0 (fpl-model)"
PAUSE_SECONDS = 0.15
DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"
STALE_HOURS = 2  # spec A8 D71: a cached file of Joshua's own team older than this is flagged


def cache_dir(day: str = "") -> Path:
    path = DATA_DIR / (day or date.today().isoformat())
    path.mkdir(parents=True, exist_ok=True)
    return path


def cache_path(endpoint: str, day: str = "", cache_name: str = "") -> Path:
    return cache_dir(day) / ((cache_name or endpoint.strip("/").replace("/", "_")) + ".json")


def stale_files(paths, hours: float = STALE_HOURS, now: float = None) -> list:
    """[(path, age in hours)] for the files that exist and are older than `hours` (spec A8 D71)."""
    now = time.time() if now is None else now
    ages = [(p, (now - p.stat().st_mtime) / 3600) for p in paths if p.exists()]
    return [(p, age) for p, age in ages if age > hours]


def fetch_json(endpoint: str, day: str = "", refresh: bool = False, cache_name: str = ""):
    """Return the endpoint's JSON, reading the day's cache when present. `cache_name` (e.g.
    "field/picks_1_9") sets the cached file's path inside the day's folder. A response is parsed
    before it is cached and written in one step, and a cached file that no longer parses is fetched
    again, so a bad response can't poison the rest of the day (spec A8 D71, review S1-2)."""
    path = cache_path(endpoint, day, cache_name)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not refresh:
        try:
            return json.loads(path.read_text())
        except ValueError:
            pass  # truncated or not JSON: fall through and fetch it again
    request = urllib.request.Request(BASE_URL + endpoint, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        body = response.read()
    data = json.loads(body)  # ValueError here, before anything is written
    temp = path.with_name(path.name + ".tmp")
    temp.write_bytes(body)
    os.replace(temp, path)
    time.sleep(PAUSE_SECONDS)
    return data


def fetch_all(team_id: int, day: str = "", refresh: bool = False) -> dict:
    """Everything the model needs for one run."""
    bootstrap = fetch_json("bootstrap-static/", day, refresh)
    fixtures = fetch_json("fixtures/", day, refresh)
    current = next((e["id"] for e in bootstrap["events"] if e["is_current"]), None)
    if current is None:  # spec A8 D71 (S1-4): before GW1 there are no picks to plan from
        raise SystemExit("no current gameweek in the FPL data: the season has not started, so there is nothing to plan from")
    histories = {}
    for element in bootstrap["elements"]:
        if element["minutes"] > 0:
            summary = fetch_json(f"element-summary/{element['id']}/", day, refresh)
            histories[element["id"]] = summary["history"]
    if not refresh:  # spec A8 D71 (S1-10): the day's cache includes Joshua's own squad and transfers
        own = [cache_path(f"entry/{team_id}/", day), cache_path(f"entry/{team_id}/history/", day),
               cache_path(f"entry/{team_id}/transfers/", day),
               cache_path(f"entry/{team_id}/event/{current}/picks/", day)]
        stale = stale_files(own)
        if stale:
            print(f"WARNING: {len(stale)} cached files of your own team are {max(a for _, a in stale):.0f} hours old, "
                  "so a transfer made since then is not in them; rerun with --refresh", file=sys.stderr)
    picks_current = fetch_json(f"entry/{team_id}/event/{current}/picks/", day, refresh)
    # After a Free Hit the squad reverts to the week before it (spec D27).
    reverted = picks_current.get("active_chip") == "freehit" and current > 1
    picks_squad = (
        fetch_json(f"entry/{team_id}/event/{current - 1}/picks/", day, refresh) if reverted else None
    )
    return {
        "bootstrap": bootstrap,
        "fixtures": fixtures,
        "histories": histories,
        "entry": fetch_json(f"entry/{team_id}/", day, refresh),
        "entry_history": fetch_json(f"entry/{team_id}/history/", day, refresh),
        "transfers": fetch_json(f"entry/{team_id}/transfers/", day, refresh),
        "picks_first": fetch_json(f"entry/{team_id}/event/1/picks/", day, refresh),
        "picks_current": picks_current,
        "picks_squad": picks_squad,
    }
