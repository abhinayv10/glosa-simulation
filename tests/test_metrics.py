"""Metric functions checked on small hand-built inputs whose answers are known (F1 of the 2026-12-05 review)."""
import math
from pathlib import Path

import pandas as pd

from greenwave.advisory import AdviceRecord
from greenwave.analysis import broken_promises, forecast_quality, forecast_quality_by_lead, stop_events
from greenwave.evaluation import vs_reference
from greenwave.scenario import load_scenario
from greenwave.signals.fixed_time import FixedTimeForecaster, FixedTimePlan
from greenwave.sim.ego import TripLog, count_events
from greenwave.sim.history import SignalHistory

ROOT = Path(__file__).resolve().parents[1]


def test_count_events_hysteresis():
    # armed only after exceeding `resume`; a dip below `below` then counts once until re-armed
    assert count_events([1, 1, 5, 2, 0.5, 2, 0.5, 5, 0.5], below=1, resume=4) == 2
    assert count_events([0.5, 0.5, 0.5], below=1, resume=4) == 0      # never moving: no event
    assert count_events([5, 0.5, 3, 0.5], below=1, resume=4) == 1     # 3 does not re-arm (needs > 4)


def _trip(advice=()):
    """0.5 s samples: cruise, stop for 2 s at x=100, cruise, stop again for 1 s at x=200."""
    lg = TripLog("adv_0", 0.0, True)
    v = [10, 10, 5, 0, 0, 0, 0, 0, 5, 10, 10, 10, 5, 0, 0, 0, 5, 10]
    x = [80, 85, 95, 100, 100, 100, 100, 100, 102, 107, 120, 150, 190, 200, 200, 200, 202, 207]
    lg.t = [0.5 * i for i in range(len(v))]
    lg.v, lg.x = [float(s) for s in v], [float(p) for p in x]
    lg.fuel_mg = 2500.0
    lg.advice = list(advice)
    return lg


def _advice(t, target_kmh, expected, reason="test"):
    return AdviceRecord(t, 0.0, 0.0, reason, None, None, target_kmh / 3.6, "", expected)


def test_trip_metrics():
    adv = [_advice(0.0, 40, {}), _advice(1.0, 40.5, {}), _advice(5.0, 45, {})]   # 0.5 km/h change is not counted
    m = _trip(adv).metrics()
    assert m["stops"] == 2
    assert math.isclose(m["wait"], 0.5 * 5 + 0.5 * 3)     # samples below 0.3 m/s, each worth one 0.5 s step
    assert math.isclose(m["travel_time"], 8.5)
    assert math.isclose(m["fuel_g"], 2.5)
    assert m["replans"] == 3 and m["advice_changes"] == 1 and m["lost_alignment"] == 0


def test_lost_alignment_counts_only_that_trigger():
    adv = [_advice(0.0, 40, {}, "initial"), _advice(2.0, 35, {}, "lost alignment at J3"),
           _advice(3.0, 40, {}, "passed J3"), _advice(4.0, 30, {}, "lost alignment at J4")]
    m = _trip(adv).metrics()
    assert m["replans"] == 4 and m["lost_alignment"] == 2


def test_stop_events_and_broken_promises():
    stop_lines = [("A", 100.0), ("B", 200.0), ("C", 300.0)]
    # Advice at t=0 planned A green, B red. The stop at A breaks a promise; the stop at B was planned.
    lg = _trip([_advice(0.0, 40, {"A": True, "B": False})])
    ev = stop_events(lg, stop_lines)
    assert [e["signal"] for e in ev] == ["A", "B"]
    assert [e["planned_green"] for e in ev] == [True, False]
    assert broken_promises(lg, stop_lines) == 1
    # Later advice that re-planned B as green before the vehicle stopped there makes the B stop a broken promise too.
    lg2 = _trip([_advice(0.0, 40, {"A": False, "B": False}), _advice(4.5, 40, {"B": True})])
    assert broken_promises(lg2, stop_lines) == 1
    assert broken_promises(_trip(), stop_lines) == 0                  # no advice: nothing was promised


class _Shifted(FixedTimeForecaster):
    """Exact fixed-time windows moved by `shift` seconds (a forecast that is consistently late or early)."""

    def __init__(self, sc, shift):
        super().__init__({k: FixedTimePlan(p.cycle_s, p.offset_s + shift, p.green_s)
                          for k, p in FixedTimeForecaster.from_scenario(sc).plans.items()})


def test_forecast_quality_error_and_not_early_share():
    sc = load_scenario(ROOT / "scenarios" / "corridor_fixed.yaml")
    exact = FixedTimeForecaster.from_scenario(sc)
    green = {ix.id: [[w.start, w.end] for w in exact.green_windows(ix.id, "main_through", 300, 1200)]
             for ix in sc.intersections}
    truth = SignalHistory(green, {s: [] for s in green}, {s: [] for s in green}, {})
    q = forecast_quality(sc, lambda: exact, truth)
    assert q["windows"] > 0 and q["start_MAE_s"] == 0 and q["reliable_start_not_early_%"] == 100
    late = forecast_quality(sc, lambda: _Shifted(sc, 1.5), truth)     # predicted start 1.5 s after the true one
    assert math.isclose(late["start_MAE_s"], 1.5) and late["reliable_start_not_early_%"] == 100
    early = forecast_quality(sc, lambda: _Shifted(sc, -1.5), truth)   # 1.5 s early: never "not early"
    assert math.isclose(early["start_MAE_s"], 1.5) and early["reliable_start_not_early_%"] == 0


def test_forecast_quality_by_lead_reports_each_lead():
    sc = load_scenario(ROOT / "scenarios" / "corridor_fixed.yaml")
    exact = FixedTimeForecaster.from_scenario(sc)
    green = {ix.id: [[w.start, w.end] for w in exact.green_windows(ix.id, "main_through", 300, 1200)]
             for ix in sc.intersections}
    truth = SignalHistory(green, {s: [] for s in green}, {s: [] for s in green}, {})
    rows = forecast_quality_by_lead(sc, lambda: exact, truth, leads=(5.0, 30.0))
    assert [r["lead_s"] for r in rows] == [5.0, 30.0]
    assert all(r["windows"] > 0 and r["start_MAE_s"] == 0 for r in rows)


def test_manifest_records_repo_relative_script_and_environment(tmp_path):
    from greenwave.manifest import build_manifest, write_manifest
    m = build_manifest(ROOT, str(ROOT / "scripts" / "m1_compare.py"), {"evaluation": 1}, {"x": 1})
    assert m["script"] == "scripts/m1_compare.py"                      # never an absolute (user) path
    assert m["seeds"] == {"evaluation": 1} and m["config"] == {"x": 1}
    assert m["packages"]["numpy"] and m["date_utc"].endswith("+00:00")
    p = write_manifest(tmp_path, ROOT, str(ROOT / "scripts" / "m2_robustness.py"), {}, {})
    assert p.name == "manifest_m2_robustness.json"


def test_vs_reference_pairs_and_skips_other_demands():
    rows = []
    for seed in (1, 2):
        for dep in range(5):
            b = dict(scenario="fixed", seed=seed, depart=dep, stops=1, travel_time=300.0, fuel_g=200.0)
            rows.append(dict(b, factor="reference", level="-", demand=1.0))
            rows.append(dict(b, factor="horizon", level="3", demand=1.0, stops=0, travel_time=302.0))
            rows.append(dict(b, factor="demand", level="1.4", demand=1.4, stops=3))   # no reference at 1.4
    out = vs_reference(pd.DataFrame(rows))
    assert set(out.factor) == {"horizon"}
    d = out.set_index("metric")
    assert d.loc["stops", "delta"] == -1 and d.loc["travel_time", "delta"] == 2 and d.loc["fuel_g", "delta"] == 0
    assert (d.n == 10).all()
