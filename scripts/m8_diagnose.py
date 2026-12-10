"""M8 step 1 (ADR-0023): which part of the planner makes advice add stops on real Lankershim traffic?

Exploration on the SOUTHBOUND DEVELOPMENT half only (340 trips, already used to tune M7). Nothing here is a claim:
it chooses the one planner variant that ADR-0023 pre-registers for the northbound test. The southbound test half
is not run.

Same setup as M7 part 2 (ADR-0022): recorded LADOT timing with the saved alignment (results/m7/recorded/
alignment.csv), the saved car-following setting (chosen.json), queue clearance from the development half,
advice from the recorded timing (as live SPaT). Variants change only the planner (greenwave.ghost.Variant).

Output: results/m8/diagnose/variants.csv (advised minus unadvised per variant, with trip and cycle intervals),
trips.csv (one row per ghost run, run numbers only), manifest.
Usage: python scripts/m8_diagnose.py [--workers 4]
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from greenwave import ngsim as N  # noqa: E402
from greenwave.ghost import IDM, Variant, build_replay, effects, public_runs, run_trip  # noqa: E402
from greenwave.manifest import write_manifest  # noqa: E402
from greenwave.signals import recorded as R  # noqa: E402
import scripts.m7_recorded as M7  # noqa: E402

OUT = ROOT / "results" / "m8" / "diagnose"
M7_OUT = ROOT / "results" / "m7" / "recorded"
VARIANTS = {
    "m7_reference": Variant(),
    "no_margins": Variant(margin_start_s=0.0, margin_end_s=0.0),
    "no_queue_wait": Variant(queue=False),
    "no_margins_no_queue": Variant(margin_start_s=0.0, margin_end_s=0.0, queue=False),
    "no_planned_stop": Variant(no_planned_stop=True),
    "all_three": Variant(margin_start_s=0.0, margin_end_s=0.0, queue=False, no_planned_stop=True),
    "platoon_2s": Variant(platoon_gap_s=2.0),
    "platoon_4s": Variant(platoon_gap_s=4.0),
    "all_three_platoon_2s": Variant(0.0, 0.0, False, True, 2.0),
    "all_three_platoon_4s": Variant(0.0, 0.0, False, True, 4.0),
}
_RP = None


def saved_fits() -> dict:
    a = pd.read_csv(M7_OUT / "alignment.csv")
    return {r.signal: dict(shift=float(r.shift_s), anchor=r.anchor) for r in a.itertuples()}


def _init():
    global _RP
    df = M7._load()
    lines = N.stop_lines(df)
    cr = N.crossings(df, lines)
    _RP = M7.recorded_replay(build_replay(df), df, cr, saved_fits(), M7.rsm_cycles())


def _run(task):
    idm_p, name, advice, trips = task
    v = VARIANTS[name]
    return [dict(r, variant=name) for t in trips if (r := run_trip(_RP, int(t), IDM(**idm_p), "red", advice, v))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    p = json.loads((M7_OUT / "chosen.json").read_text())["idm"]
    idm_p = dict(v0=p["v0_kmh"] / 3.6, a=p["a"], b=p["b"], T=p["T"], s0=p["s0"])
    _init()
    dev = [int(t) for t in _RP.trips.index[_RP.trips.half == "dev"]]     # development half ONLY
    chunks = [dev[i:i + 20] for i in range(0, len(dev), 20)]
    tasks = [(idm_p, "m7_reference", None, c) for c in chunks]
    tasks += [(idm_p, name, "oracle", c) for name in VARIANTS for c in chunks]
    with ProcessPoolExecutor(args.workers, initializer=_init) as pool:
        runs = [r for rs in pool.map(_run, tasks) for r in rs]
    ghost = pd.DataFrame(runs).join(_RP.trips, on="trip")
    base = ghost[ghost.advice == "none"]
    rows = []
    for name in VARIANTS:
        g = pd.concat([base, ghost[(ghost.advice == "oracle") & (ghost.variant == name)]])
        e = effects(g.assign(unknown_as="recorded"))
        rows.append(e.assign(variant=name))
    eff = pd.concat(rows)
    eff.to_csv(OUT / "variants.csv", index=False)
    public_runs(ghost.assign(unknown_as="recorded")).rename(columns={"unknown_as": "signals"}).to_csv(
        OUT / "trips.csv", index=False)
    write_manifest(OUT, ROOT, __file__, {"bootstrap": 0},
                   {"half": "southbound development only", "idm": p, "fits": saved_fits(),
                    "variants": {k: dataclasses.asdict(v) for k, v in VARIANTS.items()},
                    "clearance_s": _RP.clearance, "workers": args.workers})
    pd.set_option("display.width", 220)
    show = eff[eff.metric.isin(["stops", "travel_time", "fuel_g", "red_passes_after_yellow"])]
    print(show[["variant", "metric", "n", "base", "delta", "delta_lo", "delta_hi", "delta_cyc_lo", "delta_cyc_hi",
                "delta_pct"]].round(3).to_string(index=False))


if __name__ == "__main__":
    main()
