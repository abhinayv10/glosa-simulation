"""M7 step 2 (ADR-0021): replay every southbound Lankershim trip with an unadvised and an advised ghost car, using
the car-following setting fitted by scripts/m7_calibrate.py on the development half. The claim rule and the
realism gate in ADR-0021 were written before this script was first run; they read the test half only.

Input: data/ngsim/lankershim/ and results/m7/calibration/chosen.json.
Output: results/m7/replay/
  trips.csv          one row per ghost run: trip x half x treatment of unknown gaps x advice source ("none",
                     "oracle", "plan"). What each real driver did is not written per trip (only aggregates, in
                     realism.json): the repository publishes no per-vehicle data from NGSIM (ADR-0019)
  realism.json       unadvised ghost against the real drivers, per half and treatment, with the gate
  effects.csv        advised minus unadvised ghost: mean, trip-bootstrap and cycle-bootstrap 95% intervals
  claims.json        the pre-registered reading of the test half
  manifest_m7_replay.json

Usage: python scripts/m7_replay.py [--workers 12]
"""
from __future__ import annotations

import argparse
import itertools
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from greenwave import ngsim as N  # noqa: E402
from greenwave.evaluation import bootstrap_ci  # noqa: E402
from greenwave.ghost import (FORECASTERS, IDM, REALISM_GATE, UNKNOWN_AS, YELLOW_S, build_replay, claims,  # noqa: E402
                             cluster_ci, realism, run_trip)
from greenwave.manifest import write_manifest  # noqa: E402

DATA = ROOT / "data" / "ngsim" / "lankershim"
CAL = ROOT / "results" / "m7" / "calibration" / "chosen.json"
OUT = ROOT / "results" / "m7" / "replay"
METRICS = ("stops", "travel_time", "fuel_g", "red_passes", "red_passes_after_yellow", "plans")
_RP = None
_IDM = None


def _idm() -> IDM:
    p = json.loads(CAL.read_text())["idm"]
    return IDM(v0=p["v0_kmh"] / 3.6, a=p["a"], b=p["b"], T=p["T"], s0=p["s0"])


def _init():
    global _RP, _IDM
    _RP = build_replay(N.load(DATA / "raw" / "trajectories.csv", DATA / "cache" / "frames.parquet"))
    _IDM = _idm()


def _work(task):
    ua, advice, trips = task
    return [r for t in trips if (r := run_trip(_RP, int(t), _IDM, ua, advice))]


def effects(trips: pd.DataFrame) -> pd.DataFrame:
    keys = ["half", "unknown_as", "trip"]
    base = trips[trips.advice == "none"].set_index(keys)
    rows = []
    for (half, ua, adv), g in trips[trips.advice.isin(FORECASTERS)].groupby(["half", "unknown_as", "advice"]):
        j = g.set_index(keys).join(base[list(METRICS) + ["cycle"]].add_suffix("_base"), how="inner")
        for m in METRICS:
            d = (j[m] - j[f"{m}_base"]).to_numpy(float)
            lo, hi = bootstrap_ci(d)
            clo, chi = cluster_ci(d, j["cycle_base"].to_numpy())
            b = j[f"{m}_base"].mean()
            rows.append(dict(half=half, unknown_as=ua, forecaster=adv, metric=m, n=len(j), cycles=j.cycle_base.nunique(),
                             base=b, mean=j[m].mean(), delta=d.mean(), delta_lo=lo, delta_hi=hi, delta_cyc_lo=clo,
                             delta_cyc_hi=chi, delta_pct=100 * d.mean() / b if b else np.nan))
    return pd.DataFrame(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=12)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    rp = build_replay(N.load(DATA / "raw" / "trajectories.csv", DATA / "cache" / "frames.parquet"))
    ids = list(rp.trips.index)
    chunks = [ids[i:i + 25] for i in range(0, len(ids), 25)]
    tasks = [(ua, adv, c) for ua, adv in itertools.product(UNKNOWN_AS, (None, *FORECASTERS)) for c in chunks]
    print(f"{len(ids)} trips, {len(tasks)} tasks on {args.workers} workers", flush=True)
    rows = []
    with ProcessPoolExecutor(args.workers, initializer=_init) as pool:
        for i, r in enumerate(pool.map(_work, tasks), 1):
            rows += r
            if i % 20 == 0:
                print(f"  {i}/{len(tasks)}", flush=True)
    ghost = pd.DataFrame(rows).join(rp.trips, on="trip")
    ghost.to_csv(OUT / "trips.csv", index=False)

    real_ix = rp.real
    rea = {}
    for (half, ua), g in ghost[ghost.advice == "none"].groupby(["half", "unknown_as"]):
        rea[f"{half}/{ua}"] = realism(g.set_index("trip")[["travel_time", "stops", "fuel_g"]], real_ix)
    rea["gate"] = REALISM_GATE
    rea["test_passes"] = all(rea[f"test/{ua}"]["passes"] for ua in UNKNOWN_AS)
    (OUT / "realism.json").write_text(json.dumps(rea, indent=2, default=float))

    eff = effects(ghost)
    eff.to_csv(OUT / "effects.csv", index=False)
    cl = claims(eff[eff.half == "test"])
    out = dict(claims=cl, realism_gate_passed_on_test=rea["test_passes"],
               reading=("claims about real traffic" if rea["test_passes"] else
                        "the unadvised ghost failed the realism gate: advice effects are reported but are not "
                        "claims about real traffic"),
               dropped_runs=int(len(rp.trips) * len(UNKNOWN_AS) * (1 + len(FORECASTERS)) - len(ghost)))
    (OUT / "claims.json").write_text(json.dumps(out, indent=2))
    write_manifest(OUT, ROOT, __file__, {"bootstrap": 0},
                   {"idm": json.loads(CAL.read_text())["idm"], "unknown_as": UNKNOWN_AS, "forecasters": FORECASTERS,
                    "split_s": 1019.8, "yellow_s": YELLOW_S, "realism_gate": REALISM_GATE,
                    "clearance_s": rp.clearance, "plan_cycle_s": rp.plan_cycle,
                    "plan": {k: dict(green_start=round(p.green_start, 2), green_s=round(p.green(rp.plan_cycle), 2),
                                     end_from=p.end_source) for k, p in rp.plan.items()},
                    "workers": args.workers})
    pd.set_option("display.width", 200)
    print(json.dumps(rea, indent=1, default=float))
    print(eff[eff.metric.isin(["stops", "travel_time", "fuel_g", "red_passes_after_yellow"])].round(3).to_string())
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
