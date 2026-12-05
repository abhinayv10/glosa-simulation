"""M5 evaluation matrix (ADR-0016).

One-factor-at-a-time sweeps around the deployed configuration, repeated over several evaluation seeds:

- reference: horizon 4, p 0.85, perfect compliance, nominal demand; signal knowledge = timing plan (fixed) or
  controller logs | cross demand (actuated); queue model on. The M2 "advised ... + queue" conditions.
- horizon: signals considered per plan (ADR-0005 left it to M5).
- p_required: how sure the planner must be that an uncertain green has started (ADR-0009). Actuated only:
  fixed-time windows are exact, so p changes nothing there.
- compliance: how far drivers slow towards the advice (ADR-0011), 0 = ignore it.
- driver: the realistic driver of M2 (compliance 0.8, +/- 2 km/h bias, 2 s reaction, imperfect speed keeping).
- live_state: the actuated forecaster also sees the current signal state (actuated only, ADR-0009 addendum).
- demand: all background flows scaled. Each level has its own history (queue model and forecaster are learned
  at the demand they are used in) and its own drive-at-limit baseline.

Every advised trip is paired with the drive-at-limit trip of the same scenario, demand, seed, departure
time and driver model, so effects are differences on identical traffic and signal phase; confidence intervals come from a
bootstrap over those pairs.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

HIST_SEED = 101
DEV_SEEDS = (1, 2, 3, 4, 5)                  # everything explored in M5 (ADR-0016)
HELDOUT_SEEDS = tuple(range(1001, 1011))     # used once, for pre-registered decisions only (ADR-0017)
# ADR-0017, written before the held-out runs: adopt `candidate` as the default horizon only if, on both
# corridors, stops fall with both 95% intervals below zero, travel time and fuel rise by less than the given %
# of the current horizon's value at the upper end of both intervals, and broken promises rise by at most that.
HORIZON_RULE = dict(candidate=3, current=4, max_travel_increase_pct=1.0, max_fuel_increase_pct=1.0,
                    max_broken_promise_increase=0.01)
SCENARIOS = ("fixed", "actuated")
REFERENCE = dict(horizon=4, p_required=0.85, compliance=1.0, driver="perfect", demand=1.0, live_state=False)
SWEEPS: dict[str, list] = {
    "horizon": [1, 2, 3, 6, 8],
    "p_required": [0.5, 0.7, 0.95, 0.99],
    "compliance": [0.0, 0.25, 0.5, 0.75],
    "driver": ["realistic"],
    "demand": [0.6, 0.8, 1.2, 1.4],
    "live_state": [True],
}
ONLY = {"p_required": ("actuated",), "live_state": ("actuated",)}
METRICS = ("stops", "near_stops", "wait", "travel_time", "fuel_g", "broken_promises")
SUBSETS = ("even", "odd")   # every other departure: the test-car independence check (F4)


@dataclass(frozen=True)
class Cell:
    """One SUMO run: 51 test vehicles under one configuration and seed."""
    scenario: str              # "fixed" | "actuated"
    factor: str                # "baseline" (drive at limit) | "reference" | a SWEEPS key
    level: object              # the swept value (the reference value for "reference" / "baseline")
    seed: int
    advised: bool = True
    horizon: int = 4
    p_required: float = 0.85
    compliance: float = 1.0
    driver: str = "perfect"
    demand: float = 1.0
    live_state: bool = False   # actuated forecaster also sees the current signal state (SPaT-like), ADR-0009
    subset: str = "all"        # "all" 51 departures | "even" / "odd": every other one (F4 independence check)

    @property
    def key(self) -> str:
        k = f"{self.scenario}_{self.factor}_{self.level}_d{self.demand}_s{self.seed}"
        return k if self.subset == "all" else f"{k}_{self.subset}"

    def departures(self) -> list[int]:
        from .sim.ego import departure_times
        d = departure_times()
        return {"all": d, "even": d[0::2], "odd": d[1::2]}[self.subset]


def matrix(seeds: list[int]) -> list[Cell]:
    cells = []
    for name in SCENARIOS:
        for seed in seeds:
            for d in [REFERENCE["demand"]] + SWEEPS["demand"]:
                cells.append(Cell(name, "baseline", d, seed, advised=False, demand=d))
            for drv in SWEEPS["driver"]:              # the same drivers without advice (fair baseline, F3)
                cells.append(Cell(name, "baseline", drv, seed, advised=False, driver=drv))
            cells.append(Cell(name, "reference", "-", seed))
            for factor, levels in SWEEPS.items():
                if name not in ONLY.get(factor, SCENARIOS):
                    continue
                for lv in levels:
                    cells.append(Cell(name, factor, lv, seed, **{factor: lv}))
    return cells


def demand_levels() -> list[float]:
    return [REFERENCE["demand"]] + SWEEPS["demand"]


def context_dir(root: Path, scenario: str, demand: float) -> Path:
    return root / "build" / "m5" / f"corridor_{scenario}_d{demand}"


def prepare(root: Path, scenario: str, demand: float) -> Path:
    """Build the network at this demand and record the history the system learns from (seed HIST_SEED).
    Returns the sumocfg path; the history is saved next to it."""
    from .sim import corridor
    from .sim.history import collect_history
    out = context_dir(root, scenario, demand)
    path = root / "scenarios" / f"corridor_{scenario}.yaml"
    cfg = corridor.build(path, out, demand_scale=demand)
    hist_path = out / f"history_{HIST_SEED}.json"
    if not hist_path.exists():
        sc = corridor.scale_demand(_load(root, scenario), demand)
        collect_history(sc, cfg, HIST_SEED).save(hist_path)
    return cfg


def _load(root: Path, scenario: str):
    from .scenario import load_scenario
    return load_scenario(root / "scenarios" / f"corridor_{scenario}.yaml")


def run_cell(cell: Cell, root: Path) -> list[dict]:
    """Run one cell (in a worker process: imports SUMO here). Returns one row per arrived test vehicle."""
    from .analysis import broken_promises, min_gaps
    from .optimizer.band import BandConfig
    from .signals.actuated import ActuatedForecaster
    from .signals.fixed_time import FixedTimeForecaster
    from .sim import corridor
    from .sim.ego import REALISTIC, DriverModel, EgoSpec, run_corridor
    from .sim.history import SignalHistory
    from .traffic.queue import QueueModel

    out = context_dir(root, cell.scenario, cell.demand)
    cfg = out / "corridor.sumocfg"
    sc = corridor.scale_demand(_load(root, cell.scenario), cell.demand)
    hist = SignalHistory.load(out / f"history_{HIST_SEED}.json")
    fc = (ActuatedForecaster(sc, hist, use_live_state=cell.live_state) if cell.scenario == "actuated"
          else FixedTimeForecaster.from_scenario(sc))
    band = BandConfig.for_limit(sc.speed_limit_ms, horizon=cell.horizon, p_required=cell.p_required)
    driver = REALISTIC if cell.driver == "realistic" else DriverModel(compliance=cell.compliance)
    prefix = "adv" if cell.advised else "base"
    egos = [EgoSpec(f"{prefix}_{d}", d, cell.advised) for d in cell.departures()]
    res = run_corridor(sc, cfg, egos, fc, seed=cell.seed, queue=QueueModel.from_history(hist),
                       driver=driver, band_cfg=band)
    sl = corridor.eastbound_stop_lines(sc, out / "corridor.net.xml")
    gaps = min_gaps(res.logs)
    rows = []
    for lg in res.logs.values():
        if lg.arrived:
            m = lg.metrics()
            m["min_gap_prev_m"] = gaps[lg.id]
            m["broken_promises"] = broken_promises(lg, sl) if cell.advised else 0
            m.update({k: v for k, v in asdict(cell).items() if k != "advised"}, level=str(cell.level))
            rows.append(m)
    return rows


# ------------------------------------------------------------------ analysis

def bootstrap_ci(x: np.ndarray, reps: int = 2000, alpha: float = 0.05, seed: int = 0) -> tuple[float, float]:
    """Percentile bootstrap CI of the mean."""
    x = np.asarray(x, dtype=float)
    if len(x) < 2:
        return float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    means = x[rng.integers(0, len(x), size=(reps, len(x)))].mean(axis=1)
    return float(np.quantile(means, alpha / 2)), float(np.quantile(means, 1 - alpha / 2))


# two-sided 95% Student t quantiles by degrees of freedom
_T975 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262, 10: 2.228,
         11: 2.201, 12: 2.179, 13: 2.160, 14: 2.145, 15: 2.131, 16: 2.120, 17: 2.110, 18: 2.101, 19: 2.093,
         20: 2.086, 25: 2.060, 30: 2.042}


def seed_ci(values: np.ndarray, seeds: np.ndarray, alpha: float = 0.05) -> tuple[float, float]:
    """95% t-interval of the mean over per-seed means (review fix F4).

    Trips of one seed share background traffic and their test cars meet, so they are not independent; the
    seed is the independent unit. With 5 seeds this interval has 4 degrees of freedom and is wider than the
    trip-level bootstrap, which treats every trip as independent."""
    assert alpha == 0.05
    s = pd.Series(np.asarray(values, float)).groupby(np.asarray(seeds)).mean()
    k = len(s)
    if k < 2:
        return float("nan"), float("nan")
    t = _T975.get(k - 1) or (_T975[max(d for d in _T975 if d <= k - 1)] if k - 1 <= 30 else 1.96)
    half = t * s.std(ddof=1) / np.sqrt(k)
    return float(s.mean() - half), float(s.mean() + half)


def paired_effects(trips: pd.DataFrame, metrics=METRICS) -> pd.DataFrame:
    """Per advised configuration and metric: mean, its CI, and the paired difference to drive-at-limit
    (same scenario, demand, seed, departure and driver model) with its CI. Rows are tidy (one per
    configuration x metric). A realistic driver with advice is compared with the same realistic driver
    without it; every other configuration with the perfect driver at the limit."""
    keys = ["scenario", "demand", "seed", "depart", "driver"]
    base = trips[trips.factor == "baseline"][keys + list(metrics)].rename(columns={m: f"{m}_base" for m in metrics})
    rows = []
    for (sc, factor, level), g in trips[trips.factor != "baseline"].groupby(["scenario", "factor", "level"], sort=False):
        j = g.merge(base, on=keys, how="inner")
        for m in metrics:
            d = (j[m] - j[f"{m}_base"]).to_numpy(float)
            lo, hi = bootstrap_ci(j[m].to_numpy(float))
            dlo, dhi = bootstrap_ci(d)
            b = j[f"{m}_base"].mean()
            slo, shi = seed_ci(d, j.seed.to_numpy())
            rows.append(dict(scenario=sc, factor=factor, level=level, metric=m, n=len(j),
                             mean=j[m].mean(), lo=lo, hi=hi, base=b, delta=d.mean(), delta_lo=dlo, delta_hi=dhi,
                             delta_pct=100 * d.mean() / b if b else np.nan,
                             seeds=j.seed.nunique(), delta_seed_lo=slo, delta_seed_hi=shi))
    return pd.DataFrame(rows)


def vs_reference(trips: pd.DataFrame, metrics=("stops", "travel_time", "fuel_g")) -> pd.DataFrame:
    """Each swept configuration against the reference configuration, paired by scenario, seed and departure.
    Only configurations at nominal demand (other demands have no reference run to pair with)."""
    keys = ["scenario", "demand", "seed", "depart"]
    ref = trips[trips.factor == "reference"][keys + list(metrics)].rename(columns={m: f"{m}_ref" for m in metrics})
    rows = []
    sw = trips[~trips.factor.isin(["baseline", "reference"]) & (trips.demand == REFERENCE["demand"])]
    for (sc, factor, level), g in sw.groupby(["scenario", "factor", "level"], sort=False):
        j = g.merge(ref, on=keys, how="inner")
        for m in metrics:
            d = (j[m] - j[f"{m}_ref"]).to_numpy(float)
            lo, hi = bootstrap_ci(d)
            slo, shi = seed_ci(d, j.seed.to_numpy())
            rows.append(dict(scenario=sc, factor=factor, level=level, metric=m, n=len(j), delta=d.mean(),
                             delta_lo=lo, delta_hi=hi, delta_seed_lo=slo, delta_seed_hi=shi))
    return pd.DataFrame(rows)


def sweep(effects: pd.DataFrame, scenario: str, factor: str, metric: str) -> pd.DataFrame:
    """One factor's sweep including the reference point at its default level, sorted by level."""
    e = effects[(effects.scenario == scenario) & (effects.metric == metric)]
    ref = e[e.factor == "reference"].assign(level=str(REFERENCE[factor]))
    out = pd.concat([e[e.factor == factor], ref])
    out = out.assign(factor=factor)
    try:
        return out.assign(_k=out.level.astype(float)).sort_values("_k").drop(columns="_k")
    except ValueError:            # categorical levels (driver)
        return out.sort_values("level", key=lambda s: s != str(REFERENCE[factor]))


def independence(full: pd.DataFrame, split: pd.DataFrame, metrics=("stops", "travel_time", "fuel_g")) -> pd.DataFrame:
    """Do the test cars of one run change each other's results? (review fix F4)

    `full`: trips from runs with all 51 test cars; `split`: the same departures from runs with every other one
    (cars twice as far apart). Both hold baseline and reference rows. For each scenario and metric:
    - arm "baseline" / "reference": mean of (split - full) for the same trip;
    - arm "effect": mean of (split effect - full effect), the advised-minus-limit difference of a departure;
    each with the trip-level bootstrap and the seed-level t-interval."""
    keys = ["scenario", "seed", "depart"]
    j = full.merge(split, on=keys + ["factor"], suffixes=("_full", "_split"))
    rows = []
    for sc, g in j.groupby("scenario", sort=False):
        arms = {f: g[g.factor == f] for f in ("baseline", "reference")}
        e = arms["reference"].merge(arms["baseline"], on=keys, suffixes=("_adv", "_base"))
        for m in metrics:
            series = {f: (a[f"{m}_split"] - a[f"{m}_full"], a.seed) for f, a in arms.items()}
            eff = (e[f"{m}_split_adv"] - e[f"{m}_split_base"]) - (e[f"{m}_full_adv"] - e[f"{m}_full_base"])
            series["effect"] = (eff, e.seed)
            for arm, (d, seeds) in series.items():
                lo, hi = bootstrap_ci(d.to_numpy(float))
                slo, shi = seed_ci(d.to_numpy(float), seeds.to_numpy())
                rows.append(dict(scenario=sc, arm=arm, metric=m, n=len(d), delta=float(d.mean()),
                                 delta_lo=lo, delta_hi=hi, delta_seed_lo=slo, delta_seed_hi=shi))
    return pd.DataFrame(rows)


def heldout_cells(seeds=HELDOUT_SEEDS) -> list[Cell]:
    """ADR-0017: the drive-at-limit baseline, the reference (current horizon) and the candidate horizon, per
    corridor and held-out seed."""
    h = HORIZON_RULE["candidate"]
    cells = [c for name in SCENARIOS for seed in seeds for c in (
        Cell(name, "baseline", REFERENCE["demand"], seed, advised=False),
        Cell(name, "reference", "-", seed),
        Cell(name, "horizon", h, seed, horizon=h))]
    # p = 0.5 vs 0.85, actuated only: reported, never decides (ADR-0017)
    return cells + [Cell("actuated", "p_required", 0.5, seed, p_required=0.5) for seed in seeds]


def horizon_decision(trips: pd.DataFrame, rule: dict = HORIZON_RULE) -> dict:
    """Apply the pre-registered ADR-0017 rule to held-out trips (reference + candidate-horizon rows)."""
    vs = vs_reference(trips, metrics=("stops", "travel_time", "fuel_g", "broken_promises"))
    vs = vs[(vs.factor == "horizon") & (vs.level == str(rule["candidate"]))]
    ref = trips[trips.factor == "reference"].groupby("scenario")[["travel_time", "fuel_g"]].mean()
    out = {"rule": rule, "corridors": {}}
    for sc, g in vs.groupby("scenario", sort=False):
        r = g.set_index("metric")
        upper = lambda m: float(max(r.loc[m, "delta_hi"], r.loc[m, "delta_seed_hi"]))   # noqa: E731
        checks = {
            "fewer_stops": bool(r.loc["stops", "delta_hi"] < 0 and r.loc["stops", "delta_seed_hi"] < 0),
            "travel_time_ok": bool(upper("travel_time")
                                   < rule["max_travel_increase_pct"] / 100 * ref.loc[sc, "travel_time"]),
            "fuel_ok": bool(upper("fuel_g") < rule["max_fuel_increase_pct"] / 100 * ref.loc[sc, "fuel_g"]),
            "broken_promises_ok": bool(r.loc["broken_promises", "delta"] <= rule["max_broken_promise_increase"]),
        }
        out["corridors"][sc] = {"checks": checks, "passed": all(checks.values()),
                                "effects": r[["n", "delta", "delta_lo", "delta_hi", "delta_seed_lo",
                                              "delta_seed_hi"]].round(4).to_dict(orient="index"),
                                "current_travel_time": float(ref.loc[sc, "travel_time"]),
                                "current_fuel_g": float(ref.loc[sc, "fuel_g"])}
    out["adopt_candidate"] = bool(out["corridors"]) and all(c["passed"] for c in out["corridors"].values())
    return out
