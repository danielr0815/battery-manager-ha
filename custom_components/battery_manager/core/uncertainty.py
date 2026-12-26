"""Forecast uncertainty shared by planning and reserve simulation."""

from .model import HourSlot, PlanInputs, SystemConfig
from .simulation_steps import split_slot

# Below 25 Wh forecast ratios are dominated by rounding/cold-start noise.
QUANTILE_RATIO_MIN_WH = 25.0

# Operator 2026-10-06: each day's insurance follows its own forecast spread.
# A shared capacity cap diluted tomorrow's buffer when further days were added.
# One quarter of the physically bounded upper spread still avoids full P90
# optimisation; DC obligations independently limit optional discharge.
RESERVE_PV_SPREAD_SHARE = 0.25


def valid_band(median: float, lower: float | None, upper: float | None) -> bool:
    """Assess noise against the source hour, before any physical subdivision."""
    return (
        lower is not None
        and upper is not None
        and median >= QUANTILE_RATIO_MIN_WH
        and upper - lower > max(1.0, 0.01 * median)
    )


def quantile_band_slots(slots) -> list[bool]:
    """Per-slot band presence per F-QUANTILE-BANDS D2 — THE cold-start rule.

    A slot HAS a band iff p10/p90 data covers it, the median PV is at least
    QUANTILE_RATIO_MIN_WH, and the spread `p90 - p10` exceeds
    max(1.0 Wh, 1 % of pv_wh). A COLLAPSED band (p10 == p90, the balcony
    forecaster's cold-start signature) counts as NO band: it means "no
    evidence", NOT "no uncertainty" — treating it as certainty would make the
    Z4 stress WEAKER than the scalar alpha on exactly the bins that have no
    history yet. Single source of truth, shared by `_effective_uncertainty`
    and the coordinator's `quantile_coverage` diagnostics (R7).
    """
    band: list[bool] = []
    for slot in slots:
        band.append(
            valid_band(slot.pv_wh, slot.pv_p10_wh, slot.pv_p90_wh)
            if slot.source_band is None
            else slot.source_band
            and slot.pv_wh > 0
            and slot.pv_p10_wh is not None
            and slot.pv_p90_wh is not None
        )
    return band


def effective_uncertainty(
    inputs: PlanInputs, alpha: float, beta: float
) -> tuple[list[float], list[float], list[bool]]:
    """Per-slot stress/optimism vectors from the empirical P10/P90 bands
    (F-QUANTILE-BANDS D1/D3), with per-slot scalar fallback.

    Where a slot carries a band (D2), the ratios against the median replace
    the scalar dials: `stress = clamp(p10/pv, 0.1, 1.0)` and
    `optimism = clamp(p90/pv, 1.0, 2.0)` — the clamps guard junk ratios, and
    simulate()'s FIX-8 physical peak clamp additionally bounds optimism
    downstream. Everywhere else the scalars apply unchanged, so with no bands
    anywhere the vectors are uniform and the plan is bit-identical to the
    scalar-era behaviour at the same alpha/beta (R8); a partially covered day
    mixes evidence and fallback IN THE SAME simulation vector (R9).
    """
    band = quantile_band_slots(inputs.slots)
    stress: list[float] = []
    optimism: list[float] = []
    for slot, has_band in zip(inputs.slots, band, strict=True):
        if has_band:
            # quantile_band_slots() only flags slots whose p10/p90 both exist.
            assert slot.pv_p10_wh is not None and slot.pv_p90_wh is not None
            stress.append(min(1.0, max(0.1, slot.pv_p10_wh / slot.pv_wh)))
            optimism.append(min(2.0, max(1.0, slot.pv_p90_wh / slot.pv_wh)))
        else:
            stress.append(alpha)
            optimism.append(beta)
    return stress, optimism, band


def _reserve_spread_wh(slot: HourSlot, scale: float, peak: float) -> float:
    """Clip each physical period before averaging the bounded upper spread."""
    if slot.pv_segments:
        return sum(
            _reserve_spread_wh(part, scale, peak)
            for part, _ in split_slot(slot, coordinated=False)
        )
    cap = peak * slot.duration
    return RESERVE_PV_SPREAD_SHARE * max(
        0.0, min(slot.pv_wh * scale, cap) - min(slot.pv_wh, cap)
    )


def reserve_preparation_scales(
    config: SystemConfig,
    inputs: PlanInputs,
    physical: tuple[tuple[int, HourSlot, float], ...] | None = None,
) -> list[float]:
    """Expected PV plus bounded, spread-dependent storage-space insurance.

    The upper series still describes uncertainty, not an expected sunny day.
    Physical peak clipping happens before measuring the spread. No fixed Wh
    ceiling or other forecast day changes a slot's insurance; DC and consumption
    uncertainty retain independent priority in the reserve planner.
    """
    _, upper, _ = effective_uncertainty(
        inputs, config.control.predrain_pv_confidence, config.reserve.upper_pv_factor
    )
    # Keep the original hour's band decision on a physically finer grid.
    # Uniform hours can still use one scale for all their five-minute steps.
    slots = (
        ((i, part) for i, part, _ in physical)
        if physical is not None
        else enumerate(inputs.slots)
    )
    return [
        1.0 + _reserve_spread_wh(slot, upper[i], config.pv.peak_power_w) / slot.pv_wh
        if slot.pv_wh > 0
        else 1.0
        for i, slot in slots
    ]
