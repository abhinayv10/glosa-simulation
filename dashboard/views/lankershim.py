"""Lankershim Blvd (M6, ADR-0019): real NGSIM trajectories against the models, and the advisory on a corridor
built from them."""
from __future__ import annotations

import json

import pandas as pd
import streamlit as st
from common import RESULTS, require

VAL, COR = RESULTS / "ngsim" / "validation", RESULTS / "ngsim" / "corridor"
require(VAL / "summary.json", script="scripts\\ngsim_validate.py")
require(COR / "effects.csv", COR / "realism.json", script="scripts\\ngsim_corridor.py")
s = json.loads((VAL / "summary.json").read_text())
real = json.loads((COR / "realism.json").read_text())
eff = pd.read_csv(COR / "effects.csv")


def _ci(d: dict) -> str:
    lo, hi = d["ci95_median"] or (None, None)
    return f"{d['median']} ({lo}–{hi})" if lo is not None else str(d["median"])


st.title("Lankershim Blvd (real trajectories)")
st.caption("NGSIM Lankershim Boulevard, Los Angeles, 16 June 2005, 08:28–09:02: 0.1 s positions of every vehicle "
           "on 500 m with four signals, in congested morning traffic. The public download has no signal timing, so "
           "nothing here uses green onset. Data: US DOT FHWA, doi:10.21949/1504477, CC BY-SA 3.0.")

st.subheader("What drivers really did, next to what the models assume")
la, br, qd, fc = (s["launch_from_standstill"], s["braking_to_stop"], s["queue_discharge"], s["free_cruising"])
rows = [
    ("Launch from a queue, mean acceleration (m/s²)", _ci(la["mean_accel_mps2"]), la["clean"],
     f"planner {la['model']['planner_and_test_car_accel']}, SUMO traffic {la['model']['sumo_background_accel']}"),
    ("Braking to a red, mean deceleration (m/s²)", _ci(br["mean_decel_mps2"]), br["clean"],
     f"planner {br['model']['planner_and_test_car_decel']}, SUMO traffic {br['model']['sumo_background_decel']}"),
    ("Queue discharge headway, 5th car on (s)", _ci(qd["saturation_headway_s"]), qd["saturation_headway_s"]["n"],
     "emerges from SUMO's car-following"),
    ("Start delay behind the car ahead (s)", _ci(qd["start_delay_s_positions_2plus"]),
     qd["start_delay_s_positions_2plus"]["n"], "-"),
    ("Free cruise speed (km/h)", _ci(fc["speed_kmh"]), fc["episodes"], "limit 56 assumed; few free cars"),
    ("Start-up lost time after green (s)", "not measurable", 0, "planner 1.0 (needs the signal timing)"),
]
st.dataframe(pd.DataFrame(rows, columns=["Measure", "Data: median (95% CI)", "n", "Model"]), width="stretch",
             hide_index=True)

st.subheader("Signal timing from the trajectories (the M4 method)")
t = s["inferred_signal_timing"]
c1, c2 = st.columns(2)
c1.metric("Cycle found", f"{t['cycle_s']:.1f} s")
c2.metric("Cycle score at best / typical", f"{t['cycle_score_best']:.2f} / {t['cycle_score_median_over_40_150s']:.2f}")
cons = pd.DataFrame([dict(signal=k, **v) for k, v in t["consistency"]["signals"].items()])
cons = cons.rename(columns={"n_test": "crossings tested", "predicted_red_share": "red share (chance)",
                            "test_samples_in_predicted_red": "crossings in predicted red",
                            "green_end_from": "green end from", "n_cross_train": "cross-street samples"})
st.dataframe(cons, width="stretch", hide_index=True)
st.caption("Timing inferred from the first 15-minute file, used to predict the second. If it were right, almost no "
           "crossing would fall in the predicted red; at I2 and I3 the misses are near or above chance. The signals "
           "seem to change their timing from cycle to cycle, which a single inferred plan cannot follow.")

st.subheader("The advisory on a SUMO corridor built from the data")
st.caption("Southbound Lankershim: real stop-line spacing, lanes and flows, and a fixed plan inferred from the data "
           "(assumed: the real signals varied). 5 seeds × 51 test cars, each advised car paired with a car at the "
           "limit on the same traffic.")
obs, sim = real["observed_sb"], real["simulated_drive_at_limit_perfect"]
st.dataframe(pd.DataFrame([
    ("Observed (real SB trips)", obs["n"], obs["travel_time_median_s"], obs["stops_mean"], obs["zero_stop_share"]),
    ("Simulated, driving at the limit", sim["n"], sim["travel_time_median_s"], sim["stops_mean"],
     sim["zero_stop_share"])], columns=["Stretch I4 → I1", "trips", "travel time median (s)", "stops per trip",
                                         "share without a stop"]), width="stretch", hide_index=True)
e = eff[eff.metric.isin(["stops", "wait", "travel_time", "fuel_g", "broken_promises"])].copy()
e["driver"] = e.level.map(lambda lv: "realistic" if lv == "realistic" else "perfect")
e["interval (trips | seeds)"] = e.apply(lambda r: f"{r.delta_lo:+.2f} to {r.delta_hi:+.2f} | "
                                                  f"{r.delta_seed_lo:+.2f} to {r.delta_seed_hi:+.2f}", axis=1)
st.dataframe(e[["driver", "metric", "base", "mean", "delta", "interval (trips | seeds)", "delta_pct"]].round(3),
             width="stretch", hide_index=True)
st.caption("Advised minus driving at the limit. Stops do not fall; waiting does, but slower driving costs more travel "
           "time and fuel than it saves. A negative result (ADR-0019).")
