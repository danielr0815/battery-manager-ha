"""Prioritize measured slow test files in the parallel full-suite runs."""

import pytest

PRIORITY_FILES = (
    "tests/ha/test_reserve_closed_loop.py",
    "tests/ha/test_psu_forecast_display.py",
    "tests/ha/test_load_switching.py",
    "tests/ha/test_cascade_manager.py",
    "tests/ha/test_load_grid_safety.py",
    "tests/ha/test_plan_health.py",
)


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]):
    priorities = {
        config.rootpath / path: rank for rank, path in enumerate(PRIORITY_FILES)
    }
    # Stable sorting preserves pytest's order within each file.
    items.sort(key=lambda item: priorities.get(item.path, len(priorities)))
