"""Manual power probe, publication sampling and generation-bound recovery."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from statistics import median
from typing import TYPE_CHECKING, Any

from homeassistant.const import ATTR_ASSUMED_STATE, ATTR_RESTORED
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CASCADE_MEMBER_IDS,
    CONF_CASCADE_TERMINAL_LOAD_ID,
    CONF_LOAD_CHARGE_ENABLE,
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_ENERGY_LIMITED,
    CONF_LOAD_INPUT_OFF_POLICY,
    CONF_LOAD_MIN_RUNTIME_MIN,
    CONF_LOAD_OUTPUT_SWITCH,
    CONF_LOAD_POWER_ENTITY,
    CONF_LOAD_POWER_W,
    INPUT_OFF_POLICY_AUTO,
    INPUT_OFF_POLICY_KEEP,
    SUBENTRY_TYPE_CASCADE,
    SUBENTRY_TYPE_LOAD,
)
from .load_actuation import (
    CalibrationBinding,
    CalibrationConfirmation,
    LoadAction,
    input_off_allowed,
)

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class CalibrationLimits:
    """One set of deadlines for activation and new, independent power reports."""

    actor_confirm_timeout_s: float
    jump_fraction: float
    max_total_s: float
    min_measure_s: float
    min_sample_interval_s: float
    min_samples: int
    poll_s: float
    start_wait_s: float


@dataclass(frozen=True, slots=True)
class CalibrationRun:
    load_id: str
    data: Mapping[str, Any]
    baseline_w: float
    control_generation: int


def supported(coordinator: BatteryManagerCoordinator, load_id: str) -> bool:
    """Whether a load has every actor/sensor needed for a manual probe."""
    subentry = coordinator.entry.subentries.get(load_id)
    if subentry is None or subentry.subentry_type != SUBENTRY_TYPE_LOAD:
        return False
    data = subentry.data
    if not (
        data.get(CONF_LOAD_ENERGY_LIMITED)
        and data.get(CONF_LOAD_CONTROL_SWITCH)
        and data.get(CONF_LOAD_POWER_ENTITY)
    ):
        return False
    # A cascade has exactly one actor owner. A per-member calibration must
    # never bypass CascadeManager's wake/handover/safe-off state machine.
    return not any(
        load_id in cascade.data.get(CONF_CASCADE_MEMBER_IDS, [])
        or load_id == cascade.data.get(CONF_CASCADE_TERMINAL_LOAD_ID)
        for cascade in coordinator.entry.subentries.values()
        if cascade.subentry_type == SUBENTRY_TYPE_CASCADE
    )


async def toggle(coordinator: BatteryManagerCoordinator, load_id: str) -> None:
    """Start a bounded manual probe, or abort it on a second button press."""
    task = coordinator._load_power_calibration_task
    reserved = coordinator._load_power_calibration_id
    if reserved is not None:
        if reserved != load_id:
            raise HomeAssistantError(
                "Another surplus-load power calibration is already running"
            )
        if not coordinator._load_power_calibration_abort_requested:
            coordinator._load_power_calibration_abort_requested = True
            starting = (
                coordinator.load_power_calibration_diagnostics(load_id)["state"]
                == "starting"
            )
            coordinator._set_power_calibration_diag(load_id, state="aborted")
            if task is not None and not task.done() and not starting:
                task.cancel()
        if task is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        return
    if coordinator._load_power_calibration_restored is not None or (
        task is not None and not task.done()
    ):
        raise HomeAssistantError("A previous power calibration still needs release")
    if not coordinator.power_calibration_supported(load_id):
        raise HomeAssistantError(
            "Power calibration needs an energy-limited, directly controlled "
            "load with a power-feedback sensor and no cascade ownership"
        )
    if not coordinator.load_bm_enabled(load_id):
        raise HomeAssistantError("Power calibration needs Battery Manager control")
    data = coordinator.entry.subentries[load_id].data
    if coordinator._charging_is_active(data):
        raise HomeAssistantError(
            "Power calibration can only start while the load is not charging"
        )
    baseline = coordinator._read_power_w(data[CONF_LOAD_POWER_ENTITY])
    if baseline is None:
        raise HomeAssistantError("The load power-feedback sensor is unavailable")
    if baseline >= coordinator._load_standby_bar(data):
        raise HomeAssistantError(
            "The load already draws power; calibration needs an idle baseline"
        )

    control_generation = coordinator._load_control_generation.get(load_id, 0)
    coordinator._load_power_calibration_task = None
    coordinator._load_power_calibration_id = load_id
    coordinator._load_power_calibration_abort_requested = False
    plug = data[CONF_LOAD_CONTROL_SWITCH]
    gate = data.get(CONF_LOAD_CHARGE_ENABLE)
    policy = data.get(CONF_LOAD_INPUT_OFF_POLICY, INPUT_OFF_POLICY_AUTO)
    coordinator._load_power_calibration_binding = CalibrationBinding(
        load_id,
        control_generation,
        plug,
        gate,
        False,
        output=data.get(CONF_LOAD_OUTPUT_SWITCH),
        input_policy=policy,
        minimum_runtime_min=float(data.get(CONF_LOAD_MIN_RUNTIME_MIN, 30)),
    )
    coordinator._set_power_calibration_diag(
        load_id,
        state="starting",
        samples=0,
        baseline_w=round(baseline, 1),
        result_w=None,
        error=None,
    )
    # Persist actor ownership BEFORE applying grid power. A clean reload can
    # then stop a probe interrupted between any two awaits below.
    try:
        binding = coordinator._load_power_calibration_binding
        if (
            not coordinator._control_ready
            or not await coordinator._store.async_book_load_calibration(
                binding, coordinator._persistent_payload
            )
        ):
            raise HomeAssistantError(
                "Power calibration could not persist its actor binding"
            )
        if (
            coordinator._load_power_calibration_abort_requested
            or coordinator._actuation_shutdown
            or not coordinator.load_bm_enabled(load_id)
            or coordinator._load_control_generation.get(load_id, 0)
            != control_generation
            or (subentry := coordinator.entry.subentries.get(load_id)) is None
            or subentry.data != data
        ):
            return
        coordinator._load_power_calibration_task = (
            coordinator.entry.async_create_background_task(
                coordinator.hass,
                coordinator._run_load_power_calibration(
                    load_id, dict(data), baseline, control_generation=control_generation
                ),
                name=f"battery_manager_power_calibration_{load_id}",
            )
        )
    finally:
        if coordinator._load_power_calibration_task is None:
            coordinator._load_power_calibration_binding = None
            coordinator._set_power_calibration_diag(load_id, state="aborted")
            try:
                await coordinator.async_flush_persistent_state()
            finally:
                coordinator._load_power_calibration_id = None


async def run(
    coordinator: BatteryManagerCoordinator,
    probe: CalibrationRun,
    limits: CalibrationLimits,
) -> None:
    """Keep the original publication cursor and time budget across activation."""
    load_id, data, control_generation = (
        probe.load_id,
        probe.data,
        probe.control_generation,
    )
    if (
        not coordinator.load_bm_enabled(load_id)
        or coordinator._load_control_generation.get(load_id, 0) != control_generation
    ):
        if coordinator._load_power_calibration_id == load_id:
            coordinator._load_power_calibration_id = None
            coordinator._load_power_calibration_binding = None
            coordinator._load_power_calibration_task = None
            await coordinator.async_flush_persistent_state()
        return
    loop = asyncio.get_running_loop()
    started_at = loop.time()
    samples: list[float] = []
    power_entity = data[CONF_LOAD_POWER_ENTITY]
    baseline_state = coordinator.hass.states.get(power_entity)
    last_buffered_update = (
        baseline_state.last_reported if baseline_state is not None else None
    )
    activation_attempted = False
    cancelled = False
    binding = coordinator._load_power_calibration_binding
    confirmation = CalibrationConfirmation(limits.actor_confirm_timeout_s)
    try:
        if (
            coordinator._load_power_calibration_abort_requested
            or coordinator._actuation_shutdown
            and binding is not None
        ):
            raise asyncio.CancelledError
        coordinator._set_power_calibration_diag(load_id, state="waiting_for_actor")
        activation_attempted = True
        await coordinator._execute_load_switching(
            [
                LoadAction(
                    load_id,
                    dict(data),
                    True,
                    coordinator._entity_is_on(data[CONF_LOAD_CONTROL_SWITCH]),
                    reason="manual power calibration",
                    bypass_guards=True,
                    control_generation=control_generation,
                    calibration_confirmation=confirmation,
                )
            ]
        )
        if not confirmation.confirmed or not charging_reported_on(
            coordinator,
            data[CONF_LOAD_CONTROL_SWITCH],
            data.get(CONF_LOAD_CHARGE_ENABLE),
        ):
            raise HomeAssistantError(
                "The load did not confirm charging active within "
                f"{limits.actor_confirm_timeout_s:g} seconds"
            )
        coordinator._set_power_calibration_diag(load_id, state="waiting_for_power")
        await _measure(
            coordinator, probe, limits, started_at, last_buffered_update, samples
        )
    except asyncio.CancelledError:
        cancelled = True
        coordinator._set_power_calibration_diag(load_id, state="aborted")
        raise
    except Exception as err:  # actuator/sensor failure must not poison learning
        _LOGGER.warning("Load power calibration for %s failed: %s", load_id, err)
        coordinator._set_power_calibration_diag(
            load_id, state="failed", error=str(err), samples=len(samples)
        )
    finally:
        await _release(coordinator, probe, activation_attempted, cancelled)


async def _measure(
    coordinator: BatteryManagerCoordinator,
    probe: CalibrationRun,
    limits: CalibrationLimits,
    started_at: float,
    last_buffered_update: datetime | None,
    samples: list[float],
) -> None:
    load_id, data, baseline_w = probe.load_id, probe.data, probe.baseline_w
    power_entity = data[CONF_LOAD_POWER_ENTITY]
    loop = asyncio.get_running_loop()
    measurement_started_at: float | None = None
    last_buffered_at: float | None = None
    while loop.time() - started_at < limits.max_total_s:
        await asyncio.sleep(limits.poll_s)
        now_mono = loop.time()
        current = coordinator.entry.subentries.get(load_id)
        if current is None or current.data != data:
            raise HomeAssistantError("The calibration load binding changed")
        raw = coordinator._read_power_w(power_entity)
        state = coordinator.hass.states.get(power_entity)
        if raw is None or state is None:
            continue
        jump_w = abs(raw - baseline_w)
        jump_threshold_w = limits.jump_fraction * float(data[CONF_LOAD_POWER_W])
        if measurement_started_at is None and (
            jump_w >= jump_threshold_w or now_mono - started_at >= limits.start_wait_s
        ):
            measurement_started_at = now_mono
            coordinator._set_power_calibration_diag(load_id, state="measuring")
        if measurement_started_at is None:
            continue
        # last_reported advances even when the sensor publishes the
        # same numeric value again; last_updated intentionally does
        # not. A stable 500 W report every 30 s is still four real
        # measurements and must therefore fill the buffer.
        is_new_publication = state.last_reported != last_buffered_update
        sample_interval_ok = (
            last_buffered_at is None
            or now_mono - last_buffered_at >= limits.min_sample_interval_s
        )
        if (
            is_new_publication
            and sample_interval_ok
            and raw >= coordinator._load_standby_bar(data)
        ):
            samples.append(raw)
            last_buffered_update = state.last_reported
            last_buffered_at = now_mono
            coordinator._set_power_calibration_diag(
                load_id, samples=len(samples), last_sample_w=round(raw, 1)
            )
        measured_for = now_mono - measurement_started_at
        enough = len(samples) >= limits.min_samples or (
            measured_for >= limits.min_measure_s and bool(samples)
        )
        if enough:
            learned = round(float(median(samples)), 1)
            coordinator._load_learned_power_w[load_id] = learned
            coordinator._load_power_samples.pop(load_id, None)
            coordinator._warn_estimate_overrun(
                load_id,
                coordinator.entry.subentries[load_id].title,
                learned,
                data,
            )
            coordinator._set_power_calibration_diag(
                load_id,
                state="successful",
                samples=len(samples),
                result_w=learned,
                completed_at=dt_util.now().isoformat(),
            )
            break
    else:
        raise HomeAssistantError(
            "No usable power samples arrived within the four-minute limit"
        )


async def _release(
    coordinator: BatteryManagerCoordinator,
    probe: CalibrationRun,
    activation_attempted: bool,
    cancelled: bool,
) -> None:
    load_id, data, control_generation = (
        probe.load_id,
        probe.data,
        probe.control_generation,
    )
    # Release ownership to a FRESH plan. While the marker is present the
    # executor skipped this load, so no normal plan could terminate the
    # grid-powered probe halfway through its measurement.
    coordinator._load_power_calibration_id = None
    activation_attempted = (
        activation_attempted
        and coordinator.load_bm_enabled(load_id)
        and coordinator._load_control_generation.get(load_id, 0) == control_generation
    )
    coordinator._load_power_calibration_restored = (
        load_id if activation_attempted else None
    )
    if not activation_attempted:
        coordinator._load_power_calibration_binding = None
        coordinator._load_power_calibration_release.discard(load_id)
    current = coordinator.entry.subentries.get(load_id)
    same_config = current is not None and current.data == data
    if activation_attempted and same_config:
        coordinator._load_power_calibration_release.add(load_id)
    await coordinator.async_flush_persistent_state()
    if activation_attempted:
        if same_config and not coordinator._actuation_shutdown:
            with contextlib.suppress(Exception):
                await coordinator.async_request_refresh()
            switch_task = coordinator._load_switch_task
            if switch_task is not None and not switch_task.done():
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await switch_task
        if coordinator._load_power_calibration_restored == load_id:
            await coordinator.async_recover_power_calibration()
    if coordinator._load_power_calibration_task is asyncio.current_task():
        coordinator._load_power_calibration_task = None
    if cancelled:
        _LOGGER.info("Load power calibration for %s aborted", load_id)
    coordinator.async_update_listeners()


def _reported_at(
    coordinator: BatteryManagerCoordinator, actor: str, target: str
) -> datetime | None:
    state = coordinator.hass.states.get(actor)
    if (
        state is None
        or state.state != target
        or state.attributes.get(ATTR_ASSUMED_STATE)
        or state.attributes.get(ATTR_RESTORED)
    ):
        return None
    return state.last_changed


def reported_off_at(
    coordinator: BatteryManagerCoordinator, actor: str
) -> datetime | None:
    return _reported_at(coordinator, actor, "off")


def charging_reported_on(
    coordinator: BatteryManagerCoordinator, plug: str, gate: str | None
) -> bool:
    return _reported_at(coordinator, plug, "on") is not None and (
        gate is None or _reported_at(coordinator, gate, "on") is not None
    )


def record_reported_off(
    coordinator: BatteryManagerCoordinator,
    load_id: str,
    actors: Iterable[str | None],
) -> bool:
    """Keep the live OFF edge when the release marker stops fencing the load."""
    observed_off = max(
        (
            at
            for actor in actors
            if actor and (at := reported_off_at(coordinator, actor)) is not None
        ),
        default=None,
    )
    if observed_off is None:
        return False
    last = coordinator._last_load_switch.get(load_id)
    stopped_at = max(last, observed_off) if last is not None else observed_off
    coordinator._last_load_switch[load_id] = stopped_at
    coordinator._load_last_off[load_id] = (stopped_at, False)
    coordinator._save_persistent_state()
    return True


def _required_off_actors(binding: CalibrationBinding) -> tuple[str, ...]:
    actors = (binding.gate,) if binding.gate else ()
    if binding.stop_plug and (
        not binding.gate or binding.input_policy != INPUT_OFF_POLICY_KEEP
    ):
        return (*actors, binding.plug)
    return actors


def all_required_reported_off(
    coordinator: BatteryManagerCoordinator, binding: CalibrationBinding
) -> bool:
    return all(
        reported_off_at(coordinator, actor) is not None
        for actor in _required_off_actors(binding)
    )


def _release_authorized(
    coordinator: BatteryManagerCoordinator,
    binding: CalibrationBinding,
    expected_data: Mapping[str, Any],
) -> bool:
    load_id = binding.load_id
    current = coordinator.entry.subentries.get(load_id)
    return (
        current is not None
        and current.data == expected_data
        and binding.roles_preserved(current.data)
        and coordinator._load_power_calibration_binding is binding
        and coordinator._load_power_calibration_restored == load_id
        and coordinator.load_bm_enabled(load_id)
        and binding.control_generation
        == coordinator._load_control_generation.get(load_id, 0)
    )


def complete_reported_off(
    coordinator: BatteryManagerCoordinator,
    binding: CalibrationBinding,
    expected_data: Mapping[str, Any],
) -> bool:
    """Release only after every required actor is currently confirmed OFF."""
    if not _release_authorized(
        coordinator, binding, expected_data
    ) or not all_required_reported_off(coordinator, binding):
        return False
    # The charging path retains its dwell evidence when the independently
    # controlled passthrough output changes.
    if binding.matches_charge_path(expected_data):
        record_reported_off(coordinator, binding.load_id, (binding.plug, binding.gate))
    coordinator._complete_power_calibration_release(binding.load_id)
    return True


def complete_reported_on(
    coordinator: BatteryManagerCoordinator,
    binding: CalibrationBinding,
    expected_data: Mapping[str, Any],
) -> bool:
    """Hand off an existing live charging path with the same authority."""
    if (
        not _release_authorized(coordinator, binding, expected_data)
        or not binding.matches(expected_data)
        or not charging_reported_on(coordinator, binding.plug, binding.gate)
    ):
        return False
    coordinator._complete_power_calibration_release(binding.load_id)
    return True


async def recover(coordinator: BatteryManagerCoordinator) -> None:
    """Stop a probe that was persisted active across an integration reload."""
    load_id = coordinator._load_power_calibration_restored
    if load_id is None:
        return
    binding = coordinator._load_power_calibration_binding
    if binding is None:
        _LOGGER.error(
            "Interrupted power calibration for %s has no stored actor binding",
            load_id,
        )
        return

    current = coordinator.entry.subentries.get(load_id)
    if current is None or binding.load_id != load_id:
        return
    expected_data = dict(current.data)
    # The persisted binding is the only authority for this cleanup. The
    # normal owner check still rejects actors claimed by another load,
    # cascade or subsystem. A replaced input is never resolved by load ID.
    for actor in _required_off_actors(binding):
        if not _release_authorized(coordinator, binding, expected_data):
            return
        if reported_off_at(coordinator, actor) is not None:
            continue
        if actor == binding.plug and not input_off_allowed(
            coordinator, load_id, calibration=binding
        ):
            return
        if (
            not await coordinator._switch_load_entity(
                actor, False, actor_owner="load:" + load_id
            )
            or reported_off_at(coordinator, actor) is None
        ):
            _LOGGER.error(
                "Interrupted power calibration for %s could not stop %s",
                load_id,
                actor,
            )
            return
    if complete_reported_off(coordinator, binding, expected_data):
        await coordinator.async_flush_persistent_state()
