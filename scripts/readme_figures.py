"""Figures for the top of the README, drawn from results/ with the dashboard's own chart code (greenwave.summary
and greenwave.viz.charts), so the README and the Overview page always show the same numbers.

Output: docs/images/summary-effects.png (the advice's effect on stops in every setting it was tested).
Needs no running dashboard; uses kaleido (pinned in requirements.txt) for the static export.

Usage: python scripts/readme_figures.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from greenwave import summary  # noqa: E402
from greenwave.viz import charts  # noqa: E402

OUT = ROOT / "docs" / "images"
INTERVALS = ("95% interval over trips", "95% interval over seeds (simulation) or signal cycles (real traffic)")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    stops = summary.effects(ROOT / "results", "stops")
    fig = charts.effect_chart(stops, "change in stops per trip, % of the unadvised mean", "light", fmt="+.0f",
                              group_col="group", interval_names=INTERVALS, unit="%",
                              hint=("fewer stops", "more stops"))
    fig.update_layout(width=1000, margin=dict(l=10, r=30, t=40, b=80))
    path = OUT / "summary-effects.png"
    fig.write_image(path, scale=2)
    print(path.relative_to(ROOT))
    print(stops[["group", "label", "est", "lo", "hi", "lo2", "hi2"]].round(2).to_string(index=False))


if __name__ == "__main__":
    main()
