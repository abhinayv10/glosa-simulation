"""3D trip replay: scene data and page (greenwave/viz/replay3d.py)."""
import json
import re
from pathlib import Path

import numpy as np

from greenwave.scenario import load_scenario
from greenwave.signals.fixed_time import MAIN_THROUGH, FixedTimeForecaster, FixedTimePlan
from greenwave.sim.ego import TripLog
from greenwave.viz.replay import signal_state
from greenwave.viz.replay3d import replay3d_html, scene_data, signal_timeline

ROOT = Path(__file__).resolve().parents[1]
FC = FixedTimeForecaster({("S", MAIN_THROUGH): FixedTimePlan(90.0, 10.0, 50.0)})


def _state_in(tl, t):
    return next(s for a, b, s in tl if a <= t < b)


def test_timeline_matches_signal_state_everywhere():
    tl = signal_timeline(FC, "S", 0.0, 400.0, 3.0)
    assert tl[0][0] == 0.0 and tl[-1][1] == 400.0
    assert all(a[1] == b[0] and a[2] != b[2] for a, b in zip(tl, tl[1:]))      # contiguous, no repeated state
    for t in np.arange(0.0, 400.0, 0.25):
        assert _state_in(tl, t) == signal_state(FC, "S", t, 3.0).state, t


def test_timeline_starting_inside_a_window():
    tl = signal_timeline(FC, "S", 30.0, 70.0, 3.0)
    assert tl == [(30.0, 60.0, "green"), (60.0, 63.0, "yellow"), (63.0, 70.0, "red")]


def _log(vid, x0=0.0):
    lg = TripLog(vid, 100.0, True)
    lg.t = [100.0, 101.0, 102.0, 103.0]
    lg.x = [x0, x0 + 10, x0 + 20, x0 + 20]
    lg.v = [10.0, 10.0, 0.0, 0.0]
    return lg


def _scene():
    sc = load_scenario(ROOT / "scenarios" / "corridor_fixed.yaml")
    from greenwave.signals.fixed_time import FixedTimeForecaster as F
    stop_lines = [(ix.id, ix.x - 7.2) for ix in sc.intersections]
    trips = {"advised": _log("adv_100"), "drive at limit": _log("base_100", 5.0)}
    return sc, stop_lines, F.from_scenario(sc), trips


def test_scene_data_carries_geometry_cars_and_signals():
    sc, sl, fc, trips = _scene()
    d = scene_data(sc, sl, fc, trips)
    assert [j["id"] for j in d["junctions"]] == [ix.id for ix in sc.intersections]
    assert all(j["stop"] == j["x"] - 7.2 for j in d["junctions"])
    assert [c["name"] for c in d["cars"]] == ["advised", "drive at limit"] and [c["lane"] for c in d["cars"]] == [0, 1]
    car = d["cars"][0]
    assert len({len(car[k]) for k in ("t", "x", "v", "stops", "wait")}) == 1
    assert car["stops"][-1] == trips["advised"].metrics()["stops"] == 1
    for j in d["junctions"]:
        assert j["timeline"][0][0] == d["t0"] and j["timeline"][-1][1] == d["t1"]
    json.dumps(d)                                                               # serialisable


def test_page_is_self_contained_and_data_cannot_close_its_script():
    sc, sl, fc, trips = _scene()
    trips["x</script><b>"] = _log("other_100")                                # hostile text in the data
    page = replay3d_html(sc, sl, fc, trips)
    assert "__THREE_URL__" not in page and "__ORBIT_URL__" not in page and "__SCENE_DATA__" not in page
    assert not re.search(r"<script[^>]+src=", page)                             # nothing fetched at view time
    assert page.count("</script>") == 3                                         # data, import map, module
    data = page.split('<script type="application/json" id="scene-data">')[1].split("</script>")[0]
    assert json.loads(data.replace("<\\/", "</"))["cars"][0]["name"] == "advised"
