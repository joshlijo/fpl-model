# A7 part 2 prediction fixes (D57) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans.

**Goal:** Fix three known gaps one at a time, each behind a setting so `fpl compare` can judge it: clean sheets counted while the player is on the pitch (a), red cards and own goals in the cards source (b), the goal level retest (c, no code).

**Architecture:** `Settings.clean_on_pitch` and `Settings.other_cards` (0 = today's behaviour, so defaults reproduce the same random stream and numbers). `fpl compare --weeks A-B` runs a window so each change is judged on GW4–12 (D34) and on GW13–15 (holdout, D49), seeds 12 and 1.

**Spec:** A7 D57, D49; F37, F38. Diagnosis (15 Dec, GW4–15 pool, points a game): yellow −0.1031 actual v −0.0956 predicted; red −0.0165, own goals −0.0057, penalties saved +0.0022, missed −0.0013 (net +0.0009, left out: nothing to measure).

## Global Constraints
- Branch `a7-part1`, no push, `main` untouched until after GW16 (D48). Commit only when Joshua asks. Python 3.9, numpy, scipy only.
- Adopt a change only if it passes D34 on GW4–12 (correlation ≥ −1 se, no position's bias moves away from 0 by more than 1 se) on both seeds AND does not worsen correlation or squared error on GW13–15 by more than 1 se (D49).

## Review Focus
- With both settings 0 the projections are bit-identical to today's (no extra random draws). Test in Tasks 2 and 3.
- A player who plays 60+ minutes but leaves before a goal keeps the clean sheet when on; a full-match player does not. Test in Task 2.

### Task 1: `fpl compare --weeks A-B`
- [ ] Test `parse_weeks("4-12") == [4,...,12]` and a malformed string raises `SystemExit`; implement in `fpl/__main__.py`; `compare` uses it (default: all finished weeks from FIRST_GW).
### Task 2: clean sheets on the pitch (a)
- [ ] Test (simulate_side): start_minutes 75, goals_against always 1, goals on pitch binomial: clean-sheet points > 0 on, == 0 off; default identical to today. Implement `League.clean_on_pitch`, `simulate_gameweek(clean_on_pitch=…)`, `Settings.clean_on_pitch`, passed by `project`.
### Task 3: red cards and own goals (b)
- [ ] Test: with rates reds/own_goals set, `other_cards` on lowers mean points by ≈ rate×frac×(3 or 2); off leaves points identical. Implement rates `reds`, `own_goals` per 90 (shrunk like yellows) in `players.py`, simulation draws only when on, points into `cards_other`.
### Task 4: evidence and adoption
- [ ] `fpl compare --weeks 4-12` and `--weeks 13-15` for `clean_on_pitch=1`, `other_cards=1` (on top of kept), `goal_level=1`, `goal_level=0.5`. Record in A7; adopt those that pass; report clean-sheet predicted v actual after.
