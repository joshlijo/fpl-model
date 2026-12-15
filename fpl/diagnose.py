"""Read-only diagnoses for spec A7: bench and vice-captain value (D52), second-half chips (D54)
and price moves (D55). They report numbers; nothing here changes a projection or a plan."""
import numpy as np

from .optimise import BENCH_WEIGHT, FORMATION
from .players import crowd_flow

FLOW_BUCKETS = ((-1.0, -0.05, "≤ −0.05"), (-0.05, 0.05, "−0.05 to 0.05"), (0.05, 1.01, "≥ +0.05"))


def _legal(counts: dict) -> bool:
    return all(FORMATION[pos][0] <= counts.get(pos, 0) <= FORMATION[pos][1] for pos in FORMATION)


def bench_vice_value(
    samples: dict, starters: list, bench: list, captain: int, position: dict,
    bench_weight: float = BENCH_WEIGHT,
) -> dict:
    """Mean points a week from auto-subs and the vice-captain, from the first week's simulated
    points (`samples`: pid -> array over sims), against what the planner assumes for the bench.

    A player "did not play" when his simulated points are 0 (an approximation: a player who
    plays can score 0). Bench order: outfield by descending mean, the goalkeeper replaces only the
    goalkeeper. Each non-playing starter takes the first bench player who played and keeps the
    formation legal. The vice is the starter, other than the captain, with the highest mean."""
    sims = len(next(iter(samples.values())))
    zero = np.zeros(sims)  # a squad player with no fixture has no samples: he scores 0
    samples = {p: samples.get(p, zero) for p in {*starters, *bench, captain}}
    mean = {pid: float(np.mean(samples[pid])) for pid in samples}
    outfield = sorted((p for p in bench if position[p] != 1), key=lambda p: -mean[p])
    keeper = next((p for p in bench if position[p] == 1), None)
    vice = max((p for p in starters if p != captain), key=lambda p: mean[p])
    sub_points = vice_points = 0.0
    for i in range(sims):
        counts = {pos: sum(position[p] == pos for p in starters) for pos in FORMATION}
        free = list(outfield)
        for p in starters:
            if samples[p][i] != 0:
                continue
            if position[p] == 1:
                if keeper is not None and samples[keeper][i] != 0:
                    sub_points += samples[keeper][i]
                continue
            for q in free:
                after = dict(counts)
                after[position[p]] -= 1
                after[position[q]] += 1
                if samples[q][i] != 0 and _legal(after):
                    sub_points += samples[q][i]
                    counts = after
                    free.remove(q)
                    break
        if samples[captain][i] == 0:
            vice_points += samples[vice][i]
    return {
        "autosub": sub_points / sims,
        "vice": vice_points / sims,
        "planner_assumes": bench_weight * sum(mean[p] for p in bench),
        "captain_zero": float(np.mean(samples[captain] == 0)),
    }


def triple_captain_table(plan, proj) -> dict:
    """gw -> what a Triple Captain would add that week: the captain's expected points again."""
    return {gw: proj.mean(plan.captain[gw], gw) for gw in proj.gws if gw in plan.captain}


def price_flow_table(raw: dict) -> list:
    """For each player and gameweek g with rows at g-1, g and g+1: the crowd flow at g (net
    transfers in the window before g's deadline, as a share of owners) and the price change from
    g-1 to g (`change_same`, already happened) and from g to g+1 (`change_next`), in tenths of £m."""
    rows = []
    for pid, history in raw["histories"].items():
        by_round = {h["round"]: h for h in history}
        for g, h in by_round.items():
            before, after = by_round.get(g - 1), by_round.get(g + 1)
            if before is None or after is None or "transfers_balance" not in h:
                continue
            rows.append({
                "pid": pid, "gw": g, "flow": crowd_flow(h["transfers_balance"], h["selected"]),
                "change_same": h["value"] - before["value"], "change_next": after["value"] - h["value"],
            })
    return rows


def summarise_price_flow(rows: list) -> list:
    """(bucket, player-weeks, mean change before g, mean change after g, share that moved after g)."""
    out = []
    for lo, hi, label in FLOW_BUCKETS:
        group = [r for r in rows if lo <= r["flow"] < hi]
        if group:
            out.append((
                label, len(group), float(np.mean([r["change_same"] for r in group])),
                float(np.mean([r["change_next"] for r in group])),
                float(np.mean([r["change_next"] != 0 for r in group])),
            ))
    return out
