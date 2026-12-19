"""Per-player rates (spec D3) and minutes model (spec D4)."""
from collections import defaultdict
from dataclasses import dataclass

from .data import Context, Player
from .teams import match_xg
from .weights import recency_weight

PRIOR_NINETIES = 4.0  # how many 90s of evidence the price/position prior is worth
START_PRIOR = 0.5  # pseudo-games pulling the start chance towards the position's rate (spec D26)
PRICE_BAND = 1.0  # prior uses players within £1.0m of this price
STARTER_MINUTES = 60
MIN_TEAM_XG = 0.01  # below this, no team xG stands behind a player's minutes and his shares are meaningless
RATE_KEYS = ("goal_share", "assist_share", "defcon", "saves", "bps_base", "yellows", "reds", "own_goals")
# BPS awarded per event, used to strip events out of a player's base BPS rate.
BPS_GOAL = {1: 12, 2: 12, 3: 18, 4: 24}
BPS_ASSIST = 9
BPS_CLEAN_SHEET = {1: 12, 2: 12, 3: 0, 4: 0}
BPS_SAVE = 2
BPS_CONCEDED = {1: -4, 2: -4, 3: 0, 4: 0}


@dataclass
class Minutes:
    p_start: float
    p_sixty_if_start: float
    start_minutes: float
    p_cameo: float
    cameo_minutes: float
    sixty_minutes: float = None  # spec A8 D67: mean minutes of his 60+ starts; None = use start_minutes

    @property
    def expected(self) -> float:
        return self.p_start * self.start_minutes + (1 - self.p_start) * self.p_cameo * self.cameo_minutes


@dataclass
class Profile:
    player: Player
    rates: dict  # per 90 (shares are fractions of team xG while on the pitch)
    minutes: Minutes
    nineties: float


def _team_of_row(ctx: Context, row: dict) -> int:
    fixture = ctx.fixture(row["fixture"])
    return fixture.home if row["was_home"] else fixture.away


def raw_rates(ctx: Context, player: Player, half_life: float, team_xg: dict) -> tuple:
    """Recency-weighted totals and weighted 90s for one player."""
    sums = defaultdict(float)
    nineties = 0.0
    for row in player.history:
        minutes = row["minutes"]
        if minutes == 0:
            continue
        w = recency_weight(row["round"], ctx.as_of_gw, half_life)
        frac = minutes / 90
        team_xg_on_pitch = team_xg.get((row["fixture"], _team_of_row(ctx, row)), 0.0) * frac
        pos = player.position
        events_bps = (
            BPS_GOAL[pos] * row["goals_scored"]
            + BPS_ASSIST * row["assists"]
            + BPS_CLEAN_SHEET[pos] * row["clean_sheets"]
            + BPS_SAVE * row["saves"]
            + BPS_CONCEDED[pos] * row["goals_conceded"]
        )
        sums["xg"] += w * float(row["expected_goals"])
        sums["xa"] += w * float(row["expected_assists"])
        sums["team_xg"] += w * team_xg_on_pitch
        sums["defcon"] += w * row.get("defensive_contribution", 0)
        sums["saves"] += w * row["saves"]
        sums["bps_base"] += w * (row["bps"] - events_bps)
        sums["yellows"] += w * row["yellow_cards"]
        sums["reds"] += w * row.get("red_cards", 0)
        sums["own_goals"] += w * row.get("own_goals", 0)
        nineties += w * frac
    return sums, nineties


def _per_ninety(sums: dict, nineties: float) -> dict:
    team = max(sums["team_xg"], 1e-6)
    return {
        "goal_share": sums["xg"] / team,
        "assist_share": sums["xa"] / team,
        "defcon": sums["defcon"] / max(nineties, 1e-6),
        "saves": sums["saves"] / max(nineties, 1e-6),
        "bps_base": sums["bps_base"] / max(nineties, 1e-6),
        "yellows": sums["yellows"] / max(nineties, 1e-6),
        "reds": sums["reds"] / max(nineties, 1e-6),
        "own_goals": sums["own_goals"] / max(nineties, 1e-6),
    }


@dataclass
class StartBase:
    """What a start looks like for a position, from history rows before the cutoff (spec D26)."""
    rate: float  # share of rows that were starts
    p_sixty: float  # share of starts lasting 60+ minutes
    minutes: float  # mean minutes in a start


def start_base_rates(ctx: Context) -> dict:
    rows, starts, sixty, minutes = (defaultdict(float) for _ in range(4))
    for player in ctx.players.values():
        for row in player.history:
            rows[player.position] += 1
            if row["starts"]:
                starts[player.position] += 1
                sixty[player.position] += row["minutes"] >= STARTER_MINUTES
                minutes[player.position] += row["minutes"]
    return {
        pos: StartBase(
            rate=starts[pos] / rows[pos],
            p_sixty=sixty[pos] / starts[pos] if starts[pos] else 0.0,
            minutes=minutes[pos] / starts[pos] if starts[pos] else 0.0,
        )
        for pos in rows
    }


def minutes_model(
    ctx: Context,
    player: Player,
    half_life: float,
    start_prior: float = 0.0,
    start_base: StartBase = None,
) -> Minutes:
    """Raw frequencies from ~2.4 weighted games sit at exactly 0 or 1, so the start chance is
    pulled towards the position's start rate by `start_prior` pseudo-games. A player with no
    starts of his own gets the position's 60+ chance and start minutes (spec D26)."""
    w_all = w_start = w_sixty = w_bench = w_cameo = 0.0
    start_mins = cameo_mins = sixty_mins = 0.0
    for row in player.history:
        w = recency_weight(row["round"], ctx.as_of_gw, half_life)
        w_all += w
        if row["starts"]:
            w_start += w
            start_mins += w * row["minutes"]
            if row["minutes"] >= STARTER_MINUTES:
                w_sixty += w
                sixty_mins += w * row["minutes"]
        else:
            w_bench += w
            if row["minutes"] > 0:
                w_cameo += w
                cameo_mins += w * row["minutes"]
    if w_all == 0:
        return Minutes(0.0, 0.0, 0.0, 0.0, 0.0)
    base = start_base or StartBase(0.0, 0.0, 0.0)
    start_minutes = start_mins / w_start if w_start else base.minutes
    return Minutes(
        p_start=(w_start + start_prior * base.rate) / (w_all + start_prior),
        p_sixty_if_start=w_sixty / w_start if w_start else base.p_sixty,
        start_minutes=start_minutes,
        p_cameo=w_cameo / w_bench if w_bench else 0.0,
        cameo_minutes=cameo_mins / w_cameo if w_cameo else 0.0,
        sixty_minutes=sixty_mins / w_sixty if w_sixty else start_minutes,
    )


def build_profiles(
    ctx: Context,
    rate_half_life: float,
    minutes_half_life: float,
    prior_nineties: float = PRIOR_NINETIES,
    start_prior: float = START_PRIOR,
    defcon_prior: float = None,
    saves_prior: float = None,
) -> dict:
    """`defcon_prior` and `saves_prior`: pseudo-90s of prior for that rate only (spec D35
    candidates 3 and 6); None uses `prior_nineties` like every other rate."""
    own_prior = {"defcon": defcon_prior, "saves": saves_prior}
    team_xg = match_xg(ctx)
    start_base = start_base_rates(ctx)
    raw = {pid: raw_rates(ctx, p, rate_half_life, team_xg) for pid, p in ctx.players.items()}
    profiles = {}
    for pid, player in ctx.players.items():
        sums, nineties = raw[pid]
        prior = _prior(prior_peers(ctx, player, raw), raw)
        own = _per_ninety(sums, nineties) if nineties > 0 else prior
        if sums["team_xg"] < MIN_TEAM_XG:
            # his minutes are all in matches with no team xG (a result not yet in the data):
            # xG / team xG would be xG / 1e-6, so his shares fall back to the prior
            own = {**own, "goal_share": prior["goal_share"], "assist_share": prior["assist_share"]}
        weight = lambda key: prior_nineties if own_prior.get(key) is None else own_prior[key]
        rates = {
            key: (own[key] * nineties + prior[key] * weight(key)) / (nineties + weight(key))
            for key in RATE_KEYS
        }
        minutes = minutes_model(
            ctx, player, minutes_half_life, start_prior, start_base.get(player.position)
        )
        profiles[pid] = Profile(player, rates, minutes, nineties)
    return profiles


def prior_peers(ctx: Context, player: Player, raw: dict) -> list:
    """Players whose rates make up this player's prior: same position, within PRICE_BAND of his price,
    some minutes, never himself. If that band is empty the whole position stands in (spec A8 D68, S2-4)."""
    same_position = [
        q
        for q in ctx.players.values()
        if q.id != player.id
        and q.position == player.position
        and raw[q.id][1] > 1
        and raw[q.id][0]["team_xg"] >= MIN_TEAM_XG
    ]
    in_band = [q for q in same_position if abs(q.price - player.price) <= PRICE_BAND]
    return in_band or same_position


def _prior(peers: list, raw: dict) -> dict:
    if not peers:
        return {key: 0.0 for key in RATE_KEYS}
    total = defaultdict(float)
    weight = 0.0
    for q in peers:
        sums, nineties = raw[q.id]
        rates = _per_ninety(sums, nineties)
        for key in RATE_KEYS:
            total[key] += rates[key] * nineties
        weight += nineties
    return {key: total[key] / weight for key in RATE_KEYS}


CROWD_MIN_OWNERS = 1000  # spec D42: below this, net transfers are too few to read


def crowd_flow(balance: float, selected_after: float) -> float:
    """Net transfers this window as a share of owners before it (spec D42), in [-1, 1]."""
    owners = max(selected_after - balance, CROWD_MIN_OWNERS)
    return max(-1.0, min(1.0, balance / owners))


def live_crowd(bootstrap: dict) -> dict:
    """Player id -> crowd flow for the open transfer window (the coming week), from bootstrap.
    Only players with no injury flag or news: for flagged players the selling mostly repeats news
    the flags already carry (Joshua, 2 Dec 2026)."""
    total = bootstrap.get("total_players") or 0
    if not total:  # spec A8 D68 (S2-7): without the manager count owners are unknown, so there is no signal
        return {}
    out = {}
    for e in bootstrap["elements"]:
        if e.get("status") != "a" or e.get("news"):
            continue
        balance = e["transfers_in_event"] - e["transfers_out_event"]
        selected = float(e["selected_by_percent"]) / 100 * total
        out[e["id"]] = crowd_flow(balance, selected)
    return out


def use_sixty_mean(profiles: dict, on: float) -> dict:
    """Spec A8 D67: `on` 0 puts every profile back on the old rule (a 60+ start lasts his all-starts mean),
    so `fpl compare --set sixty_mean=0` can test the change. Returns new profiles; the input is unchanged."""
    from dataclasses import replace

    if on:
        return profiles
    return {pid: replace(p, minutes=replace(p.minutes, sixty_minutes=None)) for pid, p in profiles.items()}


def with_crowd(profiles: dict, flow: dict, weight: float) -> dict:
    """Profiles with start chances shifted on the logit scale by weight x flow (spec D42)."""
    import math
    from dataclasses import replace

    out = dict(profiles)
    for pid, f in flow.items():
        prof = profiles.get(pid)
        if prof is None or not f:
            continue
        p = min(max(prof.minutes.p_start, 1e-4), 1 - 1e-4)
        shifted = 1 / (1 + math.exp(-(math.log(p / (1 - p)) + weight * f)))
        out[pid] = replace(prof, minutes=replace(prof.minutes, p_start=shifted))
    return out
