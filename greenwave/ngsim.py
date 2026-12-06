"""NGSIM Lankershim Boulevard trajectories: loading and driver-behaviour measures (ADR-0019).

Data: "Next Generation Simulation (NGSIM) Vehicle Trajectories and Supporting Data", US DOT FHWA,
doi:10.21949/1504477, CC BY-SA 3.0; Lankershim Blvd, Los Angeles, 16 June 2005, 08:28-09:00, 0.1 s frames,
about 500 m of arterial with four signals. Downloaded by scripts/ngsim_download.py to data/ (never committed).

What the data gives: every vehicle's position along the road (Local_Y, front centre, feet from the southern
boundary), speed, lane, and the intersection (Int_ID 1-4) or section (1-5) it is in. Signal timing is *not* in
the trajectory file (it is in separate LADOT reports that are not part of this download), so nothing here uses
green onset: every measure is defined from the trajectories alone.

Conventions: metres, seconds (t = 0 at the first record), m/s. NB (direction 2) drives towards larger y, SB
(direction 4) towards smaller y. Intersection k's stop line for a direction is where vehicles of that direction
enter its Int_ID area (median over vehicles whose approach was observed).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .sim.ego import RESUME_SPEED, STOP_SPEED, count_events
from .signals.probe_inferred import CROSS, HALT_SPEED, MAIN, StopLineEvent

FT = 0.3048
NB, SB, EB, WB = 2, 4, 1, 3
MAIN_DIRS = (NB, SB)
THROUGH, LEFT, RIGHT = 1, 2, 3
INTERSECTIONS = (1, 2, 3, 4)
LAUNCH_TO = 8.0         # m/s (29 km/h): launch and braking are timed between standstill and this speed
QUEUE_HEAD_M = 10.0     # a stopped vehicle within this distance of the stop line is first in its lane's queue
FREE_HEADWAY_S = 4.0    # time headway above which a vehicle is taken as unconstrained by its leader
MIN_CRUISE_S = 3.0      # shortest cruise episode used for free speed and speed keeping
V_START = 1.0           # m/s: launch starts / braking ends here (smoothed speed)
CRUISE_ACC = 0.3        # m/s^2: |acceleration| below this counts as cruising
SMOOTH_FRAMES = 11      # 1.1 s centred moving average for derived speed and acceleration


def signal_id(k: int) -> str:
    return f"I{k}"


def load(csv_path: Path, cache: Path | None = None) -> pd.DataFrame:
    """One row per vehicle per 0.1 s frame, with a `trip` key. Vehicle ids restart in the second 15-minute file,
    so a trip is (Vehicle_ID, Total_Frames), split again at any gap over 1 s."""
    if cache is not None and cache.exists():
        df = pd.read_parquet(cache)
        if "length" in df.columns:          # caches written before M7 lack vehicle length: rebuild those
            return df
    raw = pd.read_csv(csv_path)
    raw = raw.sort_values(["vehicle_id", "total_frames", "global_time"], kind="stable").reset_index(drop=True)
    gap = raw.groupby(["vehicle_id", "total_frames"]).global_time.diff().fillna(0) > 1000
    seg = gap.groupby([raw.vehicle_id, raw.total_frames]).cumsum()
    df = pd.DataFrame({
        "trip": raw.groupby([raw.vehicle_id, raw.total_frames, seg]).ngroup().astype(np.int32),
        "vehicle_id": raw.vehicle_id.astype(np.int32),
        "t": (raw.global_time - raw.global_time.min()) / 1000.0,
        "y": raw.local_y * FT, "x": raw.local_x * FT, "length": (raw.v_length * FT).astype(np.float32),
        "v": raw.v_vel * FT, "a": raw.v_acc * FT,
        "lane": raw.lane_id.astype(np.int16), "int_id": raw.int_id.astype(np.int8),
        "section": raw.section_id.astype(np.int8), "direction": raw.direction.astype(np.int8),
        "movement": raw.movement.astype(np.int8), "o_zone": raw.o_zone.astype(np.int16),
        "d_zone": raw.d_zone.astype(np.int16), "v_class": raw.v_class.astype(np.int8),
        # 9999.99 s means "stopped" in the source; any headway is undefined then
        "time_headway": raw.time_headway.where(raw.time_headway < 9999), "preceding": raw.preceding.astype(np.int32),
    })
    df = df.sort_values(["trip", "t"], kind="stable").reset_index(drop=True)
    df["vs"], df["acc"] = smoothed_kinematics(df)
    if cache is not None:
        cache.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(cache)
    return df


def smoothed_kinematics(df: pd.DataFrame, window: int = SMOOTH_FRAMES) -> tuple[np.ndarray, np.ndarray]:
    """Speed along the road and acceleration from positions smoothed with a centred moving average.
    The published speeds and accelerations are not used for rates: positions were partly hand-tracked and
    interpolated, so v_Vel has steps (5.6 -> 0.7 m/s within 1 s, then flat) and v_Acc is clipped at +-4.8 m/s^2.
    Speed is signed by direction of travel (along +y for NB, -y for SB; cross-street vehicles: |dy/dt|)."""
    g = df.groupby("trip", sort=False)
    ys = g.y.transform(lambda s: s.rolling(window, center=True, min_periods=1).mean()).to_numpy()
    t = df.t.to_numpy()
    same = (df.trip.to_numpy()[1:] == df.trip.to_numpy()[:-1])
    dy = np.full(len(df), np.nan)
    d = (ys[1:] - ys[:-1]) / np.maximum(t[1:] - t[:-1], 1e-9)
    dy[1:][same] = d[same]
    sgn = np.where(df.direction.to_numpy() == SB, -1.0, 1.0)
    vs = pd.Series(np.where(np.isin(df.direction.to_numpy(), MAIN_DIRS), sgn * dy, np.abs(dy)), index=df.index)
    vs = vs.groupby(df.trip).transform(lambda s: s.bfill().rolling(window, center=True, min_periods=1).mean())
    acc = vs.groupby(df.trip).diff() / df.t.groupby(df.trip).diff()
    acc = acc.groupby(df.trip).transform(lambda s: s.bfill().rolling(window, center=True, min_periods=1).mean())
    return vs.to_numpy(), acc.to_numpy()


def approach_section(k: int, direction: int) -> int:
    """The section a vehicle drives through before reaching intersection k (sections 1-5 run south to north)."""
    return k if direction == NB else k + 1


def stop_lines(df: pd.DataFrame, min_vehicles: int = 20) -> dict[tuple[int, int], float]:
    """(intersection, direction) -> stop-line y (m): the median position at which through vehicles of that
    direction enter the intersection, over vehicles seen on the approach just before. Pairs with fewer than
    `min_vehicles` such vehicles (the approach lies outside the camera view) are left out."""
    out = {}
    for d in MAIN_DIRS:
        s = df[(df.direction == d)]
        for k in INTERSECTIONS:
            sec = approach_section(k, d)
            prev = s.trip.shift() == s.trip
            entering = s[(s.int_id == k) & prev & (s.section.shift() == sec)]
            entering = entering[entering.movement == THROUGH]
            if entering.trip.nunique() >= min_vehicles:
                out[(k, d)] = round(float(entering.groupby("trip").y.first().median()), 2)
    return out


@dataclass(frozen=True)
class Crossing:
    trip: int
    k: int                     # intersection
    direction: int
    lane: int                  # lane just before the stop line
    movement: int              # movement made at this intersection
    t_cross: float             # interpolated time the front crossed the stop line
    stopped: bool              # dropped below STOP_SPEED on the approach section
    t_stop: float | None       # last moment it was stopped
    t_release: float | None    # first moment after that above HALT_SPEED (it starts to move)
    d_stop: float | None       # distance from the stop line where it last stood (m)


def crossings(df: pd.DataFrame, lines: dict[tuple[int, int], float]) -> pd.DataFrame:
    """Every crossing of a known stop line by a main-road vehicle, with what it did on the approach."""
    rows = []
    for d in MAIN_DIRS:
        sgn = 1.0 if d == NB else -1.0
        for (k, dd), y_line in lines.items():
            if dd != d:
                continue
            sec = approach_section(k, d)
            sub = df[(df.direction == d) & (((df.section == sec) & (df.int_id == 0)) | (df.int_id == k))]
            for trip, g in sub.groupby("trip", sort=False):
                s = sgn * (g.y.to_numpy() - y_line)          # < 0 upstream of the line, > 0 past it
                idx = np.nonzero((s[:-1] < 0) & (s[1:] >= 0))[0]
                if len(idx) == 0:
                    continue
                i = int(idx[0])
                t = g.t.to_numpy()
                v = g.v.to_numpy()
                frac = -s[i] / (s[i + 1] - s[i]) if s[i + 1] != s[i] else 1.0
                t_cross = float(t[i] + frac * (t[i + 1] - t[i]))
                appr = (g.int_id.to_numpy()[: i + 1] == 0)
                halted = np.nonzero(appr & (v[: i + 1] < STOP_SPEED))[0]
                t_stop = t_rel = d_stop = None
                if len(halted):
                    j = int(halted[-1])
                    moving = np.nonzero(v[j + 1: i + 2] > HALT_SPEED)[0]
                    t_stop, d_stop = float(t[j]), float(-s[j])
                    t_rel = float(t[j + 1 + moving[0]]) if len(moving) else t_cross
                mov = g.movement.to_numpy()[min(i + 1, len(g) - 1)]
                rows.append(Crossing(int(trip), k, d, int(g.lane.to_numpy()[i]), int(mov), round(t_cross, 2),
                                     bool(len(halted)), t_stop, t_rel, d_stop))
    return pd.DataFrame([r.__dict__ for r in rows])


def discharge(cr: pd.DataFrame, max_gap_s: float = 10.0) -> pd.DataFrame:
    """Queue discharge sequences per (intersection, direction, lane): consecutive through crossings by vehicles
    that had stopped on the approach, starting with a queue head (stopped within QUEUE_HEAD_M of the line).
    A sequence ends at a vehicle that did not stop, or a gap above `max_gap_s`. Returns one row per vehicle in a
    sequence: position (1 = head) and headway to the previous crossing (NaN for the head), and start delay:
    how long after its leader began to move it began to move (NaN for the head)."""
    out = []
    th = cr[(cr.movement == THROUGH) & cr.lane.between(1, 9)].sort_values("t_cross")
    for (k, d, lane), g in th.groupby(["k", "direction", "lane"]):
        seq: list[pd.Series] = []

        def flush():
            for p, r in enumerate(seq, start=1):
                prev = seq[p - 2] if p > 1 else None
                out.append(dict(k=k, direction=d, lane=lane, seq_start=seq[0].t_cross, position=p, trip=r.trip,
                                t_cross=r.t_cross, d_stop=r.d_stop,
                                headway=(r.t_cross - prev.t_cross) if prev is not None else np.nan,
                                start_delay=(r.t_release - prev.t_release) if prev is not None else np.nan))
            seq.clear()

        for _, r in g.iterrows():
            if seq and (not r.stopped or r.t_cross - seq[-1].t_cross > max_gap_s):
                flush()
            if r.stopped and (seq or (r.d_stop is not None and r.d_stop <= QUEUE_HEAD_M)):
                seq.append(r)
        flush()
    return pd.DataFrame(out)


def saturation_headway(dis: pd.DataFrame, from_position: int = 5) -> dict:
    """HCM-style saturation headway: crossings of the 5th queued vehicle onward (stable discharge)."""
    h = dis[(dis.position >= from_position)].headway.dropna()
    return dict(n=int(len(h)), median_s=float(h.median()) if len(h) else None,
                mean_s=float(h.mean()) if len(h) else None,
                flow_vphpl=float(3600 / h.mean()) if len(h) else None)


def _first_index(mask: np.ndarray) -> int | None:
    i = np.nonzero(mask)[0]
    return int(i[0]) if len(i) else None


def _heads(cr: pd.DataFrame) -> pd.DataFrame:
    return cr[cr.stopped & (cr.d_stop <= QUEUE_HEAD_M) & (cr.movement == THROUGH)]


def _monotone(v: np.ndarray, rising: bool, tol: float = 1.0) -> bool:
    """No stop-and-go inside a launch (or braking): speed never falls (rises) more than `tol` below (above)
    its running maximum (minimum)."""
    if rising:
        return bool(np.all(np.maximum.accumulate(v) - v <= tol))
    return bool(np.all(v - np.minimum.accumulate(v) <= tol))


def launches(df: pd.DataFrame, cr: pd.DataFrame, v_to: float = LAUNCH_TO) -> pd.DataFrame:
    """Queue heads starting from standstill: mean acceleration while the smoothed speed goes from V_START to
    `v_to`. Only heads, so no queued vehicle ahead constrains them. `clean` is False when the launch was
    interrupted (stop-and-go, e.g. a vehicle still in the junction ahead); report rates over clean ones."""
    heads = _heads(cr)
    by_trip = dict(tuple(df[df.trip.isin(heads.trip)].groupby("trip")))
    rows = []
    for r in heads.itertuples():
        g = by_trip[r.trip]
        t, vs = g.t.to_numpy(), g.vs.to_numpy()
        j = int(np.searchsorted(t, r.t_stop))
        i0 = _first_index(vs[j:] > V_START)
        if i0 is None:
            continue
        i0 += j
        i1 = _first_index(vs[i0:] >= v_to)
        if i1 is None:
            continue
        i1 += i0
        dt = t[i1] - t[i0]
        rows.append(dict(trip=r.trip, k=r.k, direction=r.direction, dt=dt, accel=(v_to - V_START) / max(dt, 1e-9),
                         peak_accel=float(np.nanmax(g.acc.to_numpy()[i0: i1 + 1])),
                         clean=_monotone(vs[i0: i1 + 1], rising=True)))
    return pd.DataFrame(rows)


def brakings(df: pd.DataFrame, cr: pd.DataFrame, v_from: float = LAUNCH_TO) -> pd.DataFrame:
    """Queue heads coming to a stop: mean deceleration while the smoothed speed falls from `v_from` to V_START,
    just before the stop. `clean` is False when the speed rose again on the way (an earlier slow-down)."""
    heads = _heads(cr)
    by_trip = dict(tuple(df[df.trip.isin(heads.trip)].groupby("trip")))
    rows = []
    for r in heads.itertuples():
        g = by_trip[r.trip]
        t, v, vs = g.t.to_numpy(), g.v.to_numpy(), g.vs.to_numpy()
        j = int(np.searchsorted(t, r.t_stop))
        while j > 0 and v[j - 1] < STOP_SPEED:            # back to the start of this standstill
            j -= 1
        fast = np.nonzero(vs[:j] >= v_from)[0]
        if not len(fast):
            continue
        i0 = int(fast[-1])
        i1 = _first_index(vs[i0:j + 1] <= V_START)
        if i1 is None:
            continue
        i1 += i0
        dt = t[i1] - t[i0]
        rows.append(dict(trip=r.trip, k=r.k, direction=r.direction, dt=dt, decel=(v_from - V_START) / max(dt, 1e-9),
                         peak_decel=float(-np.nanmin(g.acc.to_numpy()[i0: i1 + 1])),
                         clean=_monotone(vs[i0: i1 + 1], rising=False)))
    return pd.DataFrame(rows)


def cruise_episodes(df: pd.DataFrame, min_s: float = MIN_CRUISE_S) -> pd.DataFrame:
    """Unconstrained cruising: main-road through traffic mid-block (no intersection), time headway above
    FREE_HEADWAY_S or no leader, smoothed speed above 5 m/s with |acceleration| < CRUISE_ACC, for at least
    `min_s`. One row per episode: mean speed and the standard deviation of speed within it."""
    m = (df.direction.isin(MAIN_DIRS) & (df.int_id == 0) & (df.movement == THROUGH) & df.lane.between(1, 9)
         & ((df.preceding == 0) | (df.time_headway > FREE_HEADWAY_S)) & (df.vs > 5.0) & (df.acc.abs() < CRUISE_ACC))
    run = (m != m.shift()) | (df.trip != df.trip.shift()) | (df.section != df.section.shift())
    ep = run.cumsum()[m]
    g = df[m].groupby(ep)
    out = pd.DataFrame({"trip": g.trip.first(), "direction": g.direction.first(), "section": g.section.first(),
                        "duration": g.t.last() - g.t.first(), "v_mean": g.vs.mean(), "v_sd": g.vs.std()})
    return out[out.duration >= min_s].reset_index(drop=True)


def driver_offsets(ep: pd.DataFrame) -> pd.Series:
    """Each driver's persistent speed offset: their duration-weighted cruise speed minus the median for the
    same section and direction (so road layout does not count as driver variation). m/s, one value per trip."""
    ref = ep.groupby(["direction", "section"]).v_mean.transform("median")
    ep = ep.assign(dev=ep.v_mean - ref)
    return ep.groupby("trip").apply(lambda g: np.average(g.dev, weights=g.duration), include_groups=False)


def corridor_trips(df: pd.DataFrame, lines: dict[tuple[int, int], float], cr: pd.DataFrame) -> pd.DataFrame:
    """Main-road through trips that crossed every observed stop line of their direction. Stops are counted
    with the simulation's rule (below STOP_SPEED, re-armed above RESUME_SPEED) between the first and last
    stop-line crossing, so the numbers are comparable with simulated trips over the same stretch."""
    rows = []
    for d in MAIN_DIRS:
        ks = sorted(k for (k, dd) in lines if dd == d)
        c = cr[(cr.direction == d) & (cr.movement == THROUGH) & cr.k.isin(ks)]
        full = c.groupby("trip").k.nunique()
        trips = full[full == len(ks)].index
        cc = c[c.trip.isin(trips)].set_index(["trip", "k"]).t_cross
        sub = df[df.trip.isin(trips)]
        for trip, g in sub.groupby("trip"):
            t0, t1 = sorted((cc[(trip, ks[0])], cc[(trip, ks[-1])]))
            w = g[(g.t >= t0) & (g.t <= t1)]
            # stops before the first line count as the first signal's; take the approach to the first line too
            appr = g[(g.t < t0) & (g.int_id == 0)]
            v = np.concatenate([[RESUME_SPEED + 1], appr.v.to_numpy(), w.v.to_numpy()])
            rows.append(dict(trip=int(trip), direction=d, first=ks[0], last=ks[-1], travel_time=t1 - t0,
                             stops=count_events(list(v), STOP_SPEED, RESUME_SPEED)))
    return pd.DataFrame(rows)


def m4_events(df: pd.DataFrame, cr: pd.DataFrame) -> dict[str, list[StopLineEvent]]:
    """Green evidence per signal in the form the probe inference (M4, ADR-0015) uses.
    main: Lankershim through crossings (and queue releases), both directions.
    cross: vehicles that came from a cross street (EB/WB) entering the intersection, except right turns (legal
    on red in California, so not evidence of green)."""
    ev: dict[str, list[StopLineEvent]] = {signal_id(k): [] for k in INTERSECTIONS}
    for r in cr[cr.movement == THROUGH].itertuples():
        ev[signal_id(r.k)].append(StopLineEvent(signal_id(r.k), MAIN, r.t_cross, bool(r.stopped),
                                                r.t_release if r.stopped else None))
    # only vehicles that came from a cross street: a Lankershim vehicle turning off is EB/WB afterwards too
    from_side = df.groupby("trip").direction.transform("first").isin((EB, WB))
    side = df[from_side & df.direction.isin((EB, WB)) & (df.int_id > 0)]
    prev_out = (side.trip.shift() != side.trip) | (side.int_id.shift() != side.int_id)
    first = side[prev_out & (side.movement != RIGHT)]
    for r in first.drop_duplicates(["trip", "int_id"]).itertuples():
        ev[signal_id(r.int_id)].append(StopLineEvent(signal_id(r.int_id), CROSS, float(r.t), False, None))
    return ev


def split_events(ev: dict[str, list[StopLineEvent]], t_split: float) -> tuple[dict, dict]:
    a = {k: [e for e in v if e.t_cross < t_split] for k, v in ev.items()}
    b = {k: [e for e in v if e.t_cross >= t_split] for k, v in ev.items()}
    return a, b


def red_hits(phase, cycle: float, samples: np.ndarray) -> float:
    """Share of main-road green samples that fall in the predicted main red (cycle minus predicted green)."""
    s = (np.asarray(samples) - phase.green_start) % cycle
    return float(np.mean(s > phase.green(cycle)))


def timing_consistency(ev: dict[str, list[StopLineEvent]], t_split: float, intergreen_s: float = 5.0) -> dict:
    """The official signal timing is not in the trajectory download, so inferred timing cannot be scored
    against the truth. This is the check that is possible: infer the timing from the first part of the data
    and predict the rest. A main-road vehicle crossing (or leaving a queue) inside the predicted red is a
    miss. If the timing were wrong, misses would approach the red share of the cycle (chance)."""
    from .signals.probe_inferred import estimate_cycle, infer_phases
    a, b = split_events(ev, t_split)
    c_a, c_b = estimate_cycle(a), estimate_cycle(b)
    ph = infer_phases(a, c_a, intergreen_s)
    out = {"cycle_first_s": round(c_a, 2), "cycle_second_s": round(c_b, 2), "t_split_s": t_split, "signals": {}}
    for sid, p in ph.items():
        s = np.array([x for e in b[sid] if e.movement == MAIN for x in e.green_samples()])
        if len(s) == 0:
            continue
        out["signals"][sid] = dict(n_test=int(len(s)), predicted_red_share=round(1 - p.green(c_a) / c_a, 3),
                                   test_samples_in_predicted_red=round(red_hits(p, c_a, s), 3),
                                   green_end_from=p.end_source, n_cross_train=p.n_cross)
    return out


# ------------------------------------------------------------------ stage 2: a SUMO corridor from the data

LEAD_IN_M = 300.0       # added road before the first signal so advice has room to act (not in the data)
LEAD_OUT_M = 200.0      # added road after the last signal
INTERGREEN = dict(yellow_s=3.0, all_red_s=2.0)   # standard values, the 5 s M4 assumes; not observed
CROSS_MIN_GREEN_S = 5.0                          # the scenario format's floor for cross-street green


def flows_vph(cr: pd.DataFrame, span_s: float) -> dict[tuple[int, int], int]:
    """Through vehicles per hour across each stop line."""
    th = cr[cr.movement == THROUGH]
    return {(int(k), int(d)): int(round(len(g) / span_s * 3600)) for (k, d), g in th.groupby(["k", "direction"])}


def corridor_x(y: float, north_end_m: float, lead_in_m: float = LEAD_IN_M) -> float:
    """SB Lankershim as the simulation's eastbound arterial: x grows southwards from `lead_in_m` north of the
    study area's northern edge."""
    return round(north_end_m + lead_in_m - y, 1)


def lankershim_scenario(inputs: dict) -> dict:
    """Scenario YAML structure for scenarios/corridor_lankershim.yaml from the stage-1 outputs (`inputs` is
    summary.json["scenario_inputs"]). Test cars drive SB, the direction observed through all four signals."""
    c = inputs["cycle_s"]
    max_green = c - 2 * (INTERGREEN["yellow_s"] + INTERGREEN["all_red_s"]) - CROSS_MIN_GREEN_S
    north = inputs["north_end_m"]
    ixs = []
    for s in sorted(inputs["signals_sb"], key=lambda s: -s["stop_line_y_m"]):     # north to south = x ascending
        ixs.append({"id": s["signal"], "x": corridor_x(s["stop_line_y_m"], north),
                    "main_green_s": round(min(s["main_green_s"], max_green), 1),
                    "offset_s": round(s["green_start_phase_s"], 1)})
    return {
        "name": "corridor_lankershim",
        "speed_limit_kmh": inputs["speed_limit_kmh"], "cross_speed_limit_kmh": 40,
        "main_lanes": inputs["main_lanes"], "cross_lanes": 1, "cross_arm_length_m": 150,
        "corridor_length_m": round(north + LEAD_IN_M + LEAD_OUT_M, 1),
        "signal_timing": {"control": "fixed", "cycle_s": c, **INTERGREEN,
                          "progression_speed_kmh": inputs["speed_limit_kmh"]},   # unused: offsets are given
        "intersections": ixs,
        "demand": {"main_eb": inputs["flow_sb_vph"], "main_wb": inputs["flow_nb_vph"],
                   "cross_each": inputs["cross_each_vph"]},
    }


# ------------------------------------------------------------------ M7: signal states reconstructed from the data

RECON_MIN_GAP_S = 8.0     # a gap this long with no through crossing in any lane may be a red
RECON_MIN_GREEN_S = 10.0  # a main-road green shorter than this is not credible: the reds either side are one red


@dataclass(frozen=True)
class Interval:
    start: float
    end: float
    kind: str              # "red": a car waited at the stop line during it | "unknown": nobody did


def waiting(df: pd.DataFrame, y_line: float, k: int, direction: int = SB) -> pd.DataFrame:
    """Frames of through vehicles standing (below STOP_SPEED) within QUEUE_HEAD_M upstream of a stop line:
    the evidence that the signal was red then. Columns t, trip; sorted by t."""
    dist = (df.y - y_line) if direction == SB else (y_line - df.y)
    m = ((df.direction == direction) & (df.int_id == 0) & (df.section == approach_section(k, direction))
         & df.lane.between(1, 9) & (df.movement == THROUGH) & dist.between(0, QUEUE_HEAD_M) & (df.v < STOP_SPEED))
    return df.loc[m, ["t", "trip"]].sort_values("t").reset_index(drop=True)


def reconstruct_signal(t_cross: np.ndarray, wait: pd.DataFrame, t_from: float, t_to: float,
                       min_gap_s: float = RECON_MIN_GAP_S, min_green_s: float = RECON_MIN_GREEN_S) -> list[Interval]:
    """Red intervals of one signal for one direction from what its vehicles did (no timing data is used).

    Every gap of at least `min_gap_s` between consecutive through crossings (all lanes) is a possible red. It is
    a red if a vehicle stood at the stop line during it: the red runs from the last crossing before the gap
    (the earliest it can have started: the true red, after yellow, starts at or after it, so a car arriving a
    few seconds later may still have had yellow) to the moment the first waiting vehicle starts to move (its
    last standing frame; the true green starts up to a reaction time earlier). A gap with
    nobody waiting is "unknown": a red without arrivals, or a green without traffic (e.g. starved by the signal
    upstream). Reds separated by less than `min_green_s` of green are merged (a car crossing late on yellow)."""
    tc = np.sort(np.asarray(t_cross, dtype=float))
    edges = np.concatenate([[t_from], tc[(tc > t_from) & (tc < t_to)], [t_to]])
    tw, trip = wait.t.to_numpy(), wait.trip.to_numpy()
    out: list[Interval] = []
    for a, b in zip(edges[:-1], edges[1:]):
        if b - a < min_gap_s:
            continue
        i0, i1 = np.searchsorted(tw, a, "right"), np.searchsorted(tw, b, "left")
        if i1 > i0:
            last = pd.Series(tw[i0:i1]).groupby(trip[i0:i1]).max()      # each waiting car's last standing frame
            iv = Interval(float(a), float(last.min()), "red")
        else:
            iv = Interval(float(a), float(b), "unknown")
        if out and iv.kind == "red" and out[-1].kind == "red" and iv.start - out[-1].end < min_green_s:
            out[-1] = Interval(out[-1].start, iv.end, "red")
        else:
            out.append(iv)
    return out


def reconstruct_timeline(df: pd.DataFrame, cr: pd.DataFrame, lines: dict[tuple[int, int], float],
                         direction: int = SB, lanes: set[int] | None = None) -> dict[str, list[Interval]]:
    """reconstruct_signal for every signal with a known stop line in `direction`. `lanes` restricts the
    evidence (crossings and waiting cars) to those lanes; used to test the reconstruction on a held-out lane."""
    t_from, t_to = float(df.t.min()), float(df.t.max())
    c = cr[(cr.direction == direction) & (cr.movement == THROUGH)]
    out = {}
    for (k, d), y_line in sorted(lines.items()):
        if d != direction:
            continue
        ck = c[c.k == k]
        w = waiting(df, y_line, k, direction)
        if lanes is not None:
            ck = ck[ck.lane.isin(lanes)]
            lane_of = df.loc[df.trip.isin(w.trip.unique()) & (df.int_id == 0)].groupby("trip").lane.last()
            w = w[w.trip.map(lane_of).isin(lanes)]
        out[signal_id(k)] = reconstruct_signal(ck.t_cross.to_numpy(), w, t_from, t_to)
    return out


def held_out_lane_check(df: pd.DataFrame, cr: pd.DataFrame, lines: dict[tuple[int, int], float],
                        direction: int = SB, tolerance_s: float = 3.0) -> pd.DataFrame:
    """How well the reconstruction predicts a lane it did not see: for each through lane, reconstruct from the
    other lanes and count that lane's through crossings that fall inside a reconstructed red. Crossings within
    `tolerance_s` after a red's start are counted separately (the red start is only an upper bound: the last
    crossing in the other lanes, so a car in this lane may legitimately cross a few seconds later on yellow)."""
    c = cr[(cr.direction == direction) & (cr.movement == THROUGH)]
    lanes = sorted(int(x) for x in c.lane.unique() if 1 <= x <= 9 and (c.lane == x).sum() >= 50)
    rows = []
    for lane in lanes:
        tl = reconstruct_timeline(df, cr, lines, direction, lanes=set(lanes) - {lane})
        for sid, ivs in tl.items():
            t = c[(c.k == int(sid[1:])) & (c.lane == lane)].t_cross.to_numpy()
            reds = [iv for iv in ivs if iv.kind == "red"]
            inside = np.zeros(len(t), bool)
            late = np.zeros(len(t), bool)
            for iv in reds:
                m = (t > iv.start) & (t < iv.end)
                late |= m & (t <= iv.start + tolerance_s)
                inside |= m
            red_time = sum(iv.end - iv.start for iv in reds)
            rows.append(dict(lane=lane, signal=sid, crossings=int(len(t)), in_red=int(inside.sum()),
                             in_red_after_tolerance=int((inside & ~late).sum()),
                             red_share_of_time=round(red_time / float(df.t.max() - df.t.min()), 3)))
    return pd.DataFrame(rows)


def queue_clearance(cr: pd.DataFrame, timeline: dict[str, list[Interval]], t_to: float, direction: int = SB,
                    quantile: float = 0.8, max_s: float = 60.0) -> dict[str, float]:
    """The queue model's input (ADR-0010) from data: per signal, how long after a reconstructed red ends the
    last vehicle that had stopped crosses the line (the queue has cleared), `quantile` over the reds that end
    before `t_to` (so it can be learned from the development half only)."""
    c = cr[(cr.direction == direction) & (cr.movement == THROUGH)].sort_values("t_cross")
    out = {}
    for sid, ivs in timeline.items():
        ck = c[c.k == int(sid[1:])]
        tc, stopped = ck.t_cross.to_numpy(), ck.stopped.to_numpy()
        vals = []
        for iv in ivs:
            if iv.kind != "red" or iv.end >= t_to:
                continue
            i = np.searchsorted(tc, iv.end)
            j = i
            while j < len(tc) and stopped[j] and tc[j] - iv.end <= max_s:
                j += 1
            if j > i:
                vals.append(tc[j - 1] - iv.end)
        out[sid] = float(np.quantile(vals, quantile)) if vals else 0.0
    return out


def inferred_plan(df: pd.DataFrame, cr: pd.DataFrame, t_to: float, direction: int = SB, intergreen_s: float = 5.0,
                  min_cross_samples: int = 50):
    """The M6 fixed plan (ADR-0019), inferred from evidence before `t_to` only: the advice a system without live
    timing could give. Returns (cycle_s, {signal_id: InferredPhase})."""
    from .signals.probe_inferred import estimate_cycle, infer_phases
    ev = m4_events(df[df.t < t_to], cr[(cr.direction == direction) & (cr.t_cross < t_to)])
    cycle = round(estimate_cycle(ev), 1)
    ph = infer_phases(ev, cycle, intergreen_s)
    main_only = infer_phases({k: [e for e in v if e.movement == "main"] for k, v in ev.items()}, cycle, intergreen_s)
    return cycle, {k: (p if p.n_cross >= min_cross_samples else main_only[k]) for k, p in ph.items()}
