"""Advisory controller: turns plans into advice and decides when to re-plan (ADR-0007).

Re-plan only when needed:
  1. no plan yet,
  2. a signal was passed (the horizon slides forward),
  3. the current advice no longer achieves the planned outcome from the vehicle's actual state
     (a signal planned as green is now predicted red), i.e. loss of alignment. With the re-plan-aware planner
     (ADR-0018) the check follows the planned speed of each segment, not one constant speed; with
     alignment="next" (ADR-0020) it checks the next signal only.
Otherwise the advice is kept, even if a marginally better band appears; stable advice beats optimal-but-twitchy.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .optimizer.band import BandConfig, Plan, SignalAhead, compute_plan, evaluate_profile, evaluate_speed
from .energy import Powertrain
from .optimizer.cost import CostWeights
from .signals.base import SignalForecaster
from .traffic.queue import QueueModel
from .vehicle import VehicleParams


@dataclass
class AdviceRecord:
    t: float
    x: float
    v: float
    reason: str
    band: tuple[float, float] | None
    advised: tuple[float, float] | None
    target: float
    explanation: str
    expected: dict[str, bool]       # signal_id -> planned green


@dataclass
class AdvisoryController:
    stop_lines: list[tuple[str, float]]     # (signal_id, x) in travel order
    forecaster: SignalForecaster
    cfg: BandConfig
    veh: VehicleParams
    weights: CostWeights
    queue: QueueModel | None = None
    powertrain: Powertrain | None = None     # enables the energy term (M3); None = energy-blind (M1-M2)
    plan: Plan | None = None
    expected: dict[str, bool] = field(default_factory=dict)
    first_ahead: str | None = None
    target: float = 0.0
    profile: tuple[float, ...] = ()          # planned speed per segment (re-plan planner); () = target throughout
    log: list[AdviceRecord] = field(default_factory=list)
    first_plan: Plan | None = None

    def signals_ahead(self, x: float) -> list[SignalAhead]:
        return [SignalAhead(sid, sx - x) for sid, sx in self.stop_lines if sx - x > 0.5]

    def tick(self, t: float, x: float, v: float) -> float:
        ahead = self.signals_ahead(x)
        if not ahead:
            if self.first_ahead is not None:
                self.first_ahead = None
                self.target = self.cfg.v_max
                self.log.append(AdviceRecord(t, x, v, "past last signal", None, None, self.target,
                                             "No signals ahead: drive at the speed limit.", {}))
            return self.target

        reason = self._replan_reason(t, x, v, ahead)
        if reason:
            self.plan = compute_plan(t, v, ahead, self.forecaster, self.cfg, self.veh, self.weights, self.queue,
                                     self.powertrain)
            if self.first_plan is None:
                self.first_plan = self.plan
            b = self.plan.best
            self.target = b.target
            self.profile = b.centre.speeds
            self.expected = {o.signal_id: o.green for o in b.centre.outcomes}
            self.first_ahead = ahead[0].signal_id
            self.log.append(AdviceRecord(t, x, v, reason, (b.v_lo, b.v_hi), b.advised, b.target,
                                         self.plan.explanation, dict(self.expected)))
        return self.target

    def _replan_reason(self, t: float, x: float, v: float, ahead: list[SignalAhead]) -> str | None:
        if self.plan is None:
            return "initial"
        if ahead[0].signal_id != self.first_ahead:
            return "signal passed"
        sigs = tuple(s for s in ahead[: self.cfg.horizon] if s.signal_id in self.expected)
        if self.profile and self.cfg.alignment == "next":
            # Re-plan planner (ADR-0020): only the next segment's speed is ever driven and the rest is planned
            # again at the next signal, so only the next signal's outcome is checked. Later segments are timed
            # without margins; a driver a little off the plan would otherwise trigger a re-plan every few seconds.
            sigs = sigs[:1]
        # Alignment only needs the green/red outcome, not energy: evaluate without the powertrain (cheaper).
        if self.profile and sigs:
            now = evaluate_profile(self.profile[: len(sigs)], t, v, sigs, self.forecaster, self.cfg, self.veh,
                                   self.weights, self.queue)
        else:
            now = evaluate_speed(self.target, t, v, sigs, self.forecaster, self.cfg, self.veh, self.weights,
                                 self.queue)
        for o in now.outcomes:
            if self.expected.get(o.signal_id) and not o.green:
                return f"lost alignment at {o.signal_id}"
        return None
