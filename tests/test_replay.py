import math

from greenwave.signals.fixed_time import MAIN_THROUGH, FixedTimeForecaster, FixedTimePlan
from greenwave.sim.ego import TripLog
from greenwave.viz.replay import TripTrack, frame_times, replay_figure, signal_state

# One signal: green [10, 60) every 90 s, then 3 s yellow, then red until 100.
FC = FixedTimeForecaster({("S", MAIN_THROUGH): FixedTimePlan(90.0, 10.0, 50.0)})


def test_signal_state_green_yellow_red_with_countdown():
    g =signal_state(FC, "S", 20, 3.0)
    assert g.state == "green" and math.isclose(g.remaining, 40)
    y = signal_state(FC, "S", 61, 3.0)
    assert y.state == "yellow" and math.isclose(y.remaining, 2)
    r = signal_state(FC, "S", 70, 3.0)
    assert r.state == "red" and math.isclose(r.remaining, 30)          # next green at 100
    assert signal_state(FC, "S", 100, 3.0).state == "green"            # window start is inclusive
    assert signal_state(FC, "S", 63, 3.0).state == "red"               # yellow end is exclusive


def _log():
    """Drives 0 -> 20 m at 10 m/s, stops for 2 s (counts as one stop), drives on."""
    lg = TripLog("adv_0", 0.0, True)
    lg.t = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]
    lg.x = [0.0, 10.0, 20.0, 20.0, 20.0, 30.0]
    lg.v = [10.0, 10.0, 0.0, 0.0, 10.0, 10.0]
    return lg


def test_track_interpolates_and_counts_like_metrics():
    tr = TripTrack.of(_log())
    assert tr.at(-0.5) is None                                         # not departed yet
    x, v, stops, wait = tr.at(0.5)
    assert math.isclose(x, 5.0) and math.isclose(v, 10.0) and stops == 0
    x, v, stops, wait = tr.at(3.5)
    assert x == 20.0 and stops == 1 and math.isclose(wait, 2.0)
    assert tr.at(99)[0] == 30.0                                        # stays at the end after arrival
    m = _log().metrics()
    assert tr.stops_so_far[-1] == m["stops"] and math.isclose(tr.wait_so_far[-1], m["wait"])


def test_frames_cover_both_trips():
    a, b = _log(), _log()
    b.t = [t + 2 for t in b.t]                                         # second car leaves 2 s later
    assert list(frame_times([TripTrack.of(a), TripTrack.of(b)], 1.0)) == [0, 1, 2, 3, 4, 5, 6, 7]
    fig = replay_figure([("S", 25.0)], FC, {"advised": a, "drive at limit": b}, 3.0, 40.0)
    assert len(fig.frames) == 8
    assert len(fig.frames[0].data) == 4                                # lights, two cars, clock


def test_frames_on_whole_seconds_with_unique_names():
    """Recorded trips are sampled on half seconds; frame names once collided (359.5 and 360.5 -> "360")."""
    a = _log()
    a.t = [t + 359.5 for t in a.t]
    times = frame_times([TripTrack.of(a)], 1.0)
    assert times[0] == 360 and times[-1] == 365 and all(float(t).is_integer() for t in times)
    fig = replay_figure([("S", 25.0)], FC, {"advised": a}, 3.0, 40.0)
    names = [f.name for f in fig.frames]
    assert len(set(names)) == len(names)
    assert [s["args"][0][0] for s in fig.layout.sliders[0].steps] == names
