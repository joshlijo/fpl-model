# Code review — 15 Dec 2026

Scope: all of `fpl/` (4,373 lines with tests), the spec and the tests. `main` at `2b94b97`; 54 tests pass. Read-only: nothing in the code was changed. Findings link to spec A7 (F35–F45, D47–D60).

**Bottom line.** The code does what the spec says and I found no bug that changes a plan by itself. The look-ahead ban holds (tested), scoring reads the API's own table, and the optimiser's rules are tested. The real problems are things the tests can't see: three systematic gaps in the point sources, planner constants nobody has tested, and a tuning history that outgrew its data.

## Does it make sense?

| Area | Verdict | Evidence |
|---|---|---|
| Team goals (xG ridge fit, negative binomial) | Sound; level about 5% high | 1.462 predicted v 1.392 actual goals, GW4–15 |
| Player rates and minutes | Sound; start chance shrink holds out of sample | GW13–15 squared error +0.077 without it |
| Simulation and scoring | Sound, with the gaps below | sources add up to `total_points` (tested) |
| Crowd signal | Real and the largest adopted gain | −0.0049 corr. without it on GW13–15 |
| Optimiser | Rules correct (tested); a few modelling slips | R4–R7 |
| Look-ahead | None found | `test_context_never_sees_the_future` |
| Prediction quality | At its ceiling | F35 |

## Findings

| # | Severity | File:line | Finding | Fix (spec) |
|---|---|---|---|---|
| R1 | Medium (fixed on branch: D57 a) | `fpl/simulate.py:139` | Clean sheet needs `goals_against == 0` for the whole match. FPL awards it if the player left before the goal: 17 of 434 keeper and defender clean sheets (3.9%). Conceded points already use goals on the pitch (line 138), so the two are inconsistent. | D57 (a) |
| R2 | Medium (fixed on branch: D57 b) | `fpl/simulate.py:162` | "Cards and other" is yellow cards only. Red cards, penalties saved and missed aren't modelled; the source is 23% under (0.096 v 0.124 a game). | D57 (b) |
| R3 | Medium (retested, still fails D34: D57 c) | `fpl/teams.py:10, 78` | Goal level about 5% high (the 70% xG weight; goals run below xG). Rejected earlier because correlation can't see a level; D34's bias gate was added for this. Worth retesting with that gate. | D57 (c) |
| R4 | Medium (diagnosed: F49) | `fpl/state.py:16, 52` | Triple Captain and second-half Wildcard are never planned; second-half chips are skipped because their window ends after the horizon. The horizon reaches GW23, so GW20–23 chip calls are invisible. | D54 |
| R5 | Medium (diagnosed: F48) | `fpl/optimise.py:22` | Bench worth 5% of its points whatever auto-subs would give; no vice-captain value. Untested constant. | D52 |
| R6 | Medium (tested, all inside noise: F51) | `fpl/optimise.py:23–24`, `fpl/__main__.py:22` | `TRANSFER_FRICTION`, `WEEK_DECAY`, `HORIZON_WEEKS` never tested (memory lists them as untested). | D53 |
| R7 | Low (fixed on branch a7-part1, F52) | `fpl/optimise.py:225` | Roll-over bounds `ft[next]` by `moves − hits`, and `hits` is only bounded below, so a plan could pay 4 points to buy a free transfer. | D56 |
| R8 | Medium (D50 built: F46) | `fpl/backtest.py:119–122` | The backtest only scores one week ahead; plans sum 8 weeks. Later-week projections have no accuracy evidence. | D50 |
| R9 | Low | `fpl/backtest.py:121`, `fpl/players.py:221` | The crowd signal uses the whole window in the backtest and the window so far live. A plan run early understates it. | D60 |
| R10 | Low | `fpl/availability.py:7, 57–63` | An injury with no date counts as back in 2 gameweeks. Not testable: no historical flags. | D59 (daily snapshots) |
| R11 | Low | `fpl/data.py:42` | `fixtures_in(gw)` drops postponed fixtures (`event` is None), so a rearranged match is invisible until it is given a gameweek. Fine today; matters if the Premier League reschedules. | note |
| R12 | Low | `fpl/simulate.py:117–118, 218–245` | In a double gameweek each fixture draws availability independently; a player injured in game one still plays game two in some sims. Means are unaffected, spread is too narrow. No DGW until about GW24. | note |
| R13 | Info (fixed on branch: D59) | `tests/test_core.py` | One 991-line file; no test that the solver's answer is optimal (brute force on a tiny problem); `-W ignore` hides numpy/Accelerate warnings (results checked finite). | D59 |
| R14 | Info (fixed on branch: D59) | `docs/backtest-results.md` | Stops at GW12 (2 Dec); the settings table omits adopted settings such as `goals_shape`, `crowd_weight`. | D59 |
| R15 | Info | `docs/2026-11-27-stage-2-handoff.md` | 24 lines of GW15/GW16 notes uncommitted. | D59 |

## Method and limits

- Numbers come from read-only scripts that call `fpl.backtest` on the 15 Dec cache (seeds 12 and 1), as in spec C4. They are not yet re-run with `fpl backtest` or `fpl compare`; each A7 part does that before adopting anything.
- The backtest has no historical injury flags, so availability rules (R10) and the double-counting of flagged players (A4 limits) can't be judged.
- GW13–15 is 3 weeks (about 1,100 player-games). Differences under 0.002 correlation are noise.
- F43's captain figures are 12 weeks of one run: encouraging, not proof.
