# A7 part 3 past-season archive (D61–D64) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (Native, as Joshua chose for A7).

**Goal:** Read four past seasons from the vaastav archive in the API's shape, check they reconcile, and backtest on them.

**Architecture:** `fpl/archive.py` downloads (`download_season`) and converts (`load_season`) one season to `{"bootstrap", "fixtures", "histories"}`; `reconcile` checks it; `fpl backtest --season S` and `fpl compare --seasons A,B` reuse the existing walk-forward on that dict. No config or team id is read for season runs.

**Tech Stack:** Python 3.9, csv, urllib (as `fpl/api.py`), pytest.

**Spec:** `docs/2026-11-27-fpl-model-spec.md` A7 D61–D64, D19, D25, D49. Coverage: spec "A7 part 3 coverage check".

## Global Constraints
- Branch `a7-part1`, no push; commit only when Joshua asks; no co-author line. `main` untouched until after GW16 (D48).
- Archive files live only in `data/archive/<season>/` (git-ignored). Never commit them; never read the `xP` column. Seasons: 2022-23, 2023-24, 2024-25, 2025-26 (D61).
- Polite fetching as D2: one at a time, a pause, User-Agent with no personal details. Archive root URL: `https://raw.githubusercontent.com/vaastav/Fantasy-Premier-League/master/data/<season>/` (`teams.csv`, `fixtures.csv`, `gws/merged_gw.csv` then `gws/merged_gws.csv`).
- Injury flags off (D19). Defensive-contribution rule off before 2025-26 (D63).

## Review Focus
- A player who changes club mid-season keeps one element id; his `team` per row follows the row, the bootstrap team is his last (D19 takes the team from the last history row).
- Double gameweeks (two rows with the same `round`) and blank weeks (no row) survive conversion; 2022-23 has 37 weeks (a missing GW38 must not crash the walk-forward).
- A row with empty or text numeric fields (`""`, `"None"`) becomes 0, not an exception.
- The converted `value` is the price at that week, so D19's price rule holds.
- Nothing from the archive is ever written outside `data/archive/`.

### Task 1: `fpl archive` download
**Files:** Create `fpl/archive.py`; Modify `fpl/__main__.py`; Test `tests/test_archive.py`.
**Interfaces:** Produces `ARCHIVE_DIR = <repo>/data/archive`, `SEASONS = ("2022-23","2023-24","2024-25","2025-26")`, `download_season(season: str, fetch=_fetch) -> str` ("saved" / "already saved"), CLI `fpl archive [season]` (no team id or config).
- [ ] Test: with a fake `fetch(url) -> bytes` and `ARCHIVE_DIR` patched to `tmp_path`, `download_season("2023-24")` writes `teams.csv`, `fixtures.csv`, `merged_gws.csv`, returns "saved"; a second call makes no fetch calls and returns "already saved"; a fetch that raises for `merged_gw.csv` falls back to `merged_gws.csv`; an unknown season raises `SystemExit`.
- [ ] Run, see FAIL; implement; run, PASS.
### Task 2: converter
**Files:** `fpl/archive.py`; Test `tests/test_archive.py`.
**Interfaces:** Produces `load_season(season: str) -> dict` with keys `bootstrap` (`teams` [id, name, short_name]; `elements` [id, web_name, element_type, team, now_cost, status "a", news "", chance_of_playing_next_round None, penalties_order None, selected_by_percent "0", cost_change_start 0]; `events` [id, finished, is_next, is_current, ...as `data.py` reads]), `fixtures` ([id, event, team_h, team_a, team_h_score, team_a_score, finished, finished_provisional, kickoff_time]), `histories` (element id → rows in `element-summary` shape: round, fixture, was_home, value, minutes, starts, goals_scored, assists, clean_sheets, goals_conceded, own_goals, penalties_saved, penalties_missed, yellow_cards, red_cards, saves, bonus, bps, expected_goals, expected_assists, expected_goals_conceded, defensive_contribution, total_points, team_h_score, team_a_score, opponent_team).
- [ ] Tests on a toy season in `tmp_path` (3 players, 2 clubs, a double week, a blank week, a mid-season transfer, an empty numeric field, text `"None"`): position text → `element_type` 1–4; double week gives two rows with the same `round`; blank week gives none; empty and `"None"` → 0; bootstrap `team` is the last row's club; `now_cost` is the last `value`; `events` marks the last played week finished and the next one `is_next`; every numeric output is int or float.
- [ ] Run RED; implement (stdlib `csv`; map the club name through `teams.csv`); GREEN.
### Task 3: `reconcile`
**Files:** `fpl/archive.py`; Test.
**Interfaces:** Produces `reconcile(raw: dict, scoring) -> dict` with `points_mismatch` (rows where summed point sources ≠ `total_points`), `score_mismatch` (fixtures where player goals + own goals ≠ the scoreline, by team), `weeks`, `rows`.
- [ ] Test on the toy season: a clean row reconciles; a row with an altered `total_points` is counted; a fixture whose scoreline disagrees with the goals is counted. Reuse the D25 source split from `fpl.backtest` (`actual_sources`), do not duplicate it.
- [ ] RED, implement, GREEN.
### Task 4: season backtests
**Files:** `fpl/__main__.py`, `fpl/backtest.py`; Test `tests/test_archive.py`.
**Interfaces:** `fpl backtest --season S` runs the normal walk-forward on `load_season(S)` (FIRST_GW to the last week, no `docs/backtest-results.md` write); `fpl compare --seasons A,B --set name=value` pools the weekly differences across seasons; both skip config and the API.
- [ ] Test `parse_seasons("2023-24,2024-25")` returns the list and rejects an unknown season with `SystemExit`; test that a season run on the toy season does not call `fetch_all`.
- [ ] RED, implement, GREEN; run the full suite.
### Task 5: evidence
- [ ] `fpl archive`, then `reconcile` on the four seasons: record rows, mismatches (D63). Exclude and explain any season that fails.
- [ ] `fpl backtest --season S` for each: pool corr / MAE / bias by position against last-5, so the model's level on past seasons is known (F-numbers in the spec).
- [ ] `fpl compare --seasons ... --set goal_level=1` and `goal_level=0.5` (clean-sheet gap), then `ppg_weight`, `defcon_pressure`, `defcon_own` (2025-26 only), seeds 12 and 1. Apply D64 only: report the pooled and holdout results; adoption decisions are put to Joshua by multiple choice. Record in spec A7.
