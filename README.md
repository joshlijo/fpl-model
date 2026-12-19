# fpl-model

Projects FPL points for every player and plans the squad, XI, captain, transfers and chips for one team. Data comes from the public FPL API (plus bookmaker odds from football-data.co.uk, built but not used). The design and its numbered decisions are in `docs/2026-11-27-fpl-model-spec.md`.

This is a personal project. It is not affiliated with or endorsed by the Premier League or Fantasy Premier League. Projections are estimates, not advice.

## Set up

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Create `config.local.json` (git-ignored):

```json
{
  "team_id": 1234567,
  "draft": [1, 2, 3],
  "overrides": {"123": {"12": 0.0}}
}
```

- `draft`: the 15 player IDs of a wildcard draft to compare (only used with `--wildcard`).
- `overrides`: player ID → gameweek → chance of being available (0 to 1), for team news the API hasn't caught up with.
- `state` (optional): corrections to the team state read from the API, e.g. `{"free_transfers": 2}` after a one-off top-up, or `{"chips": {"bboost": [[13, 19]], "freehit": []}}`. Free transfers, bank, chips and selling prices otherwise come from your FPL history.

## Run

| What | Command |
|---|---|
| Plan the next 8 gameweeks from your current squad (writes `reports/gw<N>-plan.md`, about 2 min) | `.venv/bin/python -W ignore -m fpl plan` |
| Plan a wildcard week (free squad, compared with `draft`) | `.venv/bin/python -W ignore -m fpl plan --wildcard` |
| Plan with fresh data | `.venv/bin/python -W ignore -m fpl plan --refresh` |
| Plan with risk against the field this week (0 = expected points; above 0 shields, below 0 chases; normal weeks only) | `.venv/bin/python -W ignore -m fpl plan --risk 0.02` |
| Check the field sample's calibration on GW9 onwards (about 35 min the first time, then cached) | `.venv/bin/python -W ignore -m fpl field-check` |
| Backtest GW4 to the latest finished week (writes `docs/backtest-results.md`, about 5 s) | `.venv/bin/python -W ignore -m fpl backtest` |
| Backtest and tune settings (about 3 min) | `.venv/bin/python -W ignore -m fpl backtest --tune` |
| Compare changed settings with the defaults on 2 seeds: the two pass/fail gates (correlation over the last 5 weeks; bias by position), plus MAE, squared error, slopes, team goals, clean sheets, defcon and assists | `.venv/bin/python -W ignore -m fpl compare --set attack_ridge=16` |
| Reuse an older API cache | add `--day YYYY-MM-DD` |
| Tests | `.venv/bin/python -m pytest -q` |

`fpl plan` also fetches the field sample's picks from the latest gameweek (about 1,000 requests, roughly 6 minutes the first time each week; `--no-field` skips it). The report then shows each plan's spread and chance against the field, and a lower-risk plan.

The plan tries each Free Hit week as a separate solve and runs them in parallel; a normal-week plan takes about 2 minutes on 10 cores. Chips are planned only when their window ends inside the 8-week horizon. The report prices each Free Hit week and each Bench Boost week as a full solve, with what the bench adds that week; the planner counts later weeks at 0.9 times the week before (`WEEK_DECAY`), which favours early chip weeks, so weeks within about 2 points of the best are close calls.

## How it works

| Step | File |
|---|---|
| Fetch and cache the API | `fpl/api.py` |
| Team attack and defence ratings from match xG (attack pulled harder towards average) | `fpl/teams.py` |
| Player rates (form-weighted, pulled towards a price/position prior; keepers' saves pulled much harder) and minutes (start chance shrunk towards the position's rate) | `fpl/players.py` |
| Injury and suspension flags per gameweek, and the chance of a five-yellow ban | `fpl/availability.py` |
| This week's start chances nudged by net transfers (players without injury news) | `fpl/players.py` |
| Penalty-taker changes read from the daily API snapshots | `fpl/takers.py` |
| Bookmaker odds from football-data.co.uk (built and tested, not used: `odds_weight` 0; spec D45) | `fpl/odds.py` |
| Monte Carlo of every fixture (team goals and defensive contributions drawn slightly wider than Poisson; goals shared among the players on the pitch, own goals apart), scored with FPL's rules, bonus from simulated BPS | `fpl/simulate.py` |
| Your free transfers, bank, chips left and selling prices | `fpl/state.py` |
| Squad, XI, captain, transfers, Bench Boost and Free Hit over the horizon | `fpl/optimise.py`, `fpl/planner.py` |
| The field: 1,000 managers near your rank, their picks (as made, before auto-subs) and effective ownership | `fpl/field.py` |
| Points against the field, and the risk setting's inputs | `fpl/risk.py`, `fpl/planner.py` |
| Tonight's price changes | `fpl/prices.py` |
| Report | `fpl/report.py` |
| Backtest and tuning | `fpl/backtest.py` |
| Past seasons for backtests (`fpl archive`, then `fpl backtest --season 2024-25` or `fpl compare --seasons ...`); read-only, kept in `data/archive/` and never committed (spec D61–D64) | `fpl/archive.py` |

The `-W ignore` hides spurious floating-point warnings that numpy 2.0 prints on macOS's Accelerate library; the results are finite (checked).

## Credits

Past-season data for backtests comes from [vaastav/Fantasy-Premier-League](https://github.com/vaastav/Fantasy-Premier-League) (MIT code; the data belongs to the FPL site and Understat). It is downloaded to `data/archive/` on your machine and is not part of this repository.

## Licence

MIT. See `LICENSE`.
