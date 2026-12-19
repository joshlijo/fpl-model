"""Chance each player is available in each gameweek, from FPL flags (spec D4)."""
import re
from datetime import datetime, timezone

from .data import Player

UNKNOWN_RETURN_WEEKS = 2  # an injury with no date is assumed to last this many gameweeks
RETURN_RAMP = 0.5  # first week back counts this much
DATE_PATTERN = re.compile(r"(?:until|back|return(?:s)?(?: on)?)\s+(\d{1,2}) (\w{3})", re.I)


def deadlines(bootstrap: dict) -> dict:
    return {
        e["id"]: datetime.fromisoformat(e["deadline_time"].replace("Z", "+00:00"))
        for e in bootstrap["events"]
    }


def _return_date(news: str, reference: datetime):
    match = DATE_PATTERN.search(news or "")
    if not match:
        return None
    day, month = match.groups()
    today = reference.replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        when = datetime.strptime(f"{day} {month} {reference.year}", "%d %b %Y").replace(tzinfo=timezone.utc)
        if when >= today:
            return when
        # Spec A8 D70 (S1-1): a date that has passed is stale news and is dropped. Only a November or
        # December reading of a January to June date is a new-year rollover (the 14 genuine 2027 returns
        # in the 19 Dec 2026 data include 30 Jan and 1 Feb).
        if reference.month >= 11 and when.month <= 6:
            return when.replace(year=reference.year + 1)
    except ValueError:
        pass
    return None


def availability(player: Player, gws: list, bootstrap: dict, kickoffs: dict = None) -> dict:
    """gw -> probability the player is available (0..1).

    `kickoffs`: (team, gw) -> first kickoff, so a return date is compared with the match day and not
    the deadline (spec A8 D70, S1-6); without it the deadline is used."""
    if player.status in ("u", "n"):
        return {gw: 0.0 for gw in gws}
    if player.status == "a" and player.chance_next in (None, 100):
        return {gw: 1.0 for gw in gws}
    times = deadlines(bootstrap)
    first = gws[0]
    back = _return_date(player.news, times[first])
    chance = player.chance_next if player.chance_next is not None else 0
    result = {}
    match_day = lambda gw: (kickoffs or {}).get((player.team, gw), times[gw]).date()
    for i, gw in enumerate(gws):
        if back is not None:
            # out until the return date, then a cautious first week
            if match_day(gw) < back.date():
                result[gw] = 0.0
            elif i > 0 and match_day(gws[i - 1]) < back.date() and player.status != "s":
                result[gw] = RETURN_RAMP  # injured players often return off the bench
            elif i == 0 and player.status != "s" and player.chance_next is not None:
                result[gw] = player.chance_next / 100  # S1-6: FPL's own chance for the coming week
            else:
                result[gw] = 1.0
        elif i == 0:
            result[gw] = chance / 100
        elif chance >= 50:
            result[gw] = 1.0
        elif i < UNKNOWN_RETURN_WEEKS:
            result[gw] = 0.0 if chance == 0 else 0.75
        elif i == UNKNOWN_RETURN_WEEKS:
            result[gw] = RETURN_RAMP
        else:
            result[gw] = 1.0
    return result


BAN_YELLOWS = 5  # spec D43: five league yellows before the club's 19th league match: one-match ban
BAN_CUTOFF_MATCH = 19  # sources: Premier League / club and media guides, checked 2 Dec 2026


def yellow_ban_risk(ctx, profiles: dict, gws: list) -> dict:
    """Player id -> {gw: chance of serving a yellow-card ban that week} (spec D43).

    The yellow count is stepped through the club's remaining league matches up to its 19th; the
    fifth yellow in match k means a ban in match k + 1. A match's yellow chance is the player's
    yellow rate per 90 x his expected minutes. Players already banned are left to FPL's flags."""
    import math

    out = {}
    for pid, prof in profiles.items():
        player = ctx.players[pid]
        yellows = sum(h["yellow_cards"] for h in player.history)
        played = sum(f.finished for f in ctx.team_matches_before(player.team, ctx.as_of_gw))  # spec A8 D70 (S1-9)
        left = BAN_CUTOFF_MATCH - played
        if yellows >= BAN_YELLOWS or yellows + left < BAN_YELLOWS or left <= 0:
            continue
        upcoming = sorted(
            (f for f in ctx.fixtures if not f.finished and f.gw is not None and f.gw >= ctx.as_of_gw
             and player.team in (f.home, f.away)),
            key=lambda f: f.gw,
        )
        q = 1 - math.exp(-prof.rates["yellows"] * prof.minutes.expected / 90)
        dist = {yellows: 1.0}  # yellows so far -> chance (not yet on five)
        risk = {}
        for k, fixture in enumerate(upcoming[:left]):
            reach = dist.get(BAN_YELLOWS - 1, 0.0) * q
            new = {}
            for count, chance in dist.items():  # the fifth yellow leaves the distribution
                new[count] = new.get(count, 0.0) + chance * (1 - q)
                if count < BAN_YELLOWS - 1:
                    new[count + 1] = new.get(count + 1, 0.0) + chance * q
            dist = new
            if reach and k + 1 < len(upcoming) and upcoming[k + 1].gw in gws:
                gw = upcoming[k + 1].gw
                risk[gw] = risk.get(gw, 0.0) + reach
        if risk:
            out[pid] = risk
    return out
