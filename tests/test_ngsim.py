"""NGSIM Lankershim measures (ADR-0019) on synthetic trajectories with known answers."""
import numpy as np
import pandas as pd
import pytest

from greenwave import ngsim as N
from greenwave.analysis import stretch_metrics
from greenwave.scenario import scenario_from_dict
from greenwave.signals.probe_inferred import CROSS, MAIN, StopLineEvent

DT = 0.1
LINE = 100.0            # NB stop line of intersection 2 (approach = section 2)


def _trip(trip, t, y, direction=N.NB, lane=1, movement=N.THROUGH, int_at=None, section=2):
    t, y = np.asarray(t, float), np.asarray(y, float)
    sgn = 1 if direction == N.NB else -1
    k_int = np.where(sgn * (y - LINE) >= 0, 2, 0) if int_at is None else int_at
    v = np.abs(np.gradient(y, t))
    return pd.DataFrame(dict(trip=trip, vehicle_id=trip, t=t, y=y, x=0.0, v=v, a=np.gradient(v, t), lane=lane,
                             int_id=k_int, section=np.where(k_int == 0, section, 0), direction=direction,
                             movement=movement, o_zone=101, d_zone=208, v_class=2, time_headway=np.nan,
                             preceding=0))


def _frames(trips):
    df = pd.concat(trips, ignore_index=True).sort_values(["trip", "t"]).reset_index(drop=True)
    df["vs"], df["acc"] = N.smoothed_kinematics(df)
    return df


def _queued(trip, stop_y, t_stop_end, accel=2.0, v_max=12.0, t0=0.0, arrive=8.0):
    """Arrive at v_max, brake at 1.5 m/s^2 to stand at stop_y, wait until t_stop_end, accelerate at `accel`."""
    d_brake = v_max ** 2 / (2 * 1.5)
    t_b = (v_max / 1.5)
    ts, ys = [], []
    t, y, v = t0, stop_y - d_brake - v_max * arrive, v_max
    phase = "cruise"
    while y < LINE + 60:
        ts.append(t)
        ys.append(y)
        if phase == "cruise" and y >= stop_y - d_brake:
            phase = "brake"
        if phase == "brake":
            v = max(v - 1.5 * DT, 0.0)
            if v == 0.0:
                phase = "stand"
        elif phase == "stand" and t >= t_stop_end:
            phase = "go"
        elif phase == "go":
            v = min(v + accel * DT, v_max)
        y += v * DT
        t = round(t + DT, 6)
    assert t_b > 0
    return _trip(trip, ts, ys)


def test_load_splits_repeated_vehicle_ids(tmp_path):
    rows = []
    for vid, tf, t0 in ((7, 3, 0), (7, 2, 5000), (8, 3, 0)):       # id 7 reused in the second file
        for i in range(tf):
            rows.append(dict(vehicle_id=vid, frame_id=i, total_frames=tf, global_time=1_000_000 + t0 + 100 * i,
                             local_x=1.0, local_y=10.0 * i, global_x=0, global_y=0, v_length=15, v_width=6,
                             v_class=2, v_vel=10.0, v_acc=0.0, lane_id=1, o_zone=101, d_zone=208, int_id=0,
                             section_id=2, direction=2, movement=1, preceding=0, following=0,
                             space_headway=0, time_headway=9999.99, location="lankershim"))
    p = tmp_path / "t.csv"
    pd.DataFrame(rows).to_csv(p, index=False)
    df = N.load(p)
    assert df.trip.nunique() == 3
    assert df.time_headway.isna().all()                       # 9999.99 = stopped, not a headway
    assert np.isclose(df.y.max(), 20 * N.FT) and np.isclose(df.v.iloc[0], 10 * N.FT)


def test_smoothed_kinematics_recovers_speed_and_acceleration():
    t = np.arange(0, 20, DT)
    y = 5.0 + 1.0 * t ** 2 / 2 * 1.0 + 3.0 * t               # v = 3 + t, a = 1
    df = _frames([_trip(1, t, y, int_at=0)])
    mid = slice(30, -30)
    assert np.allclose(df.vs.to_numpy()[mid], 3 + t[mid], atol=0.1)
    assert np.allclose(df.acc.to_numpy()[mid], 1.0, atol=0.05)
    sb = _frames([_trip(2, t, 500 - 4 * t, direction=N.SB, int_at=0)])
    assert np.allclose(sb.vs.to_numpy()[20:-20], 4.0, atol=1e-6)      # speed is positive in the travel direction


def test_crossing_records_the_stop_and_release():
    df = _frames([_queued(1, stop_y=LINE - 4.0, t_stop_end=40.0)])
    cr = N.crossings(df, {(2, N.NB): LINE})
    r = cr.iloc[0]
    stand = df[df.v < N.STOP_SPEED].y.iloc[-1]                 # where the generated car actually stood
    assert r.stopped and r.d_stop == pytest.approx(LINE - stand, abs=0.01)
    assert r.t_release == pytest.approx(40.0, abs=0.5)
    # from standstill at 2 m/s^2, d metres take sqrt(d) s
    assert r.t_cross == pytest.approx(40.0 + np.sqrt(LINE - stand), abs=0.3)


def test_discharge_headways_and_saturation():
    # six queued cars in one lane, 7 m apart, released 1 s after each other, all at 2 m/s^2
    trips = [_queued(i, stop_y=LINE - 2.0 - 7.0 * i, t_stop_end=40.0 + 1.0 * i) for i in range(6)]
    trips.append(_trip(99, np.arange(0, 30, DT), LINE - 100 + 10 * np.arange(0, 30, DT)))   # never stops, earlier
    cr = N.crossings(_frames(trips), {(2, N.NB): LINE})
    dis = N.discharge(cr)
    assert list(dis.position) == [1, 2, 3, 4, 5, 6]
    assert np.allclose(dis.start_delay.dropna(), 1.0, atol=0.15)        # 0.1 s frames
    h = dis.headway.dropna().to_numpy()
    assert np.all(np.diff(h) < 0.05)                          # headways shrink or stay (cars further back are faster)
    sat = N.saturation_headway(dis, from_position=5)
    assert sat["n"] == 2 and sat["flow_vphpl"] == pytest.approx(3600 / sat["mean_s"])


def test_queue_head_must_be_at_the_line():
    # a stopped car 30 m back with nobody stopped ahead does not start a discharge sequence
    cr = N.crossings(_frames([_queued(1, stop_y=LINE - 30.0, t_stop_end=40.0)]), {(2, N.NB): LINE})
    assert N.discharge(cr).empty


@pytest.mark.parametrize("accel", [1.5, 2.5])
def test_launch_rate(accel):
    df = _frames([_queued(1, stop_y=LINE - 3.0, t_stop_end=40.0, accel=accel)])
    cr = N.crossings(df, {(2, N.NB): LINE})
    la, br = N.launches(df, cr), N.brakings(df, cr)
    assert la.clean.all() and la.accel.iloc[0] == pytest.approx(accel, rel=0.08)
    assert br.clean.all() and br.decel.iloc[0] == pytest.approx(1.5, rel=0.08)


def test_launch_with_stop_and_go_is_not_clean():
    t = np.arange(0, 60, DT)
    v = np.where(t < 10, 0.0, np.where(t < 14, 2.0 * (t - 10), np.where(t < 17, 8 - 2.5 * (t - 14), 0.5)))
    v = np.where(t >= 25, np.minimum(0.5 + 2.0 * (t - 25), 12), v)
    y = LINE - 2.0 + np.concatenate([[0], np.cumsum(v[:-1] * DT)])
    y = np.where(t < 10, LINE - 2.0, y)
    df = _frames([_trip(1, t, y)])
    la = N.launches(df, N.crossings(df, {(2, N.NB): LINE}))
    assert len(la) == 1 and not la.clean.iloc[0]


def test_cruise_episodes_only_unconstrained_and_steady():
    t = np.arange(0, 10, DT)
    free = _trip(1, t, 10 + 11.0 * t, int_at=0)
    led = _trip(2, t, 10 + 11.0 * t, int_at=0).assign(preceding=1, time_headway=1.5)
    ep = N.cruise_episodes(_frames([free, led]))
    assert list(ep.trip) == [1] and ep.v_mean.iloc[0] == pytest.approx(11.0, abs=0.01)


def test_red_hits_and_timing_consistency():
    c, start, green = 100.0, 30.0, 50.0
    rng = np.random.default_rng(1)
    ev = {"I1": []}
    for k in range(40):                                        # main crossings inside green, cross inside cross green
        for u in rng.uniform(0, green, 15):
            ev["I1"].append(StopLineEvent("I1", MAIN, k * c + start + u, False, None))
        for u in rng.uniform(5, c - green - 5, 6):
            ev["I1"].append(StopLineEvent("I1", CROSS, k * c + start + green + u, False, None))
    out = N.timing_consistency(ev, t_split=2000.0)
    s = out["signals"]["I1"]
    assert abs(out["cycle_first_s"] - c) < 0.5 and abs(out["cycle_second_s"] - c) < 0.5
    assert s["test_samples_in_predicted_red"] < 0.1 and s["predicted_red_share"] > 0.3     # chance: 0.5


def test_m4_events_ignore_main_road_vehicles_after_turning():
    t = np.arange(0, 5, DT)
    turned = _trip(1, t, np.full_like(t, LINE + 5), direction=N.NB, int_at=2)
    turned = pd.concat([turned, _trip(1, t + 5, np.full_like(t, LINE + 5), direction=N.EB, movement=N.LEFT,
                                      int_at=2)])
    side = _trip(2, t, np.full_like(t, LINE + 5), direction=N.WB, movement=N.THROUGH, int_at=2)
    rtor = _trip(3, t, np.full_like(t, LINE + 5), direction=N.EB, movement=N.RIGHT, int_at=2)
    df = _frames([turned, side, rtor])
    ev = N.m4_events(df, pd.DataFrame(columns=["k", "t_cross", "stopped", "t_release", "movement"]))
    assert [e.movement for e in ev["I2"]] == [CROSS] and ev["I2"][0].t_cross == 0.0


def test_lankershim_scenario_maps_sb_to_eastbound_and_caps_green():
    inputs = dict(cycle_s=100.0, north_end_m=505.8, main_lanes=3, flow_sb_vph=1900, flow_nb_vph=1100,
                  cross_each_vph=170, speed_limit_kmh=56,
                  signals_sb=[dict(signal="I1", stop_line_y_m=27.7, green_start_phase_s=34.0, main_green_s=88.0),
                              dict(signal="I4", stop_line_y_m=483.4, green_start_phase_s=133.6, main_green_s=60.0)])
    raw = N.lankershim_scenario(inputs)
    sc = scenario_from_dict(raw)
    assert [ix.id for ix in sc.intersections] == ["I4", "I1"]           # north first: SB drives towards I1
    assert sc.intersections[0].x == pytest.approx(505.8 + N.LEAD_IN_M - 483.4, abs=0.1)
    assert sc.intersections[1].main_green_s == 85.0                     # 100 - 2 x 5 intergreen - 5 cross min
    assert sc.intersections[0].offset_s == pytest.approx(33.6)          # given offset used directly (mod cycle)
    assert sc.corridor_length_m == pytest.approx(505.8 + N.LEAD_IN_M + N.LEAD_OUT_M)
    sc.cross_green_s(sc.intersections[1])                               # does not raise


def test_scenario_offset_s_overrides_progression():
    base = dict(name="x", speed_limit_kmh=50, cross_speed_limit_kmh=40, main_lanes=2, cross_lanes=1,
                cross_arm_length_m=100, corridor_length_m=1000,
                signal_timing=dict(control="fixed", cycle_s=90, yellow_s=3, all_red_s=2, progression_speed_kmh=36))
    a = scenario_from_dict(dict(base, intersections=[dict(id="J1", x=500, main_green_s=40)]))
    b = scenario_from_dict(dict(base, intersections=[dict(id="J1", x=500, main_green_s=40, offset_s=95)]))
    assert a.intersections[0].offset_s == pytest.approx(50.0) and b.intersections[0].offset_s == pytest.approx(5.0)


def test_stretch_metrics():
    t = np.arange(0, 100, 0.5)
    x = np.minimum(10 * t, 300)                                 # stands at 300 from t = 30
    x = np.where(t >= 60, 300 + 10 * (t - 60), x)
    v = np.gradient(x, t)
    m = stretch_metrics(t, x, v, 100.0, 500.0)
    assert m["stops"] == 1 and m["travel_time"] == pytest.approx(70.0, abs=0.01)
    assert stretch_metrics(t, x, v, 100.0, 5000.0) is None
