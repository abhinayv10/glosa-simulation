"""3D trip replay (three.js), built from the same recorded data as the 2D replay (replay.py).

Python prepares a compact scene description: corridor geometry from the scenario (junction centres at the
scenario x, stop lines from the SUMO network), each test car's recorded position and speed every 0.5 s with
its running stop count and time stopped, and each signal's main-road light as a timeline of green / yellow /
red intervals from the forecaster (on the fixed-time corridor, the timing plan SUMO runs). The browser does the
rest: static/replay3d.html draws the scene with three.js and animates it, interpolating between samples, so
playback needs no server round trips. three.js is vendored (static/three/) and inlined, so it works offline.

Only test vehicles were recorded, so background traffic and queues are not shown.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

from ..scenario import Scenario
from ..signals.base import SignalForecaster
from ..signals.fixed_time import MAIN_THROUGH
from ..sim.ego import TripLog
from .replay import TripTrack
from .theme import STATUS_CRITICAL, STATUS_GOOD, STATUS_WARNING, TOKENS

STATIC = Path(__file__).parent / "static"
LANE_W = 3.2          # SUMO default lane width (m)


def signal_timeline(fc: SignalForecaster, signal_id: str, t0: float, t1: float, yellow_s: float,
                    movement: str = MAIN_THROUGH) -> list[tuple[float, float, str]]:
    """The main-road light over [t0, t1] as contiguous (start, end, state) intervals: green inside a green
    window, yellow for `yellow_s` after it, red otherwise (the same rule as replay.signal_state)."""
    marks: list[tuple[float, float, str]] = []
    for w in fc.green_windows(signal_id, movement, t0 - 400, t1 + 400):
        marks += [(w.start, w.end, "green"), (w.end, w.end + yellow_s, "yellow")]
    out, t = [], t0
    for a, b, s in sorted(marks):
        if b <= t:
            continue
        if a >= t1:
            break
        if a > t:
            out.append((t, a, "red"))
        out.append((max(a, t), min(b, t1), s))
        t = b
        if t >= t1:
            break
    if t < t1:
        out.append((t, t1, "red"))
    return [(round(a, 2), round(b, 2), s) for a, b, s in out if b > a]


def _car(name: str, log: TripLog, colour: str, lane: int) -> dict:
    tr = TripTrack.of(log)
    return dict(name=name, colour=colour, lane=lane, t=[round(x, 2) for x in log.t], x=[round(x, 2) for x in log.x],
                v=[round(x, 3) for x in log.v], stops=[int(s) for s in tr.stops_so_far],
                wait=[round(float(w), 1) for w in tr.wait_so_far])


def scene_data(sc: Scenario, stop_lines: list[tuple[str, float]], fc: SignalForecaster,
               trips: dict[str, TripLog], mode: str = "light") -> dict:
    """trips: {"advised": TripLog, "drive at limit": TripLog}. Advised car in the inner eastbound lane,
    drive-at-limit car in the outer one (they come from separate runs)."""
    tok = TOKENS[mode]
    colours = {"advised": tok["series1"], "drive at limit": tok["series2"]}
    cars = [_car(name, lg, colours.get(name, tok["series3"]), i)
            for i, (name, lg) in enumerate((k, v) for k, v in trips.items() if v is not None and v.t)]
    t0 = min(c["t"][0] for c in cars) - 5
    t1 = max(c["t"][-1] for c in cars) + 5
    sl = dict(stop_lines)
    return dict(
        road=dict(length=sc.corridor_length_m, lanes=sc.main_lanes, lane_w=LANE_W, cross_lanes=sc.cross_lanes,
                  cross_arm=sc.cross_arm_length_m, limit_kmh=round(sc.speed_limit_ms * 3.6)),
        junctions=[dict(id=ix.id, x=ix.x, stop=sl.get(ix.id, ix.x - 7.2),
                        timeline=signal_timeline(fc, ix.id, t0, t1, sc.timing.yellow_s)) for ix in sc.intersections],
        cars=cars, t0=t0, t1=t1,
        theme=dict(mode=mode, surface=tok["surface"], text=tok["text"], text2=tok["text2"],
                   muted=tok["muted"], grid=tok["grid"], axis=tok["axis"],
                   green=STATUS_GOOD, yellow=STATUS_WARNING, red=STATUS_CRITICAL),
    )


def _data_url(path: Path) -> str:
    return "data:text/javascript;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def replay3d_html(sc: Scenario, stop_lines: list[tuple[str, float]], fc: SignalForecaster,
                  trips: dict[str, TripLog], mode: str = "light") -> str:
    """Self-contained HTML page (three.js inlined) for st.iframe."""
    data = json.dumps(scene_data(sc, stop_lines, fc, trips, mode), separators=(",", ":"))
    data = data.replace("</", "<\\/")          # cannot close the <script> it sits in
    page = (STATIC / "replay3d.html").read_text(encoding="utf-8")
    return (page.replace("__THREE_URL__", _data_url(STATIC / "three" / "three.module.min.js"))
                .replace("__ORBIT_URL__", _data_url(STATIC / "three" / "OrbitControls.js"))
                .replace("__SCENE_DATA__", data))
