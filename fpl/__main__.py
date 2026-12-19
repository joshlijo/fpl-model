"""python -m fpl plan [--wildcard] [--refresh] [--sims N] [--risk R] [--no-field] | backtest [--tune] [--day YYYY-MM-DD]
   | compare --set name=value [--set ...] [--seeds 12,1] [--day YYYY-MM-DD]
   | field-check [--day YYYY-MM-DD]  (spec D23: the field sample's calibration on GW9 onwards)"""
import argparse
import json
import pickle
from datetime import datetime
from pathlib import Path

from . import archive, backtest, field
from .api import DATA_DIR, cache_dir, fetch_all, fetch_json
from .data import build_context
from .planner import buy_back_shortfalls, run_normal, run_wildcard
from .odds import load_odds
from .players import live_crowd
from .projection import Settings, project
from .report import render
from .scoring import Scoring
from .state import load_state
from .takers import taker_changes

ROOT = Path(__file__).resolve().parent.parent
HORIZON_WEEKS = 8  # rolling horizon (spec D29)
LAST_GW = 38


def main() -> None:
    parser = argparse.ArgumentParser(prog="fpl")
    parser.add_argument("command", choices=["plan", "backtest", "compare", "field-check", "replay", "diagnose", "snapshot", "archive"])
    parser.add_argument("what", nargs="?", default="", help="diagnose: bench, chips or prices; archive: one season (spec A7)")
    parser.add_argument("--refresh", action="store_true", help="refetch today's data")
    parser.add_argument("--sims", type=int, default=Settings.sims)
    parser.add_argument("--day", default="", help="use the API cache of this date (YYYY-MM-DD)")
    parser.add_argument("--horizon", type=int, default=0, help="backtest: score K-week sums instead (spec D50)")
    parser.add_argument("--weeks", default="", help="compare: only these gameweeks, A-B (spec D49 holdout: 13-15)")
    parser.add_argument("--season", default="", help="backtest: a past season from the archive (spec D61)")
    parser.add_argument("--seasons", default="", help="compare: past seasons from the archive, comma-separated")
    parser.add_argument("--manager", default="both", choices=["model", "form", "both"], help="replay: who to replay")
    parser.add_argument("--first", type=int, default=backtest.FIRST_GW, help="replay: first gameweek")
    parser.add_argument("--tune", action="store_true", help="backtest: also tune settings (D17, D18)")
    parser.add_argument(
        "--wildcard", action="store_true",
        help="plan: the first week is a wildcard (compare with the draft)",
    )
    parser.add_argument(
        "--set", action="append", default=[], help="compare: a setting to change, name=value"
    )
    parser.add_argument("--seeds", default="12,1", help="compare: simulation seeds")
    parser.add_argument(
        "--risk", type=float, default=0.0,
        help="plan: risk against the field this week (spec D24); 0 = expected points, >0 shields, <0 chases",
    )
    parser.add_argument("--no-odds", action="store_true", help="skip the bookmaker odds (spec D45)")
    parser.add_argument(
        "--no-field", action="store_true",
        help="plan: skip the field sample (about 1,000 requests the first time each week)",
    )
    args = parser.parse_args()

    if args.command == "archive":  # spec D61: needs no team id or config
        for season in ([args.what] if args.what else archive.SEASONS):
            print(f"Archive {season}: {archive.download_season(season)}")
        return
    if args.command == "snapshot":
        print(f"Snapshot {args.day or 'today'}: {take_snapshot(args.day)}")
        return
    if args.command == "backtest" and args.season:  # spec D61: past seasons need no team id or API
        run_season_backtest(args.season, args)
        return
    if args.command == "compare" and args.seasons:
        run_season_compare(archive.parse_seasons(args.seasons), args)
        return
    config = json.loads((ROOT / "config.local.json").read_text())
    raw = fetch_all(config["team_id"], day=args.day, refresh=args.refresh)
    # Spec D45 (rejected 2 Dec 2026, retest after GW19): odds are fetched only when a weight is in
    # use, the default or a `compare --set odds_weight=...`; football-data.co.uk, two cached CSVs.
    wants_odds = Settings.odds_weight or any(item.startswith("odds_weight=") for item in args.set)
    if wants_odds and not args.no_odds:
        raw["odds"] = load_odds(raw, args.day, args.refresh, effective_goals_shape(args))
    if args.command == "backtest":
        run_backtest(raw, args)
        return
    if args.command == "compare":
        run_compare(raw, args)
        return
    if args.command == "replay":
        run_replay(raw, args)
        return
    if args.command == "diagnose":
        run_diagnose(raw, args)
        return
    if args.command == "field-check":
        run_field_check(raw, args)
        return
    ctx = build_context(raw)
    gws = list(range(ctx.as_of_gw, min(ctx.as_of_gw + HORIZON_WEEKS, LAST_GW + 1)))
    overrides = {
        int(pid): {int(gw): chance for gw, chance in weeks.items()}
        for pid, weeks in config.get("overrides", {}).items()
    }
    crowd = live_crowd(raw["bootstrap"])  # spec D42: unflagged players, the window so far
    changes = taker_changes(DATA_DIR, args.day or datetime.now().strftime("%Y-%m-%d"))  # spec D39
    proj = project(
        ctx, gws, Settings(sims=args.sims), overrides, crowd=crowd, taker_changes=changes,
        odds=raw.get("odds"),
    )
    if proj.ratings.missing_xg:  # spec A8 D69: say so, the ratings for those matches rest on goals alone
        print(f"NOTE: {proj.ratings.missing_xg} finished team-matches have no player xG yet and use goals instead")
    state = load_state(ctx, raw, gws, config.get("state"))
    draft = config["draft"] if args.wildcard else None
    eo, field_size = (None, 0) if args.no_field else field.latest_field(raw, args.day)
    scenarios = (
        run_wildcard(ctx, proj, state, draft) if args.wildcard
        else run_normal(ctx, proj, state, eo, args.risk, bool(Settings.simulated_bench))
    )
    prices = {pid: p.price for pid, p in ctx.players.items()}
    for label, plan in {"best": scenarios.best, **scenarios.alternatives}.items():  # spec A8 D74
        gaps = buy_back_shortfalls(plan, state, prices) if plan else {}
        if gaps:
            names = ", ".join(f"{ctx.players[pid].name} +£{gap:.1f}m" for pid, gap in gaps.items())
            print(f"WARNING: the {label} plan sells and re-buys {names}; priced at the selling price, "
                  f"so its budget is understated by £{sum(gaps.values()):.1f}m")
    with open(ROOT / "data" / f"gw{ctx.as_of_gw}-scenarios.pkl", "wb") as handle:
        pickle.dump((proj, scenarios, state), handle)
    stamp = datetime.now().strftime("%d %b %Y %H:%M IST")
    out = ROOT / "reports" / f"gw{ctx.as_of_gw}-plan.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text(render(ctx, proj, scenarios, state, stamp, draft, eo, args.risk, field_size))
    print(out)


def take_snapshot(day: str = "") -> str:
    """Spec D59: keep the day's bootstrap-static (injury flags, prices, penalty takers) so those can
    be backtested later. Needs no team id; safe to run from a daily schedule."""
    if (cache_dir(day) / "bootstrap-static.json").exists():
        return "already saved"
    return f"saved {len(fetch_json('bootstrap-static/', day)['elements'])} players"


def parse_weeks(text: str) -> list:
    """'4-12' -> [4, ..., 12]; '' -> [] (all finished weeks)."""
    if not text:
        return []
    try:
        first, last = (int(part) for part in text.split("-"))
    except ValueError:
        raise SystemExit(f"--weeks wants A-B, e.g. 4-12 (got {text!r})")
    return list(range(first, last + 1))


def parse_setting(item: str) -> tuple:
    """'goals_shape=15' -> ('goals_shape', 15.0); 'sims=500' -> ('sims', 500); 'x=none' -> ('x', None).
    Spec A8 D75: each value is cast to its setting's type, and the seed is refused (it has its own flag)."""
    from dataclasses import fields

    if "=" not in item:
        raise SystemExit(f"--set wants name=value (got {item!r})")
    name, value = item.split("=", 1)
    if name == "seed":
        raise SystemExit("--set seed is not allowed here: compare takes --seeds, replay uses the default seed")
    if name not in {f.name for f in fields(Settings)}:
        raise SystemExit(f"--set: no setting called {name!r}")
    try:
        if value == "none":
            return name, None
        return name, int(value) if name == "sims" else float(value)
    except ValueError:
        raise SystemExit(f"--set {name}: {value!r} is not a number")


def effective_goals_shape(args) -> float:
    """The goals_shape the run will use, so odds are converted with it (spec A8 D75)."""
    for item in args.set:
        if item.startswith("goals_shape="):
            return parse_setting(item)[1]
    return Settings.goals_shape


def _changes(args) -> dict:
    return dict(parse_setting(item) for item in args.set)


def season_raw(season: str) -> dict:
    return archive.load_season(season, archive.live_game_config())


def season_check(season: str, raw: dict) -> bool:
    """Spec D63: say whether the season reconciles; a season that fails is left out of pooled runs."""
    ok, why = archive.usable(raw, Scoring.from_bootstrap(raw["bootstrap"]))
    print(f"{season}: {'reconciles' if ok else 'NOT USABLE, ' + why}")
    return ok


def run_season_backtest(season: str, args) -> None:
    """Spec D64: the normal walk-forward on one archived season. Prints; never writes the results file."""
    raw = season_raw(season)
    season_check(season, raw)  # a warning only: the run still goes ahead
    settings = Settings(sims=args.sims)
    gws = [w for w in archive.played_weeks(raw) if backtest.FIRST_GW <= w < build_context(raw).as_of_gw]
    if not gws:  # spec A8 D76 (S4-8)
        raise SystemExit(f"{season}: no weeks to backtest (none played from GW{backtest.FIRST_GW})")
    rows = backtest.run(raw, gws, settings)
    print(backtest.render(rows, settings, datetime.now().strftime("%d %b %Y %H:%M IST"), f"archive {season}"))


def run_season_compare(seasons: list, args) -> None:
    """Spec D64: the change judged on every checked week of every season, pooled."""
    changes = _changes(args)
    seeds = tuple(int(s) for s in args.seeds.split(","))
    outs = []
    for season in seasons:
        raw = season_raw(season)
        if not season_check(season, raw):
            continue
        gws = [w for w in archive.played_weeks(raw) if backtest.FIRST_GW <= w < build_context(raw).as_of_gw]
        if not gws:
            print(f"{season}: no weeks to compare, left out")
            continue
        outs.append(backtest.compare_settings(raw, gws, Settings(sims=args.sims), changes, seeds, len(gws)))
        print(f"== {season}\n{backtest.format_comparison(changes, outs[-1])}")
    if not outs:  # spec A8 D76 (S4-2)
        raise SystemExit("no usable season to compare: every season failed its check or had no weeks")
    for seed, pooled in zip(seeds, backtest.pool_changes(outs)):
        c, cs = pooled["corr_change"]
        q, qs = pooled["mse_change"]
        print(f"POOLED seed {seed}: {pooled['weeks']} weeks, corr {c:+.4f} ± {cs:.4f}, MSE {q:+.4f} ± {qs:.4f}")


def run_compare(raw: dict, args) -> None:
    changes = _changes(args)
    upcoming = build_context(raw).as_of_gw
    gws = parse_weeks(args.weeks) or list(range(backtest.FIRST_GW, upcoming))
    seeds = tuple(int(s) for s in args.seeds.split(","))
    out = backtest.compare_settings(raw, gws, Settings(sims=args.sims), changes, seeds)
    print(backtest.format_comparison(changes, out))


REPLAY_SIMS = 2000  # replay solves a plan a week, so fewer simulations than a normal run


def run_replay(raw: dict, args) -> None:
    """Spec D51: replay the planner from `--first`; `--set` takes Settings or Problem fields (D53)."""
    from dataclasses import fields, replace

    from .optimise import Problem
    from .replay import compare_replays, replay

    settings, planner = Settings(sims=REPLAY_SIMS if args.sims == Settings.sims else args.sims), {}
    horizon = args.horizon or HORIZON_WEEKS
    problem_fields = {f.name for f in fields(Problem)}
    for item in args.set:
        name, value = item.split("=", 1)
        if name == "horizon":  # the planning horizon in weeks, tested against HORIZON_WEEKS
            horizon = int(value)
        elif name in problem_fields:
            planner[name] = float(value)
        else:
            name, value = parse_setting(item)
            settings = replace(settings, **{name: value})
    last = build_context(raw).as_of_gw - 1
    if last < args.first:  # spec A8 D76 (S4-7)
        raise SystemExit(f"no weeks to replay: --first {args.first}, last finished week {last}")
    managers = ["model", "form"] if args.manager == "both" else [args.manager]
    results = {m: replay(raw, args.first, last, m, settings, horizon, planner, bool(settings.simulated_bench))
               for m in managers}
    actual = {r["event"]: r["points"] - r["event_transfers_cost"] for r in raw["entry_history"]["current"]}
    for m, r in results.items():
        if not r.optimal:
            print(f"WARNING: a {m} solve stopped at its time limit; its numbers are not exact")
    print("| GW | " + " | ".join(f"{m} net" for m in managers) + " | Joshua (with chips, information only) |")
    print("|---|" + "---|" * (len(managers) + 1))
    for i, gw in enumerate(range(args.first, last + 1)):
        cells = " | ".join(f"{results[m].weekly_net()[i]:.0f}" for m in managers)
        print(f"| {gw} | {cells} | {actual.get(gw, float('nan'))} |")
    print("| Total | " + " | ".join(f"{results[m].net:.0f}" for m in managers)
          + f" | {sum(actual.get(g, 0) for g in range(args.first, last + 1))} |")
    if len(managers) == 2:
        diff, se = compare_replays(results["model"], results["form"])
        print(f"\nModel minus form: {diff:+.2f} ± {se:.2f} points a week over {last - args.first + 1} weeks")
    if args.set and "model" in results:  # paired against the same replay with default settings
        default = replay(raw, args.first, last, "model", Settings(sims=settings.sims, seed=settings.seed),
                         args.horizon or HORIZON_WEEKS, None, bool(Settings.simulated_bench))
        diff, se = compare_replays(results["model"], default)
        print(f"\nWith {args.set} minus defaults: {diff:+.2f} ± {se:.2f} points a week, net {results['model'].net:.0f} v {default.net:.0f}")


def run_diagnose(raw: dict, args) -> None:
    """Spec D52, D54, D55: read-only numbers; `bench` and `chips` use the last `plan` run's projection."""
    from . import diagnose

    ctx = build_context(raw)
    if args.what == "prices":
        rows = diagnose.price_flow_table(raw)
        print("| Crowd flow before the deadline | Player-weeks | Price change before (0.1m) | Price change after (0.1m) | Share that moved after |")
        print("|---|---|---|---|---|")
        for label, n, same, after, moved in diagnose.summarise_price_flow(rows):
            print(f"| {label} | {n} | {same:+.2f} | {after:+.2f} | {moved:.0%} |")
        return
    saved = ROOT / "data" / f"gw{ctx.as_of_gw}-scenarios.pkl"
    if not saved.exists():
        raise SystemExit(f"no {saved.name}: run `fpl plan` first")
    with open(saved, "rb") as handle:
        proj, scenarios, state = pickle.load(handle)
    gw, best = proj.gws[0], scenarios.best
    if args.what == "bench":
        starters = best.starters[gw]
        bench = [p for p in best.scoring_squads[gw] if p not in starters]
        out = diagnose.bench_vice_value(
            proj.samples, starters, bench, best.captain[gw], {p: q.position for p, q in ctx.players.items()}
        )
        print(f"GW{gw} best plan, points a week: auto-subs add {out['autosub']:.2f}, the vice-captain adds "
              f"{out['vice']:.2f}; the planner values the bench at {out['planner_assumes']:.2f} "
              "(a player 'did not play' when his simulated points are 0)")
    elif args.what == "chips":
        from .optimise import bench_boost_timing, solve_best_free_hit
        from .planner import build_problem
        from .state import load_state

        chips = {
            name: [[w["start_event"], w["stop_event"]] for w in raw["bootstrap"].get("chips", [])
                   if w["name"] == name and w["start_event"] > gw]
            for name in ("bboost", "freehit")
        }
        later = load_state(ctx, raw, proj.gws, {"chips": chips})
        problem = build_problem(ctx, proj, later, start_squad=tuple(later.squad))
        plan, free_hit = solve_best_free_hit(problem)
        print(f"Second-half chip windows {chips}, plan GW{proj.gws[0]}–{proj.gws[-1]}")
        print("Free Hit week -> planner score:", {w: round(v, 1) for w, v in free_hit.items()})
        print("Bench Boost week -> (planner score, what the bench adds):",
              {w: (round(v[0], 1), None if v[1] is None else round(v[1], 1))
               for w, v in bench_boost_timing(problem).items()})
        print("Triple Captain adds, by week:", {w: round(v, 1) for w, v in diagnose.triple_captain_table(plan, proj).items()})
    else:
        raise SystemExit("diagnose bench | chips | prices")


FIELD_CHECK_FIRST_GW = 9  # spec D23, GW9 onwards (Joshua, 2 Dec 2026: GW9-12 on 1 Dec data)


def run_field_check(raw: dict, args) -> None:
    upcoming = build_context(raw).as_of_gw
    gws = list(range(FIELD_CHECK_FIRST_GW, upcoming))
    if not gws:  # spec A8 D76 (S4-7)
        raise SystemExit(f"no weeks to check: field-check starts at GW{FIELD_CHECK_FIRST_GW}, the next week is GW{upcoming}")
    picks = field.fetch_field(raw, [gws[0] - 1, *gws], args.day)
    checks = backtest.field_check(raw, gws, Settings(sims=args.sims), picks)
    print(backtest.format_field_check(checks))


def run_backtest(raw: dict, args) -> None:
    settings = Settings(sims=args.sims)
    upcoming = build_context(raw).as_of_gw
    gws = list(range(backtest.FIRST_GW, upcoming))
    if args.horizon:  # spec D50: print only, never overwrite the results file
        from .horizon import format_horizon, run_horizon

        ks = sorted({1, 4, 8, args.horizon})
        print(format_horizon({k: run_horizon(raw, gws, k, settings) for k in ks}))
        return
    rows = backtest.run(raw, gws, settings)
    team_rows = backtest.run_teams(raw, gws, settings)
    verdicts = backtest.tune(raw, gws, settings) if args.tune else None
    stamp = datetime.now().strftime("%d %b %Y %H:%M IST")
    day = args.day or datetime.now().strftime("%Y-%m-%d")
    out = ROOT / "docs" / "backtest-results.md"
    out.write_text(backtest.render(rows, settings, stamp, day, verdicts, team_rows))
    print(out)


if __name__ == "__main__":
    main()
