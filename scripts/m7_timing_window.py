"""A picture of the signal timing at each Lankershim signal (ADR-0022): recorded reds, reconstructed reds and unknown
gaps, and what the vehicles did, over a few cycles of the test half. Aggregate counts only (cars crossing per 2 s,
cars standing at the line per second): no per-vehicle data is written. Uses the shifts in alignment.csv (fitted by
scripts/m7_recorded.py on the development half); nothing is fitted here.

Input: data/ngsim/lankershim/ (trajectories and the NGSIM package) and results/m7/recorded/alignment.csv.
Output: results/m7/recorded/timing_window.csv (signal, kind, start, end, value) and its manifest.

Usage: python scripts/m7_timing_window.py [--start 1100 --length 400]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from greenwave import ngsim as N  # noqa: E402
from greenwave.manifest import write_manifest  # noqa: E402
from greenwave.signals import recorded as R  # noqa: E402

DATA = ROOT / "data" / "ngsim" / "lankershim"
OUT = ROOT / "results" / "m7" / "recorded"
CROSS_BIN_S, STAND_BIN_S = 2.0, 1.0


def counts(t: np.ndarray, t0: float, t1: float, step: float) -> pd.DataFrame:
    edges = np.arange(t0, t1 + 1e-9, step)
    n, _ = np.histogram(t, edges)
    return pd.DataFrame(dict(start=edges[:-1], end=edges[1:], value=n))


def standing(w: pd.DataFrame, t0: float, t1: float, step: float) -> pd.DataFrame:
    """Distinct vehicles standing at the line in each bin."""
    w = w[(w.t >= t0) & (w.t < t1)]
    b = ((w.t - t0) // step).astype(int)
    n = w.groupby(b).trip.nunique().reindex(range(int((t1 - t0) / step)), fill_value=0)
    return pd.DataFrame(dict(start=t0 + step * n.index, end=t0 + step * (n.index + 1), value=n.to_numpy()))


def clip(ivs, t0, t1, kind):
    return [dict(kind=kind, start=max(i.start, t0), end=min(i.end, t1), value=np.nan)
            for i in ivs if i.end > t0 and i.start < t1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=float, default=1100.0)
    ap.add_argument("--length", type=float, default=400.0)
    args = ap.parse_args()
    t0, t1 = args.start, args.start + args.length
    import importlib.util
    spec = importlib.util.spec_from_file_location("m7_recorded", ROOT / "scripts" / "m7_recorded.py")
    m7r = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m7r)
    df = N.load(DATA / "raw" / "trajectories.csv", DATA / "cache" / "frames.parquet")
    lines = N.stop_lines(df)
    cr = N.crossings(df, lines)
    recon = N.reconstruct_timeline(df, cr, lines)
    al = pd.read_csv(OUT / "alignment.csv")
    fits = {r.signal: dict(shift=r.shift_s, anchor=r.anchor) for r in al.itertuples()}
    rec = R.recorded_timeline(m7r.rsm_cycles(), fits, t0 - 200, t1 + 200)
    rows = []
    for sid in R.CONTROLLERS:
        tc, tw = m7r.evidence(df, cr, lines, sid)
        k = int(sid[1:])
        w = N.waiting(df, lines[(k, N.SB)], k, N.SB)
        parts = [pd.DataFrame(clip(rec[sid], t0, t1, "recorded_red")),
                 pd.DataFrame(clip([i for i in recon[sid] if i.kind == "red"], t0, t1, "reconstructed_red")),
                 pd.DataFrame(clip([i for i in recon[sid] if i.kind == "unknown"], t0, t1, "unknown")),
                 counts(tc.to_numpy(), t0, t1, CROSS_BIN_S).assign(kind="crossings"),
                 standing(w, t0, t1, STAND_BIN_S).assign(kind="standing")]
        rows.append(pd.concat(parts, ignore_index=True).assign(signal=sid))
    out = pd.concat(rows, ignore_index=True)[["signal", "kind", "start", "end", "value"]]
    out.to_csv(OUT / "timing_window.csv", index=False)
    write_manifest(OUT, ROOT, __file__, {"bootstrap": 0},
                   {"window_s": [t0, t1], "cross_bin_s": CROSS_BIN_S, "stand_bin_s": STAND_BIN_S,
                    "shifts": fits, "source": "results/m7/recorded/alignment.csv"})
    print(out.groupby(["signal", "kind"]).size().unstack())


if __name__ == "__main__":
    main()
