#!/usr/bin/env python3
"""Measure warm, complete offline plans in one isolated process per core.

Use --scenario hourly --repeats 20 --memory-repeats 3 for the 64-slot case.
Repeat with --core-dir /path/to/other/core. Compare result_sha256 for exact
replay equivalence. Timings exclude work counters and memory measurements.
Local recordings may replace a scenario. No raw inputs or identifiers are printed.
"""

import argparse
import hashlib
import importlib.util
import json
import statistics
import sys
import time
import tracemalloc
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo


def scenario(name):
    """Fixed synthetic inputs, including the original 0.78/0.79 comparison."""
    from core.model import (
        CascadeMember,
        HourSlot,
        LoadCascade,
        PlanInputs,
        ReserveParams,
        SupportParams,
        SurplusLoad,
        SurplusLoadState,
        SystemConfig,
    )
    from core.series import build_slots

    now = datetime(2026, 6, 6, 8, 15, tzinfo=UTC)
    if name == "reserve":
        config = SystemConfig(
            reserve=ReserveParams(enabled=True),
            support=SupportParams(
                configured=True, coordinated=True, psu48_bus_voltage_v=48
            ),
        )
        return config, build_slots(config, now.replace(hour=17), 12, [10])
    if name == "cascade":
        battery = SurplusLoad(
            "b",
            "Storage",
            300,
            energy_limited=True,
            capacity_wh=2000,
            target_soc_percent=90,
            gate_stop_capable=True,
        )
        config = SystemConfig(
            loads=(battery, SurplusLoad("leaf", "Leaf", 300)),
            cascades=(LoadCascade("chain", (CascadeMember("b", 20, 50),), "leaf"),),
        )
        slots = tuple(
            HourSlot(i, now + timedelta(hours=i), 1.0, now.hour + i, pv, 0, 0)
            for i, pv in enumerate((0, 1000, 1000, 1000, 1000, 1000))
        )
        states = (
            SurplusLoadState(
                "b", soc_percent=90, soc_source="live", soc_observed_at=now
            ),
            SurplusLoadState("leaf"),
        )
        return config, PlanInputs(now, 5, slots, states)
    config = SystemConfig(
        loads=(SurplusLoad("l1", "Dry", 350), SurplusLoad("l2", "Heat", 500))
    )
    if name == "hourly":
        return config, build_slots(config, now, 80, [10, 7, 12])
    month, day = (3, 29) if name == "spring" else (10, 25)
    start = datetime(2026, month, day, 0, 15, tzinfo=ZoneInfo("Europe/Berlin"))
    return config, build_slots(config, start, 80, [10])


def count_work(config, inputs):
    """Instrument one separate run, including old and current physics entry points."""
    from contextlib import ExitStack
    from unittest.mock import patch

    from core import reserve, support
    from core.optimize import plan

    simulate = importlib.import_module("core.simulate")
    counts: dict[str, int] = {}

    def counted(name, function):
        def run(*values, **options):
            counts[name] = counts.get(name, 0) + 1
            return function(*values, **options)

        return run

    physical = counted("physical_steps", reserve.step_hour)
    with (
        patch.object(reserve, "step_hour", physical),
        patch.object(simulate, "step_hour", physical),
        patch.object(support, "step_hour", physical),
        patch.object(
            reserve, "_step_hour", counted("step_requests", reserve._step_hour)
        ),
        patch.object(
            reserve,
            "_simulate_reserve_policy",
            counted("policy_runs", reserve._simulate_reserve_policy),
        ),
        ExitStack() as stack,
    ):
        # Older releases aggregate in the simulation module or inline.
        for module in (reserve, simulate, support):
            if hasattr(module, "aggregate_flows"):
                stack.enter_context(
                    patch.object(
                        module,
                        "aggregate_flows",
                        counted("aggregations", module.aggregate_flows),
                    )
                )
        return counts, plan(config, inputs)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("recording", type=Path, nargs="?")
    source.add_argument(
        "--scenario", choices=("hourly", "reserve", "cascade", "spring", "autumn")
    )
    parser.add_argument(
        "--core-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1]
        / "custom_components/battery_manager/core",
    )
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--memory-repeats", type=int, default=0)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    if args.memory_repeats < 0:
        parser.error("--memory-repeats must be nonnegative")
    spec = importlib.util.spec_from_file_location(
        "core",
        args.core_dir / "__init__.py",
        submodule_search_locations=[str(args.core_dir)],
    )
    if spec is None or spec.loader is None:
        parser.error("Cannot import the selected core")
    package = importlib.util.module_from_spec(spec)
    sys.modules["core"] = package
    spec.loader.exec_module(package)
    from core.optimize import plan
    from core.replay import decode, encode

    if args.recording:
        record = json.loads(args.recording.read_text())
        record = record.get("data", record)
        record = record.get("planner_recording", record)
        config, inputs = decode(record["config"]), decode(record["inputs"])
    else:
        config, inputs = scenario(args.scenario)

    warm = plan(config, inputs)
    runs = []
    for _ in range(args.repeats):
        start = time.perf_counter_ns()
        cpu_start = time.process_time_ns()
        result = plan(config, inputs)
        cpu = time.process_time_ns() - cpu_start
        elapsed = time.perf_counter_ns() - start
        if result != warm:
            raise RuntimeError("Warm plan changed during timing")
        runs.append({"seconds": elapsed / 1e9, "cpu_seconds": cpu / 1e9})
        del result

    peaks = []
    for _ in range(args.memory_repeats):
        tracemalloc.start(1)
        try:
            result = plan(config, inputs)
            peaks.append(tracemalloc.get_traced_memory()[1])
        finally:
            tracemalloc.stop()
        if result != warm:
            raise RuntimeError("Warm plan changed during memory measurement")
        del result

    counts, result = count_work(config, inputs)
    if result != warm:
        raise RuntimeError("Instrumentation changed the plan")
    trajectory = result.trajectory
    unserved = sum(flow.unserved_dc_wh for flow in trajectory.flows)
    outcomes = {
        "work": counts,
        "import_wh": trajectory.total_import_wh,
        "export_wh": trajectory.total_export_wh,
        "unserved_dc_wh": unserved,
        "served_dc_wh": sum(slot.dc_wh for slot in inputs.slots) - unserved,
        "ac_output_wh": sum(flow.inverter_output_wh for flow in trajectory.flows),
        "end_energy_wh": config.battery.energy_wh(trajectory.end_soc_percent),
    }
    encoded = json.dumps(
        encode(result), sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
    print(
        json.dumps(
            {
                "slots": len(inputs.slots),
                "loads": len(config.loads),
                "appliances": len(config.appliances),
                "result_sha256": hashlib.sha256(encoded).hexdigest(),
                "median_seconds": statistics.median(run["seconds"] for run in runs),
                "median_cpu_seconds": statistics.median(
                    run["cpu_seconds"] for run in runs
                ),
                "peak_bytes": peaks,
                "runs": [run | outcomes for run in runs],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
