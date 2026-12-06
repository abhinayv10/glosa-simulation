# ADR-0018: Re-plan-aware planner (a speed per segment), decided on a second held-out seed set

- **Status:** accepted (rule passed on held-out seeds 2001-2010; the sections above the results were
  written before that run)
- **Date:** 2026-12-05
- **Milestone:** M5 (review fix F8)

## Context
The planner (ADR-0005, ADR-0006) scores each candidate as one cruise speed through every signal in the horizon,
but the controller re-plans each time the car passes a signal (ADR-0007), so only the speed up to the next
signal is ever driven. Far ahead, a constant speed that passes the next signal on green often meets later reds,
so stopping at the next signal looks cheaper than it is. That is why longer horizons gave more stops (stops at
J5 on the fixed corridor: 0 / 0.24 / 0.52 per trip at horizons 3 / 4 / 8, development seeds 1-5) and why
ADR-0017 adopted horizon 3.

## Decision (implemented; adoption depends on the rule below)
`BandConfig.planner = "replan"` (`greenwave/optimizer/replan.py`):
- A candidate speed applies to the first segment only. Its cost is that segment plus the best cost-to-go
  afterwards, where every later segment has its own cruise speed: dynamic programming backwards over the
  signals, state = (time, speed) crossing a signal on a 0.25 s / 0.25 m/s grid.
- Rounding guard: from the *exact* state at each later signal, every next speed is simulated exactly and only
  the cost beyond it comes from the grid (rollout with one-step lookahead); each candidate is then evaluated
  exactly along its speed profile, and the constant-speed continuation is kept when cheaper. So the result is
  never worse than the constant planner for the same first-segment speed. On 40 random three-signal corridors
  the chosen plan is within 0.25 cost units of the brute-force optimum over all per-segment speeds (the
  constant planner's best plan is worse than that optimum by more than 1 unit in 23 of 40).
- Lost-alignment checks follow the planned speed of each segment, not one constant speed.
- Advised speed in an all-green band: not simply the fastest. With re-planning, a faster first segment often
  only means arriving early and slowing for the next one; each such swing costs fuel that the energy-blind cost
  does not price. Among speeds within the DP's time resolution (0.25 s) of the cheapest, the one closest to its
  planned next-segment speed is advised. The first version, without this, used 2.3 g more fuel per trip on
  the actuated corridor (accelerating fuel +3.3 g, cruising -1.5 g, positive kinetic energy per metre +22%;
  advised speed raised 22 vs 11 km/h per trip at signal passes); with it the penalty is gone.

Development results (seeds 1-5, `scripts/m5_planner.py` -> `results/m5/planner/`): from horizon 3 up the
re-plan planner's stops do not depend on the horizon (fixed 0.28, actuated 0.13), and J5 stops stay at 0 up to
horizon 8. Against the constant planner at horizon 3, re-plan at horizon 4 gives actuated stops -0.05 (both
intervals below 0) and equal stops on the fixed corridor, with fixed-corridor fuel -1.2 g and travel time
+1.4 s (both real).

## Pre-registered held-out check (written before the run)
- **Seeds** 2001-2010 (`PLANNER_HELDOUT_SEEDS`), never run before; 1001-1010 were spent by ADR-0017. No other
  script may use them (tested).
- **One comparison:** re-plan planner at horizon 4 (candidate; horizon 4 is the code default, so the planner is
  the only change and horizons >= 3 were equivalent on development seeds) against the constant planner at
  horizon 3 (current: what ADR-0017 adopted), both corridors, 10 seeds x 51 departures, paired by seed and
  departure. Also each against driving at the limit, reported.
- **Rule** (`PLANNER_RULE`, `planner_decision`). Adopt the re-plan planner only if, on *both* corridors:
  1. stops are not higher: upper end of both 95% intervals (trip bootstrap, seed t-interval) <= +0.02 per trip;
  2. travel time and fuel rise by less than 1% of the current configuration's value at the upper end of both
     intervals;
  3. broken promises rise by at most 0.01 per trip;
  and on *at least one* corridor stops fall with both intervals below zero. Otherwise the constant planner at
  horizon 3 stays the configuration to apply.
- This rule was written after seeing the development results; that is the purpose of development seeds. The
  held-out seeds only confirm or reject it.

## Results (scripts/m5_planner_heldout.py -> results/m5/planner_heldout/, run 2026-12-05)
10 held-out seeds x 51 departures = 510 paired trips per corridor. Intervals: trip bootstrap | seed t.

**Re-plan at horizon 4 minus constant at horizon 3:**

| Corridor | Stops | Travel time | Fuel | Broken promises |
|---|---|---|---|---|
| Fixed (dev: -0.004) | +0.004 (0.000 to +0.010 \| -0.005 to +0.013) | **+2.3 s** (+1.6 to +3.0 \| +1.5 to +3.1) | **-1.3 g** (-1.6 to -1.1 \| -1.7 to -1.0) | 0 -> 0 |
| Actuated (dev: -0.05) | **-0.053** (-0.078 to -0.031 \| -0.070 to -0.035) | +0.3 s (+0.02 to +0.59 \| -0.03 to +0.64) | +0.16 g (-0.04 to +0.34 \| +0.04 to +0.28) | 0 -> 0 |

Rule limits: stops +0.02; travel time +3.5 s (fixed) / +3.2 s (actuated); fuel +2.2 g / +2.0 g. Every check
passes on both corridors and stops fall on the actuated corridor: **the rule adopts the re-plan planner.**

What it buys and costs, plainly: on the actuated corridor 0.05 fewer stops per trip (a 29% cut in the stops
left after advice, 0.18 -> 0.13); on the fixed corridor the same stops, 1.3 g less fuel and 2.3 s more travel
time (0.65%; larger than on development seeds, +1.4 s, but inside the limit). Its main value is that the
horizon no longer matters, so the setting cannot be mis-tuned.

**Against driving at the limit** (held-out, both intervals exclude 0 for every row):

| | Stops | Travel time | Fuel |
|---|---|---|---|
| Fixed, constant h3 | -1.64 | +15.2 s | -6.0 g |
| Fixed, re-plan h4 | -1.63 | +17.4 s | -7.4 g |
| Actuated, constant h3 | -1.31 | +14.4 s | -3.9 g |
| Actuated, re-plan h4 | -1.37 | +14.7 s | -3.8 g |

## Consequences
- Whatever the result, M1-M5 are then re-run with the chosen configuration (the review's F5b, folded in here).
  Done (2026-12-06): `planner="replan"`, horizon 4 is the default.
- Any later setting chosen from M5 needs yet another unused seed set.
- Found while re-running M2: with the realistic driver this planner, as adopted here, re-planned for lost
  alignment 30-40 times per trip, because the alignment check also tested later segments that are timed without
  margins. ADR-0020 limits the check to the next signal (decided on seeds 3001-3010); the cells of this ADR's
  held-out run are pinned to the original check, so its decision reproduces.
