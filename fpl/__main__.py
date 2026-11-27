"""python -m fpl plan [--refresh] [--sims N] | backtest [--tune] [--day YYYY-MM-DD]"""
import argparse
import json
import pickle
from datetime import datetime
from pathlib import Path

from . import backtest
from .api import fetch_all
from .data import build_context
from .planner import load_team, run_scenarios
from .projection import Settings, project
from .report import render

ROOT = Path(__file__).resolve().parent.parent
HORIZON_END = 19  # Bench Boost and Free Hit expire after GW19


def main() -> None:
    parser = argparse.ArgumentParser(prog="fpl")
    parser.add_argument("command", choices=["plan", "backtest"])
    parser.add_argument("--refresh", action="store_true", help="refetch today's data")
    parser.add_argument("--sims", type=int, default=Settings.sims)
    parser.add_argument("--day", default="", help="use the API cache of this date (YYYY-MM-DD)")
    parser.add_argument("--tune", action="store_true", help="backtest: also tune settings (D17, D18)")
    args = parser.parse_args()

    config = json.loads((ROOT / "config.local.json").read_text())
    raw = fetch_all(config["team_id"], day=args.day, refresh=args.refresh)
    if args.command == "backtest":
        run_backtest(raw, args)
        return
    ctx = build_context(raw)
    gws = list(range(ctx.as_of_gw, HORIZON_END + 1))
    overrides = {
        int(pid): {int(gw): chance for gw, chance in weeks.items()}
        for pid, weeks in config.get("overrides", {}).items()
    }
    proj = project(ctx, gws, Settings(sims=args.sims), overrides)
    team = load_team(ctx, raw, config["draft"])
    scenarios = run_scenarios(ctx, proj, team)
    with open(ROOT / "data" / f"gw{ctx.as_of_gw}-scenarios.pkl", "wb") as handle:
        pickle.dump((proj, scenarios, team), handle)
    stamp = datetime.now().strftime("%d %b %Y %H:%M IST")
    out = ROOT / "reports" / f"gw{ctx.as_of_gw}-plan.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text(render(ctx, proj, scenarios, team, stamp))
    print(out)


def run_backtest(raw: dict, args) -> None:
    settings = Settings(sims=args.sims)
    upcoming = build_context(raw).as_of_gw
    gws = list(range(backtest.FIRST_GW, upcoming))
    rows = backtest.run(raw, gws, settings)
    verdicts = backtest.tune(raw, gws, settings) if args.tune else None
    stamp = datetime.now().strftime("%d %b %Y %H:%M IST")
    day = args.day or datetime.now().strftime("%Y-%m-%d")
    out = ROOT / "docs" / "backtest-results.md"
    out.write_text(backtest.render(rows, settings, stamp, day, verdicts))
    print(out)


if __name__ == "__main__":
    main()
