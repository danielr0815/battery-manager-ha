"""Config-entry diagnostics for the Battery Manager integration (V7).

Standard Home Assistant ``async_get_config_entry_diagnostics`` endpoint. It
bundles the entry options, every subentry (load/appliance/storage) with its
data and options, the effective core SystemConfig values, the coordinator's
learned/latched runtime state and the last plan's headline metrics — so a
forensic pass no longer has to guess which subentry options are active.

The dump contains consumption data (learned profiles, daily_surplus and load
runtimes reveal household behaviour) — share it only with that in mind.

Entity IDs are kept (they carry no secret and are needed to read the state);
the redaction set covers the generic HA sensitive keys defensively, though the
integration stores no tokens.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import BatteryManagerCoordinator
from .core.replay import recording

# Entity IDs are intentionally NOT redacted (needed to interpret the state, no
# secret). These keys are covered only defensively — the integration stores no
# tokens or coordinates, so redaction is normally a no-op.
TO_REDACT = {"latitude", "longitude", "api_key", "token", "password", "access_token"}


def _core_config(coordinator: BatteryManagerCoordinator) -> dict[str, Any]:
    """The effective SystemConfig core values (built from the entry + defaults),
    flattened to the operator-relevant knobs."""
    try:
        config = coordinator.build_system_config()
    except Exception as err:  # never let diagnostics fail the download
        return {"error": f"could not build system config: {err}"}
    return asdict(config)


def _subentries(entry: ConfigEntry) -> list[dict[str, Any]]:
    """Every subentry with its type, title, data and options — the piece a
    forensic pass previously had to reconstruct by hand."""
    result: list[dict[str, Any]] = []
    for subentry_id, subentry in entry.subentries.items():
        result.append(
            {
                "subentry_id": subentry_id,
                "subentry_type": subentry.subentry_type,
                "title": subentry.title,
                "unique_id": subentry.unique_id,
                "data": async_redact_data(dict(subentry.data), TO_REDACT),
                # HA core's ConfigSubentry has no options mapping yet — the
                # getattr keeps the key in the dump (stable schema, always {}
                # today) and picks options up automatically once core adds
                # them.
                "options": async_redact_data(
                    dict(getattr(subentry, "options", {})), TO_REDACT
                ),
            }
        )
    return result


def _last_plan_metrics(coordinator: BatteryManagerCoordinator) -> dict[str, Any]:
    """The last plan's headline numbers (T*, import/export, lost surplus,
    prevented export) from the coordinator data, or a not-ready note."""
    data = coordinator.data
    if not data or not data.get("valid"):
        return {"valid": False}
    daily = data.get("daily_surplus") or []
    prevented_export_kwh = round(
        sum(entry.get("prevented_export_kwh", 0.0) for entry in daily), 3
    )
    return {
        "valid": True,
        "last_update": data.get("last_update"),
        "soc_threshold_percent": data.get("soc_threshold_percent"),
        "inverter_recommendation": data.get("inverter_recommendation"),
        "floor_guard_active": data.get("floor_guard_active"),
        "input_soc_percent": data.get("input_soc_percent"),
        "grid_import_kwh": data.get("grid_import_kwh"),
        "grid_export_kwh": data.get("grid_export_kwh"),
        "lost_surplus_kwh": data.get("lost_surplus_kwh"),
        "prevented_export_kwh": prevented_export_kwh,
        "daily_surplus": daily,
        "reserve": data.get("reserve") or {},
        "load_soc_observations": {
            load_id: plan.get("soc_observation")
            for load_id, plan in (data.get("load_plans") or {}).items()
        },
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a Battery Manager config entry."""
    coordinator: BatteryManagerCoordinator | None = hass.data.get(DOMAIN, {}).get(
        entry.entry_id
    )

    diagnostics: dict[str, Any] = {
        "entry": {
            "version": entry.version,
            "minor_version": entry.minor_version,
            "title": entry.title,
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
        },
        "subentries": _subentries(entry),
    }

    if coordinator is None:
        # Setup failed / entry unloaded: still emit the entry snapshot.
        diagnostics["coordinator"] = None
        return diagnostics

    captured = getattr(coordinator, "_last_planner_recording", None)
    diagnostics["planner_recording"] = recording(*captured) if captured else None
    diagnostics["cascade_actor_evidence"] = {
        cid: {
            "actor_journal": state.get("actor_journal", []),
            "off_recovery": state.get("off_recovery"),
            "actor_recovery": state.get("actor_recovery"),
        }
        for cid, state in getattr(coordinator, "_cascade_state", {}).items()
    }
    if recorder := getattr(coordinator, "operation_recorder", None):
        diagnostics["operation_report"] = recorder.summary(
            include_power_zero_fallback=True
        )
    diagnostics["integration_version"] = coordinator.integration_version
    diagnostics["core_config"] = _core_config(coordinator)
    diagnostics["learned_state"] = coordinator.learned_state_snapshot()
    diagnostics["gate_learning"] = coordinator.voltage_gate.private_diagnostic(
        dt_util.now()
    )
    diagnostics["planning"] = coordinator._planning.snapshot()
    diagnostics["feedin_stop"] = coordinator.feedin_stop_diagnostic()
    diagnostics["appliances"] = coordinator.appliances.payload()
    diagnostics["last_plan_metrics"] = _last_plan_metrics(coordinator)
    # Capture synchronous context before the owned archive copy yields.
    if recorder:
        diagnostics["operation_history"] = await recorder.async_export()
    return diagnostics
