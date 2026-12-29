"""HA measurements and immutable, dated requests for one-shot grid charging."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

from . import grid_settings as gs
from . import grid_storage, market, system_config
from .const import (
    CONF_CASCADE_MEMBER_IDS,
    CONF_LOAD_OUTPUT_OVERHEAD_W,
    CONF_LOAD_OUTPUT_SWITCH,
    DEFAULT_CONFIG,
)
from .core.grid_charge import ChargeInterval, ChargePlan, ChargeRequest, schedule
from .core.model import MarketPrice
from .source_health import soc_unit_valid

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator

# An immediate action must not become an indefinite charger after a sensor failure.
IMMEDIATE_LIMIT = timedelta(days=1)
MAIN_MAX_TARGET_SOC = 100.0


@dataclass(frozen=True)
class Order:
    storage_id: str
    target_soc: float
    start: datetime
    end: datetime
    optimize: bool

    def dump(self) -> dict[str, Any]:
        return {
            **asdict(self),
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
        }


def parse_order(data: dict[str, Any], maximum: float, now: datetime) -> Order:
    times = []
    for key in ("start", "end"):
        value = data.get(key)
        if isinstance(value, str):
            value = dt_util.parse_datetime(value)
        if key in data and (
            not isinstance(value, datetime) or value.utcoffset() is None
        ):
            raise ServiceValidationError(
                "Grid charging requires a timestamp with UTC offset"
            )
        times.append(dt_util.as_utc(value) if value else None)
    start, end = times
    optimize = data.get("optimize", False)
    if (start or optimize) and end is None:
        raise ServiceValidationError("A charging window requires an end time")
    start = start or now
    end = end or start + IMMEDIATE_LIMIT
    if end <= max(start, now) or not 0 < float(data["target_soc"]) <= maximum:
        raise ServiceValidationError("Invalid charging window or target SOC")
    return Order(data["storage_id"], float(data["target_soc"]), start, end, optimize)


def fresh(c: BatteryManagerCoordinator, entity: str | None, seconds: int = 30) -> bool:
    state = c.hass.states.get(entity) if entity else None
    return bool(
        state
        and not state.attributes.get("restored")
        and not state.attributes.get("assumed_state")
        and 0 <= (dt_util.utcnow() - state.last_reported).total_seconds() <= seconds
    )


def watts(c: BatteryManagerCoordinator, entity: str | None) -> float | None:
    if entity and fresh(c, entity):
        return c._reserve_power(entity)
    return None


def main_soc(c: BatteryManagerCoordinator) -> float | None:
    entity = c.raw_config["soc_entity"]
    value = c._read_float(entity)
    if (
        value is not None
        and 0 <= value <= 100
        and fresh(c, entity)
        and soc_unit_valid(c.hass.states.get(entity))
        and c._house_soc_stale is None
    ):
        return value
    return None


@dataclass(frozen=True)
class Storage:
    name: str
    max_soc: float
    max_target_soc: float
    capacity: float
    power: float
    efficiency: float
    soc: float | None
    measured_w: float | None
    not_before: datetime | None = None
    min_off_s: float = 0
    min_on_s: float = 0
    cached_soc: float | None = None
    cached_soc_at: datetime | None = None

    @property
    def planning_soc(self) -> float | None:
        return self.soc if self.soc is not None else self.cached_soc


def storages(c: BatteryManagerCoordinator, now: datetime) -> dict[str, Storage]:
    cfg = c.raw_config
    result = {}
    if cfg.get(gs.TAKEOVER):
        result[gs.MAIN] = Storage(
            c.entry.title,
            cfg["battery_max_soc_percent"],
            MAIN_MAX_TARGET_SOC,
            cfg["battery_capacity_wh"],
            min(cfg[gs.POWER], cfg["charger_max_power_w"]),
            cfg["battery_charge_efficiency"] * cfg["charger_efficiency"],
            main_soc(c),
            watts(c, cfg.get(gs.BATTERY)),
        )
    for load in system_config._loads(c.entry):
        if (
            not load.energy_limited
            or load.capacity_wh <= 0
            or load.nominal_power_w <= 0
        ):
            continue
        key = load.load_id
        body = dict(c.entry.subentries[key].data)
        measured = grid_storage.power(c, key)
        # A plug is binary. Never book only a fraction of its actual AC demand.
        estimate = c.load_planning_power_diagnostics(key)["planning_power_w"]
        demand = max(load.nominal_power_w, estimate or 0, measured or 0)
        live_soc = grid_storage.soc(c, key)
        cached_soc, cached_soc_at = (
            grid_storage.cached_soc(c, key, now) if live_soc is None else None
        ) or (None, None)
        result[key] = Storage(
            load.name,
            load.target_soc_percent,
            load.target_soc_percent,
            load.capacity_wh,
            demand,
            load.eta_charge,
            live_soc,
            measured,
            c._load_not_before(key, body, now),
            load.min_off_min * 60,
            0
            if load.gate_stop_capable or key in c.grid_storage.owned
            else load.min_runtime_min * 60,
            cached_soc,
            cached_soc_at,
        )
    return result


def site_base(c: BatteryManagerCoordinator, units: dict[str, Storage]) -> float | None:
    """Subtract measured own demand once. Never count future PV as guaranteed."""
    cfg = c.raw_config
    grid = watts(c, gs.grid_meter(cfg))
    battery = watts(c, cfg.get(gs.BATTERY))
    if grid is None or battery is None:
        return None
    # When discharge is locked, the grid may also have to pick up the AC load.
    base = grid + max(0.0, -battery)
    if c.grid_charge.control.owns_import:
        base -= min(max(0.0, battery), c.grid_charge.control.request_w)
    for key in c.grid_storage.owned:
        if key in units:
            base -= max(0.0, units[key].measured_w or 0.0)
    return base


def route_loads(
    c: BatteryManagerCoordinator, key: str, *, measured_base: bool = True
) -> tuple[tuple[str, float], ...]:
    """Reserve upstream outputs the site budget does not already account for."""
    for sub in c.entry.subentries.values():
        members = sub.data.get(CONF_CASCADE_MEMBER_IDS, ())
        if key in members:
            reserve: dict[str, float] = {}
            source = gs.grid_meter(c.raw_config) if measured_base else None
            meter = c.hass.states.get(source) if source else None
            for member in members[: members.index(key)]:
                data = c.entry.subentries[member].data
                output = data.get(CONF_LOAD_OUTPUT_SWITCH)
                state = c.hass.states.get(output) if meter and output else None
                if (
                    meter
                    and state is not None
                    and grid_storage.reported(c, output) is True
                    and meter.last_reported > state.last_changed
                ):
                    continue
                power = float(data.get(CONF_LOAD_OUTPUT_OVERHEAD_W) or 0)
                if math.isfinite(power) and power > 0:
                    actor = output or f"member:{member}"
                    reserve[actor] = max(reserve.get(actor, 0), power)
            return tuple(reserve.items())
    return ()


def _forecast_load(c: BatteryManagerCoordinator) -> tuple[ChargeInterval, ...]:
    """Turn the published AC forecast into disjoint periods on the UTC axis."""
    forecast = (c.data or {}).get("consumption_forecast")
    if not isinstance(forecast, (tuple, list)):
        return ()
    candidates = []
    for row in forecast:
        if not isinstance(row, dict) or not isinstance(row.get("t"), str):
            continue
        try:
            start = dt_util.parse_datetime(row["t"])
            duration = float(row["duration_h"])
            power = float(row["ac_w"])
            if (
                start is None
                or start.utcoffset() is None
                or not math.isfinite(duration)
                or not math.isfinite(power)
                or duration <= 0
                or power < 0
            ):
                continue
            start = dt_util.as_utc(start)
            end = start + timedelta(hours=duration)
        except KeyError, TypeError, ValueError, OverflowError:
            continue
        if start < end:
            candidates.append(ChargeInterval(start, end, power, None))
    result: list[ChargeInterval] = []
    for interval in sorted(candidates, key=lambda item: item.start):
        if not result or result[-1].end <= interval.start:
            result.append(interval)
    return tuple(result)


def allocation(
    c: BatteryManagerCoordinator,
    units: dict[str, Storage],
    orders: dict[str, Order],
    now: datetime,
    rates: tuple[MarketPrice, ...] | None = None,
) -> dict[str, ChargePlan]:
    cfg = c.raw_config
    forecast = _forecast_load(c)
    base = cfg.get("ac_base_load_w")
    if base is None and forecast:
        # A published site forecast has its own output reservations. Use the
        # static base for gaps to avoid counting already measured outputs twice.
        base = DEFAULT_CONFIG["ac_base_load_w"]
    measured_base = base is None
    if measured_base:
        base = site_base(c, units)
    available = max(0.0, cfg[gs.LIMIT] - max(0.0, base or 0.0))
    prices = price_series(c, now) if rates is None else rates
    reqs = []
    for key, unit in units.items():
        order = orders.get(key)
        if not order or now >= order.end:
            continue
        # A sleeping station can reserve wake time, never an unconditional ON.
        reqs.append(
            ChargeRequest(
                key,
                order.target_soc,
                unit.planning_soc or 0,
                unit.capacity,
                unit.power,
                unit.efficiency,
                order.start,
                order.end,
                order.optimize,
                adjustable=key == gs.MAIN,
                min_on_s=unit.min_on_s,
                min_off_s=unit.min_off_s,
                not_before=unit.not_before,
                shared_loads=route_loads(c, key, measured_base=measured_base),
            )
        )
    return {
        p.storage_id: p
        for p in schedule(
            now,
            tuple(reqs),
            prices,
            available,
            house_load=forecast,
            import_limit_w=cfg[gs.LIMIT],
        )
    }


def describe(unit: Storage, order: Order, plan: ChargePlan) -> dict[str, Any]:
    periods = [
        {
            "start": i.start.isoformat(),
            "end": i.end.isoformat(),
            "power_w": i.power_w,
            "eur_per_mwh": i.eur_per_mwh,
        }
        for i in plan.intervals
    ]
    known = unit.planning_soc is not None
    covered = math.isclose(plan.remaining_wh, 0, abs_tol=1e-6) and known
    return {
        **order.dump(),
        "intervals": periods,
        "planned_start": periods[0]["start"] if periods else None,
        "planned_end": periods[-1]["end"] if periods and covered else None,
        "need_wh": plan.need_wh if known else None,
        "remaining_wh": plan.remaining_wh if known else None,
        "cost_eur": plan.cost_eur if known else None,
    }


def price_series(
    c: BatteryManagerCoordinator, now: datetime
) -> tuple[MarketPrice, ...]:
    cfg = c.raw_config
    prices, _ = market.read_prices(
        c.hass,
        {
            market.CONF_MARKET_ENABLED: True,
            market.CONF_MARKET_ENTITY: cfg.get(gs.TARIFF)
            or cfg.get(market.CONF_MARKET_ENTITY),
        },
        now,
    )
    return prices


def series(
    c: BatteryManagerCoordinator,
    order: Order,
    now: datetime,
    rates: tuple[MarketPrice, ...] | None = None,
) -> list[dict[str, Any]]:
    return [
        {
            "start": p.start.isoformat(),
            "end": p.end.isoformat(),
            "eur_per_mwh": p.eur_per_mwh,
        }
        for p in (price_series(c, now) if rates is None else rates)
        if p.start < order.end and p.end > order.start
    ]
