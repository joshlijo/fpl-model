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
    for year in (reference.year, reference.year + 1):
        try:
            when = datetime.strptime(f"{day} {month} {year}", "%d %b %Y").replace(tzinfo=timezone.utc)
        except ValueError:
            return None
        if when >= reference.replace(hour=0, minute=0, second=0, microsecond=0):
            return when
    return None


def availability(player: Player, gws: list, bootstrap: dict) -> dict:
    """gw -> probability the player is available (0..1)."""
    if player.status in ("u", "n"):
        return {gw: 0.0 for gw in gws}
    if player.status == "a" and player.chance_next in (None, 100):
        return {gw: 1.0 for gw in gws}
    times = deadlines(bootstrap)
    first = gws[0]
    back = _return_date(player.news, times[first])
    chance = player.chance_next if player.chance_next is not None else 0
    result = {}
    for i, gw in enumerate(gws):
        if back is not None:
            # out until the return date, then a cautious first week
            if times[gw] < back:
                result[gw] = 0.0
            elif gw > first and times[gw - 1] < back and player.status != "s":
                result[gw] = RETURN_RAMP  # injured players often return off the bench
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
