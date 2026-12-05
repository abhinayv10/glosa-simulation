"""M5 held-out check (ADR-0017): decide the planning horizon on seeds never used before.

Runs the drive-at-limit baseline, the reference configuration (horizon 4) and horizon 3 on both corridors for
the held-out seeds 1001-1010, applies the rule written in ADR-0017 before this run, and reports whether the
headline M5 effects hold on new traffic. Also p = 0.5 on the actuated corridor, reported only.

Usage: python scripts/m5_heldout.py [--workers 12]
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

from greenwave.evaluation import (HELDOUT_SEEDS, HIST_SEED, HORIZON_RULE, REFERENCE, SCENARIOS,  # noqa: E402
                                  heldout_cells, horizon_decision, paired_effects, prepare, vs_reference)
from greenwave.manifest import write_manifest  # noqa: E402

OUT = ROOT / "results" / "m5" / "heldout"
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

    cells = heldout_cells()
    todo = [c for c in cells if not (CELLS / f"{c.key}.csv").exists()]
    print(f"{len(cells)} cells, {len(todo)} to run on {args.workers} workers", flush=True)
    t0 = time.time()
    with ProcessPoolExecutor(args.workers) as pool:
        for i, f in enumerate(as_completed([pool.submit(_work, c) for c in todo]), 1):
            key, dt = f.result()
            print(f"  [{i}/{len(todo)}] {key} ({dt:.0f}s)", flush=True)
    print(f"done in {time.time() - t0:.0f}s", flush=True)

    trips = pd.concat([pd.read_csv(CELLS / f"{c.key}.csv", dtype={"level": str}) for c in cells], ignore_index=True)
    trips.to_csv(OUT / "trips.csv", index=False)
    eff = paired_effects(trips)
    eff.round(4).to_csv(OUT / "effects.csv", index=False)
    decision = horizon_decision(trips)
    decision.update(seeds=list(HELDOUT_SEEDS), trips=len(trips), cells=len(cells))
    vs = vs_reference(trips, metrics=("stops", "travel_time", "fuel_g", "broken_promises"))
    vs.round(4).to_csv(OUT / "vs_reference.csv", index=False)
    decision["p_report_only"] = vs[vs.factor == "p_required"].round(4).to_dict(orient="records")
    (OUT / "decision.json").write_text(json.dumps(decision, indent=2))
    write_manifest(OUT, ROOT, __file__, {"history": HIST_SEED, "heldout": list(HELDOUT_SEEDS)},
                   {"reference": REFERENCE, "rule": HORIZON_RULE, "cells": len(cells),
                    "cells_simulated_this_run": len(todo), "workers": args.workers})

    pd.set_option("display.width", 200)
    show = eff[eff.metric.isin(["stops", "travel_time", "fuel_g", "broken_promises"])]
    print("\nHeld-out effects vs driving at the limit:\n",
          show[["scenario", "factor", "level", "metric", "mean", "base", "delta", "delta_lo", "delta_hi",
                "delta_seed_lo", "delta_seed_hi"]].round(3).to_string())
    print("\nDecision:", json.dumps({k: v["checks"] for k, v in decision["corridors"].items()}, indent=1),
          "\nadopt horizon", HORIZON_RULE["candidate"], "->", decision["adopt_candidate"])


if __name__ == "__main__":
    main()
