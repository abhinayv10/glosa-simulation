"""Signal states reconstructed from trajectories (M7, ADR-0021): the stand-in for recorded timing.

The NGSIM Lankershim download has no signal timing, so each signal's red intervals are reconstructed from what
its vehicles did (ngsim.reconstruct_timeline): a gap in stop-line crossings while a car waited at the line is a
red. Gaps where nobody waited are "unknown"; `unknown_as` decides whether they count as red or green, and every
M7 result is run both ways as bounds. This is an estimate made by code, not recorded or hand-labelled timing.

One object serves two roles:
- the signals the ghost car obeys (`is_green`), and
- a forecaster that knows them exactly (`green_windows`), i.e. advice as with live SPaT (best case).
"""
from __future__ import annotations

from bisect import bisect_right

from .base import GreenWindow

FAR = 1e6   # s: green before the first red and after the last one is open-ended


class ReconstructedTimeline:
    def __init__(self, intervals: dict, unknown_as: str):
        if unknown_as not in ("red", "green"):
            raise ValueError(f"unknown_as must be 'red' or 'green', not {unknown_as!r}")
        self.unknown_as = unknown_as
        self.reds: dict[str, list[tuple[float, float]]] = {}
        for sid, ivs in intervals.items():
            reds = sorted((iv.start, iv.end) for iv in ivs if iv.kind == "red" or unknown_as == "red")
            merged: list[tuple[float, float]] = []
            for s, e in reds:
                if merged and s <= merged[-1][1]:
                    merged[-1] = (merged[-1][0], max(merged[-1][1], e))
                else:
                    merged.append((s, e))
            self.reds[sid] = merged
        self._starts = {sid: [s for s, _ in r] for sid, r in self.reds.items()}

    def is_green(self, signal_id: str, t: float) -> bool:
        i = bisect_right(self._starts[signal_id], t) - 1
        return i < 0 or t >= self.reds[signal_id][i][1]

    def red_since(self, signal_id: str, t: float) -> float | None:
        """Seconds since the current red began, or None when green."""
        i = bisect_right(self._starts[signal_id], t) - 1
        if i < 0 or t >= self.reds[signal_id][i][1]:
            return None
        return t - self.reds[signal_id][i][0]

    def green_windows(self, signal_id: str, movement: str, t_from: float, t_to: float) -> list[GreenWindow]:
        reds = self.reds[signal_id]
        bounds = [-FAR] + [x for r in reds for x in r] + [FAR]
        out = []
        for g0, g1 in zip(bounds[0::2], bounds[1::2]):     # greens lie between one red's end and the next start
            if g1 > t_from and g0 < t_to and g1 > g0:
                out.append(GreenWindow.exact(g0, g1))
        return out
