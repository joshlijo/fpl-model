"""python -m fpl plan [--refresh] [--sims N]"""
import argparse
import json
import pickle
from datetime import datetime
from pathlib import Path

from .api import fetch_all
from .data import build_context
from .planner import load_team, run_scenarios
from .projection import Settings, project
from .report import render

ROOT = Path(__file__).resolve().parent.parent
HORIZON_END = 19  # Bench Boost and Free Hit expire after GW19


def main() -> None:
    parser = argparse.ArgumentParser(prog="fpl")
    parser.add_argument("command", choices=["plan"])
    parser.add_argument("--refresh", action="store_true", help="refetch today's data")
    parser.add_argument("--sims", type=int, default=Settings.sims)
    args = parser.parse_args()

    config = json.loads((ROOT / "config.local.json").read_text())
    raw = fetch_all(config["team_id"], refresh=args.refresh)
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


if __name__ == "__main__":
    main()
