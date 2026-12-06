"""Chart helpers (greenwave.viz.charts), the headline tables (greenwave.summary) and the timing-window counts
(scripts/m7_timing_window.py). Charts are checked for what they encode, not for how they look."""
import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from greenwave import summary
from greenwave.viz import charts
from greenwave.viz.theme import TOKENS

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"


def _effects():
    return pd.DataFrame(dict(group=["g1", "g1", "g2"], label=["a", "b", "c"], est=[-1.0, 0.5, 2.0],
                             lo=[-1.5, 0.1, 1.0], hi=[-0.5, 0.9, 3.0], lo2=[-2.0, -0.2, 0.5], hi2=[-0.2, 1.2, 3.5]))


def test_rows_with_groups_puts_a_heading_before_each_group():
    ys, ticks, texts = charts._rows_with_groups(_effects(), "group")
    assert texts == ["<b>g1</b>", "a", "b", "<b>g2</b>", "c"]
    assert ys == [-1.0, -2.0, -4.6]                    # 0.6 gap before the second group's heading
    assert len(ticks) == len(texts)


def test_effect_chart_draws_both_intervals_and_includes_zero():
    d = _effects().assign(est=[1.0, 2.0, 3.0], lo=[0.5, 1.5, 2.5], hi=[1.5, 2.5, 3.5], lo2=[0.2, 1.2, 2.2],
                          hi2=[1.8, 2.8, 3.8])
    fig = charts.effect_chart(d, "x", group_col="group", unit="%", fmt="+.0f")
    lines = [tr for tr in fig.data if tr.mode == "lines" and tr.x[0] is not None]
    assert sorted(tuple(tr.x) for tr in lines if tr.line.width == 7) == [(0.5, 1.5), (1.5, 2.5), (2.5, 3.5)]
    assert sorted(tuple(tr.x) for tr in lines if tr.line.width == 1.5) == [(0.2, 1.8), (1.2, 2.8), (2.2, 3.8)]
    dots = [tr for tr in fig.data if tr.mode and tr.mode.startswith("markers")][0]
    assert list(dots.text) == ["+1%", "+2%", "+3%"]
    lo, hi = fig.layout.xaxis.range
    assert lo < 0 < hi                                  # zero, the 'no effect' line, is always in view


def test_effect_chart_small_copy_drops_values_and_legend():
    fig = charts.effect_chart(_effects(), "x", show_values=False, show_legend=False)
    dots = [tr for tr in fig.data if tr.mode and tr.mode.startswith("markers")][0]
    assert dots.mode == "markers" and fig.layout.showlegend is False


def test_dumbbell_pairs_each_label_and_keeps_labels_in_frame():
    rows = pd.DataFrame(dict(label=["x", "y"], a=[34.6, 48.9], b=[4.1, 0.0]))
    fig = charts.dumbbell(rows, "%", names=("chance", "aligned"))
    connectors = [tr for tr in fig.data if tr.mode == "lines"]
    assert {tuple(tr.x) for tr in connectors} == {(34.6, 4.1), (48.9, 0.0)}
    aligned = [tr for tr in fig.data if tr.name == "aligned"][0]
    assert all(p != "middle left" for p in aligned.textposition)      # near zero: never left into the axis
    assert fig.layout.xaxis.range[0] < 0


def test_lollipop_marks_the_best_and_the_gaps():
    fig = charts.lollipop(pd.DataFrame(dict(label=["p", "q"], value=[0.0, 4.6])), "cost")
    dots = [tr for tr in fig.data if tr.mode == "markers+text"][0]
    assert list(dots.text) == ["+4.6", "best"]          # drawn bottom-up


def test_share_bars_stack_to_the_whole_and_label_big_segments():
    rows = pd.DataFrame(dict(label=["I1"], r=[0.73], u=[0.09], g=[0.18]))
    fig = charts.share_bars(rows, [("r", "red", "#f00"), ("u", "unknown", "#888"), ("g", "green", "#0f0")], "share")
    assert sum(tr.x[0] for tr in fig.data) == pytest.approx(100.0)
    assert [tr.text[0] for tr in fig.data] == ["73%", "9%", "18%"]
    assert fig.layout.barmode == "stack"


def test_pareto_labels_merge_points_that_overprint():
    d = pd.DataFrame(dict(mode=["limit", "eco", "balanced", "fastest"], t=[327.5, 335.55, 335.55, 335.55],
                          e=[286.0, 284.0, 284.0, 284.0]))
    scale = pd.DataFrame(dict(t=[327.5, 348.4], e=[212.3, 286.0]))
    assert charts.pareto_labels(d, "t", "e", scale) == ["limit", "eco, balanced, fastest", "", ""]


def test_style_axes_themes_every_subplot_axis():
    win = pd.DataFrame(dict(kind=["recorded_red", "reconstructed_red", "unknown", "crossings", "standing"],
                            start=[0.0, 5.0, 20.0, 0.0, 0.0], end=[10.0, 10.0, 25.0, 2.0, 1.0],
                            value=[np.nan, np.nan, np.nan, 3, 1]))
    fig = charts.signal_timeline(win)
    grid = TOKENS["light"]["grid"]
    assert fig.layout.xaxis.gridcolor == grid and fig.layout.xaxis2.gridcolor == grid
    assert fig.layout.yaxis2.gridcolor == grid
    names = [tr.name for tr in fig.data if tr.showlegend is not False]
    assert names.count("Red") == 1                       # one entry for the red mark used on both tracks


# ------------------------------------------------------------------------------------------- summary tables

needs_results = pytest.mark.skipif(not (RESULTS / "m7" / "replay" / "effects.csv").exists(),
                                   reason="results files not present")


@needs_results
def test_summary_effects_reads_the_files_unchanged():
    raw = pd.read_csv(RESULTS / "m5" / "effects.csv", dtype={"level": str})
    r = raw[(raw.scenario == "fixed") & (raw.factor == "reference") & (raw.metric == "stops")].iloc[0]
    s = summary.effects(RESULTS, "stops", pct=False)
    row = s[s.label == "Fixed-time signals"].iloc[0]
    assert (row.est, row.lo, row.hi, row.lo2, row.hi2) == (r.delta, r.delta_lo, r.delta_hi, r.delta_seed_lo,
                                                           r.delta_seed_hi)
    p = summary.effects(RESULTS, "stops", pct=True)
    assert p[p.label == "Fixed-time signals"].iloc[0].est == pytest.approx(100 * r.delta / r.base)
    assert list(dict.fromkeys(s.group)) == list(summary.GROUPS)


@needs_results
def test_ghost_effects_cover_every_advice_source_on_the_test_half():
    g = summary.ghost_effects(RESULTS, "travel_time")
    assert len(g) == (6 if (RESULTS / "m7" / "recorded" / "effects.csv").exists() else 4)
    assert set(g.label) == set(summary.FORECASTER_LABELS.values())
    raw = pd.read_csv(RESULTS / "m7" / "replay" / "effects.csv")
    r = raw[(raw.half == "test") & (raw.unknown_as == "green") & (raw.forecaster == "plan") &
            (raw.metric == "travel_time")].iloc[0]
    row = g[(g.group.str.endswith("as green")) & (g.label == "Inferred fixed plan")].iloc[0]
    assert (row.est, row.lo2, row.hi2, row.advised) == (r.delta, r.delta_cyc_lo, r.delta_cyc_hi, r["mean"])


@needs_results
def test_corridor_effects_perfect_and_realistic():
    c = summary.corridor_effects(RESULTS, "fuel_g")
    assert list(c.label) == ["Perfect driver", "Realistic driver"]
    assert (c.lo <= c.est).all() and (c.est <= c.hi).all()


# --------------------------------------------------------------------------------- timing-window counts

def _window_module():
    spec = importlib.util.spec_from_file_location("m7_timing_window", ROOT / "scripts" / "m7_timing_window.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_counts_bins_crossings():
    w = _window_module()
    c = w.counts(np.array([0.5, 1.5, 2.1, 9.0, 11.0]), 0.0, 10.0, 2.0)
    assert c.start.tolist() == [0, 2, 4, 6, 8] and c.value.tolist() == [2, 1, 0, 0, 1]     # 11.0 is outside


def test_standing_counts_distinct_vehicles_per_bin():
    w = _window_module()
    frames = pd.DataFrame(dict(t=[0.1, 0.5, 0.9, 1.2, 1.3, 3.5], trip=[1, 1, 2, 1, 1, 3]))
    s = w.standing(frames, 0.0, 4.0, 1.0)
    assert s.value.tolist() == [2, 1, 0, 1]               # one vehicle seen in many frames counts once


def test_clip_keeps_overlapping_intervals_only():
    w = _window_module()

    class Iv:
        def __init__(self, a, b):
            self.start, self.end = a, b
    out = w.clip([Iv(-5, 2), Iv(3, 4), Iv(9, 12), Iv(12, 15)], 0.0, 10.0, "red")
    assert [(o["start"], o["end"]) for o in out] == [(0.0, 2), (3, 4), (9, 10.0)]
