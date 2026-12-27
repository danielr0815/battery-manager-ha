"""Observed door cycles and weighted presence evidence (BM-PRESENCE-01).

All timestamps are UTC epoch seconds. The caller owns the vacation switch,
including manual overrides. This module only reports the automatic decision.
"""

from typing import Any, TypeIs

HANDOVER_REQUEST = "presence_handover_request"
_PAIR_S = 5
_NORMAL_S = 180
_LOW_S = 600


def _evidence(
    data: dict[str, Any],
    config: dict[str, Any],
    states: dict[str, str],
    now: float,
) -> bool:
    """Track uninterrupted on-times. A corroborating sensor must overlap."""
    high = set(config.get("presence_high", ()))
    normal = set(config.get("presence_normal", ()))
    low = set(config.get("presence_low", ()))
    support = set(config.get("presence_support", ()))
    relevant = high | normal | low
    on = {key for key in relevant | support if states.get(key) == "on"}
    starts = data.get("on_since", {})
    data["on_since"] = starts = {key: starts.get(key, now) for key in on & relevant}
    regular = on & (high | normal)
    if len(regular) == 1:
        regular = {
            key for key in regular if key in high or now - starts[key] > _NORMAL_S
        }
    active = regular | {
        key for key in low & on if regular or now - starts[key] >= _LOW_S
    }
    data.update(active=sorted(active), ignored=sorted(on - active))
    return bool(high or normal) and all(
        states.get(key) in ("on", "off") for key in relevant
    )


def _home(data: dict[str, Any], returned: float | None = None) -> None:
    data.update(
        state="home",
        reason="returned" if returned is not None else "no_departure",
        recent_at=None,
        desired=False,
        since=None,
        episode=None,
        return_at=returned,
        visit_at=None,
        visit_door=False,
        entry_at=None,
        exit_at=None,
        quiet_at=None,
        inherited=False,
    )


def inherit_vacation(data: dict[str, Any], now: float, recent: float | None) -> None:
    """Continue an active manual vacation from the observed takeover edge."""
    starts = data.get("on_since", {})
    already_active = data.get("active", [])
    data.clear()
    _home(data)
    data.update(
        state="vacation",
        reason="long_absence",
        desired=True,
        since=now,
        episode=now,
        door="off",
        on_since=starts,
        recent_at=recent,
        inherited=True,
    )
    if already_active:
        # Activity that predates the entry window can prove a sustained stay,
        # but cannot pair with the first door opening as a fresh entrance.
        data["handover_prior_activity"] = already_active


def _absent(data: dict[str, Any], now: float, vacation_s: float) -> None:
    vacation = data["desired"] or now - data["since"] >= vacation_s
    data.update(
        state="vacation" if vacation else "away",
        reason="long_absence" if vacation else "empty",
        desired=vacation,
        visit_at=None,
        visit_door=False,
        exit_at=None,
        quiet_at=None,
    )


def _empty_after_exit(data: dict[str, Any], now: float, empty_s: float) -> bool:
    """An exit may precede the last detector's off event by its hold time."""
    if data["active"] or data["door"] == "on":
        data["quiet_at"] = None
        return False
    if data["quiet_at"] is None:
        data["quiet_at"] = now
    return now - data["quiet_at"] >= empty_s


def evaluate(
    data: dict[str, Any],
    config: dict[str, Any],
    states: dict[str, str],
    now: float,
    *,
    restart: bool = False,
) -> None:
    """Advance the persisted model on a state change or a deadline tick."""
    empty_s = float(config.get("presence_empty_minutes", 15)) * 60
    vacation_s = float(config.get("presence_vacation_hours", 12)) * 3600
    visit_s = float(config.get("presence_visit_minutes", 30)) * 60
    door = states.get(config.get("presence_door", ""))
    if "state" not in data:
        _home(data)
    recovering = data["state"] == "unclear"
    data["state"] = data.pop("resume", data["state"])
    if restart:
        data.pop("on_since", None)
    known = _evidence(data, config, states, now) and door in ("on", "off")
    if restart or not known:
        # A gap can hide either edge. Never pair an old opening with a new
        # closing, or use unobserved time to prove a pending departure.
        data.update(door=None, opened_at=None, entry_at=None, recent_at=None)
        data.pop("handover_prior_activity", None)
        if data["state"] == "departing":
            _home(data)
        if data["state"] == "visit":
            # Nobody witnessed the end of the visit during the gap. Keep
            # the confirmed absence, but require fresh return evidence.
            data.update(
                state="vacation" if data["desired"] else "away",
                visit_at=None,
                visit_door=False,
                exit_at=None,
                quiet_at=None,
            )
        if not known:
            data.update(resume=data["state"], state="unclear", reason="missing")
            return
    if (recovering or restart) and data["state"] == "away":
        # A long outage must not count towards the vacation threshold.
        data["since"] = now
    # A new detector edge can arrive before the first timer tick at the
    # deadline. Credit only the previously observed, uninterrupted silence.
    quiet = data.get("quiet_at")
    if (
        data["state"] == "visit"
        and data.get("exit_at") is not None
        and quiet is not None
        and now - quiet >= empty_s
    ):
        _absent(data, now, vacation_s)
    previous = data.get("door")
    data["door"] = door
    opened = previous == "off" and door == "on"
    if opened:
        data["opened_at"] = now
    closed = door == "off" and data.get("opened_at") is not None
    opening = data.pop("opened_at") if closed else None
    active = bool(data["active"])
    prior = data.pop("handover_prior_activity", ())
    if (
        prior
        and now - data["episode"] <= _PAIR_S
        and not data.get("visit_door")
        and (still_active := set(prior).intersection(data["active"]))
    ):
        data["handover_prior_activity"] = sorted(still_active)
        active = any(key not in still_active for key in data["active"])
    if data["state"] in ("home", "departing"):
        if opened and data["state"] == "departing":
            # Subsequent departure evidence must belong to this new cycle.
            _home(data)
        if closed:
            data.update(
                state="departing",
                reason="door_closed",
                since=now,
                episode=now,
                return_at=None,
                quiet_at=None,
            )
        if data["state"] == "home":
            data["reason"] = (
                "returned"
                if data.get("return_at") is not None
                else "home"
                if active
                else "no_departure"
            )
        elif active and data["quiet_at"] is not None:
            # Fresh activity after the home fell silent invalidates this exit.
            _home(data)
        elif _empty_after_exit(data, now, empty_s):
            _absent(data, now, vacation_s)
        elif active and now - data["since"] >= empty_s:
            _home(data)
        return

    # When a detector leads the door, this opening is still the entrance.
    # Measure visit duration from that door, independent of delivery order.
    leading = (
        data.get("visit_at") if data["state"] == "visit" else data.get("recent_at")
    )
    if (
        opened
        and not data.get("visit_door")
        and leading is not None
        and 0 <= now - leading <= _PAIR_S
    ):
        data.update(
            state="visit", visit_door=True, visit_at=now, entry_at=None, recent_at=None
        )
    if leading is not None and now - leading > _PAIR_S:
        data["recent_at"] = None
    if data["state"] != "visit":
        if opened:
            data["entry_at"] = now
        entry = data.get("entry_at")
        if entry is not None and now - entry > _PAIR_S:
            data["entry_at"] = entry = None
        if not active:
            # An open door alone cannot establish a return or new vacation.
            if door == "off":
                _absent(data, now, vacation_s)
            else:
                data["reason"] = "long_absence" if data["desired"] else "empty"
            return
        data.update(
            state="visit",
            visit_at=entry if entry is not None else now,
            visit_door=entry is not None,
            entry_at=None,
        )

    start = data["visit_at"]
    if not data["visit_door"] and not active:
        # Without a witnessed entrance, a detector pulse cannot prove a
        # stay. Only uninterrupted evidence can establish a long return.
        data["recent_at"] = start if 0 <= now - start <= _PAIR_S else None
        _absent(data, now, vacation_s)
        return
    # The initial entrance may itself close while presence is already on.
    # Only a *second* opening followed by closing can end the visit.
    if closed and data["visit_door"] and opening > start and now - start <= visit_s:
        data.update(exit_at=now, quiet_at=None)
    if data.get("exit_at") is not None:
        if opened or (active and data["quiet_at"] is not None):
            data.update(exit_at=None, quiet_at=None)
        elif _empty_after_exit(data, now, empty_s):
            _absent(data, now, vacation_s)
            return
        elif not active or now - data["exit_at"] < empty_s:
            # A timely exit is judged by the door time. The subsequent
            # empty-house confirmation can extend beyond the visit limit.
            data["reason"] = "visit_exit"
            return
        else:
            data.update(exit_at=None, quiet_at=None)
    if now - start > visit_s:
        _home(data, start)
    else:
        data["reason"] = "visit"


def next_decision(
    model: dict[str, Any], config: dict[str, Any]
) -> tuple[str | None, float | None]:
    """Absolute deadlines remain stable between event ticks."""
    state = model.get("state")
    quiet = model.get("quiet_at")
    if state in ("departing", "visit") and quiet is not None:
        return "empty", quiet + 60 * config.get("presence_empty_minutes", 15)
    if state == "away" and model.get("door") == "off":
        return "vacation", model["since"] + 3600 * config.get(
            "presence_vacation_hours", 12
        )
    if state == "visit":
        if model.get("exit_at") is not None:
            return "tail", model["exit_at"] + 60 * config.get(
                "presence_empty_minutes", 15
            )
        return "return", model["visit_at"] + 60 * config.get(
            "presence_visit_minutes", 30
        )
    return None, None


def sensor_evidence(
    model: dict[str, Any], level: str, key: str, state: str, now: float
) -> tuple[str, int | None]:
    """Explain a contribution using the same thresholds as the decision."""
    if state not in ("on", "off"):
        return "missing", None
    if level == "door":
        return "door", None
    if level == "support":
        return "support", None
    if state == "off":
        return "quiet", None
    elapsed = now - model.get("on_since", {}).get(key, now)
    if key in model.get("active", ()):
        if (level == "normal" and elapsed <= _NORMAL_S) or (
            level == "low" and elapsed < _LOW_S
        ):
            return "corroborated", None
        return "active", None
    limit = _NORMAL_S if level == "normal" else _LOW_S
    return "waiting", max(0, int(limit - elapsed + 0.999))


def valid_presence(data: Any) -> bool:
    """Isolate damaged optional detector state from the manual switch and bins."""

    def stamp(value: Any) -> bool:
        return type(value) in (float, int) and 0 <= value < 253402300800

    if not isinstance(data, dict) or type(data.get("owned", False)) is not bool:
        return False
    handover = data.get("handover")
    if "handover" in data and (
        not valid_handover_request(handover)
        or type(handover.get("waiting")) is not bool
    ):
        return False
    rows = data.get("intervals", [])
    if not isinstance(rows, list) or any(
        not isinstance(row, dict)
        or row.get("kind") not in ("short", "vacation")
        or not stamp(row.get("start"))
        or "end" not in row
        or (row["end"] is None and index != len(rows) - 1)
        or (
            row["end"] is not None
            and (not stamp(row["end"]) or row["end"] < row["start"])
        )
        for index, row in enumerate(rows)
    ):
        return False
    if any(not stamp(data.get(key, 0)) for key in ("observed_until", "checkpoint")):
        return False
    model = data.get("model", {})
    if not isinstance(model, dict):
        return False
    if not model:
        return not data.get("owned")
    state = model.get("resume", model.get("state"))
    if (
        state not in ("home", "departing", "away", "vacation", "visit")
        or type(model.get("desired")) is not bool
        or (state in ("home", "departing", "away") and model["desired"])
        or (state == "vacation" and not model["desired"])
        or (data.get("owned") and not model["desired"])
    ):
        return False
    if state != "home" and not (
        stamp(model.get("since")) and stamp(model.get("episode"))
    ):
        return False
    starts = model.get("on_since", {})
    if not isinstance(starts, dict) or not all(stamp(t) for t in starts.values()):
        return False
    if state == "visit" and not stamp(model.get("visit_at")):
        return False
    return all(
        value is None or stamp(value)
        for value in (
            model.get("since"),
            model.get("return_at"),
            model.get("recent_at"),
            model.get("episode"),
            model.get("visit_at"),
            model.get("entry_at"),
            model.get("exit_at"),
            model.get("quiet_at"),
            model.get("opened_at"),
        )
    )


def valid_handover_request(value: Any) -> TypeIs[dict[str, Any]]:
    return (
        isinstance(value, dict)
        and isinstance(value.get("id"), str)
        and bool(value["id"])
        and isinstance(value.get("door"), str)
        and bool(value["door"])
    )
