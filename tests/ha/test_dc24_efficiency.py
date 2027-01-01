"""Verify the comparison at equal 24 V load and the lifetime of live evidence."""

from dataclasses import replace
from datetime import timedelta

import pytest
from homeassistant.util import dt as dt_util
from test_coordinated_actuation import DCDC, PSU24
from test_coordinated_actuation import rig as rig

from custom_components.battery_manager.const import (
    CONF_DC24_MEASURE_EFFICIENCY,
    CONF_SUPPORT_DC24_OUTPUT_POWER_ENTITY,
)
from custom_components.battery_manager.dc24_efficiency import (
    EFFICIENCY_METER_KEYS,
    Dc24Efficiency,
)

PSU_IN, PSU_OUT, DCDC_IN, DCDC_OUT = (
    f"sensor.dc24_meter_{index}" for index in range(4)
)
pytestmark = pytest.mark.freeze_time(real_asyncio=True)


@pytest.fixture
def efficiency():
    return Dc24Efficiency()


@pytest.fixture
def estimator(rig, efficiency):
    owner, *_ = rig
    owner.raw_config.update(
        zip(EFFICIENCY_METER_KEYS, (PSU_IN, PSU_OUT, DCDC_IN, DCDC_OUT), strict=True)
    )
    base = owner.build_system_config()
    config = replace(
        base,
        charger=replace(base.charger, eta=0.92, standby_power_w=15.0),
        support=replace(base.support, psu24_eta=0.93, dcdc_eta=0.89),
    )

    def evaluate(source, planned_w=25.0, system=config):
        return efficiency.evaluate(
            owner, system, dt_util.utcnow().timestamp(), source, planned_w
        )

    return owner, config, evaluate


def select(hass, source):
    hass.states.async_set(PSU24, "on" if source is not False else "off")
    hass.states.async_set(DCDC, "on" if source is not True else "off")


def meter(hass, entity, watts, unit="W", **attrs):
    hass.states.async_set(entity, str(watts), {"unit_of_measurement": unit, **attrs})


def tick(freezer, seconds):
    freezer.tick(timedelta(seconds=seconds))


async def test_psu_input_estimates_rail_and_compare_excludes_charger_standby(
    estimator, hass
):
    _, _, evaluate = estimator
    select(hass, True)
    meter(hass, PSU_IN, 0.040, "kW")
    result = evaluate(True)
    diagnostic = result.diagnostic()
    assert result.load_w == pytest.approx(37.2)
    assert result.required_w == pytest.approx(37.2 / 0.89)
    assert not result.allow_converter
    assert diagnostic["load_source"] == "psu24_estimated_output"
    assert (
        diagnostic["psu24_eta_source"] == diagnostic["dcdc_eta_source"] == "configured"
    )
    assert diagnostic["psu24_ac_w"] == pytest.approx(40)
    assert diagnostic["dcdc_ac_w"] == pytest.approx(37.2 / (0.89 * 0.92))
    assert diagnostic["psu24_loss_w"] == pytest.approx(2.8)
    assert diagnostic["dcdc_loss_w"] + diagnostic["charger_loss_w"] == pytest.approx(
        diagnostic["dcdc_ac_w"] - 37.2
    )


async def test_measured_psu_output_preserves_plan_floor_and_dcdc_is_opt_in(
    estimator, hass
):
    _, _, evaluate = estimator
    select(hass, True)
    meter(hass, PSU_IN, 24)
    meter(hass, PSU_OUT, 20)
    result = evaluate(True, 40)
    assert result.comparison_load_w == 20
    assert result.load_w == pytest.approx(35.6)
    assert result.required_w == 40
    assert result.psu24_eta_source == "configured"
    select(hass, False)
    meter(hass, DCDC_OUT, 100)
    assert evaluate(False).load_source == "plan"


async def test_legacy_and_configured_two_watt_threshold(estimator, hass):
    _, config, evaluate = estimator
    base = replace(config, charger=replace(config.charger, eta=1))
    configured = replace(
        base, support=replace(base.support, psu24_eta=0.75, dcdc_eta=0.90)
    )
    assert not evaluate(None, 9.99, configured).allow_converter
    assert evaluate(None, 10, configured).ac_saving_w == pytest.approx(2)
    assert evaluate(None, 10, configured).allow_converter
    legacy = replace(base, support=replace(base.support, psu24_eta=1.0, dcdc_eta=1.0))
    result = evaluate(None, 10, legacy)
    assert result.legacy
    assert result.allow_converter
    assert result.planned_dcdc_eta == 0.95
    assert result.required_w == pytest.approx(10 / 0.95)

    select(hass, True)
    meter(hass, PSU_OUT, 40)
    result = evaluate(True, 10, legacy)
    assert result.legacy
    assert result.allow_converter
    assert result.dcdc_eta == 0.95
    assert result.required_w == pytest.approx(40 / 0.95)


async def test_comparable_historical_efficiency_caps_dcdc_and_expires(
    estimator, hass, freezer
):
    owner, _, evaluate = estimator
    owner.raw_config[CONF_DC24_MEASURE_EFFICIENCY] = True
    select(hass, False)
    meter(hass, DCDC_IN, 100)
    meter(hass, DCDC_OUT, 98)
    assert evaluate(False).dcdc_eta == 0.95
    tick(freezer, 1)
    # Keep a diverse load point even if the latest observation is elsewhere.
    meter(hass, DCDC_IN, 56)
    meter(hass, DCDC_OUT, 38)
    assert evaluate(False).dcdc_eta == pytest.approx(38 / 56)
    tick(freezer, 1)
    meter(hass, DCDC_IN, 47)
    meter(hass, DCDC_OUT, 39)
    assert evaluate(False).dcdc_eta == pytest.approx(39 / 47)

    tick(freezer, 1)
    select(hass, True)
    meter(hass, PSU_IN, 130)
    meter(hass, PSU_OUT, 96)
    result = evaluate(True)
    assert result.psu24_eta == pytest.approx(96 / 130)
    assert result.dcdc_eta == 0.95
    assert result.dcdc_eta_source == "measured"
    assert result.required_w == pytest.approx(96 / 0.95)
    assert result.allow_converter

    meter(hass, PSU_IN, 18)
    meter(hass, PSU_OUT, 15)
    assert evaluate(True).dcdc_eta_source == "configured"
    tick(freezer, 24 * 3600)
    select(hass, True)
    meter(hass, PSU_OUT, 96)
    assert evaluate(True).dcdc_eta_source == "configured"


async def test_reserve_uses_efficiency_at_the_larger_plan_load(estimator, hass):
    owner, config, evaluate = estimator
    owner.raw_config[CONF_DC24_MEASURE_EFFICIENCY] = True
    select(hass, False)
    meter(hass, DCDC_IN, 100)
    meter(hass, DCDC_OUT, 60)
    assert evaluate(False).dcdc_eta == 0.60
    result = evaluate(None, 60 / 0.89)
    assert result.load_source == "plan"
    assert result.required_w == pytest.approx(100)

    select(hass, True)
    meter(hass, PSU_OUT, 20)
    result = evaluate(True, 60 / 0.89)
    assert result.comparison_load_w == 20
    assert result.dcdc_eta == 0.89
    assert result.planned_dcdc_eta == 0.60
    assert result.required_w == pytest.approx(100)

    configured = replace(config, support=replace(config.support, dcdc_eta=0.98))
    result = evaluate(None, 100, configured)
    assert result.planned_dcdc_eta == 0.95
    assert result.required_w == pytest.approx(98 / 0.95)


async def test_overlap_and_previous_source_cannot_establish_load_point(
    estimator, efficiency, hass, freezer
):
    owner, _, evaluate = estimator

    def floor(psu):
        return efficiency.output_floor(owner, dt_util.utcnow().timestamp(), psu)

    select(hass, None)
    meter(hass, PSU_IN, 100)
    meter(hass, PSU_OUT, 60)
    meter(hass, DCDC_IN, 100)
    meter(hass, DCDC_OUT, 95)
    assert floor(True) == 60
    assert floor(False) is None

    tick(freezer, 1)
    owner.raw_config[CONF_DC24_MEASURE_EFFICIENCY] = True
    assert floor(False) is None
    meter(hass, DCDC_OUT, 95)
    assert floor(False) == 95
    assert evaluate(None).load_source == "plan"
    assert evaluate(True).load_source == "plan"

    tick(freezer, 2)
    select(hass, False)
    assert floor(True) is None
    tick(freezer, 1)
    select(hass, None)
    assert floor(True) is None
    assert floor(False) == 95
    assert evaluate(None).psu24_eta_source == "configured"

    select(hass, True)
    assert evaluate(True).psu24_eta_source == "configured"
    assert evaluate(True).load_source == "plan"
    meter(hass, PSU_IN, 100)
    meter(hass, PSU_OUT, 60)
    assert floor(True) == 60
    assert evaluate(True).psu24_eta == pytest.approx(0.60)
    assert evaluate(True).dcdc_eta_source == "configured"

    tick(freezer, 61)
    assert floor(True) is None
    meter(hass, PSU_OUT, 80)
    assert floor(True) == 80
    owner.raw_config["dc24_live_pv_entity"] = PSU_OUT
    assert floor(True) is None


@pytest.mark.parametrize(
    ("watts", "unit", "attrs"),
    [
        ("unknown", "W", {}),
        (100, "Wh", {}),
        (100, None, {}),
        ("nan", "W", {}),
        (-5, "W", {}),
        (100, "W", {"restored": True}),
        (100, "W", {"assumed_state": True}),
    ],
)
async def test_invalid_meter_does_not_size_or_learn(
    estimator, hass, watts, unit, attrs
):
    owner, _, evaluate = estimator
    owner.raw_config[CONF_DC24_MEASURE_EFFICIENCY] = True
    select(hass, True)
    meter(hass, PSU_IN, watts, unit, **attrs)
    assert evaluate(True).load_source == "plan"
    meter(hass, PSU_OUT, 20)
    assert evaluate(True).psu24_eta_source == "configured"


async def test_freshness_pair_skew_and_clock_reversal(estimator, hass, freezer):
    owner, _, evaluate = estimator
    owner.raw_config[CONF_DC24_MEASURE_EFFICIENCY] = True
    select(hass, True)
    meter(hass, PSU_IN, 100)
    tick(freezer, 16)
    meter(hass, PSU_OUT, 82)
    assert evaluate(True).psu24_eta_source == "configured"
    meter(hass, PSU_IN, 100)
    assert evaluate(True).psu24_eta_source == "measured"
    tick(freezer, -1)
    assert evaluate(True).load_source == "plan"
    assert evaluate(True).psu24_eta_source == "configured"
    tick(freezer, 62)
    select(hass, True)
    assert evaluate(True).load_source == "plan"


@pytest.mark.parametrize(
    ("input_w", "output_w"), [(100, 4), (90, 92), (150, 40), (0, 0)]
)
async def test_implausible_pair_is_never_learned(estimator, hass, input_w, output_w):
    owner, _, evaluate = estimator
    owner.raw_config[CONF_DC24_MEASURE_EFFICIENCY] = True
    select(hass, True)
    meter(hass, PSU_IN, input_w)
    meter(hass, PSU_OUT, output_w)
    assert evaluate(True).psu24_eta_source == "configured"


async def test_alias_or_rebinding_invalidates_previously_learned_efficiency(
    estimator, hass, freezer
):
    owner, _, evaluate = estimator
    owner.raw_config[CONF_DC24_MEASURE_EFFICIENCY] = True
    select(hass, True)
    meter(hass, PSU_IN, 100)
    meter(hass, PSU_OUT, 60)
    assert evaluate(True).psu24_eta_source == "measured"

    tick(freezer, 1)
    owner.raw_config[CONF_SUPPORT_DC24_OUTPUT_POWER_ENTITY] = PSU_IN
    assert evaluate(True, 60 / 0.89).psu24_eta_source == "configured"
    assert evaluate(True).load_source == "plan"

    owner.raw_config[CONF_SUPPORT_DC24_OUTPUT_POWER_ENTITY] = PSU_OUT
    meter(hass, PSU_IN, 100)
    meter(hass, PSU_OUT, 60)
    assert evaluate(True).psu24_eta_source == "measured"
    owner.raw_config["dc24_live_pv_entity"] = PSU_OUT
    assert evaluate(True).psu24_eta_source == "configured"
