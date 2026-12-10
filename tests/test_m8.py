"""M8 (ADR-0023): planner variants, northbound mirroring and the paired reading."""
import numpy as np
import pandas as pd
import pytest

from greenwave.ghost import (M7_PLANNER, M8_PLANNER, GhostRun, NoPlannedStop, Variant, mirror_nb, paired_effects,
                             read_claim, stop_positions)


def test_m7_planner_is_the_reference_settings():
    assert M7_PLANNER == Variant(margin_start_s=1.0, margin_end_s=2.0, queue=True, no_planned_stop=False,
                                 platoon_gap_s=None)
    assert M8_PLANNER.platoon_gap_s == 4.0 and M8_PLANNER.no_planned_stop and not M8_PLANNER.queue


class _Ctl:
    def __init__(self, expected):
        self.first_ahead, self.expected, self.log = "I2", expected, []

    def tick(self, t, x, v):
        return 7.0


def test_no_planned_stop_drops_advice_only_when_next_signal_is_planned_red():
    assert NoPlannedStop(_Ctl({"I2": True})).tick(0, 0, 10) == 7.0
    assert NoPlannedStop(_Ctl({"I2": False})).tick(0, 0, 10) == float("inf")
    assert NoPlannedStop(_Ctl({})).tick(0, 0, 10) == 7.0


def test_mirror_nb_keeps_rear_behind_front():
    df = pd.DataFrame(dict(direction=[2, 4], y=[100.0, 100.0], length=[5.0, 5.0]))
    m = mirror_nb(df)
    assert list(m.y) == [-100.0]
    # NB rear at y - length = 95 becomes -95 = y' + length, as for SB
    assert m.y.iloc[0] + m.length.iloc[0] == -95.0


def _runs(delta_by_trip):
    rows = []
    for i, d in enumerate(delta_by_trip):
        rows.append(dict(trip=i, half="test", cycle=i // 5, condition="b", stops=1.0))
        rows.append(dict(trip=i, half="test", cycle=i // 5, condition="a", stops=1.0 + d))
    return pd.DataFrame(rows)


def test_paired_effects_and_reading():
    e = paired_effects(_runs([-1.0] * 20), "a", "b", ("stops",))
    assert e.delta.iloc[0] == pytest.approx(-1.0)
    assert read_claim(e, "stops") == "lower"
    e = paired_effects(_runs([1.0] * 20), "a", "b", ("stops",))
    assert read_claim(e, "stops") == "higher"
    e = paired_effects(_runs([1.0, -1.0] * 10), "a", "b", ("stops",))
    assert read_claim(e, "stops") == "no clear effect"


def test_stop_positions_first_in_line_vs_queue():
    lines = [("I2", 100.0), ("I3", 0.0)]
    # stops at 103 (3 m before the line: first in line) and at 40 (60 m before the next line: in a queue)
    y = np.array([120, 110, 103, 103, 90, 60, 40, 40, 20, 5], float)
    v = np.array([10, 5, 0, 0, 8, 8, 0, 0, 8, 8], float)
    run = GhostRun(np.arange(len(y)) * 1.0, y, v, np.zeros(len(y)), True, 0, [])
    assert stop_positions(run, lines) == (1, 1)
