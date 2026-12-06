"""The project's headline in one table: the advice's effect in every setting it was tested, read from the results
files the experiment scripts wrote (nothing is recomputed or typed in). Used by the dashboard's Overview page and
by scripts/readme_figures.py, so the two always show the same numbers.

Each row: group, label, est, lo, hi (95% interval over trips), lo2, hi2 (95% interval over seeds in simulation,
over signal cycles in real traffic), base (the unadvised mean), source (the results file). With pct=True the
effect and both intervals are in percent of the unadvised mean.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

GROUPS = ("Simulation: synthetic corridors (M5)", "Simulation: corridor built from Lankershim (M6)",
          "Real Lankershim traffic: ghost-car replay (M7)")
METRICS = {"stops": "stops per trip", "travel_time": "travel time", "fuel_g": "fuel"}


def _row(group, label, r, lo2, hi2, source, pct):
    k = 100.0 / r.base if pct else 1.0
    return dict(group=group, label=label, est=k * r.delta, lo=k * r.delta_lo, hi=k * r.delta_hi, lo2=k * r[lo2],
                hi2=k * r[hi2], base=float(r.base), source=source)


def effects(results: Path, metric: str = "stops", pct: bool = True) -> pd.DataFrame:
    """Advised minus unadvised `metric` in each setting, best-case advice where there is a choice (live or exact
    signal timing, perfect driver unless the row says otherwise)."""
    rows = []
    m5 = pd.read_csv(results / "m5" / "effects.csv", dtype={"level": str})
    for scen, label in (("fixed", "Fixed-time signals"), ("actuated", "Actuated signals")):
        r = m5[(m5.scenario == scen) & (m5.factor == "reference") & (m5.metric == metric)].iloc[0]
        rows.append(_row(GROUPS[0], label, r, "delta_seed_lo", "delta_seed_hi", "results/m5/effects.csv", pct))
    m6 = pd.read_csv(results / "ngsim" / "corridor" / "effects.csv", dtype={"level": str})
    for level, label in (("-", "Perfect driver"), ("realistic", "Realistic driver")):
        r = m6[(m6.level.fillna("-") == level) & (m6.metric == metric)].iloc[0]
        rows.append(_row(GROUPS[1], label, r, "delta_seed_lo", "delta_seed_hi", "results/ngsim/corridor/effects.csv",
                         pct))
    m7 = pd.read_csv(results / "m7" / "replay" / "effects.csv")
    for ua in ("red", "green"):
        r = m7[(m7.half == "test") & (m7.unknown_as == ua) & (m7.forecaster == "oracle") & (m7.metric == metric)].iloc[0]
        rows.append(_row(GROUPS[2], f"Reconstructed timing (unknown gaps as {ua})", r, "delta_cyc_lo", "delta_cyc_hi",
                         "results/m7/replay/effects.csv", pct))
    rec = results / "m7" / "recorded" / "effects.csv"
    if rec.exists():
        m7r = pd.read_csv(rec)
        r = m7r[(m7r.half == "test") & (m7r.forecaster == "oracle") & (m7r.metric == metric)].iloc[0]
        rows.append(_row(GROUPS[2], "Recorded LADOT timing", r, "delta_cyc_lo", "delta_cyc_hi",
                         "results/m7/recorded/effects.csv", pct))
    return pd.DataFrame(rows)


FORECASTER_LABELS = {"oracle": "Live signal data", "plan": "Inferred fixed plan"}


def ghost_effects(results: Path, metric: str = "stops", pct: bool = False) -> pd.DataFrame:
    """The ghost-car replay's test-half effects (M7) for every advice source: the recorded LADOT timing first,
    then the reconstructed timing with unknown gaps read as red and as green; live signal data and the inferred
    fixed plan in each. Intervals: over trips (lo, hi) and over signal cycles (lo2, hi2). Adds `advised`."""
    rows, sources = [], []
    rec = results / "m7" / "recorded" / "effects.csv"
    if rec.exists():
        sources.append(("Recorded LADOT timing", pd.read_csv(rec), None, "results/m7/recorded/effects.csv"))
    rep = pd.read_csv(results / "m7" / "replay" / "effects.csv")
    for ua in ("red", "green"):
        sources.append((f"Reconstructed timing, unknown gaps as {ua}", rep, ua, "results/m7/replay/effects.csv"))
    for group, df, ua, source in sources:
        for fc, label in FORECASTER_LABELS.items():
            sel = (df.half == "test") & (df.forecaster == fc) & (df.metric == metric)
            if ua is not None:
                sel &= df.unknown_as == ua
            r = df[sel].iloc[0]
            row = _row(group, label, r, "delta_cyc_lo", "delta_cyc_hi", source, pct)
            row["advised"] = float(r["mean"]) * (100.0 / r.base if pct else 1.0)
            rows.append(row)
    return pd.DataFrame(rows)


def corridor_effects(results: Path, metric: str = "stops", pct: bool = False) -> pd.DataFrame:
    """The SUMO corridor built from Lankershim (M6): advised minus driving at the limit, perfect and realistic
    driver. Intervals: over trips (lo, hi) and over seeds (lo2, hi2). Adds `advised`."""
    df = pd.read_csv(results / "ngsim" / "corridor" / "effects.csv", dtype={"level": str})
    rows = []
    for level, label in (("-", "Perfect driver"), ("realistic", "Realistic driver")):
        r = df[(df.level.fillna("-") == level) & (df.metric == metric)].iloc[0]
        row = _row(GROUPS[1], label, r, "delta_seed_lo", "delta_seed_hi", "results/ngsim/corridor/effects.csv", pct)
        row["advised"] = float(r["mean"]) * (100.0 / r.base if pct else 1.0)
        rows.append(row)
    return pd.DataFrame(rows)
