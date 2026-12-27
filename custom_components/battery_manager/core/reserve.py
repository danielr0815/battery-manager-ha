"""SOC preservation with DC-first preparation across the available forecast.

Only energy beyond DC obligations and consumption uncertainty prepares headroom
for expected PV plus a bounded fraction of forecast uncertainty.
Necessary AC uses higher useful house demand first, and later times on ties.
Automatic support follows the same DC envelope, never an AC reference curve.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from functools import partial

from .dc_service import preserves_dc_service
from .joint_dispatch import ValidationBudget, uncertainty_failure
from .joint_dispatch import dispatch as joint_dispatch
from .market import slot_weights
from .model import (
    HourFlows,
    HourSlot,
    PlanInputs,
    RechargeSummary,
    ReserveDecision,
    ReserveDecisionReason,
    SystemConfig,
    Trajectory,
)
from .planning_control import check_cancelled
from .reserve_energy import ENERGY_EPSILON_WH, BatteryStep, dc_loads
from .reserve_energy import rail_available as can_supply_rail
from .reserve_schedule import (
    PreparationEnvelope,
    effective_market_weights,
    preparation_envelope,
)
from .reserve_sources import (
    SourceState,
    SourceStep,
    grid_dc,
    least_grid_source,
    market_sources,
    net_draw,
    phase_locks,
    source_choices,
    source_state,
    source_windows,
    valid_shift,
)
from .simulate import step_hour
from .simulation_steps import (
    SUPPORT_STEP_HOURS,
    aggregate_flows,
    split_slot,
    step_extra,
    step_feedin,
    with_served_feedin,
)
from .source_stability import smooth_sources
from .support import support_state
from .uncertainty import effective_uncertainty, reserve_preparation_scales

# A planning call probes many nearby load schedules. The cache expires with that
# call and cannot leak a source, forecast or cancellation context into the next.
MAX_CACHED_RESERVE_PROBES = 128
MAX_CACHED_BATTERY_STEPS = 8192
# Larger caches barely improved the measured hit rate. Retain only a few
# repeated physical passes, including the immutable config/slot identities.
MAX_CACHED_RESERVE_FLOWS = 4096
# Hourly allocation revisits roughly two horizons of steps. On the 64-slot
# benchmark, doubling this bound only saved another 27 of 3784 requests.
MAX_CACHED_HOURLY_FLOWS = 128
# The hourly benchmark revisits eleven partial slots. Only retain the latest
# aggregation for each, without pinning a full history of candidate results.
MAX_CACHED_HOURLY_AGGREGATES = 16


@dataclass(frozen=True)
class _PreparedReserve:
    steps: tuple[tuple[int, HourSlot, float, float], ...]
    budgets: tuple[BatteryStep, ...]
    nominal: tuple[BatteryStep, ...]
    priorities: tuple[float, ...]
    raw_weights: tuple[float | None, ...]
    full_coverage: tuple[bool, ...]
    weights: tuple[float, ...]
    envelope: PreparationEnvelope | None


@dataclass
class _RechargeState:
    reference: Trajectory
    reference_steps: tuple[SourceStep, ...]
    stress_reference: Trajectory
    stress_steps: tuple[SourceStep, ...]
    accepted: Trajectory
    accepted_steps: tuple[SourceStep, ...]
    stress: tuple[float, ...]
    budget: ValidationBudget


@dataclass
class _ReserveCache:
    flow_limit: int
    references: dict[int, object] = field(default_factory=dict)
    budgets: dict[
        tuple[int, int, float, float, float], tuple[HourSlot, BatteryStep]
    ] = field(default_factory=dict)
    variants: dict[tuple[int, bool, bool], SystemConfig] = field(default_factory=dict)
    trajectories: dict[tuple[object, ...], Trajectory] = field(default_factory=dict)
    expanded: dict[int, tuple[tuple[int, HourSlot, float], ...]] = field(
        default_factory=dict
    )
    market_weights: dict[
        tuple[int, int], tuple[tuple[float | None, ...], tuple[bool, ...]]
    ] = field(default_factory=dict)
    preparations: dict[tuple[object, ...], _PreparedReserve] = field(
        default_factory=dict
    )
    recharge: dict[tuple[object, ...], _RechargeState] = field(default_factory=dict)
    validation_budget: ValidationBudget = field(default_factory=ValidationBudget)
    recharge_inputs: PlanInputs | None = None
    recharge_config: SystemConfig | None = None
    flows: OrderedDict[tuple[object, ...], tuple[SystemConfig, HourSlot, HourFlows]] = (
        field(default_factory=OrderedDict)
    )
    aggregates: dict[int, tuple[HourSlot, tuple[HourFlows, ...], HourFlows]] = field(
        default_factory=dict
    )


_reserve_cache: ContextVar[_ReserveCache | None] = ContextVar(
    "reserve_cache", default=None
)
_counted_validation: ContextVar[ValidationBudget | None] = ContextVar(
    "counted_validation", default=None
)
_smooth_source_schedule: ContextVar[bool] = ContextVar(
    "smooth_source_schedule", default=True
)


@contextmanager
def source_schedule_mode(enabled: bool) -> Iterator[None]:
    """Load probes keep economic physics; smooth only the fully booked plan."""
    token = _smooth_source_schedule.set(enabled)
    try:
        yield
    finally:
        _smooth_source_schedule.reset(token)


@contextmanager
def reserve_planning_scope(
    config: SystemConfig | None = None, inputs: PlanInputs | None = None
) -> Iterator[None]:
    """Nested cascade planning shares the owner cache; errors always release it."""
    if _reserve_cache.get() is not None:
        yield
        return
    flow_limit = (
        MAX_CACHED_HOURLY_FLOWS
        if config is not None and not config.reserve.enabled
        else MAX_CACHED_RESERVE_FLOWS
    )
    token = _reserve_cache.set(_ReserveCache(flow_limit, recharge_inputs=inputs))
    try:
        yield
    finally:
        _reserve_cache.reset(token)


def _budget(
    config: SystemConfig, slot: HourSlot, extra: float, upper: float, feedin: float
) -> BatteryStep:
    cache = _reserve_cache.get()
    if cache is None:
        return BatteryStep.build(config, slot, extra, upper, feedin)
    # Retain identity-keyed immutable objects until the owning plan ends.
    cache.references[id(config)] = config
    key = id(config), id(slot), extra, upper, feedin
    entry = cache.budgets.get(key)
    if entry is None:
        result = BatteryStep.build(config, slot, extra, upper, feedin)
        if len(cache.budgets) >= MAX_CACHED_BATTERY_STEPS:
            del cache.budgets[next(iter(cache.budgets))]
        cache.budgets[key] = (slot, result)
        return result
    return entry[1]


def _step_hour(
    config: SystemConfig,
    soc_percent: float,
    slot: HourSlot,
    threshold_percent: float,
    extra_ac_wh: float = 0.0,
    dc24_from_grid: bool = False,
    dc48_support: bool = False,
    pv_scale: float = 1.0,
    feedin_wh: float = 0.0,
    *,
    inverter_limit_w: float | None = None,
) -> HourFlows:
    """Cache exact physics, before candidate-specific reserve annotations."""
    check_cancelled()
    cache = _reserve_cache.get()
    key = (
        id(config),
        id(slot),
        soc_percent,
        threshold_percent,
        extra_ac_wh,
        dc24_from_grid,
        dc48_support,
        pv_scale,
        feedin_wh,
        inverter_limit_w,
    )
    if cache is not None and (entry := cache.flows.get(key)) is not None:
        cache.flows.move_to_end(key)
        return entry[2]
    result = step_hour(
        config,
        soc_percent,
        slot,
        threshold_percent,
        extra_ac_wh,
        dc24_from_grid,
        dc48_support,
        pv_scale,
        feedin_wh,
        inverter_limit_w=inverter_limit_w,
    )
    if cache is not None:
        if len(cache.flows) >= cache.flow_limit:
            cache.flows.popitem(last=False)
        # The bounded entry owns the identities, preventing id reuse after
        # another candidate releases a temporary configuration or slot.
        cache.flows[key] = (config, slot, result)
    return result


def _aggregate_hourly(
    slot: HourSlot,
    parts: list[HourFlows],
    steps: tuple[tuple[HourSlot, float], ...],
) -> HourFlows:
    """Reuse only results of the very same ordered physical steps in this plan."""
    cache = _reserve_cache.get()
    if cache is None:
        return aggregate_flows(slot, parts, steps, coordinated=False)
    # Keep strong references to the original slot and its flows. Comparing
    # values instead could conflate two occurrences of the same autumn hour.
    previous = cache.aggregates.get(id(slot))
    if previous is not None and all(
        old is current for old, current in zip(previous[1], parts, strict=True)
    ):
        return previous[2]
    result = aggregate_flows(slot, parts, steps, coordinated=False)
    if previous is None and len(cache.aggregates) >= MAX_CACHED_HOURLY_AGGREGATES:
        del cache.aggregates[next(iter(cache.aggregates))]
    cache.aggregates[id(slot)] = slot, tuple(parts), result
    return result


def _probe_key(
    config: SystemConfig,
    inputs: PlanInputs,
    extra_ac: tuple[float, ...] | None,
    pv_scale: float | Sequence[float],
    feedin: tuple[float, ...] | None,
) -> tuple[object, ...]:
    return (
        id(config),
        id(inputs),
        extra_ac,
        pv_scale if isinstance(pv_scale, (int, float)) else tuple(pv_scale),
        feedin,
    )


def _steps(
    config: SystemConfig,
    inputs: PlanInputs,
    extra: tuple[float, ...] | None,
    pv_scale: float | Sequence[float] = 1.0,
):
    expanded = _expanded_slots(inputs.slots)
    nominal = isinstance(pv_scale, (int, float)) and pv_scale == 1.0
    by_step = nominal and any(slot.pv_segments for slot in inputs.slots)
    preparation_scale = (
        reserve_preparation_scales(config, inputs, expanded if by_step else None)
        if nominal
        else pv_scale
    )
    return [
        (
            i,
            small,
            step_extra(inputs.slots[i], small, extra[i] if extra else 0.0, ratio),
            preparation_scale
            if isinstance(preparation_scale, (int, float))
            else preparation_scale[j if by_step else i],
        )
        for j, (i, small, ratio) in enumerate(expanded)
    ]


def _expanded_slots(
    slots: tuple[HourSlot, ...],
) -> tuple[tuple[int, HourSlot, float], ...]:
    cache = _reserve_cache.get()
    if cache is not None and id(slots) in cache.expanded:
        return cache.expanded[id(slots)]
    result = tuple(
        (i, small, ratio)
        for i, slot in enumerate(slots)
        for small, ratio in split_slot(slot)
    )
    if cache is not None:
        cache.references[id(slots)] = slots
        if len(cache.expanded) >= MAX_CACHED_RESERVE_PROBES:
            del cache.expanded[next(iter(cache.expanded))]
        cache.expanded[id(slots)] = result
    return result


def _market_weights(
    inputs: PlanInputs,
    steps: list[tuple[int, HourSlot, float, float]],
    full_coverage: list[bool] | None = None,
) -> list[float | None]:
    """Load proposals change extra energy, never these slot/price boundaries."""
    cache = _reserve_cache.get()
    key = id(inputs.slots), id(inputs.market_prices)
    if cache is None:
        return slot_weights(
            tuple(step[1] for step in steps), inputs.market_prices, full_coverage
        )
    if key not in cache.market_weights:
        cache.references[id(inputs.slots)] = inputs.slots
        cache.references[id(inputs.market_prices)] = inputs.market_prices
        if len(cache.market_weights) >= MAX_CACHED_RESERVE_PROBES:
            del cache.market_weights[next(iter(cache.market_weights))]
        coverage: list[bool] = []
        weights = slot_weights(
            tuple(step[1] for step in steps), inputs.market_prices, coverage
        )
        cache.market_weights[key] = tuple(weights), tuple(coverage)
    # Priority fallbacks belong to the candidate, so expose no mutable cache.
    cached, covered = cache.market_weights[key]
    if full_coverage is not None:
        full_coverage.extend(covered)
    return list(cached)


def _slot_end(slot: HourSlot) -> datetime:
    """Add real elapsed time, including a repeated or skipped DST hour."""
    if slot.start.tzinfo is None:
        return slot.start + timedelta(hours=slot.duration)
    return (slot.start.astimezone(UTC) + timedelta(hours=slot.duration)).astimezone(
        slot.start.tzinfo
    )


def simulate_reserve(
    config: SystemConfig,
    inputs: PlanInputs,
    extra_ac: tuple[float, ...] | None,
    pv_scale: float | Sequence[float],
    feedin: tuple[float, ...] | None,
) -> Trajectory:
    """Reuse only identical immutable probes within the current planner call."""
    cache = _reserve_cache.get()
    if cache is None:
        return _simulate_reserve(config, inputs, extra_ac, pv_scale, feedin)
    cache.references[id(config)] = config
    cache.references[id(inputs)] = inputs
    key = (
        *_probe_key(config, inputs, extra_ac, pv_scale, feedin),
        _smooth_source_schedule.get(),
    )
    result = cache.trajectories.get(key)
    if result is None:
        result = _simulate_reserve(config, inputs, extra_ac, pv_scale, feedin)
        if len(cache.trajectories) >= MAX_CACHED_RESERVE_PROBES:
            del cache.trajectories[next(iter(cache.trajectories))]
        cache.trajectories[key] = result
    return result


def _simulate_reserve(
    config: SystemConfig,
    inputs: PlanInputs,
    extra_ac: tuple[float, ...] | None,
    pv_scale: float | Sequence[float],
    feedin: tuple[float, ...] | None,
) -> Trajectory:
    if (
        inputs.consumption_uncertainty is not None
        and isinstance(pv_scale, (int, float))
        and pv_scale == 1.0
    ):
        return _simulate_recharge(config, inputs, extra_ac, feedin)
    traces: dict[int, tuple[SourceStep, ...]] = {}
    reference = _simulate_reserve_reference(
        config, inputs, extra_ac, pv_scale, feedin, traces=traces
    )
    result = _apply_dc_market(
        config, inputs, extra_ac, pv_scale, feedin, reference, traces
    )
    if (
        not _smooth_source_schedule.get()
        or inputs.soc_coordinate is not None
        and inputs.soc_coordinate.holds_optional_discharge
    ):
        # No joint search can allocate battery entitlements while the coordinate
        # is quarantined. The physical source/protection/PV policy remains live.
        return result
    reference_steps = traces[id(result.flows)]
    active_cache = _reserve_cache.get()
    validation_budget = (
        active_cache.validation_budget if active_cache else ValidationBudget()
    )

    def evaluate(
        proposal: tuple[HourFlows, ...],
    ) -> tuple[Trajectory, tuple[SourceStep, ...]]:
        trial_traces: dict[int, tuple[SourceStep, ...]] = {}
        validation_budget.record()
        trial = _simulate_reserve_policy(
            config,
            inputs,
            extra_ac,
            pv_scale,
            feedin,
            fixed_sources=tuple(source_state(f) for f in proposal),
            fixed_limits=tuple(f.inverter_limit_w for f in proposal),
            traces=trial_traces,
        )
        return trial, trial_traces[id(trial.flows)]

    stress, _, _ = effective_uncertainty(
        inputs, config.control.predrain_pv_confidence, config.control.upper_pv_reserve
    )
    stressed_reference: Trajectory | None = None
    stressed_reference_steps: tuple[SourceStep, ...] = ()

    def uncertainty_proof(
        trial: Trajectory, trial_steps: Sequence[SourceStep]
    ) -> str | None:
        nonlocal stressed_reference, stressed_reference_steps
        if not any(scale < 1 - ENERGY_EPSILON_WH for scale in stress):
            return None
        if stressed_reference is None:
            validation_budget.record()
            stress_reference_trace: dict[int, tuple[SourceStep, ...]] = {}
            stressed_reference = _simulate_reserve_policy(
                config,
                inputs,
                extra_ac,
                stress,
                feedin,
                fixed_sources=tuple(source_state(s.flow) for s in reference_steps),
                fixed_limits=tuple(s.flow.inverter_limit_w for s in reference_steps),
                traces=stress_reference_trace,
            )
            stressed_reference_steps = stress_reference_trace[
                id(stressed_reference.flows)
            ]
        validation_budget.record()
        stress_trial_trace: dict[int, tuple[SourceStep, ...]] = {}
        stressed_trial = _simulate_reserve_policy(
            config,
            inputs,
            extra_ac,
            stress,
            feedin,
            fixed_sources=tuple(source_state(s.flow) for s in trial_steps),
            fixed_limits=tuple(s.flow.inverter_limit_w for s in trial_steps),
            traces=stress_trial_trace,
        )
        return uncertainty_failure(
            config,
            stressed_reference,
            stressed_trial,
            stressed_reference_steps,
            stress_trial_trace[id(stressed_trial.flows)],
        )

    return joint_dispatch(
        config,
        result,
        reference_steps,
        inputs.market_prices,
        evaluate,
        uncertainty_proof,
        validation_budget,
        2 if any(scale < 1 - ENERGY_EPSILON_WH for scale in stress) else 1,
        1 if any(scale < 1 - ENERGY_EPSILON_WH for scale in stress) else 0,
    )


def _same_recharge_inputs(left: PlanInputs, right: PlanInputs) -> bool:
    """Datetime equality collapses a repeated local DST hour; compare instants."""

    def instants(value: PlanInputs) -> tuple[tuple[float, float], ...]:
        snapshot = value.consumption_uncertainty
        return (
            tuple(
                (part.start.timestamp(), part.end.timestamp())
                for part in snapshot.intervals
            )
            if snapshot is not None
            else ()
        )

    return (
        left.start_soc_percent == right.start_soc_percent
        and len(left.slots) == len(right.slots)
        and all(
            (
                replace(a, load_prefixes=(), feedin_segments=())
                if a.load_prefixes or a.feedin_segments
                else a
            )
            == b
            for a, b in zip(left.slots, right.slots, strict=True)
        )
        and tuple(slot.start.timestamp() for slot in left.slots)
        == tuple(slot.start.timestamp() for slot in right.slots)
        and left.recharge_required_ac_wh == right.recharge_required_ac_wh
        and left.soc_coordinate == right.soc_coordinate
        and left.psu_delivery == right.psu_delivery
        and left.psu48_supply == right.psu48_supply
        and left.supply_estimate == right.supply_estimate
        and left.consumption_uncertainty == right.consumption_uncertainty
        and instants(left) == instants(right)
    )


def _recharge_key(
    config: SystemConfig, inputs: PlanInputs, feedin: tuple[float, ...] | None
) -> tuple[object, ...]:
    return ("full_horizon_recharge",)


def _simulate_recharge(
    config: SystemConfig,
    inputs: PlanInputs,
    extra_ac: tuple[float, ...] | None,
    feedin: tuple[float, ...] | None,
) -> Trajectory:
    from .recharge import certify, preserves_certificates

    if (
        inputs.soc_coordinate is not None
        and inputs.soc_coordinate.holds_optional_discharge
    ):
        # Even a complete uncertainty ledger cannot turn quarantined SOC into
        # new repayment certificates. Keep physical service and independent PV
        # selection, without entering certification or publishing its budget.
        return _simulate_reserve(
            config, replace(inputs, consumption_uncertainty=None), extra_ac, 1.0, feedin
        )
    if (
        config.feedin.enabled
        and config.feedin.max_w > ENERGY_EPSILON_WH
        and config.feedin.manual_w is not None
        and config.feedin.manual_w > ENERGY_EPSILON_WH
    ):
        # Manual export owns PV before any new repayment promise. Until its
        # actual curve belongs to the frozen proof, use the complete existing
        # reserve policy with that curve, not limits frozen without export.
        legacy = _simulate_reserve(
            config, replace(inputs, consumption_uncertainty=None), extra_ac, 1.0, feedin
        )
        assert legacy.reserve_decision is not None
        return replace(
            legacy,
            reserve_decision=replace(
                legacy.reserve_decision,
                recharge=RechargeSummary(
                    status="manual_feed_in",
                    rejection_reasons=("manual_feed_in",),
                ),
            ),
        )
    cache = _reserve_cache.get()
    if cache is None:
        with reserve_planning_scope():
            return _simulate_recharge(config, inputs, extra_ac, feedin)
    owner = cache.recharge_inputs
    if owner is None:
        cache.recharge_inputs = inputs
    elif not _same_recharge_inputs(inputs, owner):
        # Aux/horizon counterfactuals retain the established legacy entitlement.
        # They cannot mint a second long-window credit from a shortened ledger.
        return _simulate_reserve(
            config, replace(inputs, consumption_uncertainty=None), extra_ac, 1.0, feedin
        )
    original_config = cache.recharge_config
    if original_config is None:
        cache.recharge_config = config
    elif any(
        getattr(config, name) != getattr(original_config, name)
        for name in (
            "battery",
            "charger",
            "inverter",
            "support",
            "pv",
            "control",
            "reserve",
        )
    ):
        return _simulate_reserve(
            config, replace(inputs, consumption_uncertainty=None), extra_ac, 1.0, feedin
        )
    # Feed-in and optional consumers may use the frozen permission, never
    # construct a new externally financed reference or a fresh search budget.
    key = _recharge_key(config, inputs, None)
    state = cache.recharge.get(key)
    required = inputs.recharge_required_ac_wh or None
    if state is None:
        budget = cache.validation_budget
        stress, _, _ = effective_uncertainty(
            inputs,
            config.control.predrain_pv_confidence,
            config.control.upper_pv_reserve,
        )
        stressed = any(scale < 1 - ENERGY_EPSILON_WH for scale in stress)

        def evaluate(proposal: tuple[HourFlows, ...] | None, pessimistic: bool):
            budget.record()
            traces: dict[int, tuple[SourceStep, ...]] = {}
            trial = _simulate_reserve_policy(
                config,
                inputs,
                required,
                stress if pessimistic else 1.0,
                None,
                fixed_sources=tuple(source_state(f) for f in proposal)
                if proposal
                else None,
                fixed_limits=tuple(f.inverter_limit_w for f in proposal)
                if proposal
                else None,
                traces=traces,
            )
            return trial, traces[id(trial.flows)]

        # Keep the established, fully guarded AC/DC reference even when no
        # additional long-window entitlement can be proved.
        reference_traces: dict[int, tuple[SourceStep, ...]] = {}
        from .joint_dispatch import MAX_JOINT_VALIDATIONS

        if budget.used > MAX_JOINT_VALIDATIONS - 8:
            return _simulate_reserve(
                config,
                replace(inputs, consumption_uncertainty=None),
                extra_ac,
                1.0,
                feedin,
            )
        counter_token = _counted_validation.set(budget)
        try:
            reference = _simulate_reserve_reference(
                config, inputs, required, 1.0, None, traces=reference_traces
            )
            reference = _apply_dc_market(
                config, inputs, required, 1.0, None, reference, reference_traces
            )
        finally:
            _counted_validation.reset(counter_token)
        steps = reference_traces[id(reference.flows)]
        stress_reference, stress_steps = (
            evaluate(tuple(s.flow for s in steps), True)
            if stressed
            else (reference, steps)
        )
        assert inputs.consumption_uncertainty is not None
        accepted, accepted_steps, certified_summary = certify(
            config,
            reference,
            steps,
            stress_reference,
            stress_steps,
            inputs.consumption_uncertainty,
            evaluate,
            budget,
            stressed,
        )
        assert accepted.reserve_decision is not None
        first = accepted_steps[0].flow if accepted_steps else None
        optional = (
            max(0.0, first.battery_discharge_wh - steps[0].flow.battery_discharge_wh)
            if first and first.inverter_limit_w
            else 0.0
        )
        floor = max(
            0.0, inputs.start_soc_percent - config.battery.soc_percent(optional)
        )
        accepted = replace(
            accepted,
            reserve_decision=replace(
                accepted.reserve_decision,
                recharge=certified_summary,
                inverter_limit_w=first.inverter_limit_w if first else 0.0,
                headroom_wh=reference.reserve_decision.headroom_wh + optional
                if reference.reserve_decision
                else optional,
                live_ac_floor_percent=max(
                    0.0,
                    floor
                    - max(
                        config.control.soc_buffer_percent,
                        config.control.hysteresis_percent,
                    ),
                )
                if optional > ENERGY_EPSILON_WH
                else reference.reserve_decision.live_ac_floor_percent
                if reference.reserve_decision
                else 100.0,
            ),
        )
        state = _RechargeState(
            reference,
            steps,
            stress_reference,
            stress_steps,
            accepted,
            accepted_steps,
            tuple(stress),
            budget,
        )
        cache.references[id(inputs)] = inputs
        cache.references[id(config)] = config
        cache.recharge[key] = state
    booked, booked_steps = state.accepted, state.accepted_steps
    if (
        feedin is not None
        or (extra_ac is not None and extra_ac != required)
        or any(slot.load_prefixes for slot in inputs.slots)
    ):
        # A certificate indexes the original physical steps. A new endpoint
        # inside a five-minute step cannot spend that frozen entitlement.
        if len(_expanded_slots(inputs.slots)) != len(state.accepted_steps):
            return simulate_fixed_dispatch(
                config, inputs, extra_ac, state.accepted, feedin
            )
        if not _smooth_source_schedule.get():
            return simulate_fixed_dispatch(
                config, inputs, extra_ac, state.accepted, feedin
            )
        booked_traces: dict[int, tuple[SourceStep, ...]] = {}
        booked = _simulate_reserve_policy(
            config,
            inputs,
            extra_ac,
            1.0,
            feedin,
            fixed_sources=tuple(source_state(s.flow) for s in state.accepted_steps),
            fixed_limits=tuple(s.flow.inverter_limit_w for s in state.accepted_steps),
            traces=booked_traces,
        )
        booked_steps = booked_traces[id(booked.flows)]
        assert booked.reserve_decision is not None
        booked = replace(
            booked,
            reserve_decision=replace(
                booked.reserve_decision,
                recharge=state.accepted.reserve_decision.recharge
                if state.accepted.reserve_decision
                else None,
            ),
        )
    if not _smooth_source_schedule.get():
        return booked
    actual_extra = extra_ac if extra_ac is not None else required
    summary = (
        state.accepted.reserve_decision.recharge
        if state.accepted.reserve_decision
        else None
    )
    assert summary is not None
    stress_required = any(scale < 1 - ENERGY_EPSILON_WH for scale in state.stress)

    def evaluate_joint(proposal: tuple[HourFlows, ...]):
        state.budget.record()
        traces: dict[int, tuple[SourceStep, ...]] = {}
        trial = _simulate_reserve_policy(
            config,
            inputs,
            actual_extra,
            1.0,
            feedin,
            fixed_sources=tuple(source_state(f) for f in proposal),
            fixed_limits=tuple(f.inverter_limit_w for f in proposal),
            traces=traces,
        )
        return trial, traces[id(trial.flows)]

    def validate_joint(
        trial: Trajectory, trial_steps: Sequence[SourceStep]
    ) -> str | None:
        if not preserves_certificates(trial_steps, summary.certificates):
            return "recharge_certificate"
        return _recharge_failure(
            config,
            inputs,
            state,
            trial,
            trial_steps,
            actual_extra,
            feedin,
        )

    result = joint_dispatch(
        config,
        booked,
        booked_steps,
        inputs.market_prices,
        evaluate_joint,
        validate_joint,
        state.budget,
        2 if stress_required else 1,
    )
    assert result.reserve_decision is not None
    return replace(
        result,
        reserve_decision=replace(
            result.reserve_decision,
            recharge=replace(summary, validations=state.budget.used),
        ),
    )


def _recharge_failure(
    config: SystemConfig,
    inputs: PlanInputs,
    state: _RechargeState,
    trial: Trajectory,
    steps: Sequence[SourceStep],
    extra_ac: tuple[float, ...] | None,
    feedin: tuple[float, ...] | None,
) -> str | None:
    from .joint_dispatch import MAX_JOINT_VALIDATIONS
    from .recharge import anchor_failure, preserves_certificates

    summary = (
        state.accepted.reserve_decision.recharge
        if state.accepted.reserve_decision
        else None
    )
    assert summary is not None and inputs.consumption_uncertainty is not None
    if not preserves_certificates(steps, summary.certificates):
        return "recharge_certificate"
    stressed = any(scale < 1 - ENERGY_EPSILON_WH for scale in state.stress)
    if state.budget.used + int(stressed) > MAX_JOINT_VALIDATIONS:
        return "search_limit"
    stressed_trial, stressed_steps = trial, steps
    if stressed:
        state.budget.record()
        traces: dict[int, tuple[SourceStep, ...]] = {}
        stressed_trial = _simulate_reserve_policy(
            config,
            inputs,
            extra_ac,
            state.stress,
            feedin,
            fixed_sources=tuple(source_state(s.flow) for s in steps),
            fixed_limits=tuple(s.flow.inverter_limit_w for s in steps),
            traces=traces,
        )
        stressed_steps = traces[id(stressed_trial.flows)]
    general_failure = uncertainty_failure(
        config,
        state.stress_reference,
        stressed_trial,
        state.stress_steps,
        stressed_steps,
    )
    if general_failure is not None:
        return general_failure
    for certificate in summary.certificates:
        start = next(
            i
            for i, step in enumerate(steps)
            if step.slot.start.timestamp() == certificate.start.timestamp()
        )
        from .recharge import step_end

        anchor = next(
            i
            for i, step in enumerate(state.reference_steps)
            if step_end(step).timestamp() == certificate.anchor.timestamp()
        )
        failure = anchor_failure(
            config,
            state.reference,
            trial,
            state.reference_steps,
            steps,
            start,
            anchor,
            inputs.consumption_uncertainty,
            summary.certificates,
        )
        if failure is None:
            failure = anchor_failure(
                config,
                state.stress_reference,
                stressed_trial,
                state.stress_steps,
                stressed_steps,
                start,
                anchor,
                inputs.consumption_uncertainty,
                summary.certificates,
            )
        if failure is not None:
            return failure
    return None


def recharge_preserved(
    config: SystemConfig,
    inputs: PlanInputs,
    reference: Trajectory,
    trial: Trajectory,
    *,
    evaluation_inputs: PlanInputs | None = None,
) -> bool:
    """Optional loads receive a fixed-dispatch proof, never a fresh DC search."""
    if reference is trial and evaluation_inputs is None:
        return True
    if not reference.reserve_decision or not reference.reserve_decision.recharge:
        return True
    if reference.reserve_decision.recharge.status == "manual_feed_in":
        # This diagnostic marks the unchanged legacy path, which creates no
        # frozen repayment reference or new credit for optional callers.
        return True
    cache = _reserve_cache.get()
    if cache is None:
        return False
    owner = cache.recharge_inputs
    original_config = cache.recharge_config
    if owner is None or not _same_recharge_inputs(inputs, owner):
        return False
    if original_config is not None and any(
        getattr(config, name) != getattr(original_config, name)
        for name in (
            "battery",
            "charger",
            "inverter",
            "support",
            "pv",
            "control",
            "reserve",
        )
    ):
        return False
    # Feed-in candidates retain the original no-feed-in reference.
    state = cache.recharge.get(_recharge_key(config, inputs, None))
    if state is None:
        return False
    actual_inputs = evaluation_inputs if evaluation_inputs is not None else inputs
    if len(actual_inputs.slots) != len(owner.slots) or len(trial.flows) != len(
        owner.slots
    ):
        return False
    if any(
        slot.ac_wh < original.ac_wh - ENERGY_EPSILON_WH
        for original, slot in zip(owner.slots, actual_inputs.slots, strict=True)
    ):
        return False
    # An appliance may add measured AC demand, never substitute PV, DC,
    # interval boundaries or uncertainty to create a different proof ledger.
    unchanged_house = replace(
        actual_inputs,
        slots=tuple(
            replace(
                slot,
                ac_wh=original.ac_wh,
                appliance_prefixes=original.appliance_prefixes,
            )
            for original, slot in zip(owner.slots, actual_inputs.slots, strict=True)
        ),
    )
    if not _same_recharge_inputs(unchanged_house, owner) or len(
        _expanded_slots(actual_inputs.slots)
    ) != len(state.accepted_steps):
        return False
    sources: list[SourceState] = []
    limits: list[float] = []
    for slot, flow in zip(actual_inputs.slots, trial.flows, strict=True):
        for small, _ in split_slot(slot):
            interval = next(
                (
                    part
                    for part in flow.switching_schedule
                    if part.start.timestamp()
                    <= small.start.timestamp()
                    < part.end.timestamp()
                ),
                None,
            )
            sources.append(
                (interval.support_dc24, interval.support_dc48)
                if interval
                else source_state(flow)
            )
            limits.append(
                config.inverter.max_power_w
                if (interval.inverter_on if interval else flow.inverter_on)
                else 0.0
            )
    traces: dict[int, tuple[SourceStep, ...]] = {}
    extra = tuple(flow.extra_ac_wh for flow in trial.flows)
    feedin = tuple(flow.feedin_wh for flow in trial.flows)
    actual_inputs = with_served_feedin(actual_inputs, trial, feedin)
    # Rebuild trace using the booked sources; no source economics or search.
    from .joint_dispatch import MAX_JOINT_VALIDATIONS

    if state.budget.used >= MAX_JOINT_VALIDATIONS:
        return False
    state.budget.record()
    physical = _simulate_reserve_policy(
        config,
        actual_inputs,
        extra,
        1.0,
        feedin,
        fixed_sources=tuple(sources),
        fixed_limits=tuple(limits),
        traces=traces,
    )
    return (
        _recharge_failure(
            config,
            actual_inputs,
            state,
            physical,
            traces[id(physical.flows)],
            extra,
            feedin,
        )
        is None
    )


def simulate_reserve_variant(
    config: SystemConfig,
    inputs: PlanInputs,
    extra_ac: tuple[float, ...] | None,
    pv_scale: float | Sequence[float],
    feedin: tuple[float, ...] | None,
    *,
    allow_ac: bool = True,
    ac_margin_wh: float = 0.0,
) -> Trajectory:
    """Offline AC hypotheses retain exactly the production DC postprocessing."""
    traces: dict[int, tuple[SourceStep, ...]] = {}
    reference = _simulate_reserve_policy(
        config,
        inputs,
        extra_ac,
        pv_scale,
        feedin,
        allow_ac=allow_ac,
        ac_margin_wh=ac_margin_wh,
        traces=traces,
    )
    return _apply_dc_market(
        config,
        inputs,
        extra_ac,
        pv_scale,
        feedin,
        reference,
        traces,
        allow_ac=allow_ac,
        ac_margin_wh=ac_margin_wh,
    )


def simulate_fixed_dispatch(
    config: SystemConfig,
    inputs: PlanInputs,
    extra_ac: tuple[float, ...] | None,
    reference: Trajectory,
    feedin: tuple[float, ...] | None = None,
    pv_scale: float | Sequence[float] = 1.0,
) -> Trajectory:
    """Counterfactual loads keep accepted subhour actuations, without a search.

    The usual protection pass can still switch a source on. An appliance cannot
    finance its own permission by silently redistributing the published energy.
    """
    inputs = with_served_feedin(inputs, reference, feedin)
    if extra_ac and any(flow.load_prefixes for flow in reference.flows):
        # Offline callers may supply a published trajectory plus its original
        # input grid. Never move a booked prefix back to an hourly average.
        inputs = replace(
            inputs,
            slots=tuple(
                replace(slot, load_prefixes=flow.load_prefixes)
                if flow.load_prefixes
                and abs(extra_ac[i] - flow.extra_ac_wh) < ENERGY_EPSILON_WH
                else slot
                for i, (slot, flow) in enumerate(
                    zip(inputs.slots, reference.flows, strict=True)
                )
            ),
        )
    sources: list[SourceState] = []
    limits: list[float] = []
    for slot, flow in zip(inputs.slots, reference.flows, strict=True):
        for small, _ in split_slot(slot):
            at = small.start.timestamp()
            interval = next(
                (
                    interval
                    for interval in flow.switching_schedule
                    if interval.start.timestamp() <= at < interval.end.timestamp()
                ),
                None,
            )
            sources.append(
                (interval.support_dc24, interval.support_dc48)
                if interval
                else source_state(flow)
            )
            limits.append(
                config.inverter.max_power_w
                if (interval.inverter_on if interval else flow.inverter_on)
                else 0.0
            )
    with source_schedule_mode(False):
        result = _simulate_reserve_policy(
            config,
            inputs,
            extra_ac,
            pv_scale,
            feedin,
            fixed_sources=tuple(sources),
            fixed_limits=tuple(limits),
        )
    if (
        reference.reserve_decision is not None
        and result.reserve_decision is not None
        and not (
            inputs.soc_coordinate is not None
            and inputs.soc_coordinate.holds_optional_discharge
        )
    ):
        result = replace(
            result,
            reserve_decision=replace(
                result.reserve_decision, recharge=reference.reserve_decision.recharge
            ),
        )
    return result


def _apply_dc_market(
    config: SystemConfig,
    inputs: PlanInputs,
    extra_ac: tuple[float, ...] | None,
    pv_scale: float | Sequence[float],
    feedin: tuple[float, ...] | None,
    reference: Trajectory,
    traces: dict[int, tuple[SourceStep, ...]],
    *,
    allow_ac: bool = True,
    ac_margin_wh: float = 0.0,
) -> Trajectory:
    """One budget contract for planner candidates, comparisons and replay."""
    if (
        inputs.soc_coordinate is not None
        and inputs.soc_coordinate.holds_optional_discharge
    ):
        return reference
    steps = traces[id(reference.flows)]
    weights = effective_market_weights(
        _market_weights(inputs, _steps(config, inputs, extra_ac, pv_scale))
    )
    states = market_sources(config, steps, weights)
    result = reference
    accepted_states = [source_state(s.flow) for s in steps]
    for window in source_windows(steps):
        proposed = list(accepted_states)
        for index in window:
            proposed[index] = states[index]
        if proposed == accepted_states:
            continue
        counted = _counted_validation.get()
        if counted is not None and counted.used >= 31:
            # Leave one pass for the fixed stressed reference. An unsearched
            # legacy market alternative cannot spend the shared 32nd proof.
            break
        trial = _simulate_reserve_policy(
            config,
            inputs,
            extra_ac,
            pv_scale,
            feedin,
            allow_ac=allow_ac,
            ac_margin_wh=ac_margin_wh,
            fixed_sources=tuple(proposed),
            fixed_limits=tuple(s.flow.inverter_limit_w for s in steps),
            traces=traces,
        )
        trial_steps = traces[id(trial.flows)]
        phase_correction = any(
            locked and not active and before and not after
            for index in window
            for locked, active, before, after in zip(
                phase_locks(config, steps[index].slot),
                (config.support.dc24_active, config.support.dc48_active),
                source_state(steps[index].flow),
                source_state(trial_steps[index].flow),
                strict=True,
            )
        )
        if valid_shift(
            config, steps, trial_steps, weights, allow_phase_tradeoff=phase_correction
        ):
            result = trial
            accepted_states = [source_state(s.flow) for s in traces[id(trial.flows)]]
    # Rearrange whole source combinations only inside equal-price input slots.
    # Validate once for the entire candidate, never once per short ON island.
    if result is not reference and _smooth_source_schedule.get():
        current_steps = traces[id(result.flows)]
        smoothed = smooth_sources(
            config, current_steps, tuple(accepted_states), weights, inputs.market_prices
        )
        counted = _counted_validation.get()
        if smoothed != tuple(accepted_states) and (
            counted is None or counted.used < 31
        ):
            trial = _simulate_reserve_policy(
                config,
                inputs,
                extra_ac,
                pv_scale,
                feedin,
                allow_ac=allow_ac,
                ac_margin_wh=ac_margin_wh,
                fixed_sources=smoothed,
                fixed_limits=tuple(s.flow.inverter_limit_w for s in steps),
                traces=traces,
            )
            trial_steps = traces[id(trial.flows)]
            if valid_shift(config, current_steps, trial_steps, weights) and valid_shift(
                config, steps, trial_steps, weights, allow_phase_tradeoff=True
            ):
                result = trial
    decision = reference.reserve_decision
    assert decision is not None
    accepted = traces[id(result.flows)]
    shifted = sum(
        max(0.0, net_draw(b.flow) - net_draw(a.flow))
        for a, b in zip(steps, accepted, strict=True)
    )
    reason = decision.reason
    if (
        shifted > ENERGY_EPSILON_WH
        and accepted
        and net_draw(accepted[0].flow) > net_draw(steps[0].flow) + ENERGY_EPSILON_WH
    ):
        reason = "dc_market_supply"
    # DC placement cannot loosen the live AC permission from the reference.
    return replace(
        result,
        reserve_decision=replace(
            decision,
            reason=reason,
            dc_budget_wh=sum(
                net_draw(s.flow) for s in steps if not s.flow.inverter_limit_w
            ),
            dc_shifted_wh=shifted,
            market_dc24_target=(
                accepted[0].flow.support_dc24
                if accepted
                and accepted[0].flow.support_dc24 != steps[0].flow.support_dc24
                else None
            ),
        ),
    )


def _simulate_reserve_reference(
    config: SystemConfig,
    inputs: PlanInputs,
    extra_ac: tuple[float, ...] | None,
    pv_scale: float | Sequence[float],
    feedin: tuple[float, ...] | None,
    *,
    traces: dict[int, tuple[SourceStep, ...]],
) -> Trajectory:
    """AC timing may cost efficiency, but cannot purchase later DC support.

    Preparation can be physically safe yet buy back DC energy later.
    Compare the entire candidate against the same sources/loads with no AC
    discharge. If it buys additional DC supply, keep
    that DC-only plan until a new forecast makes AC affordable. This bounded
    fallback deliberately favours DC over optional AC headroom.
    """
    candidate = _simulate_reserve_policy(
        config, inputs, extra_ac, pv_scale, feedin, traces=traces
    )
    dc_import = sum(grid_dc(config, f) for f in candidate.flows)
    unserved = sum(f.unserved_dc_wh for f in candidate.flows)
    if dc_import + unserved > ENERGY_EPSILON_WH and any(
        f.inverter_output_wh > ENERGY_EPSILON_WH for f in candidate.flows
    ):
        reference = _simulate_reserve_policy(
            config, inputs, extra_ac, pv_scale, feedin, allow_ac=False, traces=traces
        )
        reference_dc = sum(grid_dc(config, f) for f in reference.flows)
        # Complete ON/OFF quanta can move one source-transfer boundary. Do
        # not discard useful AC (and export the same PV) over that rounding
        # effect. Additional sustained DC support remains disallowed.
        transfer_quantum = (
            max(slot.dc_wh / slot.duration for slot in inputs.slots)
            * SUPPORT_STEP_HOURS
            / min(config.support.psu24_eta, config.support.psu48_eta)
        )
        if (
            dc_import > reference_dc + transfer_quantum + ENERGY_EPSILON_WH
            or not preserves_dc_service(candidate, baseline=reference)
        ):
            # Keep useful AC with at most one retry. The soft solar target
            # must not purchase DC merely to hold energy already released for
            # headroom: limit economic holding after AC instead. Nominal DC
            # obligations, consumption uncertainty and physical protection
            # remain independent and the same final DC-cost guard still applies.
            retained = max(0.0, dc_import - reference_dc) + unserved
            reduced = _simulate_reserve_policy(
                config,
                inputs,
                extra_ac,
                pv_scale,
                feedin,
                traces=traces,
                ac_margin_wh=(
                    retained + ENERGY_EPSILON_WH
                    if config.reserve.soft_soc_ceiling_percent is None
                    else 0.0
                ),
                dc_hold_margin_wh=(
                    retained + ENERGY_EPSILON_WH
                    if config.reserve.soft_soc_ceiling_percent is not None
                    else 0.0
                ),
            )
            reduced_dc = sum(grid_dc(config, f) for f in reduced.flows)
            if config.reserve.soft_soc_ceiling_percent is not None and (
                reduced_dc > reference_dc + transfer_quantum + ENERGY_EPSILON_WH
                or not preserves_dc_service(reduced, baseline=reference)
            ):
                # Economic holding cannot cure an actual source/protection
                # boundary. Retain the residual DC shortfall before AC, as in
                # the existing policy. At most one correction of each kind.
                residual = max(0.0, reduced_dc - reference_dc) + sum(
                    f.unserved_dc_wh for f in reduced.flows
                )
                reduced = _simulate_reserve_policy(
                    config,
                    inputs,
                    extra_ac,
                    pv_scale,
                    feedin,
                    traces=traces,
                    ac_margin_wh=residual + ENERGY_EPSILON_WH,
                    dc_hold_margin_wh=retained + ENERGY_EPSILON_WH,
                )
                reduced_dc = sum(grid_dc(config, f) for f in reduced.flows)
            if (
                reduced_dc <= reference_dc + transfer_quantum + ENERGY_EPSILON_WH
                and preserves_dc_service(reduced, baseline=reference)
            ):
                return reduced
            assert reference.reserve_decision is not None
            return replace(
                reference,
                reserve_decision=replace(
                    reference.reserve_decision, reason="dc_priority"
                ),
            )
    return candidate


def _prepare_reserve(
    config: SystemConfig,
    inputs: PlanInputs,
    extra_ac: tuple[float, ...] | None,
    pv_scale: float | Sequence[float],
    feedin: tuple[float, ...] | None,
) -> _PreparedReserve:
    """Share preparation work across AC-off, margin and DC-market retries.

    A cached envelope alone still rebuilt every step, physical budget and
    priority list. These immutable inputs have the same lifetime and key.
    """
    check_cancelled()
    cache = _reserve_cache.get()
    key = _probe_key(config, inputs, extra_ac, pv_scale, feedin)
    if cache is not None and key in cache.preparations:
        return cache.preparations[key]
    steps = _steps(config, inputs, extra_ac, pv_scale)
    # Operator 2026-10-05: retain stored energy unless the expected forecast
    # needs space, with only bounded insurance from the upper spread. Never
    # require the complete P90 or legacy +20% horizon. Explicit offline scenarios
    # still use their own physics for both preparation and execution.
    budgets = [
        _budget(
            config,
            slot,
            extra,
            scale,
            step_feedin(inputs.slots[i], slot, feedin[i]) if feedin else 0.0,
        )
        for i, slot, extra, scale in steps
    ]
    nominal_budgets = [
        _budget(
            config,
            slot,
            extra,
            pv_scale if isinstance(pv_scale, (int, float)) else pv_scale[i],
            step_feedin(inputs.slots[i], slot, feedin[i]) if feedin else 0.0,
        )
        for i, slot, extra, _ in steps
    ]
    # Group equal demand densities despite harmless division roundoff. PV
    # already serving the house is not a useful battery discharge opportunity.
    priorities = [
        round(
            min(config.inverter.max_power_w, max(0.0, -budget.balance) / slot.duration),
            6,
        )
        for budget, (_, slot, _, _) in zip(nominal_budgets, steps, strict=True)
    ]
    battery, support = config.battery, config.support
    dc_uncertainty_wh = battery.energy_wh(config.control.soc_buffer_percent)
    protection_floor = battery.energy_wh(
        max(
            battery.soc_min_percent,
            config.control.support_dc24_activate_soc if support.dc24_available else 0,
            config.control.support_dc48_activate_soc if support.dc48_available else 0,
        )
    )
    full_coverage: list[bool] = []
    raw_weights = _market_weights(inputs, steps, full_coverage)
    weights = effective_market_weights(raw_weights)
    envelope = (
        preparation_envelope(
            budgets,
            nominal_budgets,
            priorities,
            protection_floor,
            battery.energy_wh(inputs.start_soc_percent),
            weights,
            soft_maximum=(
                battery.energy_wh(config.reserve.soft_soc_ceiling_percent)
                if config.reserve.soft_soc_ceiling_percent is not None
                else None
            ),
            dc_uncertainty_wh=dc_uncertainty_wh,
        )
        if steps
        else None
    )
    prepared = _PreparedReserve(
        tuple(steps),
        tuple(budgets),
        tuple(nominal_budgets),
        tuple(priorities),
        tuple(raw_weights),
        tuple(full_coverage),
        tuple(weights),
        envelope,
    )
    if cache is not None:
        cache.references[id(config)] = config
        cache.references[id(inputs)] = inputs
        if len(cache.preparations) >= MAX_CACHED_RESERVE_PROBES:
            del cache.preparations[next(iter(cache.preparations))]
        cache.preparations[key] = prepared
    return prepared


def _joint_choices(
    config: SystemConfig,
    soc: float,
    slot: HourSlot,
    extra: float,
    scale: float,
    export: float,
    required: SourceState,
    reference: HourFlows,
) -> tuple[HourFlows, ...]:
    """Four INV-off source combinations and one both-off INV-max choice."""
    candidates = list(
        source_choices(
            config,
            required,
            partial(
                _step_hour,
                config,
                soc,
                slot,
                100,
                extra,
                pv_scale=scale,
                feedin_wh=export,
            ),
        )
    )
    if not any(required):
        candidates.append(
            replace(
                _step_hour(
                    config,
                    soc,
                    slot,
                    config.control.inverter_min_soc_percent,
                    extra,
                    pv_scale=scale,
                    feedin_wh=export,
                    inverter_limit_w=config.inverter.max_power_w,
                ),
                inverter_limit_w=config.inverter.max_power_w,
            )
        )
    locks = phase_locks(config, slot)
    active = source_state(reference)
    result = tuple(
        f
        for f in candidates
        if (
            f.psu48_battery_charge_wh
            <= reference.psu48_battery_charge_wh + ENERGY_EPSILON_WH
            and f.unserved_dc_wh <= reference.unserved_dc_wh + ENERGY_EPSILON_WH
            and all(
                not locked or chosen == actual
                for locked, chosen, actual in zip(
                    locks, source_state(f), active, strict=True
                )
            )
        )
    )
    return result or (reference,)


def _simulate_reserve_policy(
    config: SystemConfig,
    inputs: PlanInputs,
    extra_ac: tuple[float, ...] | None,
    pv_scale: float | Sequence[float],
    feedin: tuple[float, ...] | None,
    *,
    allow_ac: bool = True,
    ac_margin_wh: float = 0.0,
    dc_hold_margin_wh: float = 0.0,
    fixed_sources: tuple[SourceState, ...] | None = None,
    fixed_limits: tuple[float, ...] | None = None,
    traces: dict[int, tuple[SourceStep, ...]] | None = None,
) -> Trajectory:
    """Execute source protection and the shared forecast preparation envelope."""
    counted = _counted_validation.get()
    if counted is not None:
        counted.record()
    prepared = _prepare_reserve(config, inputs, extra_ac, pv_scale, feedin)
    steps, budgets, nominal_budgets, priorities = (
        prepared.steps,
        prepared.budgets,
        prepared.nominal,
        prepared.priorities,
    )
    battery, support = config.battery, config.support
    # The learned planning buffer protects forecast error in addition to the
    # nominal DC obligation. It limits optional AC, without moving physical
    # PSU activation thresholds or forcing a fixed night SOC / grid recharge.
    dc_uncertainty_wh = battery.energy_wh(config.control.soc_buffer_percent)
    soc = inputs.start_soc_percent
    # Economic holding must not become a protection latch on the next plan.
    # Only an active source below its recovery threshold retains that latch.
    protect24 = support.dc24_active and soc < config.control.support_dc24_recovery_soc
    protect48 = support.dc48_active and soc < config.control.support_dc48_recovery_soc
    buckets: list[list[HourFlows]] = [[] for _ in inputs.slots]
    cache = _reserve_cache.get()
    variants: dict[tuple[int, bool, bool], SystemConfig] = (
        cache.variants if cache is not None else {}
    )
    raw_weights, weights = prepared.raw_weights, prepared.weights
    partial_prices = any(
        p > 0 and not complete
        for p, complete in zip(priorities, prepared.full_coverage, strict=True)
    )
    coordinate_hold = (
        inputs.soc_coordinate is not None
        and inputs.soc_coordinate.holds_optional_discharge
    )
    allow_ac = allow_ac and not coordinate_hold
    market_active = allow_ac and any(weight > 1 for weight in weights)
    dc_market_active = any(weight > 1 for weight in weights)
    ranking_reason = (
        "load_priority_no_prices"
        if not any(
            w is not None for p, w in zip(priorities, raw_weights, strict=True) if p > 0
        )
        else "weighted_partial"
        if partial_prices and any(weight > 1 for weight in weights)
        else "weighted"
        if any(weight > 1 for weight in weights)
        else "load_priority_partial"
        if partial_prices
        else "load_priority_flat"
    )
    # One horizon prevents a simulated midnight from introducing a PV deadline
    # after the preceding evening's better AC opportunities have been discarded.
    envelope = prepared.envelope
    decision: ReserveDecision | None = None
    future_ac_wh = 0.0
    future_demand_w = 0.0
    before_recharge = True
    used_ac = False
    source_steps: list[SourceStep] = []
    previous_sources = (support.dc24_active, support.dc48_active)
    for j, (i, slot, extra, _) in enumerate(steps):
        assert envelope is not None
        following_ceiling = envelope.ac_ceiling[j]
        following_dc_ceiling = envelope.dc_ceiling[j]
        following_minimum = envelope.dc_minimum[j]
        scale = pv_scale if isinstance(pv_scale, (int, float)) else pv_scale[i]
        _, rail = dc_loads(config, slot)
        rail_available = can_supply_rail(config, slot, rail)
        active48 = (
            previous_sources[1]
            if support.adaptive_voltage_gate
            else support.dc48_active
        )
        key = id(config), rail_available, active48
        if key not in variants:
            variants[key] = replace(
                config,
                support=replace(
                    support,
                    gate_soc_percent=support.gate_soc_percent
                    if support.adaptive_voltage_gate
                    else None,
                    dc24_available=rail_available,
                    dc48_active=active48,
                ),
            )
        effective = variants[key]
        source = effective.support
        export = step_feedin(inputs.slots[i], slot, feedin[i]) if feedin else 0.0
        natural = _step_hour(
            effective, soc, slot, 100, extra, pv_scale=scale, feedin_wh=export
        )
        pv_recovery = natural.battery_charge_wh >= natural.battery_discharge_wh and (
            natural.battery_charge_wh > 0
        )
        protect24, protect48 = support_state(
            effective, soc, protect24, protect48, pv_recovery
        )
        dc24, dc48 = protect24, protect48
        protected = (
            _step_hour(effective, soc, slot, 100, extra, dc24, dc48, scale, export)
            if dc24 or dc48
            else natural
        )
        protect24, protect48 = support_state(
            effective,
            min(soc, protected.soc_end_percent),
            protect24,
            protect48,
            pv_recovery,
        )
        dc24, dc48 = protect24, protect48
        # Operator 2026-09-28: preserve DC energy too when it is not needed
        # for forecast headroom. Protection thresholds are a last resort, not
        # an economic discharge target. Never credit unknown PSU output.
        holding = False
        held: HourFlows | None = None
        if natural.battery_discharge_wh > natural.battery_charge_wh + ENERGY_EPSILON_WH:
            held = (
                protected
                if (source.dc24_available, source.dc48_available)
                == (protected.support_dc24, protected.support_dc48)
                else _step_hour(
                    effective,
                    soc,
                    slot,
                    100,
                    extra,
                    source.dc24_available,
                    source.dc48_available,
                    scale,
                    export,
                )
            )
            if (
                battery.energy_wh(held.soc_end_percent)
                <= following_dc_ceiling + ENERGY_EPSILON_WH
                # At the battery ceiling, capped end SOC can hide extra spill.
                # Never buy rail energy that displaces usable PV in this step.
                and held.grid_export_wh <= natural.grid_export_wh + ENERGY_EPSILON_WH
            ):
                # Repay the measured extra DC purchase by foregoing optional
                # holding, never by weakening source protection. Once repaid,
                # normal energy preservation resumes. A complete source step
                # can overshoot by one transfer quantum, which the final
                # DC-cost comparison already accounts for.
                saving = grid_dc(effective, held) - grid_dc(effective, protected)
                if (
                    used_ac
                    and dc_hold_margin_wh > ENERGY_EPSILON_WH
                    and saving > ENERGY_EPSILON_WH
                ):
                    dc_hold_margin_wh = max(0.0, dc_hold_margin_wh - saving)
                else:
                    # A new economic start must clear a stored-energy band.
                    # Native DC consumption creates this small extra headroom;
                    # no ON hold may displace PV, and protection remains above.
                    # F-DC-SOURCE-BLOCKS R1: every forecast restart needs the
                    # same headroom as a real start, avoiding five-minute
                    # charge/discharge chatter later in the trajectory.
                    start_margin = battery.energy_wh(
                        config.reserve.dc_start_margin_percent
                    )
                    may_start = (
                        battery.energy_wh(held.soc_end_percent)
                        <= following_dc_ceiling - start_margin + ENERGY_EPSILON_WH
                    )
                    dc24 = dc24 or (
                        source.dc24_available and (previous_sources[0] or may_start)
                    )
                    dc48 = dc48 or (
                        source.dc48_available and (previous_sources[1] or may_start)
                    )
                    holding = dc24 or dc48
        required_sources = (
            protect24 or source.dc24_forced_on,
            protect48 or source.dc48_forced_on,
        )
        choose_sources = partial(
            source_choices,
            effective,
            required_sources,
            partial(
                _step_hour,
                effective,
                soc,
                slot,
                100,
                extra,
                pv_scale=scale,
                feedin_wh=export,
            ),
        )
        pv_surplus = slot.pv_wh * scale > slot.ac_wh + extra + ENERGY_EPSILON_WH
        # Fixed-source market trials only validate physics; their alternatives
        # are never allocated again. PV selection is already fixed as well.
        choices = choose_sources() if pv_surplus and fixed_sources is None else ()
        if fixed_sources is not None:
            dc24 = fixed_sources[j][0] or required_sources[0]
            dc48 = fixed_sources[j][1] or required_sources[1]
        elif coordinate_hold:
            # The coordinate increase cannot finance a cheaper battery phase.
            # Essential DC remains served, including unavoidable battery draw
            # when no physically compatible PSU can replace it. Zero-draw PV
            # alternatives win on actual grid cost, independently of SOC budget.
            held_choices = (protected, *choose_sources())
            best = min(
                (
                    candidate
                    for candidate in held_choices
                    if candidate.unserved_dc_wh
                    <= protected.unserved_dc_wh + ENERGY_EPSILON_WH
                ),
                key=lambda candidate: (
                    round(net_draw(candidate), 6),
                    round(candidate.grid_import_wh, 6),
                    sum(source_state(candidate)),
                ),
            )
            dc24, dc48 = source_state(best)
            holding = dc24 or dc48
        elif pv_surplus:
            source_baseline = _step_hour(
                effective, soc, slot, 100, extra, dc24, dc48, scale, export
            )
            best_source = least_grid_source(
                source_baseline,
                choices,
                (False, False) if pv_recovery else previous_sources,
            )
            dc24, dc48 = source_state(best_source)
        pv = slot.pv_wh * scale
        if scale > 1:
            pv = min(pv, config.pv.peak_power_w * slot.duration)
        useful_ac = slot.ac_wh + extra > pv + ENERGY_EPSILON_WH
        ac_budget = (
            max(
                0.0,
                battery.energy_wh(natural.soc_end_percent)
                - max(
                    following_ceiling + ac_margin_wh,
                    following_minimum + dc_uncertainty_wh,
                    budgets[j].inverter_floor,
                ),
            )
            if useful_ac and not (dc24 or dc48)
            else 0.0
        )
        # F-BINARY-INVERTER: budget complete ON steps at the forecast load,
        # including standby, rather than holding the inverter at a tiny limit.
        # ESS still follows demand when its maximum power is permitted.
        required_ac = min(
            config.inverter.max_power_w * slot.duration,
            max(0.0, slot.ac_wh + extra - pv)
            + config.inverter.standby_power_w * slot.duration,
        )
        available_ac = ac_budget * battery.eta_discharge * config.inverter.eta
        limit = (
            config.inverter.max_power_w
            if allow_ac
            and ac_budget > ENERGY_EPSILON_WH
            and available_ac + ENERGY_EPSILON_WH >= required_ac
            else 0.0
        )
        if fixed_limits is not None:
            limit = (
                fixed_limits[j] if not (dc24 or dc48) and not coordinate_hold else 0.0
            )
        if (
            not source.adaptive_voltage_gate
            and not limit
            and (dc24, dc48)
            == (
                protected.support_dc24,
                protected.support_dc48,
            )
        ):
            flow = protected
        elif (
            not limit
            and held is not None
            and (dc24, dc48) == (held.support_dc24, held.support_dc48)
        ):
            # Identical immutable source/energy probe already computed for
            # economic holding. Reuse physics, never a different SOC or limit.
            flow = held
        else:
            flow = _step_hour(
                effective,
                soc,
                slot,
                config.control.inverter_min_soc_percent if limit else 100,
                extra,
                dc24,
                dc48,
                scale,
                export,
                inverter_limit_w=limit,
            )
        # Unusual configured thresholds must receive the same look-ahead
        # protection as the coordinated legacy simulator, even after AC use.
        protect24, protect48 = support_state(
            effective, min(soc, flow.soc_end_percent), protect24, protect48, pv_recovery
        )
        next24, next48 = dc24 or protect24, dc48 or protect48
        if (next24, next48) != (dc24, dc48):
            dc24, dc48 = next24, next48
            limit = 0.0
            flow = (
                held
                if held is not None
                and (dc24, dc48) == (held.support_dc24, held.support_dc48)
                else _step_hour(
                    effective, soc, slot, 100, extra, dc24, dc48, scale, export
                )
            )
        dc24, dc48 = flow.support_dc24, flow.support_dc48
        # Measured loads can replace an actual scheduled AC allocation, not
        # energy that will only arrive with the next solar recharge. Export
        # preparation and DC obligations remain bounded by the same envelope.
        before_recharge = (
            before_recharge
            and natural.battery_charge_wh
            <= natural.battery_discharge_wh + ENERGY_EPSILON_WH
        )
        if (
            market_active
            and j > 0
            and before_recharge
            and flow.inverter_output_wh > ENERGY_EPSILON_WH
        ):
            future_ac_wh += flow.inverter_output_wh / (
                battery.eta_discharge * config.inverter.eta
            )
            current_weight, future_weight = weights[0], weights[j]
            required_demand = priorities[j] * future_weight / current_weight
            future_demand_w = max(future_demand_w, required_demand)
        if decision is None:
            reason: ReserveDecisionReason = "no_preparation_needed"
            if (dc24 and source.dc24_forced_on) or (dc48 and source.dc48_forced_on):
                reason = "manual_support"
            elif protect24 or protect48:
                reason = "dc_support_protection"
            elif coordinate_hold:
                reason = "soc_coordinate_hold"
            elif holding and (dc24 or dc48):
                reason = "dc_reserve_holding"
            elif pv_recovery and not (dc24 or dc48) and slot.dc_wh > ENERGY_EPSILON_WH:
                reason = "dc_pv_supply"
            elif limit:
                reason = "pv_headroom_preparation"
            elif not useful_ac:
                reason = "no_ac_demand"
            decision = ReserveDecision(
                preparation_horizon_end=_slot_end(steps[-1][1]),
                inverter_limit_w=limit,
                headroom_wh=max(
                    0.0,
                    battery.energy_wh(natural.soc_end_percent)
                    - max(
                        following_ceiling + ac_margin_wh,
                        following_minimum + dc_uncertainty_wh,
                        budgets[j].inverter_floor,
                    ),
                ),
                unavoidable_export_wh=envelope.unavoidable_export_wh,
                market_ranking_reason=ranking_reason,
                reason=reason,
                live_ac_floor_percent=battery.soc_percent(
                    max(
                        (following_ceiling if market_active else following_dc_ceiling)
                        + ac_margin_wh,
                        following_minimum,
                        budgets[j].inverter_floor,
                    )
                    + nominal_budgets[j].dc
                ),
            )
        used_ac |= flow.inverter_output_wh > ENERGY_EPSILON_WH
        flow = replace(
            flow,
            reserve_preparation_start=slot.start
            if flow.inverter_output_wh > ENERGY_EPSILON_WH
            else None,
            inverter_start=flow.inverter_on,
            inverter_limit_w=limit,
            reserve_ceiling_percent=battery.soc_percent(following_ceiling),
            # Both paths use the physical preparation envelope, never an old
            # historical hold SOC or a new fixed night reserve.
            reserve_dc_ceiling_percent=battery.soc_percent(following_dc_ceiling),
            support_dc24_start=dc24,
            support_dc48_start=dc48,
            support_mode="dc48"
            if dc48
            else "dc24"
            if dc24
            else "battery"
            if flow.inverter_on
            else "reserve",
        )
        source_steps.append(
            SourceStep(
                slot,
                flow,
                choices or (flow,),
                battery.soc_percent(following_minimum + dc_uncertainty_wh),
                choose_sources
                if dc_market_active and not choices and fixed_sources is None
                else None,
                partial(
                    _joint_choices,
                    effective,
                    soc,
                    slot,
                    extra,
                    scale,
                    export,
                    required_sources,
                    flow,
                )
                if _smooth_source_schedule.get()
                else None,
            )
        )
        previous_sources = (dc24, dc48)
        buckets[i].append(flow)
        soc = flow.soc_end_percent
    if decision is not None and future_ac_wh > ENERGY_EPSILON_WH:
        assert envelope is not None
        decision = replace(
            decision,
            live_ac_override_demand_w=future_demand_w,
            live_ac_override_floor_percent=battery.soc_percent(
                max(
                    battery.energy_wh(inputs.start_soc_percent) - future_ac_wh,
                    max(
                        envelope.dc_ceiling[0],
                        envelope.dc_minimum[0],
                        budgets[0].inverter_floor,
                    )
                    + nominal_budgets[0].dc,
                )
            ),
        )
    flows: list[HourFlows] = []
    dispatch: list[tuple[tuple[HourSlot, HourFlows, float], ...]] = []
    for slot, parts in zip(inputs.slots, buckets, strict=True):
        pieces = split_slot(slot)
        if (
            inputs.psu48_supply is not None or inputs.supply_estimate is not None
        ) and pv_scale == 1.0:
            dispatch.append(
                tuple(
                    (small, part, part.inverter_limit_w)
                    for (small, _), part in zip(pieces, parts, strict=True)
                )
            )
        flows.append(
            replace(
                aggregate_flows(slot, parts, pieces),
                reserve_preparation_start=next(
                    (
                        part.reserve_preparation_start
                        for part in parts
                        if part.reserve_preparation_start is not None
                    ),
                    None,
                ),
            )
        )
    if not allow_ac and decision is not None:
        decision = replace(decision, headroom_wh=0.0, live_ac_floor_percent=100.0)
    if decision is None:
        decision = ReserveDecision(inputs.now, 0.0, 0.0, 0.0, "no_preparation_needed")
    result = Trajectory(
        tuple(flows),
        sum(flow.grid_import_wh for flow in flows),
        sum(flow.grid_export_wh for flow in flows),
        soc,
        reserve_decision=decision,
        _dispatch=tuple(dispatch),
    )
    if traces is not None:
        traces[id(result.flows)] = tuple(source_steps)
    return result
