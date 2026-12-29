"""Verify that the full-suite priority plugin only changes file order."""

from types import SimpleNamespace

from scripts.pytest_order import pytest_collection_modifyitems


def test_prioritizes_slow_files_and_preserves_every_collected_item(tmp_path):
    nodeids = [
        "tests/core/test_reserve_closed_loop.py::test_same_basename",
        "tests/ha/test_plan_health.py::test_plan",
        "tests/ha/test_aaa.py::test_unlisted",
        "tests/ha/test_load_grid_safety.py::test_safety",
        "tests/ha/test_cascade_manager.py::test_cascade",
        "tests/ha/test_load_switching.py::test_switch",
        "tests/ha/test_psu_forecast_display.py::test_forecast",
        "tests/ha/test_reserve_closed_loop.py::TestReserve::test_first[z]",
        "tests/ha/test_reserve_closed_loop.py::TestReserve::test_first[a]",
        "tests/ha/test_reserve_closed_loop.py::test_last",
        "tests/ha/test_reserve_closed_loop.py::test_last",
    ]
    original = [
        SimpleNamespace(nodeid=nodeid, path=tmp_path / nodeid.split("::", 1)[0])
        for nodeid in nodeids
    ]
    items = original.copy()
    config = SimpleNamespace(rootpath=tmp_path)

    pytest_collection_modifyitems(config, items)

    expected_order = [7, 8, 9, 10, 6, 5, 4, 3, 1, 0, 2]
    assert [id(item) for item in items] == [
        id(original[index]) for index in expected_order
    ]
    assert [item.nodeid for item in items] == [
        nodeids[index] for index in expected_order
    ]
    ordered = items.copy()

    pytest_collection_modifyitems(config, items)

    assert [id(item) for item in items] == [id(item) for item in ordered]


def test_preserves_collection_without_priority_files(tmp_path):
    original = [
        SimpleNamespace(path=tmp_path.parent / "tests/ha/test_reserve_closed_loop.py"),
        SimpleNamespace(path=tmp_path / "tests/ha/test_zzz.py"),
        SimpleNamespace(path=tmp_path / "tests/ha/test_aaa.py"),
    ]
    items = original.copy()

    pytest_collection_modifyitems(SimpleNamespace(rootpath=tmp_path), items)

    assert items == original
