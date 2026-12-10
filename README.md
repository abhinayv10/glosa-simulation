# GLOSA Simulation: does speed advice at traffic lights work?

GLOSA (Green Light Optimal Speed Advisory) tells a driver which speed to hold so the next lights are green on
arrival. This project builds the advice (robust speed *bands*, a planner that re-plans, signal forecasts, a queue
model, signal-aware route choice), tunes and tests it in SUMO simulation, then tests it on real traffic: 662
recorded trips on Lankershim Blvd, Los Angeles (NGSIM), with the signal timing the city recorded that morning.
**In simulation the advice removes most stops. In the real traffic it adds stops.** A corrected planner,
tested once on real trips held back for it, removes that harm but does not beat driving without advice.
*(Formerly GreenWave.)*

![The advice's effect on stops in every setting it was tested: about -85% to -91% in synthetic simulation, about -5% (interval includes zero) on a simulated copy of Lankershim, +12% to +18% in the real Lankershim traffic](docs/images/summary-effects.png)

*Advised minus unadvised stops per trip, as % of the unadvised mean, with best-case advice (exact or live signal
timing) in every row. Drawn from `results/` by `scripts/readme_figures.py`. The actuated row's trip interval
reaches -101% because it is the interval of the difference divided by the unadvised mean, not a bound on the
ratio.*

## Key findings

- **In simulation the advice works.** On synthetic 8-signal corridors (M5, 5 seeds x 51 departures per point),
  stops fall 85% with fixed-time signals (1.89 to 0.28 per trip) and 91% with actuated ones, at a cost of about
  16 s travel time (+4.8%, +5.0%) and with 3.4% and 2.0% less fuel. Both 95% intervals (over trips, over seeds)
  exclude zero.
- **On a SUMO copy of the real road it does not** (M6): stops -5.2%, with the trip interval running from -14.7%
  to +3.5%; travel time +7.9% and fuel +2.9%.
- **In the traffic that really happened it makes things worse** (M7, ghost-car replay, 322 test trips): with the
  signal timing LADOT recorded, used as if it were live signal data, the advised car makes **+0.118 stops per
  trip (+18%)**, takes **+8.1 s** and burns **+1.1 g** more than the same car unadvised. With signal timing
  reconstructed from the vehicles instead, +12.4% to +13.2% stops. Advice from a fixed plan inferred from the data is
  worse again (+0.158 stops with the recorded timing). The reading rule and a realism gate were written before
  the test run.
- **Why, and the fix, tested on fresh data (M8, ADR-0023):** the planner was too cautious (safety margins, waiting
  for queues to clear, steering towards stops it had planned) and ignored the line of cars ahead. Diagnosed on
  southbound development trips, then pre-registered and tested once on 264 **northbound** trips that had never
  been replayed: the corrected planner makes **0.226 fewer stops per trip (-21%)**, 8.2 s less and 1.4 g less
  fuel than the original (all intervals exclude zero). The original planner's failure replicates northbound
  (+27% stops). But against no advice the corrected planner shows **no clear effect on stops** (+0.008) and
  +0.7 s: it stops doing harm, and does not help.
- **When GLOSA can help:** speed advice can only avoid a stop where the car is first in line at a red. Of the
  unadvised car's stops, 28% are like that on the southbound development trips and 37% on the northbound test
  trips; the rest are in queues behind other cars, where speed advice cannot help. This is a likely reason the
  simulated gains do not carry over to this road at rush hour, not a tested one.
- **Real drivers differ from the model in one big way:** they launch as assumed (1.94 against 2.0 m/s²) but brake
  half as hard (1.52 against 3.0 m/s²).
- **Every number here is re-runnable.** Each comes from a script in `scripts/` that writes `results/` with a
  manifest (date, commit, seeds, configuration); decisions were taken on development data and confirmed on
  held-out seeds or the held-out half (ADR-0017 to ADR-0022).

![3D trip replay: an advised car at 34 km/h with no stops so far, the car driving at the limit ahead after two stops](docs/images/replay-view.png)

*The dashboard's 3D trip replay (simulated, fixed-time corridor): the advised car (blue) at 34 km/h with no stops
so far; the car driving at the limit is ahead after two stops.*

## The dashboard walkthrough

`.\.venv\Scripts\streamlit.exe run dashboard\app.py` opens a Streamlit app with one page per question. It reads
`results/` only (run the matching script first). Screenshots below are made by `scripts/dashboard_screenshots.py`
from the committed results. Across pages: blue is the advised car, orange the car driving at the limit; a dot
with a thick bar and a thin line is an effect with its 95% intervals over trips and over seeds or signal cycles;
every chart has a table view.

### Overview: the whole story on one page

![Overview page: headline tiles and the effect on stops in every setting](docs/images/overview-1-the-advice-s-effect-on-stops-everywhere-.png)

The landing page: three headline tiles (simulation, simulated Lankershim, real Lankershim), the chart at the top
of this README, the same for travel time and fuel, and links to the detailed pages.

### Evaluation matrix: does the advice work, and which settings matter?

![Evaluation matrix: four headline tiles for the deployed configuration against driving at the limit](docs/images/matrix-1-deployed-configuration-vs-driving-at-the.png)

The deployed configuration against driving at the limit on the same traffic: 0.28 stops per trip (-85%), 16.1 s
more travel time, 7.5 g less fuel, each with intervals over trips and over seeds. Pick a corridor and one dial to
sweep.

![Planning horizon sweep: stops, travel time, fuel and time stopped against the number of signals per plan](docs/images/matrix-2-planning-horizon.png)

Each dial is swept one at a time around the deployed setting. Here, how many signals ahead each plan looks: one
signal is greedy (1.0 stops per trip), and from two up the re-plan planner gives the same 0.28 (ADR-0018). When
a dial never breaks a promise, the page says so and shows time stopped instead of an all-zero chart.

### Trip replay: what does one advised trip look like?

![Trip replay page with the 3D view, departure slider and a table comparing the two cars](docs/images/replay.png)

Two test cars leave at the same moment: one follows the advice, one drives at the limit. Play, scrub, or switch
camera; the table below compares the whole trip (here: 0 stops against 4, 29 s slower, 21 g less fuel). A 2D
view is one click away. Background traffic was not recorded, so it is not drawn.

### Single trip: why did the advice choose this speed?

![Single trip page: time-space diagram with signal phases, the trip's numbers, the explanation and the cost curve](docs/images/trip.png)

The time-space diagram shows every signal's red and green over time and both cars' paths through them. Beside
it, the advice in words and the cost of every candidate speed, so the choice can be checked by eye. At the bottom,
how stops per trip are spread over all 51 departures.

### Robustness: does it survive queues, actuated signals and real drivers?

![Robustness page: each advised condition paired with driving at the limit for the same kind of driver](docs/images/robustness.png)

Each advised condition next to its own baseline: knowing the timing plan alone (1.04 stops against 1.86) is not
enough; adding the queue model gets to 0.27; a realistic driver who follows the advice imperfectly gets 0.45,
against 1.51 for the same driver without advice.

### Route choice & energy: when is the longer, faster road worth it?

![Route choice page: travel time against fuel for each route and driving mode, and each route policy's cost above the cheapest](docs/images/routes.png)

Each point is a route and driving mode; points on the dotted line are not beaten on both time and fuel, and modes
that land on the same spot share a label. Below, how much each route policy costs above the cheapest for the
chosen profile, including one that predicts both routes from the signal forecasts and an oracle that knows the
outcome.

### Timing from probes: can signal timing be learned from ordinary cars?

![Timing from probes page: green start and end errors against the share of cars reporting, and stops with inferred timing](docs/images/probes.png)

How far the inferred green start and end are from the true plan as more cars report and more time is observed,
and the stops per trip when the advice runs on that inferred timing instead of the true plan.

### Lankershim (real data): do the assumptions hold on a real road?

![Lankershim page: measured launch, braking and cruise speed next to the model values](docs/images/lankershim-1-what-drivers-really-did-next-to-what-the.png)

Real NGSIM trajectories next to what the models assume: launches match (1.94 against 2.0 m/s²), braking is half
as hard as the planner assumes. Further down, the timing inferred from the data fails a split-half check (at I3
more crossings fall in the predicted red than chance would put there), and the advisory on a SUMO corridor built
from the data does not reduce stops.

### Ghost-car replay: what would advice have done in the traffic that really happened?

![Ghost-car page: advised minus unadvised ghost on the test half for every source of signal timing](docs/images/ghost-1-1-advised-minus-unadvised-ghost-by-where.png)

The result first: advised minus unadvised ghost on the test half, for every source of signal timing the advice
could use. Every estimate is above zero: advice adds stops, and adds time. The reading under the chart is
generated from the rule written before the run.

![Ghost-car page: alignment of the recorded timing against chance, four cycles of recorded and reconstructed reds over vehicle counts, and how much of the recorded red the reconstruction caught](docs/images/ghost-2-2-can-the-signal-timing-be-trusted.png)

Why the signal timing can be trusted: on the test half 0.9-4.1% of crossings fall more than 3 s into a recorded
red (15-49% by chance) and 0-0.7% of queued-car time more than 4 s into a recorded green (44-77% by chance). The
timeline shows four cycles per signal, recorded against reconstructed reds, over counts of cars crossing and
standing (aggregates only, from `scripts/m7_timing_window.py`). The earlier reconstruction caught 72-84% of the
recorded red, called 7-19% unknown and 6-18% green.

![Ghost-car page: the unadvised ghost against the real drivers, with the realism gate](docs/images/ghost-3-3-does-the-unadvised-ghost-drive-like-th.png)

And why the ghost can stand in for a driver: without advice it matches the real drivers of the test trips
(11.9% travel-time error per trip, 0.649 stops against 0.612, fuel +1.9%) under a gate written before the test run.

Below these, the page plots one test trip three ways (the real driver, the ghost without and with advice). It is
computed on your machine from the NGSIM download and is left out of these screenshots: the repository publishes
no per-vehicle data.

## Results in detail

All results use 51 test departures, one every 59 s, so each meets the 90 s signal cycle at a different phase
(ADR-0014; an earlier 60 s grid sampled only 3 phases and inflated the effects).
Each `results/m*/` folder has a `manifest_<script>.json` per script: run date, git commit (and whether the
working tree had uncommitted changes), command, Python and package versions, seeds and configuration.

M1-M4 built the advice step by step on synthetic corridors; their tables are folded. M5 (the evaluation
matrix) gives the simulation headline, M6-M7 the real-data tests.

<details>
<summary>M1: one fixed-time corridor, exact signal knowledge</summary>

**M1 (fixed-time corridor, exact signal knowledge, 500 veh/h background):**

| | Drive at limit | Advised | Δ |
|---|---|---|---|
| Stops / trip | 1.86 | 1.04 | −44% |
| Near-stops / trip (< 10 km/h) | 2.24 | 1.33 | −40% |
| Time stopped (s) | 25.4 | 5.0 | −80% |
| Travel time (s) | 334.6 | 348.1 | +4.0% |
| Fuel (g, SUMO HBEFA) | 220.8 | 216.0 | −2.2% |

Where the remaining advised stops happen (`results/m1/stop_breakdown.json`): 13 of 53 were *planned* (no legal
speed avoids them: bad departure phase at J1). 40 were planned green at the deliberately mistimed J5 but the
vehicle stopped **behind an undischarged queue** (median 46 m before the stop line), which motivates M2's queue
model. Advice saves stops
and fuel, not time (FIFO). Without a queue model, the slow approach to a planned stop (ADR-0012) loses queue
position to traffic arriving meanwhile, which costs time.

</details>

<details>
<summary>M2: robustness (queues, actuated signals, imperfect signal knowledge, realistic drivers)</summary>

**M2 (robustness; knowledge learned from a different seed than evaluation):**
run with `.\.venv\Scripts\python.exe scripts\m2_robustness.py`; full tables in `results/m2/`.

Fixed-time corridor:

| Condition | Stops | Near-stops | Zero-stop trips | Broken promises* | Wait (s) | Travel (s) | Fuel (g) |
|---|---|---|---|---|---|---|---|
| Drive at limit | 1.86 | 2.24 | 0% | n/a | 25.4 | 334.6 | 220.8 |
| Advised, exact plan (M1) | 1.04 | 1.33 | 18% | 0.78 | 5.0 | 348.1 | 216.0 |
| + queue model | **0.27** | **0.31** | **73%** | **0.00** | 3.3 | 352.0 | 213.8 |
| + queue, realistic driver | 0.45 | 0.71 | 61% | 0.00 | 5.6 | 354.1 | 204.6 |
| Drive at limit, realistic driver | 1.51 | 1.96 | 4% | n/a | 22.6 | 339.9 | 216.9 |

Actuated corridor:

| Condition | Stops | Near-stops | Zero-stop trips | Wait (s) | Travel (s) | Fuel (g) |
|---|---|---|---|---|---|---|
| Drive at limit | 1.59 | 1.75 | 27% | 14.3 | 311.1 | 208.5 |
| Advised, nominal plan (ignores actuation) | 0.12 | 0.12 | 88% | 0.8 | 342.9 | 212.3 |
| Advised, history (unconditioned) | 0.14 | 0.14 | 86% | 1.2 | 325.8 | 204.6 |
| Advised, history conditioned on cross demand | 0.12 | 0.14 | 88% | 0.9 | 323.7 | 203.6 |
| + live signal state | 0.12 | 0.16 | 88% | 0.9 | 325.9 | 205.8 |
| Advised, oracle (recorded truth) | 0.12 | 0.12 | 88% | 0.8 | 322.7 | 203.1 |
| Demand-conditioned + live, realistic driver | 0.20 | 0.29 | 82% | 1.5 | 330.1 | 195.0 |
| Drive at limit, realistic driver | 1.29 | 1.53 | 37% | 11.2 | 315.5 | 201.6 |

On the actuated corridor, every advised condition avoids most stops; what better signal knowledge buys is
**time**: the nominal plan is 19 s slower than history-based forecasts because it waits for green starts that
actuation brings forward. With the re-plan planner (ADR-0018) the demand-conditioned history now matches the
oracle on stops (0.12) at +0.9 s.

Near-stops count every drop below 10 km/h (stops included), so a crawl behind a queue counts too (ADR-0012).

Compare a realistic-driver row with the realistic driver at the limit, not with the perfect one: the realistic
driver's personal bias (capped at the limit) and imperfect speed keeping make it slower and more frugal on its
own (fixed: 216.9 vs 220.8 g, 1.51 vs 1.86 stops). Both arms have the same drivers (ADR-0011 addendum).
The advised speed changes 4.7–5.8 times per trip in every advised condition, for the realistic driver too
(ADR-0020; before that fix the re-plan planner changed it 21–27 times per trip for the realistic driver).

\*Stops at a signal the advice had planned as green (trust metric). All advised actuated conditions: 0.00.

Forecasting the main-green start 60 s ahead (361 windows): nominal plan MAE 22.6 s; history 2.4 s (p90 8.5 s);
**history conditioned on cross-street demand 1.06 s (p90 4.0 s)**; reliable start (p = 0.85) not too early in
92% of windows. Live signal state does not change the 60 s figure (nothing has started yet that far ahead); it
helps only close to the green: MAE 0.92 → 0.74 s at 5 s ahead, 0.94 → 0.87 s at 10 s, no change from 20 s
(`results/m2/forecast_quality_by_lead.csv`). In trips it costs slightly: see the M5 note below and ADR-0009.

</details>

<details>
<summary>M3: route choice and energy</summary>

**M3 (route choice and energy; ADR-0013):** route A is the fixed-time arterial (3.8 km, 50 km/h, 8 signals),
route B a bypass (6.1 km, 70 km/h, 2 signals). Every option (route × {limit, eco, balanced, fastest} × fuel
car / EV) is driven for every departure; run with `scripts\m3_routes.py`, full tables in `results/m3/`.

The options (means over 51 departures):

| Route, driving | Stops | Travel (s) | Fuel (g) | EV battery (Wh) |
|---|---|---|---|---|
| A at limit | 1.92 | 332.8 | 220.7 | 377 |
| A advised (eco) | 0.25 | 348.4 | 212.3 | 302 |
| B at limit | 0.29 | 327.5 | 286.0 | 645 |
| B advised (eco) | 0.00 | 335.6 | 284.0 | 625 |

- **Advice saves an EV far more energy than a fuel car** on A: −20% vs −4%. An engine burns ~0.5 g/s just to
  run, so a slower trip costs fuel by the second. EV consumption is mostly speed-dependent drag, with no idle loss.
- **The bypass costs an EV twice the energy of the arterial** (fuel car: +34%): drag grows with speed², and B
  is both longer and faster.

Route-choice policies, advised driving. Cost in equivalent seconds per trip; lower is better.

| Powertrain, profile | Always A | Always B | Signal-aware | Oracle |
|---|---|---|---|---|
| Fuel, eco | 820.9 | 953.3 | **820.9** | 820.9 |
| Fuel, balanced | 507.3 | 541.5 | 508.3 | 505.5 |
| Fuel, fastest | 349.6 | 335.6 | **333.5** | 332.6 |
| EV, eco | 439.5 | 504.4 | 439.8 | 439.2 |
| EV, balanced | 379.7 | 391.8 | **376.3** | 374.5 |
| EV, fastest | 349.6 | 335.6 | **333.5** | 332.6 |

Signal-aware routing picks the route with the lowest *predicted* cost at departure. Predictions come from the
advisory controller rolled out in the planner model, corrected by each option's mean error measured on a
history run. Uncorrected, the model underestimates the bypass's energy (−6 to −7%: real trips fluctuate behind
traffic) and slightly overestimates the arterial's stops (0.31 predicted vs 0.25 real for eco). That sent eco fuel
cars onto the bypass on 10% of trips (cost 825.6 instead of 820.9). Corrected, mean energy error is below 1% for
fuel cars and below 2% for EVs. (Before the re-plan planner, ADR-0018, the arterial's stops were overestimated
far more, 0.9 predicted vs 0.37 real, and the uncorrected model sent 39% of eco fuel cars to the bypass.)

Where the best route depends on the departure, signal-aware routing captures about two thirds of the gain: 70% of the
oracle's advantage over the best fixed route for *fastest*, 67% for *EV balanced* (from `results/m3/policies.csv`;
96% and 75% before the re-plan planner, whose better arterial trips leave less to gain). Where one route nearly
always wins (eco → A), there is little to gain, and per-trip prediction noise costs 0.1–0.2% (fuel balanced,
EV eco). The gain is mostly time, not energy.

</details>

<details>
<summary>M4: signal timing from probe trajectories</summary>

**M4 (signal timing from probe trajectories only; ADR-0015):** a share of ordinary cars (main road and cross
streets) report position and speed once per second. Stop-line crossings and queue releases are "green now"
samples. Folding them over candidate cycle lengths recovers the cycle, then each signal's green. Run with
`scripts\m4_probe_inference.py`; full tables in `results/m4/`.

| Condition | Stops | Broken promises | Travel (s) | Fuel (g) |
|---|---|---|---|---|
| Fixed-time: true timing plan | 0.27 | 0 | 352.4 | 214.3 |
| Fixed-time: probes, 5% of cars, 1 h | 0.27 | 0 | 351.3 | 214.1 |
| Actuated: controller logs | 0.12 | 0 | 323.5 | 203.5 |
| Actuated: probes 10% | 0.16 | 0 | 335.4 | 209.4 |
| Actuated: probes 25% | 0.12 | 0 | 325.6 | 204.2 |

- **Fixed-time timing is recovered almost exactly:** cycle error 0.00 s; green start and end within 0.2 s
  on average from 10% probes over 30 min, or 5% over an hour. Advice from it matches advice from the plan.
- **The end of green needs cross-street probes.** On a progressed arterial, platoons pass early and the end
  of green is empty in both directions. The main road alone estimated green ends 6–27 s early.
- **Actuated signals need more probes:** cycle and yield point are as good as from controller logs, but each
  cycle's start is harder. 25% probes match the logs (0.12 stops, +2.2 s); 10% come close (0.16 stops,
  +11.9 s); 5% still removes most stops (0.22 vs 1.59 at the limit), but trips are 29.6 s slower than at the
  limit.

</details>

**M5 (evaluation matrix, ADR-0016):** one dial at a time around the deployed configuration (re-plan planner,
horizon 4, p = 0.85, next-signal alignment check), 5 seeds × 51 departures per point, each advised trip paired
with a drive-at-limit trip on the same traffic.

| Deployed configuration vs limit | Stops | Travel time | Fuel | Broken promises |
|---|---|---|---|---|
| Fixed-time | 1.89 → 0.28 (−85%) | +16.1 s (+4.8%) | −7.5 g (−3.4%) | 0 |
| Actuated | 1.50 → 0.13 (−91%) | +15.4 s (+5.0%) | −4.1 g (−2.0%) | 0 |

- **The planner plans for re-planning (ADR-0018).** It used to give each candidate one constant speed through
  every signal in its horizon, so a long horizon planned stops to stay in sync with signals it would re-plan for
  anyway (stops 0.28 / 0.55 / 0.89 at horizons 3 / 4 / 8, fixed corridor; ADR-0017 had adopted horizon 3 on
  held-out seeds 1001–1010). Now only the first segment's speed is fixed; later segments each get their own speed
  (dynamic programming). From horizon 3 up the horizon no longer matters (fixed 0.28 stops at 3–8; actuated
  0.13), so it cannot be mis-tuned. Decided on held-out seeds 2001–2010 under a rule written before the run:
  against the constant planner at horizon 3, actuated stops −0.05, fixed stops unchanged with −1.3 g fuel and
  +2.3 s travel time. The `constant` rows of `results/m5/effects.csv` keep the old planner for comparison.
- **Stable advice for imperfect drivers (ADR-0020).** Applying the new planner showed that a realistic driver
  made it re-plan 30–40 times per trip: later segments are timed without margins, so any drift made a later
  signal look red. The alignment check now covers the next signal only. On held-out seeds 3001–3010 the
  realistic driver's advice changes per trip fell from 26 to 5.7 (fixed) and 23 to 5.8 (actuated), with fuel
  −3.2 g and no more stops; the perfect driver is unaffected (+0.6 s on the fixed corridor).
- **Compliance matters most:** drivers who apply half the advised slow-down get 40–46% of the stop reduction
  (fixed 0.64 of 1.60; actuated 0.62 of 1.37); a quarter gives almost nothing on the actuated corridor (0.08).
- **The realistic driver**, compared with the same drivers without advice: stops −62% (fixed) / −82%
  (actuated), fuel −5.3% / −3.5%, travel time +4.7% / +4.2%. (Comparing with a perfect driver at the limit, as
  an earlier version did, credits the advice with fuel the driving style saves.)
- **More traffic, less fuel benefit:** the stop reduction holds from 0.6× to 1.4× demand (fixed −88% → −83%,
  actuated −96% → −90%), but the fuel saving shrinks (fixed −5.2% → −1.8%; actuated −2.4% → −0.6%, trip
  interval includes 0 at 1.4×). p = 0.5 gives about the same stops as 0.85 (−0.01, intervals include 0) and 0.8 s less
  travel time; 0.85 stays until real forecasts show how well calibrated they are.
- **Live signal state does not help here** (actuated): the same stops (+0.004, intervals include 0), +1.6 s and
  +2.1 g per trip. A light still red near arrival pushes the reliable green start later and the advice slows the
  car without avoiding any stop: lost-alignment re-plans rise from 0.02 to 0.61 per trip. Not a bug; ADR-0009
  addendum.

**How sure are these numbers? (ADR-0016 addendum.)** The 51 test cars of a run do meet: 18–34% of consecutive
pairs come within 100 m. Re-running with every other car (none within 100 m) changes no effect beyond its
interval: stops by at most 0.012 per trip (of −1.37 to −1.60), travel time by at most 0.5 s (of +15 to +16 s),
fuel by at most 0.4 g (of −4.1 to −7.5 g). Every effect has two 95% intervals: a bootstrap over trips and a
t-interval over the 5 seeds. A difference is called real only if both exclude zero. The headline effects pass
both (e.g. fixed-time stops −1.60, trips −1.73 to −1.47, seeds −1.68 to −1.53).

**M6 (NGSIM Lankershim Blvd, Los Angeles; real trajectories, ADR-0019):** 1.6 million 0.1 s positions of 2,442
vehicles over half an hour of congested morning traffic on 500 m with four signals. The public download has
no signal timing, so nothing uses green onset and inferred timing cannot be scored against the truth.
- **Driver assumptions:** real launches from a queue average 1.94 m/s² (planner: 2.0); real braking to a red
  averages 1.52 m/s² (planner: 3.0, twice as hard). Queues discharge at 1.91 s per vehicle (1,761 veh/h/lane),
  each car starting about 1.0 s after the one ahead. Start-up lost time cannot be measured without the timing.
- **Signal timing from the trajectories (M4) fails here.** A 100 s cycle is clearly present, but timing
  inferred from the first 17 minutes does not predict the next 17 (at one signal it is worse than chance). The
  signals appear to vary cycle by cycle (traffic-responsive control), which a fixed-plan inference cannot follow.
- **The advisory on a SUMO corridor built from the data** (layout, lanes, flows; a plausible fixed plan
  inferred from the data, labelled as assumed): stops do not fall (−0.02 per trip, trip interval includes 0),
  waiting falls 4.2 s, but travel time rises 6.2 s (+7.9%) and fuel 1.6 g (+2.9%). A negative result: the
  only long red is at one signal, too long to absorb at the lowest allowed advice over the short approach,
  and there are few stops to remove (0.45 per trip). The simulated corridor is also less congested than the
  real one (0.42 stops and 32 s vs 0.74 stops and 49.5 s observed over the same stretch).

**M7 (ghost-car replay in the traffic that really happened, ADR-0021, ADR-0022): advice made things worse.** Each
real southbound Lankershim trip through all four signals is replayed with a simulated car in its place. The
ghost follows the recorded car ahead (ACC variant of the Intelligent Driver Model), obeys the signals, and drives
with or without advice. Real traffic does not react to it. It was run twice: first with signal states
reconstructed from the vehicles, then with the signal timing LADOT actually recorded that morning.
- **Signal states reconstructed from the data** (the trajectory download has no timing): a gap in crossings while a car
  waited at the line is a red. Checked on lanes left out of the reconstruction: under 2% of their crossings fall in
  a reconstructed red, against 16-46% by chance. Gaps where nobody waited stay "unknown"; every result is run
  with them as red and as green. An estimate made by code, not recorded timing.
- **The ghost drives like the real drivers.** Fitted on the first 15 minutes (340 trips), checked on the next 15
  (322 trips): travel-time error about 11% per trip, 0.58-0.59 stops against 0.61 real, fuel within 1%. This passed a
  realism gate written before the test run.
- **Advised minus unadvised ghost, test half** (both 95% intervals, over trips and over signal cycles, exclude
  zero for every effect in bold, whichever way unknown gaps are treated):
  - advice from the reconstructed timing (as with live signal data, the best case): **+0.07 to +0.08 stops**
    per trip (+12-13%), **+4.5 to +5.3 s**, fuel unchanged (interval includes 0);
  - advice from a plan inferred from the first 15 minutes: **+0.18 to +0.21 stops** (+31-35%), **+12.5 to +12.8 s**,
    **+3.4 to +3.5 g** (+8%).
- **Why (development half, explanation only):** most of the extra stops are at I3 and I1, at the stop line, and
  were planned: the advisory's safety margins (no use of the first 1 s and last 2 s of green, waiting for the
  usual queue to clear, 14 s at I1) make it give up on greens that a driver at full speed behind the platoon
  still makes, on blocks only 119-193 m long. The simulated gains of M1-M5 do not transfer to this corridor.
- **With the recorded signal timing (ADR-0022).** The full NGSIM package holds LADOT's split-monitor reports: the
  green each signal served in every cycle. Each report was aligned to the trajectories on the first 15 minutes
  (one clock shift per signal) and checked on the next 15: 0.9-4.1% of crossings fall more than 3 s into a
  recorded red (15-49% by chance) and 0-0.7% of queued-car time falls more than 4 s into a recorded green
  (44-77% by chance). The reconstruction's reds were real (90-98% of them recorded red) but it missed 16-28% of
  the red time. Re-running everything with recorded timing (same car-following fit, gate passed: travel-time error
  11.9%, 0.649 stops against 0.612 real, fuel +1.9%), advice from the recorded timing gives **+0.118 stops** per
  trip (+18%), **+8.1 s** and **+1.1 g**; from the inferred plan **+0.158 stops**, **+12.5 s**, **+3.59 g** (both
  intervals exclude zero for all six). The negative result holds, and is a little larger, with the real timing.

NGSIM data: US DOT Federal Highway Administration, "Next Generation Simulation (NGSIM) Vehicle Trajectories and
Supporting Data", doi:10.21949/1504477, licensed CC BY-SA 3.0. Signal timing reports: NGSIM Lankershim package
(FHWA and the NGSIM program; NGSIM data licence, Creative Commons Attribution 2.0), archived copy, ADR-0022.


## Setup and running

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
```
SUMO comes from PyPI (`eclipse-sumo`); no system install or `SUMO_HOME` needed. All dependency versions are pinned to
the ones that produced the saved results.

<details>
<summary>Every experiment, in milestone order</summary>

#### Build and run the synthetic corridor
```powershell
.\.venv\Scripts\python.exe -m greenwave.sim.corridor scenarios/corridor_fixed.yaml
# headless
.\.venv\Lib\site-packages\sumo\bin\sumo.exe -c build\corridor_fixed\corridor.sumocfg
# with GUI
.\.venv\Lib\site-packages\sumo\bin\sumo-gui.exe -c build\corridor_fixed\corridor.sumocfg
```

#### Run the M3 experiments
```powershell
.\.venv\Scripts\python.exe scripts\m3_energy_calibration.py   # fit + held-out check of the energy models
.\.venv\Scripts\python.exe scripts\m3_routes.py               # route choice: 2 routes x 4 driving modes x ICE/EV
```

#### Run the M4 experiment
```powershell
.\.venv\Scripts\python.exe scripts\m4_probe_inference.py      # timing from probes: accuracy + trips
```

#### Run the M5 evaluation matrix
```powershell
.\.venv\Scripts\python.exe scripts\m5_matrix.py --seeds 5 --workers 12   # 235 SUMO runs (220 took ~13 min); resumes if stopped
.\.venv\Scripts\python.exe scripts\m5_independence.py --seeds 5       # do test cars interfere? 40 more runs, ~3 min
.\.venv\Scripts\python.exe scripts\m5_heldout.py                      # held-out seeds 1001-1010 (ADR-0017), 70 runs, ~4 min
.\.venv\Scripts\python.exe scripts\m5_planner.py                      # re-plan vs constant planner on development seeds (reads the matrix)
.\.venv\Scripts\python.exe scripts\m5_planner_heldout.py              # held-out seeds 2001-2010 (ADR-0018), 60 runs, ~4 min
.\.venv\Scripts\python.exe scripts\m5_alignment.py                    # alignment check, development seeds (ADR-0020), 60 runs
.\.venv\Scripts\python.exe scripts\m5_alignment_heldout.py            # held-out seeds 3001-3010 (ADR-0020), 120 runs, ~17 min
```

#### Run the Lankershim experiments (M6)
```powershell
.\.venv\Scripts\python.exe scripts\ngsim_download.py    # NGSIM Lankershim trajectories (CC BY-SA 3.0) to data\, ~210 MB
.\.venv\Scripts\python.exe scripts\ngsim_validate.py    # stage 1: driver and signal assumptions against the data
.\.venv\Scripts\python.exe scripts\ngsim_corridor.py    # stage 2: SUMO corridor from the data, 20 runs, ~1 min
.\.venv\Scripts\python.exe scripts\m7_calibrate.py      # M7: reconstruction check + car-following fit, first file only, ~12 min
.\.venv\Scripts\python.exe scripts\m7_replay.py         # M7: ghost-car replay of every SB trip, ~5 min
.\.venv\Scripts\python.exe scripts\m7_recorded.py       # M7 part 2: the same with recorded signal timing, ~8 min
.\.venv\Scripts\python.exe scripts\m8_diagnose.py       # M8: planner variants, southbound development half only, ~1 min
.\.venv\Scripts\python.exe scripts\m8_northbound.py     # M8: the pre-registered northbound test (ADR-0023), ~5 min
```
The data is not in this repository (`data/` is git-ignored): the download script fetches it from the US DOT open
data portal (data.transportation.gov, view 8ect-6jqj) and records its SHA-256. Only aggregates are committed.

`m7_recorded.py` also needs the full NGSIM Lankershim package with the signal timing reports, which the open data
portal does not serve intact. Download the archived copy by hand (375 MB) and put it, still zipped, at
`data\ngsim\lankershim\support\Lankershim-Main-Data.zip`:
`https://web.archive.org/web/20150324165048id_/http://ngsim-community.org/Lankershim-Main-Data.zip`.
The script checks its SHA-256 (`d615aae8...7240c`, ADR-0022) and stops if it differs.


#### Run the M1 experiment and the dashboard
```powershell
.\.venv\Scripts\python.exe scripts\m1_compare.py        # SUMO: 51 advised + 51 unadvised test vehicles
.\.venv\Scripts\streamlit.exe run dashboard\app.py
```

</details>

#### README figures and screenshots
```powershell
.\.venv\Scripts\python.exe scripts\m7_timing_window.py   # aggregate signal-timing window for the ghost page
.\.venv\Scripts\python.exe scripts\readme_figures.py     # the summary figure at the top, from results/ (kaleido)
# screenshots: with a dashboard running on port 8502 (light theme, no toolbar), needs Chrome
.\.venv\Scripts\streamlit.exe run dashboard\app.py --server.port 8502 --client.toolbarMode viewer --theme.base light
.\.venv\Scripts\python.exe scripts\dashboard_screenshots.py
```
**Trip replay** animates an advised car and a drive-at-the-limit car along the fixed-time corridor, with each
light's state and countdown, from the trips recorded by `scripts/m2_robustness.py` (only the two test cars:
background traffic and queues are not recorded). The default view is 3D (three.js, included in the repo so it
works offline): a camera that follows either car or shows the whole corridor, and a trail behind each car
coloured by its speed.

## Layout
| Path | Role |
|---|---|
| `scenarios/` | Scenario YAML: single source of truth for geometry, signal timing, demand |
| `greenwave/scenario.py` | Loads scenarios, derives progression offsets |
| `greenwave/signals/` | `SignalForecaster` interface + implementations (ADR-0003) |
| `greenwave/sim/` | SUMO network/route/signal generation, test-vehicle runner |
| `greenwave/sim/route.py` | Routes as edge lists + signals at along-route distances (ADR-0013) |
| `greenwave/sim/network.py` | Two-route network (arterial A, bypass B) from `scenarios/two_route.yaml` |
| `greenwave/sim/probes.py` | Probe-vehicle traces: a share of ordinary cars reporting once per second (M4) |
| `greenwave/signals/probe_inferred.py` | Signal timing inferred from probe traces alone (ADR-0015) |
| `greenwave/optimizer/` | Speed-band engine, composite cost, profiles (energy-aware from M3) |
| `greenwave/energy.py` | Fuel (ICE) and battery (EV) models, matched to SUMO (`scripts/m3_energy_calibration.py`) |
| `greenwave/routing.py` | Signal-aware route cost: the advisory controller rolled out in the planner model |
| `greenwave/advisory.py` | Turns plans into advice, decides when to re-plan |
| `greenwave/evaluation.py` | M5 evaluation matrix: cells, worker runner, paired effects with bootstrap CIs |
| `greenwave/viz/` | Plotly charts and the one theme they share: time-space, speed-vs-cost, sweeps, Pareto, effect (forest) charts, dumbbells, lollipops, measured-vs-model, signal timeline |
| `greenwave/summary.py` | The headline tables (effect in every setting) read from `results/`, for the Overview page and the README figure |
| `greenwave/viz/replay.py` | Animated trip replay (2D): light states over time, recorded trips resampled for playback |
| `greenwave/viz/replay3d.py`, `viz/static/` | 3D trip replay: scene data in Python, three.js page (`replay3d.html`, vendored three.js r170, MIT) |
| `greenwave/ngsim.py` | NGSIM Lankershim: loading, stop lines, queue discharge, launches, braking, M4 events, corridor (ADR-0019), signal states reconstructed from vehicles (ADR-0021) |
| `greenwave/ghost.py` | Ghost-car replay: car following on recorded traffic, calibration, realism gate, claim rule (ADR-0021) |
| `greenwave/signals/reconstructed.py` | Reconstructed signal states as the ghost's signals and as a forecaster (ADR-0021) |
| `greenwave/signals/recorded.py` | LADOT split-monitor reports: parsing, alignment to the trajectories, red intervals (ADR-0022) |
| `data/` | Downloaded datasets (git-ignored, never committed) |
| `dashboard/` | Streamlit app: `app.py` (navigation), `views/` (one page per milestone question) |
| `docs/images/` | Dashboard screenshots for this README (`scripts/dashboard_screenshots.py`) |
| `scripts/` | Experiments; `readme_figures.py` (README figure), `dashboard_screenshots.py`, `m7_timing_window.py` (aggregate timing window for the ghost page) |
| `docs/decisions/` | Architecture Decision Records: why every major choice was made |
| `tests/` | Includes the SUMO-vs-model signal consistency test |

## Milestones
- [x] **M0** Setup, scenario format, fixed-time signal model, SUMO corridor, model↔SUMO consistency
- [x] **M1** Deterministic speed bands, ego vehicle in SUMO following advice, time-space diagram
- [x] **M2** Actuated signals, probabilistic windows, queues, driver model, reliability threshold (p), re-plan triggers
  - fixed: the queue model was right; the advised speed in bands with a planned stop was wrong (ADR-0012)
  - open: dashboard pages for M2 move to M5
- [x] **M3** Two-route network, composite cost, profiles, Pareto front, energy/EV (ADR-0013)
  - found on the way: the 60 s departure grid sampled only 3 signal phases (ADR-0014; M1–M2 re-run)
  - open: in close calls, per-trip prediction noise flips route choices (EV eco −1.5% vs always A): add a
    switching margin or prediction uncertainty; Pareto charts and route pages move to the M5 dashboard
- [x] **M4** Signal timing inferred from probe trajectories (ADR-0015)
  - open: real GPS noise and irregular reporting, time-of-day plan changes, probe-only queue estimation
    (all to test on Lankershim in M6)
- [x] **M5** Evaluation matrix + Streamlit dashboard (ADR-0016)
  - done: dashboard pages for M2–M4 (Robustness, Route choice & energy, Timing from probes)
  - done: test-car independence and seed-level intervals (ADR-0016 addendum); horizon 3 confirmed on held-out
    seeds (ADR-0017); re-plan-aware planner adopted on a second held-out set (ADR-0018) and its alignment check
    narrowed on a third (ADR-0020); M1–M5 re-run with both
  - open: interactions between dials are not measured; a fourth decision from M5 needs another unused seed set
- [x] **M6** L3: NGSIM Lankershim Blvd (ADR-0004, ADR-0019)
  - done: driver assumptions checked against real trajectories; M4 timing inference tried on real data (fails a
    split-half check); advisory run on a SUMO corridor built from the data (negative result)
  - open: the LADOT timing reports are now in use (M7, ADR-0022) but the M6 corridor has not been rebuilt on
    them, nor the inferred timing scored against them; the planner's braking rate (3.0 vs 1.5 m/s² observed) is
    untested as a change
- [x] **M7** Ghost-car replay on real Lankershim trajectories (ADR-0021, ADR-0022)
  - done: signal states reconstructed from vehicles (checked on held-out lanes); car following fitted on the
    first 15 minutes and checked on the next 15; advice tested on the test half with a rule written first:
    it adds stops and travel time, even with exact reconstructed timing (negative result)
  - done: re-run with the recorded LADOT signal timing (aligned on the first 15 minutes, checked on the next 15):
    advice adds stops, travel time and fuel (negative result confirmed)
  - open: a less cautious planner (margins, queue wait, car-following-aware arrivals) needs a new rule and unused
    data
- [x] **M8** Diagnosis and a pre-registered northbound test of the corrected planner (ADR-0023)
  - done: ten planner variants compared on southbound development trips; one chosen and tested once on the
    unused northbound trips (signals I2-I4): it removes the harm of the M7 planner but does not beat no advice
