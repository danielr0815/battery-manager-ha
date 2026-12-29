"""Grid charging contracts from docs/F-GRID-CHARGE.md."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from core.grid_charge import ChargeGuard, ChargeInterval, ChargeRequest, schedule
from core.model import MarketPrice

NOW = datetime(2026, 12, 27, 21, tzinfo=UTC)


def at(minutes):
    return NOW + timedelta(minutes=minutes)


def request(storage_id="main", **changes):
    return replace(
        ChargeRequest(
            storage_id=storage_id,
            target_soc=60,
            soc=50,
            capacity_wh=5000,
            power_w=1000,
            efficiency=1,
            start=NOW,
            end=at(240),
            optimize=False,
        ),
        **changes,
    )


def price(start, end, rate):
    return MarketPrice(at(start), at(end), rate)


def load(start, end, power):
    return ChargeInterval(at(start), at(end), power, None)


def intervals(plan):
    return [
        (span.start, span.end, span.power_w, span.eur_per_mwh)
        for span in plan.intervals
    ]


def test_immediate_respects_inclusive_start_and_accounts_for_input_losses():
    req = request(start=at(15), efficiency=0.8)
    (plan,) = schedule(NOW, (req,), (price(10, 70, 200),), 2000)
    assert plan.storage_id == "main"
    assert plan.need_wh == 625
    assert intervals(plan) == [
        (at(15), at(52.5), 1000, 200),
    ]
    assert plan.remaining_wh == 0
    assert plan.cost_eur == pytest.approx(0.125)


def test_confirmed_target_and_elapsed_end_produce_no_offer():
    ended = request("ended", start=at(-60), end=NOW)
    reached = request("reached", soc=61)
    expired, completed = schedule(NOW, (ended, reached), (), 1000)
    assert intervals(expired) == intervals(completed) == []
    assert expired.need_wh == expired.remaining_wh == 500
    assert completed.need_wh == completed.remaining_wh == 0
    assert expired.cost_eur == completed.cost_eur == 0


def test_price_optimization_uses_cheapest_real_segments_with_early_tie_break():
    req = request(optimize=True, target_soc=65)
    prices = (
        price(60, 75, -45),
        price(15, 30, 50),
        price(0, 15, 50),
        price(120, 150, 100),
    )
    (plan,) = schedule(NOW, (req,), prices, 1000)
    assert intervals(plan) == [
        (at(0), at(15), 1000, 50),
        (at(15), at(30), 1000, 50),
        (at(60), at(75), 1000, -45),
    ]
    assert plan.need_wh == 750
    assert plan.remaining_wh == 0
    assert plan.cost_eur == pytest.approx(0.01375)

    # A provider may combine adjacent equal-priced deliveries. The boundary
    # changes, but the dispatch, energy and bill must remain equivalent.
    combined = (price(0, 30, 50), price(60, 75, -45), price(120, 150, 100))
    (merged,) = schedule(NOW, (req,), combined, 1000)
    assert intervals(merged) == [
        (at(0), at(30), 1000, 50),
        (at(60), at(75), 1000, -45),
    ]
    assert merged.need_wh == plan.need_wh
    assert merged.remaining_wh == plan.remaining_wh
    assert merged.cost_eur == pytest.approx(plan.cost_eur)

    # Only one of the two equal prices fits. Merely returning both in
    # chronological order cannot prove the earlier-delivery tie break.
    (limited,) = schedule(NOW, (replace(req, target_soc=60),), prices, 1000)
    assert intervals(limited) == [
        (at(0), at(15), 1000, 50),
        (at(60), at(75), 1000, -45),
    ]
    assert limited.need_wh == 500
    assert limited.remaining_wh == 0
    assert limited.cost_eur == pytest.approx(0.00125)


def test_price_gaps_are_unknown_and_dispatch_by_remaining_time():
    req = request(optimize=True, end=at(90))
    (plan,) = schedule(NOW, (req,), (price(15, 30, 300),), 1000)
    assert intervals(plan) == [
        (at(15), at(30), 1000, 300),
        (at(75), at(90), 1000, None),
    ]
    assert plan.remaining_wh == 0
    assert plan.cost_eur is None


def test_deadline_then_input_priority_with_parallel_adjustable_charging():
    main = request(end=at(45))
    early = request("early", end=at(30))
    ordered = request("ordered", end=at(45), adjustable=True)
    main_plan, early_plan, ordered_plan = schedule(
        NOW, (main, early, ordered), (), 1500
    )
    assert [plan.storage_id for plan in (main_plan, early_plan, ordered_plan)] == [
        "main",
        "early",
        "ordered",
    ]
    assert intervals(early_plan) == [(NOW, at(30), 1000, None)]
    assert intervals(main_plan) == [(at(30), at(45), 1000, None)]
    assert main_plan.remaining_wh == 250
    assert intervals(ordered_plan) == [
        (NOW, at(30), 500, None),
        (at(30), at(45), 500, None),
    ]
    assert ordered_plan.remaining_wh == 125


def test_passthrough_reserves_power_without_creating_a_second_charge():
    b2 = request("b2", passthrough_w=200, adjustable=True, end=at(60))
    (plan,) = schedule(NOW, (b2,), (price(0, 60, 400),), 700)
    assert plan.storage_id == "b2"
    assert intervals(plan) == [(NOW, at(60), 500, 400)]
    assert plan.need_wh == 500
    assert plan.remaining_wh == 0
    assert plan.cost_eur == pytest.approx(0.20)


def test_house_load_profile_controls_price_selection_with_fallback_gaps():
    req = request(adjustable=True, optimize=True, power_w=2300, start=at(5))
    prices = (price(0, 25, 100), price(30, 60, 200))
    forecast = (load(-10, 0, 2500), load(0, 15, 2400), load(15, 25, 1200))
    (plan,) = schedule(NOW, (req,), prices, 1200, forecast, 3000)
    assert intervals(plan) == [
        (at(5), at(15), 600, 100),
        (at(15), at(25), 1800, 100),
        (at(30), at(35), 1200, 200),
    ]
    assert plan.remaining_wh == 0
    assert plan.cost_eur == pytest.approx(0.06)


def test_forecast_budget_reserves_parallel_charging_and_passthrough():
    early = request("early", target_soc=55, passthrough_w=200, end=at(15))
    later = request("later", adjustable=True, end=at(30))
    early_plan, later_plan = schedule(
        NOW, (early, later), (), 3000, (load(0, 30, 1300),), 3000
    )
    assert intervals(early_plan) == [(NOW, at(15), 1000, None)]
    assert early_plan.remaining_wh == 0
    assert intervals(later_plan) == [
        (NOW, at(15), 500, None),
        (at(15), at(30), 1000, None),
    ]
    assert later_plan.remaining_wh == 125


def test_shared_route_outputs_are_counted_once_for_parallel_orders():
    b2 = request(
        "b2", capacity_wh=3000, power_w=300, end=at(60), shared_loads=(("b1", 30),)
    )
    b3 = replace(b2, storage_id="b3", shared_loads=(("b1", 30), ("b2", 10)))
    plans = schedule(NOW, (b2, b3), (price(0, 60, 200),), 740, (load(0, 60, 100),), 740)
    for plan in plans:
        assert intervals(plan) == [(NOW, at(60), 300, 200)]
        assert plan.remaining_wh == 0
        assert plan.cost_eur == pytest.approx(0.06)


def test_shared_route_output_reservations_follow_staggered_orders():
    first = request(
        "first",
        capacity_wh=2000,
        power_w=300,
        end=at(40),
        passthrough_w=20,
        shared_loads=(("b1", 30),),
    )
    second = replace(
        first,
        storage_id="second",
        start=at(20),
        end=at(60),
        shared_loads=(("b1", 30), ("b2", 10)),
    )
    third = request(
        "third",
        capacity_wh=8000,
        end=at(80),
        adjustable=True,
        shared_loads=(("b1", 30),),
    )
    first_plan, second_plan, third_plan = schedule(NOW, (first, second, third), (), 840)
    assert intervals(first_plan) == [(NOW, at(40), 300, None)]
    assert intervals(second_plan) == [
        (at(20), at(40), 300, None),
        (at(40), at(60), 300, None),
    ]
    assert intervals(third_plan) == [
        (NOW, at(20), 490, None),
        (at(20), at(40), 160, None),
        (at(40), at(60), 480, None),
        (at(60), at(80), 810, None),
    ]
    assert third_plan.remaining_wh == pytest.approx(460 / 3)


def test_redundant_forecast_edges_preserve_fixed_charger_price_selection():
    rates = (10, 100, 200, 10, 10, 10)
    prices = tuple(price(i * 15, (i + 1) * 15, rate) for i, rate in enumerate(rates))
    req = request(
        optimize=True, target_soc=70, end=at(90), min_on_s=1800, min_off_s=1800
    )
    forecast = (load(0, 5, 100), load(5, 90, 200))
    (baseline,) = schedule(NOW, (req,), prices, 1000)
    (plan,) = schedule(NOW, (req,), prices, 1000, forecast, 1200)
    assert plan == baseline
    assert intervals(plan) == [
        (NOW, at(15), 1000, 10),
        (at(15), at(30), 1000, 100),
        (at(60), at(75), 1000, 10),
        (at(75), at(90), 1000, 10),
    ]
    assert plan.remaining_wh == 0
    assert plan.cost_eur == pytest.approx(0.0325)


def test_house_load_pause_respects_restart_and_minimum_dwell():
    req = request(
        adjustable=True,
        end=at(60),
        not_before=at(2),
        min_on_s=480,
        min_off_s=600,
    )
    forecast = (
        load(0, 10, 500),
        load(10, 15, 3000),
        load(15, 28, 400),
        load(28, 60, 2500),
    )
    (plan,) = schedule(NOW, (req,), (price(0, 60, 100),), 1500, forecast, 3000)
    assert intervals(plan) == [
        (at(2), at(10), 1000, 100),
        (at(20), at(28), 1000, 100),
        (at(28), at(56), 500, 100),
    ]
    assert plan.remaining_wh == 0
    assert plan.cost_eur == pytest.approx(0.05)


@pytest.mark.parametrize("import_limit_w", [None, float("nan")])
def test_house_load_without_import_limit_uses_legacy_headroom(import_limit_w):
    (plan,) = schedule(
        NOW, (request(),), (), 1000, (load(0, 15, 3000),), import_limit_w
    )
    assert intervals(plan) == [(NOW, at(30), 1000, None)]
    assert plan.remaining_wh == 0


@pytest.mark.parametrize("available_w", [0, float("nan")])
def test_forecast_budget_still_applies_with_no_fallback_headroom(available_w):
    (plan,) = schedule(NOW, (request(),), (), available_w, (load(15, 30, 400),), 3000)
    assert intervals(plan) == [(at(15), at(30), 1000, None)]
    assert plan.remaining_wh == 250


@pytest.mark.parametrize("available_w", [float("nan"), -1, 0, 999])
def test_house_headroom_is_required_for_an_indivisible_charger(available_w):
    (plan,) = schedule(NOW, (request(),), (), available_w)
    assert intervals(plan) == []
    assert plan.remaining_wh == plan.need_wh == 500
    assert plan.cost_eur == 0


def test_minimum_on_time_spans_real_price_boundaries():
    req = request(min_on_s=1800)
    (plan,) = schedule(NOW, (req,), (price(0, 15, 150), price(15, 30, 300)), 1000)
    assert intervals(plan) == [(NOW, at(15), 1000, 150), (at(15), at(30), 1000, 300)]
    assert plan.remaining_wh == 0
    assert plan.cost_eur == pytest.approx(0.1125)


def test_price_selection_extends_a_run_through_its_minimum_dwell():
    req = request(optimize=True, target_soc=55, min_on_s=1200, power_w=750)
    (plan,) = schedule(NOW, (req,), (price(10, 25, -40), price(25, 45, 80)), 1000)
    assert intervals(plan) == [
        (at(10), at(25), 750, -40),
        (at(25), at(30), 750, 80),
    ]
    assert plan.remaining_wh == 0
    assert plan.cost_eur == pytest.approx(-0.0025)


def test_price_selection_can_combine_two_separate_minimum_on_runs():
    rates = (0, 20, 200, 200, 1, 20, 200, 2)
    prices = tuple(price(i * 15, (i + 1) * 15, rate) for i, rate in enumerate(rates))
    req = request(
        optimize=True, target_soc=70, end=at(120), min_on_s=1800, min_off_s=900
    )
    (plan,) = schedule(NOW, (req,), prices, 1000)
    assert intervals(plan) == [
        (NOW, at(15), 1000, 0),
        (at(15), at(30), 1000, 20),
        (at(60), at(75), 1000, 1),
        (at(75), at(90), 1000, 20),
    ]
    assert plan.remaining_wh == 0
    assert plan.cost_eur == pytest.approx(0.01025)


def test_too_short_residual_headroom_keeps_the_lower_priority_charger_off():
    first = request("first", target_soc=75, end=at(75))
    second = request("second", end=at(85), min_on_s=1200)
    first_plan, second_plan = schedule(NOW, (first, second), (), 1000)
    assert intervals(first_plan) == [(NOW, at(75), 1000, None)]
    assert intervals(second_plan) == []
    assert second_plan.remaining_wh == 500


def test_overlapping_prices_are_rejected():
    with pytest.raises(ValueError, match="overlap"):
        schedule(
            NOW, (request(optimize=True),), (price(0, 60, 50), price(30, 75, 0)), 1000
        )


def test_partial_second_rounding_does_not_make_the_target_unreachable():
    (plan,) = schedule(NOW, (request(power_w=700),), (), 1000)
    end = NOW + timedelta(seconds=500 * 3600 / 700)
    assert intervals(plan) == [(NOW, end, 700, None)]
    assert plan.remaining_wh == 0


def test_indivisible_charger_skips_infeasible_minimum_on_time():
    (plan,) = schedule(NOW, (request(min_on_s=1801),), (), 1000)
    assert intervals(plan) == []
    assert plan.remaining_wh == 500


def test_earliest_restart_and_minimum_rest_across_price_intervals():
    req = request(optimize=True, not_before=at(5), min_off_s=1200)
    prices = (price(0, 20, 10), price(25, 40, 15), price(60, 75, 50))
    (plan,) = schedule(NOW, (req,), prices, 1000)
    assert intervals(plan) == [
        (at(5), at(20), 1000, 10),
        (at(60), at(75), 1000, 50),
    ]
    assert plan.remaining_wh == 0


def test_fall_back_uses_each_occurrence_of_the_local_hour_once():
    zone = ZoneInfo("Europe/Berlin")
    start = datetime(2026, 10, 25, 2, 30, tzinfo=zone, fold=0)
    end = start.replace(fold=1)
    req = request(start=start, end=end, target_soc=70, optimize=True)
    (plan,) = schedule(
        start,
        (req,),
        (MarketPrice(start, end, 100),),
        1000,
    )
    assert intervals(plan) == [(start.astimezone(UTC), end.astimezone(UTC), 1000, 100)]
    assert plan.intervals[0].start.tzinfo is UTC
    assert plan.need_wh == 1000
    assert plan.remaining_wh == 0
    assert plan.cost_eur == pytest.approx(0.10)


@pytest.mark.parametrize(
    "changes",
    [
        {"target_soc": 101},
        {"soc": -0.01},
        {"capacity_wh": 0},
        {"power_w": 0},
        {"efficiency": 0},
        {"efficiency": 1.01},
        {"min_on_s": -1},
        {"min_off_s": -1},
        {"passthrough_w": -1},
        {"passthrough_w": float("inf")},
        {"shared_loads": (("b1", 30), ("b1", 30))},
        {"shared_loads": (("", 30),)},
        {"shared_loads": (("b1", -1),)},
        {"shared_loads": (("b1", float("inf")),)},
        {"end": NOW},
        {"start": NOW.replace(tzinfo=None)},
        {"end": at(60).replace(tzinfo=None)},
        {"not_before": at(60).replace(tzinfo=None)},
    ],
)
def test_invalid_charge_request_is_rejected(changes):
    with pytest.raises(ValueError):
        request(**changes)


def seconds(offset):
    return NOW + timedelta(seconds=offset)


def test_guard_uses_strict_thresholds_and_exact_continuous_durations():
    guard = ChargeGuard(blocked=False)
    assert guard.update(seconds(0), 71) is False
    assert guard.update(seconds(9), 70) is False
    assert guard.update(seconds(10), 80) is False
    assert guard.update(seconds(19.999), 80) is False
    assert guard.update(seconds(20), 71) is True
    assert guard.update(seconds(22), -1) is True
    assert guard.update(seconds(26), 0) is True
    assert guard.update(seconds(27), -1) is True
    assert guard.update(seconds(31.999), -1) is True
    assert guard.update(seconds(32), -1) is False
    assert guard.update(seconds(33), 60) is False


@pytest.mark.parametrize("invalid", [None, float("nan"), float("inf")])
def test_invalid_power_unsets_the_pending_guard_timer(invalid):
    guard = ChargeGuard(blocked=True)
    assert guard.update(seconds(0), -1) is True
    assert guard.update(seconds(4), invalid) is True
    assert guard.update(seconds(5), -1) is True
    assert guard.update(seconds(10), -1) is False


def test_clock_reversal_restarts_guard_timing():
    guard = ChargeGuard(blocked=False)
    assert guard.update(seconds(0), 71) is False
    assert guard.update(seconds(8), 71) is False
    assert guard.update(seconds(2), 71) is False
    assert guard.update(seconds(11), 71) is False
    assert guard.update(seconds(12), 71) is True


def test_price_selection_preserves_a_fractional_tail_with_two_legal_runs():
    rates = (0, 0, 0, 0, 5, 0, 0)
    prices = tuple(price(i * 15, (i + 1) * 15, rate) for i, rate in enumerate(rates))
    req = request(
        optimize=True, target_soc=75, end=at(105), min_on_s=1800, min_off_s=900
    )
    (plan,) = schedule(NOW, (req,), prices, 1000)
    assert intervals(plan) == [
        (NOW, at(15), 1000, 0),
        (at(15), at(30), 1000, 0),
        (at(30), at(45), 1000, 0),
        (at(75), at(90), 1000, 0),
        (at(90), at(105), 1000, 0),
    ]
    assert plan.remaining_wh == 0
    assert plan.cost_eur == 0


def test_uniform_price_search_combines_cheapest_compatible_runs():
    rates = (0, 0, 5, 0, 5, 0, 5)
    prices = tuple(price(i * 15, (i + 1) * 15, rate) for i, rate in enumerate(rates))
    req = request(
        optimize=True, target_soc=75, end=at(105), min_on_s=1800, min_off_s=900
    )
    (plan,) = schedule(NOW, (req,), prices, 1000)
    assert intervals(plan) == [
        (NOW, at(15), 1000, 0),
        (at(15), at(30), 1000, 0),
        (at(45), at(60), 1000, 0),
        (at(60), at(75), 1000, 5),
        (at(75), at(90), 1000, 0),
    ]
    assert plan.remaining_wh == 0
    assert plan.cost_eur == pytest.approx(0.00125)


def test_nonuniform_tariff_boundaries_keep_two_legal_zero_price_runs():
    bounds = (
        (0, 15, 0),
        (15, 30, 0),
        (30, 45, 0),
        (45, 60, 0),
        (60, 67, 5),
        (67, 75, 5),
        (75, 90, 0),
        (90, 105, 0),
    )
    req = request(
        optimize=True, target_soc=75, end=at(105), min_on_s=1800, min_off_s=900
    )
    (plan,) = schedule(NOW, (req,), tuple(price(*row) for row in bounds), 1000)
    assert intervals(plan) == [
        (NOW, at(15), 1000, 0),
        (at(15), at(30), 1000, 0),
        (at(30), at(45), 1000, 0),
        (at(75), at(90), 1000, 0),
        (at(90), at(105), 1000, 0),
    ]
    assert plan.remaining_wh == 0
    assert plan.cost_eur == 0
