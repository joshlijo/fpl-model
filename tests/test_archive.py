"""Spec A7 part 3 (D61-D64): the past-season archive, read-only and converted to the API's shape."""
import pytest

from fpl import archive


def _fake(tmp_path, monkeypatch, fail_on=()):
    monkeypatch.setattr(archive, "ARCHIVE_DIR", tmp_path)
    calls = []

    def fetch(url):
        calls.append(url)
        if any(url.endswith(name) for name in fail_on):
            raise OSError("404")
        return b"a,b\n1,2\n"

    return fetch, calls


def test_download_saves_the_three_files_once_and_never_again(tmp_path, monkeypatch):
    fetch, calls = _fake(tmp_path, monkeypatch)
    assert archive.download_season("2023-24", fetch) == "saved"
    for name in ("teams.csv", "fixtures.csv", "merged_gws.csv"):
        assert (tmp_path / "2023-24" / name).read_bytes() == b"a,b\n1,2\n"
    n = len(calls)
    assert archive.download_season("2023-24", fetch) == "already saved" and len(calls) == n


def test_download_falls_back_to_the_other_merged_file_name(tmp_path, monkeypatch):
    fetch, calls = _fake(tmp_path, monkeypatch, fail_on=("merged_gw.csv",))
    assert archive.download_season("2022-23", fetch) == "saved"
    assert any(url.endswith("gws/merged_gws.csv") for url in calls)


def test_download_refuses_a_season_outside_the_decision(tmp_path, monkeypatch):
    fetch, _ = _fake(tmp_path, monkeypatch)
    with pytest.raises(SystemExit):
        archive.download_season("2016-17", fetch)


WEEKLY_COLUMNS = (
    "name,position,team,xP,assists,bonus,bps,clean_sheets,creativity,element,expected_assists,"
    "expected_goal_involvements,expected_goals,expected_goals_conceded,fixture,goals_conceded,goals_scored,"
    "ict_index,influence,kickoff_time,minutes,opponent_team,own_goals,penalties_missed,penalties_saved,"
    "red_cards,round,saves,selected,starts,team_a_score,team_h_score,threat,total_points,transfers_balance,"
    "transfers_in,transfers_out,value,was_home,yellow_cards,GW"
).split(",")


def _row(**kw):
    base = dict.fromkeys(WEEKLY_COLUMNS, "0")
    base.update(name="Ann", position="MID", team="Alpha", element="1", fixture="1", round="1", GW="1",
                kickoff_time="2023-08-12T14:00:00Z", was_home="True", value="50", total_points="2",
                minutes="90", starts="1", selected="1000", xP="99")
    base.update({k: str(v) for k, v in kw.items()})
    return base


def _write_season(tmp_path, monkeypatch, rows):
    import csv

    monkeypatch.setattr(archive, "ARCHIVE_DIR", tmp_path)
    folder = tmp_path / "2023-24"
    folder.mkdir()
    (folder / "teams.csv").write_text("id,name,short_name\n1,Alpha,ALP\n2,Beta,BET\n")
    (folder / "fixtures.csv").write_text(
        "id,event,finished,finished_provisional,kickoff_time,team_a,team_a_score,team_h,team_h_score\n"
        "1,1,True,True,2023-08-12T14:00:00Z,2,0,1,1\n"
        "2,2,True,True,2023-08-19T14:00:00Z,1,0,2,0\n"
        "3,2,True,True,2023-08-20T14:00:00Z,2,1,1,2\n"
        "4,4,False,False,2023-09-02T14:00:00Z,2,,1,\n"
    )
    with open(folder / "merged_gws.csv", "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=WEEKLY_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


GAME_CONFIG = {"scoring": {"short_play": 1, "long_play": 2}}


def _toy_archive(tmp_path, monkeypatch):
    rows = [
        _row(),  # Ann, GW1, Alpha at home
        _row(round=2, GW=2, fixture=2, was_home="False", value=51, goals_scored="", expected_goals="None"),
        _row(round=2, GW=2, fixture=3, was_home="True", value=51, minutes=45, starts=0),  # double week
        # Bob: a GKP who moves Alpha -> Beta in GW2 and misses GW3 entirely (blank week)
        _row(name="Bob", position="GK", element="2", team="Alpha", value=45),  # the archive writes GK
        _row(name="Bob", position="GK", element="2", team="Beta", round=2, GW=2, fixture=2, value=46),
    ]
    _write_season(tmp_path, monkeypatch, rows)
    return archive.load_season("2023-24", GAME_CONFIG)


def test_positions_and_teams_map_to_the_apis_codes(tmp_path, monkeypatch):
    raw = _toy_archive(tmp_path, monkeypatch)
    by_id = {e["id"]: e for e in raw["bootstrap"]["elements"]}
    assert by_id[1]["element_type"] == 3 and by_id[2]["element_type"] == 1
    assert {t["id"]: t["short_name"] for t in raw["bootstrap"]["teams"]} == {1: "ALP", 2: "BET"}


def test_a_double_week_keeps_both_rows_and_a_blank_week_has_none(tmp_path, monkeypatch):
    raw = _toy_archive(tmp_path, monkeypatch)
    ann = sorted(h["round"] for h in raw["histories"][1])
    assert ann == [1, 2, 2]
    assert [h["round"] for h in raw["histories"][2]] == [1, 2]  # nothing for any later week


def test_the_bootstrap_team_and_price_are_the_last_rows(tmp_path, monkeypatch):
    raw = _toy_archive(tmp_path, monkeypatch)
    bob = next(e for e in raw["bootstrap"]["elements"] if e["id"] == 2)
    assert bob["team"] == 2 and bob["now_cost"] == 46


def test_empty_and_text_numbers_become_zero_and_everything_numeric_is_a_number(tmp_path, monkeypatch):
    raw = _toy_archive(tmp_path, monkeypatch)
    row = next(h for h in raw["histories"][1] if h["round"] == 2 and h["fixture"] == 2)
    assert row["goals_scored"] == 0 and row["expected_goals"] == 0.0
    for h in raw["histories"][1]:
        for key in ("minutes", "starts", "value", "total_points", "expected_goals", "selected", "bps"):
            assert isinstance(h[key], (int, float)), key
        assert isinstance(h["was_home"], bool) and "xP" not in h


def test_events_mark_the_last_played_week_finished_and_the_next_week_with_fixtures_to_come(tmp_path, monkeypatch):
    raw = _toy_archive(tmp_path, monkeypatch)
    events = {e["id"]: e for e in raw["bootstrap"]["events"]}
    assert events[2]["finished"] and not events[2]["is_next"]
    assert events[4]["is_next"] and not events[4]["finished"]  # week 3 has no fixtures: skipped, as GW7 of 2022-23
    assert not events[3]["is_next"]
    fixtures = {f["id"]: f for f in raw["fixtures"]}
    assert fixtures[4]["team_h_score"] is None and fixtures[1]["team_h_score"] == 1


def test_defensive_contribution_scores_nothing_before_2025_26(tmp_path, monkeypatch):
    config = {"scoring": {"defensive_contribution": {"DEF": 2, "MID": 2, "FWD": 2, "GKP": 0}}}
    _write_season(tmp_path, monkeypatch, [_row()])
    old = archive.load_season("2023-24", config)["bootstrap"]["game_config"]["scoring"]["defensive_contribution"]
    assert set(old.values()) == {0}
    (tmp_path / "2025-26").mkdir()
    for name in ("teams.csv", "fixtures.csv", "merged_gws.csv"):
        (tmp_path / "2025-26" / name).write_bytes((tmp_path / "2023-24" / name).read_bytes())
    new = archive.load_season("2025-26", config)["bootstrap"]["game_config"]["scoring"]["defensive_contribution"]
    assert new["DEF"] == 2


def _scoring():
    from fpl.scoring import Scoring
    from helpers import BOOTSTRAP

    return Scoring.from_bootstrap(BOOTSTRAP)


def _reconcile_inputs(tmp_path, monkeypatch, ann_points=2, ann_goals=0, home_score=0):
    rows = [_row(total_points=ann_points, goals_scored=ann_goals)]
    _write_season(tmp_path, monkeypatch, rows)
    raw = archive.load_season("2023-24", {"scoring": {}})
    raw["fixtures"][0]["team_h_score"] = home_score
    return raw


def test_reconcile_counts_nothing_when_points_and_scores_agree(tmp_path, monkeypatch):
    raw = _reconcile_inputs(tmp_path, monkeypatch)  # a MID plays 90: 2 points, no goals, 0-0
    out = archive.reconcile(raw, _scoring())
    assert out["points_mismatch"] == 0 and out["score_mismatch"] == 0 and out["rows"] == 1


def test_reconcile_counts_a_row_whose_points_do_not_add_up(tmp_path, monkeypatch):
    raw = _reconcile_inputs(tmp_path, monkeypatch, ann_points=7)
    assert archive.reconcile(raw, _scoring())["points_mismatch"] == 1


def test_reconcile_counts_a_fixture_whose_scoreline_disagrees_with_the_goals(tmp_path, monkeypatch):
    raw = _reconcile_inputs(tmp_path, monkeypatch, home_score=2)  # a 2-0 with no scorer in the rows
    assert archive.reconcile(raw, _scoring())["score_mismatch"] == 1


def test_parse_seasons_reads_a_list_and_rejects_an_unknown_season():
    assert archive.parse_seasons("2023-24,2024-25") == ["2023-24", "2024-25"]
    assert archive.parse_seasons("") == list(archive.SEASONS)
    with pytest.raises(SystemExit):
        archive.parse_seasons("2023-24,1999-00")


def test_live_game_config_comes_from_the_newest_cached_bootstrap(tmp_path, monkeypatch):
    import json

    from fpl import api

    monkeypatch.setattr(api, "DATA_DIR", tmp_path)
    for day, marker in (("2026-12-01", "old"), ("2026-12-15", "new")):
        (tmp_path / day).mkdir()
        (tmp_path / day / "bootstrap-static.json").write_text(json.dumps({"game_config": {"marker": marker}}))
    (tmp_path / "2026-12-20").mkdir()  # a day with no bootstrap is skipped
    assert archive.live_game_config() == {"marker": "new"}


def test_pooled_changes_use_every_week_of_every_season_with_one_standard_error():
    from fpl.backtest import pool_changes

    season_a = {"seeds": [{"corr_diffs": [0.01, 0.03], "mse_diffs": [0.0, 0.2]}]}
    season_b = {"seeds": [{"corr_diffs": [0.02, 0.04], "mse_diffs": [0.1, 0.1]}]}
    (pooled,) = pool_changes([season_a, season_b])
    mean_corr, se_corr = pooled["corr_change"]
    assert mean_corr == pytest.approx(0.025) and se_corr == pytest.approx(0.0065, abs=1e-4)
    assert pooled["mse_change"][0] == pytest.approx(0.1) and pooled["weeks"] == 4


def test_a_season_run_never_touches_the_live_api_or_the_config(monkeypatch):
    import sys

    from fpl import __main__ as cli

    def boom(*a, **k):
        raise AssertionError("the live API must not be used")

    seen = {}
    monkeypatch.setattr(cli, "fetch_all", boom)
    monkeypatch.setattr(cli, "run_season_backtest", lambda season, args: seen.setdefault("season", season))
    monkeypatch.setattr(sys, "argv", ["fpl", "backtest", "--season", "2023-24"])
    cli.main()
    assert seen == {"season": "2023-24"}


def test_a_season_with_a_cancelled_week_still_ends_after_its_last_real_week(tmp_path, monkeypatch):
    rows = [_row(), _row(round=2, GW=2, fixture=2, was_home="False")]
    _write_season(tmp_path, monkeypatch, rows)
    fixtures = (tmp_path / "2023-24" / "fixtures.csv")
    fixtures.write_text(
        "id,event,finished,finished_provisional,kickoff_time,team_a,team_a_score,team_h,team_h_score\n"
        "1,1,True,True,2023-08-12T14:00:00Z,2,0,1,1\n"
        "2,3,True,True,2023-08-19T14:00:00Z,1,0,2,0\n"  # week 2 was cancelled
    )
    raw = archive.load_season("2023-24", GAME_CONFIG)
    assert next(e["id"] for e in raw["bootstrap"]["events"] if e["is_next"]) == 4
    assert archive.played_weeks(raw) == [1, 3]


def test_reconcile_flags_weeks_where_starts_were_never_recorded(tmp_path, monkeypatch):
    """2022-23 holds starts = 0 for everyone until GW16; the model would read that as nobody starting."""
    rows = [_row(starts=0, round=1, GW=1) for _ in range(1)] + [_row(round=2, GW=2, fixture=2)]
    _write_season(tmp_path, monkeypatch, rows)
    raw = archive.load_season("2023-24", {"scoring": {}})
    assert archive.reconcile(raw, _scoring(), min_players=1)["starts_missing_weeks"] == [1]


def test_a_season_is_unusable_when_points_do_not_add_up_or_starts_are_missing(tmp_path, monkeypatch):
    raw = _reconcile_inputs(tmp_path, monkeypatch)
    assert archive.usable(raw, _scoring()) == (True, "")
    raw["histories"][1][0]["total_points"] = 9
    ok, why = archive.usable(raw, _scoring())
    assert not ok and "points" in why
    raw["histories"][1][0]["total_points"] = 2
    raw["histories"][1][0]["starts"] = 0
    for week in range(1, 21):  # twenty players on 60+ minutes in a week, none recorded as starting
        raw["histories"][100 + week] = [dict(raw["histories"][1][0], starts=0, round=1)]
    raw["bootstrap"]["elements"] += [{"id": 100 + w, "element_type": 3} for w in range(1, 21)]
    ok, why = archive.usable(raw, _scoring())
    assert not ok and "starts" in why and "GW1" in why


def test_a_player_with_no_rows_before_the_cutoff_gets_his_first_price_and_club_not_the_seasons_last(tmp_path, monkeypatch):
    """Spec A8 D77 (review S1-5): the converter used to give such a player the last row's price and
    club, a look-ahead. His start price is the first row's, and so is his club when nothing is known."""
    from fpl.data import build_context

    raw = _toy_archive(tmp_path, monkeypatch)
    ctx = build_context(raw, as_of_gw=1)  # before every row, so nobody has a history
    ann, bob = ctx.players[1], ctx.players[2]
    assert not ann.history and not bob.history
    assert ann.price == pytest.approx(5.0) and bob.price == pytest.approx(4.5)  # first rows, not 5.1 / 4.6
    assert ann.team == 1 and bob.team == 1  # Bob's first club is Alpha; he joins Beta in GW2


def test_a_player_with_history_still_gets_the_price_and_club_of_his_last_row_before_the_cutoff(tmp_path, monkeypatch):
    from fpl.data import build_context

    raw = _toy_archive(tmp_path, monkeypatch)
    ctx = build_context(raw, as_of_gw=2)
    assert ctx.players[2].price == pytest.approx(4.5) and ctx.players[2].team == 1  # last row before GW2 is GW1
    assert ctx.players[1].price == pytest.approx(5.0)
