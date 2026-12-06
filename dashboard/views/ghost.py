"""Ghost-car replay (M7, ADR-0021): advice tested in the traffic that really happened on Lankershim Blvd."""
from __future__ import annotations

import json

import pandas as pd
import streamlit as st
from common import RESULTS, require

CAL, REP = RESULTS / "m7" / "calibration", RESULTS / "m7" / "replay"
require(CAL / "chosen.json", CAL / "held_out_lane.csv", script="scripts\\m7_calibrate.py")
require(REP / "effects.csv", REP / "realism.json", REP / "claims.json", script="scripts\\m7_replay.py")
chosen = json.loads((CAL / "chosen.json").read_text())
hol = pd.read_csv(CAL / "held_out_lane.csv")
rea = json.loads((REP / "realism.json").read_text())
cl = json.loads((REP / "claims.json").read_text())
eff = pd.read_csv(REP / "effects.csv")

st.title("Ghost-car replay on real trajectories")
st.caption("Each real southbound Lankershim trip (NGSIM, 16 June 2005) is replayed with a simulated car in place of "
           "the real one. It follows the recorded car ahead, obeys signal states reconstructed from the data, and "
           "drives with or without speed advice. Trips entering before 08:45 tuned the model; trips after 08:45 "
           "are the test. Real traffic does not react to the ghost. Data: US DOT FHWA, doi:10.21949/1504477, "
           "CC BY-SA 3.0.")

st.subheader("1. Signal states reconstructed from the vehicles")
s = hol.groupby("signal")[["crossings", "in_red", "in_red_after_tolerance", "red_share_of_time"]].agg(
    {"crossings": "sum", "in_red": "sum", "in_red_after_tolerance": "sum", "red_share_of_time": "mean"})
s["share in a red"] = (s.in_red_after_tolerance / s.crossings).round(3)
s["red share of time (chance)"] = s.red_share_of_time.round(3)
st.dataframe(s[["crossings", "in_red_after_tolerance", "share in a red", "red share of time (chance)"]]
             .rename(columns={"crossings": "crossings checked",
                              "in_red_after_tolerance": "inside a red (after 3 s of yellow)"}), width="stretch")
st.caption("Each lane's crossings checked against reds reconstructed from the other lanes. A correct "
           "reconstruction puts almost none inside a red; chance would put about the red share of time there. "
           "An estimate made by code from vehicle movements, not recorded timing.")

st.subheader("2. Does the unadvised ghost drive like the real drivers?")
p = chosen["idm"]
st.write(f"Car-following fitted on development trips: free speed {p['v0_kmh']:.0f} km/h, acceleration "
         f"{p['a']} m/s², comfortable braking {p['b']} m/s², time headway {p['T']} s.")
rows = []
for k, v in rea.items():
    if "/" in k:
        half, ua = k.split("/")
        rows.append({"trips": "development" if half == "dev" else "test", "unknown gaps as": ua, "n": v["n"],
                     "travel time, real (median s)": v["travel_time_real_median"],
                     "travel time, ghost (median s)": v["travel_time_ghost_median"],
                     "per-trip error (%)": v["travel_time_mae_pct"], "stops, real": v["stops_real"],
                     "stops, ghost": v["stops_ghost"], "fuel difference (%)": v["fuel_diff_pct"],
                     "passes gate": v["passes"]})
st.dataframe(pd.DataFrame(rows).round(2), width="stretch", hide_index=True)
st.caption(f"Gate (written before the test run): travel-time error ≤ {rea['gate']['max_travel_mae_pct']}% of the "
           f"real median, stops within {rea['gate']['max_stop_diff']}, fuel within {rea['gate']['max_fuel_diff_pct']}%. "
           f"Test half: {'passed' if rea['test_passes'] else 'failed'}.")

st.subheader("3. Advised minus unadvised ghost (test half)")
e = eff[(eff.half == "test") & eff.metric.isin(["stops", "travel_time", "fuel_g", "red_passes_after_yellow"])].copy()
e["advice from"] = e.forecaster.map({"oracle": "reconstructed timing (as live SPaT)",
                                      "plan": "inferred fixed plan"})
e["metric"] = e.metric.map({"stops": "stops per trip", "travel_time": "travel time (s)", "fuel_g": "fuel (g)",
                            "red_passes_after_yellow": "red passes after 3 s"})
e["interval (trips | cycles)"] = e.apply(lambda r: f"{r.delta_lo:+.2f} to {r.delta_hi:+.2f} | "
                                                   f"{r.delta_cyc_lo:+.2f} to {r.delta_cyc_hi:+.2f}", axis=1)
st.dataframe(e[["advice from", "unknown_as", "metric", "base", "mean", "delta", "interval (trips | cycles)",
                "delta_pct"]].round(3).rename(columns={"unknown_as": "unknown gaps as", "base": "unadvised",
                                                       "mean": "advised", "delta": "change", "delta_pct": "change (%)"}),
             width="stretch", hide_index=True)
verdict = []
for fc, c in cl["claims"].items():
    said = [k.replace("_", " ") for k, v in c.items() if v]
    label = {"oracle": "with reconstructed timing", "plan": "with the inferred plan"}[fc]
    verdict.append(f"**{label}**: {', '.join(said) if said else 'no clear effect'}")
st.markdown("Pre-registered reading: " + "; ".join(verdict) + f". {cl['reading'].capitalize()}.")

st.subheader("4. One trip, three ways")
DATA = RESULTS.parent / "data" / "ngsim" / "lankershim"
if not (DATA / "cache" / "frames.parquet").exists() and not (DATA / "raw" / "trajectories.csv").exists():
    st.info("Needs the NGSIM download on this machine (scripts/ngsim_download.py); per-vehicle data is not in the "
            "repository.")
    st.stop()


@st.cache_resource(show_spinner="Loading the Lankershim trajectories…")
def _replay():
    from greenwave import ngsim as N
    from greenwave.ghost import build_replay
    return build_replay(N.load(DATA / "raw" / "trajectories.csv", DATA / "cache" / "frames.parquet"))


import plotly.graph_objects as go  # noqa: E402

from greenwave.advisory import AdvisoryController  # noqa: E402
from greenwave.ghost import IDM, simulate  # noqa: E402
from greenwave.optimizer.band import BandConfig  # noqa: E402
from greenwave.optimizer.cost import PROFILES  # noqa: E402
from greenwave.signals.reconstructed import ReconstructedTimeline  # noqa: E402
from greenwave.traffic.queue import QueueModel  # noqa: E402
from greenwave.vehicle import VehicleParams  # noqa: E402

rp = _replay()
test_trips = list(rp.trips.index[rp.trips.half == "test"])
c1, c2 = st.columns(2)
trip = c1.selectbox("Test trip", test_trips, format_func=lambda t: f"trip {t}, enters at {rp.trips.t_enter[t]:.0f} s")
ua = c2.radio("Unknown gaps as", ["red", "green"], horizontal=True)
idm = IDM(v0=p["v0_kmh"] / 3.6, a=p["a"], b=p["b"], T=p["T"], s0=p["s0"])
sig = ReconstructedTimeline(rp.timeline, ua)
ctl = AdvisoryController([(s, rp.y_north - y) for s, y in rp.stop_lines], sig, BandConfig.for_limit(idm.v0),
                         VehicleParams(accel=idm.a, decel=idm.b), PROFILES["balanced"], QueueModel(dict(rp.clearance)))
runs = {"unadvised ghost": simulate(rp.frames[trip], rp.traffic, sig, rp.stop_lines, idm, rp.y_to - 12.0),
        "advised ghost (live timing)": simulate(rp.frames[trip], rp.traffic, sig, rp.stop_lines, idm, rp.y_to - 12.0,
                                                controller=ctl, y_north=rp.y_north)}
real = rp.frames[trip]
fig = go.Figure()
fig.add_scatter(x=real.t, y=rp.y_north - real.y, name="real driver", line=dict(color="#888", dash="dot"))
for (name, r), color in zip(runs.items(), ("#d1495b", "#00798c")):
    fig.add_scatter(x=r.t, y=rp.y_north - r.y, name=name, line=dict(color=color))
t0, t1 = float(real.t.min()) - 5, max(float(r.t.max()) for r in runs.values()) + 5
for sid, y in rp.stop_lines:
    for s, e in sig.reds[sid]:
        if e > t0 and s < t1:
            fig.add_shape(type="line", x0=max(s, t0), x1=min(e, t1), y0=rp.y_north - y, y1=rp.y_north - y,
                          line=dict(color="red", width=4))
fig.update_layout(xaxis_title="time (s)", yaxis_title="distance along the trip (m)", height=480,
                  yaxis=dict(tickvals=[rp.y_north - y for _, y in rp.stop_lines], ticktext=[s for s, _ in rp.stop_lines]))
st.plotly_chart(fig, width="stretch")
st.caption("Red bars: reconstructed reds at each stop line. Both ghosts follow the cars that were really ahead of "
           "this driver; the real driver's own line is shown for comparison. Pick any test trip; the first is shown "
           "by default, not one chosen to make a point.")
