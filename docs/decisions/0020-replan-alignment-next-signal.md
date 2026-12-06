# ADR-0020: Re-plan planner: check alignment at the next signal only

- **Status:** accepted (rule passed on held-out seeds 3001-3010; the sections up to and including the rule were
  written before any run of the candidate, the development results before the held-out run)
- **Date:** 2026-12-05
- **Milestone:** M5 (follow-up to ADR-0018, found while applying it)

## Context
Re-running M1-M5 with the re-plan planner (ADR-0018) showed one large change outside the ADR-0018 check, which
used the perfect driver only: with the realistic driver (follows 80% of the advised slow-down, a personal speed
offset, 2 s reaction; ADR-0011) the advice is re-planned for "lost alignment" 31-37 times per trip instead of
about once, and the advised speed changes 21-27 times per trip instead of about 5 (M2, development seed 1). Stops
still fall and no promise is broken, but advice that changes every 13 s is what ADR-0007 set out to avoid.

Cause: the lost-alignment check (ADR-0007) evaluates the planned profile from the car's actual state and fires if
any signal planned green is now predicted red. The re-plan planner times later segments to the edge of a green
window, without the margins the advised first-segment band has (ADR-0006), so a driver slightly off the plan
moves a later signal into red. Of 1,900 such re-plans for the realistic driver on the fixed corridor, 1,821 were
for a signal beyond the next one. Yet the planner's own premise (ADR-0018) is that only the next segment is
driven and everything after it is planned again at the next signal.

## Decision (candidate; adoption depends on the rule below)
`BandConfig.alignment = "next"`: with the re-plan planner, the lost-alignment check evaluates the next signal only
(where the advised speed applies, with its margins). Later signals are re-planned when the next one is passed,
as before. The constant planner is unchanged. Current setting: `"horizon"` (every signal in the plan).

## Pre-registered held-out check (written before the run)
- **Seeds** 3001-3010 (`ALIGN_HELDOUT_SEEDS`), never run before (1001-1010 spent by ADR-0017, 2001-2010 by
  ADR-0018). No other script may use them (tested).
- **Comparison:** candidate (next) against current (horizon) check, both with the re-plan planner at horizon 4,
  on both corridors, with the perfect and the realistic driver, 10 seeds x 51 departures, paired by seed and
  departure (`scripts/m5_alignment_heldout.py`).
- **Rule** (`ALIGN_RULE`, `alignment_decision`). Adopt "next" only if, on *both* corridors and for *both* drivers:
  1. stops are not higher: upper end of both 95% intervals (trip bootstrap, seed t-interval) <= +0.02 per trip;
  2. travel time and fuel rise by less than 1% of the current check's value at the upper end of both intervals;
  3. broken promises rise by at most 0.01 per trip;
  and for the realistic driver on *both* corridors, advice changes per trip fall with both intervals below zero.
  Otherwise the whole-horizon check stays.
- Development seeds 1-5 (`scripts/m5_alignment.py`) are run first to see whether the idea works at all; they do
  not change the rule.

## Development results (seeds 1-5, `scripts/m5_alignment.py` -> `results/m5/alignment/`; recorded before the held-out run)
Next minus whole-horizon check, 255 paired trips per row (trip bootstrap | seed t):

| Corridor, driver | Advice changes / trip | Stops | Travel time | Fuel |
|---|---|---|---|---|
| Fixed, perfect | 5.6 -> 5.4 | +0.004 (0.000 to +0.012 \| -0.007 to +0.015) | -0.1 s | -0.2 g |
| Actuated, perfect | 5.2 -> 4.7 | 0.000 | 0.0 s | -0.1 g |
| Fixed, realistic | **27.1 -> 5.8** | -0.03 (-0.07 to +0.01 \| -0.08 to +0.01) | +0.6 s (-0.4 to +1.8 \| -1.3 to +2.4) | **-3.2 g** |
| Actuated, realistic | **22.4 -> 5.9** | -0.02 (-0.06 to 0.00 \| -0.06 to +0.01) | 0.0 s | **-2.6 g** |

The rule would pass on development seeds; the held-out run decides.

## Held-out results (`scripts/m5_alignment_heldout.py` -> `results/m5/alignment_heldout/`, run 2026-12-06)
10 seeds x 51 departures = 510 paired trips per row. Next minus whole-horizon check (trip bootstrap | seed t):

| Corridor, driver | Advice changes / trip | Stops | Travel time | Fuel | Broken promises |
|---|---|---|---|---|---|
| Fixed, perfect | 5.6 -> 5.4 | 0.000 | **+0.6 s** (+0.3 to +1.0 \| +0.2 to +1.1) | -0.05 g | 0 -> 0 |
| Actuated, perfect | 5.2 -> 4.7 | +0.002 (-0.004 to +0.010 \| -0.006 to +0.010) | 0.0 s | -0.07 g | 0 -> 0 |
| Fixed, realistic | **26.3 -> 5.7** | **-0.057** (-0.084 to -0.029 \| -0.084 to -0.030) | +0.4 s (-0.4 to +1.2 \| -0.3 to +1.1) | **-3.2 g** (-3.7 to -2.7 \| -3.8 to -2.6) | 0 -> 0 |
| Actuated, realistic | **22.6 -> 5.8** | -0.010 (-0.033 to +0.012 \| -0.033 to +0.013) | -0.1 s | **-3.2 g** (-3.7 to -2.9 \| -3.6 to -2.9) | 0.002 -> 0.002 |

Rule limits: stops +0.02; travel time +3.5 s (fixed) / +3.2-3.3 s (actuated); fuel about +2 g. Every check passes
for both drivers on both corridors, and advice changes for the realistic driver fall with both intervals below
zero: **the rule adopts the next-signal check.** Re-plans for the realistic driver fall from 46-48 to about 10
per trip (8 signals plus the first plan). The one real cost is +0.6 s per trip for the perfect driver on the
fixed corridor (0.2%).

## Consequences
- `BandConfig.alignment = "next"` and `Cell.alignment = "next"` are the defaults; M5 cells with it are keyed
  `_rp_an`, so no whole-horizon run is reused. ADR-0017 and ADR-0018 held-out cells are pinned to their original
  settings and reproduce from cache.
- M1-M5 and the Lankershim corridor (ADR-0019) are re-run with it.
- A fourth decision from M5 would again need unused seeds.
