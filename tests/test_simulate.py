"""Tests: simulate (split from test_core.py, spec D59)."""
import numpy as np
from fpl.data import Player
from fpl.scoring import Scoring
from fpl.simulate import _allocate, add_bonus
from helpers import BOOTSTRAP, _toy_season, make_player


def test_allocate_hands_out_every_event():
    rng = np.random.default_rng(0)
    weights = np.array([[0.5] * 1000, [0.3] * 1000, [0.2] * 1000])
    events = rng.poisson(2.0, 1000)
    counts = _allocate(weights, events, rng)
    assert counts.shape == (2, 1000)
    assert (counts.sum(axis=0) <= events).all()
    share = counts[0].sum() / events.sum()
    assert 0.45 < share < 0.55


def test_bonus_goes_to_top_three_bps():
    points = [np.zeros((4, 1))]
    bps = [np.array([[30.0], [10.0], [20.0], [-np.inf]])]
    result = add_bonus(points, bps)
    assert result[:, 0].tolist() == [3.0, 1.0, 2.0, 0.0]


def test_predicted_sources_add_up_to_the_projection():
    from fpl.data import build_context
    from fpl.projection import Settings, project

    ctx = build_context(_toy_season(), as_of_gw=5)
    proj = project(ctx, [5], Settings(sims=2000), use_flags=False)
    assert proj.sources
    for key, parts in proj.sources.items():
        assert abs(sum(parts.values()) - proj.summaries[key].mean) < 1e-9
        assert parts["bonus"] >= 0


def test_assist_position_factor_uses_only_data_before_the_cutoff():
    """Spec D31 candidate C1: FPL assists per xA by position, relative to all positions."""
    import copy

    from fpl.data import build_context
    from fpl.simulate import assist_position_factor

    raw = copy.deepcopy(_toy_season())
    for pid, rows in raw["histories"].items():
        for row in rows:
            row["assists"] = 1 if (pid - 1) % 4 == 3 and row["round"] < 5 else 0  # only forwards
            if row["round"] >= 5:
                row["assists"] = 5  # later rows must not count
    factor = assist_position_factor(build_context(raw, as_of_gw=5))
    assert factor[4] > factor[3] and factor[4] > factor[2]


def test_assist_factor_moves_assists_towards_forwards():
    """Spec D31: with the position factor, forwards get a bigger share of assists."""
    import copy

    from fpl.data import build_context
    from fpl.projection import Settings, project

    raw = copy.deepcopy(_toy_season())
    for pid, rows in raw["histories"].items():
        for row in rows:
            row["assists"] = 1 if (pid - 1) % 4 == 3 else 0  # forwards out-earn their xA
    ctx = build_context(raw, as_of_gw=5)
    fwd = [pid for pid, p in ctx.players.items() if p.position == 4]
    assists = lambda proj: sum(proj.sources[pid, 5]["assists"] for pid in fwd)
    off = project(ctx, [5], Settings(sims=4000, assist_position_factor=0.0), use_flags=False)
    on = project(ctx, [5], Settings(sims=4000), use_flags=False)
    assert assists(on) > 1.5 * assists(off)


def test_negative_binomial_goals_keep_the_mean_and_widen_the_spread():
    """Spec D35 candidate 1: same mean as Poisson, more zeros, P(0) matches the formula."""
    from fpl.teams import draw_goals, p_zero

    rng = np.random.default_rng(3)
    lam = np.array([1.4])
    poisson = draw_goals(lam, None, rng, 200_000)[0]
    nb = draw_goals(lam, 4.0, rng, 200_000)[0]
    assert abs(poisson.mean() - 1.4) < 0.02 and abs(nb.mean() - 1.4) < 0.02
    assert nb.var() > poisson.var() + 0.3  # NB variance = mean + mean^2 / shape = 1.89
    assert abs((poisson == 0).mean() - p_zero(1.4, None)) < 0.005
    assert abs((nb == 0).mean() - p_zero(1.4, 4.0)) < 0.005
    assert p_zero(1.4, 4.0) > p_zero(1.4, None)


def test_defcon_shape_adds_hits_above_the_mean_and_scale_moves_the_level():
    """Spec D35 candidate 3: an NB defcon count with the same mean gives more threshold hits when
    the threshold is above the mean; the scale multiplies the rate."""
    from fpl.simulate import draw_counts

    rng = np.random.default_rng(5)
    rate = np.full((1, 1), 7.5)
    frac = np.ones((1, 200_000))
    poisson = draw_counts(rate * frac, None, rng)
    nb = draw_counts(rate * frac, 15.0, rng)
    assert abs(poisson.mean() - 7.5) < 0.03 and abs(nb.mean() - 7.5) < 0.03
    assert (nb >= 10).mean() > (poisson >= 10).mean() + 0.01


def test_other_share_gives_players_everything_but_a_fixed_share():
    """Spec D35 candidate 4: with other_share set, a missing starter's share goes to the players
    on the pitch, and 'someone else' gets the fixed share."""
    from fpl.simulate import goal_weights

    w = np.array([[0.5, 0.0], [0.3, 0.3]])  # player 1 missing in sim 2
    out = goal_weights(w, 0.04)
    assert np.allclose(out.sum(axis=0), 1.0)
    assert np.allclose(out[-1], 0.04)
    assert np.isclose(out[1, 1], 0.96)
    old = goal_weights(w, None)  # today's rule: other = max(0.05, 1 - sum)
    assert np.isclose(old[-1, 1], 0.7)


def test_measured_own_goal_share_uses_only_games_before_the_cutoff():
    """Spec D35 candidate 4: the walk-forward own-goal share ignores later games."""
    import copy

    from fpl.data import build_context
    from fpl.simulate import own_goal_share

    raw = _toy_season()
    share = own_goal_share(build_context(raw, as_of_gw=5))
    later = copy.deepcopy(raw)
    for rows in later["histories"].values():
        for h in rows:
            if h["round"] >= 5:
                h["own_goals"] = 3
    assert own_goal_share(build_context(later, as_of_gw=5)) == share
    assert 0.0 <= share <= 1.0


def test_defcon_rises_under_pressure_and_with_less_of_the_ball():
    """Spec D44: a defender's defcon hits rise with the opponent's expected goals (pressure > 0)
    and fall with his own team's (own < 0); both 0 leaves today's model."""
    from fpl.data import Player
    from fpl.players import Minutes, Profile
    from fpl.scoring import Scoring
    from fpl.simulate import League, simulate_side

    player = make_player(1, 2, team=1)
    rates = dict(goal_share=0.0, assist_share=0.0, defcon=9.0, saves=0.0, bps_base=0.0, yellows=0.0)
    prof = Profile(player, rates, Minutes(1.0, 1.0, 90.0, 0.0, 0.0), 10.0)
    scoring = Scoring.from_bootstrap(BOOTSTRAP)
    zeros = np.zeros(20_000, dtype=int)

    def hits(lam_against, lam_for, pressure, own):
        league = League(1.4, 0.7, None, None, 1.0, None, pressure, own)
        rng = np.random.default_rng(3)
        _, _, means = simulate_side(([prof], [1.0]), zeros, zeros, lam_against, league, scoring, rng,
                                    20_000, lam_for=lam_for)
        return means["defcon"][0]

    assert hits(2.0, 1.4, 0.0, 0.0) == hits(1.4, 1.4, 0.0, 0.0)
    assert hits(2.0, 1.4, 0.2, 0.0) > hits(1.4, 1.4, 0.2, 0.0) + 0.05
    assert hits(1.4, 0.8, 0.0, -0.17) > hits(1.4, 2.0, 0.0, -0.17) + 0.05


def test_assist_rate_is_per_team_goal_so_own_goals_earn_no_assist():
    """Spec A8 S2-8: the sim draws assists per team goal, own goals included, so the rate must
    be assists over player goals plus own goals (here 8 / 12, not 8 / 10)."""
    import copy

    from fpl.data import build_context
    from fpl.simulate import league_assist_rate

    raw = copy.deepcopy(_toy_season())
    for rows in raw["histories"].values():
        for row in rows:
            row.update(goals_scored=0, assists=0, own_goals=0)
    first = raw["histories"][1][0]
    first.update(goals_scored=10, assists=8, own_goals=2)
    assert abs(league_assist_rate(build_context(raw, as_of_gw=5)) - 8 / 12) < 1e-9
