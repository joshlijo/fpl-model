# A8 — Code review of `fpl/`, and what to do about it

19 Dec 2026 · status: **approved by Joshua, 19 Dec 2026 (Q17, Q18, Q21); decisions provisional; no code yet** · amends `docs/2026-11-27-fpl-model-spec.md` (A1–A7 approved; this is A8) · numbering continues from D64, F57, C13, Q16

## Bottom line

Four read-only reviews of `fpl/` (about 4,200 lines, branch `a7-part1` at `0d7b27a`) gave 40 findings. 13 are rated important. Nothing was run by the reviewers, so every finding is a hypothesis until `fpl compare` or a test confirms it (D32, C13). I checked four on the 19 Dec data. One changes what you see in the weekly report today (the lower-risk plan's "−21.2"). One is a model question that your own earlier tests argue against (elite attackers under-projected). A8 puts the fixes in order, each with a bar, and changes no code until you approve it. No model change goes in on a deadline day (D46, D48).

## Conflicts raised before the decisions

| # | Conflict | Resolution |
|---|---|---|
| C14 | The A7 handoff says Joshua runs the GW16 plan **from `main`** (D48). On 19 Dec the plan was run from the checked-out branch `a7-part1`, which differs from `main` in 12 files under `fpl/` (simulated bench, Triple Captain table, red cards, past-season archive). | I re-ran the plan on `main` (`2b94b97`) from a copy, same 19 Dec cache. Same transfer (Tavernier → Gibbs-White, £0 hit), same captain, same XI and bench. Expected points 59.9 on `main`, 59.4 on the branch. The GW16 call does not change. Recorded as F58. D79 stops it recurring. |
| C15 | In this session Claude said the model is "wrong" about Haaland and elite attackers. Spec A4 (F8, F9) tested exactly that on the top-30 xG+xA group and found them not under-rated. D11's check had Haaland predicted 5.9, actual 5.6. The 15 Dec backtest shows the group at +0.12 a game (predicted 3.53, actual 3.65) and goals +0.09. Past seasons are calibrated (F57, slopes 0.91–1.16). | The claim was too strong. What the data supports: one fixture where City's expected goals (1.62) sit well below their season average (1.98 xG a game), and a share that is shrunk (34% against 38.8%). That is a hypothesis about top attacks, not a measured bias. D66 tests it with the existing bars. |
| C16 | S2-1 (compressed attack ratings) pulls against D30 and A5. The team-goals check says predicted goals are **too spread** (xG slope 0.76), while the attack part alone is too compressed (slope 2.31) and the defence part too spread (0.73). A5 raised `attack_ridge` to 32 because the total was over-spread. | Fixing one part may undo what A5 fixed. D66 diagnoses the parts separately before any change, and uses D30's slope bar plus D34. |
| C17 | S2-6 (clean sheet counted over the whole match) is already decided. D57 (a) was **revised on 15 Dec 2026**: `clean_on_pitch` is off because the fix was worse on 105 past weeks (5 se). | Dropped from A8. Retest after GW19 stays as decided. |
| C18 | D46 and the fpl-gameweek skill: no model change on deadline day. D48: nothing on `main` before GW16, and the branch is not merged. | A8 is a document. Code work starts only after approval, on a branch, and nothing is merged on 19 Dec. |
| C19 | The 15 Dec review (R1–R15) overlaps. R10 (injury with no date), R11 (`fixtures_in` drops postponed matches) and R9 (crowd window) are already known. | A8 does not repeat them. S1-1 and S1-6 are a different bug in the same file (past dates rolling into next year). |
| C20 | The reviewers read the code and ran nothing; I checked four of 40. | D65: each fix is measured with the real commands before it is adopted. |

## Context

- The four reviews ran at the high level, one section at a time, on 19 Dec 2026: data and inputs, ratings and projection, decisions, reporting and evaluation. Findings are labelled S1-1 to S4-10 in the order each report listed them.
- The reports exist in this session only. The Appendix keeps each finding's file, line and one-line summary, so they are not lost.
- Joshua made the GW16 transfer (Tavernier → Gibbs-White) and followed the plan.

## Findings

| # | Finding | Evidence | Checked |
|---|---|---|---|
| F58 | The GW16 plan ran from `a7-part1`, not `main` (C14). `main` gives the same decision. | `git diff --stat main a7-part1 -- fpl`: 12 files. Re-run on `main` from `git archive`, same cache. | yes |
| F59 | City's expected goals v Hull (H) are 1.62 in the model, against 1.98 a game over the season (Hull concede 1.47, league 1.53). Haaland's goals are 0.55 a game against 0.77 xG per 90, and his share of City's xG is 34.1% in the model against 38.8% in the data. One fixture only. | `data/gw16-scenarios.pkl`; `match_xg` on the 19 Dec cache | yes, one fixture |
| F60 | The "Lower-risk plan" does not get D52's bench and vice values, so its planner score reads 321.0 against 342.2 for the best plan. A transfer ranking made without those values gave 321.3 for the same move. The −21.2 is not a real cost of lower risk. | `planner.py:115`; `reports/gw16-plan.md`; scratchpad ranking | yes |
| F61 | A finished fixture whose player histories are not loaded gets xG 0. Today 0 of 150 finished fixtures are affected. A run just after a weekend could be. | `match_xg` count on the 19 Dec cache | yes (not firing) |
| F62 | The cache is per day and includes the user's own picks. The 11:19 IST plan was built from the pre-transfer squad. | `api.py:25` | read only |
| F63 | The field sample may include Free Hit squads (GW15 was a Free Hit week). The "chance to beat the field" (77%) could be distorted. How many of the 1,000 managers played a chip is not measured. | `field.py:135` | no |
| F64 | At group level the model does not under-predict elite attackers (C15). | `docs/backtest-results.md` (15 Dec): group 3.53 v 3.65 | yes (existing result) |
| F65 | The archive look-ahead (S1-5) is real but moves nothing in the pooled past-season results. Players with no rows before a cutoff are never in the backtest pool, and with no minutes the model drops them. Three D64 retests rerun after the fix give the same numbers to four decimals. | `fpl compare --seasons 2023-24,2024-25,2025-26`, before and after the D77 change | yes |
| F66 | On every past season the attack part of the team ratings is compressed, not only this one: log xG on the attack rating has slope 2.95 (2023-24), 3.34 (2024-25), 2.95 (2025-26), and 2.31 in the 15 Dec results for 2026-27. The defence part is near 1 (1.09, 1.02, 0.87) and total team xG is calibrated (slope 1.07, 1.01, 0.88). So the compression is a standing feature of the fit, which supports a real D66 diagnosis. It does not show the player projections are biased (F64). | `fpl compare` output, `docs/backtest-results.md` | yes (existing runs) |

## Decisions

Status is **provisional** for all of them (no evidence yet beyond the table above). "(Claude's call)" means I chose; "(Joshua)" means you must.

| # | Decision | Why | Options considered | Status |
|---|---|---|---|---|
| D65 | **Findings are hypotheses.** Every fix below is measured with the real commands (`fpl compare`, `fpl backtest --season`, tests), not scratch scripts. A model change needs D34 and D49, and pooled D64 on the usable past seasons. A fix that changes no output on the 19 Dec cache needs only tests. | C13, C20, D32. | Trust the reviewers | provisional (Claude's call) |
| D66 | **Top-attack ratings (S2-1).** Diagnose first, as D30 does. Split the team-goal error into attack, defence and home on GW4–15 and on the three usable past seasons, with the top-6 attacks shown on their own. Candidates, if there is a gap: separate attack and defence ridges (`attack_ridge` and `defence_ridge` tested on their own); scale the player's goal share by the team's predicted over historical xG; leave it. **Bar:** D30's slope (team xG on predicted goals) not worse than 0.76, attack slope moves towards 1, the top-30 group gap (F64) not worse, D34 pooled and D49. Haaland is not a bar. | C15, C16. The chance of a real top-attack effect is open. | Change `attack_ridge` now (C16 says it may undo A5); do nothing | provisional (Joshua chooses the candidate after the numbers) |
| D67 | **60+ minute starts (S2-3).** A 60+ start uses the mean of all starts. Diagnose: mean minutes of 60+ starts against `start_minutes` per player, and the size of the bias for rotation players. Fix only if it passes the bar. **Bar:** D34, and predicted against actual minutes for p60 under 0.8. | Rotation players may be double-penalised. | Leave | provisional |
| D68 | **Priors and empty history (S2-4, S2-5, S2-7).** A player is left out of his own price-band prior, and an empty band falls back to the position prior. A player with no history rows is shown in the report as "no data" with the position's start rate, not as 0.0 silently. A missing `total_players` gives no crowd signal. **Bar:** output unchanged on 19 Dec except the named cases; tests. | Silent zeros hide players from the optimiser. | Leave | provisional |
| D69 | **Provisional-fixture xG (S2-2).** When a finished fixture has no xG for a side, use goals as the target, or skip the fixture, and print how many. **Bar:** identical output on the 19 Dec cache (F61: none affected); test with a missing-xG fixture. | The failure appears right after a weekend, when the plan is run. | Wait for it to fire | provisional (Claude's call) |
| D70 | **Availability dates (S1-1, S1-6, S1-9).** A past return date is not rolled to next year unless it is a Dec→Jan rollover. A parsed date applies `chance_next` to the first week and compares with the match date, not the deadline. Yellow-card ban risk counts finished fixtures only. **Bar:** the 14 genuine 2027 returns in the 19 Dec data stay as they are; tests for stale dates. | S1-1 can rule a player out for a year. | Leave | provisional |
| D71 | **Data and cache safety (S1-2, S1-4, S1-8, S1-10).** Parse before writing to the cache, write atomically, warn when a cached `entry` file is older than 2 hours, handle a missing current or next gameweek, and download archive files atomically. **Bar:** no output change; tests. | F62. A bad response or an old squad quietly breaks the run. | Always refetch the user's own endpoints | provisional (Claude's call) |
| D72 | **Decision-layer fixes (S3-1, S3-2, S3-3, S3-8, S3-10).** The lower-risk plan gets the same D52 extras as the best plan (F60). Free Hit and Bench Boost timing compare risk-adjusted scores. The Bench Boost variable gets a lower bound. `chip_windows=None` keeps the old Bench Boost window. An empty field is treated as no field. **Bar:** at risk 0 the best plan is unchanged on the GW12–16 states (the D56 method); the lower-risk row then reads close to −0.2, as it does on `main` (322.2 against 322.4) rather than −21.2; tests. | F60 misleads the weekly read. | Leave | provisional |
| D73 | **Field sample (S3-4, S3-5, S3-9).** Count failed pick fetches and warn above 5%. Measure how many sampled managers played Free Hit, Triple Captain or Bench Boost last week, and decide from that whether to correct their picks. The sampler uses `min(pages, band)`. **Bar:** D23's coverage stays between 70% and 90%. | F63: the number is unknown, so measure before acting. | Correct without measuring | provisional |
| D74 | **Buy-back price (S3-7).** A player bought again after being sold is priced at today's price. Low priority. **Bar:** plans unchanged where no buy-back happens. | Overstates budget slightly. | Leave | provisional (Claude's call) |
| D75 | **Tooling for the retests (S4-1, S4-3, S4-4, S4-9).** `replay` baseline uses the same default simulated bench. `--set` casts to each setting's type and rejects `seed`. `compare` passes the effective `goals_shape` to the odds loader. `--tune` ignores NaN weeks. **Bar:** tests; no model output change. | The A6 retests after GW19 depend on these. | Work around them | provisional |
| D76 | **Crash guards and report text (S1-3, S1-7, S2-8, S2-9, S2-10, S3-6, S4-2, S4-5, S4-6, S4-7, S4-8, S4-10).** One commit: the odds loader skips a blank row, the price direction follows the likelihood, the yellow card uses `scoring.yellow`, history rows use a fixture dict, recency is clamped, an infeasible wildcard template is skipped, empty week ranges exit with a message, the captain table tolerates a missing summary, and the report text reads `WEEK_DECAY`. **Bar:** tests; no model output change. **Built, with one change (19 Dec 2026):** the yellow-card half of S2-8 was built here; the phantom-assist half does change model output, so it was split out and chosen by Joshua from three options (rate per team goal, skip own-goal events, leave it). He chose the rate per team goal: `league_assist_rate` divides assists by player goals plus own goals (19 Dec cache: 373 assists, 401 player goals, 18 own goals, so 0.93 becomes 0.89; assists were overstated by about 4.5%). Built as `a0f7949`, failing test first, 171 tests pass. | Nits that fail loudly or quietly. | Leave | provisional |
| D77 | **Archive look-ahead (S1-5).** For a player with no rows before the cutoff, the archive gives the season's final price and club. Store the first-row values instead. Then re-run the D64 retests and say whether any result moves, including the `clean_on_pitch` decision (5 se). **Bar:** every D64 result restated, with its change. | D64 rests on the archive, so this comes before any new use of it. | Leave | provisional |
| D78 | **Order.** D77 → D69, D71 → D72 → D70 → D68 → D66, D67 → D73 → D74 → D75, D76. Each is one commit, made only when Joshua asks, on a new branch (Q17). D66 to D68 wait for D77. | Fix what the other decisions rely on first; model changes last, with the evidence from D77. | By severity only | provisional (Claude's call) |
| D79 | **Run the weekly plan from `main` until a merge is decided.** Add a check to step 2 of the fpl-gameweek skill: print the branch and refuse to plan from `a7-part1` unless told to. | C14. | Leave it to memory | provisional (Joshua). **Built (19 Dec 2026):** step 2 of `.claude/skills/fpl-gameweek/SKILL.md` prints `git branch --show-current` first; `63dac60` |

## D77 built (19 Dec 2026, branch `a8-d77-archive-lookahead` from `a7-part1`, committed as `186c1a4`)

- **Change.** `fpl/archive.py` now records each player's first row (price and club). The bootstrap element gets `cost_change_start` equal to last price minus first price, and `team_at_start`. `fpl/data.py` uses `team_at_start` only for a past cutoff where the player has no history; the live API has no such key. `now_cost` and `team` stay the last row's, as the existing test requires.
- **Tests.** Two new tests in `tests/test_archive.py`: a player with no earlier rows gets his first price (5.0, not 5.1; 4.5, not 4.6) and first club; a player with history is unchanged. The first test failed before the change. 111 tests pass (109 before).
- **Retests, 105 checked weeks (2023-24 to 2025-26), corr ± se, seeds 12 / 1, before → after:**

| Setting | Before | After | Moved? |
|---|---|---|---|
| `clean_on_pitch` 1 | −0.0010 ± 0.0002 / −0.0010 ± 0.0002 (MSE +0.0026 / +0.0027) | identical | no |
| `goal_level` 1 | +0.0001 ± 0.0003 / −0.0004 ± 0.0003 (MSE −0.0023 / +0.0012) | identical | no |
| `ppg_weight` 0.5 | +0.0009 ± 0.0027 / +0.0008 ± 0.0027 (MSE +0.0019 / +0.0022) | identical | no |

- **Rerun later the same day (19 Dec 2026).** The three remaining retests, `fpl compare --set`, seeds 12 / 1, before (`186c1a4^`) and after (`186c1a4`) on scratch worktrees. The output of each is byte-identical before and after:

| Setting | Weeks | Before and after | Moved? |
|---|---|---|---|
| `defcon_pressure` 0.2 | 35 (2025-26) | corr −0.0008 ± 0.0004 / −0.0010 ± 0.0004 (MSE +0.0051 / +0.0062) | no: worse, stays rejected |
| `defcon_own` −0.17 | 35 (2025-26) | corr −0.0008 ± 0.0005 / −0.0009 ± 0.0005 (MSE +0.0053 / +0.0054) | no: worse, stays rejected |
| `other_cards` off | 105 (3 seasons) | corr −0.0003 ± 0.0003 / −0.0002 ± 0.0002 (MSE −0.0010 / −0.0008) | no: neutral, adoption stands |

- **Reading.** No D64 result moves, so the archive look-ahead changes nothing in the retests and every D64 decision stands, including `clean_on_pitch` off (D57 a, revised). **Bar for D77: met for all six retests.** The `defcon` and `other_cards` figures differ from the D64 table in the last digit or two because that table was run before the later A8 commits; the reading is the same.
- **Method note.** The "before" numbers for `ppg_weight` came from a clean copy of the committed code, because I edited `fpl/` while the first run was still going. The "after" runs used the working tree.

## D72 built (19 Dec 2026, branch `a8-d77-archive-lookahead`, committed after D77)

- **Checked first.** I read each reviewed line before changing it. All five claims held (S3-1, S3-2, S3-3, S3-8, S3-10).
- **Changes.**
  - `Plan.score` is the objective less the risk penalty. Free Hit and Bench Boost weeks are chosen on it (S3-1). At risk 0 it equals `objective`.
  - Bench Boost: `b ≥ bb + z − s − 1`, so a benched player always scores in a boosted week (S3-3).
  - `_with_free_hit` starts from the old any-week Bench Boost window when `chip_windows` is None (S3-8).
  - `risk_inputs` and the lower-risk plan treat an empty field as no field (S3-10).
  - The lower-risk plan gets the same `bench_weight` and `vice_zero_chance` as the best plan (S3-2).
- **Tests.** Five new tests, all failing before the change. For S3-3 the reported objective was 412.2 against 16.0 expected points before the bound. 116 tests pass (111 before).
- **Bar.** The best plan at risk 0 is unchanged on the GW16 state (same transfer, captain and XI; planner score 342.6, expected 59.2). The lower-risk row now reads −0.2 against the best (was −21.2). Run on a copy with the 19 Dec cache. GW12–15 states were **not** rerun, so the D56-style check is partial.

## D69 and D71 built (19 Dec 2026, branch `a8-d77-archive-lookahead`, committed after D72)

- **D69** (`6d2afe1`). A finished side with no player xG is fitted on its goals, and `TeamRatings.missing_xg` counts it. `fpl plan` prints a NOTE when the count is above 0. One new test, failing before. **Bar met:** the GW16 plan on the 19 Dec cache is identical (342.6, 59.2, same rows). No archived season (2023-24 to 2025-26, GW4–38) has a missing side, so backtests do not move.
- **D71** (`f7edac9`). `fetch_json` parses before it caches and writes in one step; a cached file that does not parse is fetched again. `fetch_all` warns on stderr when your own cached files (squad, transfers, picks) are over 2 hours old, and stops with a plain message when no gameweek is current. `next_gw` stops plainly when the season is over. Archive downloads are written beside the file and renamed, and an empty file counts as missing. Seven new tests (one passes before and after as a regression guard). **Bar met:** no output change.
- **Tests.** 124 pass (116 before).
- **Not covered:** the stale-picks warning had not fired by 13:11 IST (the 11:19 cache was 1.8 hours old); it would from about 13:20.

## D66 and D67 built (19 Dec 2026, branch `a8-d77-archive-lookahead`, committed after D70 and D68)

- **D66** (`312b77f`). `attack_ridge` 32 to 16; `defence_ridge` unchanged at 4. Diagnosed first, as the decision says.
  - **Diagnosis** (predicted team goals against xG, top-6 attacks by mean attack rating). The top 6 are under-predicted by 0.17 to 0.35 xG on all four seasons (2026-27 GW4–15: 1.47 v 1.78; 2023-24: 1.72 v 2.06; 2024-25: 1.57 v 1.80; 2025-26: 1.48 v 1.73); the other teams are over-predicted by 0.03 to 0.13. The attack part is compressed (slope 2.31, 2.95, 3.34, 2.95); the defence part is near 1 (F66). A5 chose 32 on this season's data alone.
  - **Bars, 16 against 32.** D34 this season (seeds 12 / 1): corr +0.0002 ± 0.0030 / +0.0020 ± 0.0023, bias not worse. D34 past seasons pooled (105 weeks): corr +0.0019 / +0.0023 (se 0.0006), MSE −0.014 / −0.016. Team xG slope (bar: not worse than 0.76): 0.77 this season, 1.08 / 1.02 / 0.89 on the past seasons. Attack slope towards 1: 2.31 to 1.35, 2.95 to 1.90, 3.34 to 2.15, 2.95 to 1.89. Top-30 gap (actual − predicted) shrinks on all four seasons: +0.137 to +0.123, +0.572 to +0.530, +0.425 to +0.385, +0.228 to +0.191. D49 holdout GW13–15: corr +0.0016 ± 0.0073 / −0.0011 ± 0.0013, not worse by more than 1 se.
  - **Rejected:** `attack_ridge` 8 failed D34 this season (−0.0083 ± 0.0039) and the slope bar (0.73).
  - **Effect on the plan:** the GW16 top 15 is unchanged. Haaland is not a bar (C15).
  - **Tests.** One new test, seen failing first. 163 pass.
- **D67** (`7367ec2`). A 60+ minute start is simulated at the mean of his 60+ starts (`sixty_minutes`, falling back to `start_minutes`), not the mean of all starts. Setting `sixty_mean`, default on; 0 is the old rule.
  - **Diagnosis** (rotation players, start chance below 0.8, GW6–15): a 60+ start was simulated at 77.7 minutes, his 60+ mean was 81.3, the realised mean 82.8. The same pattern on 2024-25 (78.3 / 82.3 / 84.1) and 2025-26 (78.6 / 82.4 / 84.2). It closes about 1 minute of the 5–7 minute gap in expected minutes.
  - **Bar (old rule minus new, seeds 12 / 1).** This season: corr +0.0010 ± 0.0032 / −0.0031 ± 0.0025, bias not worse. Past seasons pooled (105 weeks): −0.0003 ± 0.0005 / 0.0000 ± 0.0004. It passes D34, but the accuracy gain is within noise, so it is kept as a correctness fix, not an improvement.
  - **Tests.** Six new, each seen failing first. 162 pass at that commit.

## Findings not taken forward

| Finding | Why |
|---|---|
| S2-6 clean sheets over the full match | Already decided: `clean_on_pitch` off (D57 a, revised 15 Dec 2026) |

## Open questions

| # | Question | Who answers |
|---|---|---|
| Q17 | Which branch do the A8 fixes go on: a new branch from `a7-part1` (keeps A7's changes), or from `main`? | Joshua. **Answered (19 Dec 2026):** a new branch from `a7-part1` |
| Q18 | Approve the order in D78, or put D66 (top-attack ratings) first? | Joshua. **Answered (19 Dec 2026):** D78 as written |
| Q19 | D66: after the diagnosis, do you want a change if the evidence is mixed, or only if the bars pass? | Joshua. **Answered by the D66 numbers (19 Dec 2026):** the bars all passed, so `attack_ridge` 16 was adopted; the mixed-evidence case did not arise |
| Q20 | D73: if many sampled managers played a chip, correct their picks or just show the count? | Joshua, after the count. **Answered (19 Dec 2026):** show the count only. The count on the 19 Dec cache (GW15, 1,000 managers): Free Hit 31 (3.1%), Bench Boost 31, Triple Captain 9, Wildcard 7, no chip 922. Only Free Hit squads are one-week squads; the other chips are already handled in `multipliers`. Built as `5594c7a` (warning above 5% missing picks, chip counts in the field log, sampler `min(PAGES, band)`); ownership is unchanged, so D23 coverage cannot move |
| Q21 | Approve A8 as written. | Joshua. **Answered (19 Dec 2026):** approved as written |

## Amendment row (added to the main spec's table on 19 Dec 2026)

| # | Date | Changes | Why | Status |
|---|---|---|---|---|
| A8 | 19 Dec 2026 | Adds D65–D79, F58–F66, C14–C20, Q17–Q21. Revises nothing. | Code review of `fpl/` in four sections: 40 findings, 13 important. | approved (19 Dec 2026) |

The row is in the amendments table of `docs/2026-11-27-fpl-model-spec.md`. That is the only other document with an amendments table. Q19 and Q20 were answered on 19 Dec 2026 once D66 and D73 had numbers.

## Appendix — the 40 findings, by section

IDs follow the order each review listed them. Severity as the reviewer gave it.

| ID | File:line | Summary | Severity | Decision |
|---|---|---|---|---|
| S1-1 | `availability.py:24` | Past return date rolls to the same day next year | important | D70 |
| S1-2 | `api.py:30` | Bad response cached before parsing | important | D71 |
| S1-3 | `odds.py:107` | One blank odds row aborts the odds load | important | D76 |
| S1-4 | `api.py:44`, `data.py:51` | Crash with no current or next gameweek | pre-existing | D71 |
| S1-5 | `archive.py:105` | Final price and club used for players with no earlier history | pre-existing | D77 |
| S1-6 | `availability.py:47` | Parsed date ignores `chance_next`, compares to the deadline | nit | D70 |
| S1-7 | `prices.py:36` | Direction from the sign of the projection, not the likelihood | nit | D76 |
| S1-8 | `archive.py:51` | Non-atomic download | nit | D71 |
| S1-9 | `availability.py:83` | Ban risk counts unplayed fixtures as played | nit | D70 |
| S1-10 | `api.py:25` | Same-day cache includes your picks | nit | D71 |
| S2-1 | `simulate.py:135` | Goal share applied to a heavily shrunk team rating | important | D66 |
| S2-2 | `teams.py:78` | Missing xG becomes 0 | important | D69 |
| S2-3 | `simulate.py:45` | 60+ starts use the mean of all starts | important | D67 |
| S2-4 | `players.py:176` | Player counted in his own price-band prior | important | D68 |
| S2-5 | `players.py:146` | No history gives 0.0 points silently | important | D68 |
| S2-6 | `simulate.py:141` | Clean sheet over the full match | pre-existing | dropped (C17) |
| S2-7 | `players.py:229` | Missing `total_players` saturates the crowd signal | nit | D68 |
| S2-8 | `simulate.py:157` | Yellow card hard-coded; phantom assists from own goals | nit | D76 (yellow), `a0f7949` (assists) |
| S2-9 | `players.py:44` | Slow lookup; bare `StopIteration` | nit | D76 |
| S2-10 | `weights.py:6` | Rearranged fixtures get the wrong recency | nit | D76 |
| S3-1 | `optimise.py:336` | Free Hit week chosen ignoring risk | important | D72 |
| S3-2 | `planner.py:115` | Lower-risk plan lacks D52 extras | important | D72 |
| S3-3 | `optimise.py:211` | Bench Boost variable has no lower bound | important | D72 |
| S3-4 | `field.py:49` | Any fetch error silently drops a manager | nit | D73 |
| S3-5 | `field.py:135` | Chip squads feed field ownership | pre-existing | D73 |
| S3-6 | `planner.py:130` | Wildcard template can be infeasible | nit | D76 |
| S3-7 | `planner.py:46` | Buy-back priced at the old selling price | pre-existing | D74 |
| S3-8 | `optimise.py:313` | `chip_windows=None` disables Bench Boost | pre-existing | D72 |
| S3-9 | `field.py:29` | Sampler fails below about rank 3,500 | nit | D73 |
| S3-10 | `planner.py:63` | Empty field treated as a field | nit | D72 |
| S4-1 | `__main__.py:240` | Replay baseline lacks simulated bench | important | D75 |
| S4-2 | `__main__.py:183` | `compare --seasons` crashes if none usable | important | D76 |
| S4-3 | `__main__.py:146` | `--set` casts everything to float | pre-existing | D75 |
| S4-4 | `__main__.py:77` | Odds converted with the default `goals_shape` | pre-existing | D75 |
| S4-5 | `report.py:95` | Captain table `KeyError` | nit | D76 |
| S4-6 | `report.py:261` | Hard-coded decay and GW19 in the text | nit | D76 |
| S4-7 | `__main__.py:301` | Empty week range crashes `field-check` and `replay` | nit | D76 |
| S4-8 | `__main__.py:166` | Empty season crashes `backtest --season` | nit | D76 |
| S4-9 | `backtest.py:298` | NaN week can win `--tune` | pre-existing | D75 |
| S4-10 | `backtest.py:352` | `team_slopes` computed four times | nit | D76 |
