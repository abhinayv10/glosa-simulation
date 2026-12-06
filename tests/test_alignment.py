"""Next-signal lost-alignment check for the re-plan planner, its cells and its pre-registered rule (ADR-0020)."""
import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

import greenwave.advisory as advisory
from greenwave.advisory import AdvisoryController
from greenwave.evaluation import (ALIGN_HELDOUT_SEEDS, DEV_SEEDS, HELDOUT_SEEDS, HIST_SEED, PLANNER_HELDOUT_SEEDS,
                                  Cell, alignment_cells, alignment_decision, matrix, planner_heldout_cells)
from greenwave.optimizer.band import BandConfig, SignalAhead
from greenwave.optimizer.cost import CostWeights
from greenwave.vehicle import VehicleParams

ROOT = Path(__file__).resolve().parents[1]


def _controller(alignment: str, monkeypatch, red: set[str]) -> AdvisoryController:
    def fake_profile(speeds, t, v, sigs, *a, **k):
        return SimpleNamespace(outcomes=[SimpleNamespace(signal_id=s.signal_id, green=s.signal_id not in red)
                                         for s in sigs])
    monkeypatch.setattr(advisory, "evaluate_profile", fake_profile)
    c = AdvisoryController([("J1", 100.0), ("J2", 300.0), ("J3", 500.0)], forecaster=None,
                           cfg=BandConfig(v_max=14, v_min=8, alignment=alignment), veh=VehicleParams(),
                           weights=CostWeights())
    c.plan, c.first_ahead, c.profile = object(), "J1", (12.0, 11.0, 10.0)
    c.expected = {"J1": True, "J2": True, "J3": True}
    return c


@pytest.mark.parametrize("alignment, red, expected", [
    ("horizon", {"J2"}, "lost alignment at J2"),
    ("next", {"J2"}, None),                       # a later signal is re-planned at the next signal anyway
    ("next", {"J1"}, "lost alignment at J1"),
    ("horizon", set(), None),
])
def test_alignment_check_scope(monkeypatch, alignment, red, expected):
    c = _controller(alignment, monkeypatch, red)
    ahead = [SignalAhead(s, x - 50.0) for s, x in c.stop_lines]
    assert c._replan_reason(10.0, 50.0, 12.0, ahead) == expected


def test_alignment_value_is_validated():
    with pytest.raises(ValueError):
        BandConfig(v_max=14, v_min=8, alignment="sometimes")


def test_cells_reuse_m5_runs_and_never_mix_checks():
    cells = alignment_cells(DEV_SEEDS)
    keys = [c.key for c in cells]
    assert len(keys) == len(set(keys)) == 2 * 5 * 6
    current = [c for c in cells if c.alignment == "horizon" and c.advised]
    assert current and all(c.key.endswith("_rp") for c in current)        # the pre-ADR-0020 M5 cell keys
    cand = [c for c in cells if c.alignment == "next" and c.advised]
    assert cand and all(c.key.endswith("_an") for c in cand)
    # since ADR-0020 the M5 matrix uses the next-signal check, so it never reuses a whole-horizon run
    assert all(c.key.endswith("_rp_an") for c in matrix(list(DEV_SEEDS)) if c.advised and c.planner == "replan")
    # earlier held-out decisions stay reproducible whatever the default becomes
    assert all(c.alignment == "horizon" for c in planner_heldout_cells() if c.advised and c.planner == "replan")
    assert Cell("fixed", "reference", "-", 1, alignment="horizon").key != Cell("fixed", "reference", "-", 1).key


def test_alignment_heldout_seeds_are_unused_elsewhere():
    used = set(DEV_SEEDS) | set(HELDOUT_SEEDS) | set(PLANNER_HELDOUT_SEEDS) | {HIST_SEED, 7, 11}
    assert not used & set(ALIGN_HELDOUT_SEEDS) and len(ALIGN_HELDOUT_SEEDS) == 10
    for f in (ROOT / "scripts").glob("*.py"):
        if f.name != "m5_alignment_heldout.py":
            text = f.read_text(encoding="utf-8")
            assert "ALIGN_HELDOUT_SEEDS" not in text and not re.search(r"\b30(0[1-9]|10)\b", text), f.name


def _trips(changes_cut: float, stop_rise: float, noise: float = 0.02):
    rng = np.random.default_rng(0)
    rows = []
    for sc in ("fixed", "actuated"):
        for s in range(1, 6):
            for d in range(30):
                k = dict(scenario=sc, demand=1.0, seed=s, depart=d, broken_promises=0, travel_time=300.0,
                         fuel_g=200.0, replans=9.0)
                for factor, level, drv, cand in (("reference", "-", "perfect", False),
                                                 ("alignment", "next", "perfect", True),
                                                 ("driver", "realistic", "realistic", False),
                                                 ("alignment", "next_realistic", "realistic", True)):
                    base_changes = 25.0 if drv == "realistic" else 5.0
                    rows.append(dict(k, factor=factor, level=level, driver=drv,
                                     stops=0.3 + (stop_rise if cand else 0) + rng.normal(0, noise),
                                     advice_changes=base_changes - (changes_cut if cand else 0)
                                     + rng.normal(0, noise)))
    return pd.DataFrame(rows)


def test_rule_adopts_fewer_changes_at_no_cost_only():
    assert alignment_decision(_trips(changes_cut=15, stop_rise=0.0))["adopt_candidate"]
    more_stops = alignment_decision(_trips(changes_cut=15, stop_rise=0.1))
    assert not more_stops["adopt_candidate"]
    assert not more_stops["checks"]["fixed/perfect"]["checks"]["stops_not_higher"]
    same = alignment_decision(_trips(changes_cut=0, stop_rise=0.0))
    assert not same["adopt_candidate"] and not same["checks"]["fixed/realistic"]["checks"]["fewer_advice_changes"]
