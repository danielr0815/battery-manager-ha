"""Counter windows, measured energy, correction debt and day projections."""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from .const import (
    CONF_EXPORT_METER_ENTITY,
    CONF_LOAD_ENERGY_ENTITY,
    CONF_LOAD_IN_HOUSE,
    CONF_LOAD_POWER_W,
    REALIZED_JUMP_MAX_FACTOR,
    REALIZED_JUMP_MAX_WH,
    SUBENTRY_TYPE_LOAD,
)

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class MeterWindow:
    """Volatile evidence and durable Wh baselines of the same metering interval."""

    readings: dict[str, float]
    last_ts: dict[str, datetime]
    relearn: set[str]
    read: Callable[[str], float | None]
    unit_factor: Callable[[str], float]

    def delta(
        self, entity_id: str, power_w: float | None, now: datetime
    ) -> float | None:
        """Advance the persisted last reading of a kWh energy counter and
        return the plausible Wh delta since the previous reading, else None.

        Jump filter (operator decision 7): negative deltas (counter reset /
        telemetry glitch) and deltas above the plausibility cap are dropped —
        but the reading STILL advances either way, otherwise a single bad
        jump would poison every later delta (the inflated baseline would keep
        producing huge deltas forever). The cap is REALIZED_JUMP_MAX_FACTOR x
        planning power x elapsed hours, where the elapsed time is measured
        since the reading's VALUE last changed — NOT since our last read: a
        coarse counter (the Fritz!Powerline publishes in ~0.1 kWh chunks) sits
        unchanged for many cycles and then delivers the whole accrual window in
        one delta, so a per-read elapsed would false-positive on every
        legitimate chunk. EVERY caller passes a power — including the export
        meter, which used to fall back to the flat absolute cap and therefore
        discarded a whole legitimate accrual after any cycle gap (planner
        failure, HA restart); since the baseline advances anyway, that energy
        was lost forever (review 2026-08-03). The absolute REALIZED_JUMP_MAX_WH
        now only covers a reading restored from the store, which carries no
        timestamp and thus no elapsed time.

        The reading is scaled by the counter's OWN unit (`_energy_unit_factor`)
        instead of assuming kWh: the options-flow selector filters by device
        class only, so a Wh-unit counter is a valid pick and would otherwise be
        read 1000x too large — every delta swallowed by the filter, all realized
        sensors stuck at 0 with nothing but a DEBUG line (review 2026-08-03).

        While the sensor is unavailable/unknown nothing is booked and the
        next valid state RE-LEARNS the baseline instead of dumping the outage
        gap as one delta.
        """
        readings: dict[str, float] = self.readings
        last_ts = self.last_ts.get(entity_id)
        if last_ts is not None and now.timestamp() < last_ts.timestamp():
            return None
        value = self.read(entity_id)
        if value is not None:
            value *= self.unit_factor(entity_id)
        if value is None or not math.isfinite(value) or value < 0:
            if entity_id in readings:
                self.relearn.add(entity_id)
                self.last_ts[entity_id] = now
            return None
        last = readings.get(entity_id)
        if last is None or not math.isfinite(last) or entity_id in self.relearn:
            # First ever reading, or the first valid state after a dropout:
            # baseline only, no delta.
            readings[entity_id] = value
            self.relearn.discard(entity_id)
            self.last_ts[entity_id] = now
            return None
        if value == last:
            # No new energy: keep the accrual window open (see the docstring
            # — the window anchors the jump cap of the NEXT change).
            return None
        delta_wh = value - last
        readings[entity_id] = value
        self.last_ts[entity_id] = now
        if delta_wh < 0.0:
            # Counter reset or telemetry backwards jump: dropped (a monotone
            # counter never legitimately decreases).
            return None
        cap = REALIZED_JUMP_MAX_WH
        if power_w and last_ts is not None:
            elapsed_h = (now.timestamp() - last_ts.timestamp()) / 3600.0
            cap = REALIZED_JUMP_MAX_FACTOR * power_w * elapsed_h
        if delta_wh > cap:
            _LOGGER.debug(
                "Realized surplus: dropping implausible counter jump of %s"
                " (+%.0f Wh, cap %.0f Wh)",
                entity_id,
                delta_wh,
                cap,
            )
            return None
        return delta_wh


def update(
    coordinator: BatteryManagerCoordinator, now: datetime, daily: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """Advance the realized (measured) surplus accounting and return the
    `realized` data block, or None when no export meter is configured
    (backend-compat: the key stays absent and everything behaves as
    before).

    Runs near the daily-breakdown assembly so the fresh per-day FORECAST
    values (`daily`) are in scope: the today values mix realized
    (measurement so far) + forecast for the rest of the day, tomorrow is
    pure forecast (operator decisions 1/4/5). The counters themselves are
    always maintained and persisted (even without an export meter — the
    feed-in integral lives here since F-REALIZED-SURPLUS).
    """
    today = now.date()
    state = coordinator._realized
    # Day rollover by LOCAL date (decision 8): the day counters restart
    # at 0; the last readings carry over as the new day's baseline, so
    # midnight itself never shows up as a counter jump.
    if state["date"] != today.isoformat():
        state["date"] = today.isoformat()
        state["lost_wh"] = 0.0
        state["prevented_wh"] = 0.0
        state["feedin_wh"] = 0.0

    changed = False
    external_delta_wh = 0.0
    prevented_delta_wh = 0.0
    for subentry_id, subentry in coordinator.entry.subentries.items():
        if subentry.subentry_type != SUBENTRY_TYPE_LOAD:
            continue
        # Jump-filter cap power: the learned planning power wins (it is
        # what the load really draws), the nominal power is the fallback.
        power_w = coordinator._load_learned_power_w.get(subentry_id) or float(
            subentry.data.get(CONF_LOAD_POWER_W, 0.0)
        )
        energy_entity = subentry.data.get(CONF_LOAD_ENERGY_ENTITY)
        if energy_entity:
            delta = coordinator._counter_delta(energy_entity, power_w or None, now)
            if delta is None:
                continue
            changed = True
            # Prevented realized (decision 5): the real energy of EVERY
            # load with an energy counter.
            prevented_delta_wh += delta
            if not bool(subentry.data.get(CONF_LOAD_IN_HOUSE, True)):
                # External load (decision 3): fed THROUGH the export
                # measuring node, so its consumption sits falsely in the
                # export counter and is subtracted below.
                external_delta_wh += delta
        else:
            # No energy counter: estimate from the EXISTING runtime
            # counter's delta x planning power instead of running a
            # second runtime integrator. The checkpoint is in-memory; a
            # restart re-arms it (the first delta after a restart is 0,
            # the same bounded loss as the runtime cursor itself).
            runtime_s = coordinator._load_runtime_seconds.get(subentry_id, 0.0)
            base = coordinator._realized_runtime_base.get(subentry_id)
            coordinator._realized_runtime_base[subentry_id] = runtime_s
            if base is not None and runtime_s > base:
                prevented_delta_wh += (runtime_s - base) / 3600.0 * power_w
                changed = True
    state["prevented_wh"] += prevented_delta_wh

    export_entity = coordinator.raw_config.get(CONF_EXPORT_METER_ENTITY)
    if export_entity:
        # Cap power of the export meter: the plant can never export more
        # than its PV peak (feed-in is passthrough, the battery is never
        # discharged to the grid), so the jump filter scales with elapsed
        # time like every load counter instead of falling back to the flat
        # absolute floor — which used to discard a whole legitimate
        # accrual after any cycle gap (review 2026-08-03).
        export_delta = coordinator._counter_delta(
            export_entity, float(coordinator.raw_config["pv_max_power_w"]), now
        )
        # Corrected export (decisions 3/4): export counter minus the real
        # consumption of the external loads fed through it. The correction
        # is CARRIED FORWARD as a debt instead of being clamped away: a
        # coarse load counter delivers ~0.1 kWh in one chunk while the
        # export meter advances a few Wh per cycle, so a per-cycle clamp
        # discarded almost the entire correction and the artefact this
        # exists to remove survived (review 2026-08-03). A load delta
        # arriving on a cycle where the export meter did not move is debt
        # too, not a loss.
        pending = external_delta_wh + state["external_debt_wh"]
        if export_delta is None:
            if pending != state["external_debt_wh"]:
                state["external_debt_wh"] = pending
                changed = True
        else:
            corr = export_delta - pending
            state["external_debt_wh"] = max(0.0, -corr)
            corr = max(0.0, corr)
            # Early feed-in (F-FEEDIN) counts as lost here — consistent
            # with the planner — and is additionally counted separately
            # below.
            state["lost_wh"] += corr
            state["true_export_total_wh"] += corr
            changed = True
    elif external_delta_wh:
        # No export meter: nothing to correct, so no debt may accumulate.
        state["external_debt_wh"] = 0.0

    # Realized early feed-in (decision 6): bridge the executor's
    # delivered-Wh integral (advanced in _apply_feedin via _feedin_tick,
    # just before this runs) into the persisted counters — the same-day
    # value only.
    delivered = coordinator._feedin_delivered
    feedin_wh = delivered[1] if delivered is not None and delivered[0] == today else 0.0
    if feedin_wh != state["feedin_wh"]:
        state["feedin_wh"] = feedin_wh
        changed = True

    if changed:
        coordinator._save_persistent_state()

    if not export_entity:
        return None
    return coordinator._realized_forecast(today, daily)


def project(
    state: Mapping[str, Any], today: date, daily: list[dict[str, Any]]
) -> dict[str, Any]:
    """Mix a projection with the same already-booked meter readings."""
    by_date = {entry["date"]: entry for entry in daily}
    today_fc = by_date.get(today.isoformat(), {})
    tomorrow_fc = by_date.get((today + timedelta(days=1)).isoformat(), {})
    lost_realized = state["lost_wh"] / 1000.0
    prevented_realized = state["prevented_wh"] / 1000.0
    return {
        "date": today.isoformat(),
        "lost_surplus_realized_kwh": round(lost_realized, 3),
        "lost_surplus_today_kwh": round(
            lost_realized + today_fc.get("lost_surplus_kwh", 0.0), 3
        ),
        "lost_surplus_tomorrow_kwh": tomorrow_fc.get("lost_surplus_kwh", 0.0),
        "prevented_export_realized_kwh": round(prevented_realized, 3),
        "prevented_export_today_kwh": round(
            prevented_realized + today_fc.get("prevented_export_kwh", 0.0), 3
        ),
        "prevented_export_tomorrow_kwh": tomorrow_fc.get("prevented_export_kwh", 0.0),
        "early_feed_in_realized_kwh": round(state["feedin_wh"] / 1000.0, 3),
        "true_export_total_kwh": round(state["true_export_total_wh"] / 1000.0, 3),
    }
