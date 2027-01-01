"""Battery Manager integration for Home Assistant."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.components.lovelace.resources import ResourceStorageCollection
from homeassistant.const import (
    EVENT_HOMEASSISTANT_STARTED,
    EVENT_HOMEASSISTANT_STOP,
    Platform,
)
from homeassistant.core import Event, HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from . import grid_charge, grid_settings, panel
from .const import (
    CONF_AC_BALANCE_IN,
    CONF_AC_BALANCE_OUT,
    CONF_AS_TABLE,
    CONF_DC24_MEASURE_EFFICIENCY,
    CONF_DC_BALANCE_IN,
    CONF_DC_BALANCE_OUT,
    CONF_GATE_SOC_PERCENT,
    CONF_LEARNING_WINDOW_DAYS,
    CONF_SUPPORT_DC24_ACTIVATE_SOC,
    CONF_SUPPORT_DC24_RECOVERY_SOC,
    CONF_SUPPORT_DC48_ACTIVATE_SOC,
    CONF_SUPPORT_DC48_RECOVERY_SOC,
    CONF_WARNING_NOTIFY_ON_RESOLVE,
    CONF_WARNING_NOTIFY_TARGETS,
    DEFAULT_CONFIG,
    DISPLAY_SENSOR_SOURCES,
    DOMAIN,
    FEEDIN_BOOKING_STORE_KEY,
    LEARNED_STORE_KEY,
    LEARNED_STORE_MAJOR,
    SERVICE_EXPORT_HOURLY_DETAILS,
    SERVICE_EXPORT_LEARNED_PROFILES,
    SERVICE_REPAIR_CONSUMPTION_HISTORY,
    SERVICE_TEST_CASCADE_TERMINAL,
    STORAGE_VERSION,
    SUBENTRY_TYPE_CASCADE,
    SUPPORT_HANDOVER_STORE_KEY,
)
from .coordinator import BatteryManagerCoordinator, effective_config
from .dc24_stability import ESS_MODE
from .debug_utils import format_hourly_details_table, format_learned_profiles_table
from .downloads import KEY as DOWNLOADS_KEY
from .downloads import setup_downloads
from .entity import ensure_devices
from .market import CONF_MARKET_ENABLED
from .runtime import BatteryManagerConfigEntry
from .schema_compat import vol

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.SENSOR,
    Platform.SWITCH,
]

# Config-entry-only integration; async_setup exists for the card and the
# authenticated download endpoint.
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

CARD_FILENAME = "battery-manager-forecast-card.js"
CARD_URL = f"/{DOMAIN}/{CARD_FILENAME}"

_OWNER = f"{DOMAIN}.control_owner"
_EXPORT_SUBDIR = "battery_manager"
_ALLOWED_EXPORT_SUFFIXES = frozenset({".txt", ".json"})

# Config keys removed in v2 (see docs/REQUIREMENTS.md, breaking change accepted)
_REMOVED_KEYS = {
    "ac_additional_load_w",
    "controller_target_soc_percent",
    "target_soc_percent",
    "controller_max_threshold_percent",
}


def _validate_file_path(file_path: str, base_dir: Path) -> Path:
    """Validate a user-provided path to prevent directory traversal.

    `base_dir` is the hard ceiling: nothing outside it is writable. On top of
    containment, HA-internal state (.storage) and anything but the documented
    export formats (.txt/.json) are refused — the export contains learned
    household behaviour and must never overwrite HA state or become an
    attacker-planted config file.
    """
    try:
        if "\0" in file_path:
            raise ValueError("Path contains null bytes")
        if base_dir.is_symlink():
            raise ValueError("The export directory cannot be a symbolic link")
        resolved_path = Path(file_path).resolve()
        resolved_base = base_dir.resolve()
        # Proper path containment: a string startswith() would also accept a
        # sibling dir sharing the prefix (e.g. '/config/exports_evil' vs
        # '/config/exports'). is_relative_to compares path components.
        if resolved_path != resolved_base and not resolved_path.is_relative_to(
            resolved_base
        ):
            raise ValueError(
                f"Path '{file_path}' is outside allowed directory '{base_dir}'"
            )
        if ".storage" in resolved_path.parts:
            raise ValueError("Path must not touch HA internal state (.storage)")
        if resolved_path.suffix.lower() not in _ALLOWED_EXPORT_SUFFIXES:
            raise ValueError(
                f"Unsupported file extension '{resolved_path.suffix}' — "
                "only .txt and .json are allowed"
            )
        filename = resolved_path.name
        if filename.startswith(".") or "/" in filename or "\\" in filename:
            raise ValueError(f"Invalid filename: {filename}")
        return resolved_path
    except (OSError, RuntimeError) as err:
        raise ValueError(f"Invalid path: {err}") from err


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve the bundled Lovelace card and register it as a resource.

    The card ships inside the integration (frontend/), so users get the SOC
    forecast chart without installing anything from HACS frontend. The card
    is optional sugar: any failure here must never break the planner setup.
    """
    from .appliance_api import async_register_appliance_api

    async_register_appliance_api(hass)
    panel.async_register_api(hass)
    _register_services(hass)
    try:
        await _async_setup_card(hass)
    except Exception:
        _LOGGER.warning("Could not register the bundled dashboard card", exc_info=True)
    try:
        version = (await async_get_integration(hass, DOMAIN)).version
        await setup_downloads(hass, f"{CARD_URL}?v={version}")
    except Exception:
        _LOGGER.warning("Could not register private downloads", exc_info=True)
    return True


async def _async_setup_card(hass: HomeAssistant) -> None:
    """Register the static path and schedule the resource registration."""
    integration = await async_get_integration(hass, DOMAIN)
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                CARD_URL,
                str(Path(__file__).parent / "frontend" / CARD_FILENAME),
                True,
            )
        ]
    )
    # The versioned URL busts browser and companion-app caches on updates.
    versioned_url = f"{CARD_URL}?v={integration.version}"

    async def _on_started(_event: Event | None = None) -> None:
        try:
            await _async_register_card_resource(hass, versioned_url)
        except Exception:
            _LOGGER.warning(
                "Could not register the dashboard card resource", exc_info=True
            )

    if hass.is_running:
        await _on_started()
    else:
        # Wait for full startup so the resource collection exists and is
        # safe to modify.
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, _on_started)


async def _async_register_card_resource(
    hass: HomeAssistant, versioned_url: str
) -> None:
    """Add or update the card module in the Lovelace resource registry."""
    lovelace = hass.data.get("lovelace")
    resources = getattr(lovelace, "resources", None)
    if not isinstance(resources, ResourceStorageCollection):
        # Dashboard resources managed via YAML (or no lovelace at all):
        # no storage collection to write to — load the module globally.
        if "frontend" in hass.config.components:
            add_extra_js_url(hass, versioned_url)
        return
    # Creating an item on a not-yet-loaded collection would wipe the
    # user's resource list (home-assistant/core#165767) — load first.
    if not resources.loaded:
        await resources.async_load()
        resources.loaded = True
    for item in resources.async_items():
        url = item.get("url", "")
        if url.split("?")[0] == CARD_URL:
            if url != versioned_url:
                await resources.async_update_item(item["id"], {"url": versioned_url})
                _LOGGER.info("Updated card resource to %s", versioned_url)
            return
    await resources.async_create_item({"res_type": "module", "url": versioned_url})
    _LOGGER.info("Registered card resource %s", versioned_url)


def _register_services(hass: HomeAssistant) -> None:
    """Integration actions exist for the whole HA lifecycle."""
    grid_charge.register(hass)
    export_schema = vol.Schema(
        {
            vol.Optional("entry_id"): str,
            vol.Optional("file_path"): str,
            vol.Optional("download", default=False): bool,
            vol.Optional(CONF_AS_TABLE, default=True): bool,
        }
    )
    if not hass.services.has_service(DOMAIN, SERVICE_EXPORT_HOURLY_DETAILS):

        async def export_service(call: ServiceCall) -> None:
            await _async_export_hourly_details(hass, call)

        hass.services.async_register(
            DOMAIN,
            SERVICE_EXPORT_HOURLY_DETAILS,
            export_service,
            schema=export_schema,
        )
    if not hass.services.has_service(DOMAIN, SERVICE_EXPORT_LEARNED_PROFILES):

        async def export_profiles_service(call: ServiceCall) -> None:
            await _async_export_learned_profiles(hass, call)

        hass.services.async_register(
            DOMAIN,
            SERVICE_EXPORT_LEARNED_PROFILES,
            export_profiles_service,
            schema=export_schema,
        )
    if not hass.services.has_service(DOMAIN, "correct_absence"):

        async def correct_absence(call: ServiceCall) -> dict | None:
            _, target = _service_coordinator(hass, call)
            preview = call.data["preview"]
            options = {"preview": True} if preview else {}
            try:
                response = await target.learner.async_correct_absence(
                    dt_util.as_utc(call.data["start"]),
                    dt_util.as_utc(call.data["end"]),
                    **options,
                )
            except ValueError as err:
                raise ServiceValidationError(str(err)) from err
            except OSError as err:
                raise HomeAssistantError(
                    "Could not save the absence correction"
                ) from err
            if not preview:
                await target.async_request_refresh()
            return response if call.return_response else None

        hass.services.async_register(
            DOMAIN,
            "correct_absence",
            correct_absence,
            schema=vol.Schema(
                {
                    vol.Required("entry_id"): vol.All(str, vol.Length(min=1)),
                    vol.Required("start"): cv.datetime,
                    vol.Required("end"): cv.datetime,
                    vol.Optional("preview", default=False): cv.boolean,
                }
            ),
            supports_response=SupportsResponse.OPTIONAL,
        )
    if not hass.services.has_service(DOMAIN, "revert_absence"):

        async def revert_absence(call: ServiceCall) -> dict | None:
            _, target = _service_coordinator(hass, call)
            preview = call.data["preview"]
            try:
                response = await target.learner.async_revert_absence(
                    call.data["correction_id"], preview=preview
                )
            except ValueError as err:
                raise ServiceValidationError(str(err)) from err
            except OSError as err:
                raise HomeAssistantError(
                    "Could not save the absence correction"
                ) from err
            if not preview:
                await target.async_request_refresh()
            return response if call.return_response else None

        hass.services.async_register(
            DOMAIN,
            "revert_absence",
            revert_absence,
            schema=vol.Schema(
                {
                    vol.Required("entry_id"): vol.All(str, vol.Length(min=1)),
                    vol.Required("correction_id"): vol.All(str, vol.Length(min=1)),
                    vol.Optional("preview", default=False): cv.boolean,
                }
            ),
            supports_response=SupportsResponse.OPTIONAL,
        )
    if not hass.services.has_service(DOMAIN, SERVICE_REPAIR_CONSUMPTION_HISTORY):

        async def repair_history_service(call: ServiceCall) -> None:
            _, target = _service_coordinator(hass, call)
            try:
                await target.learner.async_repair_history(call.data["since"])
            except ValueError as err:
                raise ServiceValidationError(str(err)) from err
            except OSError as err:
                raise HomeAssistantError("Could not save consumption history") from err
            await target.async_request_refresh()

        hass.services.async_register(
            DOMAIN,
            SERVICE_REPAIR_CONSUMPTION_HISTORY,
            repair_history_service,
            schema=vol.Schema(
                {vol.Optional("entry_id"): str, vol.Required("since"): cv.date}
            ),
        )
    if not hass.services.has_service(DOMAIN, SERVICE_TEST_CASCADE_TERMINAL):

        async def test_cascade_terminal_service(call: ServiceCall) -> None:
            target, cascade_id = _cascade_service_target(hass, call)
            await target.cascade_manager.async_test_terminal(cascade_id)

        hass.services.async_register(
            DOMAIN,
            SERVICE_TEST_CASCADE_TERMINAL,
            test_cascade_terminal_service,
            schema=vol.All(
                vol.Schema(
                    {
                        vol.Optional("entry_id"): str,
                        vol.Optional("device_id"): str,
                        vol.Optional("cascade_id"): str,
                    }
                ),
                _validate_cascade_service_target,
            ),
        )


async def async_setup_entry(
    hass: HomeAssistant, entry: BatteryManagerConfigEntry
) -> bool:
    """Set up Battery Manager from a config entry."""
    # HA's single-entry guard covers new flows. Persisted duplicates must
    # never start a second owner, even during concurrent startup.
    entries = hass.config_entries.async_entries(
        DOMAIN, include_ignore=False, include_disabled=False
    )
    issue = f"duplicate_entry_{entry.entry_id}"
    if (
        _OWNER in hass.data
        or (entries and entries[0].entry_id != entry.entry_id)
        or any(key != entry.entry_id for key in hass.data.get(DOMAIN, {}))
    ):
        ir.async_create_issue(
            hass,
            DOMAIN,
            issue,
            is_fixable=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key="duplicate_entry",
        )
        return False
    ir.async_delete_issue(hass, DOMAIN, issue)
    # disabled_by can change before async_unload_platforms completes.
    # Keep the actuator reservation separate from the public service index.
    hass.data[_OWNER] = entry.entry_id
    ready = False
    try:
        coordinator = BatteryManagerCoordinator(hass, entry, defer_startup=True)
        try:
            ready = await _async_setup_coordinator(hass, entry, coordinator)
            return ready
        except BaseException:
            try:
                await coordinator.async_cancel_actuation_tasks()
            finally:
                coordinator.cleanup()
            await coordinator.async_flush_final_state()
            raise
    finally:
        if not ready:
            hass.data.pop(_OWNER, None)


# The options form materializes these implicit defaults on the first submit.
# Only compare known equivalents. In particular 0 W is not an absent limit.
_FORM_DEFAULTS = {
    "grid_charge_enabled": False,
    "grid_charge_takeover": False,
    grid_settings.BASELINE: 0,
    CONF_MARKET_ENABLED: True,
    CONF_AC_BALANCE_IN: [],
    CONF_AC_BALANCE_OUT: [],
    CONF_DC_BALANCE_IN: [],
    CONF_DC_BALANCE_OUT: [],
    ESS_MODE: False,
    CONF_DC24_MEASURE_EFFICIENCY: False,
    "presence_mode": "off",
    "presence_high": [],
    "presence_normal": [],
    "presence_low": [],
    "presence_support": [],
    "presence_empty_minutes": 15,
    "presence_vacation_hours": 12,
    "presence_visit_minutes": 30,
}


async def _async_setup_coordinator(
    hass: HomeAssistant,
    entry: BatteryManagerConfigEntry,
    coordinator: BatteryManagerCoordinator,
) -> bool:
    """Restore persistent state and expose one entry before initial planning."""
    coordinator.start_passive_feedback()
    # Device sw_version from the manifest (single source of truth, no drift).
    # Integration.version is an AwesomeVersion — DeviceInfo needs a plain str.
    _mf_version = (await async_get_integration(hass, DOMAIN)).version
    coordinator.integration_version = str(_mf_version) if _mf_version else None
    entry.runtime_data = coordinator
    # Bind the HA devices before restoring actor ownership. The platforms will
    # attach to these same devices, including disabled ones.
    ensure_devices(hass, entry, coordinator.integration_version)
    coordinator.start_load_device_monitor()

    async def _on_stop(_event: Event) -> None:
        await coordinator.grid_charge.close()
        coordinator.quality.begin_ha_shutdown()
        coordinator.presence.stop()
        await coordinator.async_cancel_actuation_tasks()
        await coordinator.learner.async_flush_presence()
        coordinator.cleanup()
        await coordinator.async_flush_final_state()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _on_stop)
    )

    # Restore state before exposing entities. The first economic plan runs
    # after platform setup; CPU work must never block entry initialization.
    await coordinator.async_load_persistent_state()
    if coordinator.actuation_stopped():
        return False
    coordinator.appliances.start()
    await coordinator.async_recover_power_calibration()
    if coordinator.actuation_stopped():
        return False
    await coordinator.cascade_manager.async_recover_terminal_tests()
    if coordinator.actuation_stopped():
        return False
    coordinator.async_set_updated_data({"valid": False, "startup_pending": True})

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if coordinator.actuation_stopped():
        return False
    # After the platforms: the learner looks up the vacation switch entity.
    await coordinator.grid_charge.start()
    coordinator.presence.start()
    coordinator.async_setup_learning()
    # Compare immutable loaded bindings, not the live entry which HA replaces
    # before notifying us. Never short-circuit a simultaneous topology edit.
    loaded_title = entry.title
    loaded_data = entry.data

    def bindings():
        # HA mutates ConfigSubentry in place. Keep the original data mappings
        # and scalar metadata, not references to the mutable wrappers.
        return {
            key: (sub.title, sub.unique_id, sub.subentry_type, sub.data)
            for key, sub in entry.subentries.items()
        }

    loaded_subentries = bindings()
    live_options = {
        CONF_WARNING_NOTIFY_TARGETS,
        CONF_WARNING_NOTIFY_ON_RESOLVE,
        *DISPLAY_SENSOR_SOURCES,
    }
    if coordinator.raw_config.get(CONF_DC24_MEASURE_EFFICIENCY):
        # A meter change must also rebuild live listeners and retire all
        # evidence gathered from the previous pair before a transfer.
        live_options.difference_update(
            ("dcdc_input_power_entity", "dcdc_output_power_entity")
        )

    async def updated(
        hass: HomeAssistant, updated_entry: BatteryManagerConfigEntry
    ) -> None:
        effective = effective_config(updated_entry)
        changed = {
            key
            for key in effective.keys() | coordinator.raw_config.keys()
            if effective.get(key, _FORM_DEFAULTS.get(key))
            != coordinator.raw_config.get(key, _FORM_DEFAULTS.get(key))
        }
        if (
            changed <= live_options
            and updated_entry.title == loaded_title
            and loaded_data == updated_entry.data
            and loaded_subentries == bindings()
            and hass.data.get(DOMAIN, {}).get(updated_entry.entry_id) is coordinator
            and not coordinator.actuation_stopped()
        ):
            coordinator.raw_config.update({key: effective.get(key) for key in changed})
            if display := changed.intersection(DISPLAY_SENSOR_SOURCES):
                panel.update_display(coordinator, display)
            return
        # Entry subentries already contain the new bindings. Never transfer an
        # outstanding purchase across a device, authority or baseline change.
        if (
            loaded_subentries != bindings()
            or not effective.get("grid_charge_enabled")
            or changed.intersection((grid_settings.TAKEOVER, grid_settings.BASELINE))
        ):
            coordinator.grid_charge.invalidated = True
        await hass.config_entries.async_reload(updated_entry.entry_id)

    entry.async_on_unload(entry.add_update_listener(updated))
    coordinator._initial_refresh_task = entry.async_create_background_task(
        hass, coordinator.async_initial_refresh(), name="battery_manager_initial_plan"
    )
    # Platforms use entry.runtime_data. Only publish the ready service
    # target once every recovery step has succeeded.
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    try:
        await panel.async_setup_entry(
            coordinator, f"{CARD_URL}?v={coordinator.integration_version}"
        )
    except Exception:
        _LOGGER.warning("Could not register the Battery Manager sidebar", exc_info=True)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: BatteryManagerConfigEntry
) -> bool:
    """Unload a config entry."""
    coordinator: BatteryManagerCoordinator = hass.data[DOMAIN][entry.entry_id]
    if not await coordinator.grid_charge.close():
        return False
    hass.data[DOMAIN].pop(entry.entry_id)
    unload_ok = False
    try:
        unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    finally:
        if not unload_ok:
            hass.data[DOMAIN][entry.entry_id] = coordinator
            coordinator.grid_charge.closed = False
            await coordinator.grid_charge.start()
    if unload_ok:
        coordinator.presence.stop()
        coordinator.learner.async_unschedule()
        # Cancel in-flight actuation tasks BEFORE the flush so none can mutate
        # the persisted state after the flush captures the payload (review #7).
        await coordinator.async_cancel_actuation_tasks()
        # Flush any pending delayed save before teardown: a config-entry reload
        # does not fire EVENT_HOMEASSISTANT_FINAL_WRITE, so the persisted
        # support-mode / caused-off record would otherwise be lost if the
        # reload beats the 10 s delayed write (review round 3).
        await coordinator.async_flush_final_state()
        try:
            await coordinator.learner.async_flush_presence()
        except OSError:
            _LOGGER.exception(
                "Could not save final consumption history for %s", entry.entry_id
            )
        coordinator.learner.close()
        coordinator.cleanup()
        hass.data.pop(_OWNER, None)
        if not hass.data[DOMAIN]:
            hass.data.pop(DOMAIN)

    return unload_ok


async def _async_retire_removed_entry(
    hass: HomeAssistant,
    entry: BatteryManagerConfigEntry,
    coordinator: BatteryManagerCoordinator,
) -> None:
    """Detach a forcibly removed entry while preserving its owned stops."""
    entries = hass.data.get(DOMAIN)
    if entries is not None and entries.get(entry.entry_id) is coordinator:
        del entries[entry.entry_id]
        if not entries and hass.data.get(DOMAIN) is entries:
            hass.data.pop(DOMAIN)

    def still_owns_entry() -> bool:
        current = hass.data.get(DOMAIN, {}).get(entry.entry_id)
        return (current is None or current is coordinator) and hass.data.get(
            _OWNER
        ) == entry.entry_id

    async def finish_removal() -> None:
        if not still_owns_entry():
            return
        await _async_remove_entry_storage(hass, entry, coordinator)
        if still_owns_entry():
            hass.data.pop(_OWNER)

    grid = coordinator.grid_charge
    await grid.prepare_retirement()
    try:
        coordinator.presence.stop()
        coordinator.learner.async_unschedule()
        await coordinator.async_cancel_actuation_tasks()
        await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
        # HA skips its registered unload callbacks when live unload fails,
        # even though removal has already deleted the config entry.
        await entry._async_process_on_unload(hass)
        await coordinator.async_shutdown()
        await coordinator.async_flush_final_state()
        await coordinator.learner.async_flush_presence()
    finally:
        coordinator.cleanup()
        coordinator.learner.close()
        if still_owns_entry():
            grid.resume_retirement(finish_removal)
            await grid.tick()


async def async_remove_entry(
    hass: HomeAssistant, entry: BatteryManagerConfigEntry
) -> None:
    """Clean up the per-entry storage (SOC cache, learned profiles)."""
    coordinator = getattr(entry, "runtime_data", None)
    grid_store = Store[dict[str, object]](
        hass, 1, f"{DOMAIN}.grid_charge.{entry.entry_id}"
    )
    if coordinator is not None and (
        hass.data.get(DOMAIN, {}).get(entry.entry_id) is coordinator
        or coordinator.grid_storage.paths
    ):
        # HA can remove a config entry after refusing to unload it. Keep
        # the live rollback and its evidence until the input is safe.
        await _async_retire_removed_entry(hass, entry, coordinator)
        if not coordinator.grid_charge.closed:
            _LOGGER.warning(
                "Kept battery manager data for pending grid storage cleanup"
            )
        return
    journal = await grid_store.async_load()
    if journal and journal.get("storage"):
        _LOGGER.warning("Kept battery manager data for pending grid storage cleanup")
        return
    await _async_remove_entry_storage(hass, entry, coordinator)


async def _async_remove_entry_storage(
    hass: HomeAssistant,
    entry: BatteryManagerConfigEntry,
    coordinator: BatteryManagerCoordinator | None,
) -> None:
    ir.async_delete_issue(hass, DOMAIN, f"duplicate_entry_{entry.entry_id}")
    await Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}").async_remove()
    await Store(hass, 1, f"{DOMAIN}.quality.{entry.entry_id}").async_remove()
    await Store(
        hass, STORAGE_VERSION, f"{DOMAIN}.{FEEDIN_BOOKING_STORE_KEY}.{entry.entry_id}"
    ).async_remove()
    await Store(
        hass, 1, f"{DOMAIN}.{SUPPORT_HANDOVER_STORE_KEY}.{entry.entry_id}"
    ).async_remove()
    from .archive_storage import ArchiveStorage

    await ArchiveStorage(hass, entry.entry_id).async_remove()
    if coordinator is not None:
        coordinator.learner.close()
        await coordinator.learner.async_remove()
    else:
        await Store(
            hass,
            LEARNED_STORE_MAJOR,
            f"{DOMAIN}.{LEARNED_STORE_KEY}.{entry.entry_id}",
        ).async_remove()
    await Store(hass, 1, f"{DOMAIN}.grid_charge.{entry.entry_id}").async_remove()


async def async_migrate_entry(
    hass: HomeAssistant, entry: BatteryManagerConfigEntry
) -> bool:
    """Migrate v1 entries: same base keys, removed controller/additional-load keys."""
    if entry.version > 2:
        return False
    if entry.version == 1:
        data = {k: v for k, v in entry.data.items() if k not in _REMOVED_KEYS}
        options = {k: v for k, v in entry.options.items() if k not in _REMOVED_KEYS}
        hass.config_entries.async_update_entry(
            entry, data=data, options=options, version=2
        )
        _LOGGER.info("Migrated Battery Manager entry to version 2")
    if entry.version == 2 and entry.minor_version < 2:
        # Stufe 2 (D-C7): the learning-window default widened from 42 to
        # 120 days. vol.Required auto-persisted the old default into the
        # options, so only the exact old default is raised — deliberate
        # operator choices stay untouched.
        options = dict(entry.options)
        for container in (options,):
            if container.get(CONF_LEARNING_WINDOW_DAYS) == 42:
                container[CONF_LEARNING_WINDOW_DAYS] = 120
        hass.config_entries.async_update_entry(entry, options=options, minor_version=2)
        _LOGGER.info("Migrated Battery Manager entry to version 2.2")
    if entry.version == 2 and entry.minor_version < 3:
        # v0.7.13: the grid-support escalation switched from soc_min-derived
        # thresholds to four ABSOLUTE SOC values. The new absolute DEFAULT_CONFIG
        # values (10/11/5.5/10) are only neutral for the default battery config
        # (soc_min 5 %); a pre-0.7.13 entry with a different soc_min would
        # otherwise silently change (or disable) its grid support. Backfill the
        # exact legacy-equivalent thresholds, computed from the entry's own
        # soc_min/buffer, so the upgrade never moves the switch points.
        escalation_keys = (
            CONF_SUPPORT_DC24_ACTIVATE_SOC,
            CONF_SUPPORT_DC24_RECOVERY_SOC,
            CONF_SUPPORT_DC48_ACTIVATE_SOC,
            CONF_SUPPORT_DC48_RECOVERY_SOC,
        )
        already_set = any(
            k in entry.data or k in entry.options for k in escalation_keys
        )
        if already_set:
            hass.config_entries.async_update_entry(entry, minor_version=3)
        else:
            merged = {**DEFAULT_CONFIG, **entry.data, **entry.options}
            soc_min = float(merged["battery_min_soc_percent"])
            buffer = float(merged["soc_buffer_percent"])
            floor = soc_min + buffer
            options = dict(entry.options)
            options[CONF_SUPPORT_DC24_ACTIVATE_SOC] = floor
            options[CONF_SUPPORT_DC24_RECOVERY_SOC] = floor + 1.0
            options[CONF_SUPPORT_DC48_ACTIVATE_SOC] = soc_min + 0.5
            options[CONF_SUPPORT_DC48_RECOVERY_SOC] = floor
            hass.config_entries.async_update_entry(
                entry, options=options, minor_version=3
            )
        _LOGGER.info("Migrated Battery Manager entry to version 2.3")
    if entry.version == 2 and entry.minor_version < 4:
        _migrate_to_subentry_devices(hass, entry)
        hass.config_entries.async_update_entry(entry, minor_version=4)
        _LOGGER.info("Migrated Battery Manager entry to version 2.4")
    if entry.version == 2 and entry.minor_version < 5:
        # The original voltage-gate rollout auto-persisted 100 % as its neutral
        # default.  It is indistinguishable from an explicit selection, so move
        # only that exact legacy value to the new physical default; every
        # calibrated value below 100 % remains operator-owned and untouched.
        data = dict(entry.data)
        options = dict(entry.options)
        if options.get(CONF_GATE_SOC_PERCENT) == 100.0:
            options[CONF_GATE_SOC_PERCENT] = 40.0
        elif (
            CONF_GATE_SOC_PERCENT not in options
            and data.get(CONF_GATE_SOC_PERCENT) == 100.0
        ):
            data[CONF_GATE_SOC_PERCENT] = 40.0
        hass.config_entries.async_update_entry(
            entry, data=data, options=options, minor_version=5
        )
        _LOGGER.info("Migrated Battery Manager entry to version 2.5")
    return True


def _migrate_to_subentry_devices(
    hass: HomeAssistant, entry: BatteryManagerConfigEntry
) -> None:
    """Move subentry entity rows onto per-subentry devices (entry version 2.4).

    HA 2026.8.0 enforces one device per config subentry (core PR #175785, no
    compat shim; telegram_bot migration: core PR #176606). Before, every
    entity shared the single entry device, so existing registry rows of
    subentry entities point at the main device — with config_subentry_id=None
    (pre-v0.7.19 installs) or already set (v0.7.19+). Both cases are re-pointed
    to a new device per subentry; entity ids and unique ids stay stable, so
    dashboards keep working. Rows removed by the broken 2026.8.0 ping-pong are
    NOT touched: they linger as deleted registry entries and are resurrected
    with their original entity id when the fixed setup re-adds them.
    """
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    # Identifiers can be shared across entries in newer HA installations.
    main = next(
        (
            device
            for device in dr.async_entries_for_config_entry(dev_reg, entry.entry_id)
            if (DOMAIN, entry.entry_id) in device.identifiers
        ),
        None,
    )
    if main is None:
        return  # never fully set up — devices are created on first setup
    for subentry_id, subentry in entry.subentries.items():
        sub_device = dev_reg.async_get_or_create(
            config_entry_id=entry.entry_id,
            config_subentry_id=subentry_id,
            identifiers={(DOMAIN, f"{entry.entry_id}_{subentry_id}")},
            name=subentry.title,
            via_device_id=main.id,
        )
        # Subentry entity unique ids all END with their subentry id
        # (load_/load_power_warning_/load_runtime_/load_runtime_reset_/
        # load_control_/appliance_<subentry_id>); entry-level keys never do.
        for row in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
            if row.unique_id.endswith(subentry_id) and (
                row.device_id != sub_device.id or row.config_subentry_id != subentry_id
            ):
                ent_reg.async_update_entity(
                    row.entity_id,
                    device_id=sub_device.id,
                    config_subentry_id=subentry_id,
                )
    # Detach the main device from any subentry LAST: the 2026.8.0 ping-pong may
    # have left it scoped to the last-added subentry, and clearing that scope
    # while rows still reference it makes the entity registry remove them
    # (async_device_modified on the device update event). After the re-pointing
    # above no row on the main device carries a subentry scope anymore.
    if main.config_subentry_id is not None:
        dev_reg.async_update_device(main.id, new_config_subentry_id=None)


def _service_coordinator(
    hass: HomeAssistant, call: ServiceCall
) -> tuple[str, BatteryManagerCoordinator]:
    """Resolve the target coordinator for an integration action.

    Failures raise instead of only logging: an action that silently does
    nothing leaves the operator believing it happened.
    """
    domain_data: dict[str, BatteryManagerCoordinator] = hass.data.get(DOMAIN, {})
    if not domain_data:
        raise ServiceValidationError(
            "No Battery Manager entry is set up",
            translation_domain=DOMAIN,
            translation_key="entry_not_setup",
        )
    entry_id = call.data.get("entry_id") or next(iter(domain_data))
    coordinator = domain_data.get(entry_id)
    if coordinator is None:
        raise ServiceValidationError(
            f"Unknown entry_id: {entry_id}",
            translation_domain=DOMAIN,
            translation_key="unknown_entry",
            translation_placeholders={"value0": f"{entry_id}"},
        )
    return entry_id, coordinator


def _export_coordinator(
    hass: HomeAssistant, call: ServiceCall
) -> tuple[str, BatteryManagerCoordinator]:
    """Backward-compatible export helper retained for focused unit tests."""
    return _service_coordinator(hass, call)


def _validate_cascade_service_target(data: dict[str, object]) -> dict[str, object]:
    """Require one UI device or the backward-compatible raw cascade ID."""
    if not data.get("device_id") and not data.get("cascade_id"):
        raise vol.Invalid("device_id or cascade_id is required")
    return data


def _cascade_service_target(
    hass: HomeAssistant, call: ServiceCall
) -> tuple[BatteryManagerCoordinator, str]:
    """Resolve a selected cascade device or a legacy raw subentry ID."""
    device_id = call.data.get("device_id")
    if device_id:
        device = dr.async_get(hass).async_get(device_id)
        if device is None or device.config_subentry_id is None:
            raise ServiceValidationError(
                f"Unknown cascade device_id: {device_id}",
                translation_domain=DOMAIN,
                translation_key="unknown_cascade_device",
                translation_placeholders={"value0": f"{device_id}"},
            )
        entry_id = device.config_entry_id
        if (
            requested_entry := call.data.get("entry_id")
        ) and requested_entry != entry_id:
            raise ServiceValidationError(
                f"Selected cascade device does not belong to entry_id {requested_entry}",
                translation_domain=DOMAIN,
                translation_key="cascade_entry_mismatch",
                translation_placeholders={"value0": f"{requested_entry}"},
            )
        coordinator = hass.data.get(DOMAIN, {}).get(entry_id)
        if coordinator is None:
            raise ServiceValidationError(
                f"Battery Manager entry for device is not set up: {entry_id}",
                translation_domain=DOMAIN,
                translation_key="device_entry_not_setup",
                translation_placeholders={"value0": f"{entry_id}"},
            )
        cascade_id = device.config_subentry_id
    else:
        _entry_id, coordinator = _service_coordinator(hass, call)
        cascade_id = call.data["cascade_id"]
    cascade = coordinator.entry.subentries.get(cascade_id)
    if cascade is None or cascade.subentry_type != SUBENTRY_TYPE_CASCADE:
        raise ServiceValidationError(
            f"Selected target is not a storage cascade: {cascade_id}",
            translation_domain=DOMAIN,
            translation_key="not_cascade",
            translation_placeholders={"value0": f"{cascade_id}"},
        )
    if (raw_id := call.data.get("cascade_id")) and raw_id != cascade_id:
        raise ServiceValidationError(
            f"Selected cascade device does not match cascade_id {raw_id}",
            translation_domain=DOMAIN,
            translation_key="cascade_mismatch",
            translation_placeholders={"value0": f"{raw_id}"},
        )
    return coordinator, cascade_id


async def _async_write_export(
    hass: HomeAssistant, call: ServiceCall, content: str, default_name: str
) -> None:
    """Keep anonymous actions local and authenticated downloads private."""
    config_dir = Path(hass.config.config_dir)
    user_id = call.context.user_id if call.data.get("download") else None
    base_dir = config_dir / _EXPORT_SUBDIR
    file_path = call.data.get("file_path") or str(base_dir / default_name)
    # Accept legacy download names without ever writing to the public tree.
    legacy = config_dir / "www" / _EXPORT_SUBDIR
    if call.data.get("download") and Path(file_path).is_relative_to(legacy):
        file_path = str(base_dir / Path(file_path).relative_to(legacy))
    try:
        target = await hass.async_add_executor_job(
            _validate_file_path, file_path, base_dir
        )
    except ValueError as err:
        raise ServiceValidationError(
            f"Refusing to export: {err}",
            translation_domain=DOMAIN,
            translation_key="export_refused",
            translation_placeholders={"value0": f"{err}"},
        ) from err

    def _write() -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    try:
        if user_id:
            downloads = hass.data.get(DOWNLOADS_KEY)
            if downloads is None:
                raise OSError("Private downloads unavailable")
            await downloads.create(user_id, target.name, content)
            return
        await hass.async_add_executor_job(_write)
    except OSError as err:  # pragma: no cover
        raise HomeAssistantError(
            f"Failed to write export: {err}",
            translation_domain=DOMAIN,
            translation_key="export_write_failed",
            translation_placeholders={"value0": f"{err}"},
        ) from err

    _LOGGER.info("Export written to %s", target)


async def _async_export_hourly_details(hass: HomeAssistant, call: ServiceCall) -> None:
    """Write the last plan's hourly details to a file."""
    entry_id, coordinator = _service_coordinator(hass, call)

    details = coordinator.get_last_hourly_details()
    if not details:
        raise HomeAssistantError(
            "No hourly details available yet — the planner has not produced "
            "a plan since startup",
            translation_domain=DOMAIN,
            translation_key="no_hourly_details",
        )

    if call.data.get(CONF_AS_TABLE, True):
        content = format_hourly_details_table(details, hass.config.language)
    else:
        content = "\n".join(json.dumps(row) for row in details)
    await _async_write_export(
        hass, call, content, f"battery_manager_hourly_{entry_id}.txt"
    )


async def _async_export_learned_profiles(
    hass: HomeAssistant, call: ServiceCall
) -> None:
    """Write the learned consumption profiles to a file (CONSUMPTION_FORECAST)."""
    entry_id, coordinator = _service_coordinator(hass, call)

    snapshot = coordinator.learner.export_snapshot()
    # A fresh learner stores {"ac": None, "dc": None} — truthy but empty, so
    # the check must look at the per-path bins, not the container.
    profiles = snapshot.get("profiles") or {}
    if not any(profiles.values()):
        raise HomeAssistantError(
            "No learned consumption profiles available yet — the learner "
            "needs long-term statistics first",
            translation_domain=DOMAIN,
            translation_key="no_learned_profiles",
        )
    if call.data.get(CONF_AS_TABLE, True):
        content = format_learned_profiles_table(snapshot, hass.config.language)
    else:
        content = json.dumps(snapshot, indent=2, ensure_ascii=False)
    await _async_write_export(
        hass, call, content, f"battery_manager_profiles_{entry_id}.txt"
    )
