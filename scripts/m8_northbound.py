"""M8 (ADR-0023): the pre-registered northbound test of the diagnosed planner.

Northbound Lankershim trips (signals I2-I4) have never been replayed with advice. This script, run once:
  1. aligns the recorded LADOT reports to the northbound crossings, development half only (shift searched within
     +-20 s of the same controller's southbound shift), and checks the alignment on the test half;
  2. learns queue clearance and re-calibrates the ghost's car-following on the northbound development half
     (the ADR-0021 grid and objective);
  3. applies the realism gate to the unadvised ghost on the northbound test half;
  4. replays every northbound trip three ways: no advice, the M7 planner, the M8 planner (both with advice from
     the recorded timing, as live SPaT);
  5. reads the test half by the pre-registered rule (ADR-0023): Q1 M8 minus M7, Q2 M8 minus no advice,
     Q3 M7 minus no advice (does the M7 result replicate northbound?), and reports where unadvised stops happen.

Input: as scripts/m7_recorded.py. Output: results/m8/northbound/
  alignment.csv, calibration_grid.csv, chosen.json, trips.csv (run numbers only), realism.json, effects.csv,
  claims.json, stops_where.csv, manifest_m8_northbound.json
Usage: python scripts/m8_northbound.py [--workers 4]
"""
from __future__ import annotations

import argparse
import dataclasses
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
from greenwave.ghost import (CALIB_GRID, IDM, M7_PLANNER, M8_PLANNER, REALISM_GATE, S0_M, SPLIT_S,  # noqa: E402
                             build_replay, calibration_score, paired_effects, public_runs, read_claim, realism,
                             run_trip)
from greenwave.manifest import write_manifest  # noqa: E402
from greenwave.signals import recorded as R  # noqa: E402
import scripts.m7_recorded as M7  # noqa: E402

OUT = ROOT / "results" / "m8" / "northbound"
SB_ALIGNMENT = ROOT / "results" / "m7" / "recorded" / "alignment.csv"
SHIFT_WINDOW_S = 20.0
CONDITIONS = {"none": None, "m7": M7_PLANNER, "m8": M8_PLANNER}
COMPARISONS = {"Q1_m8_vs_m7": ("m8", "m7"), "Q2_m8_vs_none": ("m8", "none"), "Q3_m7_vs_none": ("m7", "none")}
_RP = None


def nb_evidence(df, cr, lines, sid):
    k = int(sid[1:])
    c = cr[(cr.k == k) & (cr.direction == N.NB) & (cr.movement == N.THROUGH) & cr.lane.between(1, 9)]
    w = N.waiting(df, lines[(k, N.NB)], k, N.NB)
    return c.t_cross, w.t


def nb_replay(fits):
    df = M7._load()
    lines = N.stop_lines(df)
    cr = N.crossings(df, lines)
    rp = build_replay(df, N.NB)
    tl = R.recorded_timeline(M7.rsm_cycles(), fits, float(df.t.min()) - 200, float(df.t.max()) + 200,
                             R.CONTROLLERS_NB)
    return dataclasses.replace(rp, timeline=tl, clearance=N.queue_clearance(cr, tl, SPLIT_S, N.NB))


def _init(fits):
    global _RP
    _RP = nb_replay(fits)


def _calib(params):
    v0, a, b, T = params
    idm = IDM(v0=v0 / 3.6, a=a, b=b, T=T, s0=S0_M)
    dev = _RP.trips.index[_RP.trips.half == "dev"]
    g = pd.DataFrame([r for t in dev if (r := run_trip(_RP, int(t), idm, "red", None))]).set_index("trip")
    return dict(v0_kmh=v0, a=a, b=b, T=T, n=len(g), failed=len(dev) - len(g), score=calibration_score(g, _RP.real),
                travel_time=g.travel_time.mean(), stops=g.stops.mean(), fuel_g=g.fuel_g.mean())


def _replay(task):
    idm_p, cond, trips = task
    v = CONDITIONS[cond]
    idm = IDM(**idm_p)
    out = []
    for t in trips:
        r = run_trip(_RP, int(t), idm, "red", None if v is None else "oracle", v or M7_PLANNER)
        if r:
            out.append(dict(r, condition=cond))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    sha = M7._sha256(M7.ZIP)
    if sha != M7.ZIP_SHA256:
        raise SystemExit(f"{M7.ZIP.name}: SHA-256 {sha} is not the archived copy ADR-0022 describes")
    df = M7._load()
    lines = N.stop_lines(df)
    cr = N.crossings(df, lines)
    cycles = M7.rsm_cycles()
    t_max = float(df.t.max())
    sb = pd.read_csv(SB_ALIGNMENT).set_index("signal")

    # 1. alignment, development half only
    fits, rows = {}, []
    for sid, (ctrl, phase) in R.CONTROLLERS_NB.items():
        tc, tw = nb_evidence(df, cr, lines, sid)
        dev_c, dev_w = np.sort(tc[tc < SPLIT_S].to_numpy()), np.sort(tw[tw < SPLIT_S].to_numpy())
        test_c, test_w = np.sort(tc[tc >= SPLIT_S].to_numpy()), np.sort(tw[tw >= SPLIT_S].to_numpy())
        s0 = float(sb.loc[sid, "shift_s"])
        grid = np.arange(s0 - SHIFT_WINDOW_S, s0 + SHIFT_WINDOW_S + 0.01, 0.5)
        f = R.fit_shift(cycles[sid], phase, dev_c, dev_w, grid=grid)
        fits[sid] = f
        gs, ge = R.greens(cycles[sid], phase, f["shift"], f["anchor"])
        chance = [(R.late_share(test_c, *R.greens(cycles[sid], phase, float(s), f["anchor"])),
                   R.standing_in_green_share(test_w, *R.greens(cycles[sid], phase, float(s), f["anchor"])))
                  for s in R.SHIFT_GRID]
        rows.append(dict(signal=sid, controller=ctrl, phase=phase, sb_shift_s=s0, anchor=f["anchor"], shift_s=f["shift"],
                         flat_from_s=f["flat_from"], flat_to_s=f["flat_to"], dev_crossings=len(dev_c),
                         dev_late=f["late"], dev_standing_in_green=f["standing"], test_crossings=len(test_c),
                         test_late=R.late_share(test_c, gs, ge),
                         test_standing_in_green=R.standing_in_green_share(test_w, gs, ge),
                         test_late_chance=float(np.nanmean([c[0] for c in chance])),
                         test_standing_chance=float(np.nanmean([c[1] for c in chance])),
                         test_red_share=R.red_share(gs, ge, SPLIT_S, t_max)))
    align = pd.DataFrame(rows)
    align.to_csv(OUT / "alignment.csv", index=False)
    pd.set_option("display.width", 220)
    print(align.round(3).to_string(index=False), flush=True)

    rp = nb_replay(fits)
    tasks = list(itertools.product(*CALIB_GRID.values()))
    with ProcessPoolExecutor(args.workers, initializer=_init, initargs=(fits,)) as pool:
        # 2. calibration, development half only
        grid = pd.DataFrame(list(pool.map(_calib, tasks, chunksize=2)))
        grid.to_csv(OUT / "calibration_grid.csv", index=False)
        best = grid.sort_values("score").iloc[0]
        p = dict(v0_kmh=float(best.v0_kmh), a=float(best.a), b=float(best.b), T=float(best["T"]), s0=S0_M)
        idm_p = dict(v0=p["v0_kmh"] / 3.6, a=p["a"], b=p["b"], T=p["T"], s0=S0_M)
        print("chosen", p, flush=True)
        # 4. every trip, three conditions (the gate in 3. is read from the unadvised runs before any advice result)
        ids = list(rp.trips.index)
        chunks = [ids[i:i + 20] for i in range(0, len(ids), 20)]
        runs = [r for rs in pool.map(_replay, [(idm_p, c, ch) for c in CONDITIONS for ch in chunks]) for r in rs]
    ghost = pd.DataFrame(runs).join(rp.trips, on="trip")
    none = ghost[ghost.condition == "none"]
    rea = {half: realism(g.set_index("trip")[["travel_time", "stops", "fuel_g"]], rp.real)
           for half, g in none.groupby("half")}
    rea["gate"] = REALISM_GATE
    rea["test_passes"] = rea["test"]["passes"]
    (OUT / "realism.json").write_text(json.dumps(rea, indent=2, default=float))
    chosen = dict(idm=p, score=float(best.score), clearance_s=rp.clearance,
                  development_trips=int((rp.trips.half == "dev").sum()), test_trips=int((rp.trips.half == "test").sum()))
    (OUT / "chosen.json").write_text(json.dumps(chosen, indent=2, default=float))
    public_runs(ghost.assign(unknown_as="recorded")).rename(columns={"unknown_as": "signals"}).to_csv(
        OUT / "trips.csv", index=False)

    # 5. the pre-registered reading, test half
    metrics = ("stops", "travel_time", "fuel_g", "red_passes_after_yellow", "stops_first_in_line", "stops_in_queue")
    eff = pd.concat([paired_effects(ghost, a, b, metrics).assign(comparison=q) for q, (a, b) in COMPARISONS.items()])
    eff.to_csv(OUT / "effects.csv", index=False)
    test = eff[eff.half == "test"]
    cl = {q: {m: read_claim(test[test.comparison == q], m) for m in ("stops", "travel_time", "fuel_g")}
          for q in COMPARISONS}
    out = dict(claims=cl, realism_gate_passed_on_test=rea["test_passes"],
               reading=("claims about real traffic" if rea["test_passes"] else
                        "the unadvised ghost failed the realism gate: effects are reported but are not claims "
                        "about real traffic"),
               dropped_runs=int(len(rp.trips) * len(CONDITIONS) - len(ghost)))
    (OUT / "claims.json").write_text(json.dumps(out, indent=2))
    where = none.groupby("half")[["stops", "stops_first_in_line", "stops_in_queue"]].mean()
    where["first_in_line_share"] = where.stops_first_in_line / (where.stops_first_in_line + where.stops_in_queue)
    where.to_csv(OUT / "stops_where.csv")
    write_manifest(OUT, ROOT, __file__, {"bootstrap": 0},
                   {"zip_sha256": sha, "controllers_nb": R.CONTROLLERS_NB, "shift_window_s": SHIFT_WINDOW_S,
                    "fits": {s: dict(shift_s=f["shift"], anchor=f["anchor"]) for s, f in fits.items()},
                    "calibration_grid": CALIB_GRID, "idm": p, "split_s": SPLIT_S, "realism_gate": REALISM_GATE,
                    "conditions": {k: (None if v is None else dataclasses.asdict(v)) for k, v in CONDITIONS.items()},
                    "comparisons": COMPARISONS, "clearance_s": rp.clearance, "workers": args.workers})
    print(json.dumps(rea, indent=1, default=float))
    print(test[test.metric.isin(["stops", "travel_time", "fuel_g"])][
        ["comparison", "metric", "n", "cycles", "base", "delta", "delta_lo", "delta_hi", "delta_cyc_lo", "delta_cyc_hi",
         "delta_pct"]].round(3).to_string(index=False))
    print(where.round(3).to_string())
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
