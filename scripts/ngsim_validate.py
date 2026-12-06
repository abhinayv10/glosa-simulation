"""Lankershim stage 1 (ADR-0019): what real trajectories say about the models' driver and signal assumptions.

Input: data/ngsim/lankershim/raw/trajectories.csv (scripts/ngsim_download.py; NGSIM, US DOT FHWA, CC BY-SA 3.0).
Output: results/ngsim/validation/ (aggregates only; the per-vehicle data is not republished):
  summary.json                measures next to the model parameter each one checks, with sample sizes and
                              95% bootstrap intervals (resampling vehicles, seed 0)
  discharge_by_position.csv   queue discharge headway by position in the queue
  inferred_timing.csv         signal timing inferred from the trajectories with the M4 method (ADR-0015)
No signal timing is used anywhere: the official LADOT timing reports are not part of the download.

Usage: python scripts/ngsim_validate.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from greenwave import ngsim as N  # noqa: E402
from greenwave.manifest import write_manifest  # noqa: E402
from greenwave.signals.probe_inferred import _all_series, cycle_score, estimate_cycle, infer_phases  # noqa: E402
from greenwave.vehicle import VehicleParams  # noqa: E402
from greenwave.sim.ego import REALISTIC  # noqa: E402

DATA = ROOT / "data" / "ngsim" / "lankershim"
OUT = ROOT / "results" / "ngsim" / "validation"
SEED = 0
INTERGREEN_S = 5.0                  # yellow + all-red: the same standard value M4 assumes
T_SPLIT_S = 1019.8                  # 08:45:00 local, the start of the second 15-minute file (t = 0 at 08:28:00.2)
MIN_CROSS_SAMPLES = 50              # stage-2 plan: cross-street evidence needed to set the green end
SPEED_LIMIT_KMH = 56                # 35 mph, assumed: the posted limit is not in the dataset
SUMO_DEFAULT = dict(accel=2.6, decel=4.5, speed_dev=0.1)   # background "car" vType: SUMO defaults, speedDev 0.1


def boot_median(x, reps: int = 2000) -> list[float] | None:
    x = np.asarray(pd.Series(x).dropna())
    if len(x) < 5:
        return None
    rng = np.random.default_rng(SEED)
    m = np.median(rng.choice(x, size=(reps, len(x)), replace=True), axis=1)
    return [round(float(np.quantile(m, 0.025)), 3), round(float(np.quantile(m, 0.975)), 3)]


def dist(x, scale: float = 1.0, nd: int = 2) -> dict:
    x = pd.Series(x).dropna() * scale
    return dict(n=int(len(x)), median=round(float(x.median()), nd), ci95_median=boot_median(x),
                p25=round(float(x.quantile(0.25)), nd), p75=round(float(x.quantile(0.75)), nd))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    prov = json.loads((DATA / "raw" / "provenance.json").read_text())
    df = N.load(DATA / "raw" / "trajectories.csv", DATA / "cache" / "frames.parquet")
    lines = N.stop_lines(df)
    cr = N.crossings(df, lines)
    dis = N.discharge(cr)
    la, br = N.launches(df, cr), N.brakings(df, cr)
    ep = N.cruise_episodes(df)
    off = N.driver_offsets(ep)
    ct = N.corridor_trips(df, {k: v for k, v in lines.items() if k != (1, N.NB)}, cr)
    veh = VehicleParams()

    by_pos = dis.groupby("position").agg(n=("headway", "count"), headway_median_s=("headway", "median"),
                                         headway_mean_s=("headway", "mean"),
                                         start_delay_median_s=("start_delay", "median")).round(3)
    by_pos.to_csv(OUT / "discharge_by_position.csv")
    sat = N.saturation_headway(dis)
    sat_h = dis[dis.position >= 5].headway

    ev = N.m4_events(df, cr)
    cycle = estimate_cycle(ev)
    series = _all_series(ev, 10)
    grid = np.arange(40.0, 150.01, 0.5)
    scores = np.array([cycle_score(series, c) for c in grid])
    ph = infer_phases(ev, cycle, INTERGREEN_S)
    timing = pd.DataFrame([dict(signal=p.signal_id, green_start_phase_s=round(p.green_start, 2),
                                green_end_phase_s=round(p.green_end, 2), main_green_s=round(p.green(cycle), 2),
                                green_end_from=p.end_source, n_main_samples=p.n_main, n_cross_samples=p.n_cross)
                           for p in ph.values()])
    timing.to_csv(OUT / "inferred_timing.csv", index=False)

    # Stage-2 inputs (ADR-0019): test cars drive SB, so the plan comes from SB crossings only
    span = float(df.t.max() - df.t.min())
    ev_sb = N.m4_events(df, cr[cr.direction == N.SB])
    cycle_sb = round(estimate_cycle(ev_sb), 1)
    ph_sb = infer_phases(ev_sb, cycle_sb, INTERGREEN_S)
    # Green end from the cross street only where its evidence is not thin: with 23-25 samples (I3, I4) the M4
    # rule gave an I3 green that predicted the second half worse than chance; the main road's own last green
    # sample is used there instead (an underestimate of green, the safe direction, ADR-0015).
    main_only = infer_phases({k: [e for e in v if e.movement == "main"] for k, v in ev_sb.items()}, cycle_sb,
                             INTERGREEN_S)
    ph_sb = {k: (p if p.n_cross >= MIN_CROSS_SAMPLES else main_only[k]) for k, p in ph_sb.items()}
    fl = N.flows_vph(cr, span)
    mid = df[(df.direction == N.SB) & (df.int_id == 0) & (df.movement == N.THROUGH) & df.lane.between(1, 9)]
    lane_share = mid.lane.value_counts(normalize=True)
    n_cross_i2 = sum(e.movement == "cross" for e in ev["I2"])
    inputs = {
        "cycle_s": cycle_sb,
        "signals_sb": [dict(signal=p.signal_id, stop_line_y_m=lines[(int(p.signal_id[1:]), N.SB)],
                            green_start_phase_s=round(p.green_start, 2), main_green_s=round(p.green(cycle_sb), 2),
                            green_end_from=p.end_source, n_main=p.n_main, n_cross=p.n_cross)
                       for p in ph_sb.values()],
        "consistency_sb": N.timing_consistency(ev_sb, T_SPLIT_S, INTERGREEN_S),
        "north_end_m": round(float(df[df.direction.isin(N.MAIN_DIRS)].y.max()), 1),
        "main_lanes": int((lane_share >= 0.05).sum()),
        "flow_sb_vph": fl[(4, N.SB)], "flow_nb_vph": fl[(2, N.NB)],
        "cross_each_vph": int(round(n_cross_i2 / span * 3600 / 2)),
        "speed_limit_kmh": SPEED_LIMIT_KMH,
        "notes": {
            "flows": "through vehicles per hour across the first fully observed stop line: SB at I4, NB at I2",
            "cross_each_vph": "cross-street entries at I2 (the only cross street well in view), per direction; "
                              "applied to all four signals",
            "speed_limit_kmh": "assumed (35 mph); the posted limit is not in the dataset",
            "main_lanes": "SB through lanes used by at least 5% of mid-block through samples",
            "signals_sb": f"M4 inference on SB crossings; green end from cross-street entries only with >= "
                          f"{MIN_CROSS_SAMPLES} of them, else from the last SB green sample. One plan for the "
                          "whole half hour, which the split-half check says the real signals did not follow",
        },
    }

    lc, bc = la[la.clean], br[br.clean]
    summary = {
        "data": {"source": prov["dataset"], "doi": prov["doi"], "licence": prov["licence"],
                 "rows": prov["rows"], "sha256": prov["sha256"], "trips": int(df.trip.nunique()),
                 "period_local": "2005-06-16 08:28:00 to 09:02:27 (two 15-minute files)",
                 "conditions": "described by the data provider as primarily congested"},
        "stop_lines_m": {f"I{k}_{'NB' if d == N.NB else 'SB'}": y for (k, d), y in sorted(lines.items())},
        "crossings": cr.groupby(["k", "direction"]).agg(n=("trip", "size"), stopped_share=("stopped", "mean"))
                       .round(3).reset_index().to_dict("records"),
        "queue_discharge": {
            "sequences": int((dis.position == 1).sum()),
            "saturation_headway_s": dict(dist(sat_h), mean=round(sat["mean_s"], 3)),
            "saturation_flow_vphpl": round(sat["flow_vphpl"], 0),
            "start_delay_s_positions_2plus": dist(dis.start_delay),
            "note": "headway between successive stop-line crossings of queued vehicles in one lane; position 5 "
                    "onward is stable discharge (HCM). Start delay: how long after its leader began to move a "
                    "queued vehicle began to move.",
        },
        "launch_from_standstill": {
            "definition": f"queue heads, mean acceleration while smoothed speed rises {N.V_START} -> "
                          f"{N.LAUNCH_TO} m/s, uninterrupted launches only",
            "candidates": int(len(la)), "clean": int(len(lc)),
            "mean_accel_mps2": dist(lc.accel), "peak_accel_mps2": dist(lc.peak_accel),
            "model": {"planner_and_test_car_accel": veh.accel, "sumo_background_accel": SUMO_DEFAULT["accel"]},
        },
        "braking_to_stop": {
            "definition": f"queue heads, mean deceleration while smoothed speed falls {N.LAUNCH_TO} -> "
                          f"{N.V_START} m/s before the stop, uninterrupted only",
            "candidates": int(len(br)), "clean": int(len(bc)),
            "mean_decel_mps2": dist(bc.decel), "peak_decel_mps2": dist(bc.peak_decel),
            "model": {"planner_and_test_car_decel": veh.decel, "sumo_background_decel": SUMO_DEFAULT["decel"]},
        },
        "free_cruising": {
            "definition": f"main-road through, mid-block, time headway > {N.FREE_HEADWAY_S} s or no leader, "
                          f"|acceleration| < {N.CRUISE_ACC} m/s^2 for >= {N.MIN_CRUISE_S} s",
            "episodes": int(len(ep)), "drivers": int(len(off)),
            "speed_kmh": dist(ep.v_mean, 3.6, 1),
            "speed_p85_kmh": round(float(ep.v_mean.quantile(0.85) * 3.6), 1),
            "driver_offset_sd_kmh": round(float(off.std() * 3.6), 2),
            "model": {"realistic_driver_bias_sd_kmh": REALISTIC.bias_sd_kmh,
                      "sumo_background_speed_dev": SUMO_DEFAULT["speed_dev"]},
            "caveat": "few vehicles cruise freely in this congested half hour and blocks are 80-200 m long, so "
                      "these speeds are mostly reached on the way between queues, not chosen cruise speeds",
        },
        "corridor_trips": {
            "definition": "through trips that crossed every observed stop line of their direction (NB: I2-I4, "
                          "I1 is at the NB entry; SB: I4-I1); stops counted with the simulation's rule",
            **{("NB" if d == N.NB else "SB"): dict(n=int(len(g)), travel_time_s=dist(g.travel_time, nd=1),
                                                   stops_mean=round(float(g.stops.mean()), 3),
                                                   zero_stop_share=round(float((g.stops == 0).mean()), 3))
               for d, g in ct.groupby("direction")},
        },
        "inferred_signal_timing": {
            "method": "M4 probe inference (ADR-0015) on all main-road crossings and cross-street entries",
            "cycle_s": round(cycle, 2),
            "cycle_score_best": round(float(scores.max()), 3),
            "cycle_score_median_over_40_150s": round(float(np.median(scores)), 3),
            "signals": timing.to_dict("records"),
            "consistency": N.timing_consistency(ev, T_SPLIT_S, INTERGREEN_S),
            "ground_truth": "not available: the LADOT timing sheets and cycle-by-cycle split reports are on the "
                            "US DOT Research Data Exchange, which needs a registered account",
        },
        "scenario_inputs": inputs,
        "speed_distribution_kmh": {"p50": round(float(df[df.direction.isin(N.MAIN_DIRS) & (df.vs > 1)].vs.median() * 3.6), 1),
                                   "p95": round(float(df[df.direction.isin(N.MAIN_DIRS)].vs.quantile(0.95) * 3.6), 1)},
        "not_measurable_here": {
            "startup_lost_s": f"model {veh.startup_lost_s} s from green onset to the first queued vehicle "
                              "moving; needs the signal timing (green onset), which the download lacks",
        },
    }
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2, default=float))
    write_manifest(OUT, ROOT, __file__, {"bootstrap": SEED},
                   {"input_sha256": prov["sha256"], "stop_speed": N.STOP_SPEED, "halt_speed": N.HALT_SPEED,
                    "queue_head_m": N.QUEUE_HEAD_M, "launch_to": N.LAUNCH_TO, "v_start": N.V_START,
                    "free_headway_s": N.FREE_HEADWAY_S, "cruise_acc": N.CRUISE_ACC,
                    "smooth_frames": N.SMOOTH_FRAMES, "intergreen_s": INTERGREEN_S, "t_split_s": T_SPLIT_S})
    print(json.dumps({k: summary[k] for k in ("queue_discharge", "launch_from_standstill", "braking_to_stop",
                                              "free_cruising", "corridor_trips")}, indent=1, default=float))
    print(json.dumps(summary["inferred_signal_timing"], indent=1, default=float))
    print(json.dumps(summary["scenario_inputs"], indent=1, default=float), summary["speed_distribution_kmh"])


if __name__ == "__main__":
    main()
