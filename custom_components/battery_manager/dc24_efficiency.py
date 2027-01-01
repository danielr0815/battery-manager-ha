"""Compare direct and AC-coupled DC/DC supply at a 24 V load point."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from .const import (
    CONF_AC_LOAD_ENTITY,
    CONF_DC24_MEASURE_EFFICIENCY,
    CONF_DC_LOAD_ENTITY,
    CONF_DCDC_SWITCH,
    CONF_EXPORT_METER_ENTITY,
    CONF_FEEDIN_BATTERY_POWER_ENTITY,
    CONF_SOC_EXPECTATION_GRID_POWER_ENTITY,
    CONF_SUPPORT_DC24_OUTPUT_POWER_ENTITY,
    CONF_SUPPORT_DC24_POWER_ENTITY,
    CONF_SUPPORT_DC24_SWITCH,
    DISPLAY_POWER_SOURCES,
    LIVE_AC_POWER_KEYS,
    OPERATION_POWER_SOURCES,
    SUPPORT_POWER_ENTITY_KEYS,
)
from .grid_setpoint import signed_watts

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator
    from .core.model import SystemConfig

_PSU_METERS = (CONF_SUPPORT_DC24_POWER_ENTITY, CONF_SUPPORT_DC24_OUTPUT_POWER_ENTITY)
_DCDC_METERS = ("dcdc_input_power_entity", "dcdc_output_power_entity")
EFFICIENCY_METER_KEYS = (*_PSU_METERS, *_DCDC_METERS)
_POWER_ROLES = {
    *SUPPORT_POWER_ENTITY_KEYS,
    *DISPLAY_POWER_SOURCES,
    *LIVE_AC_POWER_KEYS,
    *OPERATION_POWER_SOURCES,
    CONF_AC_LOAD_ENTITY,
    CONF_DC_LOAD_ENTITY,
    CONF_EXPORT_METER_ENTITY,
    CONF_FEEDIN_BATTERY_POWER_ENTITY,
    CONF_SOC_EXPECTATION_GRID_POWER_ENTITY,
    "dc24_live_pv_entity",
    "dc24_live_battery_entity",
    "dc24_live_qualified_import_entity",
}
_MAX_METER_AGE = 60
_MAX_PAIR_SKEW = 15
_MAX_POINT_AGE = 24 * 3600
_MAX_POINTS = 16
_MIN_POINT_W = 5.0
_MIN_POINT_ETA = 0.30
_MAX_DCDC_ETA = 0.95
_MIN_AC_SAVING_W = 2.0


@dataclass(frozen=True)
class _Meter:
    watts: float
    reported: float


@dataclass(frozen=True)
class _LoadPoint:
    output_w: float
    eta: float
    reported: float


def _comparable(watts: float, point: _LoadPoint) -> bool:
    return abs(watts - point.output_w) <= max(5.0, watts * 0.10)


@dataclass(frozen=True)
class EfficiencyComparison:
    """Reserve and economic costs for the active 24 V load."""

    required_w: float
    load_w: float
    planned_load_w: float
    planned_dcdc_eta: float
    planned_dcdc_eta_source: str
    comparison_load_w: float
    load_source: str
    psu24_eta: float
    psu24_eta_source: str
    dcdc_eta: float
    dcdc_eta_source: str
    charger_eta: float
    psu24_ac_w: float
    dcdc_ac_w: float
    dcdc_input_w: float
    psu24_loss_w: float
    dcdc_loss_w: float
    charger_loss_w: float
    ac_saving_w: float
    allow_converter: bool
    legacy: bool

    def diagnostic(self) -> dict[str, Any]:
        return asdict(self)


class Dc24Efficiency:
    """Keep live efficiency observations in memory for the current bindings."""

    def __init__(self) -> None:
        self._binding: tuple[Any, ...] | None = None
        self._bound_since = float("-inf")
        self._last_evaluated = float("-inf")
        self._points: dict[bool, list[_LoadPoint]] = {True: [], False: []}

    def _sync_scope(
        self, owner: BatteryManagerCoordinator, now: float
    ) -> tuple[bool, tuple[str | None, str | None], tuple[str | None, ...]]:
        cfg = owner.raw_config
        enabled = cfg.get(CONF_DC24_MEASURE_EFFICIENCY) is True
        actors = cfg.get(CONF_SUPPORT_DC24_SWITCH), cfg.get(CONF_DCDC_SWITCH)
        bindings = tuple(
            owner.rail_feedback.binding(actor) if actor else None for actor in actors
        )
        counts = Counter(
            entity for key in _POWER_ROLES if isinstance(entity := cfg.get(key), str)
        )
        meter_bindings = tuple(
            entity
            if isinstance(entity := cfg.get(key), str) and counts[entity] == 1
            else None
            for key in EFFICIENCY_METER_KEYS
        )
        fingerprint = enabled, actors, bindings, meter_bindings
        if self._binding != fingerprint or now < self._last_evaluated:
            if self._binding is not None:
                # The new scope needs its own meter reports.
                self._bound_since = now
            self._binding = fingerprint
            self._points = {True: [], False: []}
        self._last_evaluated = now
        return enabled, actors, meter_bindings

    def output_floor(
        self, owner: BatteryManagerCoordinator, now: float, psu: bool
    ) -> float | None:
        """Return the contribution of one confirmed source as a rail load floor."""
        enabled, actors, meter_bindings = self._sync_scope(owner, now)
        actor = actors[0 if psu else 1]
        if not actor or actors[0] == actors[1] or (not psu and not enabled):
            return None
        # A confirmed ON can still deliver power during its own booked OFF.
        report = owner.rail_feedback.report(actor)
        if report is None or not report[0]:
            return None
        since = max(self._bound_since, report[2].timestamp())
        meter = _meter(owner, meter_bindings[1 if psu else 3], now, since)
        return meter.watts if meter is not None else None

    def evaluate(
        self,
        owner: BatteryManagerCoordinator,
        config: SystemConfig,
        now: float,
        source: bool | None,
        planned_w: float,
    ) -> EfficiencyComparison:
        """Use converter-input W for the plan, and a confirmed exclusive source."""
        enabled, actors, meter_bindings = self._sync_scope(owner, now)
        for points in self._points.values():
            points[:] = [
                point for point in points if now - point.reported <= _MAX_POINT_AGE
            ]

        support = config.support
        planned_rail_w = planned_w * support.dcdc_eta
        comparison_load_w = planned_rail_w
        load_source = "plan"
        if source is not None and (source or enabled):
            reports = tuple(
                owner.rail_feedback.report(actor) if actor else None for actor in actors
            )
            psu_report, dcdc_report = reports
            if (
                psu_report is not None
                and dcdc_report is not None
                and (psu_report[0], dcdc_report[0]) == (source, not source)
            ):
                since = max(
                    self._bound_since,
                    psu_report[2].timestamp(),
                    dcdc_report[2].timestamp(),
                )
                input_entity, output_entity = (
                    meter_bindings[:2] if source else meter_bindings[2:]
                )
                input_meter = _meter(owner, input_entity, now, since)
                output_meter = _meter(owner, output_entity, now, since)
                label = "psu24" if source else "dcdc"
                if output_meter is not None:
                    comparison_load_w = output_meter.watts
                    load_source = f"{label}_output"
                elif input_meter is not None:
                    eta = support.psu24_eta if source else support.dcdc_eta
                    comparison_load_w = input_meter.watts * eta
                    load_source = f"{label}_estimated_output"
                if enabled:
                    self._record(source, input_meter, output_meter)

        psu_eta, psu_provenance = self._eta(True, comparison_load_w, support.psu24_eta)
        dcdc_eta, dcdc_provenance = self._eta(
            False, comparison_load_w, support.dcdc_eta
        )
        legacy = (
            psu_provenance == dcdc_provenance == "configured"
            and psu_eta == dcdc_eta == 1.0
        )
        dcdc_eta = min(dcdc_eta, _MAX_DCDC_ETA)
        charger_eta = config.charger.eta
        psu_ac_w = comparison_load_w / psu_eta
        dcdc_input_w = comparison_load_w / dcdc_eta
        # The charger is already active. Its marginal AC intake excludes standby.
        dcdc_ac_w = dcdc_input_w / charger_eta
        saving = psu_ac_w - dcdc_ac_w
        planned_eta, planned_provenance = self._eta(
            False, planned_rail_w, support.dcdc_eta
        )
        # A low reading cannot reduce the reserve for the plan's own load point.
        planned_eta = min(planned_eta, _MAX_DCDC_ETA)
        planned_requirement = planned_rail_w / planned_eta
        return EfficiencyComparison(
            required_w=max(planned_w, planned_requirement, dcdc_input_w),
            load_w=max(planned_rail_w, comparison_load_w),
            planned_load_w=planned_rail_w,
            planned_dcdc_eta=planned_eta,
            planned_dcdc_eta_source=planned_provenance,
            comparison_load_w=comparison_load_w,
            load_source=load_source,
            psu24_eta=psu_eta,
            psu24_eta_source=psu_provenance,
            dcdc_eta=dcdc_eta,
            dcdc_eta_source=dcdc_provenance,
            charger_eta=charger_eta,
            psu24_ac_w=psu_ac_w,
            dcdc_ac_w=dcdc_ac_w,
            dcdc_input_w=dcdc_input_w,
            psu24_loss_w=psu_ac_w - comparison_load_w,
            dcdc_loss_w=dcdc_input_w - comparison_load_w,
            charger_loss_w=dcdc_ac_w - dcdc_input_w,
            ac_saving_w=saving,
            allow_converter=legacy or saving >= _MIN_AC_SAVING_W,
            legacy=legacy,
        )

    def _record(
        self, source: bool, input_meter: _Meter | None, output_meter: _Meter | None
    ) -> None:
        if (
            input_meter is None
            or output_meter is None
            or output_meter.watts < _MIN_POINT_W
            or input_meter.watts < output_meter.watts
            or abs(input_meter.reported - output_meter.reported) > _MAX_PAIR_SKEW
        ):
            return
        eta = output_meter.watts / input_meter.watts
        if eta < _MIN_POINT_ETA:
            return
        point = _LoadPoint(
            output_meter.watts,
            eta,
            min(input_meter.reported, output_meter.reported),
        )
        points = self._points[source]
        comparable = [old for old in points if _comparable(point.output_w, old)]
        if all(old.reported < point.reported for old in comparable):
            points[:] = [
                *(old for old in points if old not in comparable),
                point,
            ][-_MAX_POINTS:]

    def _eta(self, source: bool, load_w: float, configured: float) -> tuple[float, str]:
        nearest = min(
            (point for point in self._points[source] if _comparable(load_w, point)),
            key=lambda point: (abs(load_w - point.output_w), -point.reported),
            default=None,
        )
        return (
            (configured, "configured") if nearest is None else (nearest.eta, "measured")
        )


def _meter(
    owner: BatteryManagerCoordinator, entity: str | None, now: float, since: float
) -> _Meter | None:
    state = owner.hass.states.get(entity) if entity else None
    if state is None:
        return None
    reported = state.last_reported.timestamp()
    if not max(since, now - _MAX_METER_AGE) <= reported <= now:
        return None
    unit = state.attributes.get("unit_of_measurement")
    watts = signed_watts(state, 1 if unit == "W" else 1000 if unit == "kW" else None)
    if watts is None or watts < 0:
        return None
    return _Meter(watts, reported)
