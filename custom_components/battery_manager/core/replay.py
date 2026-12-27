"""Versioned, local-only planner recordings; no HA imports or executable input."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import fields, is_dataclass, replace
from datetime import date, datetime
from functools import cache
from math import isfinite
from types import UnionType
from typing import Any, Literal, TypeAliasType, get_args, get_origin, get_type_hints

from . import model
from .model import PlanInputs, PlanResult, SystemConfig
from .optimize import plan

SCHEMA_VERSION = 1
# Only our frozen model types can be constructed. Never import a type named
# by a downloaded recording or use pickle/eval to reconstruct a plan.
_TYPES = {
    name: value
    for name, value in vars(model).items()
    if isinstance(value, type) and is_dataclass(value)
}


def encode(value: Any) -> Any:
    """Preserve tuple, date, datetime and mapping keys through ordinary JSON."""
    if is_dataclass(value) and not isinstance(value, type):
        return {
            "type": type(value).__name__,
            "fields": {
                field.name: encode(getattr(value, field.name))
                for field in fields(value)
                if field.metadata.get("record", True)
            },
        }
    if isinstance(value, datetime):
        return {"datetime": value.isoformat()}
    if isinstance(value, date):
        return {"date": value.isoformat()}
    if isinstance(value, tuple):
        return {"tuple": [encode(item) for item in value]}
    if isinstance(value, Mapping):
        return {"mapping": [[encode(key), encode(item)] for key, item in value.items()]}
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise ValueError(f"Unsupported recording value: {type(value).__name__}")


@cache
def _hints(
    cls: type, date_type: type[date], datetime_type: type[datetime]
) -> dict[str, Any]:
    # A clock replacement can change datetime and date while the model
    # classes stay loaded. Use the same temporal types as the decoder.
    return get_type_hints(cls, localns={"date": date_type, "datetime": datetime_type})


def _matches(value: Any, hint: Any) -> bool:
    """Check trusted model annotations without JSON's bool/number coercions."""
    if isinstance(hint, TypeAliasType):
        return _matches(value, hint.__value__)
    origin, args = get_origin(hint), get_args(hint)
    if origin is UnionType:
        return any(_matches(value, choice) for choice in args)
    if origin is Literal:
        return any(type(value) is type(v) and value == v for v in args)
    if origin is tuple:
        if len(args) == 2 and args[1] is ...:
            return isinstance(value, tuple) and all(_matches(v, args[0]) for v in value)
        return (
            isinstance(value, tuple)
            and len(value) == len(args)
            and all(_matches(v, t) for v, t in zip(value, args, strict=True))
        )
    if origin is Mapping:
        return isinstance(value, Mapping) and all(
            _matches(k, args[0]) and _matches(v, args[1]) for k, v in value.items()
        )
    if hint is float:
        return type(value) in (float, int) and isfinite(value)
    return type(value) is hint


def valid_schema(record: dict) -> bool:
    """JSON booleans and floating-point versions are not schema identifiers."""
    version = record.get("schema_version")
    return type(version) is int and version == SCHEMA_VERSION


def timestamp(value: str) -> datetime:
    """Reject calendar dates, including compact and ISO week forms."""
    try:
        date.fromisoformat(value)
    except ValueError:
        return datetime.fromisoformat(value)
    raise ValueError("Expected timestamp with time of day")


def decode(value: Any) -> Any:
    """Decode only the schema's explicit, non-executable type vocabulary."""
    if not isinstance(value, dict):
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        raise ValueError("Invalid recording scalar")
    if (
        set(value) == {"type", "fields"}
        and isinstance(value["type"], str)
        and value["type"] in _TYPES
    ):
        try:
            cls = _TYPES[value["type"]]
            hints = _hints(cls, date, datetime)
            values = {key: decode(item) for key, item in value["fields"].items()}
            for key, item in values.items():
                if key not in hints or not _matches(item, hints[key]):
                    raise ValueError(f"Incorrect type for {key}")
            return cls(**values)
        except (TypeError, AttributeError, ValueError) as err:
            raise ValueError(f"Invalid recording {value['type']}: {err}") from err
    if set(value) == {"datetime"} and isinstance(value["datetime"], str):
        return timestamp(value["datetime"])
    if set(value) == {"date"} and isinstance(value["date"], str):
        return date.fromisoformat(value["date"])
    if set(value) == {"tuple"} and isinstance(value["tuple"], list):
        return tuple(decode(item) for item in value["tuple"])
    if set(value) == {"mapping"} and isinstance(value["mapping"], list):
        pairs = value["mapping"]
        if not all(isinstance(pair, list) and len(pair) == 2 for pair in pairs):
            raise ValueError("Invalid mapping entry")
        try:
            mapping = {decode(key): decode(item) for key, item in pairs}
        except TypeError as err:
            raise ValueError("Invalid mapping key") from err
        if len(mapping) != len(pairs):
            raise ValueError("Duplicate mapping key")
        return mapping
    raise ValueError("Unknown recording structure or model type")


def recording(
    config: SystemConfig, inputs: PlanInputs, result: PlanResult
) -> dict[str, Any]:
    """Capture effective inputs together with their own result, not a later config."""
    return {
        "schema_version": SCHEMA_VERSION,
        "config": encode(config),
        "inputs": encode(inputs),
        "result": encode(result),
    }


def replay(record: dict[str, Any]) -> tuple[PlanResult, bool]:
    """Recompute a recording and compare every result field, including timing."""
    if not valid_schema(record):
        raise ValueError("Unsupported planner recording schema")
    config, inputs = decode(record["config"]), decode(record["inputs"])
    if not isinstance(config, SystemConfig) or not isinstance(inputs, PlanInputs):
        raise ValueError("Recording must contain SystemConfig and PlanInputs")
    expected = decode(record["result"])
    if not isinstance(expected, PlanResult):
        raise ValueError("Recording must contain PlanResult")
    result = plan(config, inputs)
    compared = result
    if "appliance_advisories" not in record["result"]["fields"]:
        # Old recordings never captured these explanations. Compare every
        # previously recorded field, while new recordings check reasons too.
        compared = replace(result, appliance_advisories={})
    if "reserve_decision" not in record["result"]["fields"]["trajectory"]["fields"]:
        # A historical recording has no explanatory reserve snapshot to
        # compare. Its physical flows still participate in the comparison.
        compared = replace(
            compared,
            trajectory=replace(compared.trajectory, reserve_decision=None),
        )
    if len(expected.trajectory.flows) == len(compared.trajectory.flows):
        recorded_flows = record["result"]["fields"]["trajectory"]["fields"]["flows"][
            "tuple"
        ]
        compared = replace(
            compared,
            trajectory=replace(
                compared.trajectory,
                flows=tuple(
                    replace(
                        flow,
                        grid_segments=flow.grid_segments
                        if "grid_segments" in recorded["fields"]
                        else None,
                        switching_schedule=flow.switching_schedule
                        if "switching_schedule" in recorded["fields"]
                        else (),
                        support_dc48_requested=flow.support_dc48_requested
                        if "support_dc48_requested" in recorded["fields"]
                        else None,
                        psu_grid_import_wh=flow.psu_grid_import_wh
                        if "psu_grid_import_wh" in recorded["fields"]
                        else None,
                        dc_deficit_intervals=flow.dc_deficit_intervals
                        if "dc_deficit_intervals" in recorded["fields"]
                        else None,
                    )
                    for flow, recorded in zip(
                        compared.trajectory.flows, recorded_flows, strict=True
                    )
                ),
            ),
        )
    if compared.trajectory.reserve_decision is not None:
        recorded_decision = record["result"]["fields"]["trajectory"]["fields"].get(
            "reserve_decision"
        )
        if (
            isinstance(recorded_decision, dict)
            and "joint" not in recorded_decision["fields"]
        ):
            decision = compared.trajectory.reserve_decision
            assert decision is not None
            compared = replace(
                compared,
                trajectory=replace(
                    compared.trajectory, reserve_decision=replace(decision, joint=None)
                ),
            )
        recorded_joint = (
            recorded_decision["fields"].get("joint")
            if isinstance(recorded_decision, dict)
            else None
        )
        observed_decision = compared.trajectory.reserve_decision
        if (
            observed_decision is not None
            and observed_decision.joint is not None
            and isinstance(recorded_joint, dict)
        ):
            # 0.62.0 recorded the physical/economic joint summary before these
            # additive candidate observations existed. Ignore only absent
            # fields; observations explicitly captured by newer recordings
            # remain part of exact replay comparison.
            joint = observed_decision.joint
            compared = replace(
                compared,
                trajectory=replace(
                    compared.trajectory,
                    reserve_decision=replace(
                        observed_decision,
                        joint=replace(
                            joint,
                            target_diagnostics=joint.target_diagnostics
                            if "target_diagnostics" in recorded_joint["fields"]
                            else (),
                            target_diagnostics_truncated=joint.target_diagnostics_truncated
                            if "target_diagnostics_truncated"
                            in recorded_joint["fields"]
                            else False,
                        ),
                    ),
                ),
            )
        if (
            isinstance(recorded_decision, dict)
            and "market_ranking_reason" not in recorded_decision["fields"]
        ):
            legacy_decision = compared.trajectory.reserve_decision
            assert legacy_decision is not None
            compared = replace(
                compared,
                trajectory=replace(
                    compared.trajectory,
                    reserve_decision=replace(
                        legacy_decision,
                        market_ranking_reason="load_priority_no_prices",
                    ),
                ),
            )
    return result, encode(compared) == encode(expected)
