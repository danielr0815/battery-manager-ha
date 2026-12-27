# Architecture & developer onboarding

[Active decisions and code symbols](anforderungen/entscheidungen.md) · [Trace a rule or test](anforderungen/nachweise.md) · [Review of 0.80.0](REVIEW_0.80.0.md)

> Start here if you want to work on the code. This is the map; the other docs in
> `docs/` are the detailed design records for individual subsystems.
>
> **0.79.0, 2026-12-26** · [Design and acceptance criteria](F-079.md) ·
> [CURRENT_CONTRACTS.md](CURRENT_CONTRACTS.md). Historical design records explain
> why rules exist; they do not override the current contracts.


Battery Manager plans hourly energy flows for an AC-coupled PV + battery system
and turns the plan into switching recommendations (and, for the grid-support
PSUs, direct switching). The solar plan runs locally on the ~5-minute Home Assistant
update cycle.

[One-shot grid charging](F-GRID-CHARGE.md) has an independent HA clock and
state listeners. `grid_charge.GridCharge` serializes service changes and
recovery. `grid_inputs` supplies measured headroom and prices to
`core.grid_charge.schedule`. `grid_control.ChargeControl` uses the existing
feed-in lock for the ESS helper. `grid_storage` keeps a durable stop journal
and delegates physical dispatch to the load and cascade owners. Neither a
saved order nor a price forecast constitutes permission to switch.

Aktuelle Erweiterung: [Hausversorgung, Rückladepflichten und Speicherziele](F-HOUSE-RECHARGE-STORAGE.md)
(0.63.0). Sie beschreibt die zusätzliche Budgetzertifizierung, allgemeine
Speicher-Recovery und die getrennte Eingangs-Schalthoheit.

[Deutscher Architektur- und Betriebsleitfaden (v0.79.0)](BATTERY_MANAGER_GUIDE.md)
mit Reservepolitik, Quellensteuerung, Messanforderungen und Diagnosewegen.
Historische Befunde und lokale Aufbewahrung: [Untersuchungsindex](investigations/README.md).

## The one big idea: a pure core behind a Home Assistant shell

The code is split into two layers, and keeping them separate is the single most
important design rule.

- **`custom_components/battery_manager/core/`** — the **pure planner**. It has
  **no Home Assistant imports and no side effects**: you pass frozen dataclasses
  in and get frozen dataclasses out. This is where the physics and the
  optimization live. It runs on any Python interpreter, which is why its tests
  run on Windows without Home Assistant installed.
- **Everything else in `custom_components/battery_manager/`** — the **Home
  Assistant layer**. It reads entity states, calls the core, actuates switches,
  learns the consumption profile, exposes entities, and serves the dashboard
  card. This is where async, I/O, and all the messy real-world state machines
  live.

If you find yourself importing `homeassistant` into `core/`, stop — that logic
belongs in the HA layer.

## Code map

### Pure core (`core/`)

| File | Role |
|---|---|
| `model.py` | All frozen dataclasses, including cascade topology/runtime/flow contracts. The data contract between the layers. |
| `series.py` | Builds the per-hour input series (`build_slots`): the slot grid, PV distribution over the day, base AC/DC load profiles, and appliance-run insertion. |
| `forecast_hours.py` | Reduces raw `wh_period` buckets (15-min or hourly) from the PV forecast entities to a naive-local hour→Wh map (`aggregate_hours`) and computes the per-day residual for uncovered hours (`coverage_and_residual`). |
| `simulate.py` | `step_hour` / `simulate`: the energy-flow simulation of one slot / the whole horizon. The battery charges via the AC→DC charger, discharges via the DC→AC inverter; DC loads and the two-bus support model are settled here. |
| `reserve.py`, `reserve_schedule.py`, `reserve_energy.py`, `reserve_sources.py` | Conservative DC-first reference: full available forecast preparation, nominal DC energy obligation, high-load AC priority, upper-PV export budgets and physical inverse transitions shared with simulation. See `F-RESERVE-LOAD-PRIORITY.md`. |
| `optimize.py` | Planner orchestration: threshold search, feed-in, appliance advisor and support escalation. |
| `allocation.py`, `allocation_candidates.py` | Ordered allocation passes, shared feasibility gate, typed candidate context/results and recovery. |
| `planning_rules.py`, `uncertainty.py`, `policy.py` | Shared pure gates, forecast bands and domain constants; reserve has no reverse optimizer import. |
| `accounting.py` | Shared physical interval accounting for recorder and offline evaluation, including Root/Aux boundaries. |
| `cascade.py` | Pure storage-cascade allocation, joint member SOC flow and target-limited Aux discharge without a same-day recharge requirement. |
| `load_profile.py` | The learning math: cleaning measured load into a residual profile, provisional/retained P50 estimates and mature weighted uncertainty bands (F-PROFILE-CONTINUITY). |
| `voltage_gate.py` | Voltage hysteresis and learned SOC projection for 48 V support; frozen evidence bands are part of the replayable model. |
| `joint_dispatch.py` | Final coupled AC/DC allocation by actual prices within booked reference energy; fixed PV-window physics, at most 32 validations and four retained schedules. See `F-JOINT-MARKET.md`. |
| `source_stability.py` | PSU smoothing of the fully booked conservative reference inside original input/price intervals; the subsequent joint allocation builds validated blocks and has no extra smoothing pass. |
| `power_learning.py` | The per-load planning-power estimator (F-ROBUST-POWER): time-weighted windowed median of the real draw with warm-up, dominance bar and fast-adopt; replaced the former EMA/run-max. |

The HA orchestration delegates load commands to `load_actuation.py`, house supply
transitions to `coordinated_supply.py`, storage serialization to
`runtime_persistence.py`, and daily output projection to `plan_output.py`.
`source_phases.py` retains independently confirmed PSU phases across rolling
plans and reloads; the pure core receives their remaining economic deadlines.
`load_safety.py` reads fresh net import at each load-start boundary and uses
the existing fast timer for stop-only protection and completion of owned input
stops. It allocates no energy and never takes over a cascade or supply actor.
`operation_archive.py` wraps timezone-specific journals in schema 2.
`soc_consistency.py` observes reported SOC against covered battery energy as a
coordinate episode; it never rewrites BMS SOC or capacity. `voltage_gate.py`
binds its diagnostics and current coordinate to runtime permissions. The frozen
`SocCoordinateSnapshot` and `PsuDeliverySnapshot` keep those inputs replayable.
`runtime.py` defines typed entry data; `CascadeExecutionSnapshot` is the public
read-only link between cascade execution and constraint diagnostics.

Frontend source lives in `frontend/`: five card classes, shared math/time,
translations, reports, DOM preservation and styles. `scripts/build_frontend.mjs`
bundles them into the existing integration resource; CI rejects source/bundle drift.

### Home Assistant layer

| File | Role |
|---|---|
| `__init__.py` | Setup/unload/reload, the export services, and serving + registering the dashboard card. |
| `coordinator.py` | Entry lifecycle, input capture, plan and actor authority, timers and dispatch to the modules below. |
| `planning_cycle.py`, `planning.py`, `system_config.py` | Build the immutable configuration, turn a Snapshot into a CyclePlan, supervise executor cancellation and determine the earliest hard boundary. |
| `plan_publication.py`, `load_decision.py` | Prepare the entity payload and resolve candidate loads, active windows and dwell constraints. |
| `actor_dispatch.py`, `load_actuation.py` | Check ownership before dispatch, journal supply changes and reconcile actual feedback. |
| `coordinated_supply.py`, `rail_transfer.py` | Coordinate inverter limits and rail transfer. RailOverlap tracks uninterrupted source permission through the final OFF request. |
| `feedin_control.py`, `feedin_actuation.py` | Calculate and authorize a setpoint, journal it and attribute reports. An outstanding zero remains attached to its original helper. |
| `power_calibration.py` | Reserve a run against its original binding, sample the power, then release or recover the correct actuators. |
| `realized_surplus.py` | Integrate delivered export separately from meter readings. Use UTC for elapsed time and local dates for daily accounts. |
| `runtime_store.py`, `runtime_persistence.py`, `runtime_restore.py` | Verify critical writes, serialize durable state and recover ownership and pending work. |
| `presence_model.py`, `presence.py`, `presence_history.py` | Decide from time and evidence, subscribe to HA, and partition historical intervals. The profile learner owns manual preferences and correction history. |
| `operation_recorder.py`, `operation_archive.py`, `archive_storage.py` | Collect evidence from configured sources, segment and store it separately from fast runtime checkpoints. |
| `downloads.py` | Verify the requesting account and expiry before returning an export through authenticated HA WebSocket. |
| `gate_learning.py`, `voltage_gate.py` | Recent SOC/voltage learning and fresh telemetry adapter. The coordinated supply owner remains the only PSU actor. |
| `soc_consistency.py`, `psu_observation.py` | Bounded publication-level energy/SOC reconciliation and source-generation-bound electrical observations; neither module sends commands or guarantees future PSU delivery. |
| `reserve_runtime.py` | Historical observation reference and reserve-policy migration marker; publishes the core decision without deriving a separate control target. |
| `cascade_manager.py` | Sole actor owner for storage chains: wake, proof, handover, Root return, Safe-OFF and daily state. |
| `config_flow.py` | The config + options flows (sectioned) and all cross-field validators; sub-entry flows for surplus loads and appliances. |
| `history_profile.py` | The consumption learner: fetches recorder LTS, cleans out self-controlled loads, and builds the AC/DC profile + uncertainty bands. |
| `sensor.py`, `binary_sensor.py`, `switch.py`, `entity.py` | The entity platforms + the shared base entity. Device model (HA 2026.8, core PR #175785): one main device per config entry plus one device per subentry (`ensure_devices`, linked `via_device_id`); pre-2026.8 all entities shared the single entry device, which 2026.8.0 broke (registry migration: entry version 2.4 in `__init__.py`). |
| `const.py` | Config keys, defaults (`DEFAULT_CONFIG`), and tuning constants. Effectively the settings reference. |
| `frontend/battery-manager-forecast-card.js` | Checked-in build of the five cards and private download panel. Edit the repository-level `frontend/` sources. |

### Boundaries introduced in 0.79.0

Previously one coordinator update assembled measurements, ran the planner,
selected commands and generated the dashboard payload in one method. The
current cycle captures inputs once and publishes actor authority before
yielding to dispatch. A publication alone cannot authorize an arbitrary
queued command. Shutdown, manual takeover, stale evidence, a changed binding
or an elapsed deadline can still revoke it. An expired permission can stop
an export even when a refresh is waiting for the planning lock.

| Refactoring comparison | Before the extraction | After the extraction |
|---|---:|---:|
| Coordinator lines | 11,732 | 7,929 |
| Serialized refresh | 1,000 | 84 |
| Coordinated supply entry point | 1,420 | 63 |
| 24 V sequence entry point | 323 | 61 |
| Load switching entry point | 383 | 42 |

These counts compare the isolated pre- and post-extraction versions. The
later timer fixes are separate. A 36-scenario comparison reproduced the
same ordered HA calls and simulated device commands. The two traces can
describe the same command and must be compared separately.

The frontend uses `collection.js` to select relevant entities, including
the compatibility path when HA does not supply a registry. Shared number,
time and unit formatting lives in `presentation.js` and `time.js`. CSS
sources are under `frontend/styles/`. A report-only update keeps the
current chart, keyboard focus and the selected period where available.

### Boundaries introduced in 0.80.0

| Boundary | Ownership and data flow |
|---|---|
| Plan authority | The coordinator runs capture, calculation, publication and dispatch serially. Typed rejection records in `plan_health.py` keep the input, phase and times after invalidation. The coordinator revokes the captured authority before queuing a bounded retry in HA. The first actionable transport interval limits validity. Every part of the same captured plan shares its authority identity. Existing independently proven current-day export remains bounded by its own power and deadline. |
| Supply evidence | `dc24_stability.py` reports the status, age and unit of the actual PV, battery and grid channels and reads independent physical feedback. `supply_diagnostics.py` projects simulated deficits onto UTC intervals with the estimate cutoff. `plan_publication.py` selects the operating trajectory and `soc_outlook.py` replaces its deficits when the estimate is withdrawn. |
| Journal restore and retention | The existing background recorder owns start, worker lifetime and the persistence barrier. `archive_codec.py`, `archive_storage.py` and `operation_history.py` validate reconstructed plans, manifest bounds and event structure before adopting a generation. Reuse requires the exact verified plan contents and full per-chunk sequence. After commit the writer supplies the exact evicted sequence IDs so the recorder and the queued snapshot can apply retention without removing later reports. |
| Vacation ownership | `config_flow.py` accepts a one-time request for the configured door contact in automatic mode. `presence.py` persists the request and its consumption or cancellation. The first confirmed edge hands over the still active vacation profile to the existing visit evaluation in `presence_model.py`. |
| Operating quality | `operating_quality.py` consumes events from the coordinator, recorder and presence layer. The pure comparison in `quality_window.py` aggregates coverage, errors and counts in UTC minutes using previously published forecasts. Its small HA Store is separate from the operations archive. `quality_sensor.py` exposes the metrics even when the numeric forecast is unavailable. |
| Card composition | The forecast's capability attributes link the current diagnostics by entry. `frontend/quality.js` supplies the common details panel to all five cards and keeps the selected windows and disclosure state across independent publications. |

The planner reuses exact physical results and aggregations within a single
planning scope. Inputs, sub-hour events, shared budgets and acceptance checks
remain part of every replay comparison. [0.80.0 specification and design](F-080.md)

## A planning run (the core, at a glance)

`optimize.plan(config, inputs)` does, in order:

1. **Threshold search** — for each candidate discharge threshold, simulate the
   whole horizon under the real policy `inverter on ⇔ SOC > threshold`; pick the
   lowest-cost one (import − terminal battery value + a small export penalty).
2. **Surplus allocation** — assign would-be-exported hours to surplus loads,
   re-simulating each assignment so it can never add grid import or breach the
   SOC buffer (a committed-energy floor + a latest-first second pass). For a
   cascade, the terminal is completed first; member recovery is phased before
   top-up and retried after the terminal's continuous block so all direct-PV
   recovery opportunities are consumed before feed-in.
3. **Early feed-in** (`plan_feedin`, F-FEEDIN) — if enabled, pre-shift the
   day's unavoidable residual export into the morning surplus as a passthrough
   schedule (the battery is never discharged for it), with the Z4 stress as a
   brake only. The published trajectory is re-simulated with the schedule, so
   the flat morning SOC shows in the forecast. Neutral default: bit-identical
   plan when off.
4. **Appliance windows** — advise whether a full appliance run fits into the
   surplus right now.
5. **Support escalation** — if the battery would still fall through its floor,
   schedule the 24 V / 48 V grid PSUs as last-resort protection.

The allocation passes in `core/allocation.py` share candidate construction,
physical simulation, feasibility checks and acceptance. A forecast hour
may contain more than one physical interval. `core/simulation_steps.py`
splits at actual run ends and PV boundaries, then preserves within-slot
extrema and the delivered export profile. `core/reserve_energy.py` contains
the battery step and rail terms shared with the reserve calculation.
The `slots_serviceable` floor-guard-parity gate uses
`max(soc_min_percent, inverter_min_soc_percent)` as its cutoff — the same
floor the simulator itself applies to the inverter, so the planner vetoes
exactly the slots the simulation would ride at its own floor.

The output is a single consistent `PlanResult` (one trajectory). Details:
[ALGORITHM.md](ALGORITHM.md); the two-bus DC / support model:
[DC_TOPOLOGY.md](DC_TOPOLOGY.md).

## The coordinator update cycle

`_async_update_data` serializes planning. Startup, periodic refreshes,
debounced changes and exact plan deadlines share the following sequence.

1. Reconcile manual supply modes, outstanding commands and restart evidence.
2. `_capture_plan_inputs` reads SOC, PV and prices, actual appliance and
   load state, history, reserve and availability. Missing required inputs
   stop planning while protective actions retain their own paths.
3. `planning_cycle.calculate` builds the physical horizon and runs the
   planner through the cancellable executor.
4. `_publish_actor_authority` publishes the effective plan to the actors.
   `_arm_plan_boundary` keeps the earliest applicable hard expiry.
5. `_actuate_plan` applies the control decision through the source, load
   and feed-in owners. Each owner rechecks its evidence at dispatch.
6. Assemble diagnostics and the measured day balance in the HA payload.
   An absent export meter leaves the optional measured summary absent.

Actuation runs in **entry-scoped background tasks**, detached from refresh
cancellation. Supply transitions preserve their ordered lock. Ordinary loads
cross the final queue barrier before issuing commands, but release the shared
lock while awaiting physical feedback: one unavailable load must not block an
independent safety shutdown. Pauses are reconciled before planner input checks. Persistent state (support mode, plug ownership,
the R2 caused-off flag, dwell timestamps) is written via an HA `Store` and
flushed on unload.

## Key state machines (read the code comments)

Start with the following ownership transitions when debugging an actuator.

- **F-N2 manual override** (`_update_support_modes`, `async_set_support_manual`,
  the make-before-break `_sequence_dc24`): a support PSU switched on externally
  enters "manual" mode and the planner keeps hands off until it is switched off
  again. The tricky bit is telling device actuation lag apart from a real
  operator action.
- **R2 voltage controller** (`_run_dc48_controller`, `_dc48_actuate`): while the
  48 V PSU is in manual mode and a battery-voltage sensor is configured, it is
  cycled by voltage with asymmetric hysteresis. The R3 switch is the sole mode
  truth; a controller-caused OFF never exits manual mode.

Spec: [DC_TOPOLOGY.md](DC_TOPOLOGY.md) §6/§7. Load control: [LOAD_CONTROL.md](LOAD_CONTROL.md).

## Glossary of the shorthand

The comments and design docs use short decision codes. Each maps to a doc:

| Prefix | Meaning | Doc |
|---|---|---|
| `D-A1 … D-A9` | Algorithm design decisions | [ALGORITHM.md](ALGORITHM.md) |
| `D-C1 … D-C10` | Consumption-learning design decisions | [CONSUMPTION_FORECAST.md](CONSUMPTION_FORECAST.md) |
| `P1 … P4`, `N2` | Consumption-forecast requirements | [CONSUMPTION_FORECAST.md](CONSUMPTION_FORECAST.md) |
| `F-N1 / F-N2 / F-N3` | The grid-support / two-bus feature line | [DC_TOPOLOGY.md](DC_TOPOLOGY.md) |
| `R1 / R2 / R3` | Operator requirements for the support paths (voltage gate / voltage controller / manual switch) | [DC_TOPOLOGY.md](DC_TOPOLOGY.md) |
| `§N` | A section of DC_TOPOLOGY.md | [DC_TOPOLOGY.md](DC_TOPOLOGY.md) |
| `Jury-Gap #N` | A gap flagged during the F-N3 design jury review | [DC_TOPOLOGY.md](DC_TOPOLOGY.md) |
| `F-L1 … F-L7` | Load-control features | [LOAD_CONTROL.md](LOAD_CONTROL.md) |
| `F-FEEDIN` | Early grid feed-in (pre-shifted unavoidable export), planner pass + setpoint executor | [F-FEEDIN.md](F-FEEDIN.md) |
| `F-REALIZED-SURPLUS` | Measured ("Ist") surplus accounting from the energy counters, corrected true export | [F-REALIZED-SURPLUS.md](F-REALIZED-SURPLUS.md) |
| `F-CASCADE-STORAGE` | Linear storage chains ending in one terminal load | [F-CASCADE-STORAGE.md](F-CASCADE-STORAGE.md) |
| "review round N" | An adversarial code-review pass; the comment records the finding it fixed | (in code) |

## Recommended reading order

1. This file.
2. [ALGORITHM.md](ALGORITHM.md) — how the planner decides.
3. `core/model.py` then `core/simulate.py` then `core/optimize.py` — the code the
   algorithm doc describes.
4. `coordinator.py` — start at `_async_update_data`, then the two state machines.
5. The subsystem docs as needed: [DC_TOPOLOGY.md](DC_TOPOLOGY.md),
   [CONSUMPTION_FORECAST.md](CONSUMPTION_FORECAST.md), [LOAD_CONTROL.md](LOAD_CONTROL.md).

[REQUIREMENTS.md](REQUIREMENTS.md) and [STRATEGY.md](STRATEGY.md) are historical
design records — useful for intent, but the code and the docs above are the
current truth.

## Testing model

The test suite mirrors the layer split (see [CONTRIBUTING.md](../CONTRIBUTING.md)
for commands): `tests/core/` runs the pure core anywhere (`-p no:homeassistant`);
`tests/ha/` needs the Home Assistant test helpers (Linux/WSL/CI). Planner
behaviour is frozen by golden snapshots (`scripts/gen_golden.py`).


### Betriebsaufzeichnung (0.40.0)

`operation_recorder.py` verbindet konfigurierte HA-Messquellen und Aktorereignisse
mit `operation_history.py` (HA-freie Intervallbilanz und begrenztes Archiv).
`archive_storage.py` speichert das Archiv. `diagnostics.py` exportiert es und
`sensor.py` stellt den kompakten Tagesbericht für beide Prognosekarten bereit.
`scripts/replay_operation.py` prüft die Aufzeichnung offline. Vertrag:
[F-OPERATION-HISTORY.md](F-OPERATION-HISTORY.md).


Ab 0.79.0 stellt der Coordinator die Schalthoheit und den Laufzeitstand
vor der Freigabe wieder her. Die Aufgabe `battery_manager_archive_restore`
gehört zum HA-Eintrag und liegt außerhalb der Startbarriere. Sie validiert
die Altdaten und ergänzt neue Ereignisse in einem separaten Journal. Erst
nach dem letzten Sequenzabgleich übernimmt der Recorder den Gesamtstand.
[Startregeln und Fehlerfälle](F-ARCHIVE-STARTUP.md) gelten auch beim Reload.

### Ausführbarkeit (0.41.0)

`execution.py` projiziert bekannte Executor-Grenzen und unbestätigte
Kaskadenphasen. Der Coordinator übergibt Zeitgrenzen über `SurplusLoadState`
an `core/series.py` und `core/optimize.py`; reine Diagnosefristen lösen keine
Startfreigabe aus. `PlanResult.feedin_decisions` enthält die tatsächlichen
Einspeisungsentscheidungen. `sensor.py` und beide Karten veröffentlichen den
vor der Ausführung eingefrorenen Stand. Vertrag und Kommentar-Kürzel
`F-EXECUTION-PROJECTION`: [F-EXECUTION-PROJECTION.md](F-EXECUTION-PROJECTION.md).

### Planungslebenszyklus ab 0.46.1

`planning.py` verwaltet gemessene Executor-Phasen, periodische Schutzprüfungen
und das kooperative Abbruchsignal. Der Coordinator serialisiert Aktualisierungen
und prüft Eingangsaktualität vor Veröffentlichung und Aktorfreigaben. Der erste
Refresh ist eine Entry-gebundene Hintergrundaufgabe nach dem Entity-Setup.
`core/planning_control.py` enthält ausschließlich den HA-freien Abbruchkontext;
`core/simulation_steps.py` teilt begrenzt gecachte, unveränderliche Teilintervalle
zwischen Vergleichs- und Reserveplanung. Siehe [Verträge und Nachweise](F-PLANNING-LATENCY.md).

## Appliance observability

`appliance_runtime.py` serializes observations on the HA event loop, maintains
planner-independent device snapshots and publishes them to appliance entities.
`appliance_sensor.py` owns compact entities; `appliance_api.py` exposes the
read-only authenticated WebSocket view consumed by `frontend/appliances-card.js`.
`appliance_learning.py` owns bounded profile and observation metadata. Core
advisory reasons reuse the existing simulation and do not change allocation.
See [APPLIANCE_VISIBILITY](APPLIANCE_VISIBILITY.md) for lifecycle/data contracts.

### Reserveentscheidung ab 0.47.0

`core.reserve` liefert `Trajectory.reserve_decision` als unveränderlichen
`ReserveDecision`. Die Zeitgrenze folgt den lokalen Slot-Kalendertagen; die
spätere Vorschau rollt das Fenster vorwärts. `reserve_runtime` veröffentlicht
Werte und Begründung direkt in HA-Diagnose/Forecast-Attributen. Die Karte leitet
kein Ziel aus T* oder historischen Beobachtungswerten ab.

Der Coordinator gleicht automatische Alt-Halteanforderungen oberhalb der
bestehenden Erholungsschwellen ab, ohne bestätigte physische Zustände vorzeitig
umzuschreiben. Die alte Policy-Version bleibt bis zur abgeschlossenen Übergabe
bzw. Übernahme durch gültigen Schutz erhalten. Die koordinierte Aktorsteuerung
prüft aktuellen SOC unter ihrem Lock und erneut vor AC-Freigabe.

### Gemeinsame finale Marktverteilung ab 0.62.0

`reserve._simulate_reserve` baut weiterhin die konservative Referenz auf.
`joint_dispatch.dispatch` läuft nur für den gebuchten finalen Plan im
`source_schedule_mode(True)`. Es prüft vollständige Inverter-/Quellenänderungen
mit sequenzieller Physik; `proof_failure` bindet sie an die ursprünglichen
PV-Ladefenster, Gesamtimport, Netto-Entnahme, Endenergie, DC-Versorgung und
bestätigte Phasen. `price_slices` erhält tatsächliche Preisüberdeckungen;
`actual_prices` ordnet unteilbare Kontrollschritte nach dem höchsten berührten
bekannten Preis. Die unveränderliche `JointDispatchSummary` gehört zur
`ReserveDecision`; HA und `frontend/reports.js` publizieren und übersetzen sie
additiv. `simulate_fixed_dispatch` hält akzeptierte Schaltzustände für
Geräteproben und Stressdiagnose fest. Vollständiger Vertrag:
[F-JOINT-MARKET](F-JOINT-MARKET.md).

### 0.56.0 source and accounting boundaries

`actor_ownership.py` resolves physical actor claims across ordinary loads,
cascades, feed-in and house supply. Config flows validate proposed claims before
writing; coordinator command boundaries recheck current ownership. Legacy
collisions block affected optional loads and create repair diagnostics; supply
protection retains its actors.

`coordinated_supply.py` owns confirmed transitions. Its typed `SupplyRequest`
binds queued intent to a planner revision and expiry. `may_remove` rechecks live
permission immediately before source removal, including the 24-V overlap;
restoration runs under the same lock. `live_ac.py` publishes a new revision for
each envelope and uses a fixed one-hour DC fallback buffer.

`simulate.py` settles actual PSU intake against PV on the shared AC connection.
`reserve_sources.grid_dc` centralizes actual grid attribution with a legacy
fallback. `reserve.simulate_reserve_variant` applies the same bounded DC
postprocessing to offline AC hypotheses; comparison does not bypass production
DC-budget or protection checks. The marginal allocator uses a bounded heap and
reprices only the changed step. Full physical replay remains the acceptance gate.
