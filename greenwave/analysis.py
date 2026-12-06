"""Trip analysis (where stops happen, broken promises) and forecast quality against a recorded truth."""
from __future__ import annotations

import numpy as np

from .signals.actuated import cross_flow
from .signals.fixed_time import MAIN_THROUGH
from .sim.ego import RESUME_SPEED, STOP_SPEED, TripLog, count_events


def stop_events(log: TripLog, stop_lines: list[tuple[str, float]]) -> list[dict]:
    """Each stop with the signal it occurred at and what the advice in force had planned there."""
    out, moving = [], False
    for t, x, v in zip(log.t, log.x, log.v):
        if v < STOP_SPEED and moving:
            ahead = [(sid, sx) for sid, sx in stop_lines if sx >= x - 1]
            sid, sx = ahead[0] if ahead else ("END", x)
            recs = [a for a in log.advice if a.t <= t]
            planned_green = recs[-1].expected.get(sid) if recs else None
            out.append({"t": t, "signal": sid, "dist_to_stop_line": sx - x, "planned_green": planned_green})
            moving = False
        elif v > RESUME_SPEED:
            moving = True
    return out


def min_gaps(logs) -> dict[str, float]:
    """For each test car, the smallest distance (m) to the test car that departed just before it in the same
    run, over the time both were on the route (negative: it got ahead). NaN for the first car or no overlap.
    Measures how much the test cars of one run meet each other (review fix F4)."""
    order = sorted(logs.values(), key=lambda lg: lg.depart)
    out = {order[0].id: float("nan")} if order else {}
    for prev, cur in zip(order, order[1:]):
        xp = dict(zip(prev.t, prev.x))
        gaps = [xp[t] - x for t, x in zip(cur.t, cur.x) if t in xp]
        out[cur.id] = float(min(gaps)) if gaps else float("nan")
    return out


def broken_promises(log: TripLog, stop_lines: list[tuple[str, float]]) -> int:
    """Stops at a signal the advice had planned as green: the failures that cost driver trust."""
    return sum(1 for s in stop_events(log, stop_lines) if s["planned_green"])


def forecast_quality_by_lead(sc, fc_factory, truth, leads=(5.0, 10.0, 20.0, 30.0, 60.0), p=0.85) -> list[dict]:
    """forecast_quality at several lead times. Live signal state can only matter for a green that is about to
    start (short leads); a single 60 s lead cannot show it (ADR-0009 addendum)."""
    return [dict(lead_s=lead, **forecast_quality(sc, fc_factory, truth, lead_s=lead, p=p)) for lead in leads]


def forecast_quality(sc, fc_factory, truth, lead_s=60.0, p=0.85):
    """Predict each true main-green start `lead_s` ahead; report start error and how often the reliable
    start (start_by(p)) is at or after the true start (it should be, ~p of the time)."""
    errs, covered = [], []
    for ix in sc.intersections:
        for s, e in truth.green[ix.id]:
            if s < 300:
                continue
            fc = fc_factory()
            t_pred = s - lead_s
            flows = {sid: cross_flow(sorted(arr), t_pred) for sid, arr in truth.cross_arrivals.items()}
            green_now = {sid: any(a <= t_pred < b for a, b in truth.green[sid]) for sid in truth.green}
            if hasattr(fc, "observe"):
                fc.observe(t_pred, flows, green_now)
            # match by the (fixed) yield/end time; the predicted start may be far from the true start
            ws = [w for w in fc.green_windows(ix.id, MAIN_THROUGH, s - 1, e) if abs(w.end - e) < 2]
            if not ws:
                continue
            w = ws[0]
            errs.append(w.start - s)
            covered.append(w.start_by(p) >= s - 0.5)
    errs = np.abs(np.array(errs))
    return {"windows": len(errs), "start_MAE_s": float(errs.mean()), "start_p90_err_s": float(np.quantile(errs, .9)),
            "reliable_start_not_early_%": 100 * float(np.mean(covered))}


def stretch_metrics(t, x, v, x_from: float, x_to: float, before_m: float = 10.0) -> dict | None:
    """Travel time between crossing x_from and x_to, and stops from `before_m` ahead of x_from to x_to (the
    simulation's rule), for a simulated trip in corridor coordinates; mirrors ngsim.corridor_trips() on the
    NGSIM data, where about 10 m of the SB approach to the first signal is in view (ADR-0019)."""
    t, x, v = map(np.asarray, (t, x, v))
    _first = lambda m: int(np.argmax(m)) if m.any() else None  # noqa: E731
    i0, i1 = _first(x >= x_from), _first(x >= x_to)
    if i0 is None or i1 is None or i0 == 0:
        return None
    t0 = np.interp(x_from, x[i0 - 1: i0 + 1], t[i0 - 1: i0 + 1])
    t1 = np.interp(x_to, x[i1 - 1: i1 + 1], t[i1 - 1: i1 + 1])
    w = (x >= x_from - before_m) & (x <= x_to)
    return dict(travel_time=float(t1 - t0),
                stops=count_events([RESUME_SPEED + 1] + list(v[w]), STOP_SPEED, RESUME_SPEED))
