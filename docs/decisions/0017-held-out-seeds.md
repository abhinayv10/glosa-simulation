# ADR-0017: Held-out evaluation seeds; the planning-horizon decision is made only on them

- **Status:** accepted
- **Date:** 2026-12-05
- **Milestone:** M5 (review fix F5)

## Context
M5 (ADR-0016) found that a planning horizon of 3 signals gives fewer stops than the default 4. That finding
came from evaluation seeds 1–5, the same seeds every M5 number is reported on. Choosing a setting on the seeds
used to report it is tuning on the test set: some of the advantage may be luck of those 5 traffic
realisations, and the reported effect of the chosen setting would be biased upwards.

Seeds already used anywhere in the project: 1–5 (evaluation), 7 and 11 (energy fit and check, M3), 101
(history the system learns from).

## Decision
- **Development seeds** 1–5: everything explored so far, including the horizon finding.
- **Held-out seeds** 1001–1010 (`HELDOUT_SEEDS` in `greenwave/evaluation.py`), never run before this ADR.
  They are used once, for decisions written down before they are run. No other code may use them, which a
  test checks.
- **One pre-registered comparison:** horizon 3 against horizon 4, everything else at the reference
  configuration, on both corridors, 10 seeds × 51 departures, paired by seed and departure. Only this
  comparison, because it is the hypothesis M5 raised; trying every horizon on the held-out seeds would be a
  new search.
- **Rule** (`HORIZON_RULE`, written before the held-out runs). Adopt horizon 3 only if, on *both* corridors:
  1. stops per trip are lower at 3, with both 95% intervals (trip bootstrap and seed t-interval, ADR-0016
     addendum) below zero;
  2. the travel-time increase is below 1% of the horizon-4 travel time at the upper end of both intervals;
  3. the fuel increase is below 1% of the horizon-4 fuel at the upper end of both intervals;
  4. broken promises per trip at 3 are at most 0.01 above those at 4.
  Otherwise the default stays 4.
- The held-out run also reports the deployed configuration against driving at the limit, to check that the
  headline M5 effects hold on new traffic.
- **p (added after the horizon run, before any p run on these seeds):** p = 0.5 against 0.85 on the actuated
  corridor, same seeds and rule shape, *reported only*. The default stays 0.85 whatever the result, because
  ADR-0016 ties p to the calibration of real forecasts, which simulation cannot show.

## Results (scripts/m5_heldout.py → results/m5/heldout/, run 2026-12-05)
10 held-out seeds × 51 departures = 510 paired trips per comparison. Intervals: trip bootstrap | seed t.

**Headline effects replicate.** Deployed configuration vs driving at the limit, development seeds → held-out:

| | Stops | Travel time | Fuel |
|---|---|---|---|
| Fixed | −1.34 → **−1.35** (−1.44 to −1.27 \| −1.43 to −1.27) | +14.7 → **+14.9 s** | −6.4 → **−6.4 g** |
| Actuated | −1.24 → **−1.23** (−1.34 to −1.12 \| −1.31 to −1.15) | +14.4 → **+14.0 s** | −3.9 → **−4.5 g** |

**Horizon 3 vs 4 (the pre-registered comparison):**

| Corridor | Stops | Travel time | Fuel | Broken promises |
|---|---|---|---|---|
| Fixed (dev: −0.27) | **−0.26** (−0.30 to −0.22 \| −0.30 to −0.22) | +0.04 s (−0.44 to +0.50 \| −0.82 to +0.90) | **+0.38 g** (+0.23 to +0.53 \| +0.17 to +0.58) | 0 → 0 |
| Actuated (dev: −0.08) | **−0.10** (−0.14 to −0.07 \| −0.13 to −0.08) | **+0.51 s** (+0.15 to +0.87 \| +0.09 to +0.92) | −0.19 g (−0.41 to +0.05 \| −0.41 to +0.04) | 0 → 0 |

Rule limits: travel time +3.5 s (fixed) / +3.2 s (actuated), fuel +2.2 g / +2.0 g (1% of the horizon-4
values). All four checks pass on both corridors: **the rule adopts horizon 3.** The gain did not shrink on new
seeds (fixed −0.27 → −0.26, actuated −0.08 → −0.10), so it was not luck of seeds 1–5. It has small, real
costs: +0.38 g fuel on the fixed corridor and +0.5 s on the actuated one, both far inside the limits.

**p = 0.5 vs 0.85 (actuated, report only):** stops −0.09 (−0.12 to −0.07 | −0.11 to −0.07; dev −0.07), travel
time −0.2 s and fuel −0.2 g (intervals include zero on at least one of the two), no broken promises in 510
trips. The development finding holds; the default stays 0.85 as decided above.

## Consequences
- The rule passed, but the default in code is still 4: changing it means re-running M1–M5, which all report
  at horizon 4. That is a separate step (the review's F5b), to do before or together with the re-plan-aware
  planner (F8), which may change the best horizon again and would need new held-out seeds.
- Any later setting chosen from M5 needs a new set of held-out seeds; 1001–1010 are spent once used.
