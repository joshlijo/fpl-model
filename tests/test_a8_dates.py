"""Spec A8 D70: availability dates (code review S1-1, S1-6, S1-9). Joshua chose the rules on 19 Dec 2026."""
from datetime import datetime, timezone
from types import SimpleNamespace

from helpers import BOOTSTRAP, make_player

from fpl.availability import _return_date, availability, yellow_ban_risk

UTC = timezone.utc


def _at(month, day, hour=12, year=2026):
    return datetime(year, month, day, hour, tzinfo=UTC)


# ---- S1-1: a date that has passed is dropped; only a Nov/Dec reading rolls to Jan-Jun -------------------


def test_genuine_new_year_returns_roll_to_next_year():
    ref = _at(12, 19, 18)
    assert _return_date("Hamstring injury - Expected back 16 Jan", ref).year == 2027
    assert _return_date("Muscular injury - Expected back 1 Feb", ref).date() == datetime(2027, 2, 1).date()
    assert _return_date("Knee injury - Expected back 19 Dec", ref).year == 2026  # the same day still counts


def test_a_past_date_is_dropped_not_rolled_a_year():
    ref = _at(12, 19, 18)
    assert _return_date("Ankle injury - Expected back 5 Dec", ref) is None
    assert _return_date("Ankle injury - Expected back 15 Nov", ref) is None
    assert _return_date("Ankle injury - Expected back 5 Jan", _at(10, 3)) is None  # an October reading: not a rollover
    assert _return_date("Ankle injury - Expected back 5 Dec", _at(10, 3)).year == 2026  # still ahead


def test_a_stale_date_leaves_the_player_on_the_no_date_rules():
    stale = make_player(1, 3, 1, status="i", chance_next=0, news="Ankle injury - Expected back 5 Dec")
    result = availability(stale, [12, 13, 14, 15], BOOTSTRAP)  # deadlines 12-15 Dec 2026
    assert result == {12: 0.0, 13: 0.0, 14: 0.5, 15: 1.0}  # was 0.0 all four, a year out


# ---- S1-6: compare with the team's match day, and use chance_next in week one -----------------------------


def test_return_date_is_compared_with_the_match_day_not_the_deadline():
    back = make_player(1, 3, 1, status="i", chance_next=50, news="Hamstring injury - Expected back 14 Dec")
    gws = [13, 14]  # deadlines 13 and 14 Dec, 18:30
    assert availability(back, gws, BOOTSTRAP)[13] == 0.0  # no fixture times: the deadline, as before
    kickoffs = {(1, 13): _at(12, 14), (1, 14): _at(12, 21)}
    result = availability(back, gws, BOOTSTRAP, kickoffs)
    assert result[13] == 0.5  # back by his match on the 14th: chance_next, not 100% and not out
    assert result[14] == 1.0


def test_a_player_back_after_a_later_match_is_out_then_eased_in():
    back = make_player(1, 3, 1, status="i", chance_next=0, news="Knee injury - Expected back 27 Dec")
    kickoffs = {(1, 16): _at(12, 20), (1, 17): _at(12, 27), (1, 18): _at(12, 30)}
    boot = {"events": [{"id": gw, "deadline_time": f"2026-12-{day}T18:30:00Z"} for gw, day in ((16, 19), (17, 26), (18, 29))]}
    result = availability(back, [16, 17, 18], boot, kickoffs)
    assert result == {16: 0.0, 17: 0.5, 18: 1.0}  # GW17 was 0.0: its 26 Dec deadline came before 27 Dec


def test_a_suspension_that_has_ended_is_not_held_back_by_chance_next():
    banned = make_player(1, 2, 1, status="s", chance_next=0, news="Suspended until 14 Dec")
    kickoffs = {(1, 13): _at(12, 14)}
    assert availability(banned, [13, 14], BOOTSTRAP, kickoffs)[13] == 1.0


# ---- S1-9: ban risk counts finished matches only ------------------------------------------------------------


def test_yellow_ban_risk_does_not_count_a_postponed_match_as_played():
    from fpl.data import Fixture
    from fpl.players import Minutes, Profile

    fixtures = [Fixture(i, gw, 1, 2, gw < 13 and gw != 12, 0, 0) for i, gw in enumerate(range(1, 25))]
    ctx = SimpleNamespace(as_of_gw=13, fixtures=fixtures, players={},
                          team_matches_before=lambda t, gw: [f for f in fixtures if f.gw < gw])
    ctx.players[1] = SimpleNamespace(team=1, history=[{"yellow_cards": 4}])
    profile = Profile(ctx.players[1], {"yellows": 0.4}, Minutes(1.0, 1.0, 90.0, 0.0, 0.0), 10.0)
    risk = yellow_ban_risk(ctx, {1: profile}, list(range(13, 25)))
    assert max(risk[1]) == 21  # 11 finished, so 8 left to the 19th; counting the postponed match as played stops at 20
