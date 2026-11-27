# Stage 2 hand-off

27 Nov 2026, 16:00 IST. Written at the end of the stage 1 session for the session that does stage 2.

## Bottom line

Stage 1 is committed (`58e054a`). It projects points for GW12–19 and plans the squad, XI, captain, transfers and Bench Boost. Stage 2 does three things Joshua chose: **(1) a full backtest and tuning, (2) fix the under-rated attackers, (3) fuller rank-risk numbers.** Each part gets one commit, made only when Joshua asks, with no co-author lines and nothing pushed.

## Update after part 1 (27 Nov 2026)

Part 1 is done and committed (the commit after `58e054a`). **Part 2 starts in a new session.** Spec amendments A1–A3 are approved, so part 2 follows **D20** and part 3 follows **D21–D24**. Don't re-ask those choices.

| Item | Value |
|---|---|
| Tests | 11 pass, including the look-ahead ban (D19) and the walk-forward rule (D17) |
| Backtest | `.venv/bin/python -W ignore -m fpl backtest --day 2026-11-27` (about 5 s, writes `docs/backtest-results.md`). `--tune` takes about 3 min. |
| Results, GW4–11, pool of 3,056 player-games | model correlation 0.400 and MAE 1.86; both baselines 0.33 and 2.01. The model wins on correlation in 7 of 8 weeks (GW6 is the exception) and on MAE in all 8. |
| Tuning | `minutes_half_life` 4 → 2 and `ridge` 4 → 1 (Joshua, 27 Nov). A re-tune from the new defaults passed nothing more. Simulation noise is about ±0.001 in correlation (seeds 12 / 1 / 2). |
| Look-ahead fix | Price and team at the time, flags off, later scores hidden. Worth 0.001 of correlation. |
| Weak spots seen | Players predicted at 0–1 pts actually scored 0.96 against 0.43 predicted. The £9m+ group is only 5 players (too small to read). |
| To do before the GW13 deadline | Rerun `fpl plan`: the new defaults change the projections. |

**Part 2, first steps (D20):**

1. Extend `backtest.week_rows` to keep predicted points by source (appearance, goals, assists, bonus, clean sheets, defcon, cards). That needs `simulate_side` to return the parts as well as the total. Actual points by source come from the history rows (`goals_scored`, `assists`, `bonus`, `clean_sheets`, `defensive_contribution`, `minutes`).
2. Group: each week, the top 30 MID/FWD by xG + xA per 90 with 450+ minutes before it. Compare them with everyone else.
3. The biggest gap names the part of the model to fix. Put the candidate fixes to Joshua as multiple choice (spec Q4). Keep a fix only if it halves the group's gap in walk-forward checks without breaking the D17 noise rule overall.

The text below is the original hand-off, kept as written.

## Read first

1. `~/.claude/CLAUDE.md`, Joshua's standing rules. Ask every decision as multiple choice with one option recommended. Verify claims instead of agreeing. Spec before code.
2. `docs/2026-11-27-fpl-model-spec.md`. It's approved, so changes go in as **amendments A1, A2, …**: never delete a decision, mark it revised with a date. Use the `decision-spec` skill.
3. `README.md` for setup and commands.

## State at hand-off

| Item | Value |
|---|---|
| Tests | 9 pass (`.venv/bin/python -m pytest -q`) |
| Full plan run | about 4.5 minutes (`.venv/bin/python -W ignore -m fpl plan`) |
| Data cache | `data/raw/2026-11-27/` (all 461 player histories, git-ignored). `data/gw12-scenarios.pkl` holds the last run. |
| Local config | `config.local.json`: team ID, draft IDs, overrides (git-ignored; key names only, don't print it) |
| Joshua's GW12 choice | 2 changes from the draft: Raya → Tzolakis, Isak → Calvert-Lewin. Captain Groß. The plan has Bench Boost in GW13 and Haaland in around GW15. Wildcard used in GW12; Bench Boost and Free Hit are left until GW19. |

## Evidence so far

| Check | Result |
|---|---|
| GW9 / 10 / 11, all players, correlation with actual points | model 0.50 / 0.51 / 0.40; last-5 points per game 0.47 / 0.46 / 0.34; season points per game 0.42 / 0.46 / 0.33 |
| Same weeks, mean absolute error | model 1.49 / 1.58 / 1.72; last-5 1.58 / 1.67 / 1.81 |
| Total predicted vs actual points, GW9–11 | 863 / 872 / 871 against 878 / 916 / 944 |
| Settings sweep, GW6–11 (ridge 0.5–4, prior 2–8 90s, half-lives 4–20) | correlation moved by under 0.005; mean error by under 0.01. Defaults kept. |
| Players with 60+ minutes, GW5–11, actual minus predicted | about +1 pt for all groups (expected: playing 60+ is good news). Price ≥ £9m: −0.6. |
| Haaland (60+ min, GW5–11) | predicted 5.9, actual 5.6 |
| Isak / Wirtz / Evanilson | predicted 3.9 / 3.9 / 4.3, actual 6.8 / 6.9 / 7.3 |

The scratch scripts used for these checks were not kept. Stage 2 should rebuild them as a proper `backtest` command.

## Part 1 — Full backtest and tuning (spec D11)

- Add `python -m fpl backtest`: for each GW from 4 to the latest finished one, rebuild from data before that GW with `build_context(raw, as_of_gw=g)` and `project(..., use_flags=False)`. Compare against actual points.
- Report: correlation, mean error, calibration by bands of predicted points, and results by position and price band, all against the two baselines. Write the results to `docs/` so they're tracked.
- **Known look-ahead to remove:** `players.py` picks the prior's peer group using **today's** price (`Player.price`). Use the price at the time instead (`value` in each history row).
- Tune on early weeks and check on later ones (the spec says GW4–9, then GW10–11). Treat changes smaller than the week-to-week noise as no change.
- Things worth tuning: `rate_half_life`, `minutes_half_life`, `team_half_life`, `PRIOR_NINETIES`, `teams.RIDGE`, `teams.XG_BLEND`, `simulate.BPS_NOISE`.

## Part 2 — Under-rated attackers

Isak, Wirtz and Evanilson came in about 3 pts per game under their actual scores. Before changing anything, find which part of the model is responsible. Compare predicted with actual for goals, assists, bonus, minutes and clean sheets separately. Ideas to test, not conclusions:

- `goal_share` divides by team xG while the player is on the pitch. That may be unfair to players who come off early or play in high-xG teams.
- The prior pulls hard after only about 5 weighted 90s (`PRIOR_NINETIES = 4`).
- Finishing skill: a goals-minus-xG adjustment, heavily shrunk.
- Assist allocation: FPL gives 0.94 assists per goal against xA's 0.6 of xG, so shares are only relative weights (see the D8 note in the spec).
- Check the whole group of high-xGI attackers, not just these three.

## Part 3 — Fuller rank-risk numbers (spec D9)

- Today `risk.py` estimates the field from `selected_by_percent` × 11/15, and captaincy is guessed. The absolute "vs field" number wasn't believable (+20), so the report now shows only the spread against the field, and comparisons with the draft on the same simulated matches.
- Joshua said yes to using real ownership. Options to put to Joshua as multiple choice: sample top-10k managers' picks from the public `leagues-classic/314/standings` and `entry/{id}/event/{gw}/picks` endpoints (needs a polite request rate and a sample size), or keep the estimate and only calibrate captaincy.
- Then, if the numbers support it, add an optional risk setting to the optimiser (spec D9 mentions this).

## Known issues not in scope (tell Joshua, don't fix unasked)

- Each optimiser solve takes about 75 seconds, and a full run does about 7 solves.
- Free transfers after the wildcard are assumed to be 1 in GW13.
- numpy 2.0 on macOS prints spurious matmul warnings, hence `-W ignore`. The results were checked to be finite.
- Penalty and set-piece takers are covered only through their history (spec D7, revised). A change of taker needs a manual override.
- `report.py` has some lines longer than 100 characters.

## Suggested order

1. Read the files above, then ask Joshua the open choices as multiple choice. For example: how far back the backtest goes, the success measure, and the ownership sampling plan.
2. Write amendment A1 (backtest and tuning), A2 (attacker fix) and A3 (rank risk) to the spec. Get approval.
3. Build part 1 first, since parts 2 and 3 are measured with it. Show the test output and the backtest numbers as evidence.

## Amendments

| # | Date | Changes | Status |
|---|---|---|---|
| A1 | 27 Nov 2026 | Part 1 backtest and tuning: D16–D19 in the spec; D3, D11, D15 revised | approved (27 Nov 2026) |
| A2 | 27 Nov 2026 | Part 2 attacker diagnosis: D20; the fix is chosen later (Q4) | approved (27 Nov 2026) |
| A3 | 27 Nov 2026 | Part 3 field from 1,000 managers near Joshua's rank: D21–D24; D9, D15 revised | approved (27 Nov 2026) |
