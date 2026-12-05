"""Live signal state in the actuated forecaster (ADR-0009 and its F2 addendum): what it changes in one window."""
from pathlib import Path

from greenwave.scenario import load_scenario
from greenwave.signals.actuated import ActuatedForecaster
from greenwave.signals.fixed_time import MAIN_THROUGH
from greenwave.sim.history import SignalHistory

ROOT = Path(__file__).resolve().parents[1]
EARLY = [0.0, 2.0, 4.0, 6.0, 8.0, 10.0]          # seconds the green started before its nominal start


def _forecaster(live: bool):
    """J1 history: windows that started 0..10 s early (no cross traffic, so one demand bucket)."""
    sc = load_scenario(ROOT / "scenarios" / "corridor_actuated.yaml")
    ix = sc.intersections[0]
    C, g = sc.timing.cycle_s, ix.main_green_s
    green = {i.id: [] for i in sc.intersections}
    for k, e in enumerate(EARLY * 3):
        nominal = ix.offset_s + (k + 3) * C
        green[ix.id].append([nominal - e, nominal + g])
    hist = SignalHistory(green, {i.id: [] for i in sc.intersections}, {i.id: [] for i in sc.intersections}, {})
    return ActuatedForecaster(sc, hist, use_live_state=live), ix, C


def _next_window(fc, ix, t):
    return fc.green_windows(ix.id, MAIN_THROUGH, t, t + 200)[0]


def test_without_live_state_the_window_is_the_history_distribution():
    fc, ix, C = _forecaster(live=False)
    nominal = ix.offset_s + 10 * C
    fc.observe(nominal - 5, {}, {ix.id: False})                     # red now: ignored without live state
    w = _next_window(fc, ix, nominal - 5)
    assert w.start_min == nominal - 10 and w.start_max == nominal


def test_red_now_drops_starts_that_would_already_have_happened():
    fc, ix, C = _forecaster(live=True)
    nominal = ix.offset_s + 10 * C
    fc.observe(nominal - 5, {}, {ix.id: False})                     # still red 5 s before nominal
    w = _next_window(fc, ix, nominal - 5)
    assert w.start_min > nominal - 5 and w.start_max == nominal     # only the 0, 2 and 4 s early starts remain
    assert w.start_by(0.85) == nominal                             # so the reliable start moves later


def test_red_after_every_sampled_start_falls_back_to_now():
    fc, ix, C = _forecaster(live=True)
    nominal = ix.offset_s + 10 * C
    fc.observe(nominal + 1, {}, {ix.id: False})                     # later than any start in the history
    w = _next_window(fc, ix, nominal + 1)
    assert w.is_exact and w.start == nominal + 1


def test_observed_green_makes_the_window_exact():
    fc, ix, C = _forecaster(live=True)
    nominal = ix.offset_s + 10 * C
    fc.observe(nominal - 7, {}, {ix.id: True})                      # green seen starting 7 s early
    fc.observe(nominal - 5, {}, {ix.id: True})
    w = _next_window(fc, ix, nominal - 5)
    assert w.is_exact and w.start == nominal - 7 and w.end == nominal + ix.main_green_s
