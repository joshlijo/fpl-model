"""Spec A8 D71: data and cache safety, no model output change (code review S1-2, S1-4, S1-8, S1-10)."""
import json
import os
import time

import pytest

from fpl import api, archive


# ---- D71: the cache never holds a bad response, and old picks are flagged -------------------------


class _Response:
    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _fake_web(monkeypatch, tmp_path, body):
    monkeypatch.setattr(api, "DATA_DIR", tmp_path)
    monkeypatch.setattr(api, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(api.urllib.request, "urlopen", lambda request, timeout=0: _Response(body))


def test_a_response_that_is_not_json_is_never_cached(tmp_path, monkeypatch):
    _fake_web(monkeypatch, tmp_path, b"<html>The game is being updated</html>")
    with pytest.raises(ValueError):
        api.fetch_json("bootstrap-static/", "2026-12-19")
    assert not list(tmp_path.rglob("*.json")) and not list(tmp_path.rglob("*.tmp"))


def test_a_good_response_is_cached_whole_with_no_temporary_file_left(tmp_path, monkeypatch):
    _fake_web(monkeypatch, tmp_path, b'{"a": 1}')
    assert api.fetch_json("x/", "2026-12-19") == {"a": 1}
    assert [p.name for p in (tmp_path / "2026-12-19").iterdir()] == ["x.json"]


def test_a_corrupt_cached_file_is_fetched_again_not_trusted(tmp_path, monkeypatch):
    _fake_web(monkeypatch, tmp_path, b'{"ok": true}')
    (tmp_path / "2026-12-19").mkdir()
    (tmp_path / "2026-12-19" / "x.json").write_text('{"truncated": ')
    assert api.fetch_json("x/", "2026-12-19") == {"ok": True}
    assert json.loads((tmp_path / "2026-12-19" / "x.json").read_text()) == {"ok": True}


def test_cached_files_older_than_the_limit_are_reported_with_their_age(tmp_path):
    fresh, old = tmp_path / "fresh.json", tmp_path / "old.json"
    for path in (fresh, old):
        path.write_text("{}")
    now = time.time()
    os.utime(old, (now - 5 * 3600, now - 5 * 3600))
    os.utime(fresh, (now - 600, now - 600))
    stale = api.stale_files([fresh, old, tmp_path / "missing.json"], hours=2, now=now)
    assert [(p.name, round(h)) for p, h in stale] == [("old.json", 5)]


def test_fetch_all_says_plainly_when_no_gameweek_is_current(monkeypatch):
    bootstrap = {"elements": [], "events": [{"id": 1, "is_current": False, "is_next": True}]}
    monkeypatch.setattr(api, "fetch_json", lambda *a, **k: bootstrap if a[0] == "bootstrap-static/" else [])
    with pytest.raises(SystemExit, match="no current gameweek"):
        api.fetch_all(1)


def test_next_gw_says_plainly_when_the_season_is_over():
    from fpl.data import next_gw

    with pytest.raises(SystemExit, match="no upcoming gameweek"):
        next_gw({"events": [{"id": 38, "is_current": True, "is_next": False}]})
    assert next_gw({"events": [{"id": 3, "is_next": True}]}) == 3


# ---- D71: archive downloads are whole or absent ---------------------------------------------------


def test_an_empty_archive_file_counts_as_missing_and_is_downloaded_again(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "ARCHIVE_DIR", tmp_path)
    folder = tmp_path / "2023-24"
    folder.mkdir()
    for name in ("teams.csv", "fixtures.csv", "merged_gws.csv"):
        (folder / name).write_bytes(b"a,b\n1,2\n")
    (folder / "merged_gws.csv").write_bytes(b"")  # left by an interrupted download
    assert archive.download_season("2023-24", lambda url: b"x,y\n3,4\n") == "saved"
    assert (folder / "merged_gws.csv").read_bytes() == b"x,y\n3,4\n"
    assert not list(folder.glob("*.tmp"))
