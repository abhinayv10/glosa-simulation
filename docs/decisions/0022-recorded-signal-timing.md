# ADR-0022: Recorded signal timing for the ghost-car replay (M7, part 2)

- **Status:** method, alignment procedure, calibration and claim rule written before any ghost run with recorded
  timing; results added after the run
- **Date:** 2026-12-06
- **Milestone:** M7

## Context
ADR-0021 ran the ghost-car replay with signal states *reconstructed* from the vehicles, because the trajectory
download has no timing. The full NGSIM Lankershim package does: LADOT ATSAC Real-time Split Monitor (RSM) reports
for 16 June 2005, one line per signal cycle per controller (time stamp to 1 s, cycle length, green time served by
each of the 8 phases). The official copy of that package on data.transportation.gov is reported to be truncated;
the copy used here is the archived `Lankershim-Main-Data.zip` from the old NGSIM community site (Wayback Machine,
captured 2015-03-24, 375,226,084 bytes, SHA-256 `d615aae8...7240c`, matched on download). Licence: NGSIM data
licence, Creative Commons Attribution 2.0, credit FHWA and the NGSIM program. The package is not committed.

## Decision
**Timing model** (`greenwave/signals/recorded.py`). Each RSM line (time stamp T, cycle C, green g of the
southbound through phase) gives one southbound through green ending at a fixed point relative to the stamp:
`[T + shift - g, T + shift]`, or the whole cycle when g = C (no side-street call). Everything between greens is
red for the ghost (it includes the 4-5 s of yellow and all-red that the RSM does not report). Trajectory time is
placed on the local clock from the data's epoch time stamps (t = 0 is 08:28:00.2 PDT).

**Which controller is which signal.** By the signal-location plan in the package, from south to north along
Lankershim: 087 (Lankershim off-ramp), 088 (Universal Hollywood Dr), 089 (Main St), 090 (James Stewart Ave /
Valleyheart Dr). The trajectory's intersections are numbered 1-4 from south to north, so I1-I4 = 087-090. The
southbound through phase is 2 at 087, 089 and 090 and 6 at 088 (where phase 2 serves northbound).

**Shift per signal, fitted on the development half only** (trips before 08:45:00, as in ADR-0021). For each
signal, over shifts -150 to +150 s in 0.5 s steps and both anchors (green end or green start fixed to the stamp),
minimise the share of southbound through crossings later than 3 s into a red, plus the share of frames in which
a through vehicle stands within 10 m of the stop line more than 4 s into a green. A chance placement scores about
1 (the red share plus the green share); a perfect one 0. The score is flat over a few seconds (the yellow and
start-up allowances absorb small shifts); the shift used is the middle of the flat run holding the minimum.

Exploration before this ADR (development half only for every choice): with a common shift, 088 and 090 fit
almost perfectly (I2 and I4) but 087 and 089 did not; with one shift per signal all four fit, with green end
fixed: +3.0, -29.5, -18.0, -30.0 s (first grid point of each minimum; the values used are in `alignment.json`). The script printed the held-out (test-half) alignment check during this
exploration, after these choices were made; nothing was changed after seeing it. Why the shift differs between
controllers is not known (likely where each controller's cycle reference sits).

**Checks reported** (`scripts/m7_recorded.py`):
- Alignment on the test half (held out): crossings later than 3 s into a recorded red, and vehicles standing at
  the line more than 4 s into a recorded green, against chance.
- How good the M7 stand-in was: share of reconstructed red time that is recorded red, and of recorded red time
  that the reconstruction called red, unknown or green.

**Replay.** As ADR-0021, with the ghost obeying the recorded timing. Only the signal source changes, so the
procedure is re-run in full: queue clearance re-learned from the development half against the recorded reds;
the car-following model re-calibrated on the development half with the same grid and objective (one treatment:
the recorded timing has no unknown gaps). Advice sources: `oracle` = the recorded timing itself (advice as with
live SPaT, the best case); `plan` = the fixed plan inferred from the first file (unchanged from ADR-0021).

**Realism gate and claim rule:** as ADR-0021 (test half; travel-time error at most 20% of the real median, stops
within 0.15, fuel within 10%; a claim needs both the trip-bootstrap and the signal-cycle-bootstrap 95% intervals
on one side of zero), with a single treatment instead of two.

## Known limits
- The RSM reports green per cycle only: yellow and all-red are not separated, and the main-road green is assumed
  to be one block per cycle ending at a fixed point. A cycle in which a phase is skipped or served twice is not
  represented.
- The shift per signal is fitted, not read from a document.
- All ADR-0021 limits of the replay itself remain (traffic does not react to the ghost, no lane changes).

## Results (`scripts/m7_recorded.py` -> `results/m7/recorded/`, run 2026-12-06)
The first run stopped with a programming error after the alignment and stand-in checks (a pandas column named `T`
read as the transpose); it was fixed and the whole script re-run. No ghost had been run. Only the re-run is used.

**Alignment** (shift fitted on the development half; check on the test half, held out):

| Signal | Controller, phase | Shift | Crossings > 3 s into a red: test (chance) | Standing > 4 s into a green: test (chance) | Red share |
|---|---|---|---|---|---|
| I1 | 087, 2 | +3.0 s | 4.1% (34.6%) | 0.1% (58.1%) | 39% |
| I2 | 088, 6 | -29.0 s | 3.6% (48.9%) | 0.1% (43.8%) | 55% |
| I3 | 089, 2 | -17.5 s | 0.9% (15.3%) | 0.7% (77.1%) | 18% |
| I4 | 090, 2 | -30.0 s | 1.6% (33.9%) | 0.0% (58.0%) | 38% |

Chance = the same report slid to every other shift on the grid. The reports explain the test half about as well
as the development half they were aligned on.

**How good the M7 stand-in was** (whole half hour). Of the time the reconstruction called red, 90-98% was recorded
red, so where it saw a red there was one. It missed red time: of the recorded red, it called 72-84% red, 7-19%
unknown and 6-18% green. Recorded red covers 20-53% of the time per signal against 16-44% reconstructed red.

**Calibration** (development half, recorded signals): the same setting as ADR-0021 is chosen (free speed 55 km/h,
acceleration 2.0 m/s², deceleration 2.0 m/s², headway 0.8 s; score 0.077, next best 0.090). Development fit:
travel-time error 7.3% of the real median, stops 0.759 against 0.762, fuel -2.1%. Queue clearance re-learned:
I1 14.3, I2 10.4, I3 3.5, I4 6.6 s.

**Realism gate: passed** (test half, 322 trips). Travel-time error 11.9% of the real median (48.0 s); stops 0.649
against 0.612 real; fuel +1.9%. Every trip completed under every condition.

**Advised minus unadvised ghost** (test half; mean, 95% intervals over trips | signal cycles):

| Advice from | Stops | Travel time | Fuel |
|---|---|---|---|
| Recorded timing (as live SPaT) | **+0.118** (+0.075 to +0.161 \| +0.076 to +0.159), +18% | **+8.1 s** (+6.6 to +9.7 \| +6.7 to +9.7) | **+1.1 g** (+0.3 to +1.9 \| +0.2 to +2.1) |
| Inferred fixed plan | **+0.158** (+0.112 to +0.205 \| +0.098 to +0.225), +24% | **+12.5 s** (+10.5 to +14.3 \| +9.3 to +15.7) | **+3.59 g** (+2.5 to +4.6 \| +2.0 to +5.2) |

Unadvised base: 0.649 stops, 58.0 s, 42.1 g per trip. Passes later than 3 s into a recorded red: unadvised 0.081
per trip, advised 0.022 (recorded timing) and 0.034 (plan). Here the red starts at the end of green, so the first
1-2 s after the 3 s allowance are most likely still yellow or all-red.

**Pre-registered reading** (`claims.json`): with either advice source, advice **adds stops**, **adds travel time**
and **adds fuel**. With the signal timing that was actually recorded, the advisory makes the trip worse: the
negative result of ADR-0021 holds, and is somewhat larger, without the reconstruction. The development half shows
the same (recorded timing: stops +0.135, travel time +7.3 s).

## Consequences
- The M7 conclusion no longer rests on reconstructed timing: with recorded timing, advice adds 0.118 stops
  and 8.1 s per trip on this corridor.
- The reconstruction was a fair but conservative stand-in: its reds were real, but it missed 16-28% of red time.
- What remains untested is a different planner (smaller margins, no clearance wait, arrival times that allow for
  the platoon ahead). Both halves of this data have now been used for this question; testing one needs a new
  pre-registered rule and data not used here.
