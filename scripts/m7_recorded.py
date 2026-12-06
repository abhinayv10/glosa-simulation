"""M7 part 2 (ADR-0022): the ghost-car replay with recorded signal timing (LADOT ATSAC split-monitor reports from
the NGSIM Lankershim supporting data) instead of timing reconstructed from the vehicles.

Steps, in order: align each signal's reports to the trajectory clock on the development half; check the alignment
on the test half and against the M7 reconstruction; re-learn queue clearance and re-calibrate the ghost's
car-following on the development half; replay every trip (unadvised, advice from the recorded timing, advice from
the inferred fixed plan); read the test half with the ADR-0021 gate and claim rule.

Input: data/ngsim/lankershim/raw/trajectories.csv (scripts/ngsim_download.py) and
data/ngsim/lankershim/support/Lankershim-Main-Data.zip (archived NGSIM package, see ADR-0022; checked by SHA-256).
Output: results/m7/recorded/
  alignment.csv        per signal: controller, phase, fitted shift, development and test fit, test chance level
  stand_in_check.csv   per signal: how the M7 reconstruction compares with the recorded reds
  calibration_grid.csv calibration score of every car-following setting (development trips)
  chosen.json          the chosen setting and its development fit
  trips.csv            one row per ghost run (trips numbered in order of entry; no NGSIM ids)
  realism.json, effects.csv, claims.json, manifest_m7_recorded.json

Usage: python scripts/m7_recorded.py [--workers 12]
"""
from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import hashlib
import itertools
import json
import sys
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from greenwave import ngsim as N  # noqa: E402
from greenwave.ghost import (CALIB_GRID, FORECASTERS, IDM, REALISM_GATE, S0_M, SPLIT_S, YELLOW_S,  # noqa: E402
                             build_replay, calibration_score, claims, effects, public_runs, realism, run_trip)
from greenwave.manifest import write_manifest  # noqa: E402
from greenwave.signals import recorded as R  # noqa: E402

DATA = ROOT / "data" / "ngsim" / "lankershim"
ZIP = DATA / "support" / "Lankershim-Main-Data.zip"
ZIP_SHA256 = "d615aae87efe0b845e46254da34ebe07bfa1f4ebc93206730230a7a6fca7240c"
RSM_DIR = "signal-timing/real-time-split-monitor-reports"
OUT = ROOT / "results" / "m7" / "recorded"
PDT = dt.timezone(dt.timedelta(hours=-7))     # Los Angeles daylight time, as on the recording day
SIGNALS = "recorded"                          # the signal treatment label in the outputs
_RP = None


def _load() -> pd.DataFrame:
    return N.load(DATA / "raw" / "trajectories.csv", DATA / "cache" / "frames.parquet")


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def rsm_cycles() -> dict[str, pd.DataFrame]:
    with zipfile.ZipFile(ZIP) as z:
        return {sid: R.parse_rsm(z.read(f"{RSM_DIR}/RSM{c}-061605.txt").decode("latin-1"))
                for sid, (c, _) in R.CONTROLLERS.items()}


def t0_local() -> float:
    """Local clock time of trajectory t = 0, from the data's own epoch stamps (checked against the module value)."""
    gt = pd.read_csv(DATA / "raw" / "trajectories.csv", usecols=["global_time"]).global_time.min()
    t = dt.datetime.fromtimestamp(gt / 1000, PDT)
    return t.hour * 3600 + t.minute * 60 + t.second + t.microsecond / 1e6


def evidence(df: pd.DataFrame, cr: pd.DataFrame, lines: dict, sid: str) -> tuple[pd.Series, pd.Series]:
    k = int(sid[1:])
    c = cr[(cr.k == k) & (cr.direction == N.SB) & (cr.movement == N.THROUGH) & cr.lane.between(1, 9)]
    w = N.waiting(df, lines[(k, N.SB)], k, N.SB)
    return c.t_cross, w.t


def recorded_replay(rp, df, cr, fits, cycles):
    tl = R.recorded_timeline(cycles, fits, float(df.t.min()) - 200, float(df.t.max()) + 200)
    return dataclasses.replace(rp, timeline=tl, clearance=N.queue_clearance(cr, tl, SPLIT_S))


def _init(fits):
    global _RP
    df = _load()
    lines = N.stop_lines(df)
    cr = N.crossings(df, lines)
    _RP = recorded_replay(build_replay(df), df, cr, fits, rsm_cycles())


def _calib(params):
    v0, a, b, T = params
    idm = IDM(v0=v0 / 3.6, a=a, b=b, T=T, s0=S0_M)
    dev = _RP.trips.index[_RP.trips.half == "dev"]
    g = pd.DataFrame([r for t in dev if (r := run_trip(_RP, int(t), idm, "red", None))]).set_index("trip")
    return dict(v0_kmh=v0, a=a, b=b, T=T, n=len(g), failed=len(dev) - len(g), score=calibration_score(g, _RP.real),
                travel_time=g.travel_time.mean(), stops=g.stops.mean(), fuel_g=g.fuel_g.mean())


def _replay(task):
    idm_p, advice, trips = task
    idm = IDM(**idm_p)
    return [r for t in trips if (r := run_trip(_RP, int(t), idm, "red", advice))]


def _clip(ivs, a, b):
    return [(max(s, a), min(e, b)) for s, e in ivs if e > a and s < b]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=12)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    sha = _sha256(ZIP)
    if sha != ZIP_SHA256:
        raise SystemExit(f"{ZIP.name}: SHA-256 {sha} is not the archived copy ADR-0022 describes")
    t0 = t0_local()
    if abs(t0 - R.T0_LOCAL_S) > 0.05:
        raise SystemExit(f"trajectory t = 0 is {t0} s on the local clock, not {R.T0_LOCAL_S}")
    df = _load()
    lines = N.stop_lines(df)
    cr = N.crossings(df, lines)
    rp = build_replay(df)
    cycles = rsm_cycles()
    t_min, t_max = float(df.t.min()), float(df.t.max())

    # 1. alignment: fitted on the development half; test half and chance level reported
    fits, rows = {}, []
    for sid, (ctrl, phase) in R.CONTROLLERS.items():
        tc, tw = evidence(df, cr, lines, sid)
        dev_c, dev_w = np.sort(tc[tc < SPLIT_S].to_numpy()), np.sort(tw[tw < SPLIT_S].to_numpy())
        test_c, test_w = np.sort(tc[tc >= SPLIT_S].to_numpy()), np.sort(tw[tw >= SPLIT_S].to_numpy())
        f = R.fit_shift(cycles[sid], phase, dev_c, dev_w)
        fits[sid] = f
        gs, ge = R.greens(cycles[sid], phase, f["shift"], f["anchor"])
        chance = [(R.late_share(test_c, *R.greens(cycles[sid], phase, float(s), f["anchor"])),
                   R.standing_in_green_share(test_w, *R.greens(cycles[sid], phase, float(s), f["anchor"])))
                  for s in R.SHIFT_GRID]
        rows.append(dict(signal=sid, controller=ctrl, phase=phase, anchor=f["anchor"], shift_s=f["shift"],
                         flat_from_s=f["flat_from"], flat_to_s=f["flat_to"],
                         dev_crossings=len(dev_c), dev_late=f["late"], dev_standing_in_green=f["standing"],
                         test_crossings=len(test_c), test_standing_frames=len(test_w),
                         test_late=R.late_share(test_c, gs, ge), test_standing_in_green=R.standing_in_green_share(test_w, gs, ge),
                         test_late_chance=float(np.mean([c[0] for c in chance])),
                         test_standing_chance=float(np.mean([c[1] for c in chance])),
                         test_red_share=R.red_share(gs, ge, SPLIT_S, t_max)))
    align = pd.DataFrame(rows)
    align.to_csv(OUT / "alignment.csv", index=False)
    pd.set_option("display.width", 220)
    print(align.round(3).to_string(index=False), flush=True)

    # 2. how good the M7 stand-in was
    rec_tl = R.recorded_timeline(cycles, fits, t_min - 200, t_max + 200)
    rows = []
    for sid, ivs in rp.timeline.items():
        rec = _clip([(i.start, i.end) for i in rec_tl[sid]], t_min, t_max)
        rr = _clip([(i.start, i.end) for i in ivs if i.kind == "red"], t_min, t_max)
        uu = _clip([(i.start, i.end) for i in ivs if i.kind == "unknown"], t_min, t_max)
        rec_s, rr_s, uu_s = (sum(e - s for s, e in x) for x in (rec, rr, uu))
        rows.append(dict(signal=sid, recorded_red_share=rec_s / (t_max - t_min),
                         reconstructed_red_share=rr_s / (t_max - t_min), unknown_share=uu_s / (t_max - t_min),
                         reconstructed_red_that_is_recorded_red=R.overlap_s(rr, rec) / rr_s,
                         recorded_red_called_red=R.overlap_s(rec, rr) / rec_s,
                         recorded_red_called_unknown=R.overlap_s(rec, uu) / rec_s,
                         recorded_red_called_green=1 - (R.overlap_s(rec, rr) + R.overlap_s(rec, uu)) / rec_s))
    stand_in = pd.DataFrame(rows)
    stand_in.to_csv(OUT / "stand_in_check.csv", index=False)
    print(stand_in.round(3).to_string(index=False), flush=True)

    # 3. calibration on the development half, with the recorded signals
    rpr = recorded_replay(rp, df, cr, fits, cycles)
    tasks = list(itertools.product(*CALIB_GRID.values()))
    print(f"{len(tasks)} calibration runs on {args.workers} workers", flush=True)
    with ProcessPoolExecutor(args.workers, initializer=_init, initargs=(fits,)) as pool:
        grid = pd.DataFrame(list(pool.map(_calib, tasks, chunksize=2)))
        grid.to_csv(OUT / "calibration_grid.csv", index=False)
        best = grid.sort_values("score").iloc[0]
        p = dict(v0_kmh=float(best.v0_kmh), a=float(best.a), b=float(best.b), T=float(best["T"]), s0=S0_M)
        idm_p = dict(v0=p["v0_kmh"] / 3.6, a=p["a"], b=p["b"], T=p["T"], s0=S0_M)
        print("chosen", p, flush=True)

        # 4. replay every trip
        ids = list(rpr.trips.index)
        chunks = [ids[i:i + 25] for i in range(0, len(ids), 25)]
        rtasks = [(idm_p, adv, c) for adv in (None, *FORECASTERS) for c in chunks]
        runs = [r for rs in pool.map(_replay, rtasks) for r in rs]
    ghost = pd.DataFrame(runs).join(rpr.trips, on="trip").assign(unknown_as=SIGNALS)
    dev_fit = realism(ghost[(ghost.half == "dev") & (ghost.advice == "none")].set_index("trip")[
        ["travel_time", "stops", "fuel_g"]], rpr.real)
    chosen = dict(idm=p, score=float(best.score),
                  next_best=grid.sort_values("score").iloc[1:6][list(CALIB_GRID) + ["score"]].to_dict("records"),
                  development_fit=dev_fit, development_trips=int((rpr.trips.half == "dev").sum()),
                  clearance_s=rpr.clearance)
    (OUT / "chosen.json").write_text(json.dumps(chosen, indent=2, default=float))
    public_runs(ghost).rename(columns={"unknown_as": "signals"}).to_csv(OUT / "trips.csv", index=False)

    rea = {half: realism(g.set_index("trip")[["travel_time", "stops", "fuel_g"]], rpr.real)
           for half, g in ghost[ghost.advice == "none"].groupby("half")}
    rea["gate"] = REALISM_GATE
    rea["test_passes"] = rea["test"]["passes"]
    (OUT / "realism.json").write_text(json.dumps(rea, indent=2, default=float))
    eff = effects(ghost)
    eff.rename(columns={"unknown_as": "signals"}).to_csv(OUT / "effects.csv", index=False)
    cl = claims(eff[eff.half == "test"], treatments=1)
    out = dict(claims=cl, realism_gate_passed_on_test=rea["test_passes"],
               reading=("claims about real traffic" if rea["test_passes"] else
                        "the unadvised ghost failed the realism gate: advice effects are reported but are not "
                        "claims about real traffic"),
               dropped_runs=int(len(rpr.trips) * (1 + len(FORECASTERS)) - len(ghost)))
    (OUT / "claims.json").write_text(json.dumps(out, indent=2))
    write_manifest(OUT, ROOT, __file__, {"bootstrap": 0},
                   {"zip_sha256": sha, "t0_local_s": t0, "controllers": R.CONTROLLERS,
                    "fits": {s: dict(shift_s=f["shift"], anchor=f["anchor"]) for s, f in fits.items()},
                    "shift_grid": [float(R.SHIFT_GRID[0]), float(R.SHIFT_GRID[-1]), 0.5],
                    "late_tol_s": R.LATE_TOL_S, "startup_s": R.STARTUP_S, "calibration_grid": CALIB_GRID,
                    "idm": p, "split_s": SPLIT_S, "yellow_s": YELLOW_S, "realism_gate": REALISM_GATE,
                    "forecasters": FORECASTERS, "clearance_s": rpr.clearance, "workers": args.workers})
    print(json.dumps(rea, indent=1, default=float))
    print(eff[eff.metric.isin(["stops", "travel_time", "fuel_g", "red_passes_after_yellow"])].round(3).to_string())
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
