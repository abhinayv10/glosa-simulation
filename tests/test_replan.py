"""Re-plan-aware planner (ADR-0018, review fix F8)."""
import itertools
import math
import random

import numpy as np
import pytest

from greenwave.advisory import AdvisoryController
from greenwave.optimizer.band import (KMH, BandConfig, SignalAhead, _green_at, _release_time, _speed_grid,
                                      compute_plan, evaluate_profile, evaluate_speed)
from greenwave.optimizer.cost import CostWeights
from greenwave.optimizer.replan import (arrival_time_vec, green_vec, release_vec, replan_evaluations,
                                        speed_at_vec)
from greenwave.signals.base import GreenWindow
from greenwave.signals.fixed_time import MAIN_THROUGH, FixedTimeForecaster, FixedTimePlan
from greenwave.traffic.queue import QueueModel
from greenwave.vehicle import VehicleParams, arrival_time, speed_at

VEH, W = VehicleParams(), CostWeights()


def _fixed(offsets, xs, green=40, cycle=90):
    fc = FixedTimeForecaster({(f"S{i}", MAIN_THROUGH): FixedTimePlan(cycle, o, green) for i, o in enumerate(offsets)})
    return fc, [SignalAhead(f"S{i}", x) for i, x in enumerate(xs)]


# The constant-speed planner gives up the green at S0 here: a speed that makes S0 also has to make S1 and S2.
# Re-planned per segment, all three are green (30.5, 32 then 50 km/h).
CASE = dict(offsets=(45, 0, 0), xs=(400, 800, 1200))


def test_vector_kinematics_match_scalar():
    rng = random.Random(0)
    for _ in range(2000):
        d, v0, v = rng.uniform(1, 600), rng.choice([0.0, rng.uniform(0, 15)]), rng.uniform(5, 15)
        assert math.isclose(arrival_time(d, v0, v, VEH), float(arrival_time_vec(d, v0, v, VEH)), abs_tol=1e-9)
        assert math.isclose(speed_at(d, v0, v, VEH), float(speed_at_vec(d, v0, v, VEH)), abs_tol=1e-9)


class _Uncertain:
    """Two actuated-like windows per cycle with spread start samples."""
    def green_windows(self, sid, mov, t_from, t_to):
        out = []
        for k in range(int(t_from // 90) - 1, int(t_to // 90) + 2):
            end = 90 * k + 70
            if end > t_from and 90 * k + 20 <= t_to + 20:
                out.append(GreenWindow.from_start_samples([90 * k + s for s in (20, 24, 27, 33, 40)], end))
        return out


def test_green_and_release_match_scalar():
    fc, sig = _Uncertain(), SignalAhead("S0", 300)
    q = QueueModel({"S0": 4.0})
    for p in (0.5, 0.85):
        cfg = BandConfig.for_limit(50 * KMH, p_required=p)
        ts = np.linspace(0, 400, 1601)
        wins = fc.green_windows("S0", MAIN_THROUGH, ts.min() - 1, ts.max() + 600)
        g = green_vec(wins, sig, ts, cfg, q)
        assert list(g) == [_green_at(fc, sig, t, cfg, q) is not None for t in ts]
        rel = release_vec(wins, sig, ts, cfg, q)
        assert np.allclose(rel, [_release_time(fc, sig, t, cfg, q) for t in ts])


def test_profile_with_one_speed_equals_constant_evaluation():
    fc, sigs = _fixed(**CASE)
    cfg = BandConfig.for_limit(50 * KMH)
    for v in (30 * KMH, 42 * KMH, 50 * KMH):
        a = evaluate_speed(v, 3.0, 12.0, tuple(sigs), fc, cfg, VEH, W)
        b = evaluate_profile((v,) * 3, 3.0, 12.0, tuple(sigs), fc, cfg, VEH, W)
        assert (a.outcomes, a.cost, a.stops, a.wait) == (b.outcomes, b.cost, b.stops, b.wait)


def test_unknown_planner_rejected():
    with pytest.raises(ValueError):
        BandConfig.for_limit(50 * KMH, planner="greedy")


def test_never_worse_than_constant_and_close_to_brute_force():
    """Per first-segment speed: never above the constant-speed evaluation (by construction). The best plan is
    within half a cost unit of the brute-force optimum over every per-segment speed combination."""
    rng = random.Random(3)
    cfg = BandConfig.for_limit(50 * KMH, grid_step=2 * KMH, planner="replan")     # 11 speeds: brute force is cheap
    U = _speed_grid(cfg)
    for _ in range(8):
        xs = np.cumsum([rng.uniform(250, 600) for _ in range(3)])
        fc = FixedTimeForecaster({(f"S{i}", MAIN_THROUGH): FixedTimePlan(90, rng.uniform(0, 90), rng.uniform(30, 55))
                                  for i in range(3)})
        sigs = tuple(SignalAhead(f"S{i}", float(x)) for i, x in enumerate(xs))
        t0, v0 = rng.uniform(0, 90), rng.uniform(0, 50 * KMH)
        ev = replan_evaluations(t0, v0, sigs, fc, cfg, VEH, W)
        assert [e.speed for e in ev] == U
        for e in ev:
            assert e.cost <= evaluate_speed(e.speed, t0, v0, sigs, fc, cfg, VEH, W).cost + 1e-9
        brute = min(evaluate_profile(p, t0, v0, sigs, fc, cfg, VEH, W).cost for p in itertools.product(U, repeat=3))
        assert min(e.cost for e in ev) <= brute + 0.5


def test_replan_keeps_the_next_green_the_constant_planner_gives_up():
    fc, sigs = _fixed(**CASE)
    const = compute_plan(0.0, 50 * KMH, sigs, fc, BandConfig.for_limit(50 * KMH, horizon=3, planner="constant"),
                         VEH, W)
    rep = compute_plan(0.0, 50 * KMH, sigs, fc, BandConfig.for_limit(50 * KMH, horizon=3, planner="replan"), VEH, W)
    assert const.best.pattern == (False, False, True)
    assert rep.best.pattern == (True, True, True)
    assert rep.best.score < const.best.score
    s = rep.best.centre.speeds
    assert len(s) == 3 and s[0] == rep.best.target and len(set(s)) > 1    # a speed per segment


def test_alignment_check_follows_the_planned_profile():
    """Holding the first-segment speed to S2 would meet red there; the planned profile does not. The controller
    must judge alignment on the profile, or it would re-plan for nothing on the next tick."""
    fc, sigs = _fixed(**CASE)
    cfg = BandConfig.for_limit(50 * KMH, horizon=3, planner="replan")
    ctrl = AdvisoryController([(s.signal_id, s.distance) for s in sigs], fc, cfg, VEH, W)
    target = ctrl.tick(0.0, 0.0, 50 * KMH)
    assert ctrl.profile and ctrl.expected == {"S0": True, "S1": True, "S2": True}
    held = evaluate_speed(target, 0.0, 50 * KMH, tuple(sigs), fc, cfg, VEH, W)
    assert not held.outcomes[2].green
    assert ctrl._replan_reason(0.0, 0.0, 50 * KMH, ctrl.signals_ahead(0.0)) is None


def test_energy_aware_replan_never_worse_than_constant():
    """With a powertrain and an energy weight (M3), the DP's energy term mirrors band._rollout: the result is
    still never above the constant-speed evaluation, and energy is counted."""
    from greenwave.energy import ICE
    from greenwave.optimizer.cost import weights_for
    w = weights_for("balanced", "ice")
    fc, sigs = _fixed(**CASE)
    cfg = BandConfig.for_limit(50 * KMH, horizon=3, planner="replan")
    ev = replan_evaluations(0.0, 50 * KMH, tuple(sigs), fc, cfg, VEH, w, pt=ICE)
    for e in ev:
        assert e.energy > 0
        assert e.cost <= evaluate_speed(e.speed, 0.0, 50 * KMH, tuple(sigs), fc, cfg, VEH, w, pt=ICE).cost + 1e-9
    assert min(e.cost for e in ev) < min(evaluate_speed(e.speed, 0.0, 50 * KMH, tuple(sigs), fc, cfg, VEH, w,
                                                        pt=ICE).cost for e in ev)


def test_replan_target_is_the_smoothest_of_the_near_cheapest():
    """All-green band, re-plan planner: among speeds within the DP's time resolution (0.25 s) of the cheapest,
    advise the one closest to its planned next-segment speed (ADR-0018), not simply the fastest."""
    from greenwave.optimizer.band import SpeedEvaluation, _smoothest

    def ev(v, cost, nxt):
        return SpeedEvaluation(v, (), 0.0, 0, 0.0, cost, 0.0, (v, nxt))

    inside = [ev(9.0, 100.10, 9.0),     # near-cheapest and smooth: advised
              ev(10.0, 100.05, 8.0),
              ev(11.0, 100.00, 8.0),    # cheapest, but rushes then slows by 3 m/s: the band is scored here
              ev(12.0, 100.30, 12.0)]   # smooth, but 0.3 above the cheapest: not a tie
    target, scored = _smoothest(inside, W)
    assert target.speed == 9.0 and scored.speed == 11.0


def test_replan_target_on_a_corridor_is_near_cheapest():
    fc, sigs = _fixed(**CASE)
    plan = compute_plan(0.0, 50 * KMH, sigs, fc, BandConfig.for_limit(50 * KMH, horizon=3, planner="replan"), VEH, W)
    b = plan.best
    assert all(b.pattern) and b.centre.cost <= b.ranked.cost + 0.25 + 1e-9
