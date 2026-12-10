"""Ghost-car replay on real trajectories (M7, ADR-0021).

A real trip is replayed with a simulated "ghost" car in place of the real one. The ghost starts where and when
the real car entered the camera view, at its speed, and drives the real car's lateral path. Every 0.1 s (the
data's frame rate) it:
- finds its leader: the nearest real vehicle ahead (same direction) whose lateral position is within half a
  lane of the ghost's path, using the recorded positions and speeds;
- obeys the signals (a ReconstructedTimeline, or any object with is_green): a red is a stationary obstacle at
  the stop line, unless stopping would need more than `b_max` (then the ghost goes through, as on yellow);
- accelerates by the Intelligent Driver Model (IDM, Treiber et al. 2000) towards its desired speed: its own
  free speed `v0`, or the advised speed if lower when it gets advice (an AdvisoryController, ticked every
  ADVICE_DT s; compliance 1).

Limits, stated in ADR-0021: real traffic does not react to the ghost (vehicles behind it are ignored, nobody
fills a gap it leaves); the ghost does not change lanes or overtake; the real car itself is removed.

Coordinates: SB trips, y falls along the trip. Positions are vehicle fronts (NGSIM Local_Y), so a leader's rear
is at y_leader + length. The advisory works in corridor coordinates x = y_north - y (grows along the trip).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .analysis import stretch_metrics
from .energy import Powertrain

DT = 0.1           # s, the NGSIM frame interval
ADVICE_DT = 0.5    # s between advisory ticks
LATERAL_M = 1.8    # half a 12 ft lane: a vehicle this close to the ghost's path laterally is in its lane
LOOK_M = 150.0     # leaders further ahead than this are ignored (free road)
COOLNESS = 0.99    # ACC model coolness factor (Treiber & Kesting's recommended value)
A_MIN = 9.0        # m/s^2, physical braking limit


@dataclass(frozen=True)
class IDM:
    v0: float            # m/s, free (desired) speed
    a: float = 1.5       # m/s^2, maximum acceleration
    b: float = 1.5       # m/s^2, comfortable deceleration
    T: float = 1.2       # s, desired time headway
    s0: float = 2.0      # m, standstill gap
    b_max: float = 4.0   # m/s^2, the hardest braking for a red; above it the driver goes through

    def accel(self, v: float, v_des: float, gap: float | None, v_lead: float, a_lead: float = 0.0) -> float:
        """ACC variant of the IDM (Treiber & Kesting, Traffic Flow Dynamics, 2013, sec. 11.3): plain IDM plus the
        constant-acceleration heuristic, which keeps a driver calm when a faster car cuts in close ahead (plain
        IDM brakes violently then; real drivers do not). The free-road term is floored at -b, so a lower advised
        speed is reached by comfortable braking. Bounded to [-A_MIN, a]."""
        free = max(self.a * (1.0 - (v / max(v_des, 0.1)) ** 4), -self.b)
        if gap is None:
            return free
        s = max(gap, 0.1)
        v_lead = max(v_lead, 0.0)          # tracking noise gives smoothed speeds slightly below 0
        s_star = self.s0 + max(0.0, v * self.T + v * (v - v_lead) / (2.0 * math.sqrt(self.a * self.b)))
        a_idm = free - self.a * (s_star / s) ** 2
        al = min(a_lead, self.a)
        if v_lead * (v - v_lead) <= -2.0 * s * al:
            a_cah = v * v * al / max(v_lead * v_lead - 2.0 * s * al, 1e-6)
        else:
            a_cah = al - (max(v - v_lead, 0.0) ** 2) / (2.0 * s)
        a_cah = min(a_cah, self.a)         # the heuristic never asks for more than the maximum acceleration
        if a_idm >= a_cah:
            acc = a_idm
        else:
            acc = (1 - COOLNESS) * a_idm + COOLNESS * (a_cah + self.b * math.tanh((a_idm - a_cah) / self.b))
        return min(max(acc, -A_MIN), self.a)


class Traffic:
    """The recorded vehicles of one direction, indexed by frame (frame = round(t / DT))."""

    def __init__(self, df: pd.DataFrame, direction: int):
        sub = df[df.direction == direction]
        f = np.rint(sub.t.to_numpy() / DT).astype(np.int64)
        order = np.argsort(f, kind="stable")
        self.frame = f[order]
        self.trip = sub.trip.to_numpy()[order]
        self.y = sub.y.to_numpy()[order]
        self.x = sub.x.to_numpy()[order]
        self.length = sub.length.to_numpy()[order].astype(float)
        self.v = sub.vs.to_numpy()[order]
        self.acc = np.nan_to_num(sub.acc.to_numpy()[order])
        self.last_frame = int(self.frame.max())

    def at(self, frame: int) -> slice:
        return slice(int(np.searchsorted(self.frame, frame, "left")), int(np.searchsorted(self.frame, frame, "right")))

    def leader(self, frame: int, y: float, x_path: float, exclude: int) -> tuple[tuple | None, bool]:
        """((gap to the leader's rear in m, leader speed, leader acceleration) or None, overlap).
        The leader is the nearest vehicle in the ghost's lane whose rear is ahead of the ghost's front. A vehicle
        alongside (its rear behind the ghost's front: it changed into this lane next to the ghost, which in
        reality would have reacted) cannot be followed; it is ignored and reported as an overlap."""
        s = self.at(frame)
        ys, xs, rear = self.y[s], self.x[s], self.y[s] + self.length[s]
        lane = (ys < y) & (np.abs(xs - x_path) < LATERAL_M) & (self.trip[s] != exclude)
        overlap = bool((lane & (rear > y)).any())
        m = lane & (rear <= y) & (ys > y - LOOK_M)
        if not m.any():
            return None, overlap
        i = np.flatnonzero(m)[np.argmax(ys[m])]
        return (float(y - rear[i]), float(self.v[s][i]), float(self.acc[s][i])), overlap


@dataclass
class GhostRun:
    t: np.ndarray
    y: np.ndarray
    v: np.ndarray
    a: np.ndarray
    complete: bool          # reached y_end inside the recorded period
    overlaps: int           # frames with a recorded vehicle alongside in the ghost's lane (see Traffic.leader)
    red_passes: list        # (signal_id, s into the red) for stop lines crossed while not green: the ghost
                            # could not stop within b_max. Early in a reconstructed red this is likely yellow.


def lateral_path(trip_frames: pd.DataFrame):
    """The real car's lateral position as a function of y (the ghost drives the same path)."""
    g = trip_frames.sort_values("y")
    ys, xs = g.y.to_numpy(), g.x.to_numpy()
    return lambda y: float(np.interp(y, ys, xs))


def simulate(trip_frames: pd.DataFrame, traffic: Traffic, signals, stop_lines: list[tuple[str, float]],
             idm: IDM, y_end: float, controller=None, y_north: float = 0.0,
             platoon_gap_s: float | None = None) -> GhostRun:
    """Replay one real trip (its frames, SB) with a ghost. `stop_lines` are (signal_id, y) in travel order.
    `controller`: an AdvisoryController in corridor coordinates x = y_north - y, or None (no advice).
    `platoon_gap_s`: if set, advice is not followed while the ghost is in a platoon (time gap to its leader
    below this); it then drives as without advice (ADR-0023)."""
    g = trip_frames.sort_values("t")
    trip = int(g.trip.iloc[0])
    path = lateral_path(g)
    t, y, v = float(g.t.iloc[0]), float(g.y.iloc[0]), float(g.vs.iloc[0])
    frame = int(round(t / DT))
    v_des = idm.v0
    next_advice = t
    T, Y, V, A = [], [], [], []
    overlaps = 0
    red_passes: list[tuple[str, float]] = []
    complete = False
    while frame <= traffic.last_frame:
        lead, overlap = traffic.leader(frame, y, path(y), trip)
        if controller is not None and t >= next_advice - 1e-9:
            v_des = min(idm.v0, controller.tick(t, y_north - y, v))
            next_advice += ADVICE_DT
            if platoon_gap_s is not None and lead is not None and lead[0] < platoon_gap_s * max(v, 1.0):
                v_des = idm.v0
        overlaps += overlap
        acc = idm.accel(v, v_des, *lead) if lead is not None else idm.accel(v, v_des, None, 0.0)
        ahead = [(sid, yl) for sid, yl in stop_lines if yl < y]
        if ahead:
            sid, yl = ahead[0]
            d = y - yl
            if not signals.is_green(sid, t) and (v * v / (2 * max(d, 0.01)) <= idm.b_max or v < 0.5):
                acc = min(acc, idm.accel(v, v_des, d, 0.0))
        T.append(t), Y.append(y), V.append(v), A.append(acc)
        v_new = max(0.0, v + acc * DT)
        y_new = y - 0.5 * (v + v_new) * DT
        if ahead and y_new <= ahead[0][1] < y and not signals.is_green(ahead[0][0], t):
            since = signals.red_since(ahead[0][0], t) if hasattr(signals, "red_since") else None
            red_passes.append((ahead[0][0], float("nan") if since is None else round(since, 1)))
        t, y, v, frame = round(t + DT, 1), y_new, v_new, frame + 1
        if y <= y_end:
            T.append(t), Y.append(y), V.append(v), A.append(0.0)
            complete = True
            break
    return GhostRun(np.array(T), np.array(Y), np.array(V), np.array(A), complete, overlaps, red_passes)


def trip_metrics(t, y, v, a, y_from: float, y_to: float, pt: Powertrain, before_m: float = 10.0) -> dict | None:
    """Travel time from the first to the last stop line, stops from `before_m` ahead of the first (the rule
    used for real and simulated trips since ADR-0019), and fuel (or energy) over the same stretch from the
    planner's powertrain model integrated over the trajectory."""
    t, y, v, a = map(np.asarray, (t, y, v, a))
    x = -y                                         # grows along a SB trip
    m = stretch_metrics(t, x, v, -y_from, -y_to, before_m)
    if m is None:
        return None
    w = (x >= -y_from - before_m) & (x <= -y_to)
    dt = np.diff(t, append=t[-1])
    m["fuel_g"] = float(sum(pt.rate(float(vi), float(ai)) * float(di) for vi, ai, di in zip(v[w], a[w], dt[w])))
    return m


# ------------------------------------------------------------------ evaluation (pre-registered in ADR-0021)

SPLIT_S = 1019.8           # start of the second 15-minute file: trips starting before it are development, after
                           # it test (the same split as ADR-0019's consistency check)
UNKNOWN_AS = ("red", "green")   # every run twice: gaps nobody waited in counted as red, then as green (bounds)
CALIB_GRID = dict(v0_kmh=(40.0, 45.0, 50.0, 55.0, 60.0), a=(1.0, 1.5, 2.0), b=(1.0, 1.5, 2.0), T=(0.8, 1.2, 1.6))
S0_M = 2.0                 # standstill gap, not fitted (the usual IDM value)
YELLOW_S = 3.0             # red passes this soon after a reconstructed red starts are likely yellow
REALISM_GATE = dict(max_travel_mae_pct=20.0, max_stop_diff=0.15, max_fuel_diff_pct=10.0)
FORECASTERS = ("oracle", "plan")   # advice from the reconstructed timing (as with live SPaT) | the inferred plan


def calibration_score(ghost: pd.DataFrame, real: pd.DataFrame) -> float:
    """What the IDM fit minimises (development trips only): per-trip travel-time error relative to the real
    median, plus the error in mean stops relative to the real mean. Both frames indexed by trip."""
    j = ghost.join(real.add_suffix("_real"), how="inner")
    mae = (j.travel_time - j.travel_time_real).abs().mean() / j.travel_time_real.median()
    return float(mae + abs(j.stops.mean() - j.stops_real.mean()) / max(j.stops_real.mean(), 1e-9))


def realism(ghost: pd.DataFrame, real: pd.DataFrame) -> dict:
    """Unadvised ghost against what the real driver did on the same trips, and the gate (REALISM_GATE)."""
    j = ghost.join(real.add_suffix("_real"), how="inner")
    out = dict(n=int(len(j)),
               travel_time_real_median=float(j.travel_time_real.median()),
               travel_time_ghost_median=float(j.travel_time.median()),
               travel_time_mae_s=float((j.travel_time - j.travel_time_real).abs().mean()),
               stops_real=float(j.stops_real.mean()), stops_ghost=float(j.stops.mean()),
               fuel_real_g=float(j.fuel_g_real.mean()), fuel_ghost_g=float(j.fuel_g.mean()))
    out["travel_time_mae_pct"] = 100 * out["travel_time_mae_s"] / out["travel_time_real_median"]
    out["stop_diff"] = out["stops_ghost"] - out["stops_real"]
    out["fuel_diff_pct"] = 100 * (out["fuel_ghost_g"] - out["fuel_real_g"]) / out["fuel_real_g"]
    g = REALISM_GATE
    out["passes"] = bool(out["travel_time_mae_pct"] <= g["max_travel_mae_pct"]
                         and abs(out["stop_diff"]) <= g["max_stop_diff"]
                         and abs(out["fuel_diff_pct"]) <= g["max_fuel_diff_pct"])
    return out


def cluster_ci(d: np.ndarray, clusters: np.ndarray, reps: int = 2000, seed: int = 0) -> tuple[float, float]:
    """95% percentile bootstrap CI of the mean, resampling whole clusters (here: the signal cycle in which a
    trip entered). Trips of one cycle meet the same queues and the same leaders, so they are not independent."""
    d, clusters = np.asarray(d, float), np.asarray(clusters)
    keys, inv = np.unique(clusters, return_inverse=True)
    if len(keys) < 2:
        return float("nan"), float("nan")
    sums, counts = np.bincount(inv, weights=d), np.bincount(inv)
    rng = np.random.default_rng(seed)
    pick = rng.integers(0, len(keys), size=(reps, len(keys)))
    means = sums[pick].sum(axis=1) / counts[pick].sum(axis=1)
    return float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975))


def claims(effects: pd.DataFrame, treatments: int = len(UNKNOWN_AS)) -> dict:
    """The pre-registered reading of the test half (ADR-0021). For each forecaster: advice "reduces stops" only
    if advised minus unadvised stops has both intervals (trip bootstrap, cycle bootstrap) entirely below 0
    under both treatments of unknown gaps; "adds travel time" / "saves fuel" read the same way. Anything else
    is reported as "no clear effect". `effects` has columns forecaster, unknown_as, metric, delta_lo, delta_hi,
    delta_cyc_lo, delta_cyc_hi. `treatments`: how many signal treatments each claim must hold under (1 for
    recorded timing, ADR-0022)."""
    out = {}
    for fc, g in effects.groupby("forecaster"):
        def all_below(metric):
            r = g[g.metric == metric]
            return bool(len(r) == treatments and (r.delta_hi < 0).all() and (r.delta_cyc_hi < 0).all())

        def all_above(metric):
            r = g[g.metric == metric]
            return bool(len(r) == treatments and (r.delta_lo > 0).all() and (r.delta_cyc_lo > 0).all())
        out[fc] = dict(reduces_stops=all_below("stops"), adds_stops=all_above("stops"),
                       adds_travel_time=all_above("travel_time"), saves_travel_time=all_below("travel_time"),
                       saves_fuel=all_below("fuel_g"), adds_fuel=all_above("fuel_g"))
    return out


EFFECT_METRICS = ("stops", "travel_time", "fuel_g", "red_passes", "red_passes_after_yellow", "plans")


def effects(trips: pd.DataFrame, metrics: tuple[str, ...] = EFFECT_METRICS) -> pd.DataFrame:
    """Advised minus unadvised ghost on the same trip, per half, signal treatment and advice source: mean, and
    95% intervals by trip bootstrap and by signal-cycle bootstrap. `trips` has one row per ghost run with
    columns half, unknown_as, trip, advice, cycle and the metrics."""
    from .evaluation import bootstrap_ci
    keys = ["half", "unknown_as", "trip"]
    base = trips[trips.advice == "none"].set_index(keys)
    rows = []
    for (half, ua, adv), g in trips[trips.advice.isin(FORECASTERS)].groupby(["half", "unknown_as", "advice"]):
        j = g.set_index(keys).join(base[list(metrics) + ["cycle"]].add_suffix("_base"), how="inner")
        for m in metrics:
            d = (j[m] - j[f"{m}_base"]).to_numpy(float)
            lo, hi = bootstrap_ci(d)
            clo, chi = cluster_ci(d, j["cycle_base"].to_numpy())
            b = j[f"{m}_base"].mean()
            rows.append(dict(half=half, unknown_as=ua, forecaster=adv, metric=m, n=len(j), cycles=j.cycle_base.nunique(),
                             base=b, mean=j[m].mean(), delta=d.mean(), delta_lo=lo, delta_hi=hi, delta_cyc_lo=clo,
                             delta_cyc_hi=chi, delta_pct=100 * d.mean() / b if b else np.nan))
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ one place that sets up a Lankershim replay

@dataclass
class Replay:
    traffic: Traffic
    frames: dict                    # trip -> its SB frames
    stop_lines: list                # (signal_id, y) in travel order (I4, I3, I2, I1)
    y_north: float                  # corridor x = y_north - y for the advisory
    timeline: dict                  # signal_id -> list[ngsim.Interval] (reconstructed)
    trips: pd.DataFrame             # trip, t_enter, half ("dev" | "test"), cycle
    real: pd.DataFrame              # per trip: travel_time, stops, fuel_g of what the real driver did
    clearance: dict                 # queue model input, development half only
    plan_cycle: float
    plan: dict                      # signal_id -> InferredPhase, development half only

    @property
    def y_from(self) -> float:
        return self.stop_lines[0][1]

    @property
    def y_to(self) -> float:
        return self.stop_lines[-1][1]


def mirror_nb(df: pd.DataFrame) -> pd.DataFrame:
    """NB rows with y negated, so a NB trip runs towards smaller y like a SB one and the replay code (written for
    SB, ADR-0021) applies unchanged (ADR-0023). Fronts stay fronts: a NB rear at y - length becomes -y + length,
    i.e. y' + length, as for SB. Lateral x and speeds signed along travel (vs) are unchanged."""
    from . import ngsim as N
    out = df[df.direction == N.NB].copy()
    out["y"] = -out["y"]
    return out


def build_replay(df: pd.DataFrame, direction: int | None = None) -> Replay:
    """Everything one Lankershim replay needs. direction: SB (default; ADR-0021) or NB (ADR-0023: signals I2-I4,
    the NB stop line at I1 is at the edge of the camera view; trajectories mirrored by `mirror_nb`)."""
    from . import ngsim as N
    from .energy import ICE
    direction = N.SB if direction is None else direction
    lines = N.stop_lines(df)
    cr = N.crossings(df, lines)
    dir_lines = {k: v for k, v in lines.items() if k[1] == direction and k != (1, N.NB)}
    ct = N.corridor_trips(df, {k: v for k, v in lines.items() if k != (1, N.NB)}, cr)
    ids = ct[ct.direction == direction].trip.to_numpy()
    view = df[df.direction == N.SB] if direction == N.SB else mirror_nb(df)
    sgn = 1.0 if direction == N.SB else -1.0
    sub = view[view.trip.isin(ids)]
    frames = {int(k): g.sort_values("t") for k, g in sub.groupby("trip")}
    stop_lines = sorted([(N.signal_id(k), sgn * y) for (k, _), y in dir_lines.items()], key=lambda sl: -sl[1])
    sids = {sid for sid, _ in stop_lines}
    timeline = {sid: iv for sid, iv in N.reconstruct_timeline(df, cr, lines, direction).items() if sid in sids}
    cycle, plan = N.inferred_plan(df, cr, SPLIT_S)    # SB evidence; its cycle also clusters NB trips
    if direction != N.SB:
        plan = {}                             # no inferred-plan advice for NB (ADR-0023: recorded timing only)
    y_from, y_to = stop_lines[0][1], stop_lines[-1][1]
    trips, real = [], []
    for trip, g in frames.items():
        t_enter = float(g.t.iloc[0])
        trips.append(dict(trip=trip, t_enter=t_enter, half="dev" if t_enter < SPLIT_S else "test",
                          cycle=int(t_enter // cycle)))
        t, y = g.t.to_numpy(), g.y.to_numpy()
        m = trip_metrics(t, y, g.vs.to_numpy(), g.acc.fillna(0).to_numpy(), y_from, y_to, ICE)
        stops = stretch_metrics(t, -y, g.v.to_numpy(), -y_from, -y_to)      # raw speed, as in ADR-0019
        if m is not None and stops is not None:
            real.append(dict(trip=trip, travel_time=m["travel_time"], stops=stops["stops"], fuel_g=m["fuel_g"]))
    y_north = float(df[df.direction.isin(N.MAIN_DIRS)].y.max()) if direction == N.SB else float(view.y.max())
    return Replay(Traffic(view, direction), frames, stop_lines, y_north, timeline,
                  pd.DataFrame(trips).set_index("trip"), pd.DataFrame(real).set_index("trip"),
                  N.queue_clearance(cr, timeline, SPLIT_S, direction), cycle, plan)


def public_runs(runs: pd.DataFrame) -> pd.DataFrame:
    """Ghost runs as published: the NGSIM trip id becomes a run number (1, 2, ... in order of entry) and the entry
    time is dropped, so no row points back to one NGSIM vehicle. Half and signal cycle stay: the analysis pairs
    runs by trip and clusters them by cycle, and both still work on the run number."""
    order = runs.drop_duplicates("trip").sort_values(["t_enter", "trip"]).trip
    number = pd.Series(range(1, len(order) + 1), index=order.to_numpy())
    out = runs.assign(trip=runs.trip.map(number)).drop(columns="t_enter")
    return out.sort_values(["trip", "unknown_as", "advice"], kind="stable").reset_index(drop=True)


@dataclass(frozen=True)
class Variant:
    """Planner settings for the M8 diagnosis (ADR-0023). The default is the M7 reference planner."""
    margin_start_s: float = 1.0      # BandConfig margins (ADR-0006)
    margin_end_s: float = 2.0
    queue: bool = True               # wait for the learned queue clearance (ADR-0010)
    no_planned_stop: bool = False    # give no advice while the plan in force has the next signal red: the car
                                     # then drives as it would without advice (it may still stop for a real red)
    platoon_gap_s: float | None = None   # ignore advice while the time gap to the car ahead is below this
                                     # (gap / max(speed, 1 m/s)): in a platoon, follow the platoon


M7_PLANNER = Variant()


class NoPlannedStop:
    """Wraps an AdvisoryController: passes its advice through only while the plan in force has the next signal
    planned green. If the plan expects a stop at the next signal, the driver gets no advice (infinite speed, so
    the ghost's own free speed applies) instead of being slowed towards that stop."""

    def __init__(self, ctl):
        self.ctl = ctl

    @property
    def log(self):
        return self.ctl.log

    def tick(self, t: float, x: float, v: float) -> float:
        target = self.ctl.tick(t, x, v)
        nxt = self.ctl.first_ahead
        if nxt is not None and self.ctl.expected.get(nxt) is False:
            return float("inf")
        return target


def run_trip(rp: Replay, trip: int, idm: IDM, unknown_as: str, advice: str | None,
             variant: Variant = M7_PLANNER) -> dict | None:
    """One ghost run. advice: None (unadvised) | "oracle" | "plan" (see FORECASTERS). `variant`: planner
    settings (M7_PLANNER, the reference, unless stated)."""
    from .advisory import AdvisoryController
    from .energy import ICE
    from .optimizer.band import BandConfig
    from .optimizer.cost import PROFILES
    from .signals.fixed_time import MAIN_THROUGH, FixedTimeForecaster, FixedTimePlan
    from .signals.reconstructed import ReconstructedTimeline
    from .traffic.queue import QueueModel
    from .vehicle import VehicleParams
    signals = ReconstructedTimeline(rp.timeline, unknown_as)
    ctl = None
    if advice is not None:
        if advice == "oracle":
            fc = signals
        elif advice == "plan":
            fc = FixedTimeForecaster({(sid, MAIN_THROUGH): FixedTimePlan(rp.plan_cycle, p.green_start, p.green(rp.plan_cycle))
                                      for sid, p in rp.plan.items()})
        else:
            raise ValueError(f"unknown advice source {advice!r}")
        ctl = AdvisoryController([(sid, rp.y_north - y) for sid, y in rp.stop_lines], fc,
                                 BandConfig.for_limit(idm.v0, margin_start_s=variant.margin_start_s,
                                                      margin_end_s=variant.margin_end_s),
                                 VehicleParams(accel=idm.a, decel=idm.b), PROFILES["balanced"],
                                 QueueModel(dict(rp.clearance)) if variant.queue else QueueModel.none())
        if variant.no_planned_stop:
            ctl = NoPlannedStop(ctl)
    r = simulate(rp.frames[trip], rp.traffic, signals, rp.stop_lines, idm, y_end=rp.y_to - 12.0, controller=ctl,
                 y_north=rp.y_north, platoon_gap_s=variant.platoon_gap_s)
    m = trip_metrics(r.t, r.y, r.v, r.a, rp.y_from, rp.y_to, ICE)
    if m is None or not r.complete:
        return None
    late = [s for _, s in r.red_passes if not (s <= YELLOW_S)]
    head, queue = stop_positions(r, rp.stop_lines)
    return dict(trip=trip, unknown_as=unknown_as, advice=advice or "none", **m, stops_first_in_line=head,
                stops_in_queue=queue,
                red_passes=len(r.red_passes), red_passes_after_yellow=len(late), overlaps=r.overlaps,
                plans=0 if ctl is None else sum(1 for a in ctl.log if a.reason != "past last signal"))


# ------------------------------------------------------------------ M8 (ADR-0023): planner variants compared

M8_PLANNER = Variant(margin_start_s=0.0, margin_end_s=0.0, queue=False, no_planned_stop=True, platoon_gap_s=4.0)


def paired_effects(runs: pd.DataFrame, a: str, b: str, metrics: tuple[str, ...] = EFFECT_METRICS) -> pd.DataFrame:
    """Condition `a` minus condition `b` on the same trip (column `condition`), per half: mean, and 95% intervals
    by trip bootstrap and by signal-cycle bootstrap (as `effects`, which compares every advice source with no
    advice)."""
    from .evaluation import bootstrap_ci
    rows = []
    for half, g in runs.groupby("half"):
        ja = g[g.condition == a].set_index("trip")
        jb = g[g.condition == b].set_index("trip")
        j = ja[list(metrics)].join(jb[list(metrics) + ["cycle"]].add_suffix("_b"), how="inner")
        for m in metrics:
            d = (j[m] - j[f"{m}_b"]).to_numpy(float)
            lo, hi = bootstrap_ci(d)
            clo, chi = cluster_ci(d, j["cycle_b"].to_numpy())
            base = j[f"{m}_b"].mean()
            rows.append(dict(half=half, a=a, b=b, metric=m, n=len(j), cycles=j.cycle_b.nunique(), base=base,
                             mean=j[m].mean(), delta=d.mean(), delta_lo=lo, delta_hi=hi, delta_cyc_lo=clo,
                             delta_cyc_hi=chi, delta_pct=100 * d.mean() / base if base else np.nan))
    return pd.DataFrame(rows)


def read_claim(eff: pd.DataFrame, metric: str) -> str:
    """The ADR-0021 reading of one comparison: "lower" if both 95% intervals (trip, cycle) lie below 0, "higher"
    if both lie above, else "no clear effect"."""
    r = eff[eff.metric == metric]
    if len(r) != 1:
        raise ValueError(f"expected one row for {metric}, got {len(r)}")
    r = r.iloc[0]
    if r.delta_hi < 0 and r.delta_cyc_hi < 0:
        return "lower"
    if r.delta_lo > 0 and r.delta_cyc_lo > 0:
        return "higher"
    return "no clear effect"


def stop_positions(run: GhostRun, stop_lines: list[tuple[str, float]], before_m: float = 10.0,
                   head_m: float = 8.0) -> tuple[int, int]:
    """(first-in-line stops, stops in a queue) of one ghost run over the measured stretch. A stop is counted as in
    `stretch_metrics` (below STOP_SPEED, then above RESUME_SPEED before the next); it is first-in-line if the
    ghost stands within `head_m` of the next stop line (nobody between it and the line), else it is in a queue
    behind other cars. Only first-in-line stops can be avoided by speed advice."""
    from .sim.ego import RESUME_SPEED, STOP_SPEED
    y_from, y_to = stop_lines[0][1], stop_lines[-1][1]
    head = queue = 0
    stopped = False
    for y, v in zip(run.y, run.v):
        if y > y_from + before_m or y < y_to:
            continue
        if not stopped and v < STOP_SPEED:
            stopped = True
            ahead = [yl for _, yl in stop_lines if yl < y + 0.01]
            if ahead and y - ahead[0] < head_m:
                head += 1
            else:
                queue += 1
        elif stopped and v > RESUME_SPEED:
            stopped = False
    return head, queue
