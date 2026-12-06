"""Recorded signal timing (ADR-0022): RSM parsing, green placement, shift fitting, interval overlap."""
import numpy as np
import pandas as pd
import pytest

from greenwave.signals import recorded as R

SAMPLE = """ Report Date Generated: 06/17/05    Time: 18:11:01

            REAL-TIME SPLIT MONITOR REPORT
                  INTERSECTION  89

  TIME   TP ST CYC OFS   1   2   3   4   5   6   7   8

08:26:55  2    100  15   0 100   0   0   0 100   0   0
08:28:35  2    100  15   0  85   7   0   0  85   0   7
08:30:15  2    100  15   0  84   7   0   0  84   0   7
"""


def test_parse_rsm_reads_cycles_and_phase_greens():
    c = R.parse_rsm(SAMPLE)
    assert len(c) == 3
    assert c.stamp.tolist() == [8 * 3600 + 26 * 60 + 55, 8 * 3600 + 28 * 60 + 35, 8 * 3600 + 30 * 60 + 15]
    assert c.cycle.tolist() == [100, 100, 100] and c.offset.tolist() == [15, 15, 15]
    assert c.g2.tolist() == [100, 85, 84] and c.g3.tolist() == [0, 7, 7] and c.g8.tolist() == [0, 7, 7]


def _cycles(greens, start=1000, cycle=100):
    return pd.DataFrame(dict(stamp=[start + cycle * i for i in range(len(greens))], cycle=cycle, offset=0,
                             **{f"g{p}": (greens if p == 2 else [0] * len(greens)) for p in range(1, 9)}))


def test_greens_end_anchor_and_full_cycle():
    c = _cycles([60, 100, 70])
    gs, ge = R.greens(c, 2, shift=0.0, anchor="end", t0_local=0.0)
    assert gs.tolist() == [940, 1000, 1130] and ge.tolist() == [1000, 1100, 1200]
    reds = R.reds(gs, ge, 0, 2000)
    assert [(r.start, r.end) for r in reds] == [(1100, 1130)]     # the full-green cycle joins its neighbour


def test_greens_start_anchor():
    gs, ge = R.greens(_cycles([60, 70]), 2, shift=5.0, anchor="start", t0_local=0.0)
    assert gs.tolist() == [1005, 1105] and ge.tolist() == [1065, 1175]


def test_bad_anchor_is_rejected():
    with pytest.raises(ValueError):
        R.greens(_cycles([60]), 2, 0.0, anchor="middle")


def test_fit_shift_recovers_a_known_shift():
    rng = np.random.default_rng(0)
    c = _cycles(list(rng.integers(55, 90, 30)), start=0)
    true_gs, true_ge = R.greens(c, 2, shift=-30.0, anchor="end", t0_local=0.0)
    cross = np.sort(np.concatenate([rng.uniform(s + 2, e, 15) for s, e in zip(true_gs, true_ge)]))
    wait = np.sort(np.concatenate([rng.uniform(a + 3, b, 20) for a, b in zip(true_ge[:-1], true_gs[1:])]))
    c_local = c.assign(stamp=c.stamp + R.T0_LOCAL_S)      # fit_shift uses the real clock origin
    fit = R.fit_shift(c_local, 2, cross, wait, grid=np.arange(-60, 0.01, 0.5))
    assert fit["anchor"] == "end" and abs(fit["shift"] + 30.0) <= 0.5 and fit["score"] < 0.01


def test_late_and_standing_shares():
    gs, ge = np.array([0.0, 100.0]), np.array([60.0, 160.0])
    assert R.late_share(np.array([10.0, 62.0, 70.0, 120.0]), gs, ge) == 0.25      # 62 is on yellow
    assert R.standing_in_green_share(np.array([2.0, 50.0, 80.0, 101.0]), gs, ge) == 0.25   # 50 s into a green
    assert R.red_share(gs, ge, 0.0, 200.0) == pytest.approx(1 - 120 / 200)


def test_overlap_s():
    a = [(0.0, 10.0), (20.0, 30.0)]
    b = [(5.0, 25.0)]
    assert R.overlap_s(a, b) == 10.0
    assert R.overlap_s(a, []) == 0.0
