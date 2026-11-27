# FPL model — design spec

27 Nov 2026 · status: **approved by Joshua, 27 Nov 2026** (Q1: GW12–19; Q2: both squads; Q3: one commit for stage 1) · amendments A1–A4 for stage 2: **approved by Joshua, 27 Nov 2026** (see the end)

## Bottom line

A small Python tool that pulls the official FPL API, projects every player's points for the next eight gameweeks, and picks the best squad, XI, captain, transfers and chip weeks for team 3522470. Stage 1 gives the GW12 wildcard answer by about 21:00 IST tonight (deadline 00:00 IST, 28 Nov). Stage 2 backtests the model on GW1–11 and tunes it, so we know how far to trust it.

## Context

- Today: a throwaway script in the session scratchpad (`model.py`). It uses season-average xG, xA, clean-sheet odds, defensive contributions and fixtures. It ignores form, minutes risk and chips, and has never been checked against real results.
- Its GW12 verdict: the current draft projects 355 pts over GW12–17, the best squad 378. Close calls (Wirtz vs Rogers) sit inside its noise.
- Facts from the API (pulled 27 Nov, 15:08 IST): 674 players; no blank or double gameweeks in GW12–19; up to 4 extra free transfers can be banked (5 in total); Bench Boost, Free Hit and Triple Captain expire after GW19. Joshua has Bench Boost and Free Hit left, and is mid-wildcard.
- Joshua's answers (27 Nov): new repo `~/code/fpl-model`; two stages; FPL API only; goal is overall rank; fine with 75%+ injury flags; Bench Boost planned for GW13 or GW14.

## Decisions

| # | Decision | Why | Options considered | Status |
|---|---|---|---|---|
| D1 | Python 3.9 (the system version) with numpy, scipy and pytest in a local `.venv`. No pandas. | scipy's `milp` solves the squad problem; already proven in the scratch script. Fewest dependencies. | uv + Python 3.12 (uv isn't installed); pandas (convenient, but not needed); PuLP (another solver dependency) | provisional (Claude's call) |
| D2 | Data comes only from the public FPL API: `bootstrap-static`, `fixtures`, `element-summary/{id}` for every player, and Joshua's `entry` endpoints. Raw JSON is cached under `data/raw/<date>/` (git-ignored). Fetches are polite: one at a time, a short pause, a browser-like User-Agent with no personal details. | Free, stable, has game-by-game xG, xA, minutes, BPS and defensive contributions. Caching makes reruns and backtests fast. | Betting odds (sharper, needs an API key); Understat/FBref (fragile scraping) | decided (Joshua) |
| D3 | Each player's rates (xG, xA, defensive contributions, saves, BPS per 90) are weighted averages of recent games, with older games fading out (start with a 6-gameweek half-life). Rates are pulled towards a prior for the player's position and price, more strongly when the player has few minutes. | Recent form matters, but 2–3 games is mostly noise. Pulling towards a prior stops a lucky cameo from looking elite. | Season averages (today's script, ignores form); last-5 only (too noisy) | provisional, tuned in D11. **Revised (27 Nov 2026, A1):** the prior's peer group uses each player's price at the cutoff (`value` in the last history row before it), not today's price, which was a look-ahead in backtests. |
| D4 | Minutes model: from each player's last games, estimate the chance the player starts, the chance of 60+ minutes after starting, and the chance of a cameo. Multiply by the FPL injury chance (`chance_of_playing_next_round`) for the next gameweek, and assume recovery after that unless suspended or out long-term. | Minutes drive 2 appearance points, clean sheets and every attacking return. Rotation is the biggest gap in today's script. | Season minutes share (today's script) | provisional. **Revised (27 Nov 2026, A1):** minutes half-life 4 → 2 gameweeks after tuning (D18). In backtests it may partly stand in for the missing injury flags, so it wasn't taken below 2. **Revised (27 Nov 2026, A4):** the start chance is shrunk towards the position's start rate (D26), because raw frequencies from about 2.4 weighted games sit at exactly 0 or 1. |
| D5 | Team strength: each team gets an attack and a defence rating, plus a home advantage, fitted to match-by-match xG (summed from player histories) with older matches fading. A Poisson model then gives each team's expected goals in every fixture. | Ratings react to form (e.g. Bournemouth's run) and account for who each team has played. Fitting to xG is steadier than fitting to goals. | Season xG averages (today's script); FPL's 1–5 difficulty ratings (too coarse) | provisional. **Revised (27 Nov 2026, A1):** ridge 4 → 1 after tuning (D18). |
| D6 | Points per fixture follow the API's own scoring table (`game_config.scoring`): appearance 1/2, goals 10/6/5/4, assist 3, clean sheet 4/4/1/0, −1 per 2 conceded, 1 per 3 saves, defensive contribution 2. Expected goals and assists come from the player's share of their team's expected goals. | Reading the scoring from the API keeps it right if the rules change. | Hard-coded points (breaks quietly) | provisional |
| D7 | Set pieces: penalty takers (`penalties_order` = 1) get the team's expected penalty xG on top of their open-play rate, so a change of taker moves the expected goals. Corner and free-kick takers get a small assist boost. Bonus: a player's expected BPS is built from their BPS per 90 plus the BPS their expected goals, assists and clean sheets would earn. It's then ranked against the others in the same fixture to estimate 3/2/1 bonus. | Joshua asked for both (27 Nov). Bonus is about 10% of points and depends on who else is in the match. | Flat bonus per game (today's script) | **revised (27 Nov 2026)**: the API's xG and xA already include penalties and set pieces taken, and it has no non-penalty xG, so a separate taker boost would count them twice. Takers are covered by their history; a change of taker goes in `overrides`. The BPS bonus model is built as described. |
| D8 | Monte Carlo: simulate each fixture 10,000 times. Team goals are drawn first, then shared out between players, so team-mates' returns move together. This gives every player a distribution, not just an average. | Needed for rank risk (D9), captain choice and honest ranges. | Averages only (no sense of risk) | provisional. FPL gives about 0.94 assists per goal but xA covers only 0.6 of xG, so assist shares decide who gets an assist, not how many there are (found in the GW9–11 check, 27 Nov). |
| D9 | Rank risk: estimated ownership is `selected_by_percent`, with captaincy share estimated from the most-owned attackers. The report shows each pick's expected gain over the field (expected points × (1 − ownership)) and its downside. The optimiser maximises expected points; a risk setting (default 0) can favour lower variance. | Joshua's goal is overall rank. Ownership data is public; real captaincy numbers are not, so they're an estimate. | Optimise for differentials (suits mini-leagues, not rank) | **revised (27 Nov 2026)**: expected gain over the field equals expected points minus a constant (the field's score doesn't depend on your picks), so ownership only changes risk. The report shows, for each scenario, GW12 points against the field (mean ± spread, chance to beat it). The optimiser maximises expected points. The field's starters are estimated as 11 in 15 of owners. (Claude's call) **Revised (27 Nov 2026, A3):** the field becomes a real sample of managers near Joshua's rank, with their actual starters, captains and chips (D21–D24). The estimate stays only as a fallback when no sample is cached. |
| D10 | Planner: one optimisation over GW12–19 (Free Hit and Bench Boost expire after GW19). It chooses the squad, weekly XI, captain, transfers (free transfers banked up to 5, −4 per extra), and the Bench Boost and Free Hit weeks. GW12 is the wildcard week (unlimited free transfers). Later weeks count for a little less (×0.9 per week) to reflect uncertainty. | Chips and transfers interact; planning them separately leaves points behind. | 6-week horizon only (today's script); no transfer planning | provisional |
| D11 | Backtest: for each of GW4–11, rebuild the model from data available before that week, predict, and compare with actual points. Report error, correlation and calibration against a simple baseline (points per game over the last 5). Tune D3's half-life and prior strength on GW4–9 and check on GW10–11. Ban look-ahead: only per-gameweek history values are used, never today's prices or injury flags. | Without this we can't say whether the model beats "pick in-form players". | No backtest (trust by eye) | Partly done in stage 1 (27 Nov): the model beat both baselines on GW9, 10 and 11 (correlation 0.50 / 0.51 / 0.40 against 0.47 / 0.46 / 0.34 for last-5; mean error 1.49 / 1.58 / 1.72 against 1.58 / 1.67 / 1.81). Tuning across GW6–11 changed correlation by under 0.005, so defaults stay. Haaland, GW5–11, 60+ minutes: predicted 5.9, actual 5.6. Full tuning in stage 2. **Revised (27 Nov 2026, A1):** the GW4–9 / GW10–11 split is replaced by walk-forward checks with a noise rule, and the success measure, player pool and settings searched are fixed in D16–D18. |
| D12 | Budget: selling prices are worked out from Joshua's transfer history (bought price + half the rise, rounded down). New buys use today's price. | Matches FPL's own rule (`transfers_sell_on_fee` = 0.5). Already checked: £97.0m + £3.5m bank = £100.5m. | Current prices (over-states budget) | decided (evidence: worked out from the API, 27 Nov) |
| D13 | Price tracker: a report of likely rises and falls tonight, from the API's `price_change_projections` and net transfers this week, for Joshua's squad and transfer targets. Informs the report; it is not part of the optimiser's objective. | Protects team value when two options are close. | Put team value in the objective (over-engineered) | provisional |
| D14 | Interface: one command, `python -m fpl plan`, writes a Markdown report (squad, XI per week, captain, transfers, chips, risks, price moves, assumptions). The team ID lives in `config.local.toml` (git-ignored). Manual overrides (e.g. "X is injured") go in `overrides.toml`. | Rerun each week in one step. Overrides cover team news the API hasn't caught up with. | Notebook (harder to rerun); web page (not needed yet) | **revised (27 Nov 2026)**: Python 3.9 has no TOML reader built in, so the team ID, draft and overrides all live in one git-ignored `config.local.json`. |
| D15 | Tests: pytest for the scoring rules, selling prices, the minutes model, the optimiser's rules (15 players, £ limit, 3 per club, legal formations, chips once), and that the backtest never looks ahead. | These are the parts where a quiet bug gives a wrong answer that still looks plausible. | No tests | provisional. **Revised (27 Nov 2026, A1–A3):** adds tests for the look-ahead ban (D19), the walk-forward rule, the point-source split (D20) and effective ownership from picks (D22). **Revised (27 Nov 2026, A4):** the point-source tests check that actual sources add up to `total_points` and predicted sources to the predicted total; adds a test for the start-chance shrinkage (D26). |

## Stages

| Stage | Contains | Target |
|---|---|---|
| 1 | D1–D8, D10, D12–D14, core D15 tests, a quick check against GW11 | GW12 answer by ~21:00 IST, 27 Nov |
| 2 | D9 in full, D11 backtest and tuning, rest of D15. Detailed in A1 (part 1), A2 (part 2), A3 (part 3), one commit each, made only when Joshua asks. | before the GW13 deadline |

If stage 1 runs late, D7's bonus ranking and D8's simulation drop to stage 2 (use the simpler versions from the scratch script) so the GW12 answer still lands before the deadline.

## Open questions

| # | Question | Who answers |
|---|---|---|
| Q1 | Planning horizon: GW12–19 (when chips expire), or shorter? | Joshua |
| Q2 | Should the report also suggest a "few changes" squad (keep most of the draft), or just the best squad? | Joshua |
| Q3 | Commit the stage 1 work as one commit when done? (No co-author lines.) | Joshua |

## Amendments

| # | Date | Changes | Why | Status |
|---|---|---|---|---|
| A1 | 27 Nov 2026 | Adds D16–D19. Revises D3, D11, D15. New `backtest` command and results file. | Stage 2 part 1: a backtest you can rerun, tuning that resists noise, and removing the look-ahead found in stage 1. | approved (27 Nov 2026) |
| A2 | 27 Nov 2026 | Adds D20. The fix itself is decided after the diagnosis (Q4). | Stage 2 part 2: high-xGI attackers are under-rated (Isak, Wirtz and Evanilson about 3 pts a game). | approved (27 Nov 2026) |
| A4 | 27 Nov 2026 | Adds D25–D26. Revises D4, D15, D20; answers Q4. | Part 2 diagnosis: the D20 group isn't under-rated; midfielders are over-spread, and the cause is the minutes model's unshrunk start chance. | proposed |
| A3 | 27 Nov 2026 | Adds D21–D24. Revises D9, D15. | Stage 2 part 3: the "vs field" number wasn't believable (+20) because ownership and captaincy were guesses. | approved (27 Nov 2026) |

### Conflicts and findings raised before the amendments

| # | Finding | Evidence | Handled by |
|---|---|---|---|
| F1 | The prior's peer group uses today's price. That's look-ahead in a backtest. | `players.py` compares `q.price` with `player.price`. History rows have `value`. | D19 |
| F2 | Each player is placed in today's team, a smaller look-ahead for anyone who moved club. | `simulate.py` uses `p.player.team`. History rows have `opponent_team` and `was_home`, which give the team at the time. | D19 |
| F3 | With `use_flags=False` everyone counts as available, so injured players still get predictions. The baselines are just as blind. Historical flags aren't in the API. | `projection.py` | D16 (pool) |
| F4 | A backtest week takes about 0.6 s at 10,000 sims (GW9, measured 27 Nov), so GW4–11 is about 5 s per setting tried. | timing run | D18 |
| F5 | Joshua is about 2.94M of 11.3M overall, so a top-10k sample would measure the wrong field. | cached `entry` and `bootstrap-static` | D21 |
| F6 | History rows include `selected` (owners each gameweek), and `entry/{id}/event/{gw}/picks` serves past weeks. So the field can be backtested too. | API check, 27 Nov | D23 |
| F7 | The spec's GW10–11 check uses only 2 weeks, so one odd week would decide it. | D11 | D17 |

### A1 — Full backtest and tuning (part 1)

**Bottom line.** Add `python -m fpl backtest`. For each finished gameweek from GW4, it rebuilds the model from data before that week and scores it against two baselines. Then it tunes seven settings one at a time and keeps a change only when it beats noise in walk-forward checks.

| # | Decision | Why | Options considered | Status |
|---|---|---|---|---|
| D16 | **Pool and outputs.** Headline pool: players with a fixture that week who played in any of the 3 gameweeks before it (known in advance). A second view shows only those who played. Output: correlation, mean absolute error, calibration by bands of predicted points, and breakdowns by position and by price band (at the time). All shown for the model, last-5 points per game and season points per game. Written to `docs/backtest-results.md` (tracked) and regenerated by the command. | A pool chosen before the week avoids look-ahead and the flood of fringe zeros. The played-only view separates "wrong about minutes" from "wrong about points". | Everyone with a fixture (fringe zeros hide differences); played only (chooses the sample from the result) | provisional (Joshua: pool; Claude's call: file name) |
| D17 | **Success measure and noise rule.** Tune on correlation, with mean error as a guard. Walk-forward: for each check week GW8–11, pick each setting's best value using GW4 up to the week before, then score that week against the defaults. A new default is kept only if its mean correlation gain over the 4 check weeks is more than 1 standard error of the weekly differences, and mean error gets no worse by more than 1 standard error. Calibration is reported, not tuned. | Ranking players is what squad picking needs. Walk-forward gives 4 checks instead of 2 and never uses later weeks to tune earlier ones. | MAE (rewards shrinking everyone); top-50 hit rate (too noisy over 8 weeks); spec split GW4–9 / 10–11 (2 checks); leave one week out (mixes time order) | provisional (Joshua) |
| D18 | **Search.** One setting at a time, the others at default: `rate_half_life`, `minutes_half_life`, `team_half_life`, `PRIOR_NINETIES`, `teams.RIDGE`, `teams.XG_BLEND`, `simulate.BPS_NOISE`, about 5 values each (about 35 runs, under 5 minutes). Settings become arguments rather than module constants so the backtest can vary them. | Cheap (F4), and few combinations means little room to overfit 8 weeks. | Joint grid of 4 (about 600 runs, overfits); no tuning (leaves XG_BLEND and BPS_NOISE untested) | provisional (Joshua). Evidence (27 Nov, GW4–11, pool of 3,056 player-games): three settings passed D17. `minutes_half_life` 4 → 2 (check weeks +0.008 ± 0.006, MAE −0.013), `ridge` 4 → 1 (+0.0045 ± 0.0012), `bps_noise` 4 → 2 (+0.0003, below the ±0.001 simulation noise, so treated as no change). Together: correlation 0.389 → 0.400, MAE 1.877 → 1.863, better in 6 of 8 weeks. Joshua adopted minutes 2 and ridge 1 (27 Nov). The look-ahead fix (D19) moved correlation by 0.001. |
| D19 | **Look-ahead ban.** The price is taken from `value` in the last history row before the cutoff (F1). The team is taken from the last history row (F2). Injury flags are off (`use_flags=False`). A test changes every row from the cutoff onwards, plus today's prices, flags and teams, and checks that the projection doesn't change. | Stage 1 found one leak by reading the code. A test catches the next one. | Code review only | provisional (Claude's call) |

### A2 — Under-rated attackers (part 2)

**Bottom line.** Find which part of the points the model under-predicts for high-xGI attackers before changing anything. Then put the candidate fixes to Joshua with the evidence, and keep a fix only if it passes the bar below.

| # | Decision | Why | Options considered | Status |
|---|---|---|---|---|
| D20 | **Group, method and bar.** Group: each week, the 30 midfielders and forwards with the highest xG + xA per 90 and 450+ minutes before that week. Method: the backtest splits predicted against actual by source (appearance, goals, assists, bonus, clean sheets, defcon, cards) for the group and for everyone else. The biggest gap names the part of the model to fix. Candidates already noted: the `goal_share` denominator, prior strength, a shrunk finishing adjustment, assist allocation. The bar: the group's actual minus predicted falls by at least half in walk-forward checks, and overall correlation and mean error pass the D17 noise rule. | A group chosen before each week is big enough to measure and avoids tuning to three names. Splitting by source points to the cause, not a symptom. | £7.5m+ attackers (price mixes roles); just the three (noise, overfit); testing fixes directly (may hide the cause); any cut in the gap (noise); must improve overall (about 5% of player-games, too small to show) | provisional (Joshua). **Revised (27 Nov 2026, A4):** the method ran; the group's gap is −0.20 ± 0.29 pts a game (zero), so there's nothing to halve. The bar is replaced by D26's. |

### A3 — Fuller rank-risk numbers (part 3)

**Bottom line.** Replace the estimated field with a real sample of 1,000 managers near Joshua's rank: their starters, captains and chips. Check the numbers on GW9–11 before trusting them. Add a risk setting to the optimiser only if that check passes.

| # | Decision | Why | Options considered | Status |
|---|---|---|---|---|
| D21 | **Field.** Managers ranked 2M–4M overall (Joshua is about 2.94M): 20 random pages of `leagues-classic/314/standings` (50 managers each, fixed seed), giving 1,000 managers. The sample is drawn again each week as the band moves with Joshua's rank. | Rank moves against the managers around you, and their template and captains differ from the top 10k. ±1.6 points of ownership at 50% (1,000 managers) is enough to rank risks. | Top 10k (wrong field, F5); both (twice the requests); keep the estimate (captaincy still guessed); 500 or 3,000 managers | provisional (Joshua) |
| D22 | **Effective ownership from picks.** For each sampled manager, `entry/{id}/event/{gw}/picks` gives the multiplier for each pick (0 on the bench, 1 starting, 2 captain, 3 triple captain) and the active chip. A player's effective ownership is the mean multiplier across the sample. The field's score in each simulation is the sum of effective ownership × the player's simulated points. Auto-subs aren't modelled (stated in the report). | Uses real captains and bench choices, not 11/15 and guessed captain shares. | Keep the estimate | provisional (Claude's call) |
| D23 | **Fetching and validation.** Same polite rate as D2, cached under `data/raw/<date>/field/`. About 0.5 s a request (estimate), so about 8 min per gameweek and a further 25 min once for GW9–11. Validation: for each sampled manager and each of GW9–11, predict their points minus the field's, then check how often the actual result lands inside the predicted 10–90% range (it should be about 80%) and whether the mean is unbiased. Caveat: the managers are chosen by today's rank, a small look-ahead in who is sampled, not in their points. | 3,000 manager-weeks give a real calibration check, unlike Joshua's 3 weeks alone. This is the test the +20 number never had. | Current week only (no evidence) | provisional (Joshua) |
| D24 | **Risk setting.** Added only if D23 shows the spread is calibrated (10–90% coverage between 70% and 90%). Then the optimiser gets a risk setting (default 0, so expected points only, as today), and the report shows a lower-risk plan next to the main one. The exact form (for example a penalty on points the field doesn't own) goes to Joshua as a choice with the D23 numbers. | The point of A3 is believable numbers. An optimiser built on uncalibrated spread would mislead. | Report only, never optimise; add it regardless | provisional (Joshua) |

### A4 — Part 2 result: over-spread midfielders, unshrunk start chance

**Bottom line.** D20's split shows the top-30 xGI attackers aren't under-rated. The "+3 pts" came from filtering on 60+ minutes after the fact. The split found midfielders over-spread instead: actual points rise only 0.72 for each predicted point. Bounding tests trace most of that to the minutes model, whose start chance is a raw frequency stuck at 0 or 1. A small shrinkage towards each position's start rate fixes the slope and cuts mean error.

**Context.** Evidence from scratch runs, 27 Nov 2026, GW4–11, pool of 3,056 player-games, seed 12 unless stated.

| Finding | Evidence |
|---|---|
| F8. D20 group not under-rated | 159 player-games, 49 players (GW6–11; GW4–5 have no one with 450 minutes). Total −0.20 ± 0.29; goals per 90 predicted 0.310 against actual xG 0.310. The largest gap is minutes (77 predicted, 71 actual). |
| F9. "+3 pts" was selection | Isak / Wirtz / Evanilson over all pool games: +1.1 / +2.3 / +2.6. Palmer −1.7, Saka −2.8. With 60+ minutes only, every MID/FWD looks under-rated (+1.04 for the rest). |
| F10. Midfielders over-spread | Slope of actual on predicted: DEF 0.87, MID 0.72 (90% bootstrap 0.65–0.81), FWD 0.91. MID predicted 5+ score 2.15 under (36 games). Price adds nothing (−0.02 ± 0.08 per £1m). |
| F11. Not rates, not teams | Every MID given identical rates and all teams equal: MID slope still 0.77. Prior strength 4→15, price band → whole position, rate half-life 6→20, `ridge` 1→16, team-average denominator, assists by position: MID slope 0.72–0.77. |
| F12. Start chance unshrunk | Predicted p_start 0 (609 rows): actual 0.13. Predicted 1 (906 rows): actual 0.90. Half-life 8 gives the same extremes. |
| F13. Team goals over-spread (not fixed) | Team xG on predicted team goals, per fixture: slope 0.34 at `ridge` 1, 0.73 at 8. But `ridge` 8 costs correlation (−0.0086 ± 0.0045) and moves MID points only to 0.74. |
| F14. Assists by position (not fixed) | GW4–11 FPL assists, predicted against actual: FWD 15 vs 29, DEF 57 vs 42, MID 133 vs 117. Scaling by position gives MID 0.73 and drops FWD to 0.84. |

**Conflict raised.** D17 tunes on correlation. Correlation is flat in k (walk-forward picks k = 0 every week), so D17 alone would never adopt D26. Joshua chose a calibration bar for this fix instead (27 Nov 2026). D17 stays the rule for the D18 settings.

| # | Decision | Why | Options considered | Status |
|---|---|---|---|---|
| D25 | **Point-source split stays in the backtest.** `simulate_side` also returns expected points by source (appearance, goals, assists, clean sheets, conceded and saves, defcon, cards; bonus is the total minus the rest). `week_rows` keeps predicted and actual by source. `docs/backtest-results.md` gains two sections: points by source for the D20 group, other MID/FWD and everyone; and the calibration slope by position. | It found the cause here and will catch the next one. Actual sources reconcile exactly with `total_points` (0 mismatches in 3,056 rows). | Keep it in scratch only (lost, as in stage 1) | provisional (Joshua) |
| D26 | **Shrink the start chance.** p_start = (weighted starts + k × base) / (weighted games + k), with k = 0.5 and base = the position's start rate across all history rows before the cutoff (about GKP 0.77, DEF 0.54, MID 0.44, FWD 0.39). The 60+ minute chance, cameo chance and minutes stay as they are. k becomes a setting (`start_prior`) so the backtest can vary it, but it isn't in the D18 grid. **Bar:** MID slope ≥ 0.86, no position below its current slope, and over GW8–11 correlation change ≥ −1 se and MAE change ≤ +1 se. | Scratch results, k = 0.5: MID 0.86 / 0.87 / 0.87 on seeds 12 / 1 / 2; DEF 1.01; FWD 1.12; correlation +0.0013 to +0.0026 (se about 0.0025); MAE −0.019 to −0.020 (se 0.003). Shrinking the 60+ and cameo chances changed nothing (MID 0.72). | k = 1 (picked by MAE: MID 0.97, but DEF 1.13, FWD 1.25); k = 0.25 (MID 0.80, fails); k tuned each run (the criterion decides: correlation keeps 0); per-position recalibration (MID 0.88, fails the MAE guard, hides the cause); `ridge` 8; assists by position; minutes half-life blend (all fail, F11, F13, F14) | provisional (Joshua). **Revised (27 Nov 2026):** built as written, it failed the bar (MID 0.80; correlation −0.0040 ± 0.0013 on seed 12). The scratch pass had relied on players with no starts getting `start_minutes` 80, which only got them into the simulation, where a start still lasted 45 minutes. Now a player with no starts of his own takes the position's 60+ chance and start minutes (about 80) from data before the cutoff (Joshua). Evidence, `fpl backtest` code, seeds 12 / 1: MID slope 0.90 / 0.91, DEF 1.06 / 1.06, FWD 1.16 / 1.17; GW8–11 correlation +0.0016 ± 0.0022 / +0.0037 ± 0.0032, MAE −0.0166 ± 0.0039 / −0.0181 ± 0.0050. All weeks together: correlation 0.4004 → 0.3979, MAE 1.8634 → 1.8546. Passes the bar on both seeds. |

**Known limits.**
- DEF and FWD overshoot to 1.06 and 1.16 (FWD's earlier noise range was 0.72–1.10, on only 353 games). Their top predictions are now a little low.
- The backtest has flags off. Part of p_start 1 → 0.90 is injuries that live flags would catch, so live plans count some injury risk twice for flagged players.
- Midfielders predicted 5+ are still about 1.5 over (18 games).
- Team-rating over-spread (F13) and FWD assists (F14) are logged, not fixed.

### Open questions (stage 2)

| # | Question | Who answers |
|---|---|---|
| Q4 | Which attacker fix to adopt, once D20's split by source names the cause. Put as multiple choice with the backtest numbers. Answered 27 Nov 2026 (A4): no attacker fix; shrink the start chance instead (D26). | Joshua |
| Q5 | If D24's check passes: the form and default of the risk setting. | Joshua |
| Q6 | Commit each part (A1, A2, A3) as one commit when asked, with no co-author lines. | Joshua |
| Q7 | Approve amendments A1–A3 as written. Answered 27 Nov 2026: approved. | Joshua |
