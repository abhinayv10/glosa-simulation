"""Lankershim Blvd (M6, ADR-0019): real NGSIM trajectories against the models, and the advisory on a corridor
built from them. Every number is read from results/."""
from __future__ import annotations

import json

import pandas as pd
import streamlit as st
from common import RESULTS, require, theme_mode

from greenwave import summary
from greenwave.viz import charts
from greenwave.viz.theme import TOKENS

VAL, COR = RESULTS / "ngsim" / "validation", RESULTS / "ngsim" / "corridor"
require(VAL / "summary.json", script="scripts\\ngsim_validate.py")
require(COR / "effects.csv", COR / "realism.json", script="scripts\\ngsim_corridor.py")
mode = theme_mode()
tok = TOKENS[mode]
s = json.loads((VAL / "summary.json").read_text())
real = json.loads((COR / "realism.json").read_text())


def _ci(d: dict) -> str:
    lo, hi = d["ci95_median"] or (None, None)
    return f"{d['median']} ({lo} to {hi})" if lo is not None else str(d["median"])


st.title("Lankershim Blvd (real trajectories)")
st.caption("NGSIM Lankershim Boulevard, Los Angeles, 16 June 2005, 08:28–09:02: 0.1 s positions of every vehicle "
           "on 500 m with four signals, in congested morning traffic. Signal timing is not in the trajectory "
           "files, so nothing on this page uses green onset (the recorded timing is used on the Ghost-car page). "
           "Data: US DOT FHWA, doi:10.21949/1504477, CC BY-SA 3.0.")

st.subheader("What drivers really did, next to what the models assume")
la, br, qd, fc = (s["launch_from_standstill"], s["braking_to_stop"], s["queue_discharge"], s["free_cruising"])
limit = s["scenario_inputs"]["speed_limit_kmh"]
cols = st.columns(3)
for col, (title, d, models, unit) in zip(cols, (
        ("Launch from a queue: mean acceleration", la["mean_accel_mps2"],
         {"planner": la["model"]["planner_and_test_car_accel"], "SUMO traffic": la["model"]["sumo_background_accel"]},
         "m/s²"),
        ("Braking to a red: mean deceleration", br["mean_decel_mps2"],
         {"planner": br["model"]["planner_and_test_car_decel"], "SUMO traffic": br["model"]["sumo_background_decel"]},
         "m/s²"),
        ("Free cruise speed", fc["speed_kmh"], {"limit (assumed)": limit}, "km/h"))):
    lo, hi = d["ci95_median"] or (None, None)
    col.plotly_chart(charts.measured_vs_model(title, d["median"], lo, hi, models, unit, mode), width="stretch")
st.caption(f"Blue: the data's median with its 95% interval ({la['clean']} launches, {br['clean']} stops, "
           f"{fc['episodes']} free-cruise episodes). Grey diamonds: the values the planner and the SUMO traffic "
           "assume. Drivers here launch about as hard as the planner assumes but brake about half as hard, and "
           "few drive freely: in this congestion the 'free' speeds are mostly reached between queues.")
with st.expander("Table view, with the measures that have no model value"):
    rows = [
        ("Launch from a queue, mean acceleration (m/s²)", _ci(la["mean_accel_mps2"]), la["clean"],
         f"planner {la['model']['planner_and_test_car_accel']}, SUMO traffic {la['model']['sumo_background_accel']}"),
        ("Braking to a red, mean deceleration (m/s²)", _ci(br["mean_decel_mps2"]), br["clean"],
         f"planner {br['model']['planner_and_test_car_decel']}, SUMO traffic {br['model']['sumo_background_decel']}"),
        ("Queue discharge headway, 5th car on (s)", _ci(qd["saturation_headway_s"]), qd["saturation_headway_s"]["n"],
         "emerges from SUMO's car-following"),
        ("Start delay behind the car ahead (s)", _ci(qd["start_delay_s_positions_2plus"]),
         qd["start_delay_s_positions_2plus"]["n"], "-"),
        ("Free cruise speed (km/h)", _ci(fc["speed_kmh"]), fc["episodes"], f"limit {limit} assumed; few free cars"),
        ("Start-up lost time after green (s)", "not measurable", 0, "planner 1.0 (needs the signal timing)"),
    ]
    st.dataframe(pd.DataFrame(rows, columns=["Measure", "Data: median (95% CI)", "n", "Model"]), width="stretch",
                 hide_index=True)

st.subheader("Signal timing inferred from the trajectories (the M4 method)")
t = s["inferred_signal_timing"]
c1, c2 = st.columns(2)
c1.metric("Cycle found", f"{t['cycle_s']:.1f} s")
c2.metric("Cycle score at best / typical", f"{t['cycle_score_best']:.2f} / {t['cycle_score_median_over_40_150s']:.2f}")
cons = pd.DataFrame([dict(signal=k, **v) for k, v in t["consistency"]["signals"].items()])
st.markdown("**Crossings in the predicted red, second 15 minutes (%)**")
st.plotly_chart(charts.dumbbell(cons.assign(label=cons.signal, a=100 * cons.predicted_red_share,
                                            b=100 * cons.test_samples_in_predicted_red),
                                "% of crossings", mode, fmt=".1f",
                                names=("By chance (red share of time)", "Crossings in predicted red"),
                                colors=(tok["muted"], tok["series1"])), width="stretch")
st.caption("Timing inferred from the first 15-minute file, used to predict the second. If it were right, almost no "
           "crossing would fall in the predicted red. At I2 the misses are well over half of chance and at I3 above "
           "it: the signals change their timing from cycle to cycle, which a single inferred plan cannot follow "
           "(confirmed later by the recorded timing, ADR-0022).")
with st.expander("Table view"):
    st.dataframe(cons.rename(columns={"n_test": "crossings tested", "predicted_red_share": "red share (chance)",
                                      "test_samples_in_predicted_red": "crossings in predicted red",
                                      "green_end_from": "green end from", "n_cross_train": "cross-street samples"}),
                 width="stretch", hide_index=True,
                 column_config={k: st.column_config.NumberColumn(format="percent")
                                for k in ("red share (chance)", "crossings in predicted red")})

st.subheader("The advisory on a SUMO corridor built from the data")
st.caption("Southbound Lankershim: real stop-line spacing, lanes and flows, and a fixed plan inferred from the data "
           "(assumed: the real signals varied). 5 seeds × 51 test cars, each advised car paired with a car at the "
           "limit on the same traffic.")
obs, sim = real["observed_sb"], real["simulated_drive_at_limit_perfect"]
st.dataframe(pd.DataFrame([
    ("Observed (real southbound trips)", obs["n"], obs["travel_time_median_s"], obs["stops_mean"],
     obs["zero_stop_share"]),
    ("Simulated, driving at the limit", sim["n"], sim["travel_time_median_s"], sim["stops_mean"],
     sim["zero_stop_share"])], columns=["Stretch I4 → I1", "trips", "travel time median (s)", "stops per trip",
                                         "share without a stop"]), width="stretch", hide_index=True,
    column_config={"stops per trip": st.column_config.NumberColumn(format="%.3f"),
                   "travel time median (s)": st.column_config.NumberColumn(format="%.1f"),
                   "share without a stop": st.column_config.NumberColumn(format="percent")})
st.caption("The simulated corridor is easier than the real road: shorter trips and fewer stops.")
CORR = {"stops": ("stops per trip", "+.3f", ""), "wait": ("waiting time", "+.1f", " s"),
        "travel_time": ("travel time", "+.1f", " s"), "fuel_g": ("fuel", "+.2f", " g")}
INTERVALS = ("95% interval over trips", "95% interval over seeds")
grid = st.columns(2) + st.columns(2)
for col, (m, (title, fmt, unit)) in zip(grid, CORR.items()):
    d = summary.corridor_effects(RESULTS, m)
    with col:
        st.markdown(f"**Change in {title}{' (' + unit.strip() + ')' if unit else ''}**")
        st.plotly_chart(charts.effect_chart(d, f"advised minus at the limit{' (' + unit.strip() + ')' if unit else ''}",
                                            mode, fmt=fmt, unit=unit, interval_names=INTERVALS, height=190,
                                            show_legend=False), width="stretch")
st.caption("Dot: mean change; thick bar: 95% interval over trips; thin line: 95% interval over seeds. Stops do not "
           "fall; waiting does, but slower driving costs more travel time and fuel than it saves. A negative result "
           "(ADR-0019).")
with st.expander("Table view"):
    eff = pd.read_csv(COR / "effects.csv")
    e = eff[eff.metric.isin(["stops", "wait", "travel_time", "fuel_g", "broken_promises"])].copy()
    e["driver"] = e.level.map(lambda lv: "realistic" if lv == "realistic" else "perfect")
    st.dataframe(e[["driver", "metric", "base", "mean", "delta", "delta_lo", "delta_hi", "delta_seed_lo",
                    "delta_seed_hi", "delta_pct"]].rename(columns={
        "base": "at the limit", "mean": "advised", "delta": "change", "delta_lo": "trips: low",
        "delta_hi": "trips: high", "delta_seed_lo": "seeds: low", "delta_seed_hi": "seeds: high",
        "delta_pct": "change (%)"}), width="stretch", hide_index=True,
        column_config={k: st.column_config.NumberColumn(format="%.3f") for k in
                       ("at the limit", "advised", "change", "trips: low", "trips: high", "seeds: low",
                        "seeds: high")} | {"change (%)": st.column_config.NumberColumn(format="%+.1f%%")})
