"""Tests: field (split from test_core.py, spec D59)."""
import numpy as np


def test_field_ownership_is_the_mean_multiplier_and_skips_missing_managers():
    """Spec D22: bench 0, starter 1, captain 2, triple captain 3; managers without picks skipped."""
    from fpl.field import as_picked, effective_ownership

    pick = lambda e, m, c=False: {"element": e, "multiplier": m, "is_captain": c, "is_vice_captain": False}
    a = {"picks": [pick(1, 2, True), pick(2, 1), pick(3, 0)], "active_chip": None}
    b = {"picks": [pick(1, 3, True), pick(3, 1)], "active_chip": "3xc"}
    eo = effective_ownership([a, b, None])
    assert eo == {1: 2.5, 2: 0.5, 3: 0.5}
    assert as_picked({1: 2, 2: 1}, {1: 5.0, 2: 1.0, 3: 9.0}) == 11.0


def test_field_coverage_rows_measure_manager_minus_field():
    """Spec D23: predicted mean and 10-90% range of (manager - field) on the same simulations."""
    from fpl.field import coverage_rows

    rng = np.random.default_rng(1)
    samples = {1: rng.normal(5, 2, 20_000), 2: rng.normal(3, 1, 20_000)}
    rows = coverage_rows([{1: 2}], {1: 1.0, 2: 1.0}, samples, {1: 6.0, 2: 2.0})
    actual, mean_, lo, hi = rows[0]
    assert actual == 12.0 - 8.0
    assert abs(mean_ - (10 - 8)) < 0.1 and lo < mean_ < hi


def test_field_pages_sit_in_the_band_and_are_redrawn_each_week():
    from fpl.field import BAND, PAGE_SIZE, PAGES, sample_pages

    pages = sample_pages(2_500_000, 13)
    assert len(pages) == PAGES == len(set(pages))
    assert all(2_500_000 * BAND[0] / PAGE_SIZE - 1 <= p <= 2_500_000 * BAND[1] / PAGE_SIZE for p in pages)
    assert sample_pages(2_500_000, 13) == pages and sample_pages(2_500_000, 14) != pages


def test_field_multipliers_undo_auto_subs_and_the_vice_captain_switch():
    """The API reports picks after auto-subs; the field must use them as the manager made them."""
    from fpl.field import multipliers

    pick = lambda e, m, c=False, v=False: {"element": e, "multiplier": m, "is_captain": c, "is_vice_captain": v}
    # 165 (captain) didn't play: 236 came on, the vice 411 took the armband.
    after = {
        "picks": [pick(411, 2, v=True), pick(236, 1), pick(165, 0, c=True), pick(7, 1), pick(9, 0)],
        "automatic_subs": [{"element_in": 236, "element_out": 165}],
    }
    assert multipliers(after) == {411: 1, 165: 2, 7: 1}
    tc = {"picks": [pick(1, 3, c=True), pick(2, 1, v=True), pick(3, 0)], "automatic_subs": [], "active_chip": "3xc"}
    assert multipliers(tc) == {1: 3, 2: 1}
    # Captain and vice both blank: the API shows no armband; as picked the captain had it.
    blank = {"picks": [pick(1, 0, c=True), pick(2, 0, v=True), pick(3, 1)], "automatic_subs": [], "active_chip": None}
    assert multipliers(blank) == {1: 2, 3: 1}
    bb = {"picks": [pick(1, 2, c=True), pick(2, 1), pick(3, 0)], "automatic_subs": [], "active_chip": "bboost"}
    assert multipliers(bb) == {1: 2, 2: 1, 3: 1}


def test_field_sampler_near_the_top_draws_every_page_in_a_narrow_band():
    """A8 D73 (S3-9): a rank under about 3,500 has fewer pages in its band than PAGES; draw them all."""
    from fpl.field import sample_pages

    pages = sample_pages(1_000, 16)
    assert pages == sorted(set(pages)) and 0 < len(pages) < 20


def test_field_chip_counts_name_the_chips_managers_played():
    """A8 D73 (S3-5): the count of Free Hit, Bench Boost and Triple Captain squads, missing managers skipped."""
    from fpl.field import chip_counts

    picks = [{"active_chip": c} for c in ("freehit", "freehit", "bboost", "3xc", "wildcard", None)]
    assert chip_counts(picks + [None]) == {"freehit": 2, "bboost": 1, "3xc": 1}


def _fake_picks(chip=None):
    return {"picks": [], "active_chip": chip}


def test_field_fetch_warns_above_five_percent_missing_and_reports_chips(monkeypatch):
    """A8 D73 (S3-4, S3-5): count managers with no picks, warn above 5%, show the chip count."""
    from fpl import field

    monkeypatch.setattr(field, "sample_managers", lambda *a, **k: list(range(100)))
    monkeypatch.setattr(
        field, "manager_picks",
        lambda m, gw, day="": None if m < 6 else _fake_picks("freehit" if m < 10 else None),
    )
    raw = {"entry_history": {"current": [{"event": 15, "overall_rank": 3_000_000}]}}
    lines = []
    field.fetch_field(raw, [15], log=lines.append)
    text = "\n".join(lines)
    assert "WARNING" in text and "6 of 100" in text
    assert "Free Hit 4" in text


def test_field_fetch_is_quiet_at_five_percent_missing(monkeypatch):
    from fpl import field

    monkeypatch.setattr(field, "sample_managers", lambda *a, **k: list(range(100)))
    monkeypatch.setattr(field, "manager_picks", lambda m, gw, day="": None if m < 5 else _fake_picks())
    raw = {"entry_history": {"current": [{"event": 15, "overall_rank": 3_000_000}]}}
    lines = []
    field.fetch_field(raw, [15], log=lines.append)
    assert "WARNING" not in "\n".join(lines)
