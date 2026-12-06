"""ADR-0020 held-out check: decide the lost-alignment check on a third set of unused seeds (3001-3010).

Same cells as scripts/m5_alignment.py, on ALIGN_HELDOUT_SEEDS, then the rule written in ADR-0020 (and
evaluation.ALIGN_RULE) before this run. Writes results/m5/alignment_heldout/ (trips, effects, vs_current,
decision.json, manifest).

Usage: python scripts/m5_alignment_heldout.py [--workers 12]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from greenwave.evaluation import ALIGN_HELDOUT_SEEDS, alignment_decision  # noqa: E402
from m5_alignment import run  # noqa: E402

OUT = ROOT / "results" / "m5" / "alignment_heldout"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=12)
    args = ap.parse_args()
    trips = run(list(ALIGN_HELDOUT_SEEDS), OUT, args.workers, __file__, "heldout")
    d = alignment_decision(trips)
    d.update(seeds=list(ALIGN_HELDOUT_SEEDS), trips=len(trips))
    (OUT / "decision.json").write_text(json.dumps(d, indent=2))
    print("\nDecision:", json.dumps({k: v["checks"] for k, v in d["checks"].items()}, indent=1),
          "\nadopt next-signal check ->", d["adopt_candidate"])


if __name__ == "__main__":
    main()
