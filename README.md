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

- `draft`: the 15 player IDs of a wildcard draft to compare (only used with `--wildcard`).
- `overrides`: player ID → gameweek → chance of being available (0 to 1), for team news the API hasn't caught up with.
- `state` (optional): corrections to the team state read from the API, e.g. `{"free_transfers": 2}` after a one-off top-up, or `{"chips": {"bboost": [[13, 19]], "freehit": []}}`. Free transfers, bank, chips and selling prices otherwise come from your FPL history.

## Run

| What | Command |
|---|---|
| Plan the next 8 gameweeks from your current squad (writes `reports/gw<N>-plan.md`, about 1.5 min) | `.venv/bin/python -W ignore -m fpl plan` |
| Plan a wildcard week (free squad, compared with `draft`) | `.venv/bin/python -W ignore -m fpl plan --wildcard` |
| Plan with fresh data | `.venv/bin/python -W ignore -m fpl plan --refresh` |
| Backtest GW4 to the latest finished week (writes `docs/backtest-results.md`, about 5 s) | `.venv/bin/python -W ignore -m fpl backtest` |
| Backtest and tune settings (about 3 min) | `.venv/bin/python -W ignore -m fpl backtest --tune` |
| Compare changed settings with the defaults on 2 seeds: the two pass/fail gates (correlation over the last 5 weeks; bias by position), plus MAE, squared error, slopes, team goals, clean sheets, defcon and assists | `.venv/bin/python -W ignore -m fpl compare --set attack_ridge=16` |
| Reuse an older API cache | add `--day YYYY-MM-DD` |
| Tests | `.venv/bin/python -m pytest -q` |

The plan tries each Free Hit week as a separate solve and runs them in parallel; a normal-week plan takes about 1.5 minutes on 10 cores. Chips are planned only when their window ends inside the 8-week horizon.

## How it works

| Step | File |
|---|---|
| Fetch and cache the API | `fpl/api.py` |
| Team attack and defence ratings from match xG (attack pulled harder towards average) | `fpl/teams.py` |
| Player rates (form-weighted, pulled towards a price/position prior; keepers' saves pulled much harder) and minutes (start chance shrunk towards the position's rate) | `fpl/players.py` |
| Injury and suspension flags per gameweek | `fpl/availability.py` |
| Monte Carlo of every fixture (team goals and defensive contributions drawn slightly wider than Poisson; goals shared among the players on the pitch, own goals apart), scored with FPL's rules, bonus from simulated BPS | `fpl/simulate.py` |
| Your free transfers, bank, chips left and selling prices | `fpl/state.py` |
| Squad, XI, captain, transfers, Bench Boost and Free Hit over the horizon | `fpl/optimise.py`, `fpl/planner.py` |
| Points against the field | `fpl/risk.py` |
| Tonight's price changes | `fpl/prices.py` |
| Report | `fpl/report.py` |
| Backtest and tuning | `fpl/backtest.py` |

The `-W ignore` hides spurious floating-point warnings that numpy 2.0 prints on macOS's Accelerate library; the results are finite (checked).
