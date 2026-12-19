"""Spec A8 D66: the attack ridge (code review S2-1)."""


def test_attack_ridge_default_is_16():
    """Spec A8 D66 (19 Dec 2026): 16 passed D34, the team xG slope, the group gap and the GW13-15 holdout."""
    from fpl import teams
    from fpl.projection import Settings

    assert teams.ATTACK_RIDGE == 16.0 and Settings().attack_ridge == 16.0
