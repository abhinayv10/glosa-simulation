"""Ghost-car replay (M7, ADR-0021): car following, signal-state reconstruction, the replay loop and the
pre-registered evaluation functions. Synthetic data only: no NGSIM download is needed."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from greenwave import ngsim as N
from greenwave.ghost import (DT, IDM, REALISM_GATE, Traffic, calibration_score, claims, cluster_ci, realism,
                             simulate, trip_metrics)
from greenwave.energy import ICE
from greenwave.signals.reconstructed import ReconstructedTimeline

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------ car following

def _drive(idm, v, gap_fn, v_des=None, steps=600):
    """Integrate one car behind an obstacle at gap_fn(t, y) (None = free road)."""
    y, out = 0.0, []
    for k in range(steps):
        g = gap_fn(k * DT, y)
        a = idm.accel(v, v_des or idm.v0, *(g if g else (None, 0.0)))
        v = max(0.0, v + a * DT)
        y += v * DT
        out.append((y, v, a))
    return np.array(out)


def test_free_road_reaches_desired_speed_without_overshoot():
    idm = IDM(v0=14.0)
    r = _drive(idm, 0.0, lambda t, y: None)
    assert r[-1, 1] == pytest.approx(14.0, abs=0.1) and r[:, 1].max() <= 14.0 + 1e-6


def test_lower_advised_speed_is_reached_by_comfortable_braking():
    idm = IDM(v0=14.0, b=1.5)
    r = _drive(idm, 14.0, lambda t, y: None, v_des=8.0)
    assert r[:, 2].min() >= -1.5 - 1e-9 and r[-1, 1] == pytest.approx(8.0, abs=0.2)


def test_stops_behind_a_standing_obstacle_without_contact():
    idm = IDM(v0=14.0)
    r = _drive(idm, 14.0, lambda t, y: (80.0 - y, 0.0, 0.0))
    # the ACC variant may close in to less than s0 when braking hard, but never reaches the obstacle
    assert r[:, 0].max() < 80.0 and r[-1, 1] < 0.05 and 0.0 < 80.0 - r[-1, 0] <= idm.s0 + 0.5


def test_faster_car_cutting_in_close_does_not_cause_hard_braking():
    idm = IDM(v0=14.0, a=1.5, b=1.5)
    # a car at the ghost's own speed changes lanes 3 m ahead: plain IDM wants -a*((s0 + v*T)/3)^2 (about -33
    # m/s^2); a driver brakes gently instead, as the gap is not closing. The ACC variant brakes about b.
    acc = idm.accel(10.0, 14.0, 3.0, 10.0, 0.0)
    plain = idm.a * (1 - (10 / 14) ** 4) - idm.a * ((idm.s0 + 10 * idm.T) / 3.0) ** 2
    assert plain < -20 and -idm.b - 0.5 <= acc < 0


@pytest.mark.parametrize("v, gap, v_lead, a_lead", [
    (0.28, 0.5, -0.001, 1.6),        # the case that blew up: a leader speed just below 0 from tracking noise
    (0.0, 0.2, 0.0, 2.0), (5.0, 1.0, 0.01, 3.0), (0.5, 0.3, 0.6, 1.9),
])
def test_acceleration_stays_bounded_near_a_creeping_leader(v, gap, v_lead, a_lead):
    idm = IDM(v0=14.0, a=2.0, b=2.0, T=0.8)
    assert -9.0 <= idm.accel(v, 14.0, gap, v_lead, a_lead) <= idm.a


def test_braking_is_never_beyond_the_physical_limit():
    assert IDM(v0=14.0).accel(14.0, 14.0, 0.1, 0.0, 0.0) >= -9.0


# ------------------------------------------------------------------ reconstruction

def _periodic(cycle=100.0, red=30.0, n=6, headway=2.0, wait_every=1):
    """Crossings every `headway` s during green, nothing during red; a car waits at the line during the reds
    of every `wait_every`-th cycle. Red k runs [k*cycle, k*cycle + red)."""
    tc = [t for k in range(n) for t in np.arange(k * cycle + red, (k + 1) * cycle, headway)]
    w = [(k * cycle + s, 1000 + k) for k in range(n) if k % wait_every == 0 for s in np.arange(5.0, red, 0.1)]
    return np.array(tc), pd.DataFrame(w, columns=["t", "trip"])


def test_reconstruction_finds_reds_where_cars_waited():
    tc, w = _periodic()
    ivs = N.reconstruct_signal(tc, w, t_from=-50.0, t_to=600.0)
    reds = [iv for iv in ivs if iv.kind == "red" and iv.start > 0]   # the k=0 red starts before any crossing
    assert len(reds) == 5
    for iv in reds:
        k = round(iv.end / 100.0)
        assert iv.start == pytest.approx(k * 100 - 2.0)     # last crossing before the gap: earliest possible
        assert iv.end == pytest.approx(k * 100 + 29.9, abs=0.11)   # the waiting car's last standing frame


def test_gaps_without_waiting_cars_are_unknown():
    tc, w = _periodic(wait_every=2)
    kinds = [iv.kind for iv in N.reconstruct_signal(tc, w, -50.0, 600.0) if iv.start > 0]
    assert "unknown" in kinds and "red" in kinds


def test_reds_separated_by_a_too_short_green_are_merged():
    tc = np.array([0.0, 2.0, 4.0, 15.0, 40.0, 42.0])      # gap 4-15 (red), a lone crossing at 15, gap 15-40
    w = pd.DataFrame({"t": [10.0, 30.0], "trip": [1, 2]})
    ivs = [iv for iv in N.reconstruct_signal(tc, w, 0.0, 42.0) if iv.kind == "red"]
    assert len(ivs) == 1 and ivs[0].start == 4.0 and ivs[0].end == 30.0


def test_timeline_answers_green_red_and_windows():
    ivs = {"I1": [N.Interval(10.0, 40.0, "red"), N.Interval(100.0, 120.0, "unknown"),
                  N.Interval(150.0, 170.0, "red")]}
    for ua, unknown_red in (("red", True), ("green", False)):
        tl = ReconstructedTimeline(ivs, ua)
        assert tl.is_green("I1", 5.0) and not tl.is_green("I1", 20.0) and tl.is_green("I1", 40.0)
        assert tl.is_green("I1", 110.0) is (not unknown_red)
        assert tl.red_since("I1", 25.0) == pytest.approx(15.0) and tl.red_since("I1", 50.0) is None
        w = tl.green_windows("I1", "main_through", 0.0, 200.0)
        for t in np.arange(0.0, 200.0, 0.5):
            assert any(x.start <= t < x.end for x in w) == tl.is_green("I1", t)
    with pytest.raises(ValueError):
        ReconstructedTimeline(ivs, "maybe")


def test_queue_clearance_is_learned_before_the_split_only():
    cr = pd.DataFrame(dict(direction=N.SB, movement=N.THROUGH, k=1,
                           t_cross=[42.0, 44.0, 46.0, 60.0, 142.0, 150.0, 158.0, 170.0],
                           stopped=[True, True, True, False, True, True, True, False]))
    tl = {"I1": [N.Interval(10.0, 40.0, "red"), N.Interval(110.0, 140.0, "red")]}
    assert N.queue_clearance(cr, tl, t_to=100.0, quantile=1.0)["I1"] == pytest.approx(6.0)
    assert N.queue_clearance(cr, tl, t_to=1000.0, quantile=1.0)["I1"] == pytest.approx(18.0)


# ------------------------------------------------------------------ the replay loop

def _traffic(rows):
    df = pd.DataFrame(rows, columns=["trip", "t", "y", "x", "vs"])
    df["direction"], df["length"], df["acc"] = N.SB, 4.5, 0.0
    return df


def _trip(y0=300.0, v0=12.0, trip=1):
    return pd.DataFrame(dict(trip=trip, t=[0.0, 0.1], y=[y0, y0 - v0 * 0.1], x=0.0, vs=v0, v=v0))


class _Always:
    def __init__(self, green):
        self.green = green

    def is_green(self, sid, t):
        return self.green


def test_ghost_stops_at_a_red_line_and_waits():
    tr = Traffic(_traffic([(9, round(k * 0.1, 1), -500.0, 50.0, 0.0) for k in range(900)]), N.SB)
    r = simulate(_trip(), tr, _Always(False), [("I1", 100.0)], IDM(v0=12.0), y_end=0.0)
    assert not r.complete and r.y.min() > 100.0 and r.v[-1] < 0.05 and not r.red_passes


def test_ghost_follows_a_standing_leader_and_never_overlaps_it():
    rows = [(9, round(k * 0.1, 1), 150.0, 0.0, 0.0) for k in range(900)]         # stands in the ghost's lane
    rows += [(8, round(k * 0.1, 1), 150.0, 3.7, 0.0) for k in range(900)]        # stands in the next lane
    tr = Traffic(_traffic(rows), N.SB)
    r = simulate(_trip(), tr, _Always(True), [("I1", 50.0)], IDM(v0=12.0), y_end=0.0)
    assert r.y.min() > 150.0 + 4.5 and r.v[-1] < 0.05 and r.overlaps == 0


def test_ghost_goes_through_when_it_cannot_stop_and_records_it():
    tr = Traffic(_traffic([(9, round(k * 0.1, 1), -500.0, 50.0, 0.0) for k in range(900)]), N.SB)
    r = simulate(_trip(y0=105.0, v0=14.0), tr, _Always(False), [("I1", 100.0)], IDM(v0=14.0), y_end=0.0)
    assert r.complete and len(r.red_passes) == 1


def test_trip_metrics_free_run():
    t = np.arange(0.0, 60.0, 0.1)
    y = 500.0 - 10.0 * t
    m = trip_metrics(t, y, np.full_like(t, 10.0), np.zeros_like(t), 450.0, 50.0, ICE)
    assert m["travel_time"] == pytest.approx(40.0, abs=0.01) and m["stops"] == 0 and m["fuel_g"] > 0


# ------------------------------------------------------------------ evaluation

def test_cluster_ci_is_wider_than_trip_ci_when_clusters_share_their_value():
    rng = np.random.default_rng(1)
    cl = np.repeat(np.arange(10), 20)
    d = rng.normal(0, 1, 10)[cl] + rng.normal(0, 0.1, 200)
    lo, hi = cluster_ci(d, cl)
    from greenwave.evaluation import bootstrap_ci
    tlo, thi = bootstrap_ci(d)
    assert lo <= d.mean() <= hi and (hi - lo) > 2 * (thi - tlo)


def _eff(stops_hi, stops_cyc_hi, ua=("red", "green")):
    rows = []
    for u in ua:
        rows.append(dict(forecaster="oracle", unknown_as=u, metric="stops", delta_lo=-0.3, delta_hi=stops_hi,
                         delta_cyc_lo=-0.3, delta_cyc_hi=stops_cyc_hi))
        rows.append(dict(forecaster="oracle", unknown_as=u, metric="travel_time", delta_lo=1.0, delta_hi=3.0,
                         delta_cyc_lo=0.5, delta_cyc_hi=3.5))
    return pd.DataFrame(rows)


def test_claim_rule_needs_both_intervals_and_both_bounds():
    assert claims(_eff(-0.05, -0.01))["oracle"]["reduces_stops"]
    assert claims(_eff(-0.05, -0.01))["oracle"]["adds_travel_time"]
    assert not claims(_eff(-0.05, +0.01))["oracle"]["reduces_stops"]          # cycle interval crosses 0
    assert not claims(_eff(-0.05, -0.01, ua=("red",)))["oracle"]["reduces_stops"]   # one bound missing


def test_realism_gate_and_calibration_score():
    real = pd.DataFrame(dict(travel_time=[50.0, 60.0], stops=[1.0, 0.0], fuel_g=[40.0, 40.0]), index=[1, 2])
    assert calibration_score(real, real) == 0.0 and realism(real, real)["passes"]
    off = real.assign(stops=real.stops + REALISM_GATE["max_stop_diff"] + 0.05)
    assert not realism(off, real)["passes"] and calibration_score(off, real) > 0


def test_calibration_uses_development_trips_only():
    text = (ROOT / "scripts" / "m7_calibrate.py").read_text(encoding="utf-8")
    assert 'half == "dev"' in text and '"test"' not in text


def test_public_runs_renumbers_trips_in_entry_order_and_drops_entry_time():
    from greenwave.ghost import public_runs
    runs = pd.DataFrame({"trip": [907, 907, 15, 15, 400], "unknown_as": ["red", "green", "red", "green", "red"],
                         "advice": "none", "stops": [1, 2, 0, 0, 3], "t_enter": [50.0, 50.0, 80.0, 80.0, 10.0],
                         "half": "dev", "cycle": [0, 0, 0, 0, 0]})
    out = public_runs(runs)
    assert "t_enter" not in out and set(out.trip) == {1, 2, 3}
    assert out[out.trip == 1].stops.tolist() == [3]                   # 400 entered first
    assert sorted(out[out.trip == 2].stops) == [1, 2]                 # then 907, both of its runs kept together
    assert sorted(out[out.trip == 3].stops) == [0, 0]
