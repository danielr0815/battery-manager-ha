"""Central actor owner for linear storage cascades.

The planner is deliberately stateless.  This module owns the physical HA
actors, serialises every make/break operation per cascade and persists only
stable evidence.  In-flight power windows are intentionally volatile: after a
restart a still-consistent chain has to prove its source again.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from functools import wraps
from typing import TYPE_CHECKING, Any, cast

from homeassistant.core import Context, Event, EventStateChangedData, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from . import grid_storage
from .const import (
    ACTOR_CONFIRM_TIMEOUT_S,
    ACTOR_MODE_EXCLUSIVE,
    ACTOR_MODE_SHARED,
    CASCADE_ACTOR_JOURNAL_LIMIT,
    CASCADE_OFF_CONFIRM_GRACE_S,
    CASCADE_SAFE_OFF_RECOVERY_S,
    CONF_CASCADE_ACTOR_TIMEOUT_S,
    CONF_CASCADE_MEMBER_IDS,
    CONF_CASCADE_TERMINAL_LOAD_ID,
    CONF_LOAD_CHARGE_ENABLE,
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_DISCHARGE_FLOOR_SOC,
    CONF_LOAD_GATE_ACTOR_MODE,
    CONF_LOAD_HANDOVER_MIN_POWER_W,
    CONF_LOAD_HANDOVER_TIMEOUT_S,
    CONF_LOAD_INPUT_ACTOR_MODE,
    CONF_LOAD_INPUT_POWER_ENTITY,
    CONF_LOAD_MAX_CHARGE_POWER_W,
    CONF_LOAD_MAX_OUTPUT_POWER_W,
    CONF_LOAD_MAX_PASSTHROUGH_POWER_W,
    CONF_LOAD_MIN_OFF_MIN,
    CONF_LOAD_OUTPUT_ACTOR_MODE,
    CONF_LOAD_OUTPUT_OVERHEAD_W,
    CONF_LOAD_OUTPUT_POWER_ENTITY,
    CONF_LOAD_OUTPUT_SWITCH,
    CONF_LOAD_POWER_ENTITY,
    CONF_LOAD_RECOVERY_SOC,
    CONF_LOAD_SOC_ENTITY,
    CONF_LOAD_WAKE_TIMEOUT_S,
    DEFAULT_HANDOVER_TIMEOUT_S,
    DOMAIN,
    SUBENTRY_TYPE_CASCADE,
)
from .core import (
    CascadeRuntimeState,
    HourSlot,
    PlanResult,
    SurplusLoadState,
    SystemConfig,
)
from .core.model import PlanInputs, SocCoordinateSnapshot
from .core.policy import CASCADE_SOURCE_PROOF_SECONDS
from .core.series import fixed_local_time
from .elapsed_time import elapsed, instant
from .load_safety import (
    await_independent_stops,
    effective_start_power_w,
    load_sources_available,
)

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator

_LOGGER = logging.getLogger(__name__)
_PROOF_SECONDS = CASCADE_SOURCE_PROOF_SECONDS
_RETRY_DELAY = timedelta(minutes=15)
_RESTART_ACTOR_WAIT = timedelta(seconds=60)
_ACTOR_CONFIRM_POLL_S = 0.1
_TERMINAL_TEST_POLL_S = 1.0
_TERMINAL_TEST_OUTPUT_RETRY_S = 1.0
_TERMINAL_TEST_NO_POWER_HOLD_S = 60.0
_TRANSIENT_PHASES = frozenset({"waking", "waking_members", "proving"})
_STABLE_PHASES = frozenset(
    {"idle", "root", "running", "recovering", "complete", "fault", "hands_off"}
)


class _AutomationDisabled(Exception):
    """Stop extending a live path while the operator waits for its lock."""


class _MinimumOffPending(Exception):
    """A planned start must wait; this is not an actor failure."""


class _CoordinatePermissionPending(Exception):
    """A withdrawn optional budget is informational, never an actor fault."""


class _PvPlanPermissionPending(_CoordinatePermissionPending):
    """A Root start lost its forecast basis before confirmation."""


class _LoadUnavailable(_CoordinatePermissionPending):
    """A configured member or terminal availability source withdrew permission."""


class _ForeignActorOn(Exception):
    """An observed ON edge belongs to an external actor."""

    def __init__(self, entity_id: str) -> None:
        super().__init__(entity_id)
        self.entity_id = entity_id


@dataclass
class _ActorStart:
    generation: int
    sent_at: datetime
    context: Context
    was_off: bool
    charge_gate: bool
    prior_claim: bool | None
    accepted: bool = False
    expires: datetime | None = None
    edge: State | None = None
    stopping: bool = False

    def _on_context(self, state: State) -> Context | None:
        changed = getattr(state, "last_changed", None)
        edge = (
            self.edge
            if self.edge is not None and self.edge.last_changed == changed
            else state
        )
        return getattr(edge, "context", None)

    def foreign_on(self, state: State) -> bool:
        context = self._on_context(state)
        return context is not None and bool(
            context.user_id
            or context.parent_id is not None
            and context.parent_id != self.context.id
        )

    def owns_on(self, state: State, *, confirmed: bool = False) -> bool:
        """Match the current ON edge to the command, even in a later cycle."""
        if self.foreign_on(state):
            return False
        if confirmed and self.accepted:
            return True
        changed = getattr(state, "last_changed", None)
        if (
            changed is None
            or self.expires is None
            or not self.sent_at <= changed <= self.expires
        ):
            return False
        context = self._on_context(state)
        linked = context is not None and (
            context.id == self.context.id or context.parent_id == self.context.id
        )
        # A plain report can be delayed by the gateway. Only a charge gate
        # with a known OFF baseline and accepted request permits this fallback.
        return linked or (self.charge_gate and self.was_off and self.accepted)


@dataclass(frozen=True)
class CascadeExecutionSnapshot:
    """Stable public diagnostic view, with no references to mutable actor state."""

    phase: str
    enabled: bool
    fault: str | None
    restart_reconcile_pending: bool
    check_at: datetime | None


# A whole invocation owns one permission generation. Context propagates into
# asyncio.shield's restore task, so a late reply or retry cannot silently begin
# a new ownership episode after an operator OFF -> ON.
_CONTROL_GENERATIONS: ContextVar[dict[str, int] | None] = ContextVar(
    "cascade_control_generations", default=None
)


_TERMINAL_TEST_SNAPSHOT: ContextVar[dict[str, Any] | None] = ContextVar(
    "cascade_terminal_test_snapshot", default=None
)


_COORDINATE_SNAPSHOT: ContextVar[tuple[SocCoordinateSnapshot | None] | None] = (
    ContextVar("cascade_soc_coordinate", default=None)
)
_PV_PLAN: ContextVar[tuple[SystemConfig, PlanInputs] | None] = ContextVar(
    "cascade_pv_plan", default=None
)
_ROOT_ACTOR_TARGETS: ContextVar[dict[str, bool] | None] = ContextVar(
    "cascade_root_actor_targets", default=None
)
_GRID_PERMISSION: ContextVar[Callable[[str], bool] | None] = ContextVar(
    "cascade_grid_permission", default=None
)


@dataclass(frozen=True)
class _GridRoot:
    """A live root request has no forecast energy or auxiliary discharge."""

    members: frozenset[str]
    probe: bool = False


def _control_sequence[ControlMethod: Callable[..., Any]](
    method: ControlMethod,
) -> ControlMethod:
    @wraps(method)
    async def guarded(
        self: CascadeManager, cascade_id: str, *args: Any, **kwargs: Any
    ) -> Any:
        generations = _CONTROL_GENERATIONS.get() or {}
        generation = generations.get(
            cascade_id, self._state(cascade_id).get("control_generation", 0)
        )
        token = _CONTROL_GENERATIONS.set({**generations, cascade_id: generation})
        try:
            self._check_control_generation(cascade_id)
            return await method(self, cascade_id, *args, **kwargs)
        finally:
            _CONTROL_GENERATIONS.reset(token)

    return cast(ControlMethod, guarded)


def _control_sequences[ControlMethod: Callable[..., Any]](
    method: ControlMethod,
) -> ControlMethod:
    """Bind all chain epochs before an entry point can wait for another task."""

    @wraps(method)
    async def guarded(self: CascadeManager, *args: Any, **kwargs: Any) -> Any:
        ids = set(self.coordinator._cascade_state)
        ids.update(
            cid
            for cid, sub in self.coordinator.entry.subentries.items()
            if sub.subentry_type == SUBENTRY_TYPE_CASCADE
        )
        inherited = _CONTROL_GENERATIONS.get() or {}
        generations = {
            cid: inherited.get(cid, self._state(cid).get("control_generation", 0))
            for cid in ids
        }
        token = _CONTROL_GENERATIONS.set({**inherited, **generations})
        coordinate_token = None
        pv_plan_token = None
        if method.__name__ == "async_apply":
            result = args[1] if len(args) > 1 else kwargs.get("result")
            coordinate_token = _COORDINATE_SNAPSHOT.set(
                (getattr(result, "soc_coordinate", None),)
            )
            pv_plan_token = _PV_PLAN.set(kwargs.get("pv_plan"))
        try:
            for cid in generations:
                self._check_control_generation(cid)
            return await method(self, *args, **kwargs)
        finally:
            _CONTROL_GENERATIONS.reset(token)
            if coordinate_token is not None:
                _COORDINATE_SNAPSHOT.reset(coordinate_token)
            if pv_plan_token is not None:
                _PV_PLAN.reset(pv_plan_token)

    return cast(ControlMethod, guarded)


class CascadeManager:
    """Execute cascade plans without allowing independent actor ownership."""

    def __init__(self, coordinator: BatteryManagerCoordinator) -> None:
        self.coordinator = coordinator
        self._actor_tasks: set[asyncio.Task[Any]] = set()
        self._actor_starts: dict[tuple[str, str], _ActorStart] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._unconfirmed_disables: set[str] = set()
        self._safety_stops: set[str] = set()
        self._disable_tasks: dict[str, asyncio.Task[bool]] = {}
        self._proof: dict[str, dict[str, Any]] = {}
        self._proof_refresh_cancel: dict[str, Callable[[], None]] = {}
        self._aux_tick: dict[str, tuple[datetime, float]] = {}
        self._telemetry_unknown_since: dict[str, datetime] = {}
        self._restart_actor_unknown_since: dict[str, datetime] = {}
        self._wake_deadline_cancel: dict[str, Callable[[], None]] = {}
        self._terminal_test_tasks: dict[str, asyncio.Task[Any]] = {}
        self._terminal_cleanup_writes: set[asyncio.Task[Any]] = set()
        self._unstarted_terminal_tests: dict[str, dict[str, Any]] = {}
        self._terminal_test_cleanup_writes: set[str] = set()

    def _check_control_generation(self, cascade_id: str) -> None:
        snapshot = _TERMINAL_TEST_SNAPSHOT.get()
        if snapshot is not None:
            if snapshot.get("revoked"):
                raise asyncio.CancelledError
            if changed := snapshot.get("foreign_actor"):
                raise _ForeignActorOn(changed)
        expected = (_CONTROL_GENERATIONS.get() or {}).get(cascade_id)
        if (
            expected is not None
            and self._state(cascade_id).get("control_generation", 0) != expected
        ):
            raise asyncio.CancelledError

    def member_control_released(
        self, cascade_id: str, *, for_planning: bool = False
    ) -> bool:
        """Current and retained topology bindings both preserve manual authority."""
        cascade = self.coordinator.entry.subentries.get(cascade_id)
        data = cascade.data if cascade is not None else {}
        ids = set(data.get(CONF_CASCADE_MEMBER_IDS, ()))
        ids.add(data.get(CONF_CASCADE_TERMINAL_LOAD_ID))
        topology = (
            self.coordinator._cascade_state.get(cascade_id, {}).get("actor_topology")
            or {}
        )
        ids.update(load_id for load_id, _ in topology.get("members", ()))
        ids.add(topology.get("terminal_id"))
        # A re-enabled member can be planned before it can be actuated.
        pending = (
            ()
            if for_planning
            else getattr(self.coordinator, "_load_device_reenable_pending", ())
        )
        return any(
            load_id
            and (load_id in pending or not self.coordinator.load_bm_enabled(load_id))
            for load_id in ids
        )

    def release_member_control(self, load_id: str) -> None:
        """Revoke source/proof/claims immediately, preserving other actors for stop."""
        protected = self.coordinator.released_load_actors()
        for cascade_id, state in self.coordinator._cascade_state.items():
            if not self.member_control_released(cascade_id):
                continue
            state["control_generation"] = state.get("control_generation", 0) + 1
            snapshot = state.pop("terminal_test_restore", None)
            if isinstance(snapshot, dict):
                snapshot["revoked"] = True
            task = self._terminal_test_tasks.get(cascade_id)
            if task is not None and not task.done():
                task.cancel()
            if snapshot is not None or task is not None:
                state["terminal_test"] = {"state": "aborted", "error": None}
            state["source"] = None
            state["phase"] = "idle"
            state["claims"] = {
                actor: desired
                for actor, desired in state.get("claims", {}).items()
                if actor not in protected
            }
            state.pop("restart_reconcile_pending", None)
            state.pop("restart_safe_off_pending", None)
            if cancel := self._proof_refresh_cancel.pop(cascade_id, None):
                cancel()
            self._proof.pop(cascade_id, None)
            self._aux_tick.pop(cascade_id, None)
            self._clear_member_wake(cascade_id)

    def _stopping(self) -> bool:
        return bool(
            getattr(self.coordinator, "_actuation_shutdown", False)
            or getattr(self.coordinator.hass, "is_stopping", False)
        )

    async def async_shutdown(self) -> None:
        """Stop confirmations before HA tears down device integrations.

        Bad, 2026-09-05: a shutdown-time unavailable Root was incorrectly
        persisted as a 30-second confirmation fault across the next startup.
        Cancellation preserves the last claims for normal restart reconciliation.
        """
        self.cleanup()
        # A queued disable may not yet have acquired its actor lock. Preserve
        # its withdrawal in the final runtime flush even on immediate unload.
        for cid in self._unconfirmed_disables:
            self._state(cid)["enabled"] = False
        tasks = tuple(self._actor_tasks.union(self._disable_tasks.values()))
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await self.async_cancel_terminal_tests()

    def execution_snapshot(self, cascade_id: str) -> CascadeExecutionSnapshot:
        state = self._state(cascade_id)
        phase = state.get("phase", "idle")
        deadline = None
        if phase in ("waking", "waking_members"):
            deadline = state.get("wake_actor_deadline") or state.get("wake_deadline")
        elif phase == "recovering":
            deadline = state.get("retry_at")
        check_at = dt_util.parse_datetime(deadline) if deadline else None
        proof = self._proof.get(cascade_id)
        if phase == "proving" and proof:
            source = self.coordinator.entry.subentries.get(state.get("source") or "")
            if source is not None:
                check_at = instant(proof["started"]) + timedelta(
                    seconds=float(
                        source.data.get(
                            CONF_LOAD_HANDOVER_TIMEOUT_S, DEFAULT_HANDOVER_TIMEOUT_S
                        )
                    )
                )
        return CascadeExecutionSnapshot(
            phase,
            bool(state.get("enabled")),
            state.get("fault"),
            bool(state.get("restart_reconcile_pending")),
            check_at,
        )

    def load_is_active(self, load_id: str) -> bool:
        """Use the owned physical path, never compatibility recommendations."""
        for cid, subentry in self.coordinator.entry.subentries.items():
            if subentry.subentry_type != SUBENTRY_TYPE_CASCADE:
                continue
            state = self._state(cid)
            if not state["enabled"] or state.get("hands_off") or state.get("fault"):
                continue
            topology = self._topology(cid)
            if topology is None:
                continue
            members = topology["members"]
            if load_id == topology["terminal_id"]:
                actors = [members[-1][1].get(CONF_LOAD_OUTPUT_SWITCH)]
                if terminal := topology["terminal"].get(CONF_LOAD_CONTROL_SWITCH):
                    actors.append(terminal)
            else:
                index = next(
                    (i for i, (lid, _) in enumerate(members) if lid == load_id), None
                )
                if index is None:
                    continue
                data = members[index][1]
                # Total input includes downstream passthrough. Only isolated
                # charging is a sample of this storage's own charging power.
                if self.coordinator._entity_is_on(data.get(CONF_LOAD_OUTPUT_SWITCH)):
                    continue
                actors = [
                    data.get(CONF_LOAD_CHARGE_ENABLE),
                    members[index - 1][1].get(CONF_LOAD_OUTPUT_SWITCH)
                    if index
                    else data.get(CONF_LOAD_CONTROL_SWITCH),
                ]
            if all(
                actor
                and state["claims"].get(actor) is True
                and self.coordinator._entity_is_on(actor)
                for actor in actors
            ):
                return True
        return False

    @staticmethod
    def _actor_minimum_off_minutes(topology: dict[str, Any]) -> dict[str, float]:
        delays: dict[str, float] = {}
        members = topology["members"]
        for index, (_, data) in enumerate(members):
            delay = float(data.get(CONF_LOAD_MIN_OFF_MIN, 0))
            upstream = (
                members[index - 1][1].get(CONF_LOAD_OUTPUT_SWITCH)
                if index
                else data.get(CONF_LOAD_CONTROL_SWITCH)
            )
            for actor in (upstream, data.get(CONF_LOAD_CHARGE_ENABLE)):
                if actor:
                    delays[actor] = max(delays.get(actor, 0), delay)
        terminal = topology["terminal"]
        for actor in (
            members[-1][1].get(CONF_LOAD_OUTPUT_SWITCH),
            terminal.get(CONF_LOAD_CONTROL_SWITCH),
        ):
            if actor:
                delays[actor] = max(
                    delays.get(actor, 0), float(terminal.get(CONF_LOAD_MIN_OFF_MIN, 0))
                )
        return delays

    def _actor_release_times(self, cascade_id: str) -> dict[str, datetime]:
        """Shared physical dwell deadlines for planning and execution."""
        topology = self._topology(cascade_id)
        if topology is None:
            return {}
        off_since = self._state(cascade_id).get("actor_off_since", {})
        release = {}
        for actor, delay in self._actor_minimum_off_minutes(topology).items():
            timestamp = off_since.get(actor)
            since = dt_util.parse_datetime(timestamp) if timestamp else None
            if since is not None and not self.coordinator._entity_is_on(actor):
                release[actor] = dt_util.as_utc(since) + timedelta(minutes=delay)
        return release

    def grid_probe_off_dwell(self, cascade_id: str, member: str) -> timedelta:
        """Predict the OFF dwell caused by switching the probe's supply prefix."""
        topology = self._topology(cascade_id)
        if topology is None:
            return timedelta()
        targets = self._root_actor_targets(
            topology, _GridRoot(frozenset({member}), probe=True)
        )
        gates = {data.get(CONF_LOAD_CHARGE_ENABLE) for _, data in topology["members"]}
        delays = self._actor_minimum_off_minutes(topology)
        return timedelta(
            minutes=max(
                (
                    delays.get(actor, 0)
                    for actor, on in targets.items()
                    if on and actor not in gates
                ),
                default=0,
            )
        )

    def _minimum_off_blockers(
        self, cascade_id: str, targets: dict[str, bool]
    ) -> set[str]:
        now = dt_util.utcnow()
        return {
            actor
            for actor, at in self._actor_release_times(cascade_id).items()
            if targets.get(actor) and now < at
        }

    def load_not_before(self, load_id: str, now: datetime) -> datetime | None:
        """Earliest root service on the actual supply path of this load."""
        for cid, entry in self.coordinator.entry.subentries.items():
            if entry.subentry_type != SUBENTRY_TYPE_CASCADE:
                continue
            topology = self._topology(cid)
            if topology is None:
                continue
            members = topology["members"]
            ids = [lid for lid, _ in members]
            if load_id not in [*ids, topology["terminal_id"]]:
                continue
            depth = ids.index(load_id) if load_id in ids else len(ids)
            actors = [members[0][1].get(CONF_LOAD_CONTROL_SWITCH)]
            actors.extend(
                data.get(CONF_LOAD_OUTPUT_SWITCH) for _, data in members[:depth]
            )
            actors.append(
                members[depth][1].get(CONF_LOAD_CHARGE_ENABLE)
                if depth < len(ids)
                else topology["terminal"].get(CONF_LOAD_CONTROL_SWITCH)
            )
            future = [
                at
                for actor, at in self._actor_release_times(cid).items()
                if actor in actors and at > dt_util.as_utc(now)
            ]
            return max(future) if future else None
        return None

    def _record_observed_off(
        self, cascade_id: str, entity_id: str, current: Any
    ) -> None:
        """An adopted OFF starts dwell too; repeated polls never move it."""
        observed = getattr(current, "last_changed", None)
        stamp = (
            dt_util.as_utc(observed)
            if isinstance(observed, datetime)
            else dt_util.utcnow()
        )
        self._state(cascade_id).setdefault("actor_off_since", {})[entity_id] = (
            stamp.isoformat()
        )

    def _check_minimum_off(self, cascade_id: str, targets: dict[str, bool]) -> None:
        if self._minimum_off_blockers(cascade_id, targets):
            raise _MinimumOffPending

    def _permitted_root_targets(
        self, cascade_id: str, topology: dict[str, Any], plan: Any
    ) -> dict[str, bool]:
        """Keep the electrically connected subset of the fresh Root plan.

        Bad 2026-09-06: one waiting charge gate must not stop an already
        authorised terminal or another member. OFF obligations still apply;
        a blocked supply removes all dependent loads, never creates Aux.
        """
        targets = self._root_actor_targets(topology, plan)
        for actor in self._minimum_off_blockers(cascade_id, targets):
            targets[actor] = False
        members = topology["members"]
        root = members[0][1].get(CONF_LOAD_CONTROL_SWITCH)
        supplied = bool(targets.get(root))
        for _load_id, data in members:
            gate = data.get(CONF_LOAD_CHARGE_ENABLE)
            output = data.get(CONF_LOAD_OUTPUT_SWITCH)
            targets[gate] = supplied and targets[gate]
            targets[output] = supplied and targets[output]
            supplied = targets[output]
        terminal = topology["terminal"].get(CONF_LOAD_CONTROL_SWITCH)
        if terminal:
            targets[terminal] = supplied and targets[terminal]
        # Prune supplies that only served a now-blocked consumer. Keeping
        # their outputs ON would spend standby energy without permitted work.
        demand = targets[terminal] if terminal else supplied
        for _, data in reversed(members):
            output = data[CONF_LOAD_OUTPUT_SWITCH]
            targets[output] = targets[output] and demand
            demand = targets[output] or targets[data[CONF_LOAD_CHARGE_ENABLE]]
        targets[root] = demand
        return targets

    @staticmethod
    def _root_target_counts(
        topology: dict[str, Any], targets: dict[str, bool]
    ) -> tuple[int, int]:
        members = topology["members"]
        output_count = sum(
            bool(targets[data[CONF_LOAD_OUTPUT_SWITCH]]) for _, data in members
        )
        deepest_charge = max(
            (
                i + 1
                for i, (_, data) in enumerate(members)
                if targets[data[CONF_LOAD_CHARGE_ENABLE]]
            ),
            default=0,
        )
        return output_count, max(output_count, deepest_charge)

    async def _turn_off_unneeded(
        self, cascade_id: str, topology: dict[str, Any], targets: dict[str, bool]
    ) -> bool:
        """Cut only withdrawn actors, downstream before their supply."""
        for actor in self._off_order(topology):
            if not targets[actor] and not await self._actor(cascade_id, actor, False):
                return False
        return True

    def cleanup(self) -> None:
        """Cancel callbacks that must not survive config-entry unload."""
        callbacks = (
            *self._wake_deadline_cancel.values(),
            *self._proof_refresh_cancel.values(),
        )
        self._proof_refresh_cancel.clear()
        self._wake_deadline_cancel.clear()
        for cancel in callbacks:
            cancel()
        for task in tuple(self._terminal_test_tasks.values()):
            task.cancel()

    def _state(self, cascade_id: str) -> dict[str, Any]:
        state = self.coordinator._cascade_state.setdefault(cascade_id, {})
        state.setdefault("enabled", False)
        state.setdefault("phase", "idle")
        state.setdefault("source", None)
        state.setdefault("episode_day", None)
        state.setdefault("recovery_pending", [])
        state.setdefault("recovery_deadline", None)
        state.setdefault("claims", {})
        state.setdefault("fault", None)
        state.setdefault("fault_detail", None)
        state.setdefault("fault_safe_off_complete", False)
        state.setdefault("hands_off", False)
        state.setdefault("activation_blocked_reason", None)
        state.setdefault("activation_blocked_actors", [])
        state.setdefault("retry_used", False)
        state.setdefault("retry_at", None)
        state.setdefault("retry_day", None)
        state.setdefault("aux_today_wh", 0.0)
        return state

    def _idle_phase(self, state: dict[str, Any]) -> str:
        """Return the stable de-energised phase without losing recovery debt."""
        return "recovering" if state.get("recovery_pending") else "idle"

    def _clear_transient_state(self, cascade_id: str, *, fresh_retry: bool) -> None:
        """Discard evidence that is valid only inside one live actor sequence."""
        state = self._state(cascade_id)
        self._clear_member_wake(cascade_id)
        if cancel := self._proof_refresh_cancel.pop(cascade_id, None):
            cancel()
        self._proof.pop(cascade_id, None)
        self._aux_tick.pop(cascade_id, None)
        self._telemetry_unknown_since.pop(cascade_id, None)
        self._restart_actor_unknown_since.pop(cascade_id, None)
        state.pop("last_actor_error", None)
        state.pop("restart_reconcile_pending", None)
        state.pop("restart_safe_off_pending", None)
        state.pop("restart_source_hint", None)
        state["claims"] = {}
        state["source"] = None
        state["phase"] = self._idle_phase(state)
        if fresh_retry:
            state["retry_used"] = False
            state["retry_at"] = None

    def normalize_restored_state(self) -> None:
        """Make persisted executor state safe before the first live refresh.

        Wake deadlines and proof windows are not durable evidence.  Every
        enabled chain therefore reclassifies its live actor topology against
        the fresh plan before execution resumes.  Coherent physical states are
        adopted without switching; only an incoherent state falls back to an
        ordered Safe-OFF.  A disabled chain is merely released because its
        actors belong to the operator.
        """
        for cascade_id in tuple(self.coordinator._cascade_state):
            state = self._state(cascade_id)
            phase = state.get("phase")
            transient = phase in _TRANSIENT_PHASES or phase not in _STABLE_PHASES
            # Wake metadata is invalid across HA downtime even when a corrupt
            # or old store paired it with an otherwise stable phase.
            self._clear_member_wake(cascade_id)
            for key in ("actor_recovery", "off_recovery"):
                if state.get(key, {}).get("status") == "running":
                    state[key]["status"] = "interrupted"
            state.pop("last_actor_error", None)
            if cancel := self._proof_refresh_cancel.pop(cascade_id, None):
                cancel()
            self._proof.pop(cascade_id, None)
            self._aux_tick.pop(cascade_id, None)
            self._telemetry_unknown_since.pop(cascade_id, None)
            if state.get("enabled") and not state.get("fault"):
                if transient and state.get("source"):
                    # Keep only the intended Aux source so the first fresh plan
                    # still treats an interrupted proof as a continuing run.
                    state["restart_source_hint"] = state["source"]
                # Old claims are kept only until the first live classification;
                # they are never compared as ownership evidence beforehand.
                state["restart_reconcile_pending"] = True
                state.pop("restart_safe_off_pending", None)
            else:
                state.pop("restart_reconcile_pending", None)
                state.pop("restart_safe_off_pending", None)
                state.pop("restart_source_hint", None)
                if transient:
                    state["claims"] = {}
            if transient:
                state["source"] = None
                state["phase"] = self._idle_phase(state)

    def persistent_state_snapshot(self) -> dict[str, dict[str, Any]]:
        """Return durable cascade evidence without in-flight wake timestamps."""
        snapshot = deepcopy(self.coordinator._cascade_state)
        wake_keys = {
            "wake_mode",
            "wake_root_targets",
            "wake_member_index",
            "wake_telemetry_reported_at",
            "wake_soc_reported_at",
            "wake_grid_commands",
            "wake_deadline",
            "wake_evidence_entity",
            "wake_evidence_at",
            "wake_actor_entity",
            "wake_actor_started_at",
            "wake_actor_deadline",
            "wake_actor_attempts",
            "wake_actor_last_error",
            "last_actor_error",
        }
        for state in snapshot.values():
            for key in wake_keys:
                state.pop(key, None)
            phase = state.get("phase")
            if phase in _TRANSIENT_PHASES or phase not in _STABLE_PHASES:
                source = state.get("source")
                state["phase"] = (
                    "recovering" if state.get("recovery_pending") else "idle"
                )
                state["source"] = None
                if state.get("enabled") and not state.get("fault"):
                    if source:
                        state["restart_source_hint"] = source
                    state["restart_reconcile_pending"] = True
                    state.pop("restart_safe_off_pending", None)
                else:
                    state["claims"] = {}
                    state.pop("restart_reconcile_pending", None)
                    state.pop("restart_safe_off_pending", None)
                    state.pop("restart_source_hint", None)
            elif not state.get("enabled") or state.get("fault"):
                state.pop("restart_source_hint", None)
        return snapshot

    @staticmethod
    def _recovery_deadline(state: dict[str, Any], plan: Any) -> datetime | None:
        """Keep a promised deadline visible after the rolling plan withdraws."""
        deadline = getattr(plan, "recovery_deadline", None)
        if isinstance(deadline, datetime):
            return deadline
        persisted = state.get("recovery_deadline")
        if not isinstance(persisted, str):
            return None
        try:
            return datetime.fromisoformat(persisted)
        except ValueError:
            return None

    def runtime_state(self, cascade_id: str) -> CascadeRuntimeState:
        state = self._state(cascade_id)
        episode_day = state.get("episode_day")
        try:
            parsed_day = date.fromisoformat(episode_day) if episode_day else None
        except ValueError:
            parsed_day = None
        phase = state.get("phase", "idle")
        active_source = state.get("source")
        # Actor publications during the diagnostic trigger normal coordinator
        # refreshes. The pure planner must continue seeing the pre-test runtime
        # contract, not mistake the temporary diagnostic phase for idle and
        # create a different episode that executes as soon as the lock opens.
        test_restore = state.get("terminal_test_restore")
        if isinstance(test_restore, dict):
            phase = test_restore.get("phase", "idle")
            active_source = test_restore.get("source")
        restart_source = (
            state.get("restart_source_hint")
            if state.get("restart_reconcile_pending")
            else None
        )
        if restart_source:
            phase = "proving"
        if (
            phase in ("waking", "waking_members")
            and state.get("wake_mode") == "aux"
            and state.get("source")
        ):
            # The Root-fed wake is already an accepted Aux transition.  If it
            # is reported as idle, latest-first planning moves the episode
            # back into the future on the very next rolling refresh.  The
            # executor then tears Root down while the following refresh starts
            # the same wake again (live 2026-09-01: ~10 s relay loop).
            phase = "proving"
        # ``waking_members`` and ``proving`` both belong to an accepted Aux
        # episode. Reporting either as idle makes the rolling planner demand a
        # fresh full dwell and may withdraw a valid marginal episode before it
        # reaches ``running``.
        if phase not in ("idle", "proving", "running", "recovering", "complete"):
            phase = "idle"
        source = restart_source or active_source
        aux_path_releases = None
        topology = self._topology(cascade_id)
        if (
            phase in ("proving", "running")
            and topology is not None
            and source is not None
            and source in {load_id for load_id, _ in topology["members"]}
        ):
            # Project the same ON vector that execution protects. Root and
            # charge gates stay OFF for Aux; their restart dwell cannot stop
            # an already accepted discharge. Skipped upstream outputs are
            # likewise irrelevant after a downstream source handover.
            targets = self._aux_targets(topology, source)
            aux_path_releases = tuple(
                fixed_local_time(dt_util.as_local(at))
                for actor, at in self._actor_release_times(cascade_id).items()
                if targets.get(actor)
            )
        return CascadeRuntimeState(
            cascade_id=cascade_id,
            episode_day=parsed_day,
            phase=phase,
            active_source_id=restart_source or active_source,
            recovery_pending_ids=tuple(state.get("recovery_pending", [])),
            aux_path_releases=aux_path_releases,
        )

    def enabled(self, cascade_id: str) -> bool:
        return bool(self._state(cascade_id)["enabled"])

    def managed_load_ids(self) -> set[str]:
        """Return every load reserved by a configured cascade.

        This intentionally reads the stored references instead of the pure-core
        configuration: an invalid topology must remain fail-closed and may not
        fall back to independent load actuation merely because the core omitted
        it from ``SystemConfig.cascades``.
        """
        managed: set[str] = set()
        for subentry in self.coordinator.entry.subentries.values():
            if subentry.subentry_type != SUBENTRY_TYPE_CASCADE:
                continue
            managed.update(subentry.data.get(CONF_CASCADE_MEMBER_IDS, []))
            terminal_id = subentry.data.get(CONF_CASCADE_TERMINAL_LOAD_ID)
            if terminal_id:
                managed.add(terminal_id)
        return managed

    @staticmethod
    def _off_order(topology: dict[str, Any]) -> list[str]:
        members = topology["members"]
        actors = [topology["terminal"].get(CONF_LOAD_CONTROL_SWITCH)]
        # Withdraw charging permission before removing its upstream supply.
        # Otherwise a slow output OFF leaves the downstream battery charging
        # throughout confirmation/recovery (Bad incident, 2026-09-07).
        actors.extend(data.get(CONF_LOAD_CHARGE_ENABLE) for _, data in members)
        actors.extend(
            data.get(CONF_LOAD_OUTPUT_SWITCH) for _, data in reversed(members)
        )
        actors.extend(data.get(CONF_LOAD_CONTROL_SWITCH) for _, data in members)
        return list(dict.fromkeys(entity for entity in actors if entity))

    @_control_sequences
    async def async_reconcile_topologies(self) -> None:
        """Release old wiring before the planner can forget removed actors.

        Persist the last complete actor vector before execution. Config entries
        are mutated before the reload listener runs; consulting only the new
        entry would lose the very switches that still need to be stopped.
        """
        ids = set(self.coordinator._cascade_state)
        ids.update(
            cid
            for cid, sub in self.coordinator.entry.subentries.items()
            if sub.subentry_type == SUBENTRY_TYPE_CASCADE
        )
        changed = False
        for cid in sorted(ids):
            self._check_control_generation(cid)
            if self.member_control_released(cid):
                await self.async_safe_off(cid, "member control released")
                continue
            state = self._state(cid)
            current = self._topology(cid)
            previous = state.get("actor_topology")
            owns = state.get("enabled") or (
                state.get("fault") and not state.get("fault_safe_off_complete")
            )
            if current is None and previous is None and owns:
                lock = self._locks.setdefault(cid, asyncio.Lock())
                async with lock:
                    if await self.async_safe_off(cid, "configuration changed"):
                        state["enabled"] = False
                changed = True
                continue
            if (
                previous
                and owns
                and (
                    current is None
                    or self._off_order(previous) != self._off_order(current)
                )
            ):
                lock = self._locks.setdefault(cid, asyncio.Lock())
                async with lock:
                    ok = True
                    for entity in self._off_order(previous):
                        ok &= await self._actor(cid, entity, False)
                    if not ok:
                        await self._fault(cid, "safe_off_failed:configuration changed")
                        continue
                    self._clear_transient_state(cid, fresh_retry=True)
                    if current is None:
                        await self._fault(cid, "invalid_topology")
                        state["fault_safe_off_complete"] = True
                        state["enabled"] = False
            if current != previous:
                if current is None:
                    state.pop("actor_topology", None)
                else:
                    state["actor_topology"] = deepcopy(current)
                changed = True
        if changed:
            await self.coordinator.async_flush_persistent_state()

    def actor_owner(self, entity_id: str) -> str | None:
        """Return the cascade that exclusively owns a physical actor entity.

        Load IDs are the planner-facing ownership key, but every mutation
        ultimately targets an entity.  Resolving ownership again at that final
        boundary closes a second class of race: even if a stale/detached
        generic action loses its load-ID classification, it still cannot touch
        Root, a member gate/output, or the terminal actor.
        """
        for cascade_id, state in self.coordinator._cascade_state.items():
            previous = state.get("actor_topology")
            if (
                previous
                and (
                    state.get("enabled")
                    or (state.get("fault") and not state.get("fault_safe_off_complete"))
                )
                and entity_id in self._off_order(previous)
            ):
                return cascade_id
        for cascade_id, subentry in self.coordinator.entry.subentries.items():
            if subentry.subentry_type != SUBENTRY_TYPE_CASCADE:
                continue
            topology = self._topology(cascade_id)
            if topology is None:
                # Invalid cascades remain fail-closed for their stored member
                # references.  Reserve every actor we can still resolve.
                actor_data = []
                for load_id in subentry.data.get(CONF_CASCADE_MEMBER_IDS, []):
                    load = self.coordinator.entry.subentries.get(load_id)
                    if load is not None:
                        actor_data.append(load.data)
                terminal_id = subentry.data.get(CONF_CASCADE_TERMINAL_LOAD_ID)
                terminal = self.coordinator.entry.subentries.get(terminal_id or "")
                if terminal is not None:
                    actor_data.append(terminal.data)
            else:
                actor_data = [data for _load_id, data in topology["members"]]
                actor_data.append(topology["terminal"])
            for data in actor_data:
                if entity_id in (
                    data.get(CONF_LOAD_CONTROL_SWITCH),
                    data.get(CONF_LOAD_CHARGE_ENABLE),
                    data.get(CONF_LOAD_OUTPUT_SWITCH),
                ):
                    return cascade_id
        return None

    def planning_blocked_load_ids(self) -> set[str]:
        """Loads whose cascade cannot currently execute its published plan."""
        blocked: set[str] = set()
        for cascade_id, subentry in self.coordinator.entry.subentries.items():
            if subentry.subentry_type != SUBENTRY_TYPE_CASCADE:
                continue
            state = self._state(cascade_id)
            if (
                state.get("enabled")
                and not state.get("fault")
                and not state.get("hands_off")
                and not self.member_control_released(cascade_id, for_planning=True)
            ):
                continue
            blocked.update(subentry.data.get(CONF_CASCADE_MEMBER_IDS, []))
            terminal_id = subentry.data.get(CONF_CASCADE_TERMINAL_LOAD_ID)
            if terminal_id:
                blocked.add(terminal_id)
        return blocked

    @_control_sequence
    async def async_set_enabled(self, cascade_id: str, enabled: bool) -> bool:
        if enabled:
            if cascade_id in self._unconfirmed_disables:
                raise HomeAssistantError(
                    "Retry disabling automation before enabling it"
                )
            return await self._change_automation(cascade_id, True)
        if self._stopping():
            raise asyncio.CancelledError
        task = self._disable_tasks.get(cascade_id)
        if task is None or task.done():
            # The operator's service can be cancelled while a previous command
            # is confirming. The chain owns the ordered stop and its receipt.
            self._unconfirmed_disables.add(cascade_id)
            self._revoke_terminal_test(cascade_id)
            task = asyncio.create_task(self._change_automation(cascade_id, False))
            self._disable_tasks[cascade_id] = task

            def finished(done: asyncio.Task[bool]) -> None:
                if self._disable_tasks.get(cascade_id) is done:
                    self._disable_tasks.pop(cascade_id)
                if not done.cancelled() and (error := done.exception()) is not None:
                    _LOGGER.error(
                        "Cascade %s disable failed", cascade_id, exc_info=error
                    )

            task.add_done_callback(finished)
        # wait leaves the child running on cancellation. Its done callback
        # consumes failures even if no service caller remains to read them.
        await asyncio.wait({task})
        return task.result()

    async def _change_automation(self, cascade_id: str, enabled: bool) -> bool:
        lock = self._locks.setdefault(cascade_id, asyncio.Lock())
        async with lock:
            self._check_control_generation(cascade_id)
            return await self._set_enabled_locked(cascade_id, enabled)

    async def _set_enabled_locked(self, cascade_id: str, enabled: bool) -> bool:
        """Change automation ownership while holding the cascade actor lock."""
        state = self._state(cascade_id)
        if not enabled:
            state["enabled"] = False
            safe = True
            if state.get("terminal_test_safety_pending"):
                safe = await self.async_safety_off(cascade_id, "automation disabled")
            else:
                await self.async_safe_off(cascade_id, "automation disabled")
            state["activation_blocked_reason"] = None
            state["activation_blocked_actors"] = []
            self.coordinator._save_persistent_state()
            # This booking checks the entire written chain snapshot, including
            # enabled, actor topology and pending safety obligations.
            if not await self.coordinator.async_book_terminal_test(
                cascade_id, state.get("terminal_test_restore")
            ):
                raise HomeAssistantError(
                    "Could not save cascade handover. Retry disabling automation."
                )
            self._unconfirmed_disables.discard(cascade_id)
            return safe
        if cascade_id in self._unconfirmed_disables:
            raise HomeAssistantError("Retry disabling automation before enabling it")
        # F-CASCADE-STORAGE activation idempotence (live 2026-09-02): a
        # repeated ON request can race with a brief Shared Root-OFF.  Treating
        # it as a fresh takeover cleared ``waking_members`` and restarted Root
        # every ~10 s, so its wake deadline moved forever.  Only a deliberate
        # OFF -> ON edge starts a new ownership episode; ON -> ON preserves all
        # in-flight wake/proof evidence.  A real Shared deviation is handled by
        # `_foreign_override` on the next normal cascade pass.
        if (
            state.get("enabled")
            and not state.get("fault")
            and not state.get("hands_off")
        ):
            return True
        if state.get("fault"):
            state["activation_blocked_reason"] = "fault"
            state["activation_blocked_actors"] = []
            self.coordinator._save_persistent_state()
            _LOGGER.info("Cascade %s activation rejected: fault is latched", cascade_id)
            return False
        topology = self._topology(cascade_id)
        if topology is None:
            state["activation_blocked_reason"] = "invalid_topology"
            state["activation_blocked_actors"] = []
            self.coordinator._save_persistent_state()
            _LOGGER.info("Cascade %s activation rejected: invalid topology", cascade_id)
            return False
        if not self._fresh_member_socs(topology):
            state["activation_blocked_reason"] = "member_soc_unavailable"
            state["activation_blocked_actors"] = []
            self.coordinator._save_persistent_state()
            _LOGGER.info(
                "Cascade %s activation rejected: member SOC unavailable", cascade_id
            )
            return False
        # A fully off chain is always safe to adopt.  A non-idle physical
        # state is only adopted by the normal plan pass after enabling.
        blocked_actors = self._actors_not_confirmed_off(topology)
        if blocked_actors:
            state["activation_blocked_reason"] = "actors_not_off"
            state["activation_blocked_actors"] = blocked_actors
            self.coordinator._save_persistent_state()
            _LOGGER.info(
                "Cascade %s activation rejected: actors not confirmed OFF: %s",
                cascade_id,
                ", ".join(blocked_actors),
            )
            return False
        # A deliberate successful OFF -> ON is a fresh takeover.  Old wake
        # deadlines and claims describe an earlier ownership episode and must
        # never steer the new one (live incident 2026-09-01).
        self._clear_transient_state(cascade_id, fresh_retry=True)
        state["hands_off"] = False
        state.pop("terminal_handover_save_pending", None)
        state["activation_blocked_reason"] = None
        state["activation_blocked_actors"] = []
        state["enabled"] = True
        self.coordinator._save_persistent_state()
        _LOGGER.info(
            "Cascade %s automation enabled from confirmed Safe-OFF", cascade_id
        )
        return True

    @_control_sequence
    async def async_reset_fault(self, cascade_id: str) -> bool:
        lock = self._locks.setdefault(cascade_id, asyncio.Lock())
        async with lock:
            self._check_control_generation(cascade_id)
            return await self._reset_fault_locked(cascade_id)

    async def _reset_fault_locked(self, cascade_id: str) -> bool:
        """Reset a fault while holding the same lock as actor transitions."""
        state = self._state(cascade_id)
        state["enabled"] = False
        if not await self.async_safe_off(cascade_id, "fault reset"):
            return False
        state["fault"] = None
        state["fault_detail"] = None
        state["fault_safe_off_complete"] = False
        state.pop("last_actor_error", None)
        state["hands_off"] = False
        state.pop("terminal_handover_save_pending", None)
        state["activation_blocked_reason"] = None
        state["activation_blocked_actors"] = []
        state["retry_used"] = False
        state["retry_at"] = None
        ir.async_delete_issue(
            self.coordinator.hass,
            DOMAIN,
            f"cascade_fault_{self.coordinator.entry.entry_id}_{cascade_id}",
        )
        self.coordinator._save_persistent_state()
        return True

    def _topology(self, cascade_id: str) -> dict[str, Any] | None:
        cascade = self.coordinator.entry.subentries.get(cascade_id)
        if cascade is None or cascade.subentry_type != SUBENTRY_TYPE_CASCADE:
            return None
        members = []
        for load_id in cascade.data.get(CONF_CASCADE_MEMBER_IDS, []):
            load = self.coordinator.entry.subentries.get(load_id)
            if load is None:
                return None
            # HA stores subentry data as mappingproxy, which deepcopy cannot
            # copy. Plain dicts detach the persistent actor vector; lists keep
            # equality stable after the storage JSON round-trip (0.36.2 incident).
            members.append([load_id, dict(load.data)])
        terminal_id = cascade.data.get(CONF_CASCADE_TERMINAL_LOAD_ID)
        terminal = self.coordinator.entry.subentries.get(terminal_id or "")
        if not members or terminal is None:
            return None
        return {
            "id": cascade_id,
            "members": members,
            "terminal_id": terminal_id,
            "terminal": dict(terminal.data),
        }

    def terminal_test_available(self, cascade_id: str) -> bool:
        """Return whether a terminal test can start or be aborted."""
        task = self._terminal_test_tasks.get(cascade_id)
        if task is not None and not task.done():
            return not self.member_control_released(cascade_id)
        return self._terminal_test_can_start(cascade_id)

    def _terminal_test_can_start(self, cascade_id: str) -> bool:
        state = self._state(cascade_id)
        return (
            cascade_id not in self._unconfirmed_disables
            and not self._grid_owned(cascade_id)
            and not self.member_control_released(cascade_id)
            and self._topology(cascade_id) is not None
            and not state.get("fault")
            and not state.get("hands_off")
            and state.get("phase") not in _TRANSIENT_PHASES
            and not state.get("terminal_test_restore")
            and not state.get("terminal_test_safety_pending")
            and not state.get("terminal_test_cleanup_pending")
            and cascade_id not in self._terminal_test_cleanup_writes
            and state.get("phase") != "testing_terminal"
        )

    def _require_terminal_test_start(self, cascade_id: str) -> None:
        if not self._terminal_test_can_start(cascade_id):
            raise HomeAssistantError(
                "Terminal test needs a valid, non-faulted cascade outside a transition",
                translation_domain=DOMAIN,
                translation_key="terminal_test_unavailable",
            )

    @staticmethod
    def _terminal_test_actors(topology: dict[str, Any]) -> list[str]:
        """Return every physical actor once, in topology order."""
        actors: list[str] = []
        for _load_id, data in topology["members"]:
            for key in (
                CONF_LOAD_CONTROL_SWITCH,
                CONF_LOAD_CHARGE_ENABLE,
                CONF_LOAD_OUTPUT_SWITCH,
            ):
                if entity_id := data.get(key):
                    actors.append(entity_id)
        if terminal := topology["terminal"].get(CONF_LOAD_CONTROL_SWITCH):
            actors.append(terminal)
        return list(dict.fromkeys(actors))

    def _terminal_test_snapshot(self, topology: dict[str, Any]) -> dict[str, Any]:
        """Capture the exact confirmed actor and runtime state before a test."""
        actors: dict[str, bool] = {}
        for entity_id in self._terminal_test_actors(topology):
            current = self.coordinator.hass.states.get(entity_id)
            if current is None or current.state not in ("on", "off"):
                raise HomeAssistantError(
                    f"Cascade actor {entity_id} has no confirmed ON/OFF state",
                    translation_domain=DOMAIN,
                    translation_key="cascade_actor_unknown",
                    translation_placeholders={"value0": f"{entity_id}"},
                )
            actors[entity_id] = current.state == "on"
        state = self._state(topology["id"])
        return {
            "actors": actors,
            "phase": state.get("phase", "idle"),
            "source": state.get("source"),
        }

    @staticmethod
    def _reported_at(entity_state: Any) -> datetime | None:
        """Return HA's publication timestamp, including equal-value reports."""
        if entity_state is None:
            return None
        return max(
            getattr(entity_state, "last_reported", entity_state.last_updated),
            entity_state.last_updated,
        )

    async def _wait_for_fresh_member(
        self,
        data: dict[str, Any],
        baseline: datetime | None,
    ) -> None:
        """Wait until a newly supplied member publishes numeric telemetry."""
        timeout_s = float(data.get(CONF_LOAD_WAKE_TIMEOUT_S, 60))
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_s
        while True:
            reported_at, _entity_id = self._member_telemetry_reported_at(data)
            if reported_at is not None and (baseline is None or reported_at > baseline):
                return
            if loop.time() >= deadline:
                raise HomeAssistantError(
                    "Cascade member did not publish fresh telemetry within "
                    f"{timeout_s:g} seconds",
                    translation_domain=DOMAIN,
                    translation_key="cascade_telemetry_timeout",
                    translation_placeholders={"value0": f"{timeout_s:g}"},
                )
            await asyncio.sleep(_TERMINAL_TEST_POLL_S)

    async def _wait_for_terminal_proof(
        self,
        terminal: dict[str, Any],
        baseline: datetime | None,
    ) -> None:
        """Prove fresh terminal draw, or hold one minute without a sensor."""
        power_entity = terminal.get(CONF_LOAD_POWER_ENTITY)
        if not power_entity:
            await asyncio.sleep(_TERMINAL_TEST_NO_POWER_HOLD_S)
            return
        timeout_s = float(terminal.get(CONF_LOAD_WAKE_TIMEOUT_S, 60))
        threshold = self.coordinator._load_standby_bar(terminal)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_s
        while True:
            entity_state = self.coordinator.hass.states.get(power_entity)
            value = self.coordinator._read_power_w(power_entity)
            reported_at = self._reported_at(entity_state)
            if (
                value is not None
                and value >= threshold
                and reported_at is not None
                and (baseline is None or reported_at > baseline)
            ):
                return
            if loop.time() >= deadline:
                raise HomeAssistantError(
                    "Terminal load did not publish fresh running power within "
                    f"{timeout_s:g} seconds",
                    translation_domain=DOMAIN,
                    translation_key="terminal_power_timeout",
                    translation_placeholders={"value0": f"{timeout_s:g}"},
                )
            await asyncio.sleep(_TERMINAL_TEST_POLL_S)

    async def _activate_terminal_test_output(
        self,
        cascade_id: str,
        data: dict[str, Any],
        member_index: int,
        deadline: float,
        deadline_at: datetime,
    ) -> None:
        """Retry one supplied member's output until its wake window expires."""
        entity_id = data.get(CONF_LOAD_OUTPUT_SWITCH)
        if not entity_id:
            return
        state = self._state(cascade_id)
        state.pop("last_actor_error", None)
        loop = asyncio.get_running_loop()
        first_attempt_had_window = loop.time() < deadline
        attempts = 0
        last_error: dict[str, Any] | None = None
        while True:
            attempts += 1
            state["terminal_test"] = {
                "state": "activating_output",
                "member_index": member_index,
                "output_entity": entity_id,
                "attempts": attempts,
                "deadline": deadline_at.isoformat(),
                "last_actor_error": deepcopy(last_error),
                "error": None,
            }
            self.coordinator.async_update_listeners()
            if await self._actor(cascade_id, entity_id, True):
                state.pop("last_actor_error", None)
                return
            last_error = deepcopy(state.get("last_actor_error")) or {
                "entity_id": entity_id,
                "target_state": "on",
                "kind": "unconfirmed",
            }
            state["terminal_test"]["last_actor_error"] = deepcopy(last_error)
            self.coordinator.async_update_listeners()
            now = loop.time()
            if now >= deadline:
                # A confirmation attempt may itself consume the remaining
                # wake window. Preserve the productive executor's guarantee
                # of one bounded retry when that first attempt began in time.
                if attempts == 1 and first_attempt_had_window:
                    continue
                break
            await asyncio.sleep(min(_TERMINAL_TEST_OUTPUT_RETRY_S, deadline - now))
        kind = last_error.get("kind", "unconfirmed")
        raise HomeAssistantError(
            f"Could not activate cascade output {member_index + 1} within "
            f"{float(data.get(CONF_LOAD_WAKE_TIMEOUT_S, 60)):g} seconds "
            f"after {attempts} attempt(s) ({kind})",
            translation_domain=DOMAIN,
            translation_key="cascade_output_failed",
            translation_placeholders={
                "value0": f"{member_index + 1}",
                "value1": f"{float(data.get(CONF_LOAD_WAKE_TIMEOUT_S, 60)):g}",
                "value2": f"{attempts}",
                "value3": f"{kind}",
            },
        )

    def _restore_session(self) -> str | None:
        """A reload retains HA's state machine. A restart loses edge history."""
        data = getattr(self.coordinator.hass, "data", None)
        if data is None:
            return None
        return data.setdefault(f"{DOMAIN}.restore_session", Context().id)

    def _actor_edge(self, actor: str) -> str | None:
        current = self.coordinator.hass.states.get(actor)
        edge = getattr(current, "last_changed", None)
        return dt_util.as_utc(edge).isoformat() if isinstance(edge, datetime) else None

    def _prepare_restore_vector(self, snapshot: dict[str, Any]) -> None:
        """Capture a consistent vector before yielding to a delayed store write."""
        actors = snapshot["actors"]
        snapshot["prepared_states"] = {
            actor: self.coordinator._entity_tristate(actor) for actor in actors
        }
        snapshot["prepared_edges"] = {
            actor: self._actor_edge(actor) for actor in actors
        }
        snapshot["prepared_session"] = self._restore_session()

    def _shared_override(
        self, topology: dict[str, Any], snapshot: dict[str, Any]
    ) -> str | None:
        """Shared ownership always takes precedence over exclusive fault handling."""
        prepared = snapshot.get("prepared_states")
        if not isinstance(prepared, dict):
            return None
        session = self._restore_session()
        for actor in snapshot["actors"]:
            if self._actor_mode(topology, actor) != ACTOR_MODE_SHARED:
                continue
            observed = self._actor_edge(actor)
            if (
                session is None
                or snapshot.get("prepared_session") != session
                or observed is None
                or snapshot.get("prepared_edges", {}).get(actor) != observed
                or prepared.get(actor) != self.coordinator._entity_tristate(actor)
            ):
                return actor
        return None

    def _check_prepared_actors(
        self, cascade_id: str, topology: dict[str, Any], snapshot: dict[str, Any]
    ) -> bool:
        """Do not infer continuity of a shared output from its final value."""
        state = self._state(cascade_id)
        if shared := self._shared_override(topology, snapshot):
            raise _ForeignActorOn(shared)
        for actor, target in snapshot["actors"].items():
            actual = self.coordinator._entity_tristate(actor)
            observed = self._actor_edge(actor)
            if actual is None:
                return False
            if snapshot["prepared_states"].get(actor) != actual:
                raise _ForeignActorOn(actor)
            if not actual and target and observed:
                # A crash can discard a queued write for an exclusive OFF edge.
                off_times = state.setdefault("actor_off_since", {})
                prior = dt_util.parse_datetime(off_times.get(actor, ""))
                edge = dt_util.parse_datetime(observed)
                if edge is not None and (prior is None or edge > dt_util.as_utc(prior)):
                    off_times[actor] = observed
        return True

    async def _abort_foreign_restore(
        self, cascade_id: str, topology: dict[str, Any], actor: str
    ) -> None:
        """Handle the override outside the revoked command's context."""
        state = self._state(cascade_id)
        snapshot = state.pop("terminal_test_restore", {})
        actor = self._shared_override(topology, snapshot) or actor
        mode = self._actor_mode(topology, actor)
        if mode == ACTOR_MODE_SHARED:
            # A concurrent override can also invalidate the store comparison.
            # That failed receipt must not grant a later stop of a shared actor.
            state.pop("terminal_test_safety_pending", None)
        state["terminal_test"] = {
            "state": "aborted",
            "error": "Actor state changed during terminal restore",
        }
        await self._handle_foreign_override(cascade_id, mode)

    @_control_sequence
    async def _restore_terminal_test_snapshot(
        self,
        cascade_id: str,
        topology: dict[str, Any],
        snapshot: dict[str, Any],
    ) -> bool | None:
        """Restore the pre-test vector or persist the remaining minimum pause."""
        state = self._state(cascade_id)
        if (
            snapshot.get("revoked")
            or snapshot.get("control_generation", 0)
            != state.get("control_generation", 0)
            or self.member_control_released(cascade_id)
        ):
            raise asyncio.CancelledError
        targets = snapshot["actors"]
        if set(targets) != set(self._terminal_test_actors(topology)):
            return False
        terminal_actor = topology["terminal"].get(CONF_LOAD_CONTROL_SWITCH)
        root = topology["members"][0][1].get(CONF_LOAD_CONTROL_SWITCH)
        prepared = snapshot.get("prepared_states")
        if isinstance(prepared, dict):
            if not self._check_prepared_actors(cascade_id, topology, snapshot):
                return False
        else:
            # Break the temporary consumer before reshaping its supply path.
            if not await self._actor(cascade_id, terminal_actor, False):
                return False
            for actor in self._off_order(topology):
                if actor in (root, terminal_actor) or targets.get(actor):
                    continue
                if not await self._actor(cascade_id, actor, False):
                    return False
        now = dt_util.utcnow()
        stored_deadline = snapshot.get("not_before")
        previous_deadline = (
            dt_util.parse_datetime(stored_deadline)
            if isinstance(stored_deadline, str)
            else None
        )
        deadlines = [
            deadline
            for actor, deadline in self._actor_release_times(cascade_id).items()
            if targets.get(actor) and now < deadline
        ]
        if previous_deadline is not None and now < previous_deadline:
            deadlines.append(previous_deadline)
        if deadlines:
            if (
                root
                and not targets.get(root)
                and not await self._actor(cascade_id, root, False)
            ):
                return False
            self._prepare_restore_vector(snapshot)
            deadline = max(deadlines)
            snapshot["not_before"] = deadline.isoformat()
            state["phase"] = "waiting_terminal_restore"
            state["terminal_test"] = {
                "state": "waiting_for_minimum_off",
                "deadline": snapshot["not_before"],
                "error": None,
            }
            self._schedule_proof_refresh(cascade_id, (deadline - now).total_seconds())
            return None
        if root and targets.get(root) and not await self._actor(cascade_id, root, True):
            return False
        ok = True
        for _load_id, data in topology["members"]:
            for key in (CONF_LOAD_CHARGE_ENABLE, CONF_LOAD_OUTPUT_SWITCH):
                entity_id = data.get(key)
                if (
                    entity_id
                    and targets.get(entity_id)
                    and not await self._actor(cascade_id, entity_id, True)
                ):
                    return False
        if terminal_actor and targets.get(terminal_actor):
            ok = await self._actor(cascade_id, terminal_actor, True)
        if ok and root and not targets.get(root):
            ok = await self._actor(cascade_id, root, False)
        if ok and isinstance(prepared, dict):
            ok = self._check_prepared_actors(cascade_id, topology, snapshot)
        if ok:
            state["phase"] = snapshot.get("phase", "idle")
            state["source"] = snapshot.get("source")
            # The restored actual vector is the new ownership evidence. Old
            # claims may intentionally have differed for a Shared actor.
            state["claims"] = dict(targets)
            state.pop("restart_reconcile_pending", None)
            state.pop("restart_safe_off_pending", None)
        return ok

    @_control_sequence
    async def async_test_terminal(self, cascade_id: str) -> None:
        """Test the terminal path and restore it; a second call aborts."""
        running = self._terminal_test_tasks.get(cascade_id)
        if running is not None and not running.done():
            if running is asyncio.current_task():
                return
            running.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await running
            return
        self._require_terminal_test_start(cascade_id)
        current = asyncio.current_task()
        if current is None:
            raise HomeAssistantError(
                "Terminal test needs an active Home Assistant task",
                translation_domain=DOMAIN,
                translation_key="terminal_test_task",
            )
        self._terminal_test_tasks[cascade_id] = current
        lock = self._locks.setdefault(cascade_id, asyncio.Lock())
        try:
            async with lock:
                self._check_control_generation(cascade_id)
                self._require_terminal_test_start(cascade_id)
                await self._run_terminal_test_locked(cascade_id)
        finally:
            if self._terminal_test_tasks.get(cascade_id) is current:
                self._terminal_test_tasks.pop(cascade_id, None)
            self.coordinator.async_update_listeners()

    @_control_sequence
    async def _run_terminal_test_locked(self, cascade_id: str) -> None:
        """Own the cascade until proof/hold and exact state restoration."""
        if self.member_control_released(cascade_id):
            raise HomeAssistantError(
                "Terminal test unavailable while member control is released",
                translation_domain=DOMAIN,
                translation_key="terminal_test_unavailable",
            )
        topology = self._topology(cascade_id)
        if topology is None:
            raise HomeAssistantError(
                "Cascade topology is invalid",
                translation_domain=DOMAIN,
                translation_key="invalid_cascade_topology",
            )
        state = self._state(cascade_id)
        snapshot = self._terminal_test_snapshot(topology)
        temporary_targets = {
            actor: True
            for actor in self._terminal_test_actors(topology)
            if all(
                actor != data.get(CONF_LOAD_CHARGE_ENABLE)
                for _, data in topology["members"]
            )
        }
        if self._minimum_off_blockers(
            cascade_id, {**snapshot["actors"], **temporary_targets}
        ):
            raise HomeAssistantError(
                "Terminal test path is still in its minimum off interval",
                translation_domain=DOMAIN,
                translation_key="terminal_test_unavailable",
            )
        generation = state.get("control_generation", 0)
        snapshot["control_generation"] = generation
        state["terminal_test_restore"] = snapshot
        self._unstarted_terminal_tests[cascade_id] = snapshot
        state["terminal_test"] = {"state": "starting", "error": None}
        state["phase"] = "testing_terminal"
        error: Exception | None = None
        cancelled = False
        prepared = False
        token = _TERMINAL_TEST_SNAPSHOT.set(snapshot)
        try:
            # Persist the recovery vector before the first temporary actor write.
            if not await self.coordinator.async_book_terminal_test(
                cascade_id, snapshot
            ):
                raise HomeAssistantError(
                    "Terminal test could not persist its actor snapshot"
                )
            self._check_control_generation(cascade_id)
            self._unstarted_terminal_tests.pop(cascade_id)
            self._begin_actor_sequence(cascade_id)
            prepared = True
            for _load_id, data in topology["members"]:
                if not await self._actor(
                    cascade_id, data.get(CONF_LOAD_CHARGE_ENABLE), False
                ):
                    raise HomeAssistantError(
                        "Could not disable a cascade charge gate",
                        translation_domain=DOMAIN,
                        translation_key="cascade_gate_off_failed",
                    )
            root_data = topology["members"][0][1]
            baseline = self._member_telemetry_reported_at(root_data)[0]
            if not await self._actor(
                cascade_id, root_data.get(CONF_LOAD_CONTROL_SWITCH), True
            ):
                raise HomeAssistantError(
                    "Could not activate the cascade root input",
                    translation_domain=DOMAIN,
                    translation_key="cascade_input_failed",
                )
            terminal_power = topology["terminal"].get(CONF_LOAD_POWER_ENTITY)
            terminal_baseline: datetime | None = None
            for index, (_load_id, data) in enumerate(topology["members"]):
                wake_timeout_s = max(0.0, float(data.get(CONF_LOAD_WAKE_TIMEOUT_S, 60)))
                wake_deadline = asyncio.get_running_loop().time() + wake_timeout_s
                wake_deadline_at = instant(dt_util.now()) + timedelta(
                    seconds=wake_timeout_s
                )
                state["terminal_test"] = {
                    "state": "waking_member",
                    "member_index": index,
                    "deadline": wake_deadline_at.isoformat(),
                    "error": None,
                }
                self.coordinator.async_update_listeners()
                await self._wait_for_fresh_member(data, baseline)
                self._check_control_generation(cascade_id)
                if index + 1 < len(topology["members"]):
                    baseline = self._member_telemetry_reported_at(
                        topology["members"][index + 1][1]
                    )[0]
                elif terminal_power:
                    terminal_baseline = self._reported_at(
                        self.coordinator.hass.states.get(terminal_power)
                    )
                await self._activate_terminal_test_output(
                    cascade_id,
                    data,
                    index,
                    wake_deadline,
                    wake_deadline_at,
                )
            terminal_actor = topology["terminal"].get(CONF_LOAD_CONTROL_SWITCH)
            if not await self._actor(cascade_id, terminal_actor, True):
                raise HomeAssistantError(
                    "Could not activate the terminal load",
                    translation_domain=DOMAIN,
                    translation_key="terminal_activation_failed",
                )
            state["terminal_test"] = {
                "state": ("proving_power" if terminal_power else "holding_one_minute"),
                "error": None,
            }
            self.coordinator.async_update_listeners()
            await self._wait_for_terminal_proof(topology["terminal"], terminal_baseline)
            self._check_control_generation(cascade_id)
        except asyncio.CancelledError:
            cancelled = True
        except Exception as err:
            error = err
        finally:
            foreign_actor = None
            try:
                if not prepared:
                    self._unstarted_terminal_tests.pop(cascade_id, None)
                    if state.get("terminal_test_restore") is snapshot:
                        state.pop("terminal_test_restore", None)
                        if state.get("control_generation", 0) == generation:
                            state["phase"] = snapshot["phase"]
                            state["source"] = snapshot["source"]
                            state["terminal_test"] = {
                                "state": "aborted" if cancelled else "failed",
                                "error": str(error) if error else None,
                            }
                elif not self._stopping() and not snapshot.get("revoked"):
                    restore = asyncio.create_task(
                        self._restore_terminal_test_snapshot(
                            cascade_id, topology, snapshot
                        ),
                        name=f"battery_manager_terminal_restore_{cascade_id}",
                    )
                    while not restore.done():
                        try:
                            await asyncio.shield(restore)
                        except asyncio.CancelledError:
                            cancelled = True
                            if snapshot.get("revoked") or self._stopping():
                                restore.cancel()
                    restored = restore.result()
                    if restored is not None:
                        state.pop("terminal_test_restore", None)
                    if restored is None and error is None:
                        error = HomeAssistantError(
                            "Previous actor state is waiting for its minimum off interval"
                        )
                    elif restored is False:
                        error = HomeAssistantError(
                            "Previous actor state could not be restored",
                            translation_domain=DOMAIN,
                            translation_key="terminal_test_failed",
                            translation_placeholders={
                                "error": "Previous actor state could not be restored"
                            },
                        )
                        state["terminal_test"] = {
                            "state": "failed",
                            "error": str(error),
                        }
                        await self._fault(cascade_id, "terminal_test_restore_failed")
                        await self.async_safe_off(
                            cascade_id, "terminal test restore failure"
                        )
                    elif restored:
                        progress = state.get("terminal_test", {})
                        state["terminal_test"] = {
                            **{
                                key: deepcopy(progress[key])
                                for key in (
                                    "member_index",
                                    "output_entity",
                                    "attempts",
                                    "deadline",
                                    "last_actor_error",
                                )
                                if error and key in progress
                            },
                            "state": "aborted"
                            if cancelled
                            else "failed"
                            if error
                            else "successful",
                            "error": str(error) if error else None,
                            "completed_at": dt_util.now().isoformat(),
                        }
            except asyncio.CancelledError:
                cancelled = True
            except _ForeignActorOn as override:
                foreign_actor = override.entity_id
                error = HomeAssistantError(
                    "Actor state changed during terminal restore"
                )
            finally:
                _TERMINAL_TEST_SNAPSHOT.reset(token)
                if foreign_actor is not None:
                    await self._abort_foreign_restore(
                        cascade_id, topology, foreign_actor
                    )
                if prepared and snapshot.get("revoked"):
                    state.pop("terminal_test_restore", None)
                    state["terminal_test"] = {"state": "aborted", "error": None}
                if (
                    prepared or state.get("terminal_test_restore") is None
                ) and not await self._checkpoint_terminal_test(
                    cascade_id, cleanup_only=not prepared
                ):
                    error = HomeAssistantError("Could not save terminal test result")
        if cancelled or snapshot.get("revoked"):
            raise asyncio.CancelledError
        if error is not None:
            if isinstance(error, HomeAssistantError):
                raise error
            raise HomeAssistantError(
                str(error),
                translation_domain=DOMAIN,
                translation_key="terminal_test_failed",
                translation_placeholders={"error": str(error)},
            ) from error

    async def _checkpoint_terminal_test(
        self, cascade_id: str, *, cleanup_only: bool = False
    ) -> bool:
        """A missing write receipt revokes permission for any further restore."""
        state = self._state(cascade_id)
        snapshot = state.get("terminal_test_restore")
        writer = asyncio.current_task() if cleanup_only else None
        if writer is not None:
            self._terminal_cleanup_writes.add(writer)
        try:
            if await self.coordinator.async_book_terminal_test(cascade_id, snapshot):
                return True
        except asyncio.CancelledError:
            if cleanup_only:
                state["terminal_test_cleanup_pending"] = True
                self.coordinator._save_persistent_state()
            raise
        except Exception:
            _LOGGER.exception("Terminal test storage failed for %s", cascade_id)
        finally:
            if writer is not None:
                self._terminal_cleanup_writes.discard(writer)
        if isinstance(snapshot, dict):
            snapshot["revoked"] = True
        if cleanup_only:
            state["terminal_test_cleanup_pending"] = True
        elif state.get("hands_off") and snapshot is None:
            # Failing to persist the handover grants no physical stop rights.
            state["terminal_handover_save_pending"] = True
        else:
            state["terminal_test_safety_pending"] = True
        state["terminal_test"] = {
            "state": "failed",
            "error": "Could not verify terminal test storage",
        }
        self.coordinator._save_persistent_state()
        _LOGGER.error("Terminal test recovery blocked for %s", cascade_id)
        return False

    async def _retry_terminal_test_cleanup(self, cascade_id: str) -> None:
        """Retry bookkeeping outside the actor lock without reopening diagnosis."""
        state = self._state(cascade_id)
        if (
            self._stopping()
            or cascade_id in self._terminal_test_cleanup_writes
            or state.get("terminal_test_restore")
            or state.get("terminal_test_safety_pending")
            or state.get("terminal_handover_save_pending")
            or not state.pop("terminal_test_cleanup_pending", False)
        ):
            return
        self._terminal_test_cleanup_writes.add(cascade_id)
        try:
            await self._checkpoint_terminal_test(cascade_id, cleanup_only=True)
        finally:
            self._terminal_test_cleanup_writes.discard(cascade_id)

    def _revoke_terminal_test(self, cascade_id: str) -> None:
        state = self._state(cascade_id)
        snapshot = state.get("terminal_test_restore")
        task = self._terminal_test_tasks.get(cascade_id)
        if not isinstance(snapshot, dict) and (task is None or task.done()):
            return
        if isinstance(snapshot, dict):
            snapshot["revoked"] = True
            # Only a test past its first checked booking can have changed actors.
            if self._unstarted_terminal_tests.get(cascade_id) is not snapshot:
                state["terminal_test_safety_pending"] = True
        if task is not None and not task.done():
            # Only a storage-only cleanup can be interrupted again safely.
            # Its checkpoint records the retry without claiming manual actors.
            if not task.cancelling() or task in self._terminal_cleanup_writes:
                task.cancel()
        else:
            state.pop("terminal_test_restore", None)
            state["terminal_test"] = {"state": "aborted", "error": None}
            self.coordinator._save_persistent_state()

    async def async_cancel_terminal_tests(self, *, safety: bool = False) -> None:
        """Cancel tests and wait until their restoration tasks have stopped."""
        if safety:
            for cascade_id in set(self.coordinator._cascade_state) | set(
                self._terminal_test_tasks
            ):
                self._revoke_terminal_test(cascade_id)
        tasks = [task for task in self._terminal_test_tasks.values() if not task.done()]
        if not safety:
            for task in tasks:
                task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await asyncio.shield(task)

    async def _recover_terminal_test_locked(
        self, cascade_id: str, topology: dict[str, Any] | None
    ) -> None:
        state = self._state(cascade_id)
        save_handover = state.pop("terminal_handover_save_pending", False)
        if state.get("terminal_test_safety_pending"):
            await self.async_safety_off(cascade_id, "terminal test protection")
            return
        snapshot = state.get("terminal_test_restore")
        if not isinstance(snapshot, dict):
            if save_handover and state.get("hands_off"):
                await self._checkpoint_terminal_test(cascade_id)
            return
        if (
            snapshot.get("revoked")
            or snapshot.get("control_generation", 0)
            != state.get("control_generation", 0)
            or self.member_control_released(cascade_id)
        ):
            state.pop("terminal_test_restore", None)
            state["terminal_test"] = {"state": "aborted", "error": None}
            await self._checkpoint_terminal_test(cascade_id)
            return
        restored: bool | None = False
        if topology is not None:
            if "prepared_states" not in snapshot:
                targets = snapshot["actors"]
                if (
                    not state.get("enabled")
                    and not state.get("fault")
                    and not snapshot.get("foreign_actor")
                    and "not_before" not in snapshot
                    and set(targets) == set(self._terminal_test_actors(topology))
                    and all(
                        self.coordinator._entity_tristate(actor) is target
                        for actor, target in targets.items()
                    )
                ):
                    # The exact manual vector is already present. Bridging it
                    # through OFF would disrupt a load and claim manual actors.
                    state.pop("terminal_test_restore", None)
                    state["terminal_test"] = {
                        "state": "recovered",
                        "error": None,
                        "completed_at": dt_util.now().isoformat(),
                    }
                    await self._checkpoint_terminal_test(cascade_id, cleanup_only=True)
                    return
                # A crash can land between the physical OFF and the first
                # receipt for it. In that window the start of the pause is
                # unknowable. Charge the full interval from our observation.
                for actor, target in targets.items():
                    if not target:
                        continue
                    actual = self.coordinator._entity_tristate(actor)
                    if actual is None:
                        # Await telemetry before granting any restore rights.
                        return
                    if not actual:
                        state.setdefault("actor_off_since", {})[actor] = (
                            dt_util.utcnow().isoformat()
                        )
            booked = await self._checkpoint_terminal_test(cascade_id)
            if changed := self._shared_override(topology, snapshot) or snapshot.get(
                "foreign_actor"
            ):
                await self._abort_foreign_restore(cascade_id, topology, changed)
                await self._checkpoint_terminal_test(cascade_id)
                return
            if not booked:
                await self.async_safe_off(cascade_id, "unverified terminal test")
                return
            token = _TERMINAL_TEST_SNAPSHOT.set(snapshot)
            foreign: _ForeignActorOn | None = None
            try:
                restored = await self._restore_terminal_test_snapshot(
                    cascade_id, topology, snapshot
                )
            except _ForeignActorOn as err:
                foreign = err
            finally:
                _TERMINAL_TEST_SNAPSHOT.reset(token)
            if foreign is not None:
                await self._abort_foreign_restore(
                    cascade_id, topology, foreign.entity_id
                )
                await self._checkpoint_terminal_test(cascade_id)
                return
        if restored is not None:
            state.pop("terminal_test_restore", None)
            state["terminal_test"] = {
                "state": "recovered" if restored else "failed",
                "error": None if restored else "Restart recovery failed",
                "completed_at": dt_util.now().isoformat(),
            }
            if not restored:
                await self._fault(cascade_id, "terminal_test_recovery_failed")
                await self.async_safe_off(cascade_id, "terminal test recovery")
        await self._checkpoint_terminal_test(cascade_id)

    @_control_sequences
    async def async_recover_terminal_tests(self) -> None:
        """Restore a pre-test vector persisted across an integration reload."""
        for cascade_id in tuple(self.coordinator._cascade_state):
            lock = self._locks.setdefault(cascade_id, asyncio.Lock())
            async with lock:
                self._check_control_generation(cascade_id)
                cleanup_pending = self._state(cascade_id).get(
                    "terminal_test_cleanup_pending"
                )
                await self._recover_terminal_test_locked(
                    cascade_id, self._topology(cascade_id)
                )
            if cleanup_pending:
                await self._retry_terminal_test_cleanup(cascade_id)

    def _fresh_member_socs(self, topology: dict[str, Any]) -> bool:
        for _load_id, data in topology["members"]:
            entity_id = data.get(CONF_LOAD_SOC_ENTITY)
            if not entity_id or self.coordinator._read_float(entity_id) is None:
                return False
        return True

    def _member_telemetry_reported_at(
        self, data: dict[str, Any]
    ) -> tuple[datetime | None, str | None]:
        """Return the newest numeric publication proving the member is awake.

        The live F2400-B incident on 2026-09-01 showed that its configured
        input/output power entities resumed publishing well before the SOC
        entity's roughly 32-second cadence.  All three values originate from
        the same power station, so any fresh numeric publication after upstream
        power arrived proves that the device can receive its AC-output command.
        """
        newest: tuple[datetime, str] | None = None
        for key in (
            CONF_LOAD_SOC_ENTITY,
            CONF_LOAD_POWER_ENTITY,
            CONF_LOAD_OUTPUT_POWER_ENTITY,
        ):
            entity_id = data.get(key)
            if not entity_id or self.coordinator._read_float(entity_id) is None:
                continue
            entity_state = self.coordinator.hass.states.get(entity_id)
            if entity_state is None:
                continue
            reported_at = getattr(
                entity_state, "last_reported", entity_state.last_updated
            )
            if newest is None or reported_at > newest[0]:
                newest = (reported_at, entity_id)
        return newest if newest is not None else (None, None)

    def _wait_for_member_wake(
        self,
        cascade_id: str,
        topology: dict[str, Any],
        member_index: int,
        baseline: datetime | None,
        now: datetime,
        mode: str,
    ) -> None:
        """Remember the publication that must be superseded after power-on."""
        _load_id, data = topology["members"][member_index]
        timeout_s = int(data.get(CONF_LOAD_WAKE_TIMEOUT_S, 60))
        state = self._state(cascade_id)
        state["phase"] = "waking_members"
        state["wake_mode"] = mode
        state["wake_member_index"] = member_index
        state["wake_telemetry_reported_at"] = baseline.isoformat() if baseline else None
        state["wake_deadline"] = (
            instant(now) + timedelta(seconds=timeout_s)
        ).isoformat()
        state.pop("wake_evidence_entity", None)
        state.pop("wake_evidence_at", None)
        self._clear_wake_actor(cascade_id)
        self._schedule_wake_deadline_refresh(cascade_id, now)

    def _member_woke(
        self,
        cascade_id: str,
        topology: dict[str, Any],
        grid_members: frozenset[str] = frozenset(),
    ) -> bool:
        """Check telemetry after upstream power arrived, with live SOC for paid gates."""
        state = self._state(cascade_id)
        index = int(state.get("wake_member_index", -1))
        if not 0 <= index < len(topology["members"]):
            return False
        load_id, data = topology["members"][index]
        reported_at: datetime | None
        if load_id in grid_members:
            reading = grid_storage.soc_reading(
                self.coordinator, load_id, dt_util.utcnow()
            )
            if reading is None:
                return False
            reported_at = reading[1]
            evidence_entity = data.get(CONF_LOAD_SOC_ENTITY)
            members = topology["members"]
            supply = (
                members[index - 1][1].get(CONF_LOAD_OUTPUT_SWITCH)
                if index
                else members[0][1].get(CONF_LOAD_CONTROL_SWITCH)
            )
            sent_at = state.get("wake_grid_commands", {}).get(supply)
            if sent_at is not None and reported_at <= sent_at:
                return False
        else:
            reported_at, evidence_entity = self._member_telemetry_reported_at(data)
        if reported_at is None:
            return False
        # Accept an in-flight wake persisted by v0.31-v0.33 as well.  The old
        # field stored the same HA publication timestamp, only SOC-specific.
        baseline_value = state.get("wake_telemetry_reported_at") or state.get(
            "wake_soc_reported_at"
        )
        if not baseline_value:
            state["wake_evidence_entity"] = evidence_entity
            state["wake_evidence_at"] = reported_at.isoformat()
            return True
        try:
            woke = reported_at > datetime.fromisoformat(baseline_value)
        except TypeError, ValueError:
            return False
        if woke:
            state["wake_evidence_entity"] = evidence_entity
            state["wake_evidence_at"] = reported_at.isoformat()
        return woke

    def _clear_member_wake(self, cascade_id: str) -> None:
        state = self._state(cascade_id)
        for key in (
            "wake_mode",
            "wake_root_targets",
            "wake_member_index",
            "wake_telemetry_reported_at",
            "wake_soc_reported_at",
            "wake_grid_commands",
            "wake_deadline",
            "wake_evidence_entity",
            "wake_evidence_at",
        ):
            state.pop(key, None)
        self._clear_wake_actor(cascade_id)

    def _clear_wake_actor(self, cascade_id: str) -> None:
        """Cancel the stage deadline and discard its bounded output retry."""
        if cancel := self._wake_deadline_cancel.pop(cascade_id, None):
            cancel()
        state = self._state(cascade_id)
        for key in (
            "wake_actor_entity",
            "wake_actor_started_at",
            "wake_actor_deadline",
            "wake_actor_attempts",
            "wake_actor_last_error",
        ):
            state.pop(key, None)

    def _schedule_wake_deadline_refresh(
        self,
        cascade_id: str,
        now: datetime,
        *,
        replace: bool = False,
    ) -> None:
        """Request one refresh at every absolute member-wake deadline.

        This bounds a completely silent member as well as an output retry.
        Replacing the timer after a blocking actor attempt preserves the same
        absolute deadline while making deterministic clocks observe the
        remaining duration.
        """
        if cancel := self._wake_deadline_cancel.get(cascade_id):
            if not replace:
                return
            self._wake_deadline_cancel.pop(cascade_id, None)
            cancel()
        state = self._state(cascade_id)
        try:
            deadline = datetime.fromisoformat(state["wake_deadline"])
        except KeyError, TypeError, ValueError:
            return
        hass = self.coordinator.hass
        if not hasattr(hass, "async_create_task") or not hasattr(
            self.coordinator, "async_request_refresh"
        ):
            return
        remaining_s = max(0.0, (deadline - now).total_seconds())

        @callback
        def request_retry(_now: datetime) -> None:
            self._wake_deadline_cancel.pop(cascade_id, None)
            hass.async_create_task(
                self.coordinator.async_request_refresh(),
                f"battery_manager_cascade_wake_retry_{cascade_id}",
            )

        self._wake_deadline_cancel[cascade_id] = async_call_later(
            hass, remaining_s, request_retry
        )

    def _actors_not_confirmed_off(self, topology: dict[str, Any]) -> list[str]:
        """Return actors whose live state is not an explicit ``off``."""
        entities: list[str] = []
        for _load_id, data in topology["members"]:
            entities.extend(
                data.get(key)
                for key in (
                    CONF_LOAD_CONTROL_SWITCH,
                    CONF_LOAD_CHARGE_ENABLE,
                    CONF_LOAD_OUTPUT_SWITCH,
                )
                if data.get(key)
            )
        terminal = topology["terminal"].get(CONF_LOAD_CONTROL_SWITCH)
        if terminal:
            entities.append(terminal)
        blocked = []
        for entity_id in dict.fromkeys(entities):
            current = self.coordinator.hass.states.get(entity_id)
            if current is None or current.state != "off":
                blocked.append(entity_id)
        return blocked

    def _all_actors_off(self, topology: dict[str, Any]) -> bool:
        return not self._actors_not_confirmed_off(topology)

    def _live_actor_states(
        self, topology: dict[str, Any]
    ) -> tuple[dict[str, bool], list[str]]:
        """Return confirmed ON/OFF states and actors not ready after startup."""
        entities: list[str] = []
        root = topology["members"][0][1].get(CONF_LOAD_CONTROL_SWITCH)
        if root:
            entities.append(root)
        for _load_id, data in topology["members"]:
            for key in (CONF_LOAD_CHARGE_ENABLE, CONF_LOAD_OUTPUT_SWITCH):
                if entity_id := data.get(key):
                    entities.append(entity_id)
        terminal = topology["terminal"].get(CONF_LOAD_CONTROL_SWITCH)
        if terminal:
            entities.append(terminal)
        states: dict[str, bool] = {}
        unknown = []
        for entity_id in dict.fromkeys(entities):
            current = self.coordinator.hass.states.get(entity_id)
            if current is None or current.state not in ("on", "off"):
                unknown.append(entity_id)
            else:
                states[entity_id] = current.state == "on"
        return states, unknown

    @staticmethod
    def _set_actor_target(
        targets: dict[str, bool], entity_id: str | None, enabled: bool
    ) -> None:
        if entity_id:
            targets[entity_id] = enabled

    def _aux_targets(self, topology: dict[str, Any], source_id: str) -> dict[str, bool]:
        """Return the stable actor vector for one proven auxiliary source."""
        targets: dict[str, bool] = {}
        root = topology["members"][0][1]
        self._set_actor_target(targets, root.get(CONF_LOAD_CONTROL_SWITCH), False)
        source_index = next(
            index
            for index, (load_id, _data) in enumerate(topology["members"])
            if load_id == source_id
        )
        for index, (_load_id, data) in enumerate(topology["members"]):
            self._set_actor_target(targets, data.get(CONF_LOAD_CHARGE_ENABLE), False)
            self._set_actor_target(
                targets, data.get(CONF_LOAD_OUTPUT_SWITCH), index >= source_index
            )
        self._set_actor_target(
            targets,
            topology["terminal"].get(CONF_LOAD_CONTROL_SWITCH),
            True,
        )
        return targets

    def _root_actor_targets(
        self, topology: dict[str, Any], plan: Any
    ) -> dict[str, bool]:
        """Return the final actor vector for the fresh Root-fed slot."""
        if isinstance(plan, _GridRoot):
            charging = plan.members
            terminal_root = False
            output_count = max(
                i
                for i, (load_id, _) in enumerate(topology["members"])
                if load_id in charging
            )
        else:
            member_flows, terminal_root, output_count, _wake_count = self._root_targets(
                topology, plan
            )
            charging = frozenset(
                key
                for key, flow in member_flows.items()
                if flow.own_charge_input_wh > 0
            )
        targets: dict[str, bool] = {}
        root = topology["members"][0][1]
        self._set_actor_target(targets, root.get(CONF_LOAD_CONTROL_SWITCH), True)
        for index, (load_id, data) in enumerate(topology["members"]):
            self._set_actor_target(
                targets,
                data.get(CONF_LOAD_CHARGE_ENABLE),
                load_id in charging,
            )
            self._set_actor_target(
                targets, data.get(CONF_LOAD_OUTPUT_SWITCH), index < output_count
            )
        self._set_actor_target(
            targets,
            topology["terminal"].get(CONF_LOAD_CONTROL_SWITCH),
            terminal_root,
        )
        return targets

    @staticmethod
    def _is_supplied_root_path(topology: dict[str, Any], live: dict[str, bool]) -> bool:
        """A connected Root prefix may retain charging across HA restart."""
        supplied = live.get(
            topology["members"][0][1].get(CONF_LOAD_CONTROL_SWITCH), False
        )
        if not supplied:
            return False
        for _, data in topology["members"]:
            gate, output = (
                live[data[CONF_LOAD_CHARGE_ENABLE]],
                live[data[CONF_LOAD_OUTPUT_SWITCH]],
            )
            if (gate or output) and not supplied:
                return False
            supplied = output
        terminal = topology["terminal"].get(CONF_LOAD_CONTROL_SWITCH)
        return not terminal or not live[terminal] or supplied

    def _is_ordered_wake_prefix(
        self, topology: dict[str, Any], states: dict[str, bool]
    ) -> bool:
        """Return whether the live vector is a safe Root-fed wake prefix."""
        root = topology["members"][0][1].get(CONF_LOAD_CONTROL_SWITCH)
        terminal = topology["terminal"].get(CONF_LOAD_CONTROL_SWITCH)
        if root and not states[root]:
            return False
        if terminal and states[terminal]:
            return False
        if any(
            states[data[CONF_LOAD_CHARGE_ENABLE]]
            for _load_id, data in topology["members"]
        ):
            return False
        seen_off = False
        for _load_id, data in topology["members"]:
            enabled = states[data[CONF_LOAD_OUTPUT_SWITCH]]
            if seen_off and enabled:
                return False
            seen_off |= not enabled
        return True

    def _can_finish_aux(
        self,
        topology: dict[str, Any],
        states: dict[str, bool],
        source_id: str,
    ) -> bool:
        """Return whether only the ordered break side of Aux remains."""
        terminal = topology["terminal"].get(CONF_LOAD_CONTROL_SWITCH)
        if terminal and not states[terminal]:
            return False
        if any(
            states[data[CONF_LOAD_CHARGE_ENABLE]]
            for _load_id, data in topology["members"]
        ):
            return False
        source_index = next(
            index
            for index, (load_id, _data) in enumerate(topology["members"])
            if load_id == source_id
        )
        return all(
            states[data[CONF_LOAD_OUTPUT_SWITCH]]
            for _load_id, data in topology["members"][source_index:]
        )

    @staticmethod
    def _actor_mode(topology: dict[str, Any], entity_id: str) -> str:
        for _load_id, data in topology["members"]:
            for actor_key, mode_key in (
                (CONF_LOAD_CONTROL_SWITCH, CONF_LOAD_INPUT_ACTOR_MODE),
                (CONF_LOAD_CHARGE_ENABLE, CONF_LOAD_GATE_ACTOR_MODE),
                (CONF_LOAD_OUTPUT_SWITCH, CONF_LOAD_OUTPUT_ACTOR_MODE),
            ):
                if data.get(actor_key) == entity_id:
                    return data.get(mode_key, ACTOR_MODE_EXCLUSIVE)
        return ACTOR_MODE_EXCLUSIVE

    def _foreign_override(
        self, cascade_id: str, topology: dict[str, Any]
    ) -> str | None:
        """Return ownership mode when a claimed state changed externally."""
        for entity_id, claimed in self._state(cascade_id)["claims"].items():
            current = self.coordinator.hass.states.get(entity_id)
            if current is None or current.state in ("unknown", "unavailable"):
                continue
            if current.attributes.get("assumed_state"):
                continue
            actual = current.state == "on"
            if actual != bool(claimed):
                return self._actor_mode(topology, entity_id)
        return None

    async def _handle_foreign_override(self, cascade_id: str, mode: str) -> None:
        if mode == ACTOR_MODE_SHARED:
            state = self._state(cascade_id)
            state["hands_off"] = True
            state["enabled"] = False
            state["phase"] = "hands_off"
            state["claims"] = {}
            self.coordinator._save_persistent_state()
        if mode == ACTOR_MODE_EXCLUSIVE:
            await self._fault(cascade_id, "exclusive_actor_changed_externally")
            await self.async_safe_off(cascade_id, "exclusive actor override")

    def _adopt_shared_safe_off(
        self, cascade_id: str, topology: dict[str, Any], plan: Any
    ) -> None:
        """Accept an external Shared-OFF when the fresh plan is already idle."""
        state = self._state(cascade_id)
        if not state.get("enabled"):
            return
        flow = plan.flows[0] if plan.flows else None
        if flow is not None and (
            flow.root_input_wh > 0.0
            or any(
                segment.source == "aux"
                and segment.terminal_energy_wh > 0.0
                and segment.start_offset_h <= 1e-9
                for segment in flow.segments
            )
        ):
            return
        # The reference Root plug intentionally auto-switches off at zero
        # power.  Once the fresh slot plan also wants Safe-OFF, that Shared
        # transition is convergence, not an operator takeover.  Only OFF is
        # adopted: an unexpected external ON still enters hands-off.
        for _load_id, data in topology["members"]:
            for actor_key, mode_key in (
                (CONF_LOAD_CONTROL_SWITCH, CONF_LOAD_INPUT_ACTOR_MODE),
                (CONF_LOAD_CHARGE_ENABLE, CONF_LOAD_GATE_ACTOR_MODE),
                (CONF_LOAD_OUTPUT_SWITCH, CONF_LOAD_OUTPUT_ACTOR_MODE),
            ):
                entity_id = data.get(actor_key)
                if not entity_id or data.get(mode_key) != ACTOR_MODE_SHARED:
                    continue
                current = self.coordinator.hass.states.get(entity_id)
                if (
                    state["claims"].get(entity_id) is True
                    and current is not None
                    and current.state == "off"
                ):
                    self._record_observed_off(cascade_id, entity_id, current)
                    state["claims"][entity_id] = False

    def _check_coordinate_permission(
        self,
        cascade_id: str,
        entity_id: str | None,
        turn_on: bool,
        *,
        retain_confirmed: bool = True,
        check_forecast: bool = True,
    ) -> None:
        if turn_on and cascade_id in self._unconfirmed_disables:
            raise _AutomationDisabled
        if (
            turn_on
            and entity_id
            and (permitted := _GRID_PERMISSION.get()) is not None
            and not permitted(entity_id)
        ):
            raise _CoordinatePermissionPending
        captured = _COORDINATE_SNAPSHOT.get()
        root_targets = _ROOT_ACTOR_TARGETS.get()
        if not turn_on or not entity_id or captured is None and root_targets is None:
            return
        c = self.coordinator
        topology = self._topology(cascade_id)
        if topology is not None and not self._load_sources_available(
            topology, root_targets
        ):
            raise _LoadUnavailable
        if captured is None:
            return
        if retain_confirmed and c._entity_is_on(entity_id):
            return  # Observing an existing dwell never creates a new start.
        gate = getattr(c, "voltage_gate", None)
        if gate is None:
            return
        if topology is None:
            raise _CoordinatePermissionPending
        root_data = topology["members"][0][1]
        root = root_data.get(CONF_LOAD_CONTROL_SWITCH)
        if entity_id != root and not c._entity_is_on(root):
            return  # Aux service uses its own storage, not the house SOC budget.
        powers = [
            effective_start_power_w(c, load_id, data)
            for load_id, data in topology["members"]
        ]
        terminal_id = self.coordinator.entry.subentries[cascade_id].data.get(
            CONF_CASCADE_TERMINAL_LOAD_ID
        )
        powers.append(
            effective_start_power_w(c, terminal_id or "", topology["terminal"])
        )
        owner = "cascade:" + cascade_id
        power = (
            sum(value for value in powers if value is not None)
            if all(value is not None for value in powers)
            else None
        )
        plan = _PV_PLAN.get() if check_forecast else None
        if plan is not None and c.authority_revoked(plan[1]):
            raise _PvPlanPermissionPending
        forecast_valid = plan is None or c.pv_plan_evidence_valid(*plan)
        if gate.coordinate_permission_valid(captured[0]) and forecast_valid:
            if power is not None:
                c.live_ac.note_start_power(
                    owner,
                    power,
                    input_entity=root_data.get(CONF_LOAD_INPUT_POWER_ENTITY),
                )
            return
        direct_pv = (
            gate.coordinate_permission_valid(captured[0], direct_pv_proven=True)
            and power is not None
            and c.live_ac.reserve_pv_start(
                owner,
                power,
                input_entity=root_data.get(CONF_LOAD_INPUT_POWER_ENTITY),
                config=plan[0] if plan is not None else None,
            )
        )
        if not direct_pv:
            if not forecast_valid:
                raise _PvPlanPermissionPending
            self._state(cascade_id)["coordinate_reason"] = "soc_coordinate_hold"
            raise _CoordinatePermissionPending

    async def _root_actor(
        self,
        cascade_id: str,
        entity_id: str | None,
        targets: dict[str, bool],
    ) -> bool:
        token = _ROOT_ACTOR_TARGETS.set(targets)
        try:
            return await self._actor(cascade_id, entity_id, True)
        finally:
            _ROOT_ACTOR_TARGETS.reset(token)

    @_control_sequence
    async def _actor(
        self, cascade_id: str, entity_id: str | None, turn_on: bool
    ) -> bool:
        if self._stopping():
            raise asyncio.CancelledError
        self._check_coordinate_permission(cascade_id, entity_id, turn_on)
        state = self._state(cascade_id)
        generation = state.get("control_generation", 0)
        if entity_id in self.coordinator.released_load_actors() or (
            turn_on and self.member_control_released(cascade_id)
        ):
            return False
        task = asyncio.current_task()
        assert task is not None
        already_on = bool(
            turn_on and entity_id and self.coordinator._entity_is_on(entity_id)
        )
        key = (cascade_id, entity_id) if entity_id else None
        snapshot = _TERMINAL_TEST_SNAPSHOT.get()
        if snapshot is not None and "prepared_states" in snapshot:
            topology = self._topology(cascade_id)
            if topology and (changed := self._shared_override(topology, snapshot)):
                raise _ForeignActorOn(changed)
        confirmed = False
        self._actor_tasks.add(task)
        try:
            if entity_id and turn_on:
                self._check_minimum_off(cascade_id, {entity_id: True})
            confirmed = await self._confirm_actor(cascade_id, entity_id, turn_on)
            self._check_control_generation(cascade_id)
            self._check_coordinate_permission(
                cascade_id,
                entity_id,
                turn_on,
                retain_confirmed=False,
                check_forecast=confirmed and not already_on,
            )
            if state.get("control_generation", 0) != generation:
                raise asyncio.CancelledError
            if not confirmed:
                confirmed = await self._recover_actor(cascade_id, entity_id, turn_on)
                self._check_control_generation(cascade_id)
                self._check_coordinate_permission(
                    cascade_id, entity_id, turn_on, retain_confirmed=False
                )
            snapshot = _TERMINAL_TEST_SNAPSHOT.get()
            if confirmed and entity_id and snapshot and "prepared_states" in snapshot:
                snapshot["prepared_states"][entity_id] = turn_on
                snapshot["prepared_edges"][entity_id] = self._actor_edge(entity_id)
            return confirmed
        except _CoordinatePermissionPending:
            if (
                turn_on
                and key is not None
                and (intent := self._actor_starts.get(key)) is not None
            ):
                self._check_control_generation(cascade_id)
                intent.expires = dt_util.utcnow() + timedelta(
                    seconds=ACTOR_CONFIRM_TIMEOUT_S
                )
                if intent.prior_claim is not None or intent.was_off:
                    # Confirming the target during our wait did not establish
                    # ownership yet. Preserve OFF for the manual override check.
                    state["claims"][key[1]] = bool(intent.prior_claim)
                else:
                    state["claims"].pop(key[1], None)
                await self._stop_revoked_actor(key, intent, confirmed=confirmed)
            raise
        finally:
            if (
                turn_on
                and key is not None
                and _GRID_PERMISSION.get() is not None
                and (pending := self._actor_starts.get(key)) is not None
                and not confirmed
                and not self.coordinator._entity_is_on(key[1])
            ):
                path = self.coordinator.grid_storage.paths[cascade_id]
                path.pending[key[1]] = pending.sent_at.isoformat()
            if (
                turn_on
                and key is not None
                and (intent := self._actor_starts.get(key)) is not None
                and intent.expires is None
            ):
                self._actor_starts.pop(key, None)
            self._actor_tasks.discard(task)
            runtime = getattr(self.coordinator, "live_ac", None)
            topology = self._topology(cascade_id)
            if (
                not turn_on
                and topology is not None
                and entity_id == topology["members"][0][1].get(CONF_LOAD_CONTROL_SWITCH)
                and entity_id is not None
                and self.coordinator._entity_tristate(entity_id) is False
            ):
                release = getattr(runtime, "release_pv_start", None)
                if callable(release):
                    release("cascade:" + cascade_id)

    @callback
    def observe_actor_feedback(self, event: Event[EventStateChangedData]) -> None:
        """Keep the context of the state edge through attribute republishing."""
        old, new = event.data["old_state"], event.data["new_state"]
        if old is not None and new is not None and old.state == new.state:
            return
        edge = new or old
        if edge is None:
            return
        actor = edge.entity_id
        for cid, state in self.coordinator._cascade_state.items():
            snapshot = state.get("terminal_test_restore") or {}
            if actor not in snapshot.get("prepared_states", {}):
                continue
            # Only the single commanded rising edge may change a prepared
            # vector. Losing telemetry and a rebound both break continuity.
            intent = self._actor_starts.get((cid, actor))
            if (
                intent is not None
                and intent.edge is None
                and new is not None
                and new.state == "on"
                and new.last_changed >= intent.sent_at
                and not intent.foreign_on(new)
            ):
                continue
            topology = self._topology(cid)
            if "foreign_actor" not in snapshot or (
                topology is not None
                and self._actor_mode(topology, actor) == ACTOR_MODE_SHARED
            ):
                snapshot["foreign_actor"] = actor
                self.coordinator._save_persistent_state()
        if new is None or new.state != "on":
            return
        for (_, actor), intent in self._actor_starts.items():
            if actor == new.entity_id and new.last_changed >= intent.sent_at:
                intent.edge = new

    def _check_foreign_on(
        self, cascade_id: str, entity_id: str, current: State | None
    ) -> None:
        intent = self._actor_starts.get((cascade_id, entity_id))
        if (
            intent is not None
            and current is not None
            and current.state == "on"
            and intent.foreign_on(current)
        ):
            raise _ForeignActorOn(entity_id)

    async def _stop_revoked_actor(
        self, key: tuple[str, str], intent: _ActorStart, *, confirmed: bool = False
    ) -> bool:
        """Rollback only our still-current edge. Return false while OFF is pending."""
        cascade_id, actor = key
        grid = getattr(self.coordinator, "grid_storage", None)
        path = grid.paths.get(cascade_id) if grid is not None else None
        if path is not None and path.probe and not self._grid_probe_supply_only(path):
            return False
        current = self.coordinator.hass.states.get(actor)
        if current is not None and current.state == "on":
            if not intent.owns_on(current, confirmed=confirmed):
                self._actor_starts.pop(key, None)
                return True
            intent.stopping = True
        elif not intent.stopping and not (
            confirmed
            and current is not None
            and current.attributes.get("assumed_state")
        ):
            if intent.expires is not None and dt_util.utcnow() > intent.expires:
                self._actor_starts.pop(key, None)
            return True
        # An OFF may have arrived during recovery. Adopting that edge is
        # enough to complete the targeted cleanup without a new write.
        if not await self._actor(cascade_id, actor, False):
            return False
        self._actor_starts.pop(key, None)
        return True

    @_control_sequence
    async def _recover_actor(
        self, cascade_id: str, entity_id: str | None, turn_on: bool
    ) -> bool:
        """Bounded recovery shared by all actor transitions, before caller faults.

        A failed service may already have reached the device. Physical switches
        therefore get a refresh and observation retry, never a blind second
        write. Only HA's idempotent input_boolean helper can be written again.
        """
        state = self._state(cascade_id)
        target = "on" if turn_on else "off"
        recovery = {
            "entity_id": entity_id,
            "target": target,
            "status": "running",
            "started_at": dt_util.utcnow().isoformat(),
            "command_retried": False,
            "initial_error": deepcopy(state.get("last_actor_error")),
        }
        assert entity_id is not None
        state["actor_recovery"] = recovery
        self._actor_event(cascade_id, "actor_recovery_started", entity_id, target)
        _LOGGER.warning(
            "Cascade %s recovering %s -> %s after %s",
            cascade_id,
            entity_id,
            target,
            recovery["initial_error"],
        )
        try:
            async with asyncio.timeout(CASCADE_SAFE_OFF_RECOVERY_S):
                try:
                    await self.coordinator.hass.services.async_call(
                        "homeassistant",
                        "update_entity",
                        {"entity_id": entity_id},
                        blocking=True,
                    )
                except HomeAssistantError as err:
                    # A failed poll does not suppress a later push publication.
                    # Keep observing within the same deadline, but do not use
                    # a failed refresh as permission for another helper write.
                    recovery["refresh_error"] = str(err)
                    self._actor_event(
                        cascade_id, "actor_recovery_refresh_failed", entity_id, target
                    )
                else:
                    self._actor_event(
                        cascade_id, "actor_recovery_refreshed", entity_id, target
                    )
                self._check_control_generation(cascade_id)
                current = self.coordinator.hass.states.get(entity_id)
                if (
                    entity_id
                    and entity_id.startswith("input_boolean.")
                    and current is not None
                    and current.state in ("on", "off")
                    and current.state != target
                    and "refresh_error" not in recovery
                    and not state.get("hands_off")
                    and (
                        not turn_on or (state.get("enabled") and not state.get("fault"))
                    )
                ):
                    if self._stopping():
                        raise asyncio.CancelledError
                    if turn_on:
                        self._check_minimum_off(cascade_id, {entity_id: True})
                    self._check_coordinate_permission(
                        cascade_id, entity_id, turn_on, retain_confirmed=False
                    )
                    recovery["command_retried"] = True
                    self._actor_event(
                        cascade_id, "actor_recovery_command_retry", entity_id, target
                    )
                    intent = self._actor_starts.get((cascade_id, entity_id))
                    await self.coordinator._switch_entity(
                        entity_id,
                        turn_on,
                        actor_owner=cascade_id,
                        context=intent.context
                        if turn_on and intent is not None
                        else None,
                    )
                self._check_control_generation(cascade_id)
                await self._wait_actor_state(entity_id, target, accept_assumed=False)
                self._check_control_generation(cascade_id)
                if turn_on:
                    self._check_foreign_on(
                        cascade_id,
                        entity_id,
                        self.coordinator.hass.states.get(entity_id),
                    )
        except _ForeignActorOn:
            recovery["status"] = "foreign_override"
            raise
        except _CoordinatePermissionPending:
            recovery["status"] = "coordinate_hold"
            raise
        except asyncio.CancelledError:
            recovery["status"] = "interrupted"
            self._actor_event(
                cascade_id, "actor_recovery_interrupted", entity_id, target
            )
            raise
        except Exception as err:
            self._check_control_generation(cascade_id)
            recovery["status"] = "failed"
            recovery["error"] = str(err) or type(err).__name__
            _LOGGER.warning(
                "Cascade %s recovery failed for %s -> %s: %s",
                cascade_id,
                entity_id,
                target,
                recovery["error"],
            )
            current = self.coordinator.hass.states.get(entity_id)
            state["last_actor_error"]["observed_state"] = (
                current.state if current else None
            )
            self._actor_event(cascade_id, "actor_recovery_failed", entity_id, target)
            return False
        self._check_control_generation(cascade_id)
        # Adoption records the confirmed OFF timestamp without another command.
        if not await self._confirm_actor(cascade_id, entity_id, turn_on):
            recovery["status"] = "failed"
            return False
        recovery["status"] = "succeeded"
        state.pop("last_actor_error", None)
        self._actor_event(cascade_id, "actor_recovery_succeeded", entity_id, target)
        return True

    def _actor_event(
        self,
        cascade_id: str,
        event: str,
        entity_id: str | None = None,
        target: str | None = None,
    ) -> None:
        """Persist bounded command evidence, including the surrounding power path."""
        state = self._state(cascade_id)
        topology = state.get("actor_topology") or self._topology(cascade_id)
        ids = {entity_id} if entity_id else set()
        if topology:
            ids.update(self._off_order(topology))
            for data in [
                *(data for _, data in topology["members"]),
                topology["terminal"],
            ]:
                for key in (
                    CONF_LOAD_SOC_ENTITY,
                    CONF_LOAD_POWER_ENTITY,
                    CONF_LOAD_OUTPUT_POWER_ENTITY,
                ):
                    if data.get(key):
                        ids.add(data[key])
        snapshot = {}
        for actor in sorted(ids):
            current = self.coordinator.hass.states.get(actor)
            snapshot[actor] = {
                "state": current.state if current else None,
                "last_updated": str(getattr(current, "last_updated", "")),
                "last_reported": str(getattr(current, "last_reported", "")),
                "context_id": getattr(getattr(current, "context", None), "id", None),
            }
        state["actor_event_sequence"] = state.get("actor_event_sequence", 0) + 1
        record = {
            "sequence": state["actor_event_sequence"],
            "at": dt_util.utcnow().isoformat(),
            "event": event,
            "entity_id": entity_id,
            "target": target,
            "phase": state.get("phase"),
            "reason": state.get("safe_off_reason"),
            "snapshot": snapshot,
        }
        if recorder := getattr(self.coordinator, "operation_recorder", None):
            recorder.event("cascade_actor", {"cascade_id": cascade_id, **record})
        journal = state.setdefault("actor_journal", [])
        journal.append(record)
        del journal[:-CASCADE_ACTOR_JOURNAL_LIMIT]
        self.coordinator._save_persistent_state()
        _LOGGER.info("Cascade %s actor evidence: %s", cascade_id, record)

    async def _recover_safe_off(
        self, cascade_id: str, topology: dict[str, Any]
    ) -> bool:
        """One observation-only recovery after breaking the complete load path."""
        state = self._state(cascade_id)
        state["off_recovery"] = {
            "status": "running",
            "started_at": dt_util.utcnow().isoformat(),
        }
        self._actor_event(cascade_id, "off_recovery_started")
        _LOGGER.warning(
            "Cascade %s OFF confirmation missing; refreshing actor states once, "
            "checking safe topology for at most %.0f s without new switch commands",
            cascade_id,
            CASCADE_SAFE_OFF_RECOVERY_S,
        )
        task = asyncio.current_task()
        assert task is not None
        self._actor_tasks.add(task)
        try:
            async with asyncio.timeout(CASCADE_SAFE_OFF_RECOVERY_S):
                try:
                    await self.coordinator.hass.services.async_call(
                        "homeassistant",
                        "update_entity",
                        {"entity_id": self._off_order(topology)},
                        blocking=True,
                    )
                except Exception as err:
                    _LOGGER.warning(
                        "Cascade %s recovery refresh failed: %s", cascade_id, err
                    )
                    self._actor_event(cascade_id, "off_recovery_refresh_failed")
                while not self._all_actors_off(topology):
                    await asyncio.sleep(_ACTOR_CONFIRM_POLL_S)
        except TimeoutError:
            state["off_recovery"]["status"] = "failed"
            self._actor_event(cascade_id, "off_recovery_failed")
            return False
        except asyncio.CancelledError:
            state["off_recovery"]["status"] = "interrupted"
            self._actor_event(cascade_id, "off_recovery_interrupted")
            raise
        finally:
            self._actor_tasks.discard(task)
        state["off_recovery"]["status"] = "succeeded"
        for actor in self._off_order(topology):
            await self._actor(cascade_id, actor, False)
        state.pop("last_actor_error", None)
        self._actor_event(cascade_id, "off_recovery_succeeded")
        return True

    @_control_sequence
    async def _confirm_actor(
        self,
        cascade_id: str,
        entity_id: str | None,
        turn_on: bool,
    ) -> bool:
        if not entity_id:
            return True
        state = self._state(cascade_id)
        generation = state.get("control_generation", 0)
        if entity_id in self.coordinator.released_load_actors() or (
            turn_on and self.member_control_released(cascade_id)
        ):
            return False
        # Shared ownership only changes how an *external* deviation from our
        # last claim is handled.  It must not reject our own next transition
        # merely because the desired state differs from that previous claim.
        # `_foreign_override` performs the actual-state comparison before a
        # plan is applied and enters hands-off without rollback when needed.
        target_state = "on" if turn_on else "off"
        current = self.coordinator.hass.states.get(entity_id)
        if current is not None and current.state == target_state:
            # Live incident 2026-08-29: both Fossibot outputs reported slow,
            # effectively toggle-like behaviour under repeated writes.
            # Re-sending OFF on every inactive plan pass made both outputs
            # oscillate every ~12 s.  A confirmed target state is already a
            # successful, adoptable transition and must never be rewritten.
            if turn_on:
                self._check_foreign_on(cascade_id, entity_id, current)
            elif state["claims"].get(entity_id) is True:
                self._record_observed_off(cascade_id, entity_id, current)
            state["claims"][entity_id] = turn_on
            return True
        cascade = self.coordinator.entry.subentries.get(cascade_id)
        timeout_s = float(
            cascade.data.get(CONF_CASCADE_ACTOR_TIMEOUT_S, ACTOR_CONFIRM_TIMEOUT_S)
            if cascade
            else ACTOR_CONFIRM_TIMEOUT_S
        )
        self._actor_event(cascade_id, "command_started", entity_id, target_state)
        try:
            async with asyncio.timeout(timeout_s):
                self._check_coordinate_permission(cascade_id, entity_id, turn_on)
                intent = None
                if turn_on:
                    key = (cascade_id, entity_id)
                    self._actor_starts.pop(key, None)
                    if (
                        (
                            _COORDINATE_SNAPSHOT.get() is not None
                            and getattr(self.coordinator, "voltage_gate", None)
                            is not None
                        )
                        or _GRID_PERMISSION.get() is not None
                        or "prepared_states" in (_TERMINAL_TEST_SNAPSHOT.get() or {})
                    ):
                        topology = self._topology(cascade_id)
                        intent = self._actor_starts[key] = _ActorStart(
                            generation,
                            dt_util.utcnow(),
                            Context(),
                            current is not None and current.state == "off",
                            bool(
                                topology
                                and any(
                                    data.get(CONF_LOAD_CHARGE_ENABLE) == entity_id
                                    for _, data in topology["members"]
                                )
                            ),
                            state["claims"].get(entity_id),
                        )
                if intent is not None:
                    if (permitted := _GRID_PERMISSION.get()) is not None:
                        if not await grid_storage.prepare_start(
                            self.coordinator,
                            cascade_id,
                            entity_id,
                            lambda: permitted(entity_id),
                            context_id=intent.context.id,
                        ):
                            self._actor_starts.pop((cascade_id, entity_id), None)
                            raise _CoordinatePermissionPending
                        self._check_control_generation(cascade_id)
                        if not intent.charge_gate:
                            # The journal write can yield to stale station
                            # telemetry before the supply command is sent.
                            state.setdefault("wake_grid_commands", {})[entity_id] = (
                                dt_util.utcnow()
                            )
                    ok = await self.coordinator._switch_entity(
                        entity_id,
                        turn_on,
                        actor_owner=cascade_id,
                        context=intent.context,
                    )
                    intent.accepted = ok
                    if (
                        _GRID_PERMISSION.get() is not None
                        and grid_storage.reported(self.coordinator, entity_id) is True
                    ):
                        self.coordinator.grid_storage.paths[cascade_id].pending.pop(
                            entity_id, None
                        )
                else:
                    ok = await self.coordinator._switch_entity(
                        entity_id, turn_on, actor_owner=cascade_id
                    )
                if not ok:
                    self._actor_event(
                        cascade_id, "service_failed", entity_id, target_state
                    )
                    state["last_actor_error"] = {
                        "entity_id": entity_id,
                        "target_state": target_state,
                        "observed_state": current.state
                        if current is not None
                        else None,
                        "kind": "service_failed",
                    }
                    return False
                self._check_control_generation(cascade_id)
                self._actor_event(
                    cascade_id, "service_returned", entity_id, target_state
                )
                await self._wait_actor_state(
                    entity_id, target_state, accept_assumed=True
                )
        except TimeoutError:
            self._actor_event(
                cascade_id, "confirmation_deadline", entity_id, target_state
            )
            # Bad 2026-09-06: OFF arrived 43 s after the command. Faulting at
            # 30 s (or retrying a toggle-like OFF) turned slow feedback into a
            # latched outage. Every OFF path gets the same bounded read-only
            # grace BEFORE its caller can fault; ON keeps its original bound.
            if turn_on or not await self._wait_delayed_off(entity_id):
                self._actor_event(
                    cascade_id, "confirmation_failed", entity_id, target_state
                )
                current = self.coordinator.hass.states.get(entity_id)
                state["last_actor_error"] = {
                    "entity_id": entity_id,
                    "target_state": target_state,
                    "observed_state": current.state if current is not None else None,
                    "kind": "confirmation_timeout",
                }
                return False
        if (
            state.get("control_generation", 0) != generation
            or entity_id in self.coordinator.released_load_actors()
        ):
            return False
        if turn_on:
            self._check_foreign_on(
                cascade_id, entity_id, self.coordinator.hass.states.get(entity_id)
            )
        self._actor_event(cascade_id, "target_confirmed", entity_id, target_state)
        if not turn_on:
            state.setdefault("actor_off_since", {})[entity_id] = (
                dt_util.utcnow().isoformat()
            )
            snapshot = _TERMINAL_TEST_SNAPSHOT.get()
            if snapshot is not None and snapshot["actors"].get(entity_id):
                if not await self._checkpoint_terminal_test(cascade_id):
                    return False
                self._check_control_generation(cascade_id)
            else:
                self.coordinator._save_persistent_state()
        # Only a confirmed (or explicitly assumed-state) transition becomes a
        # claim.  Otherwise the next plan could mistake delayed feedback for
        # an exclusive external override during cascade startup.
        state["claims"][entity_id] = turn_on
        if turn_on and _GRID_PERMISSION.get() is not None:
            c = self.coordinator
            path = c.grid_storage.paths[cascade_id]
            if (
                path.probe
                and entity_id in path.probe_actor_contexts
                and grid_storage.reported(c, entity_id) is True
                and (current := c.hass.states.get(entity_id)) is not None
            ):
                path.probe_actor_confirmed_at[entity_id] = current.last_changed
                await c.grid_charge.save()
        cascade = self.coordinator.entry.subentries.get(cascade_id)
        _LOGGER.info(
            "Cascade %s actor %s -> %s (phase=%s)",
            cascade.title if cascade is not None else cascade_id,
            entity_id,
            target_state.upper(),
            state.get("phase"),
        )
        return True

    async def _wait_actor_state(
        self, entity_id: str, target: str, *, accept_assumed: bool
    ) -> None:
        """Observe an existing command; the caller owns its absolute deadline."""
        while True:
            current = self.coordinator.hass.states.get(entity_id)
            if current is not None and (
                current.state == target
                or (accept_assumed and current.attributes.get("assumed_state"))
            ):
                # Assumed-state acceptance requires a completed service call;
                # the OFF grace after a timed-out call requires actual OFF.
                return
            await asyncio.sleep(_ACTOR_CONFIRM_POLL_S)

    async def _wait_delayed_off(self, entity_id: str) -> bool:
        """A late OFF is evidence, never permission to send a second command."""
        _LOGGER.info(
            "Awaiting delayed OFF confirmation for %s for up to %.0f more seconds",
            entity_id,
            CASCADE_OFF_CONFIRM_GRACE_S,
        )
        try:
            async with asyncio.timeout(CASCADE_OFF_CONFIRM_GRACE_S):
                await self._wait_actor_state(entity_id, "off", accept_assumed=False)
        except TimeoutError:
            return False
        return True

    def _begin_actor_sequence(self, cascade_id: str) -> None:
        """Discard stale transition evidence before a new ordered sequence."""
        state = self._state(cascade_id)
        state.pop("last_actor_error", None)
        state.pop("safe_off_reason", None)

    @_control_sequence
    async def _fault(self, cascade_id: str, reason: str) -> None:
        if self._stopping():
            raise asyncio.CancelledError
        state = self._state(cascade_id)
        state["fault"] = reason
        state["fault_detail"] = state.get("last_actor_error")
        state["phase"] = "fault"
        state["enabled"] = False
        state["fault_safe_off_complete"] = False
        self._actor_event(cascade_id, "fault_entered")
        display_reason = reason
        if detail := state.get("fault_detail"):
            display_reason = (
                f"{reason}: {detail.get('entity_id')} -> "
                f"{detail.get('target_state')} ({detail.get('kind')}, "
                f"observed={detail.get('observed_state')})"
            )
        ir.async_create_issue(
            self.coordinator.hass,
            DOMAIN,
            f"cascade_fault_{self.coordinator.entry.entry_id}_{cascade_id}",
            is_fixable=True,
            severity=ir.IssueSeverity.ERROR,
            translation_key=(
                f"cascade_fault_{reason.split(':', 1)[0]}"
                if reason.split(":", 1)[0]
                in (
                    "invalid_topology",
                    "safe_off_failed",
                    "restart_aux_reconciliation_failed",
                    "restart_wake_reconciliation_failed",
                    "exclusive_actor_changed_externally",
                    "root_transition_failed",
                    "wake_failed_after_retry",
                    "source_power_proof_failed",
                    "handover_failed_at_target",
                    "terminal_test_restore_failed",
                    "terminal_test_recovery_failed",
                )
                else "cascade_fault"
            ),
            translation_placeholders={"reason": display_reason},
        )
        cascade = self.coordinator.entry.subentries.get(cascade_id)
        _LOGGER.error(
            "Cascade %s entered fault: %s",
            cascade.title if cascade is not None else cascade_id,
            display_reason,
        )
        self.coordinator._save_persistent_state()

    @_control_sequence
    async def async_safe_off(self, cascade_id: str, reason: str) -> bool:
        """Break the load path downstream-to-upstream and keep Root open."""
        if self.member_control_released(cascade_id):
            # Manual members are outside our safety authority. Break only
            # paths whose remaining enabled actors were actually claimed;
            # manual ON is never evidence of ownership or a failed Safe-OFF.
            state = self._state(cascade_id)
            protected = self.coordinator.released_load_actors()
            topology = state.get("actor_topology") or self._topology(cascade_id)
            claimed = {
                actor
                for actor, desired in state.get("claims", {}).items()
                if desired and actor not in protected
            }
            if topology is None:
                cascade = self.coordinator.entry.subentries.get(cascade_id)
                data = cascade.data if cascade is not None else {}
                terminal = self.coordinator.entry.subentries.get(
                    data.get(CONF_CASCADE_TERMINAL_LOAD_ID) or ""
                )
                topology = {
                    "members": [
                        (lid, load.data)
                        for lid in data.get(CONF_CASCADE_MEMBER_IDS, ())
                        if (load := self.coordinator.entry.subentries.get(lid))
                        is not None
                    ],
                    "terminal": terminal.data if terminal is not None else {},
                }
            ordered = self._off_order(topology)
            # An unmapped legacy claim cannot prove which device is enabled.
            # Only known bindings may participate in the remaining break path.
            claimed.intersection_update(ordered)
            ok = True
            for actor in dict.fromkeys([*ordered, *sorted(claimed)]):
                if actor in claimed:
                    ok &= await self._actor(cascade_id, actor, False)
            state["source"] = None
            state["phase"] = "idle"
            state["safe_off_reason"] = "member control released"
            state["fault_safe_off_complete"] = ok
            self.coordinator._save_persistent_state()
            return ok
        self._begin_actor_sequence(cascade_id)
        self._state(cascade_id)["safe_off_reason"] = reason
        self._actor_event(cascade_id, "safe_off_started")
        topology = self._state(cascade_id).get("actor_topology") or self._topology(
            cascade_id
        )
        if topology is None:
            topology = self._state(cascade_id).get("actor_topology")
            if topology is None:
                # Upgrade/legacy fallback: stop every resolvable reference and
                # persisted claim even if a complete vector was never saved.
                cascade = self.coordinator.entry.subentries.get(cascade_id)
                data = cascade.data if cascade is not None else {}
                members = [
                    (lid, load.data)
                    for lid in data.get(CONF_CASCADE_MEMBER_IDS, [])
                    if (load := self.coordinator.entry.subentries.get(lid)) is not None
                ]
                terminal = self.coordinator.entry.subentries.get(
                    data.get(CONF_CASCADE_TERMINAL_LOAD_ID) or ""
                )
                topology = {
                    "members": members,
                    "terminal": terminal.data if terminal else {},
                }
                known = self._off_order(topology)
                extra = [
                    entity
                    for entity in self._state(cascade_id)["claims"]
                    if entity not in known
                ]
                ok = True
                for entity in [*extra, *known]:
                    ok &= await self._actor(cascade_id, entity, False)
                await self._fault(cascade_id, "invalid_topology")
                self._state(cascade_id)["fault_safe_off_complete"] = ok and bool(
                    extra or known
                )
                return self._state(cascade_id)["fault_safe_off_complete"]
        ok = True
        failed_actor = None
        for entity_id in self._off_order(topology):
            if not await self._actor(cascade_id, entity_id, False):
                ok = False
                failed_actor = deepcopy(self._state(cascade_id).get("last_actor_error"))
        # A later actor can recover successfully and clear its own error.
        # Preserve the unresolved failure of an earlier break step for Repair.
        if failed_actor is not None:
            self._state(cascade_id)["last_actor_error"] = failed_actor
        if cancel := self._proof_refresh_cancel.pop(cascade_id, None):
            cancel()
        self._proof.pop(cascade_id, None)
        self._aux_tick.pop(cascade_id, None)
        self._telemetry_unknown_since.pop(cascade_id, None)
        self._clear_member_wake(cascade_id)
        state = self._state(cascade_id)
        state["source"] = None
        if state.get("phase") != "fault":
            state["phase"] = "idle"
        if (
            not ok
            and state.get("last_actor_error", {}).get("kind") == "confirmation_timeout"
            and self._all_actors_off(topology)
        ):
            # Another actor's confirmation can outlast an earlier delayed
            # OFF publication. Judge the completed break by current evidence,
            # without re-sending toggle-like device commands or adding delay.
            for actor in self._off_order(topology):
                await self._actor(cascade_id, actor, False)
            state.pop("last_actor_error", None)
            ok = True
        if (
            not ok
            and state.get("enabled")
            and not state.get("fault")
            and not state.get("hands_off")
            and state.get("last_actor_error", {}).get("kind") == "confirmation_timeout"
        ):
            ok = await self._recover_safe_off(cascade_id, topology)
        if not ok:
            await self._fault(cascade_id, f"safe_off_failed:{reason}")
        elif state.get("fault"):
            # The fault stays visible and blocks re-enabling, but the completed
            # break sequence ends actor ownership. Reapplying Safe-OFF on every
            # refresh used to undo intentional manual operation.
            state["fault_safe_off_complete"] = True
        self.coordinator._save_persistent_state()
        return ok

    @_control_sequence
    async def async_safety_off(
        self, cascade_id: str, reason: str, now: datetime | None = None
    ) -> bool:
        """Dwell-exempt Safe-OFF for a BM-controlled cascade.

        Deliberately disabled/hands-off cascades have released their actors and
        are not touched.  An interrupted Aux episode is complete for the local
        day; otherwise the next rolling plan could advertise a second episode
        even though the executor correctly refuses to wake it again.
        """
        state = self._state(cascade_id)
        test_protection = bool(state.get("terminal_test_safety_pending"))
        if (
            not test_protection
            and state.get("fault")
            and state.get("fault_safe_off_complete")
        ):
            return True
        if not test_protection and not state.get("enabled") and not state.get("fault"):
            return True
        phase = state.get("phase")
        aux_active = phase in (
            "waking",
            "waking_socs",
            "proving",
            "running",
        ) or (phase == "waking_members" and state.get("wake_mode") == "aux")
        if test_protection:
            # Protect the restart even if an OFF command fails or stalls.
            # A missing receipt must never prevent the physical stop.
            await self._checkpoint_terminal_test(cascade_id)
        ok = await self.async_safe_off(cascade_id, reason)
        if ok and test_protection:
            state.pop("terminal_test_safety_pending", None)
            state.pop("terminal_test_restore", None)
            if not await self._checkpoint_terminal_test(cascade_id):
                return False
        if ok and aux_active and not state.get("fault"):
            if not state.get("episode_day") and now is not None:
                state["episode_day"] = now.date().isoformat()
            state["phase"] = "complete"
            self.coordinator._save_persistent_state()
        return ok

    @_control_sequences
    async def async_safety_off_active(self, reason: str, now: datetime) -> None:
        """Apply the global fail-safe to every configured active cascade."""
        # Revoke all tests now. Only their own chains must await cleanup.
        tests = dict(self._terminal_test_tasks)
        for cid in set(self.coordinator._cascade_state) | set(tests):
            self._revoke_terminal_test(cid)
        tasks = []
        for cascade_id, subentry in self.coordinator.entry.subentries.items():
            if subentry.subentry_type != SUBENTRY_TYPE_CASCADE:
                continue
            state = self._state(cascade_id)
            if (
                cascade_id not in tests
                and not state.get("enabled")
                and not state.get("fault")
                and not state.get("terminal_test_safety_pending")
            ):
                continue
            lock = self._locks.setdefault(cascade_id, asyncio.Lock())

            async def run_one(
                cid: str = cascade_id, owned: asyncio.Lock = lock
            ) -> None:
                if cid in self._safety_stops:
                    return
                self._safety_stops.add(cid)
                try:
                    if (test := tests.get(cid)) is not None:
                        await asyncio.wait({test})
                    async with owned:
                        if self._grid_owned(cid) and reason in (
                            "G4 floor guard",
                            "stale-data load shed",
                        ):
                            return
                        await self.async_safety_off(cid, reason, now)
                finally:
                    self._safety_stops.discard(cid)

            tasks.append(run_one())
        if tasks:
            await await_independent_stops(*tasks)

    async def _finish_wake(
        self, cascade_id: str, source_id: str, now: datetime | None = None
    ) -> bool:
        """Energise the terminal only after every member published live SOC."""
        topology = self._topology(cascade_id)
        if topology is None:
            return False
        if not self._load_sources_available(topology):
            raise _LoadUnavailable
        self._check_minimum_off(cascade_id, self._aux_targets(topology, source_id))
        root_data = topology["members"][0][1]
        terminal_actor = topology["terminal"].get(CONF_LOAD_CONTROL_SWITCH)
        if terminal_actor and not await self._actor(cascade_id, terminal_actor, True):
            return False
        source_index = next(
            index
            for index, (load_id, _data) in enumerate(topology["members"])
            if load_id == source_id
        )
        for _load_id, data in reversed(topology["members"][:source_index]):
            if not await self._actor(
                cascade_id,
                data.get(CONF_LOAD_OUTPUT_SWITCH),
                False,
            ):
                return False
        if not await self._actor(
            cascade_id,
            root_data.get(CONF_LOAD_CONTROL_SWITCH),
            False,
        ):
            return False
        state = self._state(cascade_id)
        state["source"] = source_id
        state["phase"] = "proving"
        self._clear_member_wake(cascade_id)
        if cancel := self._proof_refresh_cancel.pop(cascade_id, None):
            cancel()
        self._proof.pop(cascade_id, None)
        if now is not None:
            self._power_proven(cascade_id, now)
        return True

    async def _wake(self, cascade_id: str, source_id: str, now: datetime) -> bool:
        self._begin_actor_sequence(cascade_id)
        topology = self._topology(cascade_id)
        if topology is None:
            await self._fault(cascade_id, "invalid_topology")
            return False
        if not self._load_sources_available(topology):
            raise _LoadUnavailable
        state = self._state(cascade_id)
        targets = self._aux_targets(topology, source_id)
        for _, data in topology["members"]:
            self._set_actor_target(targets, data.get(CONF_LOAD_OUTPUT_SWITCH), True)
        self._set_actor_target(
            targets, topology["members"][0][1].get(CONF_LOAD_CONTROL_SWITCH), True
        )
        self._check_minimum_off(cascade_id, targets)
        state["phase"] = "waking"
        # Each member must publish SOC after its upstream supply was made.
        # A cached numeric value is not evidence that a sleeping Fossibot can
        # already receive its own AC-output command.
        for _load_id, data in topology["members"]:
            if not await self._actor(
                cascade_id,
                data.get(CONF_LOAD_CHARGE_ENABLE),
                False,
            ):
                return False
        root_data = topology["members"][0][1]
        baseline = self._member_telemetry_reported_at(root_data)[0]
        if not await self._actor(
            cascade_id,
            root_data.get(CONF_LOAD_CONTROL_SWITCH),
            True,
        ):
            return False
        state["source"] = source_id
        self._wait_for_member_wake(cascade_id, topology, 0, baseline, now, "aux")
        return True

    def _root_targets(
        self, topology: dict[str, Any], plan: Any
    ) -> tuple[dict[str, Any], bool, int, int]:
        """Return member flows, terminal target and wake/output path lengths."""
        flow = plan.flows[0]
        member_flows = {item.load_id: item for item in flow.member_flows}
        terminal_root = any(
            segment.root_input_on and segment.terminal_energy_wh > 0
            for segment in flow.segments
        )
        deepest = -1
        for index, (load_id, _data) in enumerate(topology["members"]):
            if (
                member_flows.get(load_id)
                and member_flows[load_id].own_charge_input_wh > 0
            ):
                deepest = max(deepest, index)
        output_count = len(topology["members"]) if terminal_root else max(deepest, 0)
        wake_count = output_count if terminal_root else deepest + 1
        return member_flows, terminal_root, output_count, wake_count

    async def _resume_aux_after_restart(
        self,
        cascade_id: str,
        topology: dict[str, Any],
        source_id: str,
        now: datetime,
    ) -> bool:
        """Resume an observed Root-fed Aux wake without cycling the chain."""
        self._begin_actor_sequence(cascade_id)
        if not self._load_sources_available(topology):
            raise _LoadUnavailable
        targets = self._aux_targets(topology, source_id)
        for _, data in topology["members"]:
            self._set_actor_target(targets, data.get(CONF_LOAD_OUTPUT_SWITCH), True)
        self._set_actor_target(
            targets, topology["members"][0][1].get(CONF_LOAD_CONTROL_SWITCH), True
        )
        self._check_minimum_off(cascade_id, targets)
        for _load_id, data in topology["members"]:
            if not await self._actor(
                cascade_id, data.get(CONF_LOAD_CHARGE_ENABLE), False
            ):
                return False
        root = topology["members"][0][1]
        if not await self._actor(cascade_id, root.get(CONF_LOAD_CONTROL_SWITCH), True):
            return False
        first_missing = next(
            (
                index
                for index, (_load_id, data) in enumerate(topology["members"])
                if not self.coordinator._entity_is_on(data.get(CONF_LOAD_OUTPUT_SWITCH))
            ),
            None,
        )
        # Even when every output survived the restart, require one fresh
        # publication from the deepest member before energising the terminal.
        wake_index = (
            first_missing if first_missing is not None else len(topology["members"]) - 1
        )
        baseline = self._member_telemetry_reported_at(
            topology["members"][wake_index][1]
        )[0]
        state = self._state(cascade_id)
        state["source"] = source_id
        self._wait_for_member_wake(
            cascade_id, topology, wake_index, baseline, now, "aux"
        )
        return True

    async def _reconcile_after_restart(
        self,
        cascade_id: str,
        topology: dict[str, Any],
        plan: Any,
        now: datetime,
    ) -> bool:
        """Adopt a coherent live topology; return if this refresh is handled."""
        state = self._state(cascade_id)
        live, unknown = self._live_actor_states(topology)
        if unknown:
            state["restart_reconcile_actors"] = unknown
            first_wait = cascade_id not in self._restart_actor_unknown_since
            since = self._restart_actor_unknown_since.setdefault(cascade_id, now)
            if first_wait:
                _LOGGER.info(
                    "Cascade %s restart reconciliation waiting for actors: %s",
                    cascade_id,
                    ", ".join(unknown),
                )
            if elapsed(now, since) < _RESTART_ACTOR_WAIT:
                return True
            # Integrations publish restored/cached switch states at different
            # times during HA startup.  Only after that bounded grace period is
            # an unavailable actor treated as an unsafe topology.
            state.pop("restart_reconcile_pending", None)
            state.pop("restart_safe_off_pending", None)
            state.pop("restart_reconcile_actors", None)
            state.pop("restart_source_hint", None)
            self._restart_actor_unknown_since.pop(cascade_id, None)
            _LOGGER.warning(
                "Cascade %s restart actors stayed unavailable; applying Safe-OFF",
                cascade_id,
            )
            await self.async_safe_off(cascade_id, "restart actors unavailable")
            return True

        self._restart_actor_unknown_since.pop(cascade_id, None)
        state.pop("restart_reconcile_pending", None)
        state.pop("restart_safe_off_pending", None)
        state.pop("restart_reconcile_actors", None)
        state.pop("restart_source_hint", None)
        # Claims from before HA stopped cannot establish current ownership.
        # Rebuild them only from the now-confirmed physical vector.
        state["claims"] = dict(live)
        if any(live.values()):
            root = topology["members"][0][1].get(CONF_LOAD_CONTROL_SWITCH)
            if not self._load_sources_available(
                topology, live if live.get(root) else None
            ):
                raise _LoadUnavailable
        safe_off = dict.fromkeys(live, False)
        flow = plan.flows[0] if plan.flows else None
        desired_source = (
            next(
                (
                    segment.source_load_id
                    for segment in flow.segments
                    if segment.source == "aux"
                    and segment.source_load_id
                    and segment.start_offset_h <= 1e-9
                ),
                None,
            )
            if flow is not None
            else None
        )
        root_wanted = bool(flow is not None and flow.root_input_wh > 0.0)

        if live == safe_off:
            state["source"] = None
            state["phase"] = self._idle_phase(state)
            self.coordinator._save_persistent_state()
            _LOGGER.info(
                "Cascade %s adopted confirmed Safe-OFF after restart", cascade_id
            )
            return False

        if desired_source and live == self._aux_targets(topology, desired_source):
            # The electrical Aux path survived HA.  Keep it energised but do
            # not trust the old proof window: two fresh power samples must
            # prove the source again before it becomes ``running``.
            state["source"] = desired_source
            state["phase"] = "proving"
            if cancel := self._proof_refresh_cancel.pop(cascade_id, None):
                cancel()
            self._proof.pop(cascade_id, None)
            self._power_proven(cascade_id, now)
            self.coordinator._save_persistent_state()
            _LOGGER.info(
                "Cascade %s adopted Aux source %s after restart; proving again",
                cascade_id,
                desired_source,
            )
            return False

        if root_wanted and live == self._root_actor_targets(topology, plan):
            state["source"] = None
            state["phase"] = self._idle_phase(state)
            self.coordinator._save_persistent_state()
            _LOGGER.info(
                "Cascade %s adopted complete Root topology after restart", cascade_id
            )
            return False

        if root_wanted and (
            self._is_supplied_root_path(topology, live)
            or any(
                live == self._aux_targets(topology, load_id)
                for load_id, _ in topology["members"]
            )
        ):
            if not await self._apply_root(cascade_id, plan, now):
                await self._fault(cascade_id, "restart_wake_reconciliation_failed")
                await self.async_safe_off(cascade_id, "restart Root reconciliation")
            return True

        if desired_source and self._can_finish_aux(topology, live, desired_source):
            state["source"] = desired_source
            _LOGGER.info(
                "Cascade %s completing Aux break sequence after restart", cascade_id
            )
            if not await self._finish_wake(cascade_id, desired_source, now):
                await self._fault(cascade_id, "restart_aux_reconciliation_failed")
                await self.async_safe_off(cascade_id, "restart Aux reconciliation")
            return True

        if (desired_source or root_wanted) and self._is_ordered_wake_prefix(
            topology, live
        ):
            _LOGGER.info(
                "Cascade %s continuing ordered %s wake after restart",
                cascade_id,
                "Aux" if desired_source else "Root",
            )
            if desired_source:
                ok = await self._resume_aux_after_restart(
                    cascade_id, topology, desired_source, now
                )
            else:
                ok = await self._apply_root(cascade_id, plan, now)
            if not ok:
                await self._fault(cascade_id, "restart_wake_reconciliation_failed")
                await self.async_safe_off(cascade_id, "restart wake reconciliation")
            return True

        # The actor vector is known but cannot occur at a safe boundary of the
        # current plan.  This is the sole restart path that deliberately breaks
        # the whole chain instead of adopting or continuing it.
        _LOGGER.warning(
            "Cascade %s restart topology is incoherent with the fresh plan; "
            "applying Safe-OFF",
            cascade_id,
        )
        pending_recovery = bool(state.get("recovery_pending"))
        if await self.async_safe_off(cascade_id, "incoherent restart topology"):
            state["phase"] = "recovering" if pending_recovery else "idle"
            self.coordinator._save_persistent_state()
        return True

    def _grid_owned(self, cascade_id: str) -> bool:
        control = getattr(self.coordinator, "grid_storage", None)
        return control is not None and cascade_id in control.paths

    def grid_ready(self, cascade_id: str) -> bool:
        """A blocked or occupied route must not disable house discharge."""
        topology = self._topology(cascade_id)
        state = self._state(cascade_id)
        if (
            topology is None
            or self._stopping()
            or not state["enabled"]
            or state.get("hands_off")
            or state.get("fault")
            or state.get("terminal_test_restore")
            or state.get("terminal_test_safety_pending")
            or cascade_id in self._terminal_test_tasks
            or self.member_control_released(cascade_id)
        ):
            return False
        return self._grid_owned(cascade_id) or (
            state["phase"] in ("idle", "complete", "recovering", "root")
            and not state.get("restart_safe_off_pending")
            and all(
                grid_storage.reported(self.coordinator, actor) is False
                for actor in self._off_order(topology)
            )
        )

    def _grid_capacity(
        self,
        topology: dict[str, Any],
        order: _GridRoot,
    ) -> bool:
        """A binary gate cannot throttle an oversized downstream consumer."""
        demand = 0.0
        for load_id, data in reversed(topology["members"]):
            if demand:
                demand += float(data.get(CONF_LOAD_OUTPUT_OVERHEAD_W) or 0)
                for key in (
                    CONF_LOAD_MAX_OUTPUT_POWER_W,
                    CONF_LOAD_MAX_PASSTHROUGH_POWER_W,
                ):
                    limit = data.get(key)
                    if limit is not None and demand > limit:
                        return False
            if load_id in order.members:
                power = effective_start_power_w(self.coordinator, load_id, data)
                limit = data.get(CONF_LOAD_MAX_CHARGE_POWER_W)
                if power is None:
                    return False
                power = max(power, grid_storage.power(self.coordinator, load_id) or 0)
                if limit is not None and power > limit:
                    return False
                demand += power
        return True

    @_control_sequence
    async def async_grid_charge(
        self,
        cascade_id: str,
        selected: dict[str, float],
        authorized: Callable[[str], bool],
        *,
        probe: bool = False,
    ) -> None:
        """Apply one selective root vector under the normal cascade actor lock."""
        c = self.coordinator
        async with self._locks.setdefault(cascade_id, asyncio.Lock()):
            self._check_control_generation(cascade_id)
            state = self._state(cascade_id)
            paths = c.grid_storage.paths
            path = paths.get(cascade_id)
            topology = self._topology(cascade_id)
            if (
                path
                and (path.stopping or not selected or not state["enabled"])
                and not path.awaiting_feedback(c)
                and all(grid_storage.reported(c, a) is False for a in path.actors)
            ):
                paths.pop(cascade_id)
                return
            if topology is None:
                return
            actors = tuple(self._off_order(topology))
            retained_topology = state.get("actor_topology")
            # Safe-OFF prefers the retained topology. Neither binding may
            # introduce actors outside the journaled charging path.
            if path and (
                actors != path.actors
                or (
                    retained_topology
                    and tuple(self._off_order(retained_topology)) != path.actors
                )
            ):
                return
            if (
                path
                and path.probe
                and (
                    path.stopping
                    or not selected
                    or not state["enabled"]
                    or state.get("fault")
                    or state.get("hands_off")
                    or self.member_control_released(cascade_id)
                    or not self._grid_probe_supply_only(path)
                )
            ):
                await self._stop_grid_probe(cascade_id, path)
                return
            if (
                path
                and not self._stopping()
                and not state.get("hands_off")
                and (
                    self.member_control_released(cascade_id)
                    or state.get("fault")
                    and not state.get("fault_safe_off_complete")
                )
            ):
                path.stopping = True
                await self.async_safety_off(cascade_id, "grid charge interrupted")
                return
            if (
                self._stopping()
                or not state["enabled"]
                or state.get("hands_off")
                or state.get("fault")
                or state.get("terminal_test_restore")
                or state.get("terminal_test_safety_pending")
                or cascade_id in self._terminal_test_tasks
                or self.member_control_released(cascade_id)
            ):
                return
            members = topology["members"]
            root = members[0][1].get(CONF_LOAD_CONTROL_SWITCH)
            if not root or any(
                not data.get(CONF_LOAD_CHARGE_ENABLE)
                or not data.get(CONF_LOAD_OUTPUT_SWITCH)
                for _, data in members
            ):
                return
            if path is None and (
                not selected
                or state["phase"] not in ("idle", "complete", "recovering", "root")
                or any(grid_storage.reported(c, a) is not False for a in actors)
                or state.get("restart_safe_off_pending")
            ):
                # A terminal load, passthrough or preceding Aux episode keeps
                # its supply. A paid order cannot take over an alien vector.
                return
            if (
                path
                and not path.stopping
                and (foreign := self._foreign_override(cascade_id, topology))
            ):
                if path.probe:
                    await self._stop_grid_probe(cascade_id, path)
                else:
                    await self._handle_foreign_override(cascade_id, foreign)
                return
            order = _GridRoot(frozenset(selected), probe)
            if selected and (
                not path or not path.stopping and not path.awaiting_feedback(c)
            ):
                targets = self._root_actor_targets(topology, order)
                if (
                    self._grid_capacity(topology, order)
                    and self._load_sources_available(topology, targets)
                    and not self._minimum_off_blockers(cascade_id, targets)
                ):
                    if path is None or set(path.members) != order.members:
                        new_path = path is None
                        path = grid_storage.GridPath(
                            tuple(selected), actors, False, probe=probe
                        )
                        await grid_storage.book(c, cascade_id, path)
                        if new_path and any(
                            grid_storage.reported(c, a) is not False for a in actors
                        ):
                            paths.pop(cascade_id)
                            return
                    self._check_control_generation(cascade_id)
                    if await self._grid_root(cascade_id, topology, order, authorized):
                        c._save_persistent_state()
                        return
            if (
                path
                and not state.get("hands_off")
                and cascade_id not in self._unconfirmed_disables
            ):
                if path.probe:
                    await self._stop_grid_probe(cascade_id, path)
                    return
                path.stopping = True
                stopped = await self.async_safety_off(cascade_id, "grid charge ended")
                if (
                    stopped
                    and not path.awaiting_feedback(c)
                    and all(grid_storage.reported(c, a) is False for a in path.actors)
                ):
                    paths.pop(cascade_id)

    def _grid_probe_supply_only(self, path: grid_storage.GridPath) -> bool:
        """A measuring prefix may never take over an unrequested actor."""
        return all(
            grid_storage.reported(self.coordinator, actor) is False
            for actor in path.actors
            if actor not in path.probe_actor_contexts
        )

    async def _stop_grid_probe(
        self, cascade_id: str, path: grid_storage.GridPath
    ) -> None:
        c = self.coordinator
        state = self._state(cascade_id)
        path.stopping = True
        waiting = path.awaiting_feedback(c)
        if not waiting and all(
            grid_storage.reported(c, actor) is False
            for actor in path.probe_actor_contexts
        ):
            c.grid_storage.paths.pop(cascade_id)
            self._clear_member_wake(cascade_id)
            if state["phase"] == "waking_members":
                state["phase"] = self._idle_phase(state)
            c._save_persistent_state()
            return
        if (
            self._stopping()
            or state.get("hands_off")
            or not self._grid_probe_supply_only(path)
        ):
            return
        for actor in path.actors:
            if (context := path.probe_actor_contexts.get(actor)) is None:
                continue
            if grid_storage.reported(c, actor) is False:
                continue
            current = c.hass.states.get(actor)
            if (
                current is None
                or grid_storage.reported(c, actor) is not True
                or current.context.user_id is not None
                or not (
                    context in (current.context.id, current.context.parent_id)
                    or current.context.parent_id is None
                    and actor in path.probe_actor_confirmed_at
                )
                or not self._grid_probe_supply_only(path)
                or not await self._actor(cascade_id, actor, False)
            ):
                return
        if not path.awaiting_feedback(c):
            c.grid_storage.paths.pop(cascade_id)
            self._clear_member_wake(cascade_id)
            if state["phase"] == "waking_members":
                state["phase"] = self._idle_phase(state)
            c._save_persistent_state()

    async def _grid_root(
        self,
        cascade_id: str,
        topology: dict[str, Any],
        order: _GridRoot,
        authorized: Callable[[str], bool],
    ) -> bool:
        c = self.coordinator
        state = self._state(cascade_id)
        members = topology["members"]
        root = members[0][1][CONF_LOAD_CONTROL_SWITCH]
        targets = self._root_actor_targets(topology, order)

        def permitted(actor: str) -> bool:
            if (
                not state["enabled"]
                or state.get("fault")
                or state.get("hands_off")
                or self._topology(cascade_id) != topology
                or not all(authorized(key) for key in order.members)
                or not self._load_sources_available(topology, targets)
                or any(grid_storage.reported(c, a) is None for a in targets)
                or order.probe
                and not self._grid_probe_supply_only(c.grid_storage.paths[cascade_id])
            ):
                return False
            # The terminal is never a paid consumer. Every newly enabled
            # gate needs a live SOC and the complete upstream supply.
            supplied = grid_storage.reported(c, root) is True
            for key, data in members:
                gate = data[CONF_LOAD_CHARGE_ENABLE]
                output = data[CONF_LOAD_OUTPUT_SWITCH]
                if actor == gate:
                    return (
                        not order.probe
                        and supplied
                        and key in order.members
                        and grid_storage.soc(c, key) is not None
                    )
                if actor == output:
                    return supplied and targets[output]
                supplied = supplied and grid_storage.reported(c, output) is True
            return actor == root

        token = _GRID_PERMISSION.set(permitted)
        try:
            if not permitted(root):
                return False
            now = dt_util.now()
            if state["phase"] == "waking_members":
                if state.get("wake_mode") != "root":
                    return False
                if not await self._turn_off_unneeded(cascade_id, topology, targets):
                    return False
                return await self._continue_member_wake(
                    cascade_id, topology, order, now
                )
            return await self._apply_root(cascade_id, order, now)
        except _MinimumOffPending, _CoordinatePermissionPending, _AutomationDisabled:
            return False
        except _ForeignActorOn as err:
            if not order.probe:
                await self._handle_foreign_override(
                    cascade_id, self._actor_mode(topology, err.entity_id)
                )
            return False
        finally:
            _GRID_PERMISSION.reset(token)

    async def _finish_root(
        self, cascade_id: str, topology: dict[str, Any], plan: Any
    ) -> bool:
        """Apply only changed Root consumers after the ordered wake."""
        targets = self._permitted_root_targets(cascade_id, topology, plan)
        if not self._load_sources_available(topology, targets):
            raise _LoadUnavailable
        if not await self._turn_off_unneeded(cascade_id, topology, targets):
            return False
        # ON order is supply-to-load; OFF order above is deliberately reversed.
        members = topology["members"]
        on_order = [members[0][1].get(CONF_LOAD_CONTROL_SWITCH)]
        on_order.extend(data.get(CONF_LOAD_OUTPUT_SWITCH) for _, data in members)
        on_order.append(topology["terminal"].get(CONF_LOAD_CONTROL_SWITCH))
        on_order.extend(data.get(CONF_LOAD_CHARGE_ENABLE) for _, data in members)
        for actor in on_order:
            if targets.get(actor) and not await self._root_actor(
                cascade_id, actor, targets
            ):
                return False
        self._clear_member_wake(cascade_id)
        self._aux_tick.pop(cascade_id, None)
        self._telemetry_unknown_since.pop(cascade_id, None)
        state = self._state(cascade_id)
        state["source"] = None
        state["phase"] = (
            "recovering"
            if state.get("recovery_pending")
            else "root"
            if any(targets.values())
            else "idle"
        )
        runtime = getattr(self.coordinator, "live_ac", None)
        confirm = getattr(runtime, "confirm_pv_start", None)
        if callable(confirm):
            confirm("cascade:" + cascade_id)
        return True

    async def _apply_root(self, cascade_id: str, plan: Any, now: datetime) -> bool:
        """Reconcile a Root plan without cycling its retained supply or gates."""
        self._begin_actor_sequence(cascade_id)
        topology = self._topology(cascade_id)
        if topology is None or not isinstance(plan, _GridRoot) and not plan.flows:
            return False
        targets = self._permitted_root_targets(cascade_id, topology, plan)
        if not self._load_sources_available(topology, targets):
            raise _LoadUnavailable
        # Do not create an OFF clock for an actor that is still needed. This
        # same delta rule applies to gate-only changes and path extensions.
        if not await self._turn_off_unneeded(cascade_id, topology, targets):
            return False
        root = topology["members"][0][1]
        root_actor = root.get(CONF_LOAD_CONTROL_SWITCH)
        if not targets[root_actor]:
            return await self._finish_root(cascade_id, topology, plan)
        output_count, wake_count = self._root_target_counts(topology, targets)
        root_was_on = self.coordinator._entity_is_on(root_actor)
        baseline = (
            self._member_telemetry_reported_at(root)[0] if not root_was_on else None
        )
        if not await self._root_actor(cascade_id, root_actor, targets):
            return False
        # A confirmed Root supply ends the old Aux episode even if additional
        # members still need waking. Never integrate its power over this gap.
        state = self._state(cascade_id)
        state["source"] = None
        self._aux_tick.pop(cascade_id, None)
        self._telemetry_unknown_since.pop(cascade_id, None)
        self._proof.pop(cascade_id, None)
        if cancel := self._proof_refresh_cancel.pop(cascade_id, None):
            cancel()
        first_missing = next(
            (
                index
                for index, (_, data) in enumerate(topology["members"][:output_count])
                if not self.coordinator._entity_is_on(data.get(CONF_LOAD_OUTPUT_SWITCH))
            ),
            None,
        )
        if not root_was_on and wake_count:
            first_missing = 0
        if first_missing is None:
            return await self._finish_root(cascade_id, topology, plan)
        # Outputs already ON downstream may still be serving the terminal.
        # They need no OFF/ON cycle merely because an upstream gap is waking.
        if baseline is None and (root_was_on or not isinstance(plan, _GridRoot)):
            baseline = self._member_telemetry_reported_at(
                topology["members"][first_missing][1]
            )[0]
        state["wake_root_targets"] = targets
        self._wait_for_member_wake(
            cascade_id, topology, first_missing, baseline, now, "root"
        )
        return True

    async def _continue_member_wake(
        self,
        cascade_id: str,
        topology: dict[str, Any],
        plan: Any,
        now: datetime,
    ) -> bool:
        """Advance exactly one electrically ordered wake step."""
        state = self._state(cascade_id)
        index = int(state.get("wake_member_index", -1))
        deadline_value = state.get("wake_deadline")
        try:
            deadline = datetime.fromisoformat(deadline_value or "")
        except TypeError, ValueError:
            deadline = now
        awake = self._member_woke(
            cascade_id,
            topology,
            plan.members if isinstance(plan, _GridRoot) else frozenset(),
        )
        if not awake:
            if now < deadline:
                return True
            _load_id, data = topology["members"][index]
            entity_id = data.get(CONF_LOAD_SOC_ENTITY)
            observed = (
                self.coordinator.hass.states.get(entity_id) if entity_id else None
            )
            state["last_actor_error"] = {
                "entity_id": entity_id,
                "target_state": "fresh_numeric_publication",
                "observed_state": observed.state if observed is not None else None,
                "kind": "wake_timeout",
            }
            return False

        mode = state.get("wake_mode")
        if (
            mode == "root"
            and not isinstance(plan, _GridRoot)
            and not (plan.flows and plan.flows[0].root_input_wh > 0.0)
        ):
            # A Root wake already paid and started its bounded transition
            # window.  A rolling plan can temporarily lose the current slot
            # while the sleeping station has not published yet (live Bad
            # incident 2026-09-04).  Cutting Root at that arbitrary replan
            # boundary makes the station miss the very evidence needed to
            # complete the wake.  Once the current member has published we
            # are at a real electrical boundary and may honour the withdrawn
            # plan without energising an output, charge gate or terminal.
            pending = bool(state.get("recovery_pending"))
            await self.async_safe_off(cascade_id, "Root plan withdrawn after wake")
            if state.get("phase") != "fault":
                state["phase"] = "recovering" if pending else "idle"
                self.coordinator._save_persistent_state()
            return True
        if mode == "aux":
            output_count = len(topology["members"])
            wake_count = output_count
        elif mode == "root":
            targets = self._permitted_root_targets(cascade_id, topology, plan)
            if not self._load_sources_available(topology, targets):
                raise _LoadUnavailable
            output_count, wake_count = self._root_target_counts(topology, targets)
            state["wake_root_targets"] = targets
        else:
            return False

        if index < output_count:
            next_index = index + 1
            next_baseline = (
                self._member_telemetry_reported_at(topology["members"][next_index][1])[
                    0
                ]
                if next_index < wake_count
                else None
            )
            member_data = topology["members"][index][1]
            output_entity = member_data.get(CONF_LOAD_OUTPUT_SWITCH)
            # A fresh telemetry publication proves that upstream power reached
            # the member, but not that its command channel has completed boot.
            # The 2026-09-03 Bad incident published total-input around 15 s
            # after Root-ON, then needed roughly 50 s before the Fossibot could
            # confirm AC-output.  Treat one actor confirmation timeout as a
            # failed attempt inside the member's configured wake window;
            # the electrically safe wake prefix stays powered for a retry.
            if state.get("wake_actor_entity") != output_entity:
                state["wake_actor_entity"] = output_entity
                state["wake_actor_started_at"] = now.isoformat()
                state["wake_actor_deadline"] = state.get("wake_deadline")
                state["wake_actor_attempts"] = 0
                state.pop("wake_actor_last_error", None)
            state["wake_actor_attempts"] = int(state["wake_actor_attempts"]) + 1
            if mode == "root":
                confirmed = await self._root_actor(cascade_id, output_entity, targets)
            else:
                confirmed = await self._actor(cascade_id, output_entity, True)
            if not confirmed:
                last_error = deepcopy(state.get("last_actor_error"))
                state["wake_actor_last_error"] = last_error
                try:
                    actor_deadline = datetime.fromisoformat(
                        state["wake_actor_deadline"]
                    )
                except TypeError, ValueError:
                    actor_deadline = now
                if now < actor_deadline:
                    self._schedule_wake_deadline_refresh(
                        cascade_id,
                        dt_util.now(),
                        replace=True,
                    )
                    return True
                state["last_actor_error"] = {
                    "entity_id": output_entity,
                    "target_state": "on",
                    "observed_state": (
                        last_error.get("observed_state") if last_error else None
                    ),
                    "kind": "wake_actor_timeout",
                    "attempts": int(state["wake_actor_attempts"]),
                    "deadline": state.get("wake_actor_deadline"),
                    "last_error_kind": last_error.get("kind") if last_error else None,
                }
                return False
            state.pop("last_actor_error", None)
            self._clear_wake_actor(cascade_id)
            if next_index < wake_count:
                self._wait_for_member_wake(
                    cascade_id,
                    topology,
                    next_index,
                    next_baseline,
                    now,
                    mode,
                )
                return True

        if mode == "aux":
            source_id = state.get("source")
            return (
                source_id is not None
                and bool(source_id)
                and await self._finish_wake(cascade_id, source_id, now)
            )
        return await self._finish_root(cascade_id, topology, plan)

    async def _handover(
        self, cascade_id: str, source_id: str, now: datetime | None = None
    ) -> bool:
        """Break skipped upstream outputs before proving the next source."""
        self._begin_actor_sequence(cascade_id)
        topology = self._topology(cascade_id)
        if topology is None:
            return False
        source_index = next(
            index
            for index, (load_id, _data) in enumerate(topology["members"])
            if load_id == source_id
        )
        self._check_minimum_off(cascade_id, self._aux_targets(topology, source_id))
        if now is not None:
            # An output that was OFF with no powered input may be asleep even
            # while HA retains numeric SOC. Rebuild its supply recursively,
            # using the existing publication/boot retries before any ON write.
            first_missing = next(
                (
                    index
                    for index in range(source_index, len(topology["members"]))
                    if not self.coordinator._entity_is_on(
                        topology["members"][index][1].get(CONF_LOAD_OUTPUT_SWITCH)
                    )
                ),
                None,
            )
            if first_missing is not None:
                wake_index = first_missing
                while wake_index > 0 and not self.coordinator._entity_is_on(
                    topology["members"][wake_index - 1][1].get(CONF_LOAD_OUTPUT_SWITCH)
                ):
                    wake_index -= 1
                data = topology["members"][wake_index][1]
                upstream = (
                    topology["members"][wake_index - 1][1].get(CONF_LOAD_OUTPUT_SWITCH)
                    if wake_index
                    else data.get(CONF_LOAD_CONTROL_SWITCH)
                )
                reported, _ = self._member_telemetry_reported_at(data)
                # A powered path and recent device telemetry allow direct
                # handover. Otherwise a fresh publication after supply-on is
                # mandatory, regardless of the cached numeric SOC.
                supply_state = self.coordinator.hass.states.get(upstream)
                supply_since = getattr(
                    supply_state, "last_changed", instant(now) - timedelta(seconds=30)
                )
                awake = (
                    wake_index == first_missing
                    and self.coordinator._entity_is_on(upstream)
                    and reported is not None
                    and reported
                    >= max(supply_since, instant(now) - timedelta(seconds=30))
                )
                # Even an awake first gap cannot prove a second downstream
                # gap is awake. Continue in electrical order in that case.
                another_gap = any(
                    not self.coordinator._entity_is_on(
                        item.get(CONF_LOAD_OUTPUT_SWITCH)
                    )
                    for _, item in topology["members"][first_missing + 1 :]
                )
                if not awake or another_gap:
                    targets = self._aux_targets(topology, source_id)
                    for _, item in topology["members"][wake_index : first_missing + 1]:
                        self._set_actor_target(
                            targets, item.get(CONF_LOAD_OUTPUT_SWITCH), True
                        )
                    self._set_actor_target(targets, upstream, True)
                    self._check_minimum_off(cascade_id, targets)
                    if not await self._actor(cascade_id, upstream, True):
                        return False
                    state = self._state(cascade_id)
                    state["source"] = source_id
                    self._wait_for_member_wake(
                        cascade_id, topology, wake_index, reported, now, "aux"
                    )
                    return True
        for index in range(len(topology["members"]) - 1, -1, -1):
            _load_id, data = topology["members"][index]
            needed = index >= source_index
            if not await self._actor(
                cascade_id,
                data.get(CONF_LOAD_OUTPUT_SWITCH),
                needed,
            ):
                return False
        state = self._state(cascade_id)
        state["source"] = source_id
        state["phase"] = "proving"
        if cancel := self._proof_refresh_cancel.pop(cascade_id, None):
            cancel()
        self._proof.pop(cascade_id, None)
        if now is not None:
            self._power_proven(cascade_id, now)
        return True

    def _schedule_proof_refresh(self, cascade_id: str, seconds: float) -> None:
        """Equal-value publications do not fire state_changed; poll the proof.

        Keep a single timer and an absolute deadline, so repeated unavailable
        readings cannot extend the permission to energise the terminal.
        """
        if cascade_id in self._proof_refresh_cancel:
            return
        hass = self.coordinator.hass
        if not hasattr(hass, "loop"):
            return

        async def refresh(_now):
            self._proof_refresh_cancel.pop(cascade_id, None)
            await self.coordinator.async_request_refresh()

        self._proof_refresh_cancel[cascade_id] = async_call_later(
            hass, seconds, refresh
        )

    def _power_proven(self, cascade_id: str, now: datetime) -> bool | None:
        topology = self._topology(cascade_id)
        state = self._state(cascade_id)
        source = state.get("source")
        if topology is None or not source:
            return False
        source_data = next(
            data for load_id, data in topology["members"] if load_id == source
        )
        proof = self._proof.setdefault(cascade_id, {"started": now})
        timeout = float(source_data.get(CONF_LOAD_HANDOVER_TIMEOUT_S, 180))
        remaining = timeout - (elapsed(now, proof["started"])).total_seconds()
        entity_id = source_data.get(CONF_LOAD_OUTPUT_POWER_ENTITY)
        value = self.coordinator._read_power_w(entity_id) if entity_id else None
        entity_state = self.coordinator.hass.states.get(entity_id)
        observed = self._reported_at(entity_state)
        if remaining <= 0:
            return False
        if value is not None and observed is not None and observed >= proof["started"]:
            if "at" not in proof:
                proof.update(at=observed, value=value, last=observed)
            elif observed > proof["last"]:
                proof["last"] = observed
                if elapsed(observed, proof["at"]) >= timedelta(seconds=_PROOF_SECONDS):
                    average = (float(proof["value"]) + value) / 2.0
                    threshold = float(
                        source_data.get(CONF_LOAD_HANDOVER_MIN_POWER_W, 10.0)
                    )
                    return average >= threshold
        else:
            # Missing telemetry breaks the sample pair, never the deadline.
            for key in ("at", "value", "last"):
                proof.pop(key, None)
        self._schedule_proof_refresh(cascade_id, min(_PROOF_SECONDS, remaining))
        return None

    @_control_sequence
    async def _apply_one(
        self,
        cascade_id: str,
        plan: Any,
        load_states: tuple[SurplusLoadState, ...],
        now: datetime,
        safety_reason: str | None = None,
    ) -> None:
        if self._stopping():
            return
        try:
            await self._apply_one_ready(
                cascade_id, plan, load_states, now, safety_reason
            )
        except _ForeignActorOn as err:
            topology = self._topology(cascade_id)
            if topology is not None:
                self._state(cascade_id).pop("last_actor_error", None)
                await self._handle_foreign_override(
                    cascade_id, self._actor_mode(topology, err.entity_id)
                )
        except _AutomationDisabled:
            # The queued disable owns the ordered stop, including any late ON.
            return
        except _LoadUnavailable:
            await self._stop_unavailable_path(cascade_id, now)
        except _PvPlanPermissionPending:
            self._state(cascade_id)["coordinate_reason"] = "pv_plan_evidence_lost"
        except _CoordinatePermissionPending:
            # Preserve confirmed service/dwell and stop extending the old plan.
            self._state(cascade_id)["coordinate_reason"] = "soc_coordinate_hold"
        except _MinimumOffPending:
            # A partially built path must not remain energised while waiting.
            # Already OFF actors are not rewritten and their clocks stay fixed.
            await self.async_safe_off(cascade_id, "minimum off interval")

    def _load_sources_available(
        self, topology: dict[str, Any], root_targets: dict[str, bool] | None = None
    ) -> bool:
        members = topology["members"]
        terminal = topology["terminal"]
        terminal_required = True
        if root_targets is not None:
            # A member's output supplies the next member's input. An upstream
            # witness is required even when only a downstream battery charges.
            terminal_actor = terminal.get(CONF_LOAD_CONTROL_SWITCH)
            terminal_required = bool(
                root_targets.get(
                    terminal_actor or members[-1][1].get(CONF_LOAD_OUTPUT_SWITCH)
                )
            )
            required_count = (
                len(members)
                if terminal_required
                else int(
                    bool(root_targets.get(members[0][1].get(CONF_LOAD_CONTROL_SWITCH)))
                )
            )
            for index, (_, data) in enumerate(members):
                if root_targets.get(data.get(CONF_LOAD_OUTPUT_SWITCH)):
                    required_count = max(required_count, index + 2)
                elif root_targets.get(data.get(CONF_LOAD_CHARGE_ENABLE)):
                    required_count = max(required_count, index + 1)
            members = members[:required_count]
        return (
            not terminal_required or load_sources_available(self.coordinator, terminal)
        ) and all(load_sources_available(self.coordinator, data) for _, data in members)

    def _active_load_sources_available(
        self, cascade_id: str, topology: dict[str, Any]
    ) -> bool:
        state = self._state(cascade_id)
        phase = state.get("phase")
        if phase in ("waking", "waking_socs", "proving", "running") or (
            phase == "waking_members" and state.get("wake_mode") == "aux"
        ):
            return self._load_sources_available(topology)
        # Confirmed actors may still belong to an older path during wake.
        targets = {
            **state.get("wake_root_targets", {}),
            **{actor: True for actor, on in state["claims"].items() if on},
        }
        return self._load_sources_available(topology, targets)

    async def _stop_unavailable_path(self, cascade_id: str, now: datetime) -> None:
        state = self._state(cascade_id)
        if state.get("phase") in (*_TRANSIENT_PHASES, "running", "root") or any(
            state["claims"].values()
        ):
            await self.async_safety_off(cascade_id, "load unavailable", now)

    @_control_sequence
    async def async_stop_if_unavailable(self, cascade_id: str) -> None:
        """Recheck a witness event under the same lock as the wake sequence."""
        async with self._locks.setdefault(cascade_id, asyncio.Lock()):
            self._check_control_generation(cascade_id)
            state = self._state(cascade_id)
            if (
                self._stopping()
                or not state["enabled"]
                or state.get("hands_off")
                or state.get("fault")
                or self.member_control_released(cascade_id)
                or state.get("restart_reconcile_pending")
            ):
                return
            topology = self._topology(cascade_id)
            if topology is None or self._active_load_sources_available(
                cascade_id, topology
            ):
                return
            foreign = self._foreign_override(cascade_id, topology)
            if foreign is not None:
                await self._handle_foreign_override(cascade_id, foreign)
                return
            await self._stop_unavailable_path(cascade_id, dt_util.now())

    async def _apply_one_ready(
        self,
        cascade_id: str,
        plan: Any,
        load_states: tuple[SurplusLoadState, ...],
        now: datetime,
        safety_reason: str | None = None,
    ) -> None:
        state = self._state(cascade_id)
        day = now.date().isoformat()
        if state.get("aux_energy_day") != day:
            state["aux_energy_day"] = day
            state["aux_today_wh"] = 0.0
            self._aux_tick.pop(cascade_id, None)
        # Disabled and Shared-hands-off cascades no longer own their actors.
        # Check that before rollover/topology maintenance, otherwise a later
        # local-day refresh could unexpectedly undo a manual operator change.
        # A fault remains latched until reset, but a successful fault-triggered
        # Safe-OFF releases actor ownership for manual troubleshooting.
        if self.member_control_released(cascade_id):
            await self.async_safe_off(cascade_id, "member control released")
            return
        if state.get("fault"):
            if not state.get("fault_safe_off_complete"):
                await self.async_safe_off(cascade_id, "cascade fault")
            return
        if (
            state.get("terminal_test_restore")
            or state.get("terminal_test_safety_pending")
            or state.get("terminal_handover_save_pending")
        ):
            await self._recover_terminal_test_locked(
                cascade_id, self._topology(cascade_id)
            )
            return
        if not state["enabled"] or state.get("hands_off"):
            return
        if safety_reason is not None:
            await self.async_safety_off(cascade_id, safety_reason, now)
            return
        if state.get("restart_reconcile_pending") or state.get(
            "restart_safe_off_pending"
        ):
            topology = self._topology(cascade_id)
            if topology is None:
                await self.async_safe_off(cascade_id, "invalid restart topology")
                return
            if await self._reconcile_after_restart(cascade_id, topology, plan, now):
                return
        active_episode_phases = (
            "running",
            "proving",
            "waking",
            "waking_members",
        )
        prior_episode = bool(
            state.get("episode_day") and state.get("episode_day") != day
        )
        if (
            prior_episode
            and state.get("phase") not in active_episode_phases
            and not state.get("recovery_pending")
        ):
            # Live 2026-09-02: the Bad cascade was manually enabled from
            # Safe-OFF with yesterday's completed Aux marker still present.
            # The first Root pass changed idle -> waking_members; every later
            # refresh then mistook that new wake for a midnight-crossing old
            # episode, switched Root OFF/ON and moved its deadline forever.
            # Retire a completed prior-day marker before starting any new-day
            # transition.  A same-day marker deliberately remains intact so
            # an OFF -> ON toggle cannot buy a second Aux episode.
            state["episode_day"] = None
            self.coordinator._save_persistent_state()
            prior_episode = False
        if prior_episode and state.get("phase") in active_episode_phases:
            pending = bool(state.get("recovery_pending"))
            await self.async_safe_off(cascade_id, "local day rollover")
            if state.get("phase") != "fault":
                # Export-backed discharge may legitimately cross midnight.
                # Preserve its recovery contract and prevent a second Aux
                # episode until the members have reached 50 % again.
                state["episode_day"] = day if pending else None
                if pending:
                    state["phase"] = "recovering"
                self.coordinator._save_persistent_state()
        if state.get("retry_day") != day:
            state["retry_used"] = False
            state["retry_at"] = None
            state["retry_day"] = day
        topology = self._topology(cascade_id)
        if topology is None:
            await self.async_safe_off(cascade_id, "invalid topology")
            return
        for key, intent in tuple(self._actor_starts.items()):
            owner, actor = key
            if owner != cascade_id or intent.expires is None:
                continue
            if intent.generation != state.get(
                "control_generation", 0
            ) or actor not in self._off_order(topology):
                self._actor_starts.pop(key)
            elif not await self._stop_revoked_actor(key, intent):
                return
        self._adopt_shared_safe_off(cascade_id, topology, plan)
        foreign_mode = self._foreign_override(cascade_id, topology)
        if foreign_mode is not None:
            await self._handle_foreign_override(cascade_id, foreign_mode)
            return
        if not self._active_load_sources_available(cascade_id, topology):
            await self._stop_unavailable_path(cascade_id, now)
            return
        by_id = {item.load_id: item for item in load_states}
        if state.get("recovery_pending"):
            # A stopped episode can remain in ``recovering`` across midnight.
            # Carrying the old episode day into the Core would make it eligible
            # for another Aux start before the promised refill has completed.
            if state.get("episode_day") != day:
                state["episode_day"] = day
            still_pending = []
            for load_id, data in topology["members"]:
                member_state = by_id.get(load_id)
                recovery = float(data.get(CONF_LOAD_RECOVERY_SOC, 50.0))
                if (
                    member_state is None
                    or member_state.soc_source != "live"
                    or member_state.soc_percent is None
                    or member_state.soc_percent < recovery
                ):
                    still_pending.append(load_id)
            state["recovery_pending"] = still_pending
            if not still_pending:
                # Clearing a fulfilled recovery obligation is not an OFF
                # transition. In particular, proof may record future recovery
                # needs while today's sources are still above 50 %. Preserve
                # their running/wake state instead of starting a second wake.
                if state.get("phase") not in active_episode_phases:
                    state["phase"] = "complete"
                state["recovery_deadline"] = None
                ir.async_delete_issue(
                    self.coordinator.hass,
                    DOMAIN,
                    f"cascade_recovery_{self.coordinator.entry.entry_id}_{cascade_id}",
                )
            elif (
                deadline := self._recovery_deadline(state, plan)
            ) is not None and now > deadline:
                ir.async_create_issue(
                    self.coordinator.hass,
                    DOMAIN,
                    f"cascade_recovery_{self.coordinator.entry.entry_id}_{cascade_id}",
                    is_fixable=False,
                    severity=ir.IssueSeverity.WARNING,
                    translation_key="cascade_recovery_missed",
                )
        if any(
            not self.coordinator.load_bm_enabled(load_id)
            for load_id, _data in topology["members"]
        ) or not self.coordinator.load_bm_enabled(topology["terminal_id"]):
            await self.async_safe_off(cascade_id, "member automation disabled")
            return
        aux_segments = [
            segment
            for flow in plan.flows[:1]
            for segment in flow.segments
            if segment.source == "aux" and segment.start_offset_h <= 1e-9
        ]
        desired_source = aux_segments[0].source_load_id if aux_segments else None
        if state.get("phase") == "waking_members":
            mode = state.get("wake_mode")
            # Every accepted member wake is one bounded, atomic electrical
            # transition.  Rolling plans are advisory while its sleeping
            # member has not published: Aux continues to its proof boundary;
            # Root continues only to the next member-publication boundary and
            # then honours a still-withdrawn plan via Safe-OFF.  Global
            # safety, disabled members and manual ownership were handled
            # above and may still interrupt immediately.
            if mode in ("aux", "root") and await self._continue_member_wake(
                cascade_id, topology, plan, now
            ):
                return
            if mode == "root":
                await self._fault(cascade_id, "root_transition_failed")
            else:
                if state["retry_used"]:
                    await self._fault(cascade_id, "wake_failed_after_retry")
                else:
                    state["retry_used"] = True
                    state["retry_at"] = (instant(now) + _RETRY_DELAY).isoformat()
            await self.async_safe_off(cascade_id, "member wake failure")
            self.coordinator._save_persistent_state()
            return
        if state.get("phase") == "proving":
            proven = self._power_proven(cascade_id, now)
            if proven is True:
                if cancel := self._proof_refresh_cancel.pop(cascade_id, None):
                    cancel()
                state["phase"] = "running"
                state["episode_day"] = day
                state["recovery_pending"] = [
                    load_id
                    for member_index, (load_id, data) in enumerate(topology["members"])
                    if (
                        (member_state := by_id.get(load_id)) is None
                        or member_state.soc_source != "live"
                        or member_state.soc_percent is None
                        or member_state.soc_percent
                        < float(data.get(CONF_LOAD_RECOVERY_SOC, 50.0))
                        or any(
                            member_index < len(flow.member_flows)
                            and flow.member_flows[member_index].soc_end_percent
                            < float(data.get(CONF_LOAD_RECOVERY_SOC, 50.0))
                            for flow in plan.flows
                        )
                    )
                ]
                state["recovery_deadline"] = (
                    plan.recovery_deadline.isoformat()
                    if state["recovery_pending"] and plan.recovery_deadline
                    else None
                )
                state["retry_used"] = False
                state["retry_at"] = None
                self.coordinator._save_persistent_state()
            elif proven is False:
                await self._fault(cascade_id, "source_power_proof_failed")
                await self.async_safe_off(cascade_id, "power proof failed")
            return

        if state.get("phase") == "running":
            if desired_source is None:
                # A freshly replanned slot can withdraw Aux immediately (for
                # example after the load was satisfied during the wake/proof
                # window).  `running` describes the old physical episode and
                # must never keep that path energised without a matching new
                # segment.
                if plan.flows and plan.flows[0].root_input_wh > 0.0:
                    # Root can take over a still-needed load without creating
                    # a new minimum OFF interval for the whole output chain.
                    if not await self._apply_root(cascade_id, plan, now):
                        await self._fault(cascade_id, "root_transition_failed")
                        await self.async_safe_off(cascade_id, "Root transition")
                    return
                pending = bool(state.get("recovery_pending"))
                await self.async_safe_off(cascade_id, "Aux plan withdrawn")
                if state.get("phase") != "fault":
                    state["phase"] = "recovering" if pending else "complete"
                    self.coordinator._save_persistent_state()
                return
            source = state.get("source")
            source_state = next(
                (item for item in load_states if item.load_id == source), None
            )
            source_data = next(
                data for load_id, data in topology["members"] if load_id == source
            )
            floor = float(source_data.get(CONF_LOAD_DISCHARGE_FLOOR_SOC, 20.0))
            planned_source = next(
                (
                    member_flow
                    for flow in plan.flows[:1]
                    for member_flow in flow.member_flows
                    if member_flow.load_id == source
                ),
                None,
            )
            target = max(
                floor,
                min(
                    float(source_data.get(CONF_LOAD_RECOVERY_SOC, 50.0)),
                    planned_source.soc_end_percent
                    if planned_source is not None
                    else float(source_data.get(CONF_LOAD_RECOVERY_SOC, 50.0)),
                ),
            )
            leaf_power_entity = topology["members"][-1][1].get(
                CONF_LOAD_OUTPUT_POWER_ENTITY
            )
            leaf_power = (
                self.coordinator._read_power_w(leaf_power_entity)
                if leaf_power_entity
                else None
            )
            telemetry_missing = (
                source_state is None
                or source_state.soc_source != "live"
                or source_state.soc_percent is None
                or leaf_power is None
            )
            if telemetry_missing:
                since = self._telemetry_unknown_since.setdefault(cascade_id, now)
                self._aux_tick.pop(cascade_id, None)
                if elapsed(now, since) >= timedelta(
                    minutes=10
                ) and await self.async_safe_off(cascade_id, "telemetry unavailable"):
                    state["phase"] = "recovering"
                    state["warning"] = "telemetry_unavailable"
                return
            assert source_state is not None and source_state.soc_percent is not None
            assert leaf_power is not None
            self._telemetry_unknown_since.pop(cascade_id, None)
            previous = self._aux_tick.get(cascade_id)
            if previous is not None:
                elapsed_s = elapsed(now, previous[0]).total_seconds()
                if 0.0 < elapsed_s <= 600.0:
                    state["aux_today_wh"] += (
                        (previous[1] + leaf_power) / 2.0 * elapsed_s / 3600.0
                    )
            self._aux_tick[cascade_id] = (now, leaf_power)
            if source_state.soc_percent <= target:
                if desired_source and desired_source != source:
                    if not await self._handover(cascade_id, desired_source, now):
                        await self._fault(cascade_id, "handover_failed_at_target")
                        await self.async_safe_off(cascade_id, "handover failure")
                else:
                    pending = bool(state.get("recovery_pending"))
                    if await self.async_safe_off(cascade_id, "source target"):
                        state["phase"] = "recovering" if pending else "complete"
            return

        if desired_source:
            retry_at = state.get("retry_at")
            if retry_at:
                try:
                    if now < datetime.fromisoformat(retry_at):
                        return
                except ValueError:
                    pass
            # A same-day marker is historical evidence, not a one-episode
            # lock. The fresh full-day Core plan is the authorization for each
            # additional Aux episode after an intervening Root/recovery phase.
            if not await self._wake(cascade_id, desired_source, now):
                await self.async_safe_off(cascade_id, "wake failure")
                if not state["retry_used"]:
                    state["retry_used"] = True
                    state["retry_at"] = (instant(now) + _RETRY_DELAY).isoformat()
                else:
                    await self._fault(cascade_id, "wake_failed_after_retry")
                self.coordinator._save_persistent_state()
            return

        if plan.flows and plan.flows[0].root_input_wh > 0.0:
            if not await self._apply_root(cascade_id, plan, now):
                await self._fault(cascade_id, "root_transition_failed")
                await self.async_safe_off(cascade_id, "Root transition")
            return

        # No auxiliary or Root segment now: all physical actors stay safe-off.
        # `complete` and `recovering` are informative terminal phases, not
        # permission to leave the last Aux path powered.  Preserve the phase
        # across the idempotent Safe-OFF operation so the UI can still explain
        # why the chain is idle.
        terminal_phase = state.get("phase")
        await self.async_safe_off(cascade_id, "no active cascade segment")
        if (
            terminal_phase in ("recovering", "complete")
            and state.get("phase") != "fault"
        ):
            state["phase"] = terminal_phase
            self.coordinator._save_persistent_state()

    @_control_sequences
    async def async_apply(
        self,
        config: SystemConfig,
        result: PlanResult,
        load_states: tuple[SurplusLoadState, ...],
        now: datetime,
        safety_reason: str | None = None,
        *,
        pv_plan: tuple[SystemConfig, PlanInputs] | None = None,
    ) -> None:
        if self._stopping():
            return
        generations = {
            cascade.cascade_id: self._state(cascade.cascade_id).get(
                "control_generation", 0
            )
            for cascade in config.cascades
        }
        if safety_reason is not None:
            await self.async_safety_off_active(safety_reason, now)
            return
        await self.async_reconcile_topologies()
        plans = {plan.cascade_id: plan for plan in result.cascade_plans}
        tasks = []
        for cascade in config.cascades:
            plan = plans.get(cascade.cascade_id)
            if plan is None:
                continue
            lock = self._locks.setdefault(cascade.cascade_id, asyncio.Lock())

            async def run_one(
                cid: str = cascade.cascade_id,
                item: Any = plan,
                owned: asyncio.Lock = lock,
            ) -> None:
                token = _CONTROL_GENERATIONS.set(
                    {**(_CONTROL_GENERATIONS.get() or {}), cid: generations[cid]}
                )
                try:
                    async with owned:
                        self._check_control_generation(cid)
                        if self._grid_owned(cid):
                            return
                        cleanup_pending = self._state(cid).get(
                            "terminal_test_cleanup_pending"
                        )
                        await self._apply_one(
                            cid, item, load_states, now, safety_reason=safety_reason
                        )
                    if cleanup_pending:
                        await self._retry_terminal_test_cleanup(cid)
                finally:
                    _CONTROL_GENERATIONS.reset(token)

            tasks.append(run_one())
        if tasks:
            await asyncio.gather(*tasks)

    @staticmethod
    def _activity_intervals(
        cascade: Any, plan: Any, slots: tuple[HourSlot, ...]
    ) -> list[dict[str, Any]]:
        """Expose model intervals, never infer switching times from rounded Wh."""
        intervals: list[dict[str, Any]] = []
        if plan is None:
            return intervals
        ids = [member.load_id for member in cascade.members]
        for slot, flow in zip(slots, plan.flows, strict=False):

            def add(
                kind: str,
                load_id: str,
                offset: float,
                duration: float,
                exact: bool = True,
                slot: HourSlot = slot,
            ) -> None:
                start = max(0.0, offset)
                end = min(slot.duration, offset + duration)
                if end > start:
                    intervals.append(
                        {
                            "kind": kind,
                            "load_id": load_id,
                            "start": (slot.start + timedelta(hours=start)).isoformat(),
                            "end": (slot.start + timedelta(hours=end)).isoformat(),
                            "exact": exact,
                        }
                    )

            for member_flow in flow.member_flows:
                if member_flow.own_charge_input_wh <= 0:
                    continue
                duration = member_flow.charge_hours
                add(
                    "charge",
                    member_flow.load_id,
                    0.0,
                    slot.duration if duration is None else duration,
                    duration is not None,
                )
                for load_id in ids[: ids.index(member_flow.load_id)]:
                    add(
                        "output",
                        load_id,
                        0.0,
                        slot.duration if duration is None else duration,
                        duration is not None,
                    )
            for segment in flow.segments:
                offset, duration = segment.start_offset_h, segment.run_hours
                if segment.transition_hours > 0:
                    add(
                        "transition",
                        segment.source_load_id,
                        offset,
                        segment.transition_hours,
                    )
                if segment.terminal_energy_wh <= 0:
                    continue
                add("terminal", cascade.terminal_load_id, offset, duration)
                first = 0
                if segment.source == "aux":
                    add("discharge", segment.source_load_id, offset, duration)
                    first = ids.index(segment.source_load_id)
                for load_id in ids[first:]:
                    add("output", load_id, offset, duration)
        return intervals

    @staticmethod
    def _chart_slots(
        cascade: Any, plan: Any, slots: tuple[HourSlot, ...], config: SystemConfig
    ) -> tuple[list[tuple[HourSlot, Any]], bool]:
        """Split display flows at model events without changing the executable plan.

        F-CASCADE-CARD: slot-average SOC used to fall before the Aux bar began.
        Integrate unrounded stored/withdrawn Wh only during their model windows;
        keep the original slot endpoints and energy totals authoritative.
        """
        pairs = list(zip(slots, plan.flows, strict=False)) if plan else []
        capacities = {load.load_id: load.capacity_wh for load in config.loads}
        if any(
            (item.own_charge_input_wh > 0 and not item.charge_hours)
            or (
                item.battery_discharge_wh > 0
                and not any(
                    segment.source == "aux"
                    and segment.source_load_id == item.load_id
                    and segment.terminal_energy_wh > 0
                    and segment.run_hours > 0
                    for segment in flow.segments
                )
            )
            for _, flow in pairs
            for item in flow.member_flows
        ):
            return pairs, False
        refined: list[tuple[HourSlot, Any]] = []
        for slot, flow in pairs:
            boundaries = {0.0, slot.duration}
            for item in flow.member_flows:
                if item.own_charge_input_wh > 0:
                    boundaries.add(min(slot.duration, item.charge_hours))
            for segment in flow.segments:
                boundaries.update(
                    (segment.start_offset_h, segment.start_offset_h + segment.run_hours)
                )
            times = sorted(t for t in boundaries if 0 <= t <= slot.duration)
            pieces = []
            root_weights = []
            for start, end in zip(times, times[1:], strict=False):
                duration = end - start
                segments = tuple(
                    replace(
                        segment,
                        start_offset_h=0.0,
                        run_hours=duration,
                        terminal_energy_wh=segment.terminal_energy_wh
                        * duration
                        / segment.run_hours,
                        transition_hours=duration if segment.transition_hours else 0.0,
                    )
                    for segment in flow.segments
                    if segment.start_offset_h <= start
                    and segment.start_offset_h + segment.run_hours >= end
                    and segment.run_hours > 0
                )
                member_flows = []
                for item in flow.member_flows:
                    charge_h = item.charge_hours or 0.0
                    own_segments = [
                        segment
                        for segment in flow.segments
                        if segment.source == "aux"
                        and segment.source_load_id == item.load_id
                        and segment.terminal_energy_wh > 0
                    ]
                    discharge_h = sum(segment.run_hours for segment in own_segments)

                    def energy_at(
                        time,
                        item=item,
                        charge_h=charge_h,
                        own_segments=own_segments,
                        discharge_h=discharge_h,
                    ):
                        charged = (
                            item.battery_charge_wh * min(time / charge_h, 1.0)
                            if charge_h
                            else 0.0
                        )
                        withdrawn = (
                            item.battery_discharge_wh
                            * sum(
                                max(
                                    0.0,
                                    min(
                                        time - segment.start_offset_h, segment.run_hours
                                    ),
                                )
                                for segment in own_segments
                            )
                            / discharge_h
                            if discharge_h
                            else 0.0
                        )
                        return charged, withdrawn

                    charged_start, drawn_start = energy_at(start)
                    charged_end, drawn_end = energy_at(end)
                    capacity = capacities[item.load_id]
                    member_flows.append(
                        replace(
                            item,
                            own_charge_input_wh=item.own_charge_input_wh
                            * duration
                            / charge_h
                            if charge_h and start < charge_h
                            else 0.0,
                            battery_charge_wh=charged_end - charged_start,
                            battery_discharge_wh=drawn_end - drawn_start,
                            soc_start_percent=item.soc_start_percent
                            if start == 0
                            else item.soc_start_percent
                            + 100 * (charged_start - drawn_start) / capacity,
                            soc_end_percent=item.soc_end_percent
                            if end == slot.duration
                            else item.soc_start_percent
                            + 100 * (charged_end - drawn_end) / capacity,
                            charge_hours=duration
                            if charge_h and start < charge_h
                            else 0.0,
                        )
                    )
                terminal_root = sum(
                    s.terminal_energy_wh for s in segments if s.source != "aux"
                )
                root_weight = (
                    sum(item.own_charge_input_wh for item in member_flows)
                    + terminal_root
                )
                # Root supplies each upstream output only as long as a downstream
                # charge or Root terminal interval needs it (same as the planner).
                charging = {
                    item.load_id
                    for item in member_flows
                    if item.own_charge_input_wh > 0
                }
                for index, member in enumerate(cascade.members):
                    if terminal_root > 0 or any(
                        m.load_id in charging for m in cascade.members[index + 1 :]
                    ):
                        root_weight += member.output_overhead_w * duration
                root_weights.append(root_weight)
                pieces.append(
                    (
                        replace(
                            slot,
                            start=slot.start + timedelta(hours=start),
                            duration=duration,
                        ),
                        replace(
                            flow, member_flows=tuple(member_flows), segments=segments
                        ),
                    )
                )
            weight_sum = sum(root_weights)
            if flow.root_input_wh > 0 and weight_sum == 0:
                # Old payload fixtures/plans can lack the timing of Root energy.
                return pairs, False
            refined.extend(
                (
                    piece_slot,
                    replace(
                        piece_flow,
                        root_input_wh=flow.root_input_wh * weight / weight_sum
                        if weight_sum
                        else 0.0,
                    ),
                )
                for (piece_slot, piece_flow), weight in zip(
                    pieces, root_weights, strict=True
                )
            )
        return refined, True

    def _schedule_payload(
        self,
        cascade: Any,
        plan: Any,
        slots: tuple[HourSlot, ...],
        *,
        chart_pairs: list[tuple[HourSlot, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        """Publish one inspectable timeline block per occupied cascade slot."""
        if plan is None:
            return []
        subentries = self.coordinator.entry.subentries
        terminal = subentries.get(cascade.terminal_load_id)
        terminal_name = (
            terminal.title if terminal is not None else cascade.terminal_load_id
        )
        member_names = {
            member.load_id: (
                subentries[member.load_id].title
                if member.load_id in subentries
                else member.load_id
            )
            for member in cascade.members
        }
        member_indexes = {
            member.load_id: index for index, member in enumerate(cascade.members)
        }
        schedule: list[dict[str, Any]] = []
        precision = 6 if chart_pairs is not None else 1
        for slot, flow in (
            chart_pairs
            if chart_pairs is not None
            else zip(slots, plan.flows, strict=False)
        ):
            activities: list[dict[str, Any]] = []
            for member_flow in flow.member_flows:
                charge_wh = float(member_flow.own_charge_input_wh)
                if charge_wh > 0.0:
                    activities.append(
                        {
                            "kind": "charge",
                            "load_id": member_flow.load_id,
                            "name": member_names.get(
                                member_flow.load_id, member_flow.load_id
                            ),
                            "energy_wh": round(charge_wh, precision),
                            "stored_energy_wh": round(
                                float(member_flow.battery_charge_wh), precision
                            ),
                            "soc_start_percent": round(
                                float(member_flow.soc_start_percent), 1
                            )
                            if member_flow.soc_known
                            else None,
                            "soc_end_percent": round(
                                float(member_flow.soc_end_percent), 1
                            )
                            if member_flow.soc_known
                            else None,
                            "source": "root",
                        }
                    )
                discharge_wh = float(member_flow.battery_discharge_wh)
                if discharge_wh > 0.0:
                    activities.append(
                        {
                            "kind": "discharge",
                            "load_id": member_flow.load_id,
                            "name": member_names.get(
                                member_flow.load_id, member_flow.load_id
                            ),
                            "energy_wh": round(discharge_wh, precision),
                            "soc_start_percent": round(
                                float(member_flow.soc_start_percent), 1
                            )
                            if member_flow.soc_known
                            else None,
                            "soc_end_percent": round(
                                float(member_flow.soc_end_percent), 1
                            )
                            if member_flow.soc_known
                            else None,
                            "source": "aux",
                        }
                    )
            for segment in flow.segments:
                terminal_wh = float(segment.terminal_energy_wh)
                transition_h = float(getattr(segment, "transition_hours", 0.0))
                if transition_h > 0.0:
                    activities.append(
                        {
                            "kind": "transition",
                            "source": "aux",
                            "source_load_id": segment.source_load_id,
                            "minutes": round(transition_h * 60.0, 1),
                        }
                    )
                if terminal_wh <= 0.0:
                    continue
                source = "aux" if segment.source == "aux" else "root"
                source_entry = (
                    subentries.get(segment.source_load_id)
                    if segment.source_load_id
                    else None
                )
                activities.append(
                    {
                        "kind": "terminal",
                        "load_id": cascade.terminal_load_id,
                        "name": terminal_name,
                        "energy_wh": round(terminal_wh, precision),
                        "source": source,
                        "source_load_id": segment.source_load_id,
                        "source_name": (
                            source_entry.title if source_entry is not None else None
                        ),
                    }
                )
            if not activities and float(flow.root_input_wh) <= 0.0:
                continue
            sources = list(
                dict.fromkeys(
                    item["source"]
                    for item in activities
                    if item["kind"] in ("charge", "discharge", "terminal")
                )
            )

            # Publish the planned AC-output path explicitly.  The frontend
            # must not have to reconstruct electrical topology from energy
            # totals: Root terminal service needs every output, charging a
            # deeper member needs its upstream outputs, and an Aux source
            # needs its own plus every downstream output.
            active_output_indexes: set[int] = set()
            output_sources: dict[int, set[str]] = {}

            def mark_outputs(
                indexes: range,
                source: str,
                active_indexes: set[int] = active_output_indexes,
                sources_by_index: dict[int, set[str]] = output_sources,
            ) -> None:
                for index in indexes:
                    active_indexes.add(index)
                    sources_by_index.setdefault(index, set()).add(source)

            for activity in activities:
                if activity["kind"] == "charge":
                    member_index = member_indexes.get(activity["load_id"])
                    if member_index is not None:
                        mark_outputs(range(member_index), "root")
                elif activity["kind"] == "terminal":
                    if activity["source"] == "root":
                        mark_outputs(range(len(cascade.members)), "root")
                    else:
                        source_index = member_indexes.get(activity["source_load_id"])
                        if source_index is not None:
                            mark_outputs(
                                range(source_index, len(cascade.members)), "aux"
                            )
            for index in sorted(active_output_indexes):
                member = cascade.members[index]
                activities.append(
                    {
                        "kind": "output",
                        "load_id": member.load_id,
                        "name": member_names[member.load_id],
                        "sources": sorted(output_sources[index]),
                    }
                )
            schedule.append(
                {
                    "start": slot.start.isoformat(),
                    "end": (slot.start + timedelta(hours=slot.duration)).isoformat(),
                    "root_input_wh": round(float(flow.root_input_wh), precision),
                    "terminal_energy_wh": round(
                        sum(
                            float(segment.terminal_energy_wh)
                            for segment in flow.segments
                        ),
                        1,
                    ),
                    "transition_minutes": round(
                        sum(
                            float(getattr(segment, "transition_hours", 0.0))
                            for segment in flow.segments
                        )
                        * 60.0,
                        1,
                    ),
                    "sources": sources,
                    "activities": activities,
                }
            )
        return schedule

    @staticmethod
    def _root_per_day_kwh(
        plan: Any,
        slots: tuple[HourSlot, ...],
    ) -> dict[str, Any]:
        """Split a cascade's Root-boundary plan like an ordinary load lane."""
        by_day: dict[str, float] = {}
        order: list[str] = []
        if plan is not None:
            for slot, flow in zip(slots, plan.flows, strict=False):
                root_wh = max(0.0, float(flow.root_input_wh))
                if root_wh <= 0.0:
                    continue
                day = slot.start.date().isoformat()
                if day not in by_day:
                    by_day[day] = 0.0
                    order.append(day)
                by_day[day] += root_wh
        daily = [{"date": day, "kwh": round(by_day[day] / 1000.0, 3)} for day in order]
        by_date = {item["date"]: item["kwh"] for item in daily}
        anchor = slots[0].start.date() if slots else None
        today = anchor.isoformat() if anchor is not None else None
        tomorrow = (
            (anchor + timedelta(days=1)).isoformat() if anchor is not None else None
        )
        return {
            "today_kwh": by_date.get(today, 0.0),
            "tomorrow_kwh": by_date.get(tomorrow, 0.0),
            "daily": daily,
        }

    def payload(
        self,
        result: PlanResult,
        config: SystemConfig,
        slots: tuple[HourSlot, ...] = (),
    ) -> dict[str, Any]:
        plans = {plan.cascade_id: plan for plan in result.cascade_plans}
        payload: dict[str, Any] = {}
        for cascade in config.cascades:
            plan = plans.get(cascade.cascade_id)
            state = self._state(cascade.cascade_id)
            # Keep aggregate SOC visible for diagnosis, but never advertise
            # executable energy or schedule blocks while automation is OFF or
            # after a hard fault/hands-off. The following refresh also removes
            # these loads from the global trajectory through
            # ``planning_blocked_load_ids``; this immediate payload gate closes
            # the UI seam in the disabling/faulting refresh itself.
            effective_plan = (
                plan
                if state.get("enabled")
                and not state.get("fault")
                and not state.get("hands_off")
                else None
            )
            chart_pairs, chart_exact = self._chart_slots(
                cascade, effective_plan, slots, config
            )
            root_per_day = self._root_per_day_kwh(effective_plan, slots)
            topology = self._topology(cascade.cascade_id)
            actors: list[str] = []
            if topology is not None:
                for _load_id, values in topology["members"]:
                    actors.extend(
                        values.get(key)
                        for key in (
                            CONF_LOAD_CONTROL_SWITCH,
                            CONF_LOAD_CHARGE_ENABLE,
                            CONF_LOAD_OUTPUT_SWITCH,
                        )
                        if values.get(key)
                    )
                terminal_actor = topology["terminal"].get(CONF_LOAD_CONTROL_SWITCH)
                if terminal_actor:
                    actors.append(terminal_actor)
            assumed_state_actors = [
                entity_id
                for entity_id in actors
                if (actor_state := self.coordinator.hass.states.get(entity_id))
                is not None
                and actor_state.attributes.get("assumed_state")
            ]
            member_details = []

            def entity_refs(load_id):
                entry = self.coordinator.entry.subentries.get(load_id)
                data = entry.data if entry is not None else {}
                return {
                    "soc": data.get(CONF_LOAD_SOC_ENTITY),
                    "charge": data.get(CONF_LOAD_POWER_ENTITY),
                    "output": data.get(CONF_LOAD_OUTPUT_POWER_ENTITY),
                    "terminal": data.get(CONF_LOAD_POWER_ENTITY),
                }

            for member_index, member in enumerate(cascade.members):
                current_soc = None
                if plan and plan.flows:
                    first_members = plan.flows[0].member_flows
                    if (
                        member_index < len(first_members)
                        and first_members[member_index].soc_known
                    ):
                        current_soc = round(
                            float(first_members[member_index].soc_start_percent), 1
                        )
                soc_forecast = []
                if effective_plan:
                    for slot_index, (slot, flow) in enumerate(chart_pairs):
                        if member_index >= len(flow.member_flows):
                            continue
                        member_flow = flow.member_flows[member_index]
                        if not member_flow.soc_known:
                            continue
                        if slot_index == 0:
                            soc_forecast.append(
                                {
                                    "t": slot.start.isoformat(),
                                    "soc": round(
                                        float(member_flow.soc_start_percent), 1
                                    ),
                                }
                            )
                        soc_forecast.append(
                            {
                                "t": (
                                    slot.start + timedelta(hours=slot.duration)
                                ).isoformat(),
                                "soc": round(float(member_flow.soc_end_percent), 1),
                            }
                        )
                member_details.append(
                    {
                        "load_id": member.load_id,
                        "name": (
                            self.coordinator.entry.subentries[member.load_id].title
                            if member.load_id in self.coordinator.entry.subentries
                            else member.load_id
                        ),
                        "soc_percent": current_soc,
                        "history_entities": entity_refs(member.load_id),
                        "target_soc_percent": member.recovery_soc_percent,
                        "soc_forecast": soc_forecast,
                    }
                )
            payload[cascade.cascade_id] = {
                "name": self.coordinator.entry.subentries[cascade.cascade_id].title,
                "enabled": bool(state["enabled"]),
                "phase": state["phase"],
                "source": state["source"],
                "source_name": (
                    self.coordinator.entry.subentries[state["source"]].title
                    if state.get("source")
                    and state["source"] in self.coordinator.entry.subentries
                    else None
                ),
                "fault": state["fault"],
                "fault_detail": state.get("fault_detail"),
                "off_recovery": deepcopy(state.get("off_recovery")),
                "actor_recovery": deepcopy(state.get("actor_recovery")),
                "warning": state.get("warning"),
                "hands_off": bool(state["hands_off"]),
                "activation_blocked_reason": state.get("activation_blocked_reason"),
                "activation_blocked_actors": list(
                    state.get("activation_blocked_actors", [])
                ),
                "restart_reconcile_pending": bool(
                    state.get("restart_reconcile_pending")
                    or state.get("restart_safe_off_pending")
                ),
                "restart_reconcile_actors": list(
                    state.get("restart_reconcile_actors", [])
                ),
                "assumed_state_actors": assumed_state_actors,
                "retry_at": state["retry_at"],
                # Keep an in-flight wake inspectable from the Root
                # recommendation/diagnostics.  The 2026-09-01 incident could
                # otherwise only be reconstructed from service-call events.
                "wake_mode": state.get("wake_mode"),
                "wake_member_index": state.get("wake_member_index"),
                "wake_baseline_at": state.get("wake_telemetry_reported_at")
                or state.get("wake_soc_reported_at"),
                "wake_deadline": state.get("wake_deadline"),
                "wake_evidence_entity": state.get("wake_evidence_entity"),
                "wake_evidence_at": state.get("wake_evidence_at"),
                "wake_actor_entity": state.get("wake_actor_entity"),
                "wake_actor_deadline": state.get("wake_actor_deadline"),
                "wake_actor_attempts": state.get("wake_actor_attempts"),
                "wake_actor_last_error": state.get("wake_actor_last_error"),
                "terminal_test": deepcopy(state.get("terminal_test")),
                "aggregate_soc_percent": plan.aggregate_soc_percent if plan else None,
                "aggregate_soc_stale": plan.aggregate_soc_stale if plan else False,
                "planned_root_energy_kwh": (
                    round(effective_plan.planned_root_energy_wh / 1000.0, 3)
                    if effective_plan
                    else 0.0
                ),
                # Same heute/morgen contract as an ordinary load, but strictly
                # at the cascade's external Root boundary.  Internal charge
                # and Aux energy must never be added a second time.
                **root_per_day,
                "planned_aux_energy_kwh": (
                    round(effective_plan.planned_aux_energy_wh / 1000.0, 3)
                    if effective_plan
                    else 0.0
                ),
                "actual_aux_energy_kwh": round(
                    float(state.get("aux_today_wh", 0.0)) / 1000.0, 3
                ),
                "recovery_deadline": (
                    deadline.isoformat()
                    if (deadline := self._recovery_deadline(state, effective_plan))
                    else None
                ),
                "members": [member.load_id for member in cascade.members],
                "member_details": member_details,
                "terminal_history_entity": entity_refs(cascade.terminal_load_id)[
                    "terminal"
                ],
                "root_history_entity": entity_refs(cascade.members[0].load_id)["charge"]
                if cascade.members
                else None,
                "chart_schedule": self._schedule_payload(
                    cascade, effective_plan, slots, chart_pairs=chart_pairs
                ),
                "chart_resolution": "activity" if chart_exact else "slot",
                "activity_intervals": self._activity_intervals(
                    cascade, effective_plan, slots
                ),
                "terminal_load_id": cascade.terminal_load_id,
                "terminal_name": (
                    self.coordinator.entry.subentries[cascade.terminal_load_id].title
                    if cascade.terminal_load_id in self.coordinator.entry.subentries
                    else cascade.terminal_load_id
                ),
                # F-CASCADE-STORAGE: normal load lanes are intentionally
                # suppressed while the cascade owns them.  This dedicated
                # timeline preserves the per-slot plan instead of leaving the
                # operator with horizon totals only.
                "schedule": self._schedule_payload(cascade, effective_plan, slots),
            }
        return payload
