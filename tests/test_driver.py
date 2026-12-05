"""Driver model and the fair realistic-driver baseline (review fix F3)."""
import math

import pandas as pd

from greenwave.evaluation import SWEEPS, matrix, paired_effects
from greenwave.optimizer.band import KMH
from greenwave.sim.ego import PERFECT, REALISTIC, DriverModel

V = 50 * KMH


def test_applied_speed():
    assert math.isclose(PERFECT.applied_speed(V, 30 * KMH, 0.0), 30 * KMH)          # perfect: the advice
    half = DriverModel(compliance=0.5)
    assert math.isclose(half.applied_speed(V, 30 * KMH, 0.0), 40 * KMH)             # half the slow-down
    assert math.isclose(PERFECT.applied_speed(V, 30 * KMH, -KMH), 29 * KMH)          # personal bias added
    assert PERFECT.applied_speed(V, V, +2 * KMH) == V                               # never above the limit
    assert PERFECT.applied_speed(V, 1.0, -5.0) == 3.0                              # never below 3 m/s


def test_unadvised_realistic_driver_is_the_advised_driver_told_to_drive_at_the_limit():
    b = REALISTIC.bias(1, 300.0)
    assert REALISTIC.applied_speed(V, V, b) == min(V + b, V)


def test_bias_is_shared_by_both_runs_of_a_pair():
    assert REALISTIC.bias(1, 300.0) == REALISTIC.bias(1, 300.0)                     # keyed by seed and departure
    assert REALISTIC.bias(1, 300.0) != REALISTIC.bias(1, 359.0)                     # different drivers differ
    assert REALISTIC.bias(1, 300.0) != REALISTIC.bias(2, 300.0)
    assert PERFECT.bias(1, 300.0) == 0.0
    sd = pd.Series([REALISTIC.bias(1, float(d)) for d in range(2000)]).std() / KMH
    assert 1.8 < sd < 2.2                                                          # ~ N(0, 2 km/h)


def test_matrix_has_a_realistic_baseline_per_scenario_and_seed():
    cells = matrix([1, 2])
    rb = [c for c in cells if c.factor == "baseline" and c.driver == "realistic"]
    assert len(rb) == 2 * 2 * len(SWEEPS["driver"]) and not any(c.advised for c in rb)
    assert all(c.demand == 1.0 for c in rb)


def test_paired_effects_compares_each_driver_with_the_same_driver_at_the_limit():
    rows = []
    for dep in range(6):
        k = dict(scenario="fixed", demand=1.0, seed=1, depart=dep, near_stops=0, wait=0.0, broken_promises=0)
        rows += [dict(k, factor="baseline", level="1.0", driver="perfect", stops=2, travel_time=300.0, fuel_g=200.0),
                 dict(k, factor="baseline", level="realistic", driver="realistic", stops=1, travel_time=310.0,
                      fuel_g=190.0),
                 dict(k, factor="reference", level="-", driver="perfect", stops=0, travel_time=305.0, fuel_g=198.0),
                 dict(k, factor="driver", level="realistic", driver="realistic", stops=0, travel_time=312.0,
                      fuel_g=189.0)]
    e = paired_effects(pd.DataFrame(rows)).set_index(["factor", "metric"])
    assert e.loc[("reference", "stops"), "delta"] == -2 and e.loc[("reference", "fuel_g"), "delta"] == -2
    assert e.loc[("driver", "stops"), "delta"] == -1                                # vs realistic at limit (1)
    assert e.loc[("driver", "travel_time"), "delta"] == 2 and e.loc[("driver", "fuel_g"), "delta"] == -1
    assert (e.n == 6).all()
