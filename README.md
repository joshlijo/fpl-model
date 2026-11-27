# fpl-model

Projects FPL points for every player and plans the squad, XI, captain, transfers and chips for one team. Data comes only from the public FPL API. The design and its numbered decisions are in `docs/2026-11-27-fpl-model-spec.md`.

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

- `draft`: the 15 player IDs of the squad you want compared (e.g. your wildcard draft).
- `overrides`: player ID → gameweek → chance of being available (0 to 1), for team news the API hasn't caught up with.

## Run

| What | Command |
|---|---|
| Plan (writes `reports/gw<N>-plan.md`) | `.venv/bin/python -W ignore -m fpl plan` |
| Plan with fresh data | `.venv/bin/python -W ignore -m fpl plan --refresh` |
| Backtest GW4 to the latest finished week (writes `docs/backtest-results.md`, about 5 s) | `.venv/bin/python -W ignore -m fpl backtest` |
| Backtest and tune settings (about 3 min) | `.venv/bin/python -W ignore -m fpl backtest --tune` |
| Reuse an older API cache | add `--day YYYY-MM-DD` |
| Tests | `.venv/bin/python -m pytest -q` |

A full plan takes about 10 minutes, mostly in the optimiser (seven squad scenarios over eight gameweeks).

## How it works

| Step | File |
|---|---|
| Fetch and cache the API | `fpl/api.py` |
| Team attack and defence ratings from match xG | `fpl/teams.py` |
| Player rates (form-weighted, pulled towards a price/position prior) and minutes (start chance shrunk towards the position's rate) | `fpl/players.py` |
| Injury and suspension flags per gameweek | `fpl/availability.py` |
| Monte Carlo of every fixture, scored with FPL's rules, bonus from simulated BPS | `fpl/simulate.py` |
| Squad, XI, captain, transfers and Bench Boost over the horizon | `fpl/optimise.py`, `fpl/planner.py` |
| Points against the field | `fpl/risk.py` |
| Tonight's price changes | `fpl/prices.py` |
| Report | `fpl/report.py` |
| Backtest and tuning | `fpl/backtest.py` |

The `-W ignore` hides spurious floating-point warnings that numpy 2.0 prints on macOS's Accelerate library; the results are finite (checked).
