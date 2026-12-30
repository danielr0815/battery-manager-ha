"""Restore runtime domains in order before enabling automation or listeners."""

from __future__ import annotations

import logging
import math
from datetime import UTC, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from .actor_ownership import LOAD_ACTOR_KEYS
from .const import (
    CONF_DCDC_SWITCH,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_LOAD_CONTROL_SWITCH,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_SUPPORT_DC48_SWITCH,
    SUBENTRY_TYPE_LOAD,
)
from .load_actuation import (
    ActorRequest,
    CalibrationBinding,
    restore_coordinate_cleanup,
    restore_load_booking,
    restore_load_on_edges,
)

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator

_LOGGER = logging.getLogger(__name__)


def _stored_wh(value: Any) -> float:
    """Defensive store restore for a Wh counter: numbers pass through,
    anything else (missing, None, corrupt) starts neutral at 0."""
    return (
        float(value)
        if isinstance(value, int | float) and math.isfinite(value) and value >= 0
        else 0.0
    )


def load_ownership(
    coordinator: BatteryManagerCoordinator, data: dict[str, Any]
) -> None:
    # Cache entries are keyed by subentry AND carry the source entity
    # id so a reconfigured load never reuses another device's SOC.
    load_soc = data.get("load_soc")
    coordinator._load_soc_cache = {
        k: v
        for k, v in (load_soc.items() if isinstance(load_soc, dict) else ())
        if isinstance(v, dict) and "soc" in v
    }
    # Historical booleans carry no wiring identity and cannot safely
    # grant control over an input reconfigured while HA was offline.
    coordinator._load_plug_owned_entities = {
        k: entity
        for k, entity in data.get("plug_owned_entities", {}).items()
        if k in coordinator.entry.subentries
        and coordinator.entry.subentries[k].data.get(CONF_LOAD_CONTROL_SWITCH) == entity
        and data.get("plug_owned", {}).get(k) is True
    }
    coordinator._load_plug_owned = dict.fromkeys(
        coordinator._load_plug_owned_entities, True
    )
    for load_id, stamp in data.get("load_input_on_since", {}).items():
        parsed = dt_util.parse_datetime(stamp) if isinstance(stamp, str) else None
        if load_id in coordinator._load_plug_owned_entities and parsed is not None:
            coordinator._load_input_on_since[load_id] = parsed
    # The switch dwell survives restarts: a wiped timestamp allowed
    # switching right after boot (co-factor of the 2026-07-05
    # night-charge incident). The live power-sample buffer is
    # deliberately NOT persisted — a stale window (last readings of a
    # finished charge) would otherwise serve as fresh measurement;
    # the LEARNED write-through value below carries across restarts.
    for k, v in data.get("last_load_switch", {}).items():
        ts = dt_util.parse_datetime(v) if isinstance(v, str) else None
        if ts is not None:
            coordinator._last_load_switch[k] = ts
    # F-SUBHOUR: restore the frozen run deadline so a restart mid-run
    # still force-offs at the planned time (the poll enforces it; a past
    # deadline offs on the first refresh) — never uncapped (R13).
    for k, v in data.get("load_run_deadline", {}).items():
        ts = dt_util.parse_datetime(v) if isinstance(v, str) else None
        if ts is not None:
            coordinator._load_run_deadline[k] = ts
    coordinator._load_bm_enabled = {
        k: bool(v)
        for k, v in data.get("load_bm_enabled", {}).items()
        if (sub := coordinator.entry.subentries.get(k)) is not None
        and sub.subentry_type == SUBENTRY_TYPE_LOAD
    }
    generations = data.get("load_control_generation")
    coordinator._load_control_generation = (
        {
            key: value
            for key, value in generations.items()
            if key in coordinator.entry.subentries and type(value) is int and value >= 0
        }
        if isinstance(generations, dict)
        else {}
    )
    coordinator._load_released_actors = {
        str(key): [actor for actor in actors if isinstance(actor, str)]
        for key, actors in data.get("load_released_actors", {}).items()
        if isinstance(actors, list)
        and (sub := coordinator.entry.subentries.get(key)) is not None
        and sub.subentry_type == SUBENTRY_TYPE_LOAD
    }
    # BM's explicit ON clears this marker. An enabled device with a retained
    # marker was handed off in HA and has yet to receive a fresh plan, including
    # when the marker contains no actors.
    coordinator._load_device_reenable_pending.update(
        load_id
        for load_id in coordinator._load_released_actors
        if coordinator.load_bm_enabled(load_id)
    )
    cascade_state = data.get("cascade_state")
    if isinstance(cascade_state, dict):
        coordinator._cascade_state = {
            str(k): dict(v) for k, v in cascade_state.items() if isinstance(v, dict)
        }
        # Wake indexes, deadlines and proof phases describe one live
        # process and are invalid after HA downtime.  The manager
        # releases a disabled chain or reclassifies an enabled chain's
        # confirmed live actor vector before execution resumes.
        coordinator.cascade_manager.normalize_restored_state()


def load_learning(coordinator: BatteryManagerCoordinator, data: dict[str, Any]) -> None:
    coordinator._load_runtime_seconds = {
        k: float(v) for k, v in data.get("load_runtime_seconds", {}).items()
    }
    # F-PLANNER-HONESTY R3: restore the learned planning power; entries
    # whose load subentry vanished are dropped (a re-created load must
    # not inherit another device's power).
    coordinator._load_learned_power_w = {
        k: float(v)
        for k, v in data.get("load_learned_power", {}).items()
        if k in coordinator.entry.subentries
    }
    restored_calibration = data.get("load_power_calibration_active")
    calibration_binding = CalibrationBinding.from_storage(restored_calibration)
    if calibration_binding is not None:
        coordinator._load_power_calibration_binding = calibration_binding
        coordinator._load_power_calibration_restored = calibration_binding.load_id
    elif isinstance(restored_calibration, str):
        # Old stores identified the subentry without identifying the
        # actuator. It can already point at a different device.
        coordinator._load_power_calibration_restored = restored_calibration
    # F-L7 latched power warning: restore per-load, dropping entries
    # whose subentry vanished (a re-created load must not inherit a
    # stale warning). The dwell timer is intentionally NOT restored.
    coordinator._load_power_warning = {
        k: bool(v)
        for k, v in data.get("load_power_warning", {}).items()
        if k in coordinator.entry.subentries
    }
    # V6 (F-TANK): restore the learned tank samples and the pending
    # tank-full runtime capture, dropping entries whose subentry vanished
    # (a re-created load must not inherit another device's tank model).
    coordinator._load_tank_samples = {
        k: [float(x) for x in v]
        for k, v in data.get("load_tank_samples", {}).items()
        if k in coordinator.entry.subentries and isinstance(v, list)
    }
    coordinator._load_tank_full_min = {
        k: float(v)
        for k, v in data.get("load_tank_full_min", {}).items()
        if k in coordinator.entry.subentries
    }
    # F-EXECUTOR-GUARDS G2 + F4 (7-day live audit 2026-08-02): restore
    # latch AND evidence clock. The clock re-arms as now - elapsed_s,
    # so the reload/downtime gap itself is never credited as freeze
    # evidence (downtime is not evidence — the payload stores the
    # ACCUMULATED seconds, not the wall-clock start). Entries whose
    # load subentry vanished are dropped (a re-created load must not
    # inherit a stale latch); corrupt entries are skipped like every
    # other block here.
    restore_now = dt_util.utcnow()
    for k, v in data.get("load_soc_stale_guard", {}).items():
        if k not in coordinator.entry.subentries or not isinstance(v, dict):
            continue
        soc = v.get("soc")
        elapsed = v.get("elapsed_s")
        if not isinstance(soc, int | float) or not isinstance(elapsed, int | float):
            continue
        coordinator._load_soc_frozen[k] = (
            float(soc),
            restore_now - timedelta(seconds=max(0.0, float(elapsed))),
        )
        if v.get("latched"):
            coordinator._load_soc_stale[k] = float(soc)
    for k, v in data.get("load_freeze_guard", {}).items():
        if k not in coordinator.entry.subentries or not isinstance(v, dict):
            continue
        soc = v.get("soc")
        power = v.get("power")
        elapsed = v.get("elapsed_s")
        if (
            not isinstance(soc, int | float)
            or not isinstance(power, int | float)
            or not isinstance(elapsed, int | float)
        ):
            continue
        coordinator._load_freeze_ref[k] = (
            float(soc),
            float(power),
            restore_now - timedelta(seconds=max(0.0, float(elapsed))),
            bool(v.get("rec_seen")),
        )
        if v.get("latched"):
            coordinator._load_freeze_stale.add(k)


def appliance_runs(
    coordinator: BatteryManagerCoordinator, data: dict[str, Any]
) -> None:
    # The tick cursor (_load_run_since) is intentionally not restored —
    # see _persistent_payload; the first tick re-arms it so a restart gap
    # is never credited as runtime.
    # F-SUBHOUR H1: restore appliance run starts (a still-running
    # appliance keeps its real elapsed; a finished one is popped on the
    # next _get_appliance_runs when detection reads not-running).
    coordinator._appliance_learning.restore(data.get("appliance_energy_samples", {}))
    coordinator._appliance_learning.restore_programs(
        data.get("appliance_program_samples", {})
    )
    coordinator._appliance_learning.restore_metadata(
        data.get("appliance_metadata", {}), now=dt_util.utcnow()
    )
    for k, v in data.get("appliance_started", {}).items():
        ts = dt_util.parse_datetime(v) if isinstance(v, str) else None
        if ts is not None:
            coordinator._appliance_started[k] = ts
            coordinator._appliance_started_restored.add(k)


def supply(coordinator: BatteryManagerCoordinator, data: dict[str, Any]) -> None:
    # Support-PSU manual override (F-N2) survives restarts, together
    # with the last known BM support state: after a restart, "PSU is
    # on but we never switched it on" must only read as manual when
    # the BM really did not have it on before. Flags of a PSU whose
    # switch was removed from the config are dropped — they could
    # never be cleared again and would poison the simulation.
    coordinated = bool(coordinator.raw_config.get(CONF_INVERTER_LIMIT_ENTITY))
    bindings = data.get("support_bindings")
    coordinator._dc48_ctrl_caused_off = False
    for key, conf_key in (
        ("dc24", CONF_SUPPORT_DC24_SWITCH),
        ("dc48", CONF_SUPPORT_DC48_SWITCH),
    ):
        entity = coordinator.raw_config.get(conf_key)
        # BM-ENER-005: a rail label cannot identify a replacement PSU.
        # Leave unverified legacy ownership to live feedback (F-N2).
        if not entity or (
            not coordinated
            and (not isinstance(bindings, dict) or bindings.get(key) != entity)
        ):
            coordinator._support_manual[key] = False
            coordinator._support_state[key] = False
            continue
        coordinator._support_manual[key] = bool(
            data.get("support_manual", {}).get(key, False)
        )
        coordinator._support_state[key] = bool(
            data.get("support_state", {}).get(key, False)
        )
    coordinator._support_migration = dict(data.get("support_migration") or {})
    pending = data.get("support_commands_pending", {})
    manual_off = data.get("legacy_support_manual_off")
    if not coordinated and isinstance(manual_off, dict):
        for key in (CONF_SUPPORT_DC24_SWITCH, CONF_SUPPORT_DC48_SWITCH):
            entity = coordinator.raw_config.get(key)
            reported = manual_off.get(entity)
            if (
                entity
                and isinstance(reported, str)
                and (observed := dt_util.parse_datetime(reported)) is not None
                and observed.tzinfo is not None
            ):
                coordinator._legacy_manual_off[entity] = observed
    for actor_key in (
        CONF_SUPPORT_DC24_SWITCH,
        CONF_SUPPORT_DC48_SWITCH,
        CONF_DCDC_SWITCH,
    ):
        entity = coordinator.raw_config.get(actor_key)
        command = pending.get(entity)
        if (
            entity
            and (coordinated or coordinator.rail_feedback.is_rail_actor(entity))
            and command
            and (requested := dt_util.parse_datetime(command["at"]))
        ):
            restored_state = command.get("state")
            retried = command.get("knx_on_retried") is True
            if restored_state != "service_failed" and not (
                command["on"] is True
                and coordinator.rail_feedback.is_coordinated_knx_dcdc(entity)
                and (
                    restored_state == "on_unmet"
                    or (retried and restored_state == "confirmed")
                )
            ):
                restored_state = "pending"
            coordinator._supply_actor_requests[entity] = ActorRequest(
                command["on"],
                requested,
                restored_state,
                context_id=command.get("context_id"),
                knx_on_retried=retried,
                legacy_dc24_transfer=_stored_legacy_dc24_transfer(
                    command.get("legacy_dc24_transfer")
                ),
            )
    retry = data.get("unconfirmed_dcdc_off", {})
    if retry.get("entity") == coordinator.raw_config.get(CONF_DCDC_SWITCH):
        coordinator._unconfirmed_dcdc_off = set(retry.get("contexts", ()))
    coordinator.source_phases.restore(data.get("source_phases"), dt_util.utcnow())
    coordinator.dc24_stability.restore(data.get("dc24_stability"))
    if (
        coordinator.raw_config.get(CONF_INVERTER_LIMIT_ENTITY)
        and data.get("support_control_mode") != "coordinated"
    ):
        # Legacy 'manual' can mean an external automation toggled a
        # relay. Never reinterpret it as a new explicit grid request.
        coordinator._support_migration = {
            "legacy_manual_requests_cleared": dict(coordinator._support_manual)
        }
        coordinator._support_manual = {"dc24": False, "dc48": False}
        _LOGGER.info("Coordinated DC control enabled; legacy manual requests cleared")

    elif coordinator.raw_config.get(CONF_INVERTER_LIMIT_ENTITY):
        if any(coordinator._support_manual.values()):
            coordinator._support_migration["forced_on_requests_cleared"] = dict(
                coordinator._support_manual
            )
        coordinator._support_manual = {"dc24": False, "dc48": False}
    # R2 controller-caused-off flag survives the reload that a config
    # change (e.g. log_only) triggers — only meaningful while the 48 V
    # switch is configured and the path is in manual mode.
    if (
        coordinator.raw_config.get(CONF_SUPPORT_DC48_SWITCH)
        and coordinator._support_manual["dc48"]
    ):
        coordinator._dc48_ctrl_caused_off = bool(
            data.get("dc48_ctrl_caused_off", False)
        )
    # Pre-0.6.5 store: no ownership record exists. The first mode
    # pass adopts an already-on PSU instead of flipping it to
    # manual (the old version may have switched it on itself).
    coordinator._support_adopt_once = "support_state" not in data


def _stored_legacy_dc24_transfer(
    value: object,
) -> tuple[str, str | None, str | None] | None:
    if isinstance(value, list) and len(value) == 3:
        dcdc, psu_feedback, dcdc_feedback = value
        if (
            isinstance(dcdc, str)
            and (psu_feedback is None or isinstance(psu_feedback, str))
            and (dcdc_feedback is None or isinstance(dcdc_feedback, str))
        ):
            return dcdc, psu_feedback, dcdc_feedback
    return None


def pending_actions(
    coordinator: BatteryManagerCoordinator, data: dict[str, Any]
) -> None:
    # D-A8 stage 2: the data-loss clock and the shed latch survive
    # restarts — a reboot must not reset the 2 h budget (an outage
    # spanning a restart would else never escalate) and must not
    # re-fire an already-executed shed (the latch is "once per
    # episode", not "once per session"). The latch is only honoured
    # together with a valid timestamp (inconsistent store = re-derive
    # from scratch rather than blocking loads forever).
    stale_since = data.get("stale_since")
    coordinator._data_stale_since = (
        dt_util.parse_datetime(stale_since) if isinstance(stale_since, str) else None
    )
    coordinator._stale_shed_active = (
        bool(data.get("stale_shed_active", False))
        and coordinator._data_stale_since is not None
    )
    coordinator._stale_shed_pending = set(data.get("stale_shed_pending", []))
    for entity, request in data.get("load_actor_requests", {}).items():
        stamp = dt_util.parse_datetime(request.get("requested_at", ""))
        owner = request.get("owner")
        if isinstance(owner, str) and owner.startswith("load:"):
            sub = coordinator.entry.subentries.get(owner.removeprefix("load:"))
            if (
                sub is None
                or sub.subentry_type != SUBENTRY_TYPE_LOAD
                or entity not in (sub.data.get(key) for key in LOAD_ACTOR_KEYS)
            ):
                continue
        if stamp is not None:
            restored = ActorRequest(
                bool(request["desired"]),
                stamp,
                request.get("state", "pending"),
                owner,
                request.get("sent") is True,
                context_id=request.get("context_id")
                if isinstance(request.get("context_id"), str)
                else None,
            )
            if "booking" not in request or restore_load_booking(
                coordinator, entity, restored, request["booking"]
            ):
                coordinator._load_actor_requests[entity] = restored
    restore_load_on_edges(coordinator, data.get("load_on_edges"))
    restore_coordinate_cleanup(coordinator, data.get("revoked_load_starts"))


def meter_balances(
    coordinator: BatteryManagerCoordinator, data: dict[str, Any]
) -> None:
    # F-REALIZED-SURPLUS: the measured day counters, the monotone
    # true-export total and the last counter readings survive
    # restarts (decision 8); a missing/corrupt block starts neutral.
    realized = data.get("realized")
    if isinstance(realized, dict):
        stored_date = realized.get("date")
        # Older baselines had no unit. Relearn just the first reading,
        # retaining the daily totals and outstanding corrections.
        last_readings = realized.get("last_readings_wh")
        coordinator._realized = {
            "date": stored_date if isinstance(stored_date, str) else None,
            "lost_wh": _stored_wh(realized.get("lost_wh")),
            "prevented_wh": _stored_wh(realized.get("prevented_wh")),
            "feedin_wh": _stored_wh(realized.get("feedin_wh")),
            "true_export_total_wh": _stored_wh(realized.get("true_export_total_wh")),
            "external_debt_wh": _stored_wh(realized.get("external_debt_wh")),
            "last_readings_wh": (
                {
                    k: float(v)
                    for k, v in last_readings.items()
                    if isinstance(v, int | float) and math.isfinite(v) and v >= 0
                }
                if isinstance(last_readings, dict)
                else {}
            ),
        }
        stamps = realized.get("reading_times_utc")
        if isinstance(stamps, dict):
            for key in coordinator._realized["last_readings_wh"]:
                stamp = stamps.get(key)
                if (
                    isinstance(stamp, str)
                    and (ts := dt_util.parse_datetime(stamp))
                    and ts.tzinfo is not None
                ):
                    coordinator._realized_last_ts[key] = ts.astimezone(UTC)
    # F-FEEDIN/F-REALIZED-SURPLUS: the delivered-Wh integral lives in
    # the persisted realized block now — restore it so a restart no
    # longer re-integrates from 0. The tick cursor re-arms at now:
    # the downtime gap is never credited (same rule as the runtime
    # tick cursor).
    restored_at = dt_util.now()
    if (
        coordinator._realized["date"] == restored_at.date().isoformat()
        and coordinator._realized["feedin_wh"] > 0.0
    ):
        coordinator._feedin_delivered = (
            restored_at.date(),
            coordinator._realized["feedin_wh"],
            restored_at,
        )
