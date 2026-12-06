"""Held-out seeds and the pre-registered horizon rule (ADR-0017, review fix F5)."""
import re
from pathlib import Path

import numpy as np
import pandas as pd

from greenwave.evaluation import (DEV_SEEDS, HELDOUT_SEEDS, HIST_SEED, HORIZON_RULE, heldout_cells,
                                  horizon_decision, matrix)

ROOT = Path(__file__).resolve().parents[1]


def test_heldout_seeds_are_unused_elsewhere():
    used = set(DEV_SEEDS) | {HIST_SEED, 7, 11}                     # 7 and 11: M3 energy fit and check
    assert not used & set(HELDOUT_SEEDS) and len(HELDOUT_SEEDS) == 10
    assert not {c.seed for c in matrix(list(DEV_SEEDS))} & set(HELDOUT_SEEDS)
    # no script other than the held-out one names a held-out seed or the constant
    for f in (ROOT / "scripts").glob("*.py"):
        text = f.read_text(encoding="utf-8")
        if f.name != "m5_heldout.py":
            assert not re.search(r"\bHELDOUT_SEEDS\b", text) and not re.search(r"\b10(0[1-9]|10)\b", text), f.name


def test_heldout_cells():
    cells = heldout_cells()
    assert len(cells) == 2 * 10 * 3 + 10                                       # + p = 0.5 (actuated)
    assert all(c.scenario == "actuated" and c.p_required == 0.5 for c in cells if c.factor == "p_required")
    hz = [c for c in cells if c.factor == "horizon"]
    assert all(c.horizon == HORIZON_RULE["candidate"] and c.level == c.horizon for c in hz)
    assert all(c.horizon == HORIZON_RULE["current"] for c in cells if c.factor == "reference")
    # ADR-0017 predates the re-plan planner: its cells stay constant-planner, with their original cache keys
    assert all(c.planner == "constant" and not c.key.endswith("_rp") for c in cells if c.advised)


def _trips(stop_gain, travel_cost, seeds=range(1, 6), deps=range(20), noise=0.0):
    rng = np.random.default_rng(0)
    rows = []
    for sc in ("fixed", "actuated"):
        for s in seeds:
            for d in deps:
                k = dict(scenario=sc, demand=1.0, seed=s, depart=d, broken_promises=0)
                rows.append(dict(k, factor="reference", level="-", stops=1.0 + rng.normal(0, noise),
                                 travel_time=300.0, fuel_g=200.0))
                rows.append(dict(k, factor="horizon", level="3", stops=1.0 - stop_gain + rng.normal(0, noise),
                                 travel_time=300.0 + travel_cost, fuel_g=200.0))
    return pd.DataFrame(rows)


def test_rule_adopts_only_a_clear_and_cheap_gain():
    ok = horizon_decision(_trips(0.2, 0.5, noise=0.1))
    assert ok["adopt_candidate"]
    import json
    json.dumps(ok)                                                             # saved as decision.json
    slow = horizon_decision(_trips(0.2, 4.0, noise=0.1))                       # +4 s > 1% of 300 s
    assert not slow["adopt_candidate"] and not slow["corridors"]["fixed"]["checks"]["travel_time_ok"]
    unclear = horizon_decision(_trips(0.01, 0.0, noise=0.5))                    # gain lost in noise
    assert not unclear["adopt_candidate"] and not unclear["corridors"]["fixed"]["checks"]["fewer_stops"]
