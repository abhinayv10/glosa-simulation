"""Seed-level intervals, test-car gaps and the split-run comparison (review fix F4)."""
import math

import numpy as np
import pandas as pd

from greenwave.analysis import min_gaps
from greenwave.evaluation import Cell, independence, matrix, seed_ci
from greenwave.sim.ego import TripLog, departure_times


def test_seed_ci_uses_seed_means_and_t():
    # 5 seeds, 10 trips each; seed means 1..5 -> mean 3, sd 1.581, t(4) = 2.776
    seeds = np.repeat([1, 2, 3, 4, 5], 10)
    vals = seeds.astype(float) + np.tile(np.linspace(-0.5, 0.5, 10), 5)
    lo, hi = seed_ci(vals, seeds)
    half = 2.776 * np.std([1, 2, 3, 4, 5], ddof=1) / math.sqrt(5)
    assert math.isclose(lo, 3 - half) and math.isclose(hi, 3 + half)
    assert all(math.isnan(x) for x in seed_ci(vals[:10], seeds[:10]))         # one seed: no interval


def test_seed_ci_is_wider_than_trip_bootstrap_when_seeds_differ():
    from greenwave.evaluation import bootstrap_ci
    rng = np.random.default_rng(0)
    seeds = np.repeat(np.arange(5), 51)
    vals = rng.normal(0, 1, 5)[seeds] + rng.normal(0, 0.3, len(seeds))          # strong seed effect
    blo, bhi = bootstrap_ci(vals)
    slo, shi = seed_ci(vals, seeds)
    assert shi - slo > 3 * (bhi - blo)


def _log(i, depart, xs):
    lg = TripLog(i, depart, False)
    lg.t = [depart + k for k in range(len(xs))]
    lg.x = list(map(float, xs))
    return lg


def test_min_gaps():
    a = _log("a", 0, [0, 10, 20, 30, 40, 50])
    b = _log("b", 2, [0, 15, 25, 45])               # at t=2..5; a is at 20, 30, 40, 50 -> gaps 20, 15, 15, 5
    c = _log("c", 100, [0, 1])                      # never on the route with b
    g = min_gaps({"b": b, "a": a, "c": c})
    assert math.isnan(g["a"]) and g["b"] == 5 and math.isnan(g["c"])


def test_split_cells_partition_the_departures():
    full = Cell("fixed", "reference", "-", 1).departures()
    even, odd = (Cell("fixed", "reference", "-", 1, subset=s).departures() for s in ("even", "odd"))
    assert sorted(even + odd) == full == departure_times() and not set(even) & set(odd)
    # constant-planner cells keep their pre-ADR-0018 keys; re-plan cells are marked "_rp", and "_an" with the
    # next-signal alignment check (the default since ADR-0020)
    assert Cell("fixed", "reference", "-", 1, planner="constant").key == "fixed_reference_-_d1.0_s1"
    assert Cell("fixed", "reference", "-", 1, alignment="horizon").key == "fixed_reference_-_d1.0_s1_rp"
    assert Cell("fixed", "reference", "-", 1).key == "fixed_reference_-_d1.0_s1_rp_an"
    assert Cell("fixed", "reference", "-", 1, subset="odd", planner="constant").key.endswith("_s1_odd")
    assert Cell("fixed", "reference", "-", 1, subset="odd").key.endswith("_s1_odd_rp_an")
    assert Cell("fixed", "baseline", 1.0, 1, advised=False).key == "fixed_baseline_1.0_d1.0_s1"   # planner-free
    assert all(c.subset == "all" for c in matrix([1]))


def test_independence_reports_trip_arm_and_effect_differences():
    rows = []
    for seed in (1, 2, 3):
        for dep in range(4):
            k = dict(scenario="fixed", seed=seed, depart=dep, travel_time=300.0, fuel_g=200.0)
            rows += [dict(k, factor="baseline", stops=2, subset="all"), dict(k, factor="reference", stops=0, subset="all"),
                     dict(k, factor="baseline", stops=2, subset="odd"), dict(k, factor="reference", stops=1, subset="odd")]
    t = pd.DataFrame(rows)
    r = independence(t[t.subset == "all"], t[t.subset != "all"]).set_index(["arm", "metric"])
    assert r.loc[("baseline", "stops"), "delta"] == 0 and r.loc[("reference", "stops"), "delta"] == 1
    assert r.loc[("effect", "stops"), "delta"] == 1 and r.loc[("effect", "travel_time"), "delta"] == 0
    assert (r.n == 12).all()
