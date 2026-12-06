"""Plotly figures: time-space diagram, speed-vs-cost, stops distribution."""
from __future__ import annotations

import math

import plotly.graph_objects as go

from ..optimizer.band import KMH, Plan
from ..signals.base import SignalForecaster
from ..signals.fixed_time import MAIN_THROUGH
from .theme import STATUS_CRITICAL, STATUS_GOOD, TOKENS, base_layout


def time_space(stop_lines: list[tuple[str, float]], fc: SignalForecaster, trips: dict, mode: str = "light",
               t_range: tuple[float, float] | None = None, show_band: bool = True) -> go.Figure:
    """trips: {"advised": TripLog, "drive at limit": TripLog}. Time on x, distance on y."""
    t = TOKENS[mode]
    logs = [lg for lg in trips.values() if lg is not None and lg.t]
    if t_range is None:
        t_range = (min(lg.t[0] for lg in logs) - 10, max(lg.t[-1] for lg in logs) + 10)
    t0, t1 = t_range
    fig = go.Figure()

    # Signal phases: red/yellow underneath, green on top, as thin bars at each stop line.
    red_x, red_y, grn_x, grn_y = [], [], [], []
    for sid, sx in stop_lines:
        red_x += [t0, t1, None]; red_y += [sx, sx, None]
        for w in fc.green_windows(sid, MAIN_THROUGH, t0, t1):
            grn_x += [max(w.start, t0), min(w.end, t1), None]; grn_y += [sx, sx, None]
    fig.add_trace(go.Scatter(x=red_x, y=red_y, mode="lines", line=dict(color=STATUS_CRITICAL, width=5),
                             name="Signal red / yellow", hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=grn_x, y=grn_y, mode="lines", line=dict(color=STATUS_GOOD, width=5),
                             name="Signal green", hoverinfo="skip"))

    # Advised band from the first plan, drawn as a fan of constant-speed paths to the last horizon signal.
    adv = trips.get("advised")
    if show_band and adv is not None and adv.advice and adv.advice[0].advised:
        rec = adv.advice[0]
        lo, hi = rec.advised
        horizon_x = max(sx for sid, sx in stop_lines if sid in rec.expected)
        d = horizon_x - rec.x
        fig.add_trace(go.Scatter(
            x=[rec.t, rec.t + d / hi, rec.t + d / lo, rec.t], y=[rec.x, horizon_x, horizon_x, rec.x],
            fill="toself", fillcolor=t["band_fill"], line=dict(width=0), mode="lines",
            name=f"Advised band {lo / KMH:.0f}–{hi / KMH:.0f} km/h (first plan)", hoverinfo="skip"))

    ends = []
    for name, colour in (("drive at limit", t["series2"]), ("advised", t["series1"])):
        lg = trips.get(name)
        if lg is None or not lg.t:
            continue
        kmh = [v / KMH for v in lg.v]
        fig.add_trace(go.Scatter(
            x=lg.t, y=lg.x, mode="lines", line=dict(color=colour, width=2), name=name.capitalize(),
            customdata=kmh, hovertemplate="t=%{x:.0f}s · x=%{y:.0f}m · %{customdata:.0f} km/h<extra>" + name + "</extra>"))
        ends.append((lg.t[-1], lg.x[-1], name))
    # Direct labels at trip ends; both trips end at the same x, so stack them by arrival order.
    for i, (te, xe, name) in enumerate(sorted(ends)):
        fig.add_annotation(x=te, y=xe, text=name, showarrow=False, xanchor="right", xshift=-6,
                           yshift=10 - 22 * i, font=dict(color=t["text2"], size=12))

    # Signal ids in the right margin, clear of the distance tick labels.
    for sid, sx in stop_lines:
        fig.add_annotation(x=1, xref="paper", y=sx, text=sid, showarrow=False, xanchor="left", xshift=6,
                           font=dict(color=t["muted"], size=11))
    fig.update_layout(**base_layout(mode, height=560, hovermode="closest",
                                    margin=dict(l=60, r=40, t=40, b=50)))
    fig.update_xaxes(title="Time (s)", range=[t0, t1])
    fig.update_yaxes(title="Distance along corridor (m)", showticklabels=True)
    return fig


def speed_cost(plan: Plan, mode: str = "light") -> go.Figure:
    """Cost of every candidate speed in a plan, with the chosen feasible band shaded and target marked."""
    t = TOKENS[mode]
    sp = [e.speed / KMH for e in plan.evaluations]
    fig = go.Figure()
    b = plan.best
    fig.add_vrect(x0=b.v_lo / KMH, x1=b.v_hi / KMH, fillcolor=t["band_fill"], line_width=0)
    fig.add_trace(go.Scatter(
        x=sp, y=[e.cost for e in plan.evaluations], mode="lines", line=dict(color=t["series1"], width=2),
        name="Cost J", customdata=[[e.stops, sum(e.pattern), e.travel_time] for e in plan.evaluations],
        hovertemplate="%{x:.1f} km/h · J=%{y:.0f}<br>%{customdata[1]} greens · %{customdata[0]} stops · "
                      "%{customdata[2]:.0f}s<extra></extra>"))
    fig.add_trace(go.Scatter(x=[b.target / KMH], y=[b.centre.cost], mode="markers",
                             marker=dict(size=10, color=t["series1"], line=dict(color=t["surface"], width=2)),
                             name="Advised target", hoverinfo="skip"))
    fig.add_annotation(x=b.target / KMH, y=b.centre.cost, text=f"target {b.target / KMH:.0f} km/h",
                       showarrow=False, yshift=16, font=dict(color=t["text2"], size=12))
    fig.update_layout(**base_layout(mode, height=340, showlegend=False))
    fig.update_xaxes(title="Candidate cruise speed (km/h)")
    fig.update_yaxes(title="Cost J (equivalent seconds)")
    return fig


def stops_distribution(df, mode: str = "light") -> go.Figure:
    t = TOKENS[mode]
    fig = go.Figure()
    max_s = int(df.stops.max())
    for advised, name, colour in ((False, "Drive at limit", t["series2"]), (True, "Advised", t["series1"])):
        counts = df[df.advised == advised].stops.value_counts().reindex(range(max_s + 1), fill_value=0)
        fig.add_trace(go.Bar(x=list(counts.index), y=list(counts.values), name=name, marker_color=colour,
                             hovertemplate="%{x} stops: %{y} trips<extra>" + name + "</extra>"))
    fig.update_layout(**base_layout(mode, height=320, barmode="group", bargap=0.3, bargroupgap=0.08))
    fig.update_xaxes(title="Stops per trip", dtick=1)
    fig.update_yaxes(title="Trips")
    return fig


def condition_bars(summary, metric: str, label: str, mode: str = "light", fmt: str = ".2f") -> go.Figure:
    """One horizontal bar per condition (summary: rows with `condition` and `metric`). Drive-at-limit rows take
    the drive-at-limit colour, advised rows the advised colour, as everywhere else in the dashboard."""
    t = TOKENS[mode]
    d = summary.dropna(subset=[metric]).iloc[::-1]
    limit = d.condition.str.startswith("drive at limit")
    names = d.condition.str.replace("advised: ", "", regex=False)
    fig = go.Figure(go.Bar(
        y=names, x=d[metric], orientation="h", marker_color=[t["series2"] if b else t["series1"] for b in limit],
        text=[f"{v:{fmt}}" for v in d[metric]], textposition="outside", textfont=dict(color=t["text2"]),
        cliponaxis=False, hovertemplate="%{y}<br>" + label + ": %{x:" + fmt + "}<extra></extra>"))
    fig.update_layout(**base_layout(mode, height=60 + 34 * len(d), showlegend=False, bargap=0.35,
                                    margin=dict(l=10, r=60, t=10, b=40)))
    fig.update_xaxes(title=label, rangemode="tozero")
    fig.update_yaxes(automargin=True)
    return fig


def sweep_chart(sw, label: str, mode: str = "light", x_title: str = "", categorical: bool = False,
                from_zero: bool = False, show_legend: bool = True) -> go.Figure:
    """One factor sweep for one metric (rows from evaluation.sweep): advised mean with its 95% CI, and the
    drive-at-limit mean on the same traffic. Numeric levels draw lines; categorical levels draw points."""
    t = TOKENS[mode]
    x = list(sw.level) if categorical else [float(v) for v in sw.level]
    fig = go.Figure()
    if not categorical:
        fig.add_trace(go.Scatter(x=x + x[::-1], y=list(sw.hi) + list(sw.lo)[::-1], fill="toself", mode="lines",
                                 fillcolor=t["band_fill"], line=dict(width=0), hoverinfo="skip",
                                 name="Advised, 95% CI"))
    fig.add_trace(go.Scatter(
        x=x, y=sw.base, mode="lines+markers" if not categorical else "markers", name="Drive at limit",
        line=dict(color=t["series2"], width=2, dash="dot"), marker=dict(size=8, color=t["series2"]),
        hovertemplate="%{x}: %{y:.2f}<extra>Drive at limit</extra>"))
    fig.add_trace(go.Scatter(
        x=x, y=sw["mean"], mode="lines+markers" if not categorical else "markers", name="Advised",
        line=dict(color=t["series1"], width=2), marker=dict(size=9, color=t["series1"],
                                                             line=dict(color=t["surface"], width=2)),
        error_y=dict(type="data", symmetric=False, array=sw.hi - sw["mean"], arrayminus=sw["mean"] - sw.lo,
                     color=t["series1"], thickness=1.5, width=4) if categorical else None,
        customdata=list(zip(sw.lo, sw.hi, sw.delta, sw.delta_lo, sw.delta_hi)),
        hovertemplate="%{x}: %{y:.2f} (95% CI %{customdata[0]:.2f}–%{customdata[1]:.2f})<br>"
                      "vs limit %{customdata[2]:+.2f} (%{customdata[3]:+.2f} to %{customdata[4]:+.2f})"
                      "<extra>Advised</extra>"))
    fig.update_layout(**base_layout(mode, height=300, hovermode="closest", margin=dict(l=60, r=20, t=50, b=50),
                                    showlegend=show_legend,
                                    title=dict(text=label, font=dict(size=14, color=t["text"]), x=0, y=0.98)))
    fig.update_xaxes(title=x_title, type="category" if categorical else "linear")
    if from_zero:
        fig.update_yaxes(rangemode="tozero")
    return fig


def pareto(options, x: str, y: str, x_title: str, y_title: str, mode: str = "light") -> go.Figure:
    """Route x driving-mode options as points (route = colour, mode = direct label); the Pareto front (lower is
    better on both axes) as a line."""
    t = TOKENS[mode]
    fig = go.Figure()
    pts = options.sort_values(x)
    front, best = [], float("inf")
    for _, r in pts.iterrows():
        if r[y] < best:
            front.append(r)
            best = r[y]
    fig.add_trace(go.Scatter(x=[r[x] for r in front], y=[r[y] for r in front], mode="lines", name="Pareto front",
                             line=dict(color=t["muted"], width=1.5, dash="dot"), hoverinfo="skip"))
    xmin, xspan = float(options[x].min()), float(options[x].max() - options[x].min()) or 1.0
    for route, colour in (("A", t["series3"]), ("B", t["series4"])):
        d = options[options.route == route]
        fig.add_trace(go.Scatter(
            x=d[x], y=d[y], mode="markers+text", name=f"Route {route}", text=pareto_labels(d, x, y, options),
            customdata=d["mode"], textfont=dict(color=t["text2"], size=11),
            textposition=["top left" if v > xmin + 0.75 * xspan else "top center" for v in d[x]],   # keep in frame
            marker=dict(size=11, color=colour, line=dict(color=t["surface"], width=2)),
            hovertemplate=f"Route {route}, " + "%{customdata}<br>" + x_title + ": %{x:.1f}<br>" + y_title +
                          ": %{y:.1f}<extra></extra>"))
    fig.update_layout(**base_layout(mode, height=360, hovermode="closest"))
    fig.update_xaxes(title=x_title)
    fig.update_yaxes(title=y_title)
    return fig


def pareto_labels(d, x: str, y: str, scale=None, near: tuple[float, float] = (0.04, 0.06)) -> list[str]:
    """One label per cluster of points that would overprint (within `near` of the axis ranges of `scale`):
    the first point in the cluster lists every mode in it ("balanced, eco"), the others stay unlabelled."""
    scale = d if scale is None else scale
    xr = float(scale[x].max() - scale[x].min()) or 1.0
    yr = float(scale[y].max() - scale[y].min()) or 1.0
    labels, heads = [""] * len(d), []
    rows = list(d.reset_index(drop=True).iterrows())
    for i, r in rows:
        for h in heads:
            if abs(r[x] - h["x"]) < near[0] * xr and abs(r[y] - h["y"]) < near[1] * yr:
                h["modes"].append(r["mode"])
                break
        else:
            heads.append(dict(i=i, x=r[x], y=r[y], modes=[r["mode"]]))
    for h in heads:
        labels[h["i"]] = ", ".join(h["modes"])
    return labels


def accuracy_lines(acc, y: str, y_title: str, mode: str = "light") -> go.Figure:
    """Timing error vs probe penetration, one line per observation window. Lines converge at high penetration,
    so each is direct-labelled at its first (sparsest) point, where they are furthest apart."""
    t = TOKENS[mode]
    fig = go.Figure()
    colours = [t["series1"], t["series3"], t["series4"]]
    for colour, (w, d) in zip(colours, acc.dropna(subset=[y]).groupby("window_min")):
        d = d.sort_values("rate")
        name = f"{w:.0f} min observed"
        fig.add_trace(go.Scatter(x=100 * d.rate, y=d[y], mode="lines+markers", name=name,
                                 line=dict(color=colour, width=2), marker=dict(size=8, color=colour),
                                 hovertemplate="%{x:.0f}% probes: %{y:.2f} s<extra>" + name + "</extra>"))
        # annotation x on a log axis is given in log10 units
        fig.add_annotation(x=math.log10(100 * d.rate.iloc[0]), y=d[y].iloc[0], text=f"{w:.0f} min", showarrow=False,
                           xanchor="left", xshift=8, font=dict(color=t["text2"], size=11))
    fig.update_layout(**base_layout(mode, height=320))
    fig.update_xaxes(title="Share of cars reporting (%)", type="log", tickvals=[2, 5, 10, 25])
    fig.update_yaxes(title=y_title, rangemode="tozero")
    return fig


# ----------------------------------------------------------------- effect, comparison and timeline charts (viz overhaul)

def _rows_with_groups(rows, group_col: str | None):
    """y positions (top to bottom), tick labels and group headings; a blank row separates groups."""
    ys, ticks, texts, pos = [], [], [], 0.0
    start = prev = object()          # sentinel: no group seen yet
    for _, r in rows.iterrows():
        g = r[group_col] if group_col else None
        if group_col and g != prev:
            if prev is not start:
                pos += 0.6
            ticks.append(-pos); texts.append(f"<b>{g}</b>")
            pos += 1
            prev = g
        ys.append(-pos); ticks.append(-pos); texts.append(r["label"])
        pos += 1
    return ys, ticks, texts


def effect_chart(rows, x_title: str, mode: str = "light", fmt: str = "+.2f", group_col: str | None = None,
                 interval_names: tuple[str, str] = ("95% interval over trips", "95% interval over seeds or cycles"),
                 hint: tuple[str, str] | None = None, height: int | None = None, unit: str = "",
                 show_values: bool = True, show_legend: bool = True) -> go.Figure:
    """A forest plot: one row per effect (columns label, est, lo, hi, lo2, hi2; optional group). The dot is the
    estimate, the thick bar the first interval, the thin line the second; a solid zero line marks 'no effect'.
    `hint` labels the two sides of zero (e.g. ("fewer stops", "more stops")). Small copies can drop the value
    labels and the legend (show_values, show_legend) when a larger chart or a table carries them."""
    t = TOKENS[mode]
    ys, ticks, texts = _rows_with_groups(rows, group_col)
    fig = go.Figure()
    for y, (_, r) in zip(ys, rows.iterrows()):
        fig.add_trace(go.Scatter(x=[r.lo2, r.hi2], y=[y, y], mode="lines", line=dict(color=t["series1"], width=1.5),
                                 hoverinfo="skip", showlegend=False))
        fig.add_trace(go.Scatter(x=[r.lo, r.hi], y=[y, y], mode="lines", line=dict(color=t["series1"], width=7),
                                 opacity=0.35, hoverinfo="skip", showlegend=False))
    fig.add_trace(go.Scatter(
        x=list(rows.est), y=ys, mode="markers+text" if show_values else "markers", showlegend=False,
        marker=dict(size=11, color=t["series1"], line=dict(color=t["surface"], width=2)),
        text=[f"{v:{fmt}}{unit}" for v in rows.est], textposition="top center",
        textfont=dict(color=t["text2"], size=11),
        customdata=list(zip(rows.label, rows.lo, rows.hi, rows.lo2, rows.hi2)),
        hovertemplate="%{customdata[0]}<br>%{x:" + fmt + "}" + unit + "<br>" + interval_names[0] +
                      ": %{customdata[1]:" + fmt + "} to %{customdata[2]:" + fmt + "}<br>" + interval_names[1] +
                      ": %{customdata[3]:" + fmt + "} to %{customdata[4]:" + fmt + "}<extra></extra>"))
    # legend entries for the two interval marks
    fig.add_trace(go.Scatter(x=[None], y=[None], mode="lines", line=dict(color=t["series1"], width=7),
                             opacity=0.35, name=interval_names[0]))
    fig.add_trace(go.Scatter(x=[None], y=[None], mode="lines", line=dict(color=t["series1"], width=1.5),
                             name=interval_names[1]))
    fig.add_vline(x=0, line=dict(color=t["axis"], width=1.5))
    lo = min(0.0, float(rows.lo2.min())); hi = max(0.0, float(rows.hi2.max()))
    pad = 0.08 * (hi - lo or 1)
    fig.update_layout(**base_layout(mode, height=height or (90 + 34 * len(ticks)), hovermode="closest",
                                    showlegend=show_legend,
                                    margin=dict(l=10, r=20, t=40 if show_legend else 10, b=80 if hint else 45)))
    fig.update_xaxes(title=dict(text=x_title, standoff=30 if hint else 10), range=[lo - pad, hi + pad],
                     zeroline=False)
    fig.update_yaxes(tickvals=ticks, ticktext=texts, showgrid=False, automargin=True,
                     range=[min(ticks) - 0.7, max(ticks) + 0.7])
    if hint:
        for txt, x, anchor in ((f"← {hint[0]}", 0, "right"), (f"{hint[1]} →", 0, "left")):
            fig.add_annotation(x=x, y=0, yref="paper", yshift=-36, text=txt, showarrow=False, xanchor=anchor,
                               xshift=-6 if anchor == "right" else 6, font=dict(color=t["muted"], size=11))
    return fig


def dumbbell(rows, x_title: str, mode: str = "light", fmt: str = ".2f",
             names: tuple[str, str] = ("Drive at limit", "Advised"), colors: tuple[str, str] | None = None,
             from_zero: bool = True) -> go.Figure:
    """Before/after pairs: one row per label (columns label, a, b); a thin connector, a dot for each end, the
    value beside each dot. Default colours follow the dashboard: drive at limit orange, advised blue."""
    t = TOKENS[mode]
    ca, cb = colors or (t["series2"], t["series1"])
    d = rows.iloc[::-1]
    fig = go.Figure()
    for _, r in d.iterrows():
        fig.add_trace(go.Scatter(x=[r.a, r.b], y=[r.label, r.label], mode="lines", showlegend=False,
                                 line=dict(color=t["axis"], width=2), hoverinfo="skip"))
    hi = float(max(d.a.max(), d.b.max()))
    lo = 0.0 if from_zero else float(min(d.a.min(), d.b.min()))
    span = hi - lo or 1.0
    for col, name, colour in (("a", names[0], ca), ("b", names[1], cb)):
        other = d["b" if col == "a" else "a"]
        # the larger end is labelled to its right, the smaller to its left, unless that would hit the axis or
        # the other dot (then above)
        pos = ["middle right" if v >= o else ("middle left" if v - lo > 0.12 * span and o - v > 0.12 * span
                                               else "top center") for v, o in zip(d[col], other)]
        fig.add_trace(go.Scatter(
            x=d[col], y=d.label, mode="markers+text", name=name,
            marker=dict(size=12, color=colour, line=dict(color=t["surface"], width=2)),
            text=[f"{v:{fmt}}" for v in d[col]],
            textposition=pos, cliponaxis=False,
            textfont=dict(color=t["text2"], size=11),
            hovertemplate="%{y}<br>" + name + ": %{x:" + fmt + "}<extra></extra>"))
    fig.update_layout(**base_layout(mode, height=90 + 40 * len(d), hovermode="closest",
                                    margin=dict(l=10, r=40, t=40, b=45)))
    fig.update_xaxes(title=x_title, range=[lo - (0.04 if from_zero else 0.12) * span, hi + 0.12 * span])
    fig.update_yaxes(automargin=True, showgrid=False, range=[-0.5, len(d) - 0.3])     # room for labels above
    return fig


def lollipop(rows, x_title: str, mode: str = "light", fmt: str = ".1f") -> go.Figure:
    """Gap from the best: one row per label (columns label, value >= 0); a stem from zero and a dot, valued."""
    t = TOKENS[mode]
    d = rows.iloc[::-1]
    fig = go.Figure()
    for _, r in d.iterrows():
        fig.add_trace(go.Scatter(x=[0, r.value], y=[r.label, r.label], mode="lines", showlegend=False,
                                 line=dict(color=t["axis"], width=2), hoverinfo="skip"))
    fig.add_trace(go.Scatter(
        x=d.value, y=d.label, mode="markers+text", showlegend=False,
        marker=dict(size=12, color=t["series1"], line=dict(color=t["surface"], width=2)),
        text=["best" if v == 0 else f"+{v:{fmt}}" for v in d.value], textposition="middle right",
        textfont=dict(color=t["text2"], size=11), hovertemplate="%{y}: +%{x:" + fmt + "}<extra></extra>"))
    hi = float(d.value.max()) or 1.0
    fig.update_layout(**base_layout(mode, height=60 + 40 * len(d), margin=dict(l=10, r=40, t=10, b=45)))
    fig.update_xaxes(title=x_title, range=[-0.03 * hi, 1.15 * hi])
    fig.update_yaxes(automargin=True, showgrid=False)
    return fig


def measured_vs_model(label: str, median: float, lo: float | None, hi: float | None, models: dict[str, float],
                      unit: str, mode: str = "light") -> go.Figure:
    """One measure: the data's median with its 95% CI (blue), and each model's assumed value as a labelled
    diamond (muted ink), on one axis in the measure's own unit."""
    t = TOKENS[mode]
    fig = go.Figure()
    if lo is not None and hi is not None:
        fig.add_trace(go.Scatter(x=[lo, hi], y=[0, 0], mode="lines", line=dict(color=t["series1"], width=7),
                                 opacity=0.35, hoverinfo="skip", showlegend=False))
    fig.add_trace(go.Scatter(x=[median], y=[0], mode="markers+text", text=["data"], textposition="top center",
                             textfont=dict(color=t["text2"], size=11), showlegend=False,
                             marker=dict(size=12, color=t["series1"], line=dict(color=t["surface"], width=2)),
                             hovertemplate=f"data median %{{x:.2f}} {unit}<extra></extra>"))
    for i, (name, v) in enumerate(models.items()):
        fig.add_trace(go.Scatter(x=[v], y=[0], mode="markers+text", text=[name],
                                 textposition="bottom center" if i % 2 == 0 else "top center",
                                 textfont=dict(color=t["text2"], size=11), showlegend=False,
                                 marker=dict(size=11, symbol="diamond", color=t["muted"],
                                             line=dict(color=t["surface"], width=2)),
                                 hovertemplate=f"{name}: %{{x:.2f}} {unit}<extra></extra>"))
    vals = [median, *models.values(), *(x for x in (lo, hi) if x is not None)]
    span = (max(vals) - min(vals)) or 1.0
    fig.update_layout(**base_layout(mode, height=150, margin=dict(l=10, r=20, t=34, b=40),
                                    title=dict(text=label, font=dict(size=13, color=t["text"]), x=0, y=0.97)))
    fig.update_xaxes(title=unit, range=[min(vals) - 0.25 * span, max(vals) + 0.25 * span])
    fig.update_yaxes(visible=False, range=[-1, 1])
    return fig


def signal_timeline(win, mode: str = "light") -> go.Figure:
    """One signal over a few cycles: recorded reds (LADOT), reconstructed reds and unknown gaps as tracks on top;
    below, cars crossing the stop line per 2 s and cars standing at it, from the vehicles (aggregate counts).
    `win` rows: kind ("recorded_red" | "reconstructed_red" | "unknown" | "crossings" | "standing"), start, end,
    value."""
    from plotly.subplots import make_subplots
    t = TOKENS[mode]
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.32, 0.68], vertical_spacing=0.06)
    tracks = [("recorded_red", "Red", STATUS_CRITICAL, 1.0),               # same mark on both tracks: one entry
              ("reconstructed_red", "Red", STATUS_CRITICAL, 0.0),
              ("unknown", "Unknown (reconstruction could not tell)", t["muted"], 0.0)]
    for kind, name, colour, y in tracks:
        d = win[win.kind == kind]
        xs, yy = [], []
        for _, r in d.iterrows():
            xs += [r.start, r.end, None]; yy += [y, y, None]
        fig.add_trace(go.Scatter(x=xs, y=yy, mode="lines", line=dict(color=colour, width=10), name=name,
                                 showlegend=kind != "reconstructed_red",
                                 opacity=1.0 if kind != "unknown" else 0.6, hoverinfo="skip"), row=1, col=1)
    c = win[win.kind == "crossings"]
    fig.add_trace(go.Bar(x=(c.start + c.end) / 2, y=c.value, width=(c.end - c.start) * 0.85, name="Cars crossing (per 2 s)",
                         marker_color=t["series3"], hovertemplate="%{x:.0f} s: %{y} crossing<extra></extra>"),
                  row=2, col=1)
    s = win[win.kind == "standing"]
    fig.add_trace(go.Scatter(x=(s.start + s.end) / 2, y=s.value, mode="lines", name="Cars standing at the line",
                             line=dict(color=t["text2"], width=2, shape="hv"),
                             hovertemplate="%{x:.0f} s: %{y} standing<extra></extra>"), row=2, col=1)
    fig.update_layout(**base_layout(mode, height=380, hovermode="x unified", bargap=0,
                                    margin=dict(l=60, r=20, t=50, b=50)))
    fig.update_yaxes(tickvals=[1, 0], ticktext=["recorded (LADOT)", "reconstructed"], range=[-0.6, 1.6], showgrid=False,
                     row=1, col=1)
    fig.update_yaxes(title="cars", rangemode="tozero", row=2, col=1)
    fig.update_xaxes(title="time since 08:28:00 (s)", row=2, col=1)
    style_axes(fig, mode)
    return fig


def style_axes(fig: go.Figure, mode: str = "light") -> go.Figure:
    """Theme every axis of a figure (base_layout only styles the first pair; subplots add more)."""
    t = TOKENS[mode]
    kw = dict(gridcolor=t["grid"], linecolor=t["axis"], tickfont=dict(color=t["muted"]),
              title_font=dict(color=t["text2"]))
    fig.update_xaxes(**kw)
    fig.update_yaxes(**kw)
    return fig


def share_bars(rows, parts: list[tuple[str, str, str]], x_title: str, mode: str = "light") -> go.Figure:
    """Part-to-whole per row (100% stacked horizontal bars): rows have `label` and one column per part, as shares
    0-1. `parts` = (column, name, colour) in stacking order. Each segment over 6% carries its percentage, so
    identity never rests on colour alone; a 2 px surface gap separates segments."""
    t = TOKENS[mode]
    d = rows.iloc[::-1]
    fig = go.Figure()
    for col, name, colour in parts:
        v = 100 * d[col]
        fig.add_trace(go.Bar(y=d.label, x=v, name=name, orientation="h", marker=dict(color=colour,
                             line=dict(color=t["surface"], width=2)),
                             text=[f"{x:.0f}%" if x >= 6 else "" for x in v], textposition="inside",
                             insidetextanchor="middle", textfont=dict(color="#ffffff", size=11),
                             hovertemplate="%{y}<br>" + name + ": %{x:.1f}%<extra></extra>"))
    fig.update_layout(**base_layout(mode, barmode="stack", height=90 + 40 * len(d), bargap=0.35,
                                    hovermode="closest", margin=dict(l=10, r=20, t=40, b=45)))
    fig.update_layout(legend_traceorder="normal")
    fig.update_xaxes(title=x_title, range=[0, 100], ticksuffix="%")
    fig.update_yaxes(automargin=True, showgrid=False)
    return fig
