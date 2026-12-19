"""Bookmaker odds from football-data.co.uk (spec D45; Q10, Joshua 2 Dec 2026).

Free CSVs, no account: this season's results with pre-match odds (`mmz4281/<season>/E0.csv`) and
the coming fixtures with odds (`fixtures.csv`). Odds are collected on Friday afternoons for weekend
games and Tuesday afternoons for midweek ones (the site's notes), so the pre-closing columns were
known before FPL's deadline; the closing columns ("C") are set after it and are never used (D19).
No licence is stated on the site: personal use, with credit to football-data.co.uk.

Each match's market-average home/draw/away and over/under 2.5 prices, with the margin removed,
are turned into both teams' expected goals under the model's own goals distribution.
"""
import csv
import io
import time
import urllib.request
from datetime import datetime

import numpy as np
from scipy import optimize, stats

from .api import USER_AGENT, cache_dir

BASE = "https://www.football-data.co.uk/"
PAUSE_SECONDS = 1.0
ALIASES = {  # football-data.co.uk name -> FPL name, where they differ (checked 2 Dec 2026)
    "Coventry": "Coventry City", "Hull": "Hull City", "Ipswich": "Ipswich Town",
    "Man United": "Man Utd", "Tottenham": "Spurs",
}
MAX_GOALS = 12


def season_code(bootstrap: dict) -> str:
    """e.g. "2627" for 2026/27, from the first gameweek's deadline."""
    first = datetime.fromisoformat(bootstrap["events"][0]["deadline_time"].replace("Z", "+00:00"))
    return f"{first.year % 100:02d}{(first.year + 1) % 100:02d}"


def fetch_csv(path: str, day: str = "", refresh: bool = False) -> list:
    """Rows of one football-data.co.uk CSV, cached under the day's `odds/` folder."""
    cached = cache_dir(day) / "odds" / path.replace("/", "_")
    if not cached.exists() or refresh:
        request = urllib.request.Request(BASE + path, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read()
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_bytes(body)
        time.sleep(PAUSE_SECONDS)
    return list(csv.DictReader(io.StringIO(cached.read_bytes().decode("utf-8-sig"))))


def _team_ids(bootstrap: dict) -> dict:
    return {t["name"]: t["id"] for t in bootstrap["teams"]}


def _probabilities(row: dict) -> tuple:
    """(home, draw, away, over 2.5) with the bookmaker margin removed proportionally, from the
    market average (Bet365 if the average is missing), pre-closing prices only."""
    def price(*names):
        for name in names:
            if row.get(name):
                return float(row[name])
        raise ValueError(f"no odds in row for {names}")
    h, d, a = price("AvgH", "B365H"), price("AvgD", "B365D"), price("AvgA", "B365A")
    over, under = price("Avg>2.5", "B365>2.5"), price("Avg<2.5", "B365<2.5")
    s = 1 / h + 1 / d + 1 / a
    t = 1 / over + 1 / under
    return (1 / h) / s, (1 / d) / s, (1 / a) / s, (1 / over) / t


def _pmf(lam: float, shape) -> np.ndarray:
    k = np.arange(MAX_GOALS + 1)
    if not shape:
        return stats.poisson.pmf(k, lam)
    return stats.nbinom.pmf(k, shape, shape / (shape + lam))


def implied_goals(p_home: float, p_away: float, p_over: float, shape=None) -> tuple:
    """(home, away) expected goals whose independent goals distributions match the market's
    home-win, away-win and over-2.5 chances as closely as possible (least squares)."""
    def residuals(log_lam):
        ph, pa = _pmf(np.exp(log_lam[0]), shape), _pmf(np.exp(log_lam[1]), shape)
        grid = np.outer(ph, pa)
        home = np.tril(grid, -1).sum()
        away = np.triu(grid, 1).sum()
        totals = np.add.outer(np.arange(MAX_GOALS + 1), np.arange(MAX_GOALS + 1))
        over = grid[totals >= 3].sum()
        return [home - p_home, away - p_away, over - p_over]
    fit = optimize.least_squares(residuals, x0=np.log([1.4, 1.2]), bounds=(np.log(0.1), np.log(6.0)))
    return float(np.exp(fit.x[0])), float(np.exp(fit.x[1]))


def match_odds(rows: list, bootstrap: dict, fixtures: list, shape=None) -> dict:
    """FPL fixture id -> (home expected goals, away expected goals) for Premier League rows."""
    ids = _team_ids(bootstrap)
    by_pair = {(f["team_h"], f["team_a"]): f["id"] for f in fixtures}
    out = {}
    for row in rows:
        if row.get("Div") != "E0":
            continue
        if not row.get("HomeTeam") or not row.get("AwayTeam"):  # spec A8 D76 (S1-3): a blank row
            continue
        names = [ALIASES.get(row[k], row[k]) for k in ("HomeTeam", "AwayTeam")]
        unknown = [n for n in names if n not in ids]
        if unknown:
            raise ValueError(f"odds: team names not in FPL: {unknown} (add to odds.ALIASES)")
        fixture = by_pair.get((ids[names[0]], ids[names[1]]))
        if fixture is None:
            continue
        try:
            p_home, _, p_away, p_over = _probabilities(row)
        except ValueError:  # a fixture with no prices yet is left to the ratings alone
            continue
        out[fixture] = implied_goals(p_home, p_away, p_over, shape)
    return out


def load_odds(raw: dict, day: str = "", refresh: bool = False, shape=None) -> dict:
    """Fixture id -> (home, away) expected goals from this season's results and the coming
    fixtures. Fixtures without odds are absent (the model then uses ratings alone)."""
    rows = fetch_csv(f"mmz4281/{season_code(raw['bootstrap'])}/E0.csv", day, refresh)
    rows += fetch_csv("fixtures.csv", day, refresh)
    return match_odds(rows, raw["bootstrap"], raw["fixtures"], shape)
