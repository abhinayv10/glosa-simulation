"""Recorded signal timing for Lankershim Blvd (M7 part 2, ADR-0022): LADOT ATSAC Real-time Split Monitor reports
from the NGSIM supporting data, turned into the red intervals the ghost replay already uses.

An RSM line holds one signal cycle: a time stamp (local clock, 1 s), the cycle length and the green time each of
the 8 phases was served. The southbound through green of a cycle ends at a fixed point relative to the stamp
(`shift`, fitted per signal on the development half: `fit_shift`). The output is a list of `ngsim.Interval`
reds per signal, so `ReconstructedTimeline(recorded, "red")` serves as the signals the ghost obeys and as an
exact forecaster, and `ngsim.queue_clearance` works unchanged.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd

from ..ngsim import Interval

# Trajectory intersection -> (ATSAC controller, southbound through phase); ADR-0022
CONTROLLERS = {"I1": ("087", 2), "I2": ("088", 6), "I3": ("089", 2), "I4": ("090", 2)}
# Northbound through phase (ADR-0023): the opposite of the SB phase in the NEMA ring (2 <-> 6), as ADR-0022 read
# at 088 (phase 2 serves northbound). I1 is left out: its NB stop line is at the edge of the camera view.
CONTROLLERS_NB = {"I2": ("088", 2), "I3": ("089", 6), "I4": ("090", 6)}
T0_LOCAL_S = 8 * 3600 + 28 * 60 + 0.2   # trajectory t = 0 on the local clock (epoch 1118935680200 ms, PDT)
ANCHORS = ("end", "start")
SHIFT_GRID = np.arange(-150.0, 150.01, 0.5)
LATE_TOL_S = 3.0        # a crossing this soon after a green ends is on yellow, not a violation
STARTUP_S = 4.0         # standing at the line this soon after a green starts is the start-up delay
_LINE = re.compile(r"^(\d\d):(\d\d):(\d\d)\s+(.*)$")


def parse_rsm(text: str) -> pd.DataFrame:
    """Cycles of one RSM report: stamp (s since midnight), cycle (s), g1..g8 (green s per phase)."""
    rows = []
    for line in text.splitlines():
        m = _LINE.match(line)
        if not m:
            continue
        f = m.group(4).split()
        if len(f) != 11:                  # TP CYC OFS g1..g8 (the ST column is blank)
            continue
        h, mi, s = (int(x) for x in m.groups()[:3])
        rows.append(dict(stamp=h * 3600 + mi * 60 + s, cycle=int(f[1]), offset=int(f[2]),
                         **{f"g{i}": int(f[2 + i]) for i in range(1, 9)}))
    return pd.DataFrame(rows)


def load_rsm(folder: Path, controller: str, day: str = "061605") -> pd.DataFrame:
    return parse_rsm((folder / f"RSM{controller}-{day}.txt").read_text())


def greens(cycles: pd.DataFrame, phase: int, shift: float, anchor: str = "end",
           t0_local: float = T0_LOCAL_S) -> tuple[np.ndarray, np.ndarray]:
    """Start and end (trajectory time) of the phase's green in every cycle, sorted. anchor "end": the green ends
    at stamp + shift; "start": it starts there. A green as long as the cycle fills the whole cycle."""
    if anchor not in ANCHORS:
        raise ValueError(f"anchor must be one of {ANCHORS}")
    ref = cycles.stamp.to_numpy(float) + shift - t0_local
    g = cycles[f"g{phase}"].to_numpy(float)
    c = cycles.cycle.to_numpy(float)
    full = g >= c
    if anchor == "end":
        s = np.where(full, ref - c, ref - g)
    else:
        s = ref
    e = s + np.where(full, c, g)
    o = np.argsort(s)
    return s[o], e[o]


def reds(gs: np.ndarray, ge: np.ndarray, t_from: float, t_to: float) -> list[Interval]:
    """The gaps between greens that overlap [t_from, t_to], as red intervals."""
    out = []
    for a, b in zip(ge[:-1], gs[1:]):
        if b - a > 1e-6 and b > t_from and a < t_to:
            out.append(Interval(float(a), float(b), "red"))
    return out


def _locate(t: np.ndarray, gs: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    i = np.searchsorted(gs, t, "right") - 1
    return i >= 0, np.clip(i, 0, None)


def late_share(t_cross: np.ndarray, gs: np.ndarray, ge: np.ndarray, tol: float = LATE_TOL_S) -> float:
    """Share of crossings more than `tol` after the green before them ended (inside a red, past yellow)."""
    if len(t_cross) == 0:
        return float("nan")
    ok, i = _locate(t_cross, gs)
    return float(np.mean(ok & (t_cross > ge[i] + tol)))


def standing_in_green_share(t_wait: np.ndarray, gs: np.ndarray, ge: np.ndarray, startup: float = STARTUP_S) -> float:
    """Share of standing-at-the-line frames that fall more than `startup` into a green."""
    if len(t_wait) == 0:
        return float("nan")
    ok, i = _locate(t_wait, gs)
    return float(np.mean(ok & (t_wait > gs[i] + startup) & (t_wait <= ge[i])))


def red_share(gs: np.ndarray, ge: np.ndarray, t_from: float, t_to: float) -> float:
    green = np.clip(np.minimum(ge, t_to) - np.maximum(gs, t_from), 0, None).sum()
    return float(1 - green / (t_to - t_from))


def fit_shift(cycles: pd.DataFrame, phase: int, t_cross: np.ndarray, t_wait: np.ndarray,
              grid: np.ndarray = SHIFT_GRID, anchors: tuple[str, ...] = ANCHORS) -> dict:
    """Shift and anchor that minimise late crossings + standing in green (ADR-0022). Pass development data only.
    The score is flat over a few seconds (the yellow and start-up allowances absorb small shifts): the shift
    returned is the middle of the flat run that holds the minimum, not its first grid point."""
    best = None
    for anchor in anchors:
        scores = []
        for sh in grid:
            gs, ge = greens(cycles, phase, float(sh), anchor)
            scores.append(np.nan_to_num(late_share(t_cross, gs, ge)) + np.nan_to_num(standing_in_green_share(t_wait, gs, ge)))
        scores = np.array(scores)
        i = int(np.argmin(scores))
        if best is not None and scores[i] >= best["score"] - 1e-12:
            continue
        j = i
        while j + 1 < len(scores) and scores[j + 1] <= scores[i] + 1e-12:
            j += 1
        sh = float(grid[(i + j) // 2])
        gs, ge = greens(cycles, phase, sh, anchor)
        best = dict(shift=sh, anchor=anchor, score=float(scores[i]), flat_from=float(grid[i]), flat_to=float(grid[j]),
                    late=late_share(t_cross, gs, ge), standing=standing_in_green_share(t_wait, gs, ge))
    return best


def recorded_timeline(cycles: dict[str, pd.DataFrame], fits: dict[str, dict], t_from: float,
                      t_to: float, controllers: dict | None = None) -> dict[str, list[Interval]]:
    """Red intervals per signal from the RSM cycles and the fitted shifts (SB `CONTROLLERS` unless given)."""
    out = {}
    for sid, (_, phase) in (CONTROLLERS if controllers is None else controllers).items():
        gs, ge = greens(cycles[sid], phase, fits[sid]["shift"], fits[sid]["anchor"])
        out[sid] = reds(gs, ge, t_from, t_to)
    return out


def overlap_s(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> float:
    """Total time covered by both interval lists (each sorted and non-overlapping)."""
    tot, j = 0.0, 0
    for s, e in a:
        while j < len(b) and b[j][1] <= s:
            j += 1
        k = j
        while k < len(b) and b[k][0] < e:
            tot += max(0.0, min(e, b[k][1]) - max(s, b[k][0]))
            k += 1
    return tot
