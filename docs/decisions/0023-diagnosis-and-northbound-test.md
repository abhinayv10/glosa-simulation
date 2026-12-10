# ADR-0023: Why advice failed on Lankershim, and a pre-registered northbound test of the fix (M8)

- **Status:** accepted. Method, planner, comparisons and claim rule written and approved before any northbound
  ghost run; results added below after the one run
- **Date:** 2026-12-10
- **Milestone:** M8

## Context
M7 (ADR-0021, ADR-0022) found that on southbound Lankershim advice **adds** stops (+0.118 per trip on the test
half, recorded timing). ADR-0021 gave a likely, unproven reason: the planner is too cautious (margins, waiting
for queue clearance, steering towards a planned stop) and predicts arrivals as if the road ahead were free,
while the car is almost always in a platoon. Both southbound halves have now been used, so a test of any fix
needs data not used for the advice question. The northbound trips are that data: no ghost has ever been run on
them, with or without advice.

## Diagnosis (southbound development half only; exploration, not a claim)
`scripts/m8_diagnose.py` -> `results/m8/diagnose/`. Same setup as ADR-0022 (recorded timing, saved alignment,
saved car-following setting, advice from the recorded timing). The reference reproduces ADR-0022's development
number (+0.135 stops). Advised minus unadvised ghost, 340 trips, stops per trip (95% interval, trips):

| Planner variant | Stops | Travel time |
|---|---|---|
| M7 reference | +0.135 (+0.088 to +0.182) | +7.3 s |
| no margins (start 0 s, end 0 s instead of 1 s / 2 s) | +0.109 | +6.1 s |
| no queue-clearance wait | +0.124 | +6.1 s |
| both | +0.097 | +4.9 s |
| no advice while the plan has the next signal red | +0.091 | +4.3 s |
| all three | +0.047 (+0.015 to +0.079) | +2.7 s |
| ignore advice while in a platoon (gap < 2 s / 4 s) | +0.100 / +0.076 | +5.6 / +3.7 s |
| all three + platoon 2 s | +0.035 | +2.0 s |
| **all three + platoon 4 s (M8 planner)** | **+0.024 (+0.000 to +0.050)** | **+1.6 s** |

Every cautious element adds harm, and the platoon matters: removing all of them removes about 80% of the
harm. No variant made advice reduce stops. Where the stops happen explains why: of the unadvised ghost's 0.76
stops per trip, only 0.21 (72 of 258) are first in line at a red, the only stops speed advice can avoid; the
rest are in a queue behind other cars. Ten variants were looked at on this half; the 2 s and 4 s thresholds were
chosen before running and not tuned further.

## Decision
**Planner under test (`M8_PLANNER` in `greenwave/ghost.py`):** margins 0 s / 0 s, no queue-clearance wait, no
advice while the plan in force has the next signal planned red, and advice ignored while the time gap to the
car ahead is below 4 s (gap / max(speed, 1 m/s)). In both of the last two cases the ghost drives as it would
without advice. Everything else as the M7 reference (re-plan planner, horizon 4, balanced weights, compliance 1).

**Northbound replay.** As ADR-0022 with the northbound trips that pass I2, I3 and I4 (495 trips: 231 before
08:45:00 = development, 264 after = test; the counts were looked at, nothing else). I1 is left out because its
northbound stop line is at the edge of the camera view (44 crossings). Trajectories are mirrored (y -> -y) so the
southbound code applies unchanged (`mirror_nb`). Signal cycles for clustering: the southbound inferred cycle.

**Recorded timing, northbound.** Through phase: 2 at 088 (as read in ADR-0022), 6 at 089 and 090 (the NEMA
opposite of the southbound 2). Checked on the development half before this ADR: for each signal, fitting every
phase, the declared one fits best or ties (089: phases 2 and 6 have the same green in 99% of cycles). The shift
is fitted on the development half as in ADR-0022, but searched only within +-20 s of the same controller's
southbound shift (same controller clock). Reason, disclosed: unrestricted, 089 tied at -109 s and -17 s (one
cycle apart, few northbound vehicles wait there); the window picks the one consistent with southbound. Seen
on the development half: I2 -29.5 s, I3 -17.0 s, I4 -26.5 s. Test-half alignment is reported, not used.

**Calibration and queue clearance:** re-done on the northbound development half (ADR-0021 grid and objective).

**Realism gate:** ADR-0021's, on the northbound test half, unadvised ghost, read before any advice result.

**Conditions** (every trip): no advice, M7 planner, M8 planner; advice from the recorded timing.

**Questions and claim rule (northbound test half).** Paired by trip. For each comparison and metric (stops,
travel time, fuel): "lower" only if both 95% intervals (trip bootstrap and signal-cycle bootstrap) lie entirely
below 0, "higher" if both lie entirely above, otherwise "no clear effect" (`read_claim`).
- **Q1 (the diagnosis):** M8 minus M7. The fix works as diagnosed if stops are "lower".
- **Q2 (does advice help):** M8 minus no advice. Advice helps only if stops are "lower".
- **Q3 (replication):** M7 minus no advice. Does the M7 result hold northbound?
- Reported without a claim: where unadvised stops happen (first in line or in a queue).

If the gate fails, all three are reported but are not claims about real traffic.

## Known limits
All ADR-0021 and ADR-0022 limits remain (traffic does not react to the ghost, no lane changes, green per cycle
from split reports). Three signals, not four. The M8 planner is chosen from ten variants on the southbound
development half; the northbound test is its first and only test. One corridor, one morning.

## Consequences
- Any answer is reported as it comes. Q1 "lower" with Q2 "no clear effect" would mean: the diagnosis holds on
  fresh data, and on this congested road a careful advisory can at best do no harm.
- The northbound test half is used once. Further changes need new data.

## Results (`scripts/m8_northbound.py` -> `results/m8/northbound/`, run 2026-12-10; first and only run)
Run once after this ADR was approved. Every condition completed for every trip except 3 M7-planner runs (a run
that does not reach the end of the stretch inside the recorded period is dropped, as in ADR-0021), so Q1 and Q3
have 261 trips and Q2 264. 10 signal cycles.

**Alignment** (development fit; test half held out). Shifts I2 -29.5 s, I3 -17.0 s, I4 -26.5 s, green end fixed.
Crossings more than 3 s into a recorded red on the test half: I2 3.3% (chance 66.7%), I3 1.8% (15.4%), I4 10.2%
(37.9%). Standing more than 4 s into a green: 2.2%, 0.0%, 0.0% (chance 26-77%). I4 fits less well than any
southbound signal.

**Calibration** (northbound development half): free speed 60 km/h (the top of the grid), acceleration 2.0 m/s²,
deceleration 2.0 m/s², headway 0.8 s. Queue clearance re-learned on the development half.

**Realism gate: passed on the test half** (264 trips): travel-time error 13.4% of the real median (51.6 s), stops
0.845 against 0.955 real (-0.110, inside 0.15), fuel -8.3% (inside 10%). Noted, not part of the gate: on the
development half the travel-time error is 26.6% of a much shorter real median (26.2 s), so the fit there is
weaker than southbound.

**Test half, paired by trip** (mean; 95% intervals: trips | signal cycles):

| Question | Stops | Travel time | Fuel |
|---|---|---|---|
| Q1: M8 minus M7 planner | **-0.226** (-0.303 to -0.161 \| -0.321 to -0.136), -21% | **-8.2 s** (-10.5 to -6.2 \| -11.0 to -5.8) | **-1.37 g** (-2.41 to -0.36 \| -2.84 to -0.03) |
| Q2: M8 minus no advice | +0.008 (-0.008 to +0.023 \| -0.008 to +0.020) | **+0.7 s** (+0.3 to +1.3 \| +0.3 to +1.2) | +0.15 g (-0.10 to +0.46 \| -0.11 to +0.40) |
| Q3: M7 minus no advice | **+0.234** (+0.169 to +0.310 \| +0.140 to +0.325), +27% | **+8.9 s** (+6.8 to +11.3 \| +6.6 to +11.6) | **+1.53 g** (+0.52 to +2.63 \| +0.22 to +2.92) |

Unadvised base: 0.845 stops, 46.2 s, 37.8 g per trip. Passes more than 3 s into a recorded red: the M7 planner
has fewer than no advice (-0.092 per trip); the M8 planner is the same as no advice (-0.008, interval includes 0),
so against M7 it has more (+0.084). Of the unadvised ghost's stops on the test half, 0.31 per trip are first in
line and 0.53 in a queue (37% first in line; development half 70%).

**Pre-registered reading** (`claims.json`):
- **Q1: the diagnosis holds on fresh data.** The M8 planner has fewer stops, less travel time and less fuel than the
  M7 planner. Most of the gain is first-in-line stops (-0.165 per trip), the stops the planner had chosen.
- **Q2: advice still does not help.** Against no advice: stops and fuel no clear effect, travel time slightly
  higher (+0.7 s, +1.5%).
- **Q3: the M7 result replicates northbound.** The M7 planner adds stops (+27%), travel time and fuel, as
  southbound.

## Consequences (after the run)
- The cause of the M7 failure is identified and confirmed on data that was not used to find it: the planner's
  caution and its ignorance of the platoon ahead. Removing them removes the harm.
- On this congested corridor even the corrected planner only matches an unadvised driver: there are too few
  avoidable stops for speed advice to remove. The simulated gains of M1-M5 need lighter traffic, where most stops
  are first in line.
- Both halves of both directions of this data have now been used for the advice question.
