"""Event cost contract. Use deterministic data, do not gate on host speed."""

import time
import tracemalloc
from collections import Counter
from unittest.mock import Mock

import pytest
from test_presence import DOOR, setup_presence

from custom_components.battery_manager import history_profile


@pytest.mark.parametrize("count", [1, 25, 100])
async def test_presence_burst_copies_no_learning_history(hass, monkeypatch, count):
    c = await setup_presence(hass, "observe")
    p = c.presence
    sensors = [f"binary_sensor.support_{index}" for index in range(count)]
    p.config["presence_support"] = sensors
    p.states.update(dict.fromkeys(sensors, "off"))
    calls = Mock()
    monkeypatch.setattr(c, "async_update_listeners", calls)
    writes = Counter()

    def observed(key, listener):
        def publish():
            writes[key] += 1
            listener()

        return publish

    # Instrument the actual bound HA callbacks, preserving their effects.
    monkeypatch.setattr(
        p,
        "_diagnostics",
        {
            key: {observed(key, callback) for callback in listeners}
            for key, listeners in p._diagnostics.items()
        },
    )
    full_copies = 0
    original = history_profile.deepcopy

    def counted(obj):
        nonlocal full_copies
        if obj is c.learner.data:
            full_copies += 1
        return original(obj)

    monkeypatch.setattr(history_profile, "deepcopy", counted)
    tracemalloc.start()
    start = time.perf_counter()
    try:
        for index in range(100):
            key = sensors[index % count]
            p.states[key] = "on" if p.states[key] == "off" else "off"
            p.update(1000 + index)
        for t, value in [(1100, "on"), (1100.1, "off")]:
            p.states[DOOR] = value
            p.update(t)
        elapsed = time.perf_counter() - start
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    burst_copies = full_copies
    assert c.learner._store.write_pending()
    await c.learner._store._async_handle_write_data()
    print(
        f"publications={dict(writes)} batch_copies={full_copies - burst_copies} "
        f"sensors={count} elapsed={elapsed:.6f} peak={peak} copies={burst_copies} broadcasts={calls.call_count}"
    )
    assert p.data["model"]["state"] == "departing"
    assert p.data["model"]["since"] == 1100.1
    assert burst_copies == 0
    assert full_copies == 1
    assert writes["state"] >= 100
    assert writes["reason"] == writes["since"] == 1
    assert writes["duration"] <= 1
    assert not c.learner._store.write_pending()
    assert not calls.called
