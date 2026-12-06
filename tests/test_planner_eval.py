"""M5 planner comparison helpers (review fix F8)."""
import pandas as pd

from greenwave.evaluation import Cell, compare, matrix, stops_by_signal


def _trips():
    rows = []
    for seed in (1, 2, 3):
        for dep in (0, 59, 118):
            rows.append(dict(scenario="fixed", factor="replan", level="4", demand=1.0, seed=seed, depart=dep,
                             stops=0, travel_time=100 + seed, fuel_g=10.0, broken_promises=0, stop_signals="-"))
            rows.append(dict(scenario="fixed", factor="reference", level="-", demand=1.0, seed=seed, depart=dep,
                             stops=1, travel_time=99 + seed, fuel_g=11.0, broken_promises=0,
                             stop_signals="J5" if dep else "J5;J2"))
    return pd.DataFrame(rows)


def test_matrix_reference_is_replan_and_constant_planner_is_a_factor():
    cells = matrix([1])
    const = [c for c in cells if c.factor == "constant"]
    assert {(c.scenario, c.horizon) for c in const} == {(s, h) for s in ("fixed", "actuated")
                                                        for h in (1, 2, 3, 4, 6, 8)}
    assert all(c.planner == "constant" and c.level == c.horizon for c in const)
    assert all(c.planner == "replan" for c in cells if c.advised and c.factor != "constant")
    assert all(c.key.endswith("_rp_an") for c in cells if c.advised and c.factor != "constant")   # ADR-0020
    assert not any(c.factor == "replan" for c in cells)
    # the F8 development and held-out cells named the planner in the factor and keep their keys
    assert Cell("fixed", "replan", 4, 1, horizon=4, planner="replan", alignment="horizon").key == "fixed_replan_4_d1.0_s1"


def test_compare_is_paired_difference():
    out = compare(_trips(), ("replan", "4"), ("reference", "-")).set_index("metric")
    assert out.loc["stops", "delta"] == -1 and out.loc["travel_time", "delta"] == 1
    assert out.loc["stops", "n"] == 9 and out.loc["stops", "seeds"] == 3
    assert out.loc["fuel_g", "delta_hi"] <= -1 + 1e-9


def test_stops_by_signal_counts_stop_free_trips_in_the_denominator():
    t = _trips()
    t = pd.read_csv(pd.io.common.StringIO(t.to_csv(index=False)), dtype={"level": str})   # "-" survives CSV
    s = stops_by_signal(t).set_index(["factor", "signal"])
    assert s.loc[("reference", "J5"), "stops_per_trip"] == 1.0
    assert abs(s.loc[("reference", "J2"), "stops_per_trip"] - 3 / 9) < 1e-12
    assert ("replan", "J5") not in s.index           # no stops: no rows, but its trips were counted
    old = t.assign(stop_signals=float("nan"))       # cells cached before the column existed are left out
    assert stops_by_signal(old).empty
