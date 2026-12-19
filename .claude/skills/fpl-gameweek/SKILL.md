---
name: fpl-gameweek
description: Use when the user asks what to do for an FPL gameweek, e.g. deadline-day captain, bench, transfers or chips, or whether to trust a model pick like "are you sure about X".
---

# fpl-gameweek

Projections are estimates, not advice. Join the model to team news and fixtures, and show the evidence for every call.

## 1. State
- Deadline time in IST, from the API events data.
- Last plan: the latest `reports/gw<N>-plan.md` and the newest update in `docs/2026-11-27-stage-2-handoff.md`.
- `config.local.json`: show key names only. Ask whether `state` (free transfers, chips such as an active Bench Boost) needs correcting.

## 2. Run the model
First run `git branch --show-current` and print it. Plan from `main` (spec A8 D79). If it says `a7-part1`, stop and refuse to plan unless Joshua says so; any other branch, say so and ask.

`.venv/bin/python -W ignore -m fpl plan --refresh` in the background (about 2 min, plus about 6 min for the field the first time each week). Do not tune or change weights on deadline day.

## 3. Team news
WebSearch press conferences and injury news. Turn each into an `overrides` entry (player id, gameweek, chance 0 to 1). Show the proposed edit and wait for a yes before changing the file, then re-run.

## 4. Checks to make every time
- Fixtures: the next 2 to 3 gameweeks for the captain, defenders and anyone being kept.
- Bench order: the likeliest autosub, and whether any starter might not play.
- Form and rotation risk, shown beside the model's number.

## 5. Answer
Captain and vice, XI and bench order, transfers and chip call. Each with the model's expected points and any news source. Mark where model and news disagree. When the user asks "are you sure?", re-check the evidence and say what changed or that nothing did; never flip just because it was asked.

## After the week
Compare actual points with the plan and note one lesson in the handoff doc.
