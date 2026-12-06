# ADR-0019: Lankershim Blvd: what the real trajectories say, and the advisory on a corridor built from them

- **Status:** accepted
- **Date:** 2026-12-05
- **Milestone:** M6 (L3). Refines ADR-0004.

## Context
ADR-0004 chose NGSIM Lankershim Boulevard because the full dataset has trajectories *and* signal timing. The
public download (data.transportation.gov, view 8ect-6jqj, CC BY-SA 3.0) has the trajectories only: 1,607,319
rows at 0.1 s, 16 June 2005, 08:28-09:02, about 500 m with four signals. The timing sheets and cycle-by-cycle
split reports (LADOT ATSAC) are on the US DOT Research Data Exchange, which needs a registered account. So:
- nothing here may use green onset, and inferred timing cannot be scored against the truth;
- the data provider describes the half hour as "primarily congested".

Data handling: `scripts/ngsim_download.py` writes to `data/` (git-ignored; the RDE terms ask users not to
redistribute the data). Only aggregates are committed (`results/ngsim/`). Vehicle ids restart in the second
15-minute file, so a trip is (Vehicle_ID, Total_Frames), split again at gaps over 1 s (2,442 trips).
The published speeds have tracking steps (e.g. 5.6 -> 0.7 m/s within 1 s, then flat) and accelerations are
clipped at +-4.8 m/s^2, so rates use speed and acceleration derived from positions smoothed over 1.1 s.

## Decision
**Stage 1: measure, from trajectories alone, what the models assume** (`greenwave/ngsim.py`,
`scripts/ngsim_validate.py` -> `results/ngsim/validation/`). Stop line = where vehicles of a direction enter the
intersection area (median). Queue = vehicles that stopped on the approach; its head stopped within 10 m of the
line. Intervals: 95% bootstrap of the median over vehicles (seed 0).

**Stage 2: a SUMO corridor from the data** (`scripts/ngsim_corridor.py` -> `scenarios/corridor_lankershim.yaml`,
generated, and `results/ngsim/corridor/`). Test cars drive southbound (SB), the only direction seen through all
four signals, mapped to the simulator's eastbound arterial. From the data: stop-line spacing, 3 through lanes,
flows (SB 1,916 veh/h at I4, NB 1,104 at I2), cycle and plan. Assumed and labelled as such: the plan holding
for the whole run, 56 km/h limit (35 mph; not in the data; observed 95th-percentile speed 57 km/h), 3 s yellow
+ 2 s all-red, cross-street flow 172 veh/h per direction (from I2, the only cross street in view), and 300 m
of added road before the first signal (room for advice) and 200 m after the last. The plan: M4 inference on SB
crossings (cycle 100.0 s); green end from cross-street entries only where there are at least 50 (I2), else from
the last SB green sample, capped so the cross street keeps 5 s of green (I1, I3, I4 then get 84.5-85 s).
Current configuration (re-plan planner, horizon 4, next-signal alignment check; ADR-0018, ADR-0020), seeds 1-5 x 51 departures, perfect and realistic
drivers each paired with the same driver at the limit. Nothing is tuned here, so no held-out seed set.

## Results (stage 1 run 2026-12-05; stage 2 re-run 2026-12-06 with the ADR-0020 default)

**Stage 1: model assumptions against the data**

| Measure | Data (median, 95% CI) | n | Model |
|---|---|---|---|
| Launch from standstill, mean accel 1 -> 8 m/s, queue heads | **1.94 m/s^2** (1.89-2.03) | 320 of 350 uninterrupted | planner and test car 2.0; SUMO background 2.6 |
| Peak acceleration in that launch | 3.08 m/s^2 (2.98-3.16) | 320 | |
| Braking to a stop, mean decel 8 -> 1 m/s, queue heads | **1.52 m/s^2** (1.46-1.59) | 333 of 340 | planner and test car 3.0; SUMO background 4.5 |
| Peak deceleration in that stop | 2.44 m/s^2 (2.34-2.52) | 333 | |
| Saturation headway (5th queued vehicle on) | **1.91 s** (1.85-1.99); mean 2.04 s = 1,761 veh/h/lane | 349 | (not a model input; SUMO emerges from Krauss) |
| Start delay: queued vehicle starts after its leader | 1.0 s (1.0-1.1) | 842 | |
| Free cruise speed (headway > 4 s, \|a\| < 0.3, >= 3 s) | 33 km/h (27-37); p85 41 km/h | 43 episodes | limit 56 km/h assumed |
| Driver speed offset, SD | 6.1 km/h | 42 drivers | realistic driver 2 km/h; SUMO speedDev 0.1 |
| Start-up lost time (green onset to first move) | **not measurable** (needs green onset) | | planner 1.0 s |

- The planner's acceleration matches real launches. Its deceleration (3.0) is twice what drivers used when
  stopping at a red (1.5): the planner's "comfortable" braking is harder than observed. The planner uses it to
  time a slow-down and a stop, so real drivers start slowing earlier than it assumes.
- Free cruising is rare in this congested half hour on 80-200 m blocks (43 episodes); the cruise speeds and the
  6 km/h driver spread are speeds reached between queues, not chosen speeds, and are reported, not used.

**Stage 1: signal timing inferred from the trajectories (M4)**
- A cycle is clearly there: score 0.21 at 100.1 s against a median of 0.07 over 40-150 s; SB alone 100.0 s.
- **The inferred plan does not predict held-out cycles.** Inferred from the first file (to 08:45), applied to
  the second: share of main-road crossings inside the predicted red, against chance (the red share):
  I1 0.03 vs 0.11, I2 0.34 vs 0.55, I3 0.74 vs 0.67 (worse than chance), I4 0.01 vs 0.04. The two halves give
  different cycles (99.5 and 101.0 s), and queue-head releases at I2 come 80-115 s apart rather than every
  100 s. NB and SB fold to different greens at the same signal. Consistent with LADOT's traffic-responsive
  control (ATSAC) adjusting splits cycle by cycle and separate turn phases: out of scope for a fixed or
  coordinated-actuated model (ADR-0002). Without the RDE reports this cannot be confirmed.
- Cross-street evidence is thin (23-25 entries at I3/I4); at I3 the M4 green end from 23 entries made the
  held-out prediction worse than chance. Hence the 50-sample rule in stage 2.

**Stage 2: realism of the simulated corridor** (SB, I4 stop line to I1 stop line, stops from 10 m before I4)

| | Travel time median (p25-p75) | Stops per trip | No stop |
|---|---|---|---|
| Observed, 662 SB through trips | 49.5 s (34.9-73.7) | 0.74 | 38% |
| Simulated drive at limit, 255 trips | 32.0 s (29.5-52.1) | 0.42 (0.36-0.48) | 58% |

The simulated corridor is less congested than the real one: fewer stops, shorter trips. Expected, since the
real signals varied and the plan is generous (85 s greens at three of four signals), but it means stage 2 is
"the advisory on Lankershim's layout and demand under a plausible fixed plan", not "on Lankershim".

**Stage 2: advised minus drive at the limit** (255 paired trips; intervals: trip bootstrap | seed t)

| Driver | Stops | Waiting | Travel time | Fuel | Broken promises |
|---|---|---|---|---|---|
| Perfect | -0.02 (-0.07 to +0.02 \| -0.04 to -0.00) | **-4.2 s** of 7.2 | **+6.2 s (+7.9%)** (+4.9 to +7.5 \| +4.6 to +7.7) | **+1.6 g (+2.9%)** (+0.9 to +2.3 \| +1.0 to +2.1) | 0 |
| Realistic | -0.01 (-0.05 to +0.04 \| -0.03 to +0.01) | **-1.9 s** of 6.8 | **+5.4 s (+6.8%)** (+4.2 to +6.8 \| +4.2 to +6.6) | **+1.1 g (+1.9%)** (+0.3 to +1.9 \| +0.4 to +1.8) | 0 |

(The first run, with the whole-horizon alignment check, gave the same picture: stops -0.03, +6.0 s, +1.6 g.)

**A negative result: here the advisory costs time and fuel and does not reduce stops.** Almost all stops are
at I2 (0.35 per trip; the rest at I4), and advice leaves them unchanged (0.36); with no broken promises, the
planner itself expected those stops. Advice converts waiting into slower driving, and the slower driving costs
more than the waiting it saves. Likely reasons (not tested separately): I2 is the only signal with a long red
(40 s), and over the 660 m from the start to I2 the slowest allowed advice (60% of the limit, 33.6 km/h) arrives
at most about 28 s later than driving at the limit, less than that red; with long greens elsewhere there are few stops to remove (0.45 per trip against 1.5-1.9 on the
synthetic corridors).

## Consequences
- Change nothing in the models from this: the acceleration matches; the deceleration gap (3.0 vs 1.5) is real
  but changing it would need its own evaluation on the synthetic corridors.
- Signal inference on real data is the weak link. A real deployment needs SPaT or controller logs at signals
  like these, or a forecaster that handles traffic-responsive timing; M4's fixed-plan inference is not enough.
- With the RDE timing reports (a registered account; the owner of this project would download them) the
  inferred timing could be scored and stage 2 rebuilt on the real plan per cycle.
- The NGSIM data is CC BY-SA 3.0 (US DOT FHWA, doi:10.21949/1504477); only aggregates derived from it are in
  this repository.
