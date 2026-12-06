"""Overview: what the project found, in one page. Every number is read from results/ (greenwave.summary)."""
from __future__ import annotations

import streamlit as st
from common import RESULTS, require, theme_mode

from greenwave import summary
from greenwave.viz import charts

require(RESULTS / "m5" / "effects.csv", script="scripts\\m5_matrix.py")
require(RESULTS / "ngsim" / "corridor" / "effects.csv", script="scripts\\ngsim_corridor.py")
require(RESULTS / "m7" / "replay" / "effects.csv", script="scripts\\m7_replay.py")
mode = theme_mode()
stops = summary.effects(RESULTS, "stops")
INTERVALS = ("95% interval over trips", "95% interval over seeds (simulation) or signal cycles (real traffic)")

st.title("GLOSA: does speed advice at traffic lights work?")
st.markdown("A car is told which speed to hold so that it reaches the next lights on green "
            "(**G**reen **L**ight **O**ptimal **S**peed **A**dvisory). The advice was built and tuned in "
            "simulation, then tested on real traffic: 662 recorded trips on Lankershim Blvd, Los Angeles.")

sim = stops[stops.label == "Fixed-time signals"].iloc[0]
m6 = stops[stops.label == "Perfect driver"].iloc[0]
real = stops.iloc[-1]
c = st.columns(3)
c[0].metric("In simulation", f"{sim.est:+.0f}% stops", help="Synthetic 8-signal corridor in SUMO, deployed "
            "configuration, against driving at the limit on the same traffic (M5).")
c[0].caption("Synthetic corridor, fixed-time signals: the advice removes most stops.")
c[1].metric("Simulated Lankershim", f"{m6.est:+.0f}% stops", help="A SUMO corridor built from the Lankershim "
            "data, with a fixed plan inferred from it (M6).")
c[1].caption("A SUMO copy of the real road: no clear effect (the trip interval includes zero).")
c[2].metric("Real Lankershim traffic", f"{real.est:+.0f}% stops", help=f"Ghost-car replay, {real.label} (M7).")
c[2].caption("A simulated car in the traffic that really happened, with the signal timing LADOT recorded: the "
             "advice adds stops.")

st.subheader("The advice's effect on stops, everywhere it was tested")
st.plotly_chart(charts.effect_chart(stops, "change in stops per trip, % of the unadvised mean", mode, fmt="+.0f",
                                    group_col="group", interval_names=INTERVALS, unit="%",
                                    hint=("fewer stops", "more stops")), width="stretch")
st.caption("Advised minus unadvised on the same traffic. Best-case advice in every row: exact or live signal "
           "timing. The intervals are the effect's 95% intervals divided by the unadvised mean.")

left, right = st.columns(2)
for col, metric, title in ((left, "travel_time", "travel time"), (right, "fuel_g", "fuel")):
    d = summary.effects(RESULTS, metric)
    with col:
        st.markdown(f"**Change in {title}, % of the unadvised mean**")
        st.plotly_chart(charts.effect_chart(d, f"change in {title} (%)", mode, fmt="+.1f", group_col="group",
                                            interval_names=INTERVALS, unit="%", height=380, show_values=False,
                                            show_legend=False),
                        width="stretch")
st.caption("In every setting the advised car is slower: it slows down to arrive on green. In simulation that buys "
           "fewer stops and less fuel; in real traffic it buys neither.")

st.subheader("Why the difference (likely, not proven: ADR-0021)")
st.markdown(
    "- **Real traffic is denser and the blocks are short** (119-193 m). The car is almost always behind a "
    "platoon, so its arrival time is set by the cars ahead, not by its own speed.\n"
    "- **The planner is cautious.** It ignores the first 1 s and last 2 s of each green and waits for the usual "
    "queue to clear, so it gives up on greens that a driver at full speed behind the platoon still makes.\n"
    "- **The signals vary cycle to cycle.** A fixed plan inferred from the data fails a split-half check; advice "
    "from it is worse again (Ghost-car page).")

with st.expander("Table view"):
    for metric, title in summary.METRICS.items():
        st.markdown(f"**{title}** (% of the unadvised mean)")
        st.dataframe(summary.effects(RESULTS, metric).round(1), width="stretch", hide_index=True)

st.subheader("Where to look next")
for page, text in (("views/matrix.py", "Evaluation matrix: which design dials matter, in simulation"),
                   ("views/replay.py", "Trip replay: one advised trip in 3D"),
                   ("views/ghost.py", "Ghost-car replay: the real-traffic test and the recorded signal timing")):
    st.page_link(page, label=text)
