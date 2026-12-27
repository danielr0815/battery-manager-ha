"""The offline benchmark exposes stable work and independently timed repeats."""

import json
import statistics
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from core.model import HourSlot, PlanInputs, SystemConfig
from core.optimize import plan
from core.replay import recording

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "benchmark_planner.py"
CORE = ROOT / "custom_components" / "battery_manager" / "core"


def benchmark(*options):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, options)],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def test_hourly_benchmark_keeps_work_and_physical_result_stable():
    result = benchmark("--scenario", "hourly", "--repeats", 2, "--memory-repeats", 1)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert (report["slots"], report["loads"]) == (64, 2)
    # Includes grid_segments. Removing only that field reproduces the previous digest.
    assert report["result_sha256"] == (
        "12c6dd208f5362fd22a3552e9a78a036bc44b6eed10bb2235e002f51631fc4e8"
    )
    runs = report["runs"]
    assert len(runs) == 2
    for run in runs:
        assert run["work"]["physical_steps"] == 824
        assert run["work"]["step_requests"] == 3784
        assert 0 < run["work"]["aggregations"] < 160
        assert run["seconds"] > 0
        assert run["cpu_seconds"] > 0
    assert report["median_seconds"] == statistics.median(row["seconds"] for row in runs)
    assert report["median_cpu_seconds"] == statistics.median(
        row["cpu_seconds"] for row in runs
    )
    (peak,) = report["peak_bytes"]
    assert isinstance(peak, int) and peak > 0


def test_benchmark_reads_ha_recording_with_explicit_core_and_no_memory_run(tmp_path):
    now = datetime(2026, 12, 26, 10, tzinfo=UTC)
    config = SystemConfig()
    inputs = PlanInputs(now, 60, (HourSlot(0, now, 0.5, 10, 0, 1000, 0),))
    expected = plan(config, inputs)
    path = tmp_path / "diagnostics.json"
    path.write_text(
        json.dumps({"data": {"planner_recording": recording(config, inputs, expected)}})
    )
    result = benchmark(path, "--core-dir", CORE, "--repeats", 1, "--memory-repeats", 0)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["slots"] == 1
    assert report["peak_bytes"] == []
    (run,) = report["runs"]
    assert run["import_wh"] == expected.trajectory.total_import_wh > 0
    assert run["export_wh"] == expected.trajectory.total_export_wh == 0


@pytest.mark.parametrize("option", ["--repeats", "--memory-repeats"])
def test_benchmark_rejects_negative_repeat_counts(option):
    result = benchmark("--scenario", "hourly", option, -1)
    assert result.returncode == 2
    assert option in result.stderr
    assert not result.stdout
