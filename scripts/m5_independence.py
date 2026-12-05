"""M5 check: do the test cars of one run change each other's results? (review fix F4, ADR-0016 addendum)

Every M5 run carries 51 test cars, 59 s apart, and consecutive cars do meet. This script re-runs the deployed
configuration and its drive-at-limit baseline with the cars split over two runs (even and odd departures, so
118 s apart) and compares each trip, and each paired effect, with the full run. It uses the M5 cell cache, so
the full runs are shared with scripts/m5_matrix.py.

Usage: python scripts/m5_independence.py [--seeds 5] [--workers 12]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from greenwave.evaluation import HIST_SEED, REFERENCE, SCENARIOS, SUBSETS, Cell, independence, prepare  # noqa: E402
from greenwave.manifest import write_manifest  # noqa: E402

OUT = ROOT / "results" / "m5" / "independence"
CELLS = ROOT / "build" / "m5" / "cells"
MEET_M = 100.0     # a test car "meets" the one ahead if it comes within this distance


def _work(cell):
    from greenwave.evaluation import run_cell
    t = time.time()
    pd.DataFrame(run_cell(cell, ROOT)).to_csv(CELLS / f"{cell.key}.csv", index=False)
    return cell.key, time.time() - t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=5, help="evaluation seeds 1..N")
    ap.add_argument("--workers", type=int, default=12)
    args = ap.parse_args()
    seeds = list(range(1, args.seeds + 1))
    OUT.mkdir(parents=True, exist_ok=True)
    CELLS.mkdir(parents=True, exist_ok=True)
    d = REFERENCE["demand"]
    for name in SCENARIOS:
        prepare(ROOT, name, d)

    cells = []
    for name in SCENARIOS:
        for seed in seeds:
            for subset in ("all",) + SUBSETS:
                cells.append(Cell(name, "baseline", d, seed, advised=False, demand=d, subset=subset))
                cells.append(Cell(name, "reference", "-", seed, subset=subset))
    todo = [c for c in cells if not (CELLS / f"{c.key}.csv").exists()]
    print(f"{len(cells)} cells, {len(todo)} to run on {args.workers} workers", flush=True)
    t0 = time.time()
    with ProcessPoolExecutor(args.workers) as pool:
        for i, f in enumerate(as_completed([pool.submit(_work, c) for c in todo]), 1):
            key, dt = f.result()
            print(f"  [{i}/{len(todo)}] {key} ({dt:.0f}s)", flush=True)
    print(f"done in {time.time() - t0:.0f}s", flush=True)

    trips = pd.concat([pd.read_csv(CELLS / f"{c.key}.csv", dtype={"level": str}).assign(subset=c.subset)
                       for c in cells], ignore_index=True)
    trips.to_csv(OUT / "trips.csv", index=False)
    full, split = trips[trips.subset == "all"], trips[trips.subset != "all"]
    res = independence(full, split)
    res.round(4).to_csv(OUT / "independence.csv", index=False)

    # how often consecutive test cars of one run come close (the reason for the check)
    meet = (trips.assign(meets=trips.min_gap_prev_m < MEET_M, ahead=trips.min_gap_prev_m < 0,
                         design=trips.subset.where(trips.subset == "all", "split"))
            .dropna(subset=["min_gap_prev_m"])
            .groupby(["scenario", "factor", "design"]).agg(pairs=("meets", "size"), meet_pct=("meets", "mean"),
                                                           later_car_ahead_pct=("ahead", "mean")))
    meet[["meet_pct", "later_car_ahead_pct"]] *= 100
    meet.round(1).to_csv(OUT / "meetings.csv")
    (OUT / "meta.json").write_text(json.dumps({"seeds": seeds, "cells": len(cells), "trips": len(trips),
                                               "meet_threshold_m": MEET_M}, indent=2))
    write_manifest(OUT, ROOT, __file__, {"history": HIST_SEED, "evaluation": seeds},
                   {"reference": REFERENCE, "subsets": ["all", *SUBSETS], "workers": args.workers,
                    "cells": len(cells), "cells_simulated_this_run": len(todo),
                    "cells_reused_from_cache": len(cells) - len(todo), "cache": "build/m5/cells"})

    pd.set_option("display.width", 200)
    print("\nConsecutive test cars within 100 m (%):\n", meet.round(1).to_string())
    print("\nSplit minus full (95% CI: trips | seeds):\n", res.round(3).to_string())


if __name__ == "__main__":
    main()
