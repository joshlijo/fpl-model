"""python -m fpl plan [--wildcard] [--refresh] [--sims N] [--risk R] [--no-field] | backtest [--tune] [--day YYYY-MM-DD]
   | compare --set name=value [--set ...] [--seeds 12,1] [--day YYYY-MM-DD]
   | field-check [--day YYYY-MM-DD]  (spec D23: the field sample's calibration on GW9 onwards)"""
import argparse
import json
import pickle
from datetime import datetime
from pathlib import Path

from . import backtest, field
from .api import DATA_DIR, fetch_all
from .data import build_context
from .planner import run_normal, run_wildcard
from .odds import load_odds
from .players import live_crowd
from .projection import Settings, project
from .report import render
from .state import load_state
from .takers import taker_changes

ROOT = Path(__file__).resolve().parent.parent
HORIZON_WEEKS = 8  # rolling horizon (spec D29)
LAST_GW = 38


def main() -> None:
    parser = argparse.ArgumentParser(prog="fpl")
    parser.add_argument("command", choices=["plan", "backtest", "compare", "field-check"])
    parser.add_argument("--refresh", action="store_true", help="refetch today's data")
    parser.add_argument("--sims", type=int, default=Settings.sims)
    parser.add_argument("--day", default="", help="use the API cache of this date (YYYY-MM-DD)")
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

    config = json.loads((ROOT / "config.local.json").read_text())
    raw = fetch_all(config["team_id"], day=args.day, refresh=args.refresh)
    # Spec D45 (rejected 2 Dec 2026, retest after GW19): odds are fetched only when a weight is in
    # use, the default or a `compare --set odds_weight=...`; football-data.co.uk, two cached CSVs.
    wants_odds = Settings.odds_weight or any(item.startswith("odds_weight=") for item in args.set)
    if wants_odds and not args.no_odds:
        raw["odds"] = load_odds(raw, args.day, args.refresh, Settings.goals_shape)
    if args.command == "backtest":
        run_backtest(raw, args)
        return
    if args.command == "compare":
        run_compare(raw, args)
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
    state = load_state(ctx, raw, gws, config.get("state"))
    draft = config["draft"] if args.wildcard else None
    eo, field_size = (None, 0) if args.no_field else field.latest_field(raw, args.day)
    scenarios = (
        run_wildcard(ctx, proj, state, draft) if args.wildcard
        else run_normal(ctx, proj, state, eo, args.risk)
    )
    with open(ROOT / "data" / f"gw{ctx.as_of_gw}-scenarios.pkl", "wb") as handle:
        pickle.dump((proj, scenarios, state), handle)
    stamp = datetime.now().strftime("%d %b %Y %H:%M IST")
    out = ROOT / "reports" / f"gw{ctx.as_of_gw}-plan.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text(render(ctx, proj, scenarios, state, stamp, draft, eo, args.risk, field_size))
    print(out)


def run_compare(raw: dict, args) -> None:
    changes = {}
    for item in args.set:
        name, value = item.split("=", 1)
        changes[name] = None if value == "none" else float(value)
    upcoming = build_context(raw).as_of_gw
    gws = list(range(backtest.FIRST_GW, upcoming))
    seeds = tuple(int(s) for s in args.seeds.split(","))
    out = backtest.compare_settings(raw, gws, Settings(sims=args.sims), changes, seeds)
    print(backtest.format_comparison(changes, out))


FIELD_CHECK_FIRST_GW = 9  # spec D23, GW9 onwards (Joshua, 2 Dec 2026: GW9-12 on 1 Dec data)


def run_field_check(raw: dict, args) -> None:
    upcoming = build_context(raw).as_of_gw
    gws = list(range(FIELD_CHECK_FIRST_GW, upcoming))
    picks = field.fetch_field(raw, [gws[0] - 1, *gws], args.day)
    checks = backtest.field_check(raw, gws, Settings(sims=args.sims), picks)
    print(backtest.format_field_check(checks))


def run_backtest(raw: dict, args) -> None:
    settings = Settings(sims=args.sims)
    upcoming = build_context(raw).as_of_gw
    gws = list(range(backtest.FIRST_GW, upcoming))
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
