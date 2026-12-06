"""M7 step 1 (ADR-0021): check the reconstructed signal states, and fit the ghost's car-following model to the real
drivers of the development half (trips entering before 08:45:00). Nothing from the test half is used.

Input: data/ngsim/lankershim/ (scripts/ngsim_download.py; NGSIM, US DOT FHWA, CC BY-SA 3.0).
Output: results/m7/calibration/
  reconstruction.json     reconstructed reds and unknown gaps per signal (counts, share of time)
  held_out_lane.csv       per lane and signal: crossings that fall inside reds reconstructed from the other lanes
  grid.csv                calibration score of every IDM setting (both treatments of unknown gaps)
  chosen.json             the setting with the lowest mean score, and its fit next to the real drivers
  manifest_m7_calibrate.json

Usage: python scripts/m7_calibrate.py [--workers 12]
"""
from __future__ import annotations

import argparse
import itertools
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from greenwave import ngsim as N  # noqa: E402
from greenwave.ghost import (CALIB_GRID, IDM, S0_M, UNKNOWN_AS, build_replay, calibration_score,  # noqa: E402
                             realism, run_trip)
from greenwave.manifest import write_manifest  # noqa: E402

DATA = ROOT / "data" / "ngsim" / "lankershim"
OUT = ROOT / "results" / "m7" / "calibration"
_RP = None


def _load():
    return N.load(DATA / "raw" / "trajectories.csv", DATA / "cache" / "frames.parquet")


def _init():
    global _RP
    _RP = build_replay(_load())


def _work(task):
    (v0, a, b, T), ua = task
    idm = IDM(v0=v0 / 3.6, a=a, b=b, T=T, s0=S0_M)
    dev = _RP.trips.index[_RP.trips.half == "dev"]
    rows = [run_trip(_RP, int(t), idm, ua, None) for t in dev]
    g = pd.DataFrame([r for r in rows if r]).set_index("trip")
    return dict(v0_kmh=v0, a=a, b=b, T=T, unknown_as=ua, n=len(g), failed=len(dev) - len(g),
                score=calibration_score(g, _RP.real), travel_time=g.travel_time.mean(), stops=g.stops.mean(),
                fuel_g=g.fuel_g.mean())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=12)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    df = _load()
    rp = build_replay(df)
    lines = N.stop_lines(df)
    cr = N.crossings(df, lines)
    span = float(df.t.max() - df.t.min())
    rec = {sid: dict(reds=sum(iv.kind == "red" for iv in ivs), unknown=sum(iv.kind == "unknown" for iv in ivs),
                     red_share=round(sum(iv.end - iv.start for iv in ivs if iv.kind == "red") / span, 3),
                     unknown_share=round(sum(iv.end - iv.start for iv in ivs if iv.kind == "unknown") / span, 3))
           for sid, ivs in rp.timeline.items()}
    (OUT / "reconstruction.json").write_text(json.dumps(rec, indent=2))
    hol = N.held_out_lane_check(df, cr, lines)
    hol.to_csv(OUT / "held_out_lane.csv", index=False)
    print(json.dumps(rec, indent=1))
    print(hol.groupby("signal")[["crossings", "in_red", "in_red_after_tolerance"]].sum(), flush=True)

    tasks = list(itertools.product(itertools.product(*CALIB_GRID.values()), UNKNOWN_AS))
    print(f"{len(tasks)} calibration runs on {args.workers} workers", flush=True)
    rows = []
    with ProcessPoolExecutor(args.workers, initializer=_init) as pool:
        for i, r in enumerate(pool.map(_work, tasks, chunksize=2), 1):
            rows.append(r)
            if i % 20 == 0:
                print(f"  {i}/{len(tasks)}", flush=True)
    grid = pd.DataFrame(rows)
    grid.to_csv(OUT / "grid.csv", index=False)
    mean = grid.groupby(list(CALIB_GRID)).score.mean().sort_values()
    best = dict(zip(CALIB_GRID, mean.index[0]))
    idm = IDM(v0=best["v0_kmh"] / 3.6, a=best["a"], b=best["b"], T=best["T"], s0=S0_M)
    dev = rp.trips.index[rp.trips.half == "dev"]
    fit = {}
    for ua in UNKNOWN_AS:
        g = pd.DataFrame([r for t in dev if (r := run_trip(rp, int(t), idm, ua, None))]).set_index("trip")
        fit[ua] = realism(g, rp.real)
    chosen = dict(idm=dict(best, s0=S0_M), mean_score=float(mean.iloc[0]),
                  next_best=[dict(zip(CALIB_GRID, k), score=float(s)) for k, s in mean.iloc[1:6].items()],
                  development_fit=fit, development_trips=int(len(dev)))
    (OUT / "chosen.json").write_text(json.dumps(chosen, indent=2, default=float))
    write_manifest(OUT, ROOT, __file__, {"bootstrap": 0},
                   {"grid": CALIB_GRID, "s0_m": S0_M, "unknown_as": UNKNOWN_AS, "split_s": 1019.8,
                    "recon_min_gap_s": N.RECON_MIN_GAP_S, "recon_min_green_s": N.RECON_MIN_GREEN_S,
                    "workers": args.workers})
    print(json.dumps(chosen, indent=1, default=float))


if __name__ == "__main__":
    main()
