"""Synthetic HA replay of disturbances and physical feedback into SOC outlook."""

from dataclasses import replace
from datetime import timedelta

import pytest
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed_exact
from test_outlook_references import _METER
from test_outlook_references import measurement as measurement
from test_outlook_transfer import plant
from test_psu_net_discharge import (
    _DCDC,
    _PCC,
    _PSU24,
    _PSU48,
    _PV,
    _SETPOINT,
    _report,
    _set,
)
from test_psu_net_discharge import runtime as runtime

from custom_components.battery_manager.core.model import HourSlot, PlanInputs
from custom_components.battery_manager.core.optimize import plan
from custom_components.battery_manager.supply_forecast import read_supply_evidence
from custom_components.battery_manager.voltage_gate import requested_dc48

pytestmark = pytest.mark.freeze_time(real_asyncio=True)

_NATIVE_W = 35
_CHARGE_ETA = 0.97
_DISCHARGE_ETA = 0.97
_PSU_ETA = 0.89
_MAX_WH = 5000
_WH_PER_PERCENT = _MAX_WH / 100


class Site:
    """Independent battery and power balance with real HA source reports."""

    def __init__(self, hass, freezer, runtime):
        self.hass = hass
        self.freezer = freezer
        self.runtime = runtime
        self.owner = runtime.owner
        self.owner._reserve_power = self.owner._read_float
        self.owner.async_update_listeners = lambda: None
        self.owner._entity_tristate = lambda e: hass.states.is_state(e, "on")
        self.owner.support_handed_over = lambda _: False
        self.owner.data = {}
        self.energy_wh = 18 * _WH_PER_PERCENT
        self.voltage = 49.49

    @property
    def now(self):
        return dt_util.utcnow()

    @property
    def soc(self):
        return round(self.energy_wh / _WH_PER_PERCENT)

    def start(self, when, *, pv_meter=True):
        self.freezer.move_to(when)
        self.owner.raw_config["operation_pv_power_entity"] = _PV if pv_meter else None
        self.runtime.start_observing()

    def actors(self, on24, on48):
        for entity, state in ((_PSU24, on24), (_PSU48, on48), (_DCDC, not on24)):
            if self.hass.states.is_state(entity, "on") != state:
                _set(self.hass, entity, "on" if state else "off")

    async def report(
        self,
        seconds=30,
        *,
        house=180,
        pv=0,
        grid=None,
        rail=37,
        voltage=49.49,
        failed=False,
        dc_extra=0,
        supply_limit=56.994,
        terminal_offset=0,
        skip_ac=False,
    ):
        on24 = self.hass.states.is_state(_PSU24, "on")
        on48 = self.hass.states.is_state(_PSU48, "on")
        ac_load = house + (rail / _PSU_ETA if on24 else 0)
        dc_load = _NATIVE_W + (rail / 0.93 if not on24 else 0) + dc_extra
        charger_w = max(0, pv - ac_load - 10) * 0.92
        delivered_w = (
            min(supply_limit, max(0, dc_load - charger_w))
            if on48 and not failed and voltage <= 49.56
            else 0
        )
        meter = max(1, delivered_w / _PSU_ETA) if on48 else 0
        terminal_w = charger_w + delivered_w - dc_load + terminal_offset
        if terminal_w > 0:
            terminal_w = min(
                terminal_w,
                (_MAX_WH - self.energy_wh) * 3600 / (_CHARGE_ETA * seconds)
                if seconds
                else terminal_w,
            )
        efficiency = _CHARGE_ETA if terminal_w > 0 else 1 / _DISCHARGE_ETA
        self.energy_wh += terminal_w * efficiency * seconds / 3600
        self.voltage = voltage
        if grid is None:
            charger_input_w = charger_w / 0.92 + 10 if charger_w else 0
            grid = ac_load + meter + charger_input_w - pv
        await _report(
            self.hass,
            self.freezer,
            seconds=seconds,
            watts=terminal_w,
            soc=self.soc,
            voltage=voltage,
            skip=(_METER,) if skip_ac else (),
            **{_PCC: grid, _SETPOINT: 0, _METER: meter, _PV: pv},
        )
        self.runtime.observe(self.now)

    async def run(self, seconds, **meter_conditions):
        while seconds:
            step = min(30, seconds)
            await self.report(step, **meter_conditions)
            seconds -= step

    async def warm(self, **meter_conditions):
        await self.report(0, **meter_conditions)
        await self.run(1830, **meter_conditions)

    async def fire_timer(self, seconds):
        self.freezer.tick(seconds)
        async_fire_time_changed_exact(self.hass, self.now)
        await self.hass.async_block_till_done()

    def prepare_plan(self, *, house=180, rail=37, solar=None, hours=4):
        now = self.now
        on24 = self.hass.states.is_state(_PSU24, "on")
        on48 = self.hass.states.is_state(_PSU48, "on")
        cfg = plant(now, on24, on48, self.voltage)
        slots = tuple(
            HourSlot(
                i,
                now + timedelta(hours=i),
                1,
                (now.hour + i) % 24,
                solar[i] if solar and i < len(solar) else 0,
                house,
                _NATIVE_W + rail,
            )
            for i in range(hours)
        )
        inputs = PlanInputs(
            now,
            self.soc,
            slots,
            soc_coordinate=self.runtime.coordinate_snapshot(now),
        )
        self.runtime.psu.capture(self.owner, now)
        strict, _ = read_supply_evidence(self.owner, inputs, now)
        baseline = replace(inputs, psu48_supply=strict)
        outlook = self.runtime.outlook
        estimate = outlook.capture(baseline, cfg.support, now)
        projected = replace(baseline, supply_estimate=estimate)
        result = plan(cfg, projected)
        assert replace(
            result,
            estimated_trajectory=None,
            estimate_stop=None,
            estimate_until=None,
            estimate_end_soc=None,
        ) == plan(cfg, baseline)
        return cfg, projected, result

    def replan(self, *, feedback=True, **slot_conditions):
        cfg, projected, result = self.prepare_plan(**slot_conditions)
        now = self.now
        publication = self.runtime.outlook.publish(projected, result, cfg.support, now)
        self.owner.data["soc_outlook"] = publication
        if feedback:
            targets = self.runtime.apply(
                cfg,
                {"dc24": result.support_dc24_now, "dc48": requested_dc48(result)},
                now,
            )
            self.actors(targets["dc24"], targets["dc48"])
        return publication, result, projected.supply_estimate

    def assert_supported(self, *, end_soc=None, **forecast):
        publication, result, estimate = self.replan(**forecast)
        assert publication["status"] == "estimated", repr(publication)
        assert estimate is not None
        assert result.estimated_trajectory is not None
        assert publication["soc"][0] == self.soc
        if end_soc is not None:
            assert publication["soc"][-1] == pytest.approx(end_soc, abs=0.5)
        return publication, result, estimate

    def assert_unavailable(self, **forecast):
        publication, result, estimate = self.replan(**forecast)
        assert publication["status"] == "unavailable", publication
        assert estimate is None
        assert result.estimated_trajectory is None
        return publication, result

    def restart(self):
        saved = self.runtime.export()
        self.runtime.restore(saved)
        self.owner.data.clear()
        self.runtime.start_observing()


@pytest.fixture
def site(hass, freezer, runtime, measurement):
    return Site(hass, freezer, runtime)


async def test_december_margin_dip_ac_timeout_and_real_rounded_soc_step(site):
    site.start("2026-12-18T10:00:00Z", pv_meter=False)
    site.energy_wh = 17.501 * _WH_PER_PERCENT
    await site.warm(pv=100)
    site.assert_supported(end_soc=18)
    await site.report(1, pv=100, grid=46)
    await site.report(1.998, pv=100)
    dip, _, _ = site.assert_supported(end_soc=18)
    assert dip["uncertain"]
    assert dip["uncertainty_reason"] == "grid_dip"
    assert dip["grid_dip_seconds"] == pytest.approx(1.998, abs=0.001)
    assert dip["grid_deficit_wh"] == pytest.approx(4 * 1.998 / 3600, abs=1e-6)
    await site.report(15, pv=100, skip_ac=True)
    await site.report(15.013, pv=100, skip_ac=True)
    gap, _, _ = site.assert_supported(end_soc=18)
    assert gap["uncertain"]
    assert gap["uncertainty_reason"] == "ac_gap"
    await site.run(120, pv=100, terminal_offset=-2)
    await site.report(1, pv=100)
    assert site.soc == 17
    recovered, _, _ = site.assert_supported(end_soc=17)
    assert recovered["excluded_seconds"] >= 30.013
    assert site.hass.states.is_state(_PSU24, "on")
    assert site.hass.states.is_state(_PSU48, "on")


async def test_repeated_ac_gaps_age_out_and_allow_a_fresh_episode(site):
    site.start("2026-12-18T10:00:00Z", pv_meter=False)
    await site.warm()
    site.assert_supported(end_soc=18)
    excluded = 0
    for gap in (31, 45, 59):
        await site.run(gap, skip_ac=True)
        uncertain, _, _ = site.assert_supported(end_soc=18)
        assert uncertain["uncertainty_reason"] == "ac_gap"
        await site.report(1)
        recovered, _, _ = site.assert_supported(end_soc=18)
        excluded += gap + 1
        assert recovered["excluded_seconds"] == pytest.approx(excluded)
    await site.run(60, skip_ac=True)
    await site.report(1)
    site.assert_unavailable()
    await site.run(1800)
    site.assert_supported(end_soc=18)


@pytest.mark.parametrize(("margin", "accepted"), [(48, 3), (40, 2)])
async def test_repeated_grid_dips_exhaust_the_shared_margin_budget(
    site, margin, accepted
):
    site.start("2026-12-18T10:00:00Z", pv_meter=False)
    await site.warm(pv=100)
    site.assert_supported(end_soc=18)
    for count in range(1, accepted + 1):
        await site.report(1, pv=100, grid=margin)
        await site.report(8, pv=100)
        uncertain, _, _ = site.assert_supported(end_soc=18)
        assert uncertain["grid_dip_seconds"] == 8 * count
    await site.report(1, pv=100, grid=margin)
    await site.report(8, pv=100)
    site.assert_unavailable()


@pytest.mark.parametrize(
    ("house", "spike"),
    [(180, 2180), (315, 315), (80, 80)],
    ids=["kettle", "home-office", "absence"],
)
async def test_house_ac_load_does_not_remove_dc_support(site, house, spike):
    site.start("2026-12-18T10:00:00Z", pv_meter=False)
    await site.warm(house=house)
    site.assert_supported(end_soc=18, house=house)
    await site.run(120, house=spike)
    await site.run(300, house=house)
    publication, _, _ = site.assert_supported(end_soc=18, house=house)
    assert site.energy_wh == 900
    assert publication["rest_w"] == 0


async def test_unphysical_soc_step_revokes_the_published_curve(site):
    site.start("2026-12-18T10:00:00Z")
    await site.warm()
    site.assert_supported(end_soc=18)
    epoch = site.runtime.monitor.epoch
    site.energy_wh = 12 * _WH_PER_PERCENT
    await site.report()
    assert site.owner.data["soc_outlook"]["status"] == "unavailable"
    publication, _ = site.assert_unavailable(feedback=False)
    assert publication["last_stop"] == "coordinate_changed"
    await site.run(3600)
    assert site.runtime.monitor.epoch > epoch
    site.assert_supported(end_soc=12, feedback=False)


async def test_short_pv_charge_and_voltage_oscillation_follow_energy(site):
    site.start("2027-04-04T10:00:00Z")
    await site.warm()
    site.assert_supported(end_soc=18, feedback=False)
    before = site.energy_wh
    await site.run(300, pv=340, voltage=49.65)
    assert site.energy_wh > before
    for voltage in (49.51, 49.58, 49.52, 49.57):
        await site.run(60, voltage=voltage)
        site.assert_unavailable(feedback=False)
    assert before < site.energy_wh < before + 10
    await site.run(1860)
    site.assert_supported(end_soc=18)


async def test_short_charge_impulses_recover_without_teaching_support(site):
    site.start("2027-04-04T10:00:00Z")
    await site.warm()
    site.assert_supported(end_soc=18)
    samples = list(site.runtime.outlook.learning.windows)
    assert samples
    for count in (1, 2):
        await site.report(1, terminal_offset=20)
        site.assert_unavailable(feedback=False)
        await site.report(4, terminal_offset=20)
        await site.report(1)
        publication, _, _ = site.assert_supported(end_soc=18)
        assert publication["uncertainty_reason"] == "charge_pulse"
        assert publication["charge_pulse_seconds"] == count * 5
        assert publication["charge_pulse_wh"] == pytest.approx(
            (site.energy_wh - 900) / _CHARGE_ETA, abs=1e-6
        )
    assert site.runtime.outlook.learning.windows == samples
    await site.report(1, terminal_offset=20)
    await site.report(30, terminal_offset=20)
    site.assert_unavailable(feedback=False)


@pytest.mark.parametrize(
    "topology", ["48-only", "24-only", "relay-no-delivery", "overload"]
)
async def test_physical_loss_cannot_be_hidden_by_outlook(site, topology):
    site.start("2026-12-18T10:00:00Z")
    await site.warm()
    site.assert_supported(end_soc=18)
    site.actors(topology != "48-only", topology != "24-only")
    await site.run(
        90,
        failed=topology == "relay-no-delivery",
        dc_extra=70 if topology == "overload" else 0,
    )
    assert site.owner.data["soc_outlook"]["status"] == "unavailable"
    _, result = site.assert_unavailable(feedback=False)
    assert site.energy_wh < 900
    assert result.trajectory.end_soc_percent < 18


async def test_silent_ac_sensor_failure_revokes_display_without_a_plan(site):
    site.start("2026-12-18T10:00:00Z", pv_meter=False)
    await site.warm()
    site.assert_supported(end_soc=18)
    await site.run(60, skip_ac=True)
    site.assert_supported(end_soc=18)
    await site.fire_timer(6)
    assert site.owner.data["soc_outlook"]["status"] == "unavailable"
    publication, _ = site.assert_unavailable()
    assert publication["last_channel"] == _METER
    assert site.hass.states.is_state(_PSU48, "on")
    await site.run(1800, skip_ac=True)
    site.assert_unavailable()


async def test_real_discharge_during_ac_silence_revokes_display_immediately(site):
    site.start("2026-12-18T10:00:00Z", pv_meter=False)
    await site.warm()
    site.assert_supported(end_soc=18)
    await site.run(31, skip_ac=True)
    uncertain, _, _ = site.assert_supported(end_soc=18)
    assert uncertain["uncertainty_reason"] == "ac_gap"
    await site.report(1, skip_ac=True, failed=True)
    assert site.owner.data["soc_outlook"]["status"] == "unavailable"
    _, result = site.assert_unavailable(feedback=False)
    assert result.trajectory.end_soc_percent < 18
    assert site.energy_wh < 900
    assert site.hass.states.is_state(_PSU48, "on")


async def test_grid_dip_between_preparation_and_publication_keeps_outlook(site):
    site.start("2026-12-18T10:00:00Z", pv_meter=False)
    await site.warm()
    site.assert_supported(end_soc=18)
    cfg, inputs, result = site.prepare_plan()
    await site.report(1, grid=46)
    publication = site.runtime.outlook.publish(inputs, result, cfg.support, site.now)
    assert publication["status"] == "estimated", repr(publication)
    assert publication["uncertainty_reason"] == "grid_dip"
    assert publication["end_soc"] == 18


async def test_changed_ac_draw_revokes_uncertain_curve_even_with_idle_battery(site):
    site.start("2026-12-18T10:00:00Z", pv_meter=False)
    await site.warm()
    site.assert_supported(end_soc=18)
    await site.report(1, grid=46)
    uncertain, _, _ = site.assert_supported(end_soc=18)
    assert uncertain["uncertainty_reason"] == "grid_dip"
    new_delivery = 25 * _PSU_ETA
    await site.report(
        1, supply_limit=new_delivery, terminal_offset=_NATIVE_W - new_delivery
    )
    assert site.energy_wh == 900
    assert site.owner.data["soc_outlook"]["status"] == "unavailable"
    publication, result, estimate = site.replan(feedback=False)
    assert publication["status"] == "estimated"
    assert estimate.power_w >= _NATIVE_W - new_delivery
    assert result.estimated_trajectory.end_soc_percent < 18
    # The next identical reading still covers the corrected contribution.
    await site.report(
        1, supply_limit=new_delivery, terminal_offset=_NATIVE_W - new_delivery
    )
    assert site.owner.data["soc_outlook"]["status"] == "estimated"
    assert site.owner.data["soc_outlook"]["residual_w"] == pytest.approx(12.75)


@pytest.mark.parametrize("disturbance", ["late-ac", "charge"])
async def test_voltage_drift_blocks_resuming_qualified_support(site, disturbance):
    site.start("2026-12-18T10:00:00Z", pv_meter=False)
    await site.warm()
    site.assert_supported(end_soc=18)
    if disturbance == "late-ac":
        await site.run(31, skip_ac=True)
        uncertain, _, _ = site.assert_supported(end_soc=18)
        assert uncertain["uncertainty_reason"] == "ac_gap"
    else:
        await site.report(1, terminal_offset=20)
        site.assert_unavailable(feedback=False)
    # Below the normal gate threshold, but outside the continuation band.
    await site.report(1, voltage=49.54)
    site.assert_unavailable(feedback=False)
    assert site.owner.data["soc_outlook"]["last_stop"] in ("charging", "telemetry")


async def test_charge_start_during_ac_silence_cannot_reuse_old_delivery(site):
    site.start("2026-12-18T10:00:00Z", pv_meter=False)
    await site.warm()
    site.assert_supported(end_soc=18)
    await site.run(31, skip_ac=True)
    uncertain, _, _ = site.assert_supported(end_soc=18)
    assert uncertain["uncertainty_reason"] == "ac_gap"
    await site.report(1, skip_ac=True, terminal_offset=20)
    await site.report(1)
    publication, _ = site.assert_unavailable(feedback=False)
    assert publication["last_stop"] == "charging"


@pytest.mark.parametrize(
    ("conditions", "deadline", "reason"),
    [
        ({"grid": 40}, 18, "grid_margin"),
        ({"terminal_offset": 60}, 15, "charging"),
    ],
    ids=["grid-energy", "charge-energy"],
)
async def test_uncertainty_energy_deadline_fires_without_new_sensor_report(
    site, conditions, deadline, reason
):
    site.start("2026-12-18T10:00:00Z", pv_meter=False)
    await site.warm()
    site.assert_supported(end_soc=18)
    await site.report(1, **conditions)
    if reason == "grid_margin":
        assert site.owner.data["soc_outlook"]["status"] == "estimated"
    else:
        assert site.owner.data["soc_outlook"]["status"] == "unavailable"
    await site.fire_timer(deadline + 0.01)
    assert site.owner.data["soc_outlook"]["status"] == "unavailable"
    assert site.runtime.outlook.last_stop == reason
    assert site.runtime.outlook.last_stop_at == pytest.approx(
        site.now.timestamp(), abs=0.01, rel=0
    )
    await site.report(1)
    site.assert_unavailable(feedback=False)


@pytest.mark.parametrize("failed", [False, True], ids=["supported", "real-discharge"])
async def test_restart_needs_current_proof_even_with_a_persisted_reference(
    site, failed
):
    site.start("2026-12-18T10:00:00Z")
    await site.warm()
    site.assert_supported(end_soc=18)
    site.restart()
    site.assert_unavailable()
    await site.report(0, failed=failed)
    await site.run(600, failed=failed)
    if failed:
        site.assert_unavailable()
        assert site.energy_wh < 900
    else:
        publication, _, _ = site.assert_supported(end_soc=18)
        assert publication["provisional"]
        await site.run(1200)
        qualified, _, _ = site.assert_supported(end_soc=18)
        assert not qualified["provisional"]


async def test_old_reference_cannot_extend_daylight_outlook(site):
    site.start("2026-12-18T10:00:00Z")
    await site.warm()
    site.assert_supported(end_soc=18)
    site.start("2026-12-21T09:00:00Z")
    await site.warm(pv=100, grid=42)
    active, _, _ = site.assert_supported()
    assert active["basis"] == "reference"
    assert active["end_soc"] == 18
    assert active["soc"][-1] < 18
    site.start("2026-12-21T11:00:00Z")
    await site.warm(pv=100, grid=42)
    publication, _ = site.assert_unavailable()
    assert publication["reason"] == "grid_margin"


async def test_full_summer_battery_cannot_store_surplus_twice(site):
    site.start("2027-06-22T11:00:00Z")
    site.energy_wh = 5000
    await site.warm(pv=1400, voltage=54.1)
    _, result = site.assert_unavailable(solar=[1400] * 8, feedback=False)
    assert site.energy_wh == 5000
    assert all(f.soc_end_percent <= 100 for f in result.trajectory.flows)
    assert sum(f.grid_export_wh for f in result.trajectory.flows) > 0


async def test_winter_dark_spell_and_multiday_sunrise_sunset_feedback(site):
    site.start("2026-12-17T06:00:00Z", pv_meter=False)
    await site.warm()
    dark, _, _ = site.assert_supported(end_soc=18, hours=24)
    assert dark["basis"] in ("grid_import", "darkness")
    for day in (17, 18, 19):
        # Samples resume at each weather transition. No proof is extended over
        # the unsampled intervals between scenario checkpoints.
        for hour, solar in ((8, 70), (12, 100 if day == 18 else 20), (17, 0)):
            site.start(f"2026-12-{day}T{hour:02d}:00:00Z", pv_meter=False)
            await site.report(0, pv=solar)
            site.assert_unavailable()
            await site.run(1830, pv=solar)
            site.assert_supported(end_soc=18)
            await site.run(120, pv=solar)
            assert site.energy_wh == 900


async def test_margin_requalifies_while_the_planner_is_running(site):
    site.start("2026-12-18T10:00:00Z", pv_meter=False)
    await site.warm()
    site.assert_supported(end_soc=18)
    await site.report(1, grid=46)
    await site.report(2)
    await site.run(1799)
    cfg, inputs, result = site.prepare_plan()
    assert inputs.supply_estimate.kind == "reference"
    await site.report(2)
    publication = site.runtime.outlook.publish(inputs, result, cfg.support, site.now)
    assert publication["status"] == "estimated"
    assert publication["end_soc"] == 18
    assert publication["grid_seconds"] == 1801
    assert not publication["uncertain"]
