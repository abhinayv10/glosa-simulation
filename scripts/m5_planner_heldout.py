"""M5 planner held-out check (ADR-0018, review fix F8): decide the planner on a second set of unused seeds.

Runs the drive-at-limit baseline, the constant planner at horizon 3 (current) and the re-plan planner at
horizon 4 (candidate) on both corridors for the held-out seeds 2001-2010, and applies the rule written in
ADR-0018 before this run.

Usage: python scripts/m5_planner_heldout.py [--workers 12]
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

from greenwave.evaluation import (HIST_SEED, PLANNER_HELDOUT_SEEDS, PLANNER_RULE, REFERENCE, SCENARIOS,  # noqa: E402
                                  compare, paired_effects, planner_decision, planner_heldout_cells, prepare)
from greenwave.manifest import write_manifest  # noqa: E402

OUT = ROOT / "results" / "m5" / "planner_heldout"
CELLS = ROOT / "build" / "m5" / "cells"


def _work(cell):
    from greenwave.evaluation import run_cell
    t = time.time()
    pd.DataFrame(run_cell(cell, ROOT)).to_csv(CELLS / f"{cell.key}.csv", index=False)
    return cell.key, time.time() - t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=12)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    CELLS.mkdir(parents=True, exist_ok=True)
    for name in SCENARIOS:
        prepare(ROOT, name, REFERENCE["demand"])

    cells = planner_heldout_cells()
    todo = [c for c in cells if not (CELLS / f"{c.key}.csv").exists()]
    print(f"{len(cells)} cells, {len(todo)} to run on {args.workers} workers", flush=True)
    t0 = time.time()
    with ProcessPoolExecutor(args.workers) as pool:
        for i, f in enumerate(as_completed([pool.submit(_work, c) for c in todo]), 1):
            key, dt = f.result()
            print(f"  [{i}/{len(todo)}] {key} ({dt:.0f}s)", flush=True)
    print(f"done in {time.time() - t0:.0f}s", flush=True)

    trips = pd.concat([pd.read_csv(CELLS / f"{c.key}.csv", dtype={"level": str}).assign(planner=c.planner)
                       for c in cells], ignore_index=True)
    trips.to_csv(OUT / "trips.csv", index=False)
    paired_effects(trips).round(4).to_csv(OUT / "effects.csv", index=False)
    cand, cur = PLANNER_RULE["candidate"], PLANNER_RULE["current"]
    compare(trips, (cand[0], str(cand[1])), (cur[0], str(cur[1]))).round(4).to_csv(OUT / "vs_current.csv",
                                                                                     index=False)
    decision = planner_decision(trips)
    decision.update(seeds=list(PLANNER_HELDOUT_SEEDS), trips=len(trips), cells=len(cells))
    (OUT / "decision.json").write_text(json.dumps(decision, indent=2))
    write_manifest(OUT, ROOT, __file__, {"history": HIST_SEED, "heldout": list(PLANNER_HELDOUT_SEEDS)},
                   {"reference": REFERENCE, "rule": {k: list(v) if isinstance(v, tuple) else v
                                                     for k, v in PLANNER_RULE.items()},
                    "cells": len(cells), "cells_simulated_this_run": len(todo), "workers": args.workers})

    pd.set_option("display.width", 200)
    print("\nCandidate minus current (95% CI: trips | seeds):\n",
          pd.read_csv(OUT / "vs_current.csv")[["scenario", "metric", "mean_a", "mean_b", "delta", "delta_lo",
                                               "delta_hi", "delta_seed_lo", "delta_seed_hi"]].round(3).to_string())
    print("\nDecision:", json.dumps({k: dict(v["checks"], fewer_stops=v["fewer_stops"])
                                     for k, v in decision["corridors"].items()}, indent=1),
          "\nadopt re-plan planner ->", decision["adopt_candidate"])


if __name__ == "__main__":
    main()
