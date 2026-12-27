"""Private export boundaries, authenticated downloads and HA service results."""

import json
import os
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigSubentry
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_get_persistent_notifications,
)

from custom_components.battery_manager import (
    _cascade_service_target,
    _export_coordinator,
    _validate_cascade_service_target,
    _validate_file_path,
)
from custom_components.battery_manager.const import (
    CONF_PV_FORECAST_DAY_AFTER,
    CONF_PV_FORECAST_TODAY,
    CONF_PV_FORECAST_TOMORROW,
    CONF_SOC_ENTITY,
    DOMAIN,
    SERVICE_EXPORT_HOURLY_DETAILS,
    SERVICE_EXPORT_LEARNED_PROFILES,
    SUBENTRY_TYPE_CASCADE,
    SUBENTRY_TYPE_LOAD,
)
from custom_components.battery_manager.schema_compat import vol

ENTRY_DATA = {
    CONF_SOC_ENTITY: "sensor.test_soc",
    CONF_PV_FORECAST_TODAY: "sensor.pv_today",
    CONF_PV_FORECAST_TOMORROW: "sensor.pv_tomorrow",
    CONF_PV_FORECAST_DAY_AFTER: "sensor.pv_day_after",
}

HOURLY_DETAILS = [{"datetime": "2026-07-30T10:00:00+00:00", "soc_percent": 55.0}]


@pytest.fixture
def hass_config_dir(hass_tmp_config_dir: str) -> str:
    """Isolate the exports in a per-test tmp dir — the phacc default is a
    shared testing_config dir inside the installed package."""
    return hass_tmp_config_dir


@pytest.fixture(autouse=True)
async def _unload_entries_after_test(hass):
    """Unload whatever the test set up (lingering-timer guard, same reason
    as in test_config_flow.py)."""
    yield
    await hass.async_block_till_done()
    for entry in hass.config_entries.async_entries(DOMAIN):
        await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def _setup_entry(hass):
    entry = MockConfigEntry(
        domain=DOMAIN, data=ENTRY_DATA, title="Battery Manager", version=2
    )
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.test_soc", "55", {"unit_of_measurement": "%"})
    for pv in ("sensor.pv_today", "sensor.pv_tomorrow", "sensor.pv_day_after"):
        hass.states.async_set(pv, "10.0", {"unit_of_measurement": "kWh"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _coordinator(hass, entry):
    return hass.data[DOMAIN][entry.entry_id]


async def test_export_writes_into_subdirectory(hass):
    """A valid export lands in <config>/battery_manager/, never in the
    config root (where e.g. .storage lives)."""
    entry = await _setup_entry(hass)
    _coordinator(hass, entry).data = {"hourly_details": HOURLY_DETAILS}

    await hass.services.async_call(
        DOMAIN, SERVICE_EXPORT_HOURLY_DETAILS, {}, blocking=True
    )

    config_dir = Path(hass.config.config_dir)
    target = (
        config_dir / "battery_manager" / f"battery_manager_hourly_{entry.entry_id}.txt"
    )
    assert target.is_file()
    assert target.read_text(encoding="utf-8")
    assert not (config_dir / f"battery_manager_hourly_{entry.entry_id}.txt").exists()


async def test_export_hourly_as_table_writes_ascii_table(hass):
    """as_table=True (the default): the file holds the formatted ASCII table
    (headers + the MM-DD HH:MM datetime rendering), not raw JSON."""
    entry = await _setup_entry(hass)
    coordinator = _coordinator(hass, entry)
    export = {"entry_id": entry.entry_id, "as_table": True}
    target = (
        Path(hass.config.config_dir)
        / "battery_manager"
        / f"battery_manager_hourly_{entry.entry_id}.txt"
    )
    coordinator.data = {"hourly_details": [{"datetime": "2026-07-29T09:00:00+00:00"}]}
    await hass.services.async_call(
        DOMAIN, SERVICE_EXPORT_HOURLY_DETAILS, export, blocking=True
    )
    assert "07-29 09:00" in target.read_text(encoding="utf-8")

    coordinator.data = {
        "hourly_details": [
            {
                "datetime": "2026-07-30T10:00:00+00:00",
                "initial_soc_percent": 55.0,
                "final_soc_percent": 61.5,
                "pv_production_wh": 842,
            },
            {
                "datetime": "2026-07-30T11:00:00+00:00",
                "initial_soc_percent": 61.5,
                "final_soc_percent": 58.2,
                "pv_production_wh": 0,
            },
        ]
    }
    await hass.services.async_call(
        DOMAIN, SERVICE_EXPORT_HOURLY_DETAILS, export, blocking=True
    )
    content = target.read_text(encoding="utf-8")
    assert "SOC in %" in content  # table header
    assert "07-30 10:00" in content  # datetime rendered as MM-DD HH:MM
    assert "+-" in content  # ASCII frame
    headers, *rows = [
        [cell.strip() for cell in line.strip("|").split("|")]
        for line in content.splitlines()
        if line.startswith("|")
    ]
    records = [dict(zip(headers, row, strict=True)) for row in rows]
    assert [
        (row["Time"], row["SOC in %"], row["SOC out %"], row["PV Wh"])
        for row in records
    ] == [
        ("07-30 10:00", "55.0", "61.5", "842"),
        ("07-30 11:00", "61.5", "58.2", "0"),
    ]


async def test_export_hourly_as_json_lines(hass):
    """as_table=False: one JSON document per hourly row (machine-readable)."""
    entry = await _setup_entry(hass)
    _coordinator(hass, entry).data = {"hourly_details": HOURLY_DETAILS}

    await hass.services.async_call(
        DOMAIN, SERVICE_EXPORT_HOURLY_DETAILS, {"as_table": False}, blocking=True
    )

    target = (
        Path(hass.config.config_dir)
        / "battery_manager"
        / f"battery_manager_hourly_{entry.entry_id}.txt"
    )
    content = target.read_text(encoding="utf-8")
    assert content == json.dumps(HOURLY_DETAILS[0])


async def test_export_accepts_uppercase_whitelisted_extension(hass):
    """The extension whitelist is case-insensitive (.JSON is allowed)."""
    entry = await _setup_entry(hass)
    _coordinator(hass, entry).data = {"hourly_details": HOURLY_DETAILS}
    config_dir = Path(hass.config.config_dir)
    custom = config_dir / "battery_manager" / "custom_export.JSON"

    await hass.services.async_call(
        DOMAIN,
        SERVICE_EXPORT_HOURLY_DETAILS,
        {"file_path": str(custom)},
        blocking=True,
    )

    assert custom.is_file()


@pytest.mark.parametrize(
    "path_template",
    [
        "{config}/../evil.txt",  # classic traversal out of the config dir
        "{config}/www/battery_manager/public.txt",
        "{config}/.storage/core.config_entries",  # the review's attack path
        "{config}/battery_manager/.storage/evil.txt",  # nested .storage component
    ],
)
async def test_export_rejects_unsafe_paths(hass, path_template):
    """Traversal and .storage paths raise ServiceValidationError and create
    nothing (previously they were only logged and could overwrite HA state)."""
    entry = await _setup_entry(hass)
    _coordinator(hass, entry).data = {"hourly_details": HOURLY_DETAILS}
    evil = Path(path_template.format(config=hass.config.config_dir))

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_EXPORT_HOURLY_DETAILS,
            {"file_path": str(evil)},
            blocking=True,
        )
    assert not evil.exists()


async def test_export_rejects_disallowed_extension(hass):
    """Only .txt/.json may be written — no .yaml/.storage-style files."""
    entry = await _setup_entry(hass)
    _coordinator(hass, entry).data = {"hourly_details": HOURLY_DETAILS}
    target = Path(hass.config.config_dir) / "battery_manager" / "evil.yaml"

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_EXPORT_HOURLY_DETAILS,
            {"file_path": str(target)},
            blocking=True,
        )
    assert not target.exists()


async def test_export_unknown_entry_id_raises(hass):
    """An unknown entry_id must fail the service call, not silently no-op."""
    await _setup_entry(hass)

    with pytest.raises(ServiceValidationError, match="Unknown entry_id"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_EXPORT_HOURLY_DETAILS,
            {"entry_id": "does_not_exist"},
            blocking=True,
        )


async def test_export_hourly_without_data_raises(hass):
    """No plan yet -> HomeAssistantError instead of a silent log line."""
    entry = await _setup_entry(hass)
    _coordinator(hass, entry).data = {}

    with pytest.raises(HomeAssistantError, match="No hourly details"):
        await hass.services.async_call(
            DOMAIN, SERVICE_EXPORT_HOURLY_DETAILS, {}, blocking=True
        )


async def test_export_learned_without_profiles_raises(hass):
    """A fresh learner (all profile bins None) has nothing worth exporting."""
    await _setup_entry(hass)

    with pytest.raises(HomeAssistantError, match="No learned consumption"):
        await hass.services.async_call(
            DOMAIN, SERVICE_EXPORT_LEARNED_PROFILES, {}, blocking=True
        )


async def test_export_learned_writes_json_snapshot(hass):
    """The selected entry exports its learned snapshot as private JSON."""
    entry = await _setup_entry(hass)
    coordinator = _coordinator(hass, entry)
    ac_hours = [100.0 + hour for hour in range(24)]
    computed_at = "2026-07-30T10:00:00+00:00"
    coordinator.learner.data.update(
        profiles={"ac": {"workday": ac_hours.copy()}, "dc": None},
        computed_at=computed_at,
        window_days=14,
    )

    await hass.services.async_call(
        DOMAIN,
        SERVICE_EXPORT_LEARNED_PROFILES,
        {"entry_id": entry.entry_id, "as_table": False},
        blocking=True,
    )

    target = (
        Path(hass.config.config_dir)
        / "battery_manager"
        / f"battery_manager_profiles_{entry.entry_id}.txt"
    )
    snapshot = json.loads(target.read_text(encoding="utf-8"))
    assert snapshot["profiles"] == {"ac": {"workday": ac_hours}, "dc": None}
    assert snapshot["computed_at"] == computed_at
    assert snapshot["window_days"] == 14


async def test_anonymous_download_stays_private_and_never_touches_legacy_tree(hass):
    public = Path(hass.config.config_dir) / "www" / DOMAIN
    foreign = public / "nested" / "notes.txt"
    foreign.parent.mkdir(parents=True)
    foreign.write_text("unrelated")
    os.utime(foreign, (1, 1))
    entry = await _setup_entry(hass)
    assert "battery-manager-download-legacy" in async_get_persistent_notifications(hass)
    _coordinator(hass, entry).data = {"hourly_details": HOURLY_DETAILS}
    await hass.services.async_call(
        DOMAIN, SERVICE_EXPORT_HOURLY_DETAILS, {"download": True}, blocking=True
    )
    assert foreign.read_text() == "unrelated"
    assert list(public.iterdir()) == [public / "nested"]
    private = Path(hass.config.config_dir) / DOMAIN
    assert (private / f"battery_manager_hourly_{entry.entry_id}.txt").read_text()


@pytest.mark.parametrize("linked_base", [False, True])
async def test_export_rejects_external_symlink(hass, tmp_path, linked_base):
    entry = await _setup_entry(hass)
    _coordinator(hass, entry).data = {"hourly_details": HOURLY_DETAILS}
    base = Path(hass.config.config_dir) / DOMAIN
    if linked_base:
        base = tmp_path / "isolated" / DOMAIN
        base.parent.mkdir()
        base.symlink_to(tmp_path, target_is_directory=True)
        with pytest.raises(ValueError, match="symbolic link"):
            _validate_file_path(str(base / "file.txt"), base)
        return
    link = base / "outside"
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_EXPORT_HOURLY_DETAILS,
            {"file_path": str(link / "file.txt")},
            blocking=True,
        )
    assert not (tmp_path / "file.txt").exists()


@pytest.mark.parametrize(
    ("language", "lifetime", "owner"),
    [("de", "Eine Stunde", "Konto"), ("en", "one hour", "signed-in account")],
)
async def test_download_bound_to_creator_and_independent_expiry(
    hass, hass_ws_client, hass_admin_user, freezer, language, lifetime, owner
):
    hass.config.language = language
    from homeassistant.core import Context

    from custom_components.battery_manager.downloads import KEY, Downloads

    entry = await _setup_entry(hass)
    _coordinator(hass, entry).data = {"hourly_details": HOURLY_DETAILS}
    registry = hass.data[KEY]
    ws = await hass_ws_client(hass)

    async def create(user_id):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_EXPORT_HOURLY_DETAILS,
            {
                "download": True,
                "as_table": False,
                "file_path": hass.config.path("www", DOMAIN, "reports", "ä #1.txt"),
            },
            blocking=True,
            context=Context(user_id=user_id),
        )
        return list(registry.entries)[-1]

    async def read(key):
        await ws.send_json_auto_id({"type": "battery_manager/download", "key": key})
        return await ws.receive_json()

    first = await create(hass_admin_user.id)
    notification = f"battery-manager-download-{first}"
    note = async_get_persistent_notifications(hass)[notification]
    assert f"/battery-manager-download/{first}" in note["message"]
    assert "/local/" not in note["message"]
    assert lifetime in note["message"] and owner in note["message"]
    assert not Path(hass.config.path("www", DOMAIN)).exists()
    assert not (await read("missing"))["success"]
    assert not (await read(await create("different-user")))["success"]
    result = (await read(first))["result"]
    assert result["name"] == "ä #1.txt" and "55" in result["content"]
    freezer.tick(timedelta(seconds=3599))
    assert (await read(first))["success"]
    second = await create(hass_admin_user.id)
    assert first != second
    freezer.tick(timedelta(seconds=1))
    assert not (await read(first))["success"]
    assert (await read(second))["success"]
    restored = Downloads(hass)
    await restored.restore()
    assert second in restored.entries
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
    await hass.async_block_till_done()
    assert first not in restored.entries and second in restored.entries
    assert notification not in async_get_persistent_notifications(hass)
    freezer.tick(timedelta(hours=1))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert not registry.entries and not restored.entries


async def test_failed_download_save_never_announces_link(
    hass, hass_admin_user, monkeypatch
):
    from unittest.mock import AsyncMock

    from homeassistant.core import Context

    from custom_components.battery_manager.downloads import KEY

    entry = await _setup_entry(hass)
    _coordinator(hass, entry).data = {"hourly_details": HOURLY_DETAILS}
    registry = hass.data[KEY]
    original = registry.store._async_write_data
    monkeypatch.setattr(registry.store, "_async_write_data", AsyncMock())
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_EXPORT_HOURLY_DETAILS,
            {"download": True},
            blocking=True,
            context=Context(user_id=hass_admin_user.id),
        )
    assert not registry.entries
    assert not any(
        key.startswith("battery-manager-download-")
        for key in async_get_persistent_notifications(hass)
    )
    monkeypatch.setattr(registry.store, "_async_write_data", original)
    key = await registry.create(hass_admin_user.id, "test.txt", "data")
    monkeypatch.setattr(registry.store, "_async_write_data", AsyncMock())
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=3601))
    await hass.async_block_till_done()
    assert key in registry.entries
    monkeypatch.setattr(registry.store, "_async_write_data", original)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=3662))
    await hass.async_block_till_done()
    assert key not in registry.entries


def test_export_path_rejects_null_hidden_and_resolution_failures(tmp_path, monkeypatch):
    """The export boundary rejects ambiguous names before writing; null bytes
    receive their own error instead of leaking a platform-dependent OSError."""
    base = tmp_path / "battery_manager"

    with pytest.raises(ValueError, match="null bytes"):
        _validate_file_path(str(base / "bad\0.txt"), base)
    with pytest.raises(ValueError, match="Invalid filename"):
        _validate_file_path(str(base / ".hidden.txt"), base)

    original_resolve = Path.resolve

    def fail_selected(path):
        if path.name == "unresolvable.txt":
            raise OSError("filesystem loop")
        return original_resolve(path)

    monkeypatch.setattr(Path, "resolve", fail_selected)
    with pytest.raises(ValueError, match="Invalid path: filesystem loop"):
        _validate_file_path(str(base / "unresolvable.txt"), base)


def test_export_requires_a_running_entry(hass):
    """Calling an export service without any configured coordinator is an
    explicit validation error, never a successful no-op."""
    with pytest.raises(ServiceValidationError, match="No Battery Manager entry"):
        _export_coordinator(hass, SimpleNamespace(data={}))


def test_cascade_action_resolves_selected_device_and_legacy_id(hass):
    """A named cascade device replaces the raw ID without breaking old YAML."""
    entry = MockConfigEntry(
        domain=DOMAIN, data={}, entry_id="entry", title="Battery Manager"
    )
    entry.add_to_hass(hass)
    assert hass.config_entries.async_add_subentry(
        entry,
        ConfigSubentry(
            data={},
            subentry_id="chain",
            subentry_type=SUBENTRY_TYPE_CASCADE,
            title="Bad",
            unique_id=None,
        ),
    )
    assert hass.config_entries.async_add_subentry(
        entry,
        ConfigSubentry(
            data={},
            subentry_id="load",
            subentry_type=SUBENTRY_TYPE_LOAD,
            title="Load",
            unique_id=None,
        ),
    )
    coordinator = SimpleNamespace(entry=entry)
    hass.data[DOMAIN] = {"entry": coordinator}
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id="entry",
        config_subentry_id="chain",
        identifiers={(DOMAIN, "entry_chain")},
        manufacturer="Battery Manager",
        model="Storage Cascade",
        name="Bad",
    )

    assert _cascade_service_target(
        hass, SimpleNamespace(data={"device_id": device.id})
    ) == (coordinator, "chain")
    assert _cascade_service_target(
        hass, SimpleNamespace(data={"entry_id": "entry", "cascade_id": "chain"})
    ) == (coordinator, "chain")


def test_cascade_action_rejects_missing_or_inconsistent_targets(hass):
    """The broad device selector schema cannot bypass runtime cascade checks."""
    with pytest.raises(vol.Invalid, match="device_id or cascade_id"):
        _validate_cascade_service_target({})

    entry = MockConfigEntry(
        domain=DOMAIN, data={}, entry_id="entry", title="Battery Manager"
    )
    entry.add_to_hass(hass)
    assert hass.config_entries.async_add_subentry(
        entry,
        ConfigSubentry(
            data={},
            subentry_id="chain",
            subentry_type=SUBENTRY_TYPE_CASCADE,
            title="Bad",
            unique_id=None,
        ),
    )
    assert hass.config_entries.async_add_subentry(
        entry,
        ConfigSubentry(
            data={},
            subentry_id="load",
            subentry_type=SUBENTRY_TYPE_LOAD,
            title="Load",
            unique_id=None,
        ),
    )
    coordinator = SimpleNamespace(entry=entry)
    hass.data[DOMAIN] = {"entry": coordinator}
    registry = dr.async_get(hass)
    cascade_device = registry.async_get_or_create(
        config_entry_id="entry",
        config_subentry_id="chain",
        identifiers={(DOMAIN, "entry_chain")},
        manufacturer="Battery Manager",
        model="Storage Cascade",
        name="Bad",
    )
    load_device = registry.async_get_or_create(
        config_entry_id="entry",
        config_subentry_id="load",
        identifiers={(DOMAIN, "entry_load")},
        manufacturer="Battery Manager",
        model="Energy Optimizer",
        name="Load",
    )

    with pytest.raises(ServiceValidationError, match="Unknown cascade device_id"):
        _cascade_service_target(
            hass, SimpleNamespace(data={"device_id": "does_not_exist"})
        )
    with pytest.raises(ServiceValidationError, match="does not belong"):
        _cascade_service_target(
            hass,
            SimpleNamespace(data={"device_id": cascade_device.id, "entry_id": "other"}),
        )
    with pytest.raises(ServiceValidationError, match="not a storage cascade"):
        _cascade_service_target(
            hass, SimpleNamespace(data={"device_id": load_device.id})
        )
    with pytest.raises(ServiceValidationError, match="does not match"):
        _cascade_service_target(
            hass,
            SimpleNamespace(
                data={"device_id": cascade_device.id, "cascade_id": "other"}
            ),
        )


async def test_repair_history_service_validates_date_and_refreshes(hass):
    """Explicit AC repair targets the selected entry and republishes its plan."""
    from datetime import date
    from unittest.mock import AsyncMock

    from custom_components.battery_manager.const import (
        SERVICE_REPAIR_CONSUMPTION_HISTORY,
    )

    entry = await _setup_entry(hass)
    coordinator = _coordinator(hass, entry)
    with (
        patch.object(
            coordinator.learner, "async_repair_history", new=AsyncMock()
        ) as repair,
        patch.object(coordinator, "async_request_refresh", new=AsyncMock()) as refresh,
    ):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_REPAIR_CONSUMPTION_HISTORY,
            {"entry_id": entry.entry_id, "since": "2026-08-30"},
            blocking=True,
        )
        repair.assert_awaited_once_with(date(2026, 8, 30))
        refresh.assert_awaited_once()
        repair.side_effect = ValueError("Invalid history")
        with pytest.raises(ServiceValidationError, match="Invalid history"):
            await hass.services.async_call(
                DOMAIN,
                SERVICE_REPAIR_CONSUMPTION_HISTORY,
                {"entry_id": entry.entry_id, "since": "2026-08-30"},
                blocking=True,
            )
        assert refresh.await_count == 1


async def test_service_remains_registered_after_entry_unload_and_reports_missing_entry(
    hass,
):
    entry = await _setup_entry(hass)
    assert hass.services.has_service(DOMAIN, SERVICE_EXPORT_LEARNED_PROFILES)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.services.has_service(DOMAIN, SERVICE_EXPORT_LEARNED_PROFILES)
    with pytest.raises(ServiceValidationError, match="No Battery Manager entry"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_EXPORT_LEARNED_PROFILES,
            {"entry_id": entry.entry_id},
            blocking=True,
        )


async def test_cancelled_download_cannot_overwrite_later_registry(hass, monkeypatch):
    import asyncio

    from custom_components.battery_manager.downloads import KEY, Downloads

    await _setup_entry(hass)
    registry = hass.data[KEY]
    entered, release = asyncio.Event(), asyncio.Event()
    real = registry.store._async_write_data
    snapshots = []

    async def write(data):
        snapshots.append(set(data["data"]))
        if len(snapshots) == 1:
            entered.set()
            await release.wait()
        await real(data)

    monkeypatch.setattr(registry.store, "_async_write_data", write)
    first = asyncio.create_task(registry.create("a", "original.txt", "A"))
    await entered.wait()
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    second = asyncio.create_task(registry.create("b", "next.txt", "B"))
    release.set()
    key = await second
    assert len(snapshots) == 2 and snapshots[1] == snapshots[0] | {key}
    restored = Downloads(hass)
    await restored.restore()
    assert restored.entries == registry.entries
    assert restored.entries[key]["content"] == "B"
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=3601))
    await hass.async_block_till_done()
    assert not restored.entries


@pytest.mark.parametrize("root", [None, [], "bad", "mixed"])
async def test_download_restore_isolates_invalid_private_entries(hass, root):
    """BM-BET-026/090: broken siblings cannot grant or deny access."""
    from unittest.mock import AsyncMock, Mock

    from custom_components.battery_manager.downloads import (
        KEY,
        Downloads,
        read_download,
    )

    registry = Downloads(hass)
    hass.data[KEY] = registry
    now = dt_util.utcnow().timestamp()
    item = {
        "user": "owner",
        "name": "valid.txt",
        "content": "private",
        "expires": now + 30,
    }
    valid = "a" * 32
    if root == "mixed":
        bad = [
            None,
            [],
            {},
            {**item, "user": ""},
            {**item, "name": 1},
            {**item, "content": None},
        ]
        bad.extend(
            {**item, "expires": expiry}
            for expiry in [
                None,
                True,
                "bad",
                float("nan"),
                float("inf"),
                10**400,
                now + 7200,
                now - 1,
            ]
        )
        stored = {f"{index:032x}": value for index, value in enumerate(bad)}
        stored["wrong-key"] = item
        stored[valid] = item
    else:
        stored = root
    with (
        patch.object(registry.store, "async_load", AsyncMock(return_value=stored)),
        patch.object(registry, "_schedule") as schedule,
    ):
        await registry.restore()
    if root != "mixed":
        assert not registry.entries
        schedule.assert_not_called()
        return
    assert registry.entries == {valid: item}
    assert schedule.call_count == 2  # valid plus immediate removal of the expired item
    connection = Mock()
    connection.user = SimpleNamespace(id="other", is_active=True)
    read_download(hass, connection, {"id": 1, "key": valid})
    connection.send_error.assert_called_once_with(
        1, "not_found", "Download unavailable"
    )
    connection.send_result.assert_not_called()
    connection.user.id = "owner"
    read_download(hass, connection, {"id": 2, "key": valid})
    connection.send_result.assert_called_once_with(
        2, {"name": "valid.txt", "content": "private"}
    )
