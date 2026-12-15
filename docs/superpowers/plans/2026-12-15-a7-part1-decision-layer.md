# A7 part 1: decision-layer tools and diagnoses — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the tests that can judge planner and captain changes (multi-week-ahead backtest, plan-level replay), make the planner's constants settable, fix the free-transfer roll-over slip, and add three read-only diagnoses (bench and vice value, second-half chips, price moves).

**Architecture:** New modules `fpl/horizon.py`, `fpl/replay.py`, `fpl/diagnose.py` sit beside the existing backtest and planner and reuse `build_context`, `project`, `build_problem`, `solve`. Planner constants become `Problem` fields whose defaults equal today's constants, so no projection or plan changes by default. Nothing is adopted in this plan: it produces numbers; Joshua chooses fixes afterwards (D52, D54, D55).

**Tech Stack:** Python 3.9, numpy, scipy `milp`, pytest. No new dependencies.

**Spec:** `docs/2026-11-27-fpl-model-spec.md`, amendment A7 (D50–D56, F39–F41, Q12). Review: `docs/2026-12-15-code-review.md`.

## Global Constraints

- Python 3.9 with numpy, scipy, pytest only; no pandas (D1). Run code as `.venv/bin/python -W ignore -m fpl …` and tests as `.venv/bin/python -m pytest -q`.
- GW16 freeze (D48): all work on branch `a7-part1`; defaults and projections must not change. After every task the existing 54 tests still pass.
- Look-ahead ban (D19): anything built from a week `w` uses `build_context(raw, as_of_gw=w)` only.
- Settings are arguments, not module constants, so runs can vary them (D18). New constants default to today's values: `WEEK_DECAY` 0.9, `TRANSFER_FRICTION` 0.5, `BENCH_WEIGHT` 0.05, `HORIZON_WEEKS` 8.
- Baseline manager (Q12, Joshua): last-5 points per game; transfers and hits only, no chips.
- Results are reported with standard errors; the plan-level replay is a sanity check, never a gate (D51).
- Never print or commit `config.local.json`. British spelling in docs. No `Co-Authored-By` lines. One commit for part 1, made only when Joshua asks (his standing rule), so no per-task commits.

## Review Focus

- A horizon that runs past the last finished week (e.g. k=8 at GW12) is skipped, not scored on missing data. Test in Task 1.
- A player whose team has a blank in the horizon has 0 baseline games, so the baselines give 0, not the per-game average. Test in Task 1.
- A double gameweek: actual points and the baselines' games sum over both fixtures. Test in Task 1.
- A replayed squad must stay legal and affordable after prices rise: selling prices keep only half the rise (`budget.selling_price`). Test in Task 2.
- A player with no history row for a week (didn't play) scores 0, and a captain who didn't play doubles 0 with no vice. Test in Task 2.
- A plan can't pay 4 points to buy a free transfer (F41). Test in Task 4.

---

### Task 0: Branch

- [ ] **Step 1:** `git switch -c a7-part1` (uncommitted docs travel with it). Run `.venv/bin/python -m pytest -q`; expected `54 passed`.

### Task 1: Multi-week-ahead backtest (D50)

**Files:**
- Create: `fpl/horizon.py`, `tests/test_horizon.py`
- Modify: `fpl/__main__.py` (add `--horizon K` to `backtest`)

**Interfaces:**
- Consumes: `backtest.Row`, `backtest.pool`, `backtest.metrics`, `backtest.slope`, `backtest.POSITIONS`, `data.build_context`, `projection.project`, `projection.Settings`.
- Produces: `horizon_rows(raw: dict, week: int, k: int, settings: Settings) -> list[Row]` (empty list if `week + k - 1` is not a finished gameweek); `run_horizon(raw, gws: list[int], k: int, settings) -> list[Row]`; `format_horizon(rows_by_k: dict[int, list[Row]]) -> str` (Markdown table: k, player-games, model/last5/season correlation, bias by position, slope by position).

For each `Row`: `model` is the sum of `proj.mean(pid, g)` over weeks `week…week+k-1` from one `project(ctx, gws, settings, use_flags=False)` call with `ctx = build_context(raw, as_of_gw=week)`; `actual` is the sum of `total_points` over history rows with `round` in those weeks; `last5` and `season` are `games × per-game mean` where `games` is the number of fixtures the player's team (at `week`) has in those weeks, from `ctx.fixtures_in`; `in_pool` as in `backtest.week_rows`.

- [ ] **Step 1: Write failing tests** in `tests/test_horizon.py`, building raw data as `test_context_never_sees_the_future` does in `tests/test_core.py` (import with `from test_core import …`; confirm the import works under `pytest.ini`, else copy the raw builder):
  - `test_horizon_one_matches_the_single_week_backtest`: `horizon_rows(raw, w, 1, s)` models equal `backtest.week_rows(raw, w, s)` models for the same players.
  - `test_horizon_past_the_last_finished_week_is_skipped`: with finished weeks up to 6, `horizon_rows(raw, 5, 3, s) == []` and `horizon_rows(raw, 5, 2, s)` is not empty.
  - `test_a_blank_week_gives_the_baselines_zero_games`: a team with no fixture in one of the weeks has `last5` equal to per-game × the weeks it does play.
  - `test_a_double_gameweek_sums_actual_points_and_games`: a player with two rows in one round has `actual` summing both and `games == 2` for that week.
- [ ] **Step 2:** `.venv/bin/python -m pytest tests/test_horizon.py -q`; expected FAIL (`ModuleNotFoundError: fpl.horizon`).
- [ ] **Step 3:** Implement `fpl/horizon.py` as specified. "Finished" means every fixture of that gameweek is finished in `build_context(raw)`.
- [ ] **Step 4:** Add `--horizon K` to `backtest` in `fpl/__main__.py`: when given, run `run_horizon` for `K` in 1, 4, 8 (or only the given one), print `format_horizon`, and do not write `docs/backtest-results.md`.
- [ ] **Step 5:** `.venv/bin/python -m pytest -q`; expected 58 passed. Then `.venv/bin/python -W ignore -m fpl backtest --horizon 4 --day 2026-12-15`; expected a table with model correlation above last-5's.

### Task 2: Plan-level replay (D51, Q12)

**Files:**
- Create: `fpl/replay.py`, `tests/test_replay.py`
- Modify: `fpl/__main__.py` (new command `replay`)

**Interfaces:**
- Consumes: `data.build_context`, `projection.project`, `planner.build_problem`, `optimise.solve`, `state.TeamState`, `budget.selling_price`, `optimise.HIT_COST`, `optimise.MAX_FREE_TRANSFERS`.
- Produces:
  - `FormProjection(gws: list, per_game: dict, games: dict)` with `.mean(pid, gw) -> float` (= `per_game[pid] × games[(pid, gw)]`, 0 if absent) and `.gws`; `form_projection(ctx, gws) -> FormProjection` using each player's mean points over their last 5 history rows (0 with no history).
  - `weekly_points(raw: dict, week: int, starters: list, captain: int) -> float`: sum of `total_points` for rows with `round == week` over the XI plus the captain once more; 0 for a player with no row; no auto-subs, no vice.
  - `next_free_transfers(held: int, moves: int, hits: int) -> int`: `min(max(held - (moves - hits), 0) + 1, 5)`.
  - `ReplayResult(manager: str, points: list, hits: list, gws: list)` with `.net` (sum of points minus 4 × hits).
  - `replay(raw: dict, first_gw: int, last_gw: int, manager: str, settings: Settings, horizon: int = 8, planner: dict = None) -> ReplayResult`, `manager` in `"model"` or `"form"`, `planner` a dict of `Problem` field overrides (Task 3).
  - `compare_replays(a: ReplayResult, b: ReplayResult) -> tuple[float, float]`: mean and standard error of the weekly net difference.

Replay: at `first_gw` pick the best squad with no `start_squad` (wildcard mode) for £100.0m at that week's prices, then for each week `w` build `ctx` at `w`, project `w…w+horizon-1` (the model, or `form_projection`), build a `TeamState` (selling prices from `selling_price(paid, now)`, bank tracked, free transfers from `next_free_transfers`, `chips={}`), `build_problem` + `solve`, apply `plan.transfers[w]` and `plan.hits[w]`, score `weekly_points`. Default `sims=2000` in replay settings to keep it fast.

- [ ] **Step 1: Write failing tests** in `tests/test_replay.py`:
  - `test_form_projection_is_last_five_average_times_games`: a player with rows 2,4,6,8,10,100 has per-game 6.0 (last five), games 2 in a double week, 0 in a blank.
  - `test_next_free_transfers_follows_the_rule`: `(1,0,0)==2`, `(1,1,0)==1`, `(2,3,1)==1`, `(5,0,0)==5`.
  - `test_weekly_points_double_the_captain_and_score_a_missing_row_as_zero`.
  - `test_replayed_squad_stays_legal_and_within_budget_after_price_rises`: replay three weeks on toy raw data where every price rises 0.1 a week; each week's squad has 15 players, 2/5/5/3, at most 3 per club, and cost at selling prices ≤ budget.
  - `test_a_captain_who_did_not_play_scores_zero`.
- [ ] **Step 2:** run them; expected FAIL (module missing).
- [ ] **Step 3:** Implement `fpl/replay.py` as specified.
- [ ] **Step 4:** Add command `replay [--manager model|form|both] [--first 4] [--horizon 8] [--sims 2000] [--set name=value …]` to `fpl/__main__.py`. Output: per-week table of net points for each manager and Joshua's actual (`points − event_transfers_cost` from `entry_history`, labelled "Joshua, with chips, information only"), totals, and `compare_replays` mean ± se.
- [ ] **Step 5:** `.venv/bin/python -m pytest -q`; expected all pass. Run `.venv/bin/python -W ignore -m fpl replay --manager both --day 2026-12-15`; expected a table for GW4–15 and no solver error (every solve optimal).

### Task 3: Planner constants as settings (D53)

**Files:**
- Modify: `fpl/optimise.py` (`Problem` fields, `solve` objective at lines ~236–256), `fpl/replay.py`, `fpl/__main__.py`
- Test: `tests/test_planner_constants.py`

**Interfaces:**
- Produces: `Problem.week_decay: float = WEEK_DECAY`, `Problem.transfer_friction: float = TRANSFER_FRICTION`, `Problem.bench_weight: float = BENCH_WEIGHT`; `replay --set week_decay=0.8` etc. pass them through `planner`; `replay --horizon N` sets the horizon.

- [ ] **Step 1: Write failing tests** using `_toy_normal` from `tests/test_core.py`:
  - `test_defaults_leave_the_plan_unchanged`: objective and squads equal to a solve without the new fields.
  - `test_week_decay_zero_ignores_later_weeks`: with `week_decay=0.0`, the first week's transfers are the same whatever the later weeks' expected points are.
  - `test_bench_weight_raises_the_value_of_bench_points`: objective with `bench_weight=0.5` ≥ objective with `0.05`.
  - `test_zero_friction_never_makes_fewer_moves`: transfers with `transfer_friction=0.0` ≥ transfers with `2.0`.
- [ ] **Step 2:** run; expected FAIL (unexpected keyword).
- [ ] **Step 3:** Replace the module constants inside `solve` with the `Problem` fields; keep the constants as defaults.
- [ ] **Step 4:** `.venv/bin/python -m pytest -q`; expected all pass.

### Task 4: Free-transfer roll-over fix (D56, F41)

**Files:**
- Modify: `fpl/optimise.py` (roll-over constraint near line 225)
- Test: `tests/test_planner_constants.py`

- [ ] **Step 1: Write failing test** `test_a_plan_cannot_pay_a_hit_to_buy_a_free_transfer`: on a toy problem designed so a free transfer next week is worth more than 4 points (one upgrade in week 1, two in week 2 worth 8 each, 1 free transfer), assert for every week `plan.hits[w] == max(0, len(plan.transfers[w][1]) - plan.free_transfers[w])`. If the current solver already satisfies it on this problem, also assert the invariant on the existing toy problems and keep the test as a guard.
- [ ] **Step 2:** run; record whether it fails.
- [ ] **Step 3:** Make `hits[w]` exactly `max(0, moves − ft[w])` with a binary `over[w]`: `hits ≤ 15·over`, `hits ≤ moves − ft + 15·(1 − over)`, `moves − ft ≤ 15·over`, keeping `hits ≥ moves − ft`.
- [ ] **Step 4:** `.venv/bin/python -m pytest -q`; expected all pass. Re-solve the GW12–16 states in `data/gw*-scenarios.pkl` before and after (`best` plan objective and transfers) and note any difference; also note the solve time (must stay near 20 s per solve).

### Task 5: Diagnoses (D52, D54, D55)

**Files:**
- Create: `fpl/diagnose.py`, `tests/test_diagnose.py`
- Modify: `fpl/__main__.py` (command `diagnose bench|chips|prices`)

**Interfaces:**
- Produces:
  - `bench_vice_value(samples: dict, starters: list, bench: list, captain: int, position: dict) -> dict` with keys `autosub` (mean points auto-subs add per week), `vice` (mean points the vice-captain's armband adds when the captain scores 0) and `planner_assumes` (`BENCH_WEIGHT × bench expected points`). Bench order: outfield by descending mean, goalkeeper replaces only a goalkeeper; a substitution must keep 3–5 DEF, 2–5 MID, 1–3 FWD; vice = the starter with the next-highest mean; a player "did not play" when his simulated points are 0 (approximation, stated in the output).
  - `triple_captain_table(plan, proj) -> dict[int, float]`: gw → the captain's expected points (what a Triple Captain adds that week).
  - `price_flow_table(raw: dict) -> list[dict]`: for each player and consecutive weeks `g`, `g+1` from history rows: `flow = crowd_flow(transfers_balance, selected)` at `g`, and the change in `value` from `g` to `g+1` in tenths; plus a summary of the mean change by flow bucket (≤ −0.05, −0.05…0.05, ≥ 0.05) and the share of weeks the price moved.
  - `diagnose chips`: loads the state with `overrides={"chips": {"bboost": [[20, 23]], "freehit": [[20, 23]]}}`, prints `bench_boost_timing` and the Free Hit scores for GW20–23 on the 8-week plan, and `triple_captain_table`.

- [ ] **Step 1: Write failing tests:**
  - `test_autosub_replaces_a_starter_who_scores_zero_only_with_a_legal_formation`: a starter DEF with 0 simulated points and a bench MID with 4 gives +4 only if the formation stays legal, 0 otherwise.
  - `test_vice_adds_his_points_only_when_the_captain_scores_zero`.
  - `test_triple_captain_table_is_the_captains_expected_points`.
  - `test_price_flow_table_pairs_each_week_with_the_next_weeks_price_change`.
- [ ] **Step 2:** run; expected FAIL.
- [ ] **Step 3:** Implement `fpl/diagnose.py` and the `diagnose` command (read-only; it never writes files except printing).
- [ ] **Step 4:** `.venv/bin/python -m pytest -q`; expected all pass. Run `diagnose bench`, `diagnose chips`, `diagnose prices` on `--day 2026-12-15`; each prints a table without error.

### Task 6: Run it for real and record (D50–D55)

**Files:** Modify `docs/2026-11-27-fpl-model-spec.md` (A7 results), `docs/2026-12-15-code-review.md` (R-rows status).

- [ ] **Step 1:** Run `fpl backtest --horizon 1`, `--horizon 4`, `--horizon 8` and `fpl replay --manager both` on the 15 Dec cache. Record correlation, bias and slope by horizon, and net points with mean ± se.
- [ ] **Step 2:** Run `fpl replay --manager model --set week_decay=…` for 0.8, 0.9, 1.0; `transfer_friction` 0, 0.5, 1.0; `bench_weight` 0.05, 0.15, 0.3; `--horizon` 4, 6, 8. Record net points and mean ± se against the defaults. Anything inside noise stays at its default and is logged as tested (D53).
- [ ] **Step 3:** Run the three diagnoses; record the numbers.
- [ ] **Step 4:** Write the results into A7 as findings F46 onward and mark D50, D51, D53, D56 with results; update the R-rows. For D52, D54, D55 write the candidate fixes with their numbers as multiple-choice options for Joshua; nothing is adopted.
- [ ] **Step 5:** `.venv/bin/python -m pytest -q` passes. Report to Joshua; wait for his choices and for him to ask for the commit.
