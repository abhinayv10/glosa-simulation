"""Robustness (M2): queues, actuated signals, imperfect signal knowledge, realistic drivers."""
from __future__ import annotations

import json

import pandas as pd
import streamlit as st
from common import RESULTS, require, theme_mode

from greenwave.viz import charts

RES = RESULTS / "m2"
require(RES / "summary.csv", RES / "forecast_quality.json", script="scripts\\m2_robustness.py")
summary = pd.read_csv(RES / "summary.csv")
fq = pd.DataFrame(json.loads((RES / "forecast_quality.json").read_text())).T
mode = theme_mode()

METRICS = {"Stops per trip": ("stops", ".2f"), "Broken promises per trip": ("broken_promises", ".2f"),
           "Trips with no stop (%)": ("zero_stop_pct", ".0f"), "Time stopped (s)": ("wait_s", ".1f"),
           "Travel time (s)": ("travel_s", ".1f"), "Fuel (g)": ("fuel_g", ".1f")}


def robustness_pairs(d: pd.DataFrame, m: str) -> pd.DataFrame | None:
    """Each advised condition paired with the drive-at-limit row for the same kind of driver; None if the
    baselines have no value for this metric (broken promises)."""
    base = {"perfect": d[d.condition == "drive at limit"], "realistic": d[d.condition == "drive at limit, realistic driver"]}
    if base["perfect"].empty or base["perfect"][m].isna().all():
        return None
    rows = []
    for _, r in d[d.condition.str.startswith("advised: ")].iterrows():
        kind = "realistic" if r.condition.endswith("realistic driver") else "perfect"
        if base[kind].empty or pd.isna(r[m]):
            continue
        rows.append(dict(label=r.condition.removeprefix("advised: "), a=float(base[kind][m].iloc[0]), b=float(r[m])))
    return pd.DataFrame(rows) if rows else None


st.title("Robustness")
st.caption("Does the advice survive queues, actuated signals, imperfect signal knowledge and real drivers? "
           "51 departures on evaluation seed 1; the system learned from a different seed (101). "
           "A broken promise is a stop at a signal the advice had planned as green.")

c1, c2 = st.columns([1, 2])
scen = c1.radio("Corridor", ["corridor_fixed", "corridor_actuated"], horizontal=True,
                format_func=lambda s: "Fixed-time" if s.endswith("fixed") else "Actuated")
label = c2.radio("Metric", list(METRICS), horizontal=True)
m, fmt = METRICS[label]
d = summary[summary.scenario == scen]
pairs = robustness_pairs(d, m)
if pairs is not None:
    st.plotly_chart(charts.dumbbell(pairs, label, mode, fmt=fmt, names=("Drive at limit, same driver", "Advised"),
                                    from_zero=m in ("stops", "zero_stop_pct", "wait_s", "broken_promises")),
                    width="stretch")
    st.caption("Each advised condition next to its own baseline: driving at the limit with the same kind of driver "
               "(a realistic advised driver is compared with a realistic driver at the limit). Lower is better "
               "except for trips with no stop.")
else:
    st.plotly_chart(charts.condition_bars(d, m, label, mode, fmt), width="stretch")
    st.caption("Driving at the limit has no plan, so no promises to break: only advised conditions are shown.")

if scen.endswith("actuated"):
    st.subheader("How well each forecaster predicts green starts, 60 s ahead")
    st.dataframe(fq.rename(columns={"windows": "Greens", "start_MAE_s": "Start error, mean (s)",
                                    "start_p90_err_s": "Start error, p90 (s)",
                                    "reliable_start_not_early_%": "Reliable start not early (%)"}).round(2),
                 width="stretch")
    st.caption("The planner only relies on a green once it has started with probability p = 0.85, so the "
               "'reliable start' should be at or after the true start about 85% of the time or more.")

with st.expander("Table view"):
    st.dataframe(d.drop(columns="scenario"), width="stretch", hide_index=True)
