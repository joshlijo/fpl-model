"""Fetch and cache the public FPL API (spec D2)."""
import json
import time
import urllib.request
from datetime import date
from pathlib import Path

BASE_URL = "https://fantasy.premierleague.com/api/"
USER_AGENT = "Mozilla/5.0 (fpl-model)"
PAUSE_SECONDS = 0.15
DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"


def cache_dir(day: str = "") -> Path:
    path = DATA_DIR / (day or date.today().isoformat())
    path.mkdir(parents=True, exist_ok=True)
    return path


def fetch_json(endpoint: str, day: str = "", refresh: bool = False, cache_name: str = ""):
    """Return the endpoint's JSON, reading the day's cache when present. `cache_name` (e.g.
    "field/picks_1_9") sets the cached file's path inside the day's folder."""
    path = cache_dir(day) / ((cache_name or endpoint.strip("/").replace("/", "_")) + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not refresh:
        return json.loads(path.read_text())
    request = urllib.request.Request(BASE_URL + endpoint, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        body = response.read()
    path.write_bytes(body)
    time.sleep(PAUSE_SECONDS)
    return json.loads(body)


def fetch_all(team_id: int, day: str = "", refresh: bool = False) -> dict:
    """Everything the model needs for one run."""
    bootstrap = fetch_json("bootstrap-static/", day, refresh)
    fixtures = fetch_json("fixtures/", day, refresh)
    histories = {}
    for element in bootstrap["elements"]:
        if element["minutes"] > 0:
            summary = fetch_json(f"element-summary/{element['id']}/", day, refresh)
            histories[element["id"]] = summary["history"]
    current = next(e["id"] for e in bootstrap["events"] if e["is_current"])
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
