"""ADR-0020 development check: the re-plan planner's lost-alignment check on the next signal only.

Runs, on both corridors and development seeds 1-5, the current check (whole horizon; the M5 reference and
realistic-driver cells, reused from the M5 cache) and the candidate (next signal only) with the perfect and the
realistic driver, plus drive at the limit. Writes results/m5/alignment/ (trips, effects, vs_current, manifest).

Usage: python scripts/m5_alignment.py [--workers 6]
"""
from __future__ import annotations

import argparse
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from greenwave.evaluation import (ALIGN_RULE, DEV_SEEDS, HIST_SEED, REFERENCE, SCENARIOS,  # noqa: E402
                                  alignment_cells, alignment_compare, alignment_decision, paired_effects, prepare)
from greenwave.manifest import write_manifest  # noqa: E402

OUT = ROOT / "results" / "m5" / "alignment"
CELLS = ROOT / "build" / "m5" / "cells"


def _work(cell):
    from greenwave.evaluation import run_cell
    t = time.time()
    pd.DataFrame(run_cell(cell, ROOT)).to_csv(CELLS / f"{cell.key}.csv", index=False)
    return cell.key, time.time() - t


def run(seeds, out: Path, workers: int, script: str, seed_label: str) -> pd.DataFrame:
    out.mkdir(parents=True, exist_ok=True)
    CELLS.mkdir(parents=True, exist_ok=True)
    for name in SCENARIOS:
        prepare(ROOT, name, REFERENCE["demand"])
    cells = alignment_cells(seeds)
    todo = [c for c in cells if not (CELLS / f"{c.key}.csv").exists()]
    print(f"{len(cells)} cells, {len(todo)} to run on {workers} workers", flush=True)
    t0 = time.time()
    with ProcessPoolExecutor(workers) as pool:
        for i, f in enumerate(as_completed([pool.submit(_work, c) for c in todo]), 1):
            key, dt = f.result()
            print(f"  [{i}/{len(todo)}] {key} ({dt:.0f}s)", flush=True)
    print(f"done in {time.time() - t0:.0f}s", flush=True)
    trips = pd.concat([pd.read_csv(CELLS / f"{c.key}.csv", dtype={"level": str}).assign(alignment=c.alignment)
                       for c in cells], ignore_index=True)
    trips.to_csv(out / "trips.csv", index=False)
    paired_effects(trips).round(4).to_csv(out / "effects.csv", index=False)
    vs = alignment_compare(trips).round(4)
    vs.to_csv(out / "vs_current.csv", index=False)
    write_manifest(out, ROOT, script, {"history": HIST_SEED, seed_label: list(seeds)},
                   {"reference": REFERENCE, "rule": ALIGN_RULE, "cells": len(cells),
                    "cells_simulated_this_run": len(todo), "workers": workers})
    pd.set_option("display.width", 220)
    print(vs[["scenario", "driver", "metric", "mean_a", "mean_b", "delta", "delta_lo", "delta_hi",
              "delta_seed_lo", "delta_seed_hi"]].round(3).to_string())
    return trips


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    trips = run(list(DEV_SEEDS), OUT, args.workers, __file__, "development")
    d = alignment_decision(trips)                      # what the rule would say here (development, not decisive)
    print("\nrule on development seeds (not decisive):", {k: v["passed"] for k, v in d["checks"].items()})


if __name__ == "__main__":
    main()
