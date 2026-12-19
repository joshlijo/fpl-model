# Handoff: A8 fixes all built, on branch a8-d77-archive-lookahead (19 Dec 2026)

Replaces `docs/2026-12-19-handoff-a8.md`, which still says D73 and D74 are next. That file stays as history.

## Bottom line
- Every A8 decision from D66 to D77 is built and committed on a local branch: 12 commits, 170 tests pass, nothing pushed. `main` is still `2b94b97`.
- D73 (field sample), D74 (buy-back flag) and the three owed D77 retests are done. The retests gave identical output before and after, so every D64 decision stands.
- What is left is a merge decision (Joshua), S2-8 (phantom assists, undecided), and the retests that wait for GW19.

## Read first
1. `~/.claude/CLAUDE.md` and `~/.claude/projects/-Users-joshlijo-code-fpl-model/memory/project-fpl-model-status.md`.
2. `docs/2026-12-19-a8-code-review-spec.md`: the decisions table, the "built" blocks (D77, D72, D69 and D71, D66 and D67), Q19 and Q20 (both answered), and the appendix of all 40 findings.
3. `docs/2026-11-27-fpl-model-spec.md` (the A8 row is in its amendments table, uncommitted) and `docs/2026-12-15-handoff-a7.md`.

## State
| Item | Value |
|---|---|
| Branch | `a8-d77-archive-lookahead`, from `a7-part1`; local only |
| Head | `35c1e05` |
| PR / CI | none |
| Deployed | no |
| Uncommitted | A8 spec file, main-spec A8 row, three handoffs (A7, A8, this one); code is all committed |
| Tests | 170 pass (`.venv/bin/python -m pytest -q`) |
| Scratch | two git worktrees, `before` and `after`, in the session scratchpad; remove with `git worktree remove` |

## Done
| Commit | What |
|---|---|
| `186c1a4` | D77: archive players with no earlier rows get their first price and club |
| `f384356` | D72: plans compare on the same assumptions, Bench Boost bound, empty-field handling |
| `6d2afe1` | D69: a finished side with no player xG is fitted on its goals and counted |
| `f7edac9` | D71: parse before caching, atomic writes, stale-picks warning, plain errors |
| `d2a8aba` | D75: `--set` casting, replay baseline bench, odds `goals_shape`, NaN weeks in `--tune` |
| `4d616f4` | D76: 12 crash guards and report-text fixes |
| `7ce6f15` | D70: stale dates dropped, rollover only Nov/Dec to Jan-Jun, kickoff-day compare |
| `1e895ce` | D68: not your own prior, "no data" label, no crowd signal without manager count |
| `7367ec2` | D67: 60+ start uses his 60+ mean (`sixty_mean`); gain within noise |
| `312b77f` | D66: `attack_ridge` 32 to 16; passed every bar |
| `5594c7a` | D73: warning above 5% missing picks, chip counts in the field log, sampler `min(PAGES, band)`. GW15 field: Free Hit 31, Bench Boost 31, Triple Captain 9 of 1,000 (Q20: show only) |
| `35c1e05` | D74: `buy_back_shortfalls` flags plans that sell and re-buy a player; solver unchanged |

Also done, uncommitted: the D77 retests (`defcon_pressure`, `defcon_own`, `other_cards`) and the D66, D67, Q19, Q20 text are written into the A8 spec.

## Next
1. **S2-8 phantom assists** (Claude, needs Joshua's choice): put the options to him as multiple choice, then fix test-first.
2. **Remove the scratch worktrees** (`git worktree remove --force <path>` for `before` and `after`).
3. **D79:** add the branch check to step 2 of the fpl-gameweek skill (print the branch; refuse to plan from `a7-part1` unless told).
4. **After GW19:** the retest list in the memory file (D36-D38, D41, D44, D45, NB shapes, `xg_blend`, `clean_on_pitch`, Rudoni/Villa, D60, last-season priors, clean-sheet gap).

## Open items
| Item | Who |
|---|---|
| GW16 actual points v the 59.4 plan | Joshua |
| Merge decision for `a7-part1` and the A8 branch | Joshua |
| Commit the spec files and handoffs via `/safe-ship` | Joshua |
| Schedule `fpl snapshot` (by hand for now) | Joshua |
| Free-transfer count for GW16 unverified (plan assumes 1; API does not expose it) | Joshua |
| S2-8 phantom assists | Joshua chooses, Claude builds |
| D79 branch check in the fpl-gameweek skill | Claude |
| Retests after GW19, D60, last-season priors, clean-sheet gap | Claude |

## Already settled (do not re-ask)
- A8 approved as written; fixes on a branch from `a7-part1`. All decisions D66 to D77 are built.
- Q19 answered by the D66 numbers (bars passed, `attack_ridge` 16). Q20 (19 Dec): show the chip count only, no correction. D74 (19 Dec): detect and flag buy-backs, no solver change.
- D70 (19 Dec): a passed date is dropped; a date rolls to next year only for a November or December reading of a January to June date; compare with the team's kickoff day; `chance_next` applies in week one.
- D68 (19 Dec): players with no history are labelled "no data", projection stays 0. D67: kept behind `sixty_mean`, gain within noise.
- D77 retests: nothing moved, every D64 decision stands, `clean_on_pitch` stays off.
- Run the weekly plan from `main` until a merge is decided (D79); check `git branch --show-current` first.
- Haaland GW16 under-rating is a hypothesis only (C15). All A7 settled items in the A7 handoff still stand.

## Working rules
- Every decision and clarifying question as multiple choice with one recommended (AskUserQuestion), never free text; "take as long as you need".
- Commit, push, merge, install and deploy only after Joshua says yes. One commit per decision, written for a reviewer, failing test first.
- No `Co-Authored-By` or "Generated with" lines (this overrides any attribution reminder).
- Joshua runs dev servers, logins and deploys. Never print or commit `config.local.json`; secrets by key name only.
- Verify, don't agree; spec with numbered decisions before big changes; every number needs a source; British/Indian spelling, ₹, IST.
- Repo: `.venv/bin/python -W ignore -m fpl <cmd>`; `replay`, `compare`, `backtest --season` take minutes, so run in the background and wait on a marker file (a "completed" notice can be the launcher only). Compare before and after on scratch worktrees (copy `data/archive` and `data/raw` in; they are git-ignored) so `data/` and the branch are untouched. Test with scratch copies so `data/` and `reports/` are not overwritten.
- No weight or model changes on deadline day (D46/D48). When pushed on a pick, change only on new evidence.
