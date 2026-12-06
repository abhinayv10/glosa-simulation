# ADR-0021: Ghost-car replay on real Lankershim trajectories (M7)

- **Status:** method, calibration objective, realism gate and claim rule written before the calibration and
  before any test-half run; results are added below as they come
- **Date:** 2026-12-06
- **Milestone:** M7

## Context
M6 (ADR-0019) ran the advisory on a SUMO corridor built from Lankershim. That corridor was lighter than reality
(0.42 against 0.74 stops over the same stretch) and its signals ran one inferred fixed plan, which the real
signals did not follow. The real test is what advice would have done in the traffic that actually happened.

## Decision
**Ghost-car replay** (`greenwave/ghost.py`). Each real southbound trip that passes all four signals (I4 to I1) is
replayed with a simulated car in place of the real one. The ghost starts where and when the real car entered
view, at its speed, and drives the real car's lateral path. Every 0.1 s it follows the nearest recorded vehicle
ahead in its lane (the ACC variant of the Intelligent Driver Model, Treiber & Kesting 2013, which stays calm
when a faster car cuts in; plain IDM braked at 600 m/s² in the first try), and stops for red unless that needs
more than 4 m/s² (then it goes through, as on yellow). An advised ghost takes the advisory controller's speed
(M5 reference settings: re-plan planner, horizon 4, balanced weights, queue model, compliance 1) whenever it is
below its own free speed; an unadvised ghost drives at its free speed.

**Signal states reconstructed from the data** (`ngsim.reconstruct_timeline`, `signals/reconstructed.py`). The
download has no signal timing. A gap of at least 8 s in southbound through crossings (all lanes) during which a
car stood within 10 m of the stop line is a red: from the last crossing before the gap (the earliest the red can
have started) to the moment the first waiting car starts to move. Reds less than 10 s apart are merged. A gap
with nobody waiting is "unknown" (a red without arrivals, or a green starved by the signal upstream); every
result is computed with unknown gaps as red and as green, as bounds. This is an estimate made by code from
vehicle movements, not recorded or hand-labelled timing, and is labelled "reconstructed" everywhere.
- Check (held-out lane): reconstruct from all other lanes and count a lane's through crossings inside
  reconstructed reds. Few should fall inside, against the red share of time by chance.

**Two advice sources** for the advised ghost:
- `oracle`: the reconstructed timeline itself, i.e. advice as with live signal timing (SPaT); the best case.
- `plan`: the fixed plan inferred from the first 15-minute file only (M4 method, as in M6); advice without live
  timing. The queue model's clearance times also come from the first file only.

**Split.** Trips entering before 08:45:00 (t < 1019.8 s, the first 15-minute file: 340 trips) are
development; trips entering after it (322 trips) are test. Everything tuned is tuned on development trips.

**Calibration (development only).** Grid over free speed v0 {40, 45, 50, 55, 60} km/h, maximum acceleration a
{1.0, 1.5, 2.0} m/s², comfortable deceleration b {1.0, 1.5, 2.0} m/s², time headway T {0.8, 1.2, 1.6} s
(standstill gap 2 m fixed): 135 settings, each run with unknown gaps as red and as green. Minimise, averaged
over the two: per-trip travel-time error of the unadvised ghost against the real driver, relative to the real
median, plus the error in mean stops relative to the real mean (`calibration_score`).

**Realism gate (test half, before any advice result is read).** The unadvised ghost must match the real drivers
of the test trips, under both treatments of unknown gaps: mean absolute travel-time error at most 20% of the
real median, mean stops within 0.15 per trip, mean fuel within 10% (fuel of the real trips computed with the
same powertrain model from their smoothed speeds). If it fails, advice results are still reported but are not
claims about real traffic.

**Claim rule (test half).** Effect = advised ghost minus unadvised ghost on the same trip. Two 95% intervals:
trip bootstrap, and a bootstrap over signal cycles (the 100 s cycle in which the trip entered; trips of one
cycle share queues and leaders). For each advice source, "advice reduces stops" only if both intervals lie
entirely below 0 under both treatments of unknown gaps; "adds travel time", "saves fuel" and their opposites are
read the same way; anything else is "no clear effect" (`claims`). Red passes are reported split into those
within 3 s of a reconstructed red's start (likely yellow, as that start is the earliest possible) and later.

**Baselines reported next to the advice:** the unadvised ghost (the comparison) and the real driver (what
actually happened).

## Known limits
- Real traffic does not react to the ghost: nobody behind it is modelled, nobody fills a gap it leaves, so a
  slower advised ghost is not punished by cars cutting in, and does not delay the cars behind.
- The ghost does not change lanes or overtake.
- Reconstructed reds start at the last crossing (possibly early) and end when the first waiting car moves
  (the true green began up to a reaction time earlier). Unknown gaps are bounded, not resolved.
- Fuel is the planner's powertrain model (ADR-0013) integrated over the trajectory, not SUMO's HBEFA model, so
  values are not comparable with M1-M5.
- 0.1 s positions from video tracking: speeds are smoothed (ADR-0019) for leaders and for real-trip fuel.

## Development observations before the rule (34 development trips, untuned IDM v0 = 50 km/h)
Unadvised ghost 58.7 s and 0.67 stops per trip against 53.5 s and 0.70 for the real drivers (travel-time error
5.7 s per trip). Advised ghosts passed a reconstructed red 0.2-3.5 s after its start at I1 a few times, which is
why red passes are split at 3 s. These numbers come from a scratch run and are not results.

**Bug found in the first calibration run (fixed, calibration re-run).** The cut-in term of the ACC model divides by
v_lead² - 2·s·a_lead; smoothed NGSIM speeds are sometimes slightly below zero (tracking noise), which brought that
denominator near zero and the acceleration to 83, then 720,000 m/s² in one development trip (the ghost then
"moved" at 72 km/s). That trip's fuel (48 kg) made the development mean 249 g instead of 39 g, and its travel time
was wrong too. Fix: leader speed floored at 0, the cut-in term capped at the maximum acceleration (as the model
intends), the result bounded to [-9, a] m/s²; regression test added. The calibration was re-run from scratch;
only the re-run's results are used. No test trip had been run.

## Calibration result (`scripts/m7_calibrate.py` -> `results/m7/calibration/`, development trips only)
- **Reconstruction** (whole half hour): 13-19 reds per signal; unknown gaps cover 8% (I2) to 31% (I1) of the
  time. Held-out lane check, summed over lanes: crossings inside a red reconstructed from the other lanes, after
  the 3 s yellow allowance, I1 13 of 759, I2 14 of 731, I3 9 of 1,152, I4 20 of 1,100 (0.8-1.9%), against a red share
  of time of 16-46%. The reconstruction predicts lanes it did not see.
- **Chosen setting:** free speed 55 km/h, maximum acceleration 2.0 m/s², comfortable deceleration 2.0 m/s², time
  headway 0.8 s (score 0.091; next best 0.105). Acceleration, deceleration and headway are at the edge of the
  pre-registered grid, so a better fit may lie outside it; the grid was not widened after seeing this. The
  launch rate measured in ADR-0019 (1.94 m/s²) agrees with the fitted acceleration.
- **Fit on the 340 development trips** (unknown gaps as red | as green): travel-time error 4.1 | 4.2 s per trip
  (8.1 | 8.2% of the real median, 51.0 s); stops 0.759 | 0.750 against 0.762 real; fuel -2.6 | -3.0%.

## Test results (`scripts/m7_replay.py` -> `results/m7/replay/`, run 2026-12-06; first and only test run)
322 test trips (10 signal cycles); every trip completed under every condition (no dropped runs).

**Realism gate: passed** (unknown gaps as red | as green). Unadvised ghost against the real drivers of the same
trips: travel-time error 10.7 | 11.1% of the real median (48.0 s); stops 0.590 | 0.575 against 0.612 real; fuel
-0.8 | -0.8%. The results below are therefore read as claims about this real traffic.

**Advised minus unadvised ghost** (mean; 95% intervals: trips | signal cycles):

| Advice from | Unknown gaps | Stops | Travel time | Fuel |
|---|---|---|---|---|
| Reconstructed timing (as live SPaT) | red | **+0.078** (+0.037 to +0.121 \| +0.026 to +0.131) | **+5.3 s** (+4.2 to +6.6 \| +3.6 to +7.2) | -0.3 g (-0.9 to +0.3 \| -1.3 to +0.6) |
| Reconstructed timing (as live SPaT) | green | **+0.071** (+0.037 to +0.106 \| +0.027 to +0.121) | **+4.5 s** (+3.4 to +5.7 \| +2.8 to +6.4) | -0.1 g (-0.7 to +0.5 \| -1.0 to +0.8) |
| Inferred fixed plan | red | **+0.208** (+0.155 to +0.264 \| +0.138 to +0.278) | **+12.8 s** (+10.9 to +14.8 \| +10.2 to +14.9) | **+3.5 g** (+2.6 to +4.4 \| +2.1 to +4.7) |
| Inferred fixed plan | green | **+0.177** (+0.134 to +0.224 \| +0.116 to +0.225) | **+12.5 s** (+10.6 to +14.4 \| +9.9 to +14.6) | **+3.4 g** (+2.5 to +4.4 \| +2.1 to +4.7) |

Unadvised base: 0.58-0.59 stops, 55.5-55.7 s, 41.0 g per trip (means). Red passes later than 3 s into a
reconstructed red: unadvised 0.034 per trip; advised 0.000-0.003 (live timing) and 0.022 (plan).

**Pre-registered reading** (`claims.json`): with either advice source, advice **adds stops** and **adds travel
time**; with the inferred plan it also **adds fuel**; with live timing fuel shows no clear effect. Advice does
not reduce stops here, even with exact knowledge of the reconstructed signal states. A negative result.

The development half shows the same direction (live timing: stops +0.11 to +0.14, travel time +6.9 to +9.2 s).

## Why (development half, after the test run; explanation only, nothing was changed)
Classifying every stop of the development ghosts (unknown gaps as red, live-timing advice): the advised ghosts
stop 46 more times in 340 trips, almost all at the stop line (151 vs 111) rather than in a queue (167 vs 161), at
I3 (+24) and I1 (+20). In 294 of the 318 advised stops the plan in force had that signal planned red: the
advice chose the stop. The likely mechanism: the planner counts a green as usable only from its start + 1 s +
the learned queue clearance (14 s at I1) to its end - 2 s, the reconstructed reds start as early as possible,
and the blocks are short (119-193 m). It therefore gives up on greens that a driver at full speed behind the real
platoon still makes, and slows the car into the red it planned for. The planner also predicts arrival times as
if the road ahead were free, while here the car is almost always behind a platoon. This is a likely explanation,
not a proven one.

## Consequences
- The headline M1-M5 effects are simulated and do not transfer to this congested real corridor: in the traffic
  that actually happened, advice made things worse, even with exact signal states.
- Testing a less cautious planner (smaller margins, no clearance wait, car-following-aware arrival times) needs a
  new pre-registered rule and data not used here: the test half has now been used once.
- Recorded signal states (e.g. a dataset with logged signal phases) would replace the reconstruction and remove
  the unknown-gap bounds.
- Published results keep the repository's rule from ADR-0019: no per-vehicle data from NGSIM. `trips.csv` holds
  the ghost runs only; what the real drivers did is published as aggregates (`realism.json`). The real-driver
  rows were removed from the first run's file after the run (the ghost rows are unchanged), and the script no
  longer writes them. Later the NGSIM trip ids were replaced by run numbers (1, 2, ... in order of entry) and
  the entry time was dropped (`public_runs`); the ghost values are unchanged and the effects recomputed from the
  renumbered file match `effects.csv` in means and signal-cycle intervals; the trip-bootstrap intervals move by
  resampling noise only (at most 0.13 s on travel time, because the rows are in a different order) and every
  claim is the same. `effects.csv` is kept as the run wrote it. Earlier versions of the file remain in the Git
  history.
