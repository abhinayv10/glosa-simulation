"""Ghost-car replay (M7, ADR-0021 and ADR-0022): advice tested in the traffic that really happened on Lankershim
Blvd. Every number is read from results/; the one-trip chart at the end needs the NGSIM download."""
from __future__ import annotations

import json

import pandas as pd
import streamlit as st
from common import RESULTS, require, theme_mode

from greenwave import summary
from greenwave.viz import charts
from greenwave.viz.theme import STATUS_CRITICAL, STATUS_GOOD, TOKENS

CAL, REP, RECD = RESULTS / "m7" / "calibration", RESULTS / "m7" / "replay", RESULTS / "m7" / "recorded"
require(CAL / "chosen.json", CAL / "held_out_lane.csv", script="scripts\\m7_calibrate.py")
require(REP / "effects.csv", REP / "realism.json", REP / "claims.json", script="scripts\\m7_replay.py")
require(RECD / "effects.csv", RECD / "claims.json", RECD / "alignment.csv", script="scripts\\m7_recorded.py")
mode, tok = theme_mode(), TOKENS[theme_mode()]
chosen = json.loads((CAL / "chosen.json").read_text())
p = chosen["idm"]
hol = pd.read_csv(CAL / "held_out_lane.csv")
rea = json.loads((REP / "realism.json").read_text())
cl = json.loads((REP / "claims.json").read_text())
rr = json.loads((RECD / "realism.json").read_text())
rc = json.loads((RECD / "claims.json").read_text())
al = pd.read_csv(RECD / "alignment.csv", dtype={"controller": str})
si = pd.read_csv(RECD / "stand_in_check.csv")
INTERVALS = ("95% interval over trips", "95% interval over signal cycles")
UNITS = {"stops": ("stops per trip", "+.3f", ""), "travel_time": ("travel time", "+.1f", " s"),
         "fuel_g": ("fuel", "+.2f", " g")}
eff = {m: summary.ghost_effects(RESULTS, m) for m in UNITS}

st.title("Ghost-car replay on real traffic")
st.caption("Each real southbound Lankershim trip (NGSIM, 16 June 2005) is replayed with a simulated car in place of "
           "the real one. It follows the recorded car ahead, obeys the signals, and drives with or without speed "
           "advice. Trips entering before 08:45 tuned the model; the 322 trips after 08:45 are the test. Real "
           "traffic does not react to the ghost. Data: US DOT FHWA, doi:10.21949/1504477, CC BY-SA 3.0; signal "
           "timing: LADOT ATSAC split-monitor reports in the same package.")

best = {m: eff[m].iloc[0] for m in UNITS}     # recorded timing, live signal data
c = st.columns(3)
for col, (m, (title, fmt, unit)) in zip(c, UNITS.items()):
    r = best[m]
    col.metric(f"Change in {title}", f"{r.est:{fmt}}{unit}", help=f"Test half, advice from the recorded LADOT timing "
               f"used as live signal data. Unadvised mean {r.base:.3g}{unit}; 95% interval over trips "
               f"{r.lo:{fmt}} to {r.hi:{fmt}}, over signal cycles {r.lo2:{fmt}} to {r.hi2:{fmt}}.")
    col.caption(f"{100 * r.est / r.base:+.1f}% of the unadvised {r.base:.3g}{unit}")
st.markdown("With the timing LADOT recorded, used as if it were live signal data, the advised ghost makes **more** "
            "stops, takes longer and burns more fuel than the unadvised ghost in the same traffic.")

st.subheader("1. Advised minus unadvised ghost, by where the advice gets its signal timing")
st.plotly_chart(charts.effect_chart(eff["stops"], "change in stops per trip", mode, fmt="+.3f", group_col="group",
                                    interval_names=INTERVALS, hint=("fewer stops", "more stops")), width="stretch")
left, right = st.columns(2)
for col, m in ((left, "travel_time"), (right, "fuel_g")):
    title, fmt, unit = UNITS[m]
    with col:
        st.markdown(f"**Change in {title}{' (' + unit.strip() + ')' if unit else ''}**")
        st.plotly_chart(charts.effect_chart(eff[m], f"change in {title} ({unit.strip()})", mode, fmt=fmt,
                                            group_col="group", interval_names=INTERVALS, unit=unit, height=380,
                                            show_values=False, show_legend=False), width="stretch")


def _verdict(claims: dict, labels: dict) -> str:
    out = []
    for fc, c_ in claims["claims"].items():
        said = [k.replace("_", " ") for k, v in c_.items() if v]
        out.append(f"**{labels[fc]}**: {', '.join(said) if said else 'no clear effect'}")
    return "; ".join(out)


st.markdown("Pre-registered reading, test half. Recorded timing (ADR-0022): "
            + _verdict(rc, {"oracle": "live signal data", "plan": "inferred plan"})
            + ". Reconstructed timing (ADR-0021): "
            + _verdict(cl, {"oracle": "live signal data", "plan": "inferred plan"})
            + ". A claim needs both intervals on the same side of zero.")
with st.expander("Table view"):
    for m, (title, fmt, unit) in UNITS.items():
        d = eff[m]
        st.markdown(f"**{title}**{' (' + unit.strip() + ')' if unit else ''}")
        st.dataframe(pd.DataFrame({
            "signal timing": d.group, "advice from": d.label, "unadvised": d.base, "advised": d.advised,
            "change": d.est, "trips: low": d.lo, "trips: high": d.hi, "cycles: low": d.lo2, "cycles: high": d.hi2,
            "change (% of unadvised)": 100 * d.est / d.base}),
            width="stretch", hide_index=True,
            column_config={k: st.column_config.NumberColumn(format="%.3f" if m == "stops" else "%.2f")
                           for k in ("unadvised", "advised", "change", "trips: low", "trips: high", "cycles: low",
                                     "cycles: high")} | {"change (% of unadvised)": st.column_config.NumberColumn(
                                         format="%+.1f%%")})
    st.caption("Red-light passes and plan counts are in the results files (results/m7/*/effects.csv).")

st.subheader("2. Can the signal timing be trusted?")
st.write("LADOT's reports give the green each signal served in every cycle. Each signal's report was aligned to "
         "the trajectories with one clock shift, fitted on the development half; the test half then checks it. "
         "If the alignment is right, almost no car crosses deep in a red and almost no car stands at the line in "
         "a green. Chance: the same counts with the report slid to every other shift.")
a = al.assign(label=al.signal + " (controller " + al.controller + ")")
cl1, cl2 = st.columns(2)
with cl1:
    st.markdown("**Crossings more than 3 s into a red (test half, %)**")
    st.plotly_chart(charts.dumbbell(a.assign(a=100 * a.test_late_chance, b=100 * a.test_late), "% of crossings",
                                    mode, fmt=".1f", names=("By chance", "Aligned report"),
                                    colors=(tok["muted"], tok["series1"])), width="stretch")
with cl2:
    st.markdown("**Cars standing more than 4 s into a green (test half, %)**")
    st.plotly_chart(charts.dumbbell(a.assign(a=100 * a.test_standing_chance, b=100 * a.test_standing_in_green),
                                    "% of standing time", mode, fmt=".1f", names=("By chance", "Aligned report"),
                                    colors=(tok["muted"], tok["series1"])), width="stretch")

win_path = RECD / "timing_window.csv"
if win_path.exists():
    win = pd.read_csv(win_path)
    sig = st.radio("Signal", sorted(win.signal.unique()), horizontal=True, key="timeline_signal")
    st.plotly_chart(charts.signal_timeline(win[win.signal == sig], mode), width="stretch")
    st.caption(f"Four cycles of the test half at {sig}. Top: the reds LADOT recorded (after alignment) and the reds "
               "M7 reconstructed from the vehicles, with the gaps it could not call. Bottom: cars crossing the "
               "southbound stop line per 2 s and cars standing at it, counted over all vehicles "
               "(scripts/m7_timing_window.py; counts only, no individual vehicles).")

st.markdown("**How good was the reconstruction M7 used before the recorded timing?** Share of each signal's "
            "recorded red that the reconstruction called red, unknown or green, whole half hour:")
st.plotly_chart(charts.share_bars(si.assign(label=si.signal),
                                  [("recorded_red_called_red", "called red", STATUS_CRITICAL),
                                   ("recorded_red_called_unknown", "called unknown", tok["muted"]),
                                   ("recorded_red_called_green", "called green", STATUS_GOOD)],
                                  "share of the recorded red", mode), width="stretch")
st.caption(f"Of what it did call red, {100 * si.reconstructed_red_that_is_recorded_red.min():.0f}-"
           f"{100 * si.reconstructed_red_that_is_recorded_red.max():.0f}% was recorded red: its reds were right, "
           "but it missed part of each red.")
with st.expander("Table view"):
    st.dataframe(al[["signal", "controller", "phase", "shift_s", "test_crossings", "test_late", "test_late_chance",
                     "test_standing_in_green", "test_standing_chance"]].rename(columns={
        "shift_s": "clock shift (s)", "test_crossings": "crossings (test)", "test_late": "late in red",
        "test_late_chance": "late, by chance", "test_standing_in_green": "standing in green",
        "test_standing_chance": "standing, by chance"}), width="stretch", hide_index=True,
        column_config={k: st.column_config.NumberColumn(format="percent") for k in
                       ("late in red", "late, by chance", "standing in green", "standing, by chance")})
    st.dataframe(si.rename(columns={
        "recorded_red_share": "recorded red", "reconstructed_red_share": "reconstructed red",
        "unknown_share": "unknown", "reconstructed_red_that_is_recorded_red": "reconstructed red that is recorded red",
        "recorded_red_called_red": "recorded red called red", "recorded_red_called_unknown": "… called unknown",
        "recorded_red_called_green": "… called green"}), width="stretch", hide_index=True,
        column_config={k: st.column_config.NumberColumn(format="percent") for k in si.columns if k != "signal"} |
        {"recorded red": st.column_config.NumberColumn("recorded red (share of time)", format="percent")})
    s_ = hol.groupby("signal")[["crossings", "in_red_after_tolerance", "red_share_of_time"]].agg(
        {"crossings": "sum", "in_red_after_tolerance": "sum", "red_share_of_time": "mean"})
    s_["share in a red"] = s_.in_red_after_tolerance / s_.crossings
    st.markdown("Before the recorded timing (M7): each lane's crossings checked against reds reconstructed from "
                "the other lanes.")
    st.dataframe(s_.rename(columns={"crossings": "crossings checked",
                                    "in_red_after_tolerance": "inside a red (after 3 s of yellow)",
                                    "red_share_of_time": "red share of time (chance)"}), width="stretch",
                 column_config={k: st.column_config.NumberColumn(format="percent")
                                for k in ("share in a red", "red share of time (chance)")})

st.subheader("3. Does the unadvised ghost drive like the real drivers?")
st.write(f"Car-following fitted on development trips (recorded timing): free speed {p['v0_kmh']:.0f} km/h, "
         f"acceleration {p['a']} m/s², comfortable braking {p['b']} m/s², time headway {p['T']} s. The same values "
         "were chosen with the reconstructed timing.")
g, t = rr["gate"], rr["test"]
c = st.columns(3)
c[0].metric("Travel-time error, per trip", f"{t['travel_time_mae_pct']:.1f}%",
            help="Mean absolute error of the ghost's travel time, % of the real median, test half.")
c[0].caption(f"Gate: at most {g['max_travel_mae_pct']:.0f}%")
c[1].metric("Stops per trip, ghost vs real", f"{t['stops_ghost']:.3f} vs {t['stops_real']:.3f}")
c[1].caption(f"Gate: within {g['max_stop_diff']}")
c[2].metric("Fuel, ghost vs real", f"{t['fuel_diff_pct']:+.1f}%")
c[2].caption(f"Gate: within {g['max_fuel_diff_pct']:.0f}%")
st.caption(f"Recorded timing, test half ({t['n']} trips). The gate was written before the test run; it "
           f"{'passed' if rr['test_passes'] else 'failed'}.")
with st.expander("Table view, all runs"):
    rows = []
    runs = [("recorded", h, rr[h]) for h in ("dev", "test")]
    runs += [(f"reconstructed, unknown as {k.split('/')[1]}", k.split("/")[0], v) for k, v in rea.items() if "/" in k]
    for timing, half, v in runs:
        rows.append({"signal timing": timing, "trips": "development" if half == "dev" else "test", "n": v["n"],
                     "travel time, real (median s)": v["travel_time_real_median"],
                     "travel time, ghost (median s)": v["travel_time_ghost_median"],
                     "per-trip error (%)": v["travel_time_mae_pct"], "stops, real": v["stops_real"],
                     "stops, ghost": v["stops_ghost"], "fuel difference (%)": v["fuel_diff_pct"],
                     "passes gate": v["passes"]})
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True, column_config={
        k: st.column_config.NumberColumn(format="%.1f") for k in ("travel time, real (median s)",
                                                                  "travel time, ghost (median s)",
                                                                  "per-trip error (%)", "fuel difference (%)")} | {
        k: st.column_config.NumberColumn(format="%.3f") for k in ("stops, real", "stops, ghost")})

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
number = {t: i for i, t in enumerate(rp.trips.sort_values("t_enter").index, 1)}     # as in the published runs
trip = c1.selectbox("Test trip", test_trips, format_func=lambda t: f"trip {number[t]}")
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
fig.add_scatter(x=real.t, y=rp.y_north - real.y, name="real driver", line=dict(color=tok["muted"], dash="dot", width=2))
for (name, r), color in zip(runs.items(), (tok["series2"], tok["series1"])):
    fig.add_scatter(x=r.t, y=rp.y_north - r.y, name=name, line=dict(color=color, width=2))
t0, t1 = float(real.t.min()) - 5, max(float(r.t.max()) for r in runs.values()) + 5
for sid, y in rp.stop_lines:
    for s, e in sig.reds[sid]:
        if e > t0 and s < t1:
            fig.add_shape(type="line", x0=max(s, t0), x1=min(e, t1), y0=rp.y_north - y, y1=rp.y_north - y,
                          line=dict(color=STATUS_CRITICAL, width=4))
fig.update_layout(**charts.base_layout(mode, height=480))
fig.update_xaxes(title="time (s)")
fig.update_yaxes(title="distance along the trip (m)", tickvals=[rp.y_north - y for _, y in rp.stop_lines],
                 ticktext=[s for s, _ in rp.stop_lines])
st.plotly_chart(fig, width="stretch")
st.caption("Red bars: reconstructed reds at each stop line. Both ghosts follow the cars that were really ahead of "
           "this driver; the real driver's own line is shown for comparison. Pick any test trip; the first is shown "
           "by default, not one chosen to make a point. Computed on your machine from your download: per-vehicle "
           "data is not published with this repository.")
