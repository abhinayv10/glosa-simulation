"""Re-plan-aware planner (ADR-0018, review fix F8).

The constant-speed planner (band.py) scores each candidate as one cruise speed through every signal in the
horizon. The car never drives that: the controller re-plans each time it passes a signal (ADR-0007), so only the
speed up to the next signal is ever used. Far ahead, a constant speed that passes the next signal on green often
meets later reds, so stopping at the next signal looks cheaper than it is, and longer horizons give more stops
(review question 23).

Here a candidate speed applies to the first segment only. Its cost is that segment plus the best cost-to-go
after it, where every later segment has its own cruise speed, found by dynamic programming backwards over the
signals. The state at a signal is (time crossing it, speed crossing it), rounded to a grid (TIME_STEP_S,
SPEED_STEP) so that states reached by different speed sequences merge.

The DP only *proposes* each candidate's continuation (the later speeds). The candidate is then evaluated exactly
along that speed profile (band.evaluate_profile), and the constant-speed continuation is kept instead when it is
cheaper. So the rounding never makes a candidate look better than the exact model says, and for the same
first-segment speed the result is never worse than the constant-speed planner's.
"""
from __future__ import annotations

import numpy as np

from ..energy import Powertrain, segment_energy, stop_energy
from ..signals.base import SignalForecaster
from ..traffic.queue import QueueModel
from ..vehicle import VehicleParams
from .band import (BandConfig, SignalAhead, SpeedEvaluation, _speed_grid, _usable_start, evaluate_profile)
from .cost import CostWeights

TIME_STEP_S = 0.25          # state grid: crossing time
SPEED_STEP = 0.25           # state grid: crossing speed (m/s)
_RELEASE_SEARCH_S = 600     # as band._release_time


# ------------------------------------------------------------------ vectorised model (mirrors band.py / vehicle.py)

def arrival_time_vec(d: float, v0: np.ndarray, v: np.ndarray, p: VehicleParams) -> np.ndarray:
    """vehicle.arrival_time for arrays (d > 0, v > 0)."""
    v0, v = np.broadcast_arrays(np.asarray(v0, float), np.asarray(v, float))
    up = v > v0
    rate = np.where(up, p.accel, p.decel)
    d_change = np.abs(v * v - v0 * v0) / (2 * rate)
    full = np.abs(v - v0) / rate + (d - d_change) / v
    part_up = (-v0 + np.sqrt(v0 * v0 + 2 * rate * d)) / rate
    part_dn = (v0 - np.sqrt(np.maximum(v0 * v0 - 2 * rate * d, 0.0))) / rate
    t = np.where(d >= d_change, full, np.where(up, part_up, part_dn))
    return np.where(np.abs(v0 - v) <= 1e-6, d / v, t)


def speed_at_vec(d: float, v0: np.ndarray, v: np.ndarray, p: VehicleParams) -> np.ndarray:
    """vehicle.speed_at for arrays."""
    v0, v = np.broadcast_arrays(np.asarray(v0, float), np.asarray(v, float))
    up = v > v0
    rate = np.where(up, p.accel, p.decel)
    v_d = np.sqrt(np.maximum(v0 * v0 + np.where(up, 2.0, -2.0) * rate * d, 0.0))
    out = np.where(up, np.minimum(v_d, v), np.maximum(v_d, v))
    return np.where(np.abs(v0 - v) <= 1e-6, v, out)


def green_vec(windows, sig: SignalAhead, t: np.ndarray, cfg: BandConfig, queue: QueueModel | None) -> np.ndarray:
    """band._green_at for an array of arrival times (windows: every window that can matter, in order)."""
    g = np.zeros(t.shape, bool)
    for w in windows:
        g |= (t >= _usable_start(w, sig, cfg, queue)) & (t <= w.end - cfg.margin_end_s)
    return g


def release_vec(windows, sig: SignalAhead, t: np.ndarray, cfg: BandConfig, queue: QueueModel | None) -> np.ndarray:
    """band._release_time for an array of arrival times: the first window whose usable part has not ended,
    its expected start given it had not started by t (median of the later start samples), plus queue clearance."""
    clear = queue.clearance(sig.signal_id) if queue else 0.0
    rel = np.full(t.shape, np.nan)
    for w in windows:
        m = np.isnan(rel) & (t <= w.end - cfg.margin_end_s)
        if not m.any():
            continue
        tt = t[m]
        if w.start_samples is not None:
            s = np.asarray(w.start_samples, float)
            i = np.searchsorted(s, tt, side="left")          # first sample >= t
            n = len(s) - i
            lo, hi = np.minimum(i + (n - 1) // 2, len(s) - 1), np.minimum(i + n // 2, len(s) - 1)
            g = np.where(n > 0, (s[lo] + s[hi]) / 2, tt)
        else:
            g = np.full(tt.shape, w.start)
        rel[m] = np.maximum(g + clear, tt)
    if np.isnan(rel).any():
        raise RuntimeError(f"no green for {sig.signal_id} within the forecast windows")
    return rel


# ------------------------------------------------------------------ dynamic programme

class _Stage:
    """Exact transitions over one segment for many states at once: every state x every grid speed."""

    def __init__(self, sig, seg, U, fc, cfg, veh, weights, queue, pt):
        self.sig, self.seg, self.U = sig, seg, U
        self.fc, self.cfg, self.veh, self.weights, self.queue, self.pt = fc, cfg, veh, weights, queue, pt

    def __call__(self, t: np.ndarray, v: np.ndarray):
        """States (t, v) at the previous signal (1-D) -> (t_out, v_out, cost increment), each (len(t), len(U))."""
        sig, seg, U, veh, w, cfg, q = self.sig, self.seg, self.U, self.veh, self.weights, self.cfg, self.queue
        T, V = t[:, None], v[:, None]
        t_arr = T + arrival_time_vec(seg, V, U[None, :], veh)
        v_arr = speed_at_vec(seg, V, U[None, :], veh)
        wins = self.fc.green_windows(sig.signal_id, sig.movement, float(t_arr.min()) - 1,
                                     float(t_arr.max()) + _RELEASE_SEARCH_S)
        green = green_vec(wins, sig, t_arr, cfg, q)
        red = ~green
        t_stopped = t_arr + v_arr / (2 * veh.decel)
        t_dep = t_stopped.copy()
        if red.any():
            t_dep[red] = np.maximum(release_vec(wins, sig, t_arr[red], cfg, q) + veh.startup_lost_s, t_stopped[red])
        wait = np.where(green, 0.0, t_dep - t_stopped)
        t_out = np.where(green, t_arr, t_dep)
        v_out = np.where(green, v_arr, 0.0)
        inc = w.w_time * (t_out - T) + w.w_stop * red + w.w_wait * wait
        if self.pt is not None and w.w_energy:
            inc = inc + w.w_energy * _energy(self.pt, seg, v, U, v_arr, red, wait, veh)
        return t_out, v_out, inc


_KEY = 100_000      # state key = time bin * _KEY + speed bin (speed bins stay far below _KEY)


def _keys(t: np.ndarray, v: np.ndarray) -> np.ndarray:
    return np.round(t / TIME_STEP_S).astype(np.int64) * _KEY + np.round(v / SPEED_STEP).astype(np.int64)


def _lookup(keys: np.ndarray, togo: np.ndarray, t: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Cost-to-go of exact states from the grid: the state's own cell, else the nearest reached cell (time first,
    up to 4 cells away, then +/- one speed cell). Never-reached neighbourhoods get the layer's worst cost-to-go."""
    base = _keys(t, v)
    out = np.full(base.shape, np.nan)
    for dt in (0, -1, 1, -2, 2, -3, 3, -4, 4):
        for dv in (0, -1, 1):
            todo = np.isnan(out)
            if not todo.any():
                return out
            qk = base[todo] + dt * _KEY + dv
            i = np.minimum(np.searchsorted(keys, qk), len(keys) - 1)
            hit = keys[i] == qk
            vals = np.full(qk.shape, np.nan)
            vals[hit] = togo[i[hit]]
            out[todo] = vals
    return np.where(np.isnan(out), togo.max(), out)


def continuations(t0: float, v0: float, sigs: tuple[SignalAhead, ...], fc: SignalForecaster, cfg: BandConfig,
                  veh: VehicleParams, weights: CostWeights, queue: QueueModel | None = None,
                  pt: Powertrain | None = None) -> tuple[np.ndarray, list[tuple[float, ...]]]:
    """For every first-segment speed on the planner's grid: a re-planned speed profile over `sigs`.

    1. Forward over the signals from the current state, all grid speeds per segment, merging states on the
       (time, speed) grid. 2. Backward: cost-to-go of every grid state. 3. Rollout from the exact state reached
       by each first speed: at each later signal, try every speed *exactly* to the next signal and add the grid
       cost-to-go beyond it (the last choice is fully exact). Returns (grid speeds, profiles)."""
    U = np.array(_speed_grid(cfg))
    H = len(sigs)
    starts = [0.0] + [s.distance for s in sigs[:-1]]
    stages = [_Stage(sig, sig.distance - a, U, fc, cfg, veh, weights, queue, pt) for sig, a in zip(sigs, starts)]

    t, v = np.array([t0], float), np.array([v0], float)
    layers = []                       # per stage: (next-state index, cost increment, keys of the next states)
    for k, stage in enumerate(stages):
        t_out, v_out, inc = stage(t, v)
        if k < H - 1:
            keys, nxt = np.unique(_keys(t_out, v_out).ravel(), return_inverse=True)
            t, v = (keys // _KEY) * TIME_STEP_S, (keys % _KEY) * SPEED_STEP
            layers.append((nxt.reshape(inc.shape), inc, keys))
        else:
            layers.append((None, inc, None))
        if k == 0:
            first = (t_out[0], v_out[0])          # exact state after the first segment, per first speed

    togo = [None] * (H + 1)                       # togo[k]: cost-to-go of the states entering stage k
    for k in range(H - 1, -1, -1):
        nxt, inc, _ = layers[k]
        togo[k] = (inc if nxt is None else inc + togo[k + 1][nxt]).min(axis=1)

    speeds = [U.copy()]
    t, v = first
    rows = np.arange(len(U))
    for k in range(1, H):
        t_out, v_out, inc = stages[k](t, v)
        q = inc if k == H - 1 else inc + _lookup(layers[k][2], togo[k + 1], t_out, v_out)
        a = q.argmin(axis=1)
        speeds.append(U[a])
        t, v = t_out[rows, a], v_out[rows, a]
    profiles = [tuple(float(x) for x in col) for col in np.array(speeds).T]
    return U, profiles


def _energy(pt, seg, v, U, v_arr, red, wait, veh):
    """Energy of each transition (as band._rollout), computed once per distinct speed pair."""
    uv, inv = np.unique(np.round(v, 3), return_inverse=True)
    table = np.array([[segment_energy(pt, seg, a, b, veh) for b in U] for a in uv])
    e = table[inv]
    if red.any():
        va = np.round(v_arr[red], 2)
        uva, inva = np.unique(va, return_inverse=True)
        stop = np.array([stop_energy(pt, x, veh) for x in uva])[inva]
        e = e.copy()
        e[red] += stop + pt.idle(1.0) * np.maximum(wait[red], 0.0)
    return e


def replan_evaluations(t0: float, v0: float, sigs: tuple[SignalAhead, ...], fc: SignalForecaster,
                       cfg: BandConfig, veh: VehicleParams, weights: CostWeights,
                       queue: QueueModel | None = None, pt: Powertrain | None = None) -> list[SpeedEvaluation]:
    """One exact evaluation per first-segment speed: along the DP's continuation, or at constant speed if that
    is cheaper. Same order and grid as the constant-speed planner, so compute_plan builds bands the same way."""
    U, profiles = continuations(t0, v0, sigs, fc, cfg, veh, weights, queue, pt)
    out = []
    for u, prof in zip(U, profiles):
        const = evaluate_profile((u,) * len(sigs), t0, v0, sigs, fc, cfg, veh, weights, queue, pt)
        if prof == const.speeds:
            out.append(const)
            continue
        dp = evaluate_profile(prof, t0, v0, sigs, fc, cfg, veh, weights, queue, pt)
        out.append(dp if dp.cost < const.cost - 1e-9 else const)
    return out
