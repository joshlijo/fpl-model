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
