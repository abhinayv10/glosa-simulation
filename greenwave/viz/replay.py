"""Animated bird's-eye replay of recorded test trips along the corridor.

Built from what the experiments already record: each test vehicle's position and speed every 0.5 s (TripLog)
and the signal forecaster, which on a fixed-time corridor is the timing plan SUMO runs (checked by the M0
consistency test). Background traffic is not recorded, so only the test vehicles appear.

The animation runs in the browser (Plotly frames), so playback needs no server round trips.
"""
from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass

import numpy as np
import plotly.graph_objects as go

from ..signals.base import SignalForecaster
from ..signals.fixed_time import MAIN_THROUGH
from ..sim.ego import RESUME_SPEED, STOP_SPEED, TripLog
from .theme import STATUS_CRITICAL, STATUS_GOOD, STATUS_WARNING, TOKENS, base_layout

KMH = 3.6
STATE_COLOUR = {"green": STATUS_GOOD, "yellow": STATUS_WARNING, "red": STATUS_CRITICAL}


@dataclass(frozen=True)
class SignalState:
    state: str          # "green" | "yellow" | "red"
    remaining: float    # seconds until the state changes


def signal_state(fc: SignalForecaster, signal_id: str, t: float, yellow_s: float,
                 movement: str = MAIN_THROUGH) -> SignalState:
    """Light shown to the main road at time t: green inside a green window, yellow for `yellow_s` after it,
    red otherwise (red includes all-red and the cross street's green)."""
    ws = fc.green_windows(signal_id, movement, t - 400, t + 400)
    for w in ws:
        if w.start <= t < w.end:
            return SignalState("green", w.end - t)
        if w.end <= t < w.end + yellow_s:
            return SignalState("yellow", w.end + yellow_s - t)
    nxt = [w.start for w in ws if w.start > t]
    return SignalState("red", (min(nxt) - t) if nxt else float("nan"))


@dataclass
class TripTrack:
    """A trip resampled for playback: position, speed, and stops / waiting so far, at any time."""
    log: TripLog
    stops_so_far: np.ndarray
    wait_so_far: np.ndarray

    @classmethod
    def of(cls, log: TripLog) -> "TripTrack":
        """Running stop count and waiting time, counted exactly as TripLog.metrics() does."""
        stops, wait, moving = [0], [0.0], False
        for i in range(1, len(log.v)):
            s, w = stops[-1], wait[-1]
            if log.v[i] < STOP_SPEED:
                w += log.t[i] - log.t[i - 1]
                if moving:
                    s, moving = s + 1, False
            elif log.v[i] > RESUME_SPEED:
                moving = True
            stops.append(s)
            wait.append(w)
        return cls(log, np.array(stops), np.array(wait))

    @property
    def start(self) -> float:
        return self.log.t[0]

    @property
    def end(self) -> float:
        return self.log.t[-1]

    def at(self, t: float) -> tuple[float, float, int, float] | None:
        """(position m, speed m/s, stops so far, waiting so far) at time t, linearly interpolated between
        samples; None before departure. After the last sample the vehicle stays at its final position."""
        lg = self.log
        if t < lg.t[0]:
            return None
        i = min(bisect_right(lg.t, t) - 1, len(lg.t) - 1)
        if i + 1 < len(lg.t):
            f = (t - lg.t[i]) / (lg.t[i + 1] - lg.t[i])
            x = lg.x[i] + f * (lg.x[i + 1] - lg.x[i])
            v = lg.v[i] + f * (lg.v[i + 1] - lg.v[i])
        else:
            x, v = lg.x[-1], lg.v[-1]
        return x, v, int(self.stops_so_far[i]), float(self.wait_so_far[i])


def frame_times(tracks: list[TripTrack], step_s: float = 1.0) -> np.ndarray:
    """Playback clock on whole seconds, from the first departure to the last arrival (both rounded up), every
    step_s. Trips are sampled on half seconds; whole-second frames keep the clock readable."""
    t0, t1 = math.ceil(min(tr.start for tr in tracks)), math.ceil(max(tr.end for tr in tracks))
    return np.arange(t0, t1 + step_s / 2, step_s)


def _countdown(s: SignalState) -> str:
    return f"{s.state[0].upper()} {math.ceil(s.remaining - 1e-9)}" if math.isfinite(s.remaining) else s.state[0].upper()


# Cars are drawn in their own lane: advised above the centre line, drive-at-limit below it.
LANES = {"advised": 0.5, "drive at limit": -0.5}
SIGNAL_Y = 1.9


def replay_figure(stop_lines: list[tuple[str, float]], fc: SignalForecaster, trips: dict[str, TripLog],
                  yellow_s: float, road_length: float, mode: str = "light", step_s: float = 1.0) -> go.Figure:
    """trips: {"advised": TripLog, "drive at limit": TripLog}."""
    t = TOKENS[mode]
    colour = {"advised": t["series1"], "drive at limit": t["series2"]}
    tracks = {k: TripTrack.of(v) for k, v in trips.items() if v is not None and v.t}
    times = frame_times(list(tracks.values()), step_s)
    sx = [x for _, x in stop_lines]

    def signal_trace(tt: float) -> go.Scatter:
        st = [signal_state(fc, sid, tt, yellow_s) for sid, _ in stop_lines]
        return go.Scatter(
            x=sx, y=[SIGNAL_Y] * len(sx), mode="markers+text",
            marker=dict(size=18, color=[STATE_COLOUR[s.state] for s in st], line=dict(color=t["surface"], width=2)),
            text=[_countdown(s) for s in st], textposition="bottom center",
            textfont=dict(color=t["text2"], size=11),
            customdata=[[sid, s.state, s.remaining] for (sid, _), s in zip(stop_lines, st)],
            hovertemplate="%{customdata[0]}: %{customdata[1]}, changes in %{customdata[2]:.0f} s<extra></extra>",
            name="Traffic lights", showlegend=False)

    def car_traces(tt: float) -> list[go.Scatter]:
        out = []
        for name, tr in tracks.items():
            p = tr.at(tt)
            x, v = (p[0], p[1]) if p else (None, 0.0)
            out.append(go.Scatter(
                x=[x], y=[LANES[name]], mode="markers+text", name=name.capitalize(),
                marker=dict(size=16, symbol="triangle-right", color=colour[name],
                            line=dict(color=t["surface"], width=1.5)),
                text=[f"{v * KMH:.0f} km/h"], textposition="top center" if LANES[name] > 0 else "bottom center",
                textfont=dict(color=t["text"], size=12),
                hovertemplate=f"{name}: " + "%{x:.0f} m<extra></extra>"))
        return out

    def hud(tt: float) -> go.Scatter:
        parts = [f"t = {tt:.0f} s"]
        for name, tr in tracks.items():
            p = tr.at(tt)
            stops, wait = (p[2], p[3]) if p else (0, 0.0)
            done = " (arrived)" if tt >= tr.end else ""
            parts.append(f"{name.capitalize()}: {stops} stop{'s' if stops != 1 else ''}, {wait:.0f} s stopped{done}")
        return go.Scatter(x=[0], y=[3.0], mode="text", text=["   ·   ".join(parts)], textposition="middle right",
                          textfont=dict(color=t["text"], size=13), hoverinfo="skip", showlegend=False)

    def data(tt: float) -> list[go.Scatter]:
        return [signal_trace(tt), *car_traces(tt), hud(tt)]

    # Frames are named by index: names must be unique, and the slider addresses frames by name.
    fig = go.Figure(data=data(times[0]), frames=[go.Frame(data=data(tt), name=str(i)) for i, tt in enumerate(times)])

    # Static scenery: road, centre line, stop lines, signal ids.
    fig.add_shape(type="rect", x0=0, x1=road_length, y0=-1.1, y1=1.1, fillcolor=t["grid"], line_width=0, layer="below")
    fig.add_shape(type="line", x0=0, x1=road_length, y0=0, y1=0, line=dict(color=t["axis"], width=1.5, dash="dash"),
                  layer="below")
    for sid, x in stop_lines:
        fig.add_shape(type="line", x0=x, x1=x, y0=-1.1, y1=1.1, line=dict(color=t["muted"], width=2), layer="below")
        fig.add_annotation(x=x, y=SIGNAL_Y, text=sid, showarrow=False, yshift=18, font=dict(color=t["text2"], size=12))

    def play(speed: float) -> dict:
        return dict(label=f"▶ {speed:g}×", method="animate",
                    args=[None, dict(frame=dict(duration=1000 * step_s / speed, redraw=False), transition=dict(duration=0),
                                     fromcurrent=True, mode="immediate")])

    fig.update_layout(
        **base_layout(mode, height=360, hovermode="closest", margin=dict(l=20, r=20, t=60, b=20),
                      legend=dict(orientation="h", y=-0.02, yanchor="top", x=0, font=dict(color=t["text2"]))),
        updatemenus=[dict(type="buttons", direction="left", x=0, y=1.12, xanchor="left", yanchor="bottom",
                          showactive=False, pad=dict(r=6),
                          bgcolor=t["surface"], bordercolor=t["axis"], font=dict(color=t["text"]),
                          buttons=[play(5), play(10), play(20),
                                   dict(label="❚❚ Pause", method="animate",
                                        args=[[None], dict(frame=dict(duration=0, redraw=False), mode="immediate")])])],
        sliders=[dict(active=0, x=0, len=1, y=-0.12, pad=dict(t=10), currentvalue=dict(visible=False),
                      font=dict(color=t["muted"]), tickcolor=t["axis"], ticklen=0, minorticklen=0,
                      steps=[dict(method="animate", label=f"{tt:.0f}" if i % 60 == 0 else "",
                                  args=[[str(i)], dict(frame=dict(duration=0, redraw=False), mode="immediate")])
                             for i, tt in enumerate(times)])],
    )
    hidden = dict(showgrid=False, showline=False, zeroline=False, showticklabels=False, title=None, fixedrange=True)
    fig.update_xaxes(range=[-220, road_length + 60], **hidden)
    fig.update_yaxes(range=[-1.8, 3.4], **hidden)
    return fig
