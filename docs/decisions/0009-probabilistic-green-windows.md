# ADR-0009: Uncertain green windows as empirical start-time samples; plan on the p = 0.85 reliable start

- **Status:** accepted
- **Date:** 2026-11-09
- **Milestone:** M2

## Context
For actuated signals the planner cannot know exactly when green starts. Options for representing this:
1. **Min / max bounds only** (J2735-style). Simple, but planning on `start_max` wastes every early return, and
   planning on `start_min` is reckless.
2. **Parametric distribution** (e.g. normal). The real distribution is bounded and multi-modal (often a spike at
   "cross gapped out at min green" plus a tail), so a normal fits badly.
3. **Empirical samples** from history. Exact shape, trivially conditioned (filter the samples), needs enough data.

## Decision
`GreenWindow.start_samples` holds empirical start times. The planner uses
`start_by(p)` = the time by which green has started with probability ≥ p (`p_required = 0.85`), and only counts
an arrival as green from there on. When stopped, expected release = median of the samples still in the future.

**Conditioning (the "congestion as predictor" idea, first form):** `ActuatedForecaster` buckets historical early
returns by cross-street flow over the previous 5 minutes (0–150 / 150–300 / 300–450 / 450+ veh/h, both
directions). At runtime it is fed the current cross flow (detector counts in deployment). Sparse buckets borrow
from neighbours, then fall back to all data.

**Live state (optional):** when the current signal state is available (SPaT-style), a window that has visibly
started becomes exact, and a window that has not started yet is conditioned on "not before now".

## Consequences
- p is a trust dial: higher p = fewer broken promises, fewer usable greens. M5 sweeps it.
- Live state is also an M5 dial (see the addendum); it costs a little time and fuel here and saves no stops.
- Forecast quality is measured directly (start-time error 60 s ahead, and how often the reliable start is not
  too early) in addition to trip outcomes.
- The forecaster needs history per signal per demand level; on a real corridor that comes from controller
  logs or is inferred from probe data (M4).

## Addendum 2026-12-05: what live state does (review fix F2)
M2 showed live state making no difference to forecasts and slightly worse trips. This was checked as a possible
bug; it is not one. Both effects are what the design implies.

**Forecasts.** The 60 s lead used in M2 is before any green has started, so live state has nothing to add
there. Measured at several leads (`scripts/m2_robustness.py` → `results/m2/forecast_quality_by_lead.csv`,
361 windows), live state cuts the start error only in the last seconds before a green:

| Lead (s) | 5 | 10 | 20 | 30 | 60 |
|---|---|---|---|---|---|
| Start MAE, demand-conditioned (s) | 0.92 | 0.94 | 0.95 | 1.02 | 1.06 |
| + live state (s) | **0.74** | **0.87** | 0.95 | 1.02 | 1.06 |
| Reliable start not early, + live state | 94.7% | 93.4% | 93.1% | 92.5% | 92.2% |

**Trips.** M5 dial `live_state` (actuated corridor, 5 seeds × 51 departures, paired with the reference run on
the same traffic; `scripts/m5_matrix.py`): stops unchanged on all 255 trips; travel time **+1.23 s** (95% CI
+0.66 to +1.76) and fuel **+1.75 g** (+1.39 to +2.11). Re-plans triggered by lost alignment rise from 0.09 to
0.68 per trip (22 → 172), and advice changes from 4.49 to 5.16 per trip.

**Why.** When a light is still red near the car's arrival, conditioning on "not started yet" drops the early
start samples, so the p = 0.85 reliable start moves later. Once it passes the planned arrival the plan has
lost alignment and the advice slows the car. The slow-downs avoid no stop: stops are identical on all 255
paired trips, so the history-only forecast was already good enough to pass these lights without stopping, and
the extra information near the light shows up only as late, unnecessary slow-downs.

**Decision.** Live state stays optional and off in the deployed configuration. A possible change is
hysteresis: a lower probability to abandon a plan than to adopt one, so that a light still red a few seconds
before arrival does not trigger a slow-down by itself. This is not built or measured.
