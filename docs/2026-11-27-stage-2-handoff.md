# Stage 2 hand-off

27 Nov 2026, 16:00 IST. Written at the end of the stage 1 session for the session that does stage 2.

## Bottom line

Stage 1 is committed (`58e054a`). It projects points for GW12–19 and plans the squad, XI, captain, transfers and Bench Boost. Stage 2 does three things Joshua chose: **(1) a full backtest and tuning, (2) fix the under-rated attackers, (3) fuller rank-risk numbers.** Each part gets one commit, made only when Joshua asks, with no co-author lines and nothing pushed.

## GW16 dry run (15 Dec 2026)

Joshua ran the GW16 plan early, for fun. Not the real run: he runs it around 19 Dec, so news and prices will have moved.

| Item | Value |
|---|---|
| Plan | Tavernier (BOU) → Gibbs-White (NFO), 0 hits, captain Gibbs-White 5.7 (Groß 5.6). Roll scores 58.3 v 59.5, sd 12.6: a coin flip. |
| Why | Model GW16–23: Tavernier 29.1, Gibbs-White 40.4. Goal share 15.2% v 20.5% at the same 0.36 xG/90; Tavernier was taken off early in GW13–15 (28, 75, 71 min) and his xGI fell to 0.04–0.31. |
| Correction | The "six conceded" was Coventry (0-6 v Villa), not Bournemouth. Tavernier is a midfielder. BOU host Coventry in GW16. |
| Open | No team news found. Not checked: why the model sells Tavernier rather than Rogers. Decision is Joshua's. |

## Review and spec A7 (15 Dec 2026)

Joshua asked how to make the model better and for a code review. Findings: `docs/2026-12-15-code-review.md`. Plan: spec A7 (D47–D60, approved 15 Dec 2026; decisions stay provisional until measured). Prediction is at its ceiling (correlation about 0.39, a perfect model with this spread about 0.39), so A7 goes decision layer first, then fixes, past-season data, evaluation. GW16 freeze: no model or planner change on `main` before he runs GW16 (about 19 Dec); work goes on a branch.

## A7 part 1 built (15 Dec 2026)

On branch `a7-part1`, not committed, `main` untouched (GW16 freeze). New commands: `fpl backtest --horizon K`, `fpl replay`, `fpl diagnose bench|chips|prices`. Results are in spec A7, F46–F52. Headlines: replay model manager 769 v last-5 form 486 net points over GW4–15 (+23.6 ± 4.4 a week); planner constants (`WEEK_DECAY`, friction, bench weight, horizon) are all inside noise; auto-subs are worth about 4.3 points a week against 0.78 in the planner. Joshua's choices on D52, D54, D55 are open.

## Update after GW15 (15 Dec 2026)

GW14 and GW15 results against the plan. GW15 figures are before FPL's final data check.

| Item | Value |
|---|---|
| GW14 (Bench Boost) | 73 pts, plan 72.5, average 48. |
| GW15 (Free Hit) | 51 pts, plan 63.7, average 52. The squad it replaced would have scored 57, both with the pre-deadline roll XI (captain Barnes) and with captain Tavernier. |
| Lesson | A Free Hit 9.6 ahead on expectation (sd 18.9, about a 3 in 10 chance of losing) still lost by 6. No model change from one week. |
| Watch | Rudoni (projected 5.4, scored 2; Coventry lost 0-6 to Aston Villa): check how Villa's attack was rated. |
| Kept | Captain and picks stay on maximum expected points (15 Dec). |
| Retest after GW19 | The A6 list below, plus the Watch row. |

## Update after A6 part 3 (2 Dec 2026)

Part 2 is committed (`753d6e2`). Part 3 (D45, odds) is built and tested, not adopted, and not committed.

| Item | Value |
|---|---|
| Source (Q10) | football-data.co.uk: this season's results with pre-deadline odds, and the coming fixtures. Free, no account, no licence stated (personal use, with credit). |
| Result | Odds predict team xG better than the ratings but GW8–12 actual goals worse, so player predictions fail D34 at every weight (0.25: −0.0030 / −0.0015). Over GW4–12 pool correlation rises (0.4085 → 0.41+). Rejected for now; `odds_weight` stays 0 and odds are fetched only when a weight is set. |
| A6 status | All parts done. Retest after GW19: D36, D37 (`ppg_weight`), D38, D41, D44 (with F32), D45 (`odds_weight`), negative-binomial shapes. |
| Next | Commit part 3 when Joshua asks. Then the GW14 plan (`fpl plan --refresh`, which now also fetches the field). |

## Update after A6 part 2 (2 Dec 2026)

A3 is committed (`41864ad`). A6 part 2 is built, not committed. Details in the spec, D39–D44 and F32–F34.

| Item | Value |
|---|---|
| Adopted | D42 crowd (`crowd_weight` 5; GW8–12 correlation +0.018, squared error −0.12; live: unflagged players only). D43 yellow-card bans (live). D39 penalty-taker changes from daily snapshots (live; Barnes +4.0 over GW13–20). |
| Not adopted | D44 defcon by opponent (fails correlation; F32), D40 (closed: shares already cancel the opponent), D41 (deferred to GW19: no short gaps yet). |
| Checks | 47 tests pass; `backtest-results.md` regenerated; full plan on 1 Dec data: every solve exact, 128 s. |
| Retest after GW19 | D36, D37 (`ppg_weight`), D38, D41, D44 with F32, negative-binomial shapes. |
| Next | Commit part 2 when Joshua asks. Then part 3 (odds, D45): source, terms and history put to Joshua first (Q10). |

## Update after A3 (2 Dec 2026)

A6 part 1 is committed (`df8deec`). A3 (the field, D21–D24) is built and checked, not committed. Details in the spec, D21–D24.

| Item | Value |
|---|---|
| Field | `fpl/field.py`: 1,000 managers around Joshua's rank (×0.68–1.36), cached under `data/raw/<day>/field/`. Picks are rebuilt as made: the API reports them after auto-subs. |
| Check (D23) | `fpl field-check`: 85.3% inside the 10–90% range on GW9–12 (4,000 manager-weeks). Last week's picks under-state the field by about 1.2 a week. |
| Risk (D24) | `fpl plan --risk R`, mean − R × variance against the field, exact in the solver. The report adds a lower-risk plan (0.02) and each plan's mean ± sd and chance against the field. `fpl plan` fetches the field (about 6 min the first time each week; `--no-field` skips it). |
| GW13 check (information only) | Best plan +10.8 ± 16.0 against the field; lower-risk plan Vuskovic → Hill, +9.2 ± 13.0, −0.4 over 8 weeks. |
| Next | Commit A3 when Joshua asks. Then A6 part 2 in the D46 order: D44, D40, D41, D42, D43, D39. Then part 3 (odds, Q10). |

## Update after D35 (1–2 Dec 2026)

D35 is built and measured; the result and the D34 and D35 revisions are in the spec (A6: C6–C9, F26–F31, D34, D35). Not committed: A6 part 1 is one commit, made when Joshua asks.

| Item | Value |
|---|---|
| Adopted (defaults) | `goals_shape` 20, `defcon_shape` 30, `other_share_measured` 1, `saves_prior` 32. |
| Rejected | Ridge pairs (32 / 4 kept), goal-rate correction, Dixon–Coles (ρ 0.000, not built). |
| Bar change (D34 revised) | MAE is no longer a gate: it rewards the median. Gates are correlation (GW8–12, ≥ −1 se, each seed) and bias by position (GW4–12, no position moves away from 0 by more than 1 se). `fpl compare` prints both. Check weeks are now 5 (`CHECK_WEEKS`). |
| Target change (D35 revised) | GKP and DEF are judged by the slope among players who played and by bias, because the pool slopes come from absences the backtest can't see (F28). |
| D35 v A5 | Correlation +0.0005 / +0.0001; squared error −0.016 / −0.015; bias GKP −0.32 → −0.28, DEF −0.06 → 0.00, MID −0.14 → −0.09, FWD −0.13 → −0.09. 36 tests pass. `docs/backtest-results.md` regenerated. |
| D36–D38 (2 Dec) | No change adopted: no form beyond the 8-week rating, blend 0.7 is as good as any, points per game over-spreads attack from weight 0.2 (`ppg_weight` stays off), no per-team home effect yet. All to retest after GW19. Numbers in the spec. |
| Next | A6 part 1 is complete and ready to commit when Joshua asks. Then A3 (the field, D21–D24), then part 2, then part 3. |

## Update after A6 approval (1 Dec 2026)

A6 (more features, 3 parts) is approved and written in the spec, but not committed: it goes in with part 1's commit (D33). Read A6 in the spec first: C1–C5, F18–F25, D33–D46.

| Item | Value |
|---|---|
| GW13 | Decide at 22:00 IST on 1 Dec (deadline 00:00 IST). Search Brighton's pre-Bournemouth press conference for Vuskovic news. Rerun `fpl plan --refresh`; if FPL still shows 75% and the news is bad, add an override in `config.local.json` (never print it). Put the transfer and captain to Joshua as multiple choice. 1 Dec 10:15 plan: Ødegaard → Barnes, captain Barnes 5.5 (Rogers 5.3), Bench Boost GW14, Free Hit GW15. With attack ridge 16 or 8 it flips to Vuskovic → Hill, captain Rogers. Every option is within 1 point. |
| GW13 decided (1 Dec, 22:20 IST) | Ødegaard → Barnes, captain Barnes, vice Rogers. XI 3-4-3 (Muharemović and Calvert-Lewin start; Groß and De Cuyper benched). No override: Hurzeler was "hopeful" on Vuskovic, and FPL showed 75%. 22:04 rerun: best 327.0, roll 326.0, every solve within 0.1%. Information-only check: Barnes ≥ Rogers on attack ridge 32/16/8. The 10:15 "captain Rogers" flip only came from a plan that didn't buy Barnes. |
| D35 diagnosis | Done 1 Dec: clean sheets are under-predicted about 22% (a Poisson goals draw is too narrow). Attack ratings are too flat (1.87), defence slightly wide (0.81). Numbers are in the spec, D35. |
| D35 next | Build the 6 candidates as settings, in order, and test each with `fpl compare` on 1 Dec data against the D34 bar. Joshua picks from multiple choice. |
| Then | The rest of part 1 (D36–D38), then A3 (the field), then part 2, then part 3 (odds). |

## Update after A5 (30 Nov 2026)

A5 (approved 30 Nov) is built, verified and committed (the commit after `4855a7a`). Details and numbers are in the spec, A5.

| Item | Value |
|---|---|
| Planner | Plans normal weeks from Joshua's real state: free transfers (rule checked on his whole season), bank, chips left. Bench Boost and Free Hit are chosen in the plan. The Free Hit week is found by solving each option. 8-week rolling horizon. `--wildcard` for wildcard weeks. GW13 run: 1 min 20 s, every solve exact. |
| F13 team ratings | Attack ridge 32, defence ridge 4. Team xG slope 0.34 → 0.75. |
| F14 forward assists | Position factor on assist weights. Forwards 0.50 → 1.05 of actual assists. |
| Overall | GW8–11 correlation +0.005 to +0.006 (± 0.004) over A4; all weeks 0.398 → 0.395. |
| Tools | `fpl compare --set name=value` (bar measures on 2 seeds); team goals calibration section in `backtest-results.md`. |
| Open | GKP (1.35) and DEF (1.15) slopes overshoot. GW12 isn't final in the 30 Nov data, so model comparisons use the 27 Nov data. |
| GW13 (deadline 2 Dec 00:00 IST) | Plan on 30 Nov data: Bench Boost GW14, Free Hit GW15 (+3.1 over no Free Hit). This week's transfer is a tie: Vuskovic → Hill (326.9, captain Rogers) and Ødegaard → Barnes (327.0, captain Barnes) are within the solver's tolerance; rolling is 326.4. Joshua is waiting for Vuskovic news (75%, ankle); rerun with `--refresh` before deciding. |
| Wildcard path | `--wildcard` checked on 30 Nov data: 7 scenarios in 4.5 min, all exact. |
| Next | Part 3 (D21–D24). |

## Update after part 2 (27 Nov 2026)

Part 2 is built, not yet committed. Amendment **A4** (approved) holds the evidence: findings F8–F14 and decisions D25–D26.

| Item | Value |
|---|---|
| D20 result | The top-30 xGI attackers aren't under-rated (−0.20 ± 0.29 pts a game). The "+3 pts" came from filtering on 60+ minutes and from choosing the three names after the fact. |
| Real problem | Midfielders were over-spread (slope 0.72). Bounding tests put most of it in the minutes model: p_start was a raw frequency stuck at 0 or 1. |
| Fix (D26) | p_start is shrunk towards the position's start rate with `start_prior` = 0.5 pseudo-games. A player with no starts takes the position's 60+ chance and start minutes. |
| Backtest, seed 12 | MID slope 0.72 → 0.90, DEF 0.87 → 1.06, FWD 0.91 → 1.16. GW8–11 correlation +0.0016 ± 0.0022, MAE −0.0166 ± 0.0039. All weeks: correlation 0.400 → 0.398, MAE 1.863 → 1.855. |
| Kept (D25) | `docs/backtest-results.md` now has points by source (group, other MID/FWD, everyone) and the slope by position. |
| Tests | 15 pass (4 new: start shrinkage, start base rates, actual sources reconcile, predicted sources sum to the projection). |
| Logged, not fixed | Team ratings are over-spread (F13). FWD FPL assists come out at about half of actual (F14). DEF and FWD now overshoot. Midfielders predicted 5+ are still about 1.4 over (17 games). |
| Committed | `68783db` (part 2). |
| Plan rerun (27 Nov, 16:46 IST) | Done with D26. The totals are about 19 pts lower: nailed starters now have a 0.9 start chance, which partly counts injury risk twice with live flags on. The model's 2-change pick became Raya → Tzolakis + Vuskovic → Hill. Scored head to head, Joshua's pair (Raya → Tzolakis + Isak → Calvert-Lewin) gets 57.9 in GW12 against 57.0, and +0.83 ± 8.08 on the same simulated matches (better in 50%). Over GW12–19 it's 345.3 against 346.0. Joshua kept his pair, with captain Groß and Bench Boost in GW13. GW12 XI set to the model's 5-3-2 (Gabriel and Wirtz start; Rogers and Evanilson benched, +1.42 ± 7.59), vice-captain Calvert-Lewin. |
| Next | Part 3 (D21–D24) in a new session. |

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
| A4 | 27 Nov 2026 | Part 2 result: D20 group not under-rated; start-chance shrinkage (D26) and point-source split kept (D25); D4, D15, D20 revised; Q4 answered | approved (27 Nov 2026) |
| A5 | 30 Nov 2026 | Normal-week planner (D27–D29), team ratings F13 (D30), forward assists F14 (D31), order D32; D10, D15 revised | approved (30 Nov 2026) |
| A6 | 1 Dec 2026 | More features in 3 parts: team ratings (D35–D38), player features (D39–D44), odds (D45); bar D34, order D46; A3 moves after A6 part 1 | approved (1 Dec 2026) |
