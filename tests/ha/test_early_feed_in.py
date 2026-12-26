"""Calendar-day feed-in and residual export from the published dispatch."""

from collections import defaultdict

from homeassistant.helpers import entity_registry as er
from test_feedin import MORNING, _refresh_at, _setup_feedin

from custom_components.battery_manager.const import DOMAIN


async def test_feed_in_daily_energy_and_residual_export_share_published_plan(
    hass, freezer
):
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to(MORNING)
    coordinator, entry = await _setup_feedin(hass, [])
    try:
        await _refresh_at(hass, coordinator, MORNING)
        _, inputs, result = coordinator._last_planner_recording
        eid = er.async_get(hass).async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_soc_forecast"
        )
        attrs = hass.states.get(eid).attributes
        daily = {day["date"]: day for day in attrs["daily"]}
        feedin_wh = defaultdict(float)
        export_wh = defaultdict(float)
        for slot, power, flow, point in zip(
            inputs.slots,
            result.feedin_schedule_w,
            result.trajectory.flows,
            attrs["forecast"][1:],
            strict=True,
        ):
            day = slot.start.date().isoformat()
            feedin_wh[day] += power * slot.duration
            export_wh[day] += flow.grid_export_wh
            assert point["feedin"] == round(power, 1)
            assert point["soc"] == round(flow.soc_end_percent, 1)
        assert any(energy > 0 for energy in feedin_wh.values())
        assert any(energy > 0 for energy in export_wh.values())
        assert set(daily) == set(feedin_wh) == set(export_wh)
        for day, row in daily.items():
            assert row["planned_feedin_kwh"] == round(feedin_wh[day] / 1000, 3)
            assert row["lost_surplus_kwh"] == round(export_wh[day] / 1000, 3)
        assert attrs["lost_surplus_kwh"] == round(sum(export_wh.values()) / 1000, 3)
    finally:
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
