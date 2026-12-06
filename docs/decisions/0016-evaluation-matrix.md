# ADR-0016: Evaluation matrix

- **Status:** accepted
- **Date:** 2026-11-10
- **Milestone:** M5

## Context
M1–M4 each answered one question on one seed. Several dials were left open "for M5": the planning horizon
(ADR-0005), the reliability threshold p (ADR-0009) and driver compliance (ADR-0011). Traffic demand was never
varied. One seed of 51 departures also gives no idea of how much a difference is noise.

## Options considered
1. **Full factorial** (every combination of every dial). With 5 dials of 2–6 levels that is several hundred
   configurations per corridor per seed. Interactions are visible, but most cells answer no question.
2. **One factor at a time around the deployed configuration**, over several seeds. Each sweep answers "what
   if only this were different", which is how each dial would be tuned or argued about. Interactions are not
   measured.
3. **Random / Latin-hypercube sampling** with a fitted response model. Efficient, but harder to read and to
   explain.

## Decision
Option 2.

- **Reference** (the deployed configuration) is the M2 "advised + queue" condition: timing plan (fixed) or
  controller logs | cross demand (actuated), queue model, horizon 4, p 0.85, perfect compliance, nominal
  demand.
- **Sweeps:** horizon {1, 2, 3, 6, 8}; p {0.5, 0.7, 0.95, 0.99} (actuated only: fixed-time windows are exact,
  so p changes nothing); compliance {0, 0.25, 0.5, 0.75}; the realistic driver of M2; demand ×{0.6, 0.8,
  1.2, 1.4}, where all background flows are scaled. Each demand level gets its own learned history (queue
  model, forecaster) and its own drive-at-limit baseline.
- **Seeds:** evaluation seeds 1–5 × 51 departures (ADR-0014) = 255 trips per configuration. History is
  always seed 101.
- **Pairing:** every advised trip is compared with the drive-at-limit trip of the same corridor, demand,
  seed and departure: same background traffic, same signal phase. 95% intervals come from a bootstrap over
  these pairs. Swept configurations are also paired against the reference the same way
  (`results/m5/vs_reference.csv`).
- 220 SUMO runs (11,220 trips) in parallel worker processes, cached per run (~13 min on 12 workers). The live-state dial (2026-12-05) added 5 runs and the realistic drive-at-limit baselines 10 more:
  235 runs, 11,985 trips.
  The reference on seed 1 reproduces M2 exactly (0.57 / 0.27 stops).

## Results (scripts/m5_matrix.py; means over 5 seeds × 51 departures)
**Reference vs driving at the limit** (change, 95% CI):

| Corridor | Stops | Travel time | Fuel | Broken promises |
|---|---|---|---|---|
| Fixed | 1.89 → 0.55 (−1.34, −1.46 to −1.21) | +14.7 s (+4.4%) | −6.4 g (−2.9%) | 0 |
| Actuated | 1.50 → 0.26 (−1.24, −1.40 to −1.08) | +14.4 s (+4.7%) | −3.9 g (−1.9%) | 0 |

**Horizon: longer is worse past 3.** Stops per trip:

| Horizon | 1 | 2 | 3 | **4 (ref)** | 6 | 8 |
|---|---|---|---|---|---|---|
| Fixed | 1.03 | 0.28 | 0.28 | **0.55** | 0.81 | 0.89 |
| Actuated | 0.24 | 0.20 | 0.18 | **0.26** | 0.43 | 0.56 |

Horizon 3 vs 4, paired: −0.27 stops (−0.33 to −0.21) fixed, −0.08 (−0.13 to −0.03) actuated; travel time
and fuel within ±1 s / ±0.3 g. Every extra stop is planned (no broken promises), and they are at J5, the
signal deliberately out of progression: 0 J5 stops at horizon 3, 13 at 4, 28 at 8 (seed 1). **Cause:** the
planner gives each candidate one constant speed through every signal in its horizon (ADR-0005). With a long horizon, the speeds that
pass J5 on green meet reds further on at that same speed, so a stop at J5 that re-synchronises with J6–J8
looks cheaper. In reality the controller re-plans after each signal (ADR-0007) and would pick a new speed
for J6–J8; the open-loop evaluation does not know that. Horizon 1 is greedy and fails the other way
(fixed: 1.03 stops).

**p (actuated):** 0.5 gives 0.07 fewer stops than 0.85 (−0.11 to −0.04), the same travel time and fuel,
and no broken promises in 255 trips. On this corridor 0.85 is conservative; the cost of that safety is small.

**Live signal state (actuated, added 2026-12-05):** stops unchanged on all 255 paired trips; +1.23 s travel
time (+0.66 to +1.76) and +1.75 g fuel (+1.39 to +2.11) against the reference. Lost-alignment re-plans
0.09 → 0.68 per trip. See ADR-0009 addendum.

**Compliance** (share of the advised slow-down the driver applies). Stops per trip:

| Compliance | 0 | 0.25 | 0.5 | 0.75 | 1 |
|---|---|---|---|---|---|
| Fixed | 1.87 | 1.54 | 1.37 | 1.16 | 0.55 |
| Actuated | 1.49 | 1.46 | 0.98 | 0.62 | 0.26 |

Benefit is not proportional: half compliance gives about 40% of the stop reduction (38% fixed, 42%
actuated), and on the actuated corridor a quarter gives almost nothing (−0.04, CI spans 0). A partial
slow-down puts the car at a speed whose arrival times nobody planned. At compliance 0 the advised car matches the
baseline (−0.01 stops, CI spans 0), a check that pairing is sound.

**Realistic driver** (compliance 0.8, ±2 km/h bias, 2 s reaction, imperfect speed keeping), compared with the
same realistic drivers at the limit (fair baseline, added 2026-12-05; ADR-0011 addendum):

| | Stops | Travel time | Fuel |
|---|---|---|---|
| Fixed | 1.56 → 0.96 (−38%, −0.68 to −0.51) | +15.4 s (+4.5%) | −9.3 g (−4.3%, −11.0 to −7.4) |
| Actuated | 1.34 → 0.44 (−67%, −1.05 to −0.75) | +12.0 s (+3.8%) | −6.4 g (−3.1%, −8.1 to −4.5) |

The first version paired it with the *perfect* driver at the limit and reported stops −50% / −71% and fuel
−6.2% / −6.0%, "the largest fuel saving of any configuration". That overstated the advice: the realistic driver
is slower and uses less fuel without any advice (fixed 217.2 vs 221.3 g, 1.56 vs 1.89 stops), and the comparison
credited that to the advice. Fairly compared, its fuel saving is still above the perfect driver's (−4.3% vs
−2.9% fixed, −3.1% vs −1.9% actuated) and the largest at nominal demand; on the fixed corridor demand ×0.6 saves
more (−5.1%). One broken promise in 255 actuated trips (0.004 per trip).

**Demand:** the benefit shrinks with traffic. Stop reduction fixed −88% at ×0.6 → −46% at ×1.4; actuated
−93% → −74%. Fuel saving fixed −5.1% → −0.8% (CI includes 0 at ×1.4). Queues fill more of each green and the
platoon ahead decides the speed more than the advice does. Broken promises stay at 0–0.008 per trip.

## Consequences
- The benefit is robust in sign: every configuration with compliance ≥ 0.5 reduces stops with an interval
  well clear of zero, and none breaks more than 1 promise in 50 trips.
- **The default horizon of 4 is not the best.** Horizon 3 is better on both corridors at no cost. The
  default is *not* changed here, because M1–M4 results are reported at 4. (2026-12-05: confirmed on held-out
  seeds under a rule fixed in advance, ADR-0017; small real costs there, +0.4 g fuel fixed, +0.5 s actuated.) Two ways forward: set the default
  to 3 and re-run M1–M4 (cheap, empirical), or make the planner aware of re-planning (each segment between
  signals gets its own speed, chosen again at each signal: dynamic programming over signals). The second
  removes the reason long horizons hurt, rather than avoiding it, and would also help where signals are
  closer together than here.
- Compliance matters more than any design dial: a display that drivers follow only half-way delivers about
  40% of the benefit. Advice presentation (M6 and beyond) should aim at full adoption of a
  simple speed, not at precision.
- p = 0.85 can stay until real data (M6): the simulated forecasts are well calibrated, real ones may not be.
- Interactions (e.g. horizon × demand) are not measured; a targeted 2-factor grid is the next step if a dial
  is changed.
- The dashboard (one page per milestone question) reads these results; it never runs SUMO.

## Addendum 2026-12-05: test-car independence and seed-level intervals (review fix F4)
**Do the test cars of one run interfere?** They meet: consecutive test cars (59 s apart) come within 100 m in
34% of pairs on the fixed corridor (both arms) and 18% / 25% (baseline / advised) on the actuated one, and a
later car ends up ahead in up to 17% of pairs. `scripts/m5_independence.py` re-runs the reference and its
baseline with the cars split into two interleaved runs (118 s apart; then no pair comes within 100 m) and
compares the same trips (`results/m5/independence/`, 5 seeds, 255 pairs per corridor). Split minus full, for
the advised-minus-limit effect, mean and the wider of the two 95% intervals:

| Corridor | Stops (effect −1.34 / −1.24) | Travel time (effect +14.7 / +14.4 s) | Fuel (effect −6.4 / −3.9 g) |
|---|---|---|---|
| Fixed | −0.01 (−0.06 to +0.03) | +0.7 s (−1.1 to +2.5) | −0.04 g (−0.8 to +0.8) |
| Actuated | −0.01 (−0.09 to +0.07) | −0.2 s (−1.0 to +0.4) | −0.26 g (−1.1 to +0.6) |

Every interval includes zero, and the per-arm differences (each trip on its own) are as small. The stop
effect is safe to within 7%. Travel time and fuel are less tightly bounded: the actuated fuel saving could be
up to 28% larger or 14% smaller with fully independent test cars. Packing 51 cars per run stays.

**Are trip-level intervals too narrow?** Trips of one seed share traffic, so the seed is the independent unit.
`paired_effects` and `vs_reference` now also give a 95% t-interval over the per-seed mean effects
(`delta_seed_lo/hi`, 4 degrees of freedom). It is usually *narrower* than the trip bootstrap (median width
ratio 0.57 for effects vs limit, 0.97 for comparisons with the reference), because most of a trip's effect
comes from its departure phase (74–87% of the variance of the fuel effect), and every seed uses the same 51
phases, so seed means vary little. The two intervals answer different questions: the bootstrap treats the
phases as a random sample, the seed interval asks how much new traffic would move the mean for these phases,
from only 5 values. **Rule from here on: a difference is reported as real only if both intervals exclude zero.**

Under that rule five secondary comparisons with the reference are no longer distinguishable from zero: fixed
horizon 2 (+0.9 s) and 8 (−1.1 s) travel time, horizon 3 fuel (+0.3 g), compliance 0.75 travel time (−1.6 s),
actuated horizon 2 travel time (+1.1 s). None was a stated finding. All headline effects, the horizon-3 stop
reduction (fixed −0.27, both intervals −0.33 to −0.21 at widest; actuated −0.08, −0.14 to −0.02) and the p = 0.5
stop reduction (−0.07, −0.11 to −0.03) pass both. Five effects vs the limit pass only the seed interval
(e.g. actuated demand ×1.4 fuel −1.4 g: trips −3.1 to +0.2, seeds −2.8 to −0.1); they stay "not shown".


## Addendum 2026-12-06: reference configuration changed (ADR-0018, ADR-0020)
The reference configuration is now the re-plan planner at horizon 4 with the next-signal alignment check,
adopted on held-out seeds 2001-2010 and 3001-3010. The results above were for the constant-speed planner;
`scripts/m5_matrix.py` has been re-run, and the current numbers are in `results/m5/` and the README (fixed-time
stops 1.89 -> 0.28, actuated 1.50 -> 0.13). The old planner stays in the matrix as the `constant` dial
(horizons 1-8), so the earlier horizon results can still be reproduced.
