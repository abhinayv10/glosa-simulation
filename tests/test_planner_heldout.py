"""Second held-out seed set and the pre-registered planner rule (ADR-0018, review fix F8)."""
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from greenwave.evaluation import (DEV_SEEDS, HELDOUT_SEEDS, HIST_SEED, PLANNER_HELDOUT_SEEDS, PLANNER_RULE, matrix,
                                  planner_decision, planner_heldout_cells)

ROOT = Path(__file__).resolve().parents[1]


def test_planner_heldout_seeds_are_new_and_unused_elsewhere():
    used = set(DEV_SEEDS) | set(HELDOUT_SEEDS) | {HIST_SEED, 7, 11}
    assert not used & set(PLANNER_HELDOUT_SEEDS) and len(PLANNER_HELDOUT_SEEDS) == 10
    assert not {c.seed for c in matrix(list(DEV_SEEDS))} & set(PLANNER_HELDOUT_SEEDS)
    for f in (ROOT / "scripts").glob("*.py"):
        text = f.read_text(encoding="utf-8")
        if f.name != "m5_planner_heldout.py":
            assert "PLANNER_HELDOUT_SEEDS" not in text and not re.search(r"\b20(0[1-9]|10)\b(?!-\d)", text), f.name


def test_planner_heldout_cells():
    cells = planner_heldout_cells()
    assert len(cells) == 2 * 10 * 3
    cand = [c for c in cells if c.factor == "replan"]
    assert all(c.planner == "replan" and c.horizon == PLANNER_RULE["candidate"][1] for c in cand)
    cur = [c for c in cells if c.factor == "horizon"]
    assert all(c.planner == "constant" and c.horizon == PLANNER_RULE["current"][1] for c in cur)
    assert all(not c.key.endswith("_rp") for c in cells)       # keys of the cells this decision was made on


def _trips(gain, travel_cost=0.0, fuel_cost=0.0, noise=0.05, gain_actuated=None):
    rng = np.random.default_rng(1)
    rows = []
    for sc in ("fixed", "actuated"):
        g = gain if sc == "fixed" or gain_actuated is None else gain_actuated
        for s in range(2001, 2011):
            for d in range(30):
                k = dict(scenario=sc, demand=1.0, seed=s, depart=d, broken_promises=0)
                rows.append(dict(k, factor="horizon", level="3", stops=1.0 + rng.normal(0, noise),
                                 travel_time=300.0, fuel_g=200.0))
                rows.append(dict(k, factor="replan", level="4", stops=1.0 - g + rng.normal(0, noise),
                                 travel_time=300.0 + travel_cost, fuel_g=200.0 + fuel_cost))
    return pd.DataFrame(rows)


def test_rule():
    ok = planner_decision(_trips(0.0, gain_actuated=0.2))          # equal on one corridor, fewer on the other
    assert ok["adopt_candidate"] and ok["fewer_stops_somewhere"]
    json.dumps(ok)                                                  # saved as decision.json
    assert not planner_decision(_trips(0.0))["adopt_candidate"]     # no gain anywhere
    worse = planner_decision(_trips(-0.2, gain_actuated=0.2))        # more stops on one corridor
    assert not worse["adopt_candidate"] and not worse["corridors"]["fixed"]["checks"]["stops_not_higher"]
    fuel = planner_decision(_trips(0.2, fuel_cost=3.0))              # +3 g > 1% of 200 g
    assert not fuel["adopt_candidate"] and not fuel["corridors"]["fixed"]["checks"]["fuel_ok"]
