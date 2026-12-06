"""Trip replay: an advised car and a drive-at-the-limit car on the fixed-time corridor, animated in 3D (three.js)
or 2D (Plotly)."""
from __future__ import annotations

import pickle

import pandas as pd
import streamlit as st
from common import RESULTS, ROOT, require, theme_mode

from greenwave.scenario import load_scenario
from greenwave.signals.fixed_time import FixedTimeForecaster
from greenwave.sim import corridor
from greenwave.viz.replay import replay_figure
from greenwave.viz.replay3d import replay3d_html

RES = RESULTS / "m2"
require(RES / "runs.pkl", script="scripts\\m2_robustness.py")
SCEN = "corridor_fixed"
VARIANTS = {
    "advised: exact plan + queue": "With queue model (deployed configuration)",
    "advised: exact plan": "Without queue model",
    "advised: exact plan + queue, realistic driver": "With queue model, realistic driver",
}


@st.cache_resource
def load():
    store = pickle.load(open(RES / "runs.pkl", "rb"))
    sc = load_scenario(ROOT / "scenarios" / f"{SCEN}.yaml")
    sl = corridor.eastbound_stop_lines(sc, ROOT / "build" / SCEN / "corridor.net.xml")
    return store, sc, sl, FixedTimeForecaster.from_scenario(sc)


store, sc, stop_lines, fc = load()
mode = theme_mode()

st.title("Trip replay")
st.caption("Two test cars leave at the same time on the fixed-time corridor: one follows the advice, one drives "
           "at the limit. They come from two separate simulation runs (M2, seed 1) with the same background "
           "demand: the same background cars enter at the same times, but they meet different test cars, so the "
           "traffic is similar, not identical. The cars are drawn in separate lanes. Background traffic and queues "
           "were not recorded, so they are not shown. Each light shows its state and the seconds until it changes "
           "(G / Y / R).")

c0, c1, c2 = st.columns([1, 2, 3])
view = c0.radio("View", ["3D", "2D"], horizontal=True)
label = c1.selectbox("Advice", list(VARIANTS.values()))
variant = next(k for k, v in VARIANTS.items() if v == label)
# a realistic advised driver is shown next to the same realistic driver without advice (fair baseline)
base = store[(SCEN, "drive at limit, realistic driver" if variant.endswith("realistic driver") else "drive at limit")]
departs = sorted(int(k.split("_")[1]) for k in base)
dep = c2.select_slider("Departure time (s)", options=departs, value=359 if 359 in departs else departs[0])

trips = {"advised": store[(SCEN, variant)].get(f"adv_{dep}"), "drive at limit": base.get(f"base_{dep}")}
if any(v is None for v in trips.values()):
    st.warning("One of the two trips did not finish in that run; pick another departure.")
    st.stop()

if view == "3D":
    st.iframe(replay3d_html(sc, stop_lines, fc, trips, mode), height=620)
    st.caption("Press Play (1×–20× real time) or drag the slider to scrub. The camera follows the advised car; "
               "drag to orbit around it, scroll to zoom, or switch to the other car, an overview of the whole "
               "3.85 km corridor, or a free camera. The ribbon behind each car is the path driven so far, "
               "coloured by speed (red stopped, green at the limit). The light above each stop line is the "
               "eastbound signal, with its state and seconds to the next change.")
else:
    fig = replay_figure(stop_lines, fc, trips, sc.timing.yellow_s, sc.corridor_length_m, mode)
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    st.caption("Press a play button (5×, 10× or 20× real time), or drag the slider to scrub. Direction of travel: "
               "left to right, 3.85 km.")

rows = {}
for name, lg in trips.items():
    m = lg.metrics()
    rows[name.capitalize()] = [m["stops"], round(m["wait"]), round(m["travel_time"]), round(m["fuel_g"], 1)]
st.dataframe(pd.DataFrame(rows, index=["Stops", "Time stopped (s)", "Travel time (s)", "Fuel (g)"]),
             width="content")
