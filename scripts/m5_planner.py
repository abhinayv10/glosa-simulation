"""M5 planner comparison on the development seeds (ADR-0018, review fix F8).

Reads the M5 trips (scripts/m5_matrix.py must have run) and compares the re-plan-aware planner (the reference
and its horizon sweep since ADR-0018) with the constant-speed planner (the "constant" factor) at each horizon,
paired by corridor, seed and departure:
- vs_constant.csv: re-plan at horizon h minus constant at the same h, and minus constant at horizon 3 (the
  horizon ADR-0017 adopted for the constant planner);
- by_config.csv: mean stops, travel time, fuel, broken promises and re-plans per planner and horizon;
- stops_by_signal.csv: stops per trip at each signal, per planner and horizon (review question 23: with the
  constant planner, stops at J5 grow with the horizon).

Usage: python scripts/m5_planner.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from greenwave.evaluation import DEV_SEEDS, HIST_SEED, REFERENCE, SWEEPS, compare, stops_by_signal  # noqa: E402
from greenwave.manifest import write_manifest  # noqa: E402

SRC = ROOT / "results" / "m5" / "trips.csv"
OUT = ROOT / "results" / "m5" / "planner"


def constant(h) -> tuple[str, str]:
    """The constant-planner configuration at horizon h in the M5 matrix."""
    return ("constant", str(h))


def replan(h) -> tuple[str, str]:
    """The re-plan-planner configuration at horizon h: the reference at its horizon, else the horizon sweep."""
    return ("reference", "-") if int(h) == REFERENCE["horizon"] else ("horizon", str(h))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    trips = pd.read_csv(SRC, dtype={"level": str}, low_memory=False)
    trips = trips[(trips.demand == REFERENCE["demand"]) & trips.seed.isin(DEV_SEEDS)]
    hs = SWEEPS["constant"]

    vs = pd.concat([compare(trips, replan(h), constant(h)) for h in hs]
                   + [compare(trips, replan(h), constant(3)) for h in hs if h != 3], ignore_index=True)
    vs.round(4).to_csv(OUT / "vs_constant.csv", index=False)

    sel = pd.concat([trips[(trips.factor == constant(h)[0]) & (trips.level == constant(h)[1])]
                     .assign(planner="constant", horizon=h) for h in hs]
                    + [trips[(trips.factor == replan(h)[0]) & (trips.level == replan(h)[1])]
                       .assign(planner="replan", horizon=h) for h in hs], ignore_index=True)
    by = (sel.groupby(["scenario", "planner", "horizon"])
          .agg(trips=("stops", "size"), stops=("stops", "mean"), travel_time=("travel_time", "mean"),
               fuel_g=("fuel_g", "mean"), broken_promises=("broken_promises", "mean"),
               lost_alignment=("lost_alignment", "mean"), replans=("replans", "mean"))
          .reset_index())
    by.round(4).to_csv(OUT / "by_config.csv", index=False)

    sbs = stops_by_signal(sel.assign(factor=sel.planner, level=sel.horizon.astype(str)))
    sbs = sbs.rename(columns={"factor": "planner", "level": "horizon"})
    sbs.round(4).to_csv(OUT / "stops_by_signal.csv", index=False)

    write_manifest(OUT, ROOT, __file__, {"history": HIST_SEED, "evaluation": list(DEV_SEEDS)},
                   {"source": "results/m5/trips.csv", "horizons": hs, "reference": REFERENCE})

    pd.set_option("display.width", 200)
    print("Means per planner and horizon:\n", by.round(3).to_string(index=False))
    print("\nRe-plan minus constant (95% CI: trips | seeds):\n",
          vs[vs.metric.isin(["stops", "travel_time", "fuel_g"])][
              ["scenario", "a", "b", "metric", "delta", "delta_lo", "delta_hi", "delta_seed_lo", "delta_seed_hi"]]
          .round(3).to_string(index=False))
    piv = sbs.pivot_table(index=["scenario", "planner", "horizon"], columns="signal", values="stops_per_trip",
                          fill_value=0)
    print("\nStops per trip at each signal:\n", piv.round(3).to_string())


if __name__ == "__main__":
    main()
