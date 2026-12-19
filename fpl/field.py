"""The field near Joshua's rank, from a sample of real managers' picks (spec A3: D21-D23).

D21: 20 random pages of the overall league's standings (50 managers each) inside a band around
Joshua's overall rank, with a fixed seed. D22: a player's effective ownership is the mean pick
multiplier across the sample (0 bench, 1 starter, 2 captain, 3 triple captain); auto-subs aren't
modelled. Before the deadline the coming week's picks are private, so the field for a plan is
the sample's picks from the week before (Joshua, 2 Dec 2026).
"""
import random

import numpy as np

from .api import fetch_json

PAGES = 20
PAGE_SIZE = 50
BAND = (0.68, 1.36)  # x Joshua's rank: D21's 2M-4M around 2.94M, moving with his rank
SEED = 12
OVERALL_LEAGUE = 314


def joshua_rank(raw: dict) -> int:
    """Overall rank after the latest finished gameweek."""
    return raw["entry_history"]["current"][-1]["overall_rank"]


def sample_pages(rank: int, gw: int, seed: int = SEED) -> list:
    """Standings pages to draw for a band around `rank`; redrawn each gameweek (D21)."""
    lo, hi = (max(1, int(rank * f / PAGE_SIZE)) for f in BAND)
    return sorted(random.Random(seed * 1000 + gw).sample(range(lo, hi + 1), min(PAGES, hi - lo + 1)))


def sample_managers(rank: int, gw: int, day: str = "", log=print) -> list:
    """Entry ids of the sampled managers (about 1,000)."""
    ids = []
    for page in sample_pages(rank, gw):
        data = fetch_json(
            f"leagues-classic/{OVERALL_LEAGUE}/standings/?page_standings={page}", day,
            cache_name=f"field/standings_{page}",
        )
        ids += [row["entry"] for row in data["standings"]["results"]]
    log(f"field: {len(ids)} managers from {PAGES} pages around rank {rank:,}")
    return ids


def manager_picks(entry: int, gw: int, day: str = ""):
    """The manager's picks that week, or None if they have none (joined later, or not found)."""
    try:
        return fetch_json(f"entry/{entry}/event/{gw}/picks/", day, cache_name=f"field/picks_{entry}_{gw}")
    except Exception:  # 404 for managers who hadn't joined yet
        return None


def multipliers(picks: dict) -> dict:
    """Player id -> multiplier as the manager picked them, before auto-subs.

    The API reports multipliers after auto-subs: a substitute who came on has 1 and the starter
    he replaced 0, and if the captain didn't play the vice-captain has the captain's multiplier
    (checked on the 1 Dec sample, 2 Dec 2026). Using those would tell the model who didn't play,
    so the picks are rebuilt from `automatic_subs` and the captain flags."""
    chip = picks.get("active_chip")
    mult = {p["element"]: p["multiplier"] for p in picks["picks"]}
    for sub in picks.get("automatic_subs") or []:
        mult[sub["element_in"]], mult[sub["element_out"]] = 0, 1
    if chip == "bboost":  # all 15 count; the API shows 0 for those who didn't play
        mult = {pid: max(m, 1) for pid, m in mult.items()}
    armband = 3 if chip == "3xc" else 2
    for p in picks["picks"]:
        if p["is_captain"]:
            mult[p["element"]] = armband
        elif p["is_vice_captain"] and mult[p["element"]] == armband and armband > 1:
            mult[p["element"]] = 1
    return {pid: m for pid, m in mult.items() if m}


CHIP_NAMES = {"freehit": "Free Hit", "bboost": "Bench Boost", "3xc": "Triple Captain"}
MISSING_WARN = 0.05  # A8 D73: warn when more than this share of the sample has no picks


def chip_counts(all_picks: list) -> dict:
    """Managers per chip (Free Hit, Bench Boost, Triple Captain) among those with picks (A8 D73).
    A Free Hit squad lasts one week, so it is shown, not corrected (Joshua, 19 Dec 2026, Q20)."""
    counts = {}
    for picks in all_picks:
        chip = picks.get("active_chip") if picks else None
        if chip in CHIP_NAMES:
            counts[chip] = counts.get(chip, 0) + 1
    return counts


def effective_ownership(all_picks: list) -> dict:
    """Mean multiplier per player across managers (D22). Managers without picks are skipped."""
    present = [p for p in all_picks if p]
    eo = {}
    for picks in present:
        for pid, m in multipliers(picks).items():
            eo[pid] = eo.get(pid, 0.0) + m
    return {pid: total / len(present) for pid, total in eo.items()} if present else {}


def fetch_field(raw: dict, gws: list, day: str = "", log=print) -> dict:
    """gw -> list of picks (one per sampled manager) for each gameweek in `gws`. The sample is the
    one drawn for the coming week, so the validation's managers are chosen by today's rank (D23's
    stated look-ahead in who is sampled, not in their points)."""
    current = max(e["event"] for e in raw["entry_history"]["current"])
    managers = sample_managers(joshua_rank(raw), current + 1, day, log)
    out = {}
    for gw in gws:
        out[gw] = [manager_picks(m, gw, day) for m in managers]
        have = sum(p is not None for p in out[gw])
        log(f"field: GW{gw} picks for {have} of {len(managers)}")
        if managers and (len(managers) - have) / len(managers) > MISSING_WARN:
            log(f"field: WARNING {len(managers) - have} of {len(managers)} managers have no GW{gw} picks "
                f"(over {MISSING_WARN:.0%}); the field may be thin or a fetch is failing")
        chips = chip_counts(out[gw])
        if chips:
            log(f"field: GW{gw} chips in the sample: "
                + ", ".join(f"{CHIP_NAMES[c]} {n}" for c, n in chips.items()) + " (shown, not corrected)")
    return out


def as_picked(mult: dict, points: dict) -> float:
    """Points scored by a set of multipliers (from `multipliers`: as picked, no auto-subs)."""
    return float(sum(m * points.get(pid, 0.0) for pid, m in mult.items()))


def coverage_rows(managers: list, eo: dict, samples: dict, actual: dict) -> list:
    """D23: for each manager, (actual, predicted mean, p10, p90) of their points minus the field's.
    `managers` is a list of multiplier dicts; `samples` is player id -> simulated points; `actual`
    is player id -> actual points that week."""
    pids = sorted(set(samples) | set(eo) | {p for m in managers for p in m})
    sims = len(next(iter(samples.values())))
    S = np.vstack([samples.get(p, np.zeros(sims)) for p in pids])
    index = {p: i for i, p in enumerate(pids)}
    field_vec = np.zeros(len(pids))
    for p, v in eo.items():
        field_vec[index[p]] = v
    field_sims = field_vec @ S
    field_actual = as_picked(eo, actual)
    rows = []
    for mult in managers:
        vec = np.zeros(len(pids))
        for p, m in mult.items():
            vec[index[p]] = m
        diff = vec @ S - field_sims
        rows.append((
            as_picked(mult, actual) - field_actual,
            float(diff.mean()), float(np.percentile(diff, 10)), float(np.percentile(diff, 90)),
        ))
    return rows


def latest_field(raw: dict, day: str = "", log=print) -> tuple:
    """(effective ownership, managers with picks) for planning the coming week: the sample's
    picks from the latest gameweek, since the coming week's are private (Joshua, 2 Dec 2026)."""
    current = next(e["id"] for e in raw["bootstrap"]["events"] if e["is_current"])
    picks = fetch_field(raw, [current], day, log)[current]
    return effective_ownership(picks), sum(p is not None for p in picks)
