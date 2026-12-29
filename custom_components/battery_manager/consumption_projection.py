"""Estimate AC intake for a fixed dispatch without changing reserve evidence."""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Any

from .const import (
    CONF_AC_BALANCE_IN,
    CONF_AC_BALANCE_OUT,
    CONF_AC_LOAD_ENTITY,
    CONF_DC_BALANCE_IN,
    CONF_DC_BALANCE_OUT,
    CONF_DC_LOAD_ENTITY,
    SUPPORT_POWER_ENTITY_KEYS,
)
from .core.model import HourFlows, HourSlot, SupportParams, Trajectory


def conflicting_meters(cfg: dict[str, Any]) -> set[str]:
    """A PSU input cannot also be a second input, output or house meter."""
    meters = [cfg[key] for key in SUPPORT_POWER_ENTITY_KEYS if cfg.get(key)]
    house = {cfg.get(CONF_AC_LOAD_ENTITY), cfg.get(CONF_DC_LOAD_ENTITY)}
    for key in (
        CONF_AC_BALANCE_IN,
        CONF_AC_BALANCE_OUT,
        CONF_DC_BALANCE_IN,
        CONF_DC_BALANCE_OUT,
    ):
        house.update(cfg.get(key) or [])
    return {meter for meter in meters if meter in house or meters.count(meter) > 1}


def _hour_value(data: dict[str, Any], key: str, hour: int) -> float | None:
    hourly = data.get(f"{key}_by_hour")
    value = hourly[hour] if isinstance(hourly, list) and len(hourly) == 24 else None
    if value is None:
        value = data.get(key)
    if isinstance(value, (int, float)) and math.isfinite(value) and value >= 0:
        return float(value)
    return None


def project_consumption(
    slot: HourSlot, flow: HourFlows, support: SupportParams, profile: dict[str, Any]
) -> dict[str, Any]:
    """Replace the simulated PSU input once, using actual planned ON durations."""
    learning = profile.get("psu_learning", {})
    modeled = {
        "24": flow.psu24_delivered_wh / support.psu24_eta,
        "48": flow.psu48_delivered_wh / support.psu48_eta,
    }
    projected = modeled.copy()
    sources = set()
    for rail in modeled:
        flag = f"support_dc{rail}"
        if flow.switching_schedule:
            # UTC timestamps preserve both occurrences of a repeated local hour.
            hours = sum(
                (period.end.timestamp() - period.start.timestamp()) / 3600
                for period in flow.switching_schedule
                if getattr(period, flag)
            )
        else:
            hours = slot.duration if getattr(flow, flag) else 0.0
        if hours <= 0:
            continue
        data = learning.get(rail, {})
        watts = _hour_value(data, "on_w", slot.hour_of_day)
        if (
            data.get("stale")
            or watts is None
            or data.get("on_hours", data.get("hours", 0)) < 3
        ):
            sources.add("model")
            continue
        projected[rail] = watts * min(hours, slot.duration)
        sources.add("profile")

    intake = sum(projected.values())
    delta = intake - sum(modeled.values())
    # A smaller estimate can displace imports, but does not establish a path
    # to the grid. In particular, with the inverter off a profile residual
    # cannot prove either export or battery charging. Keep distinct substeps.
    absorbed = min(flow.grid_export_wh, max(0.0, delta))
    grid = max(0.0, flow.grid_import_wh + delta - absorbed)
    export = flow.grid_export_wh - absorbed
    result: dict[str, Any] = {
        "psu24_ac_w": round(projected["24"] / slot.duration, 1),
        "psu48_ac_w": round(projected["48"] / slot.duration, 1),
        "ac_total_w": round(
            (slot.ac_wh + flow.extra_ac_wh + intake) / slot.duration, 1
        ),
        "grid_import_w": grid / slot.duration,
        "grid_export_w": export / slot.duration,
        "psu_grid_import_w": min(
            grid,
            max(0.0, intake - max(0.0, slot.pv_wh - slot.ac_wh - flow.extra_ac_wh)),
        )
        / slot.duration,
        "psu_source": "mixed" if len(sources) > 1 else next(iter(sources), "model"),
    }
    estimate = profile.get("dc_estimate", {})
    dc = _hour_value(estimate, "mean_w", slot.hour_of_day)
    if not estimate.get("stale") and dc is not None and estimate.get("hours", 0) > 0:
        result["dc_estimate_w"] = round(dc, 1)
    return result


def projected_grid(trajectory: Trajectory, points: list[dict[str, Any]]) -> Trajectory:
    """Keep the original dispatch immutable and publish consistent daily totals."""
    if all(point["psu_source"] == "model" for point in points):
        return trajectory
    flows = tuple(
        replace(
            flow,
            grid_import_wh=point["grid_import_w"] * point["duration_h"],
            grid_export_wh=point["grid_export_w"] * point["duration_h"],
            psu_grid_import_wh=point["psu_grid_import_w"] * point["duration_h"]
            if point["psu_source"] != "model"
            else flow.psu_grid_import_wh,
        )
        for flow, point in zip(trajectory.flows, points, strict=True)
    )
    return replace(
        trajectory,
        flows=flows,
        total_import_wh=sum(flow.grid_import_wh for flow in flows),
        total_export_wh=sum(flow.grid_export_wh for flow in flows),
    )
