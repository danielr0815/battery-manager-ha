# F-FEEDIN — Vorzeitige Netzeinspeisung / early grid feed-in (v0.23.0)

> **Entscheidungs- und Änderungshistorie.** Der aktuelle Einstieg und
> etwaige ablösende Verträge stehen in [CURRENT_CONTRACTS](CURRENT_CONTRACTS.md).

Status: operator decision 2026-08-03. Binding spec of the early-feed-in
feature: planner pass `plan_feedin` (core), executor pair `_apply_feedin` /
`_execute_feedin` (HA), config section `early_feed_in`, entities
`switch.battery_manager_early_feed_in` and `sensor.battery_manager_feedin_mode`.

## 1. Ziel und Motivation

When the forecast shows **unavoidable** grid export (residual export > 0 after
all surplus loads are allocated), that energy would clip at midday with a full
battery — exactly when the grid least needs it. The feature **pre-shifts the
timing** of this export: in the morning, PV surplus is passed straight through
to the grid while the battery idles (battery power ≈ 0, SOC stays ~flat),
instead of exporting at noon off a full battery. **Total export is invariant —
only its timing moves off the midday peak.** Morning export is worth more to
the grid than midday-peak export, so the same kWh relieves the system better.

Actuation goes through the external controller's AC setpoint entity
(`input_number`, e.g. `input_number.acpowersetpoint`): a **negative** setpoint
means export. The external controller decides about the energy source itself;
the Battery Manager shapes the setpoint so the battery is never discharged for
feed-in.

## 2. Regeln

- **R1 (Trigger und letzte Priorität).** The pass runs only when the complete
  post-allocation fixed point (`alloc_traj`, median forecast) still exports —
  energy that direct terminal operation, same-day cascade recovery, export-only
  top-up, further valid Aux episodes and all other surplus loads provably cannot
  absorb. Feed-in is computed only after those alternatives; it must never hide
  an available charge opportunity. No residual export ⇒ no schedule, no
  setpoint writes.
  **R1a (Dauerlauf vor Einspeisung, Operator 2026-09-07, v0.38.0):**
  Restexport allein beweist keine ausgeschöpften Verbrauchsmöglichkeiten.
  Ab JEDEM automatischen Einspeiseslot müssen ALLE konfigurierten
  kontinuierlichen Lasten bis zum ersten Erreichen von `soc_max` am selben
  Tag durchgehend eingeplant sein, einschließlich des Peak-Slots. Dafür
  müssen ihre `run_hours` jede betroffene Slotdauer vollständig abdecken:
  ein boolesches AN reicht bei Teilstunden nicht. Späterer Start, Pause,
  fehlende Last-/Laufzeitdaten oder kein erreichbares Maximum sperren die
  Einspeisung. Auch eine nicht verfügbare Last liefert keinen Dauerlaufnachweis.
  Ohne konfigurierte kontinuierliche Last bleibt diese zusätzliche Bedingung
  leer. Für Kaskaden zählt der durchgehende Root-versorgte Endlastplan;
  isolierte Aux-Phasen schaffen keine Freigabe für gleichzeitigen Root-Export.
  Die Bedingung wird vor UND nach jeder vorgeschlagenen Einspeisebuchung
  geprüft: ein dadurch späterer Peak darf nicht hinter das Laufende wandern.
  Eine verworfene Buchung verbraucht kein Einspeisebudget. Natürliches
  Einspeisen bei voller Batterie bleibt möglich. Manuell vorgegebene Werte
  werden gemäß R9 weiterhin als Realität abgebildet.
- **R2 (Passthrough-only physics — the battery IDLES).** The battery is NEVER
  actively discharged for feed-in: `step_hour` serves booked feed-in from the
  slot surplus BEFORE charging (`charge = min(headroom, max(0, surplus −
  feedin))`, `grid_export += feedin` 1:1, same conversion path as natural
  export), clamps it to the surplus (`feedin_eff = min(feedin, max(0,
  surplus))`), and has no mechanism to feed it from the battery in a deficit
  slot. The live criterion the executor steers against is the battery-power
  entity ≈ 0 W — Victron convention: **positive = charging**.

  "Not discharged" is not the same as "nothing leaves the store", and the
  booking must reserve the difference (operator finding 2026-08-04). The
  bookable surplus is therefore **not** `pv − ac − extra_ac` but that minus:
  - the **inverter standby**, which `step_hour` counts in `ac_total` but the
    planner's term did not — the booking demanded power that does not exist
    and was silently clamped (live: booked 439 Wh, exported 424, Δ = the 15 W
    standby);
  - the **48 V bus give-back**: the bus load is settled BEFORE the AC balance
    and comes out of the STORE, so unless the same slot charges it back the
    battery pays for the bus while the whole surplus goes to the grid. The
    reserve is the AC energy the charger needs to restore it,
    `bus_draw / (η_charger · η_charge)` plus the charger standby.

  With both reserved, the net battery balance of every booked slot is ≥ 0 —
  which is what "0 A" means and what the live trim (R10) otherwise had to
  repair after the fact, outside its ±50 W deadband.
- **R3 (Zielmenge = Median).** The per-day target is the day's residual
  `grid_export` of `alloc_traj` — the MEDIAN amount. The stress vector scales
  only the Z4 brake (R6), never the target.
- **R4 (Rate & harte Deadline).** Per slot, ascending from slot 0:
  `rate = remaining / max(hours until the day's deadline_hour, slot duration)`,
  capped at `min(feedin_max_w, slot surplus)`. The deadline is **HARD**
  (operator decision 2026-08-08, replacing the soft one): slots starting
  at/after the day's deadline get **no booking** — a leftover is not worked
  off, it exports naturally at midday. Deliberate export shall not be
  triggered past the configured hour. Every booking is re-simulated into the
  trial so the next slot's floor and soc_max checks see the reduced charge.
- **R5 (min_soc-Floor).** No booking while the trial SOC at slot start is at or
  below `feedin_min_soc_percent` (default 30 %). This is the ABSOLUTE floor of
  the feature; the options flow enforces it above `battery_min_soc_percent`.
  The executor applies the same gate live (`soc > min_soc`, else setpoint 0).
- **R6 (Z4 nur als Bremse).** The final WITH-feed-in series is re-simulated
  under the stressed PV vector (same per-slot P10/alpha machinery as
  `_z4_reject` / `_ramped_stress_floors`, including the relief clause that
  keeps dips the no-feed-in baseline already has). On a floor violation the
  LATEST feed-in slot at/before the violation is handed back, iterated (one
  slot per pass) until the floors hold. Z4 never enlarges feed-in.
- **R7 (Setpoint-Vorzeichen & Schreibpfad).** Sign convention of the setpoint
  entity: **negative = export** (`FEEDIN_SETPOINT_EXPORT_SIGN = -1.0` — a
  planned 500 W feed-in is written as −500). ALL coordinator bookkeeping keeps
  positive watts; the single constant flips the sign at the entity boundary in
  both directions. Writes go through the HA service `input_number.set_value`
  (`_set_number_value`), actuated in `_execute_feedin` under the shared
  `_switch_lock` with the in-flight re-check (manual mode / fail-safe entered
  after queueing drops the write). Exactly one INFO line per confirmed write:
  `Feed-in setpoint -> N W (reason)`.
- **R8 (Aktivierung).** Two switches, both required: the **options-flow toggle**
  `feedin_enabled` (section `early_feed_in`, default OFF — opt-in, with the
  wiring entities `feedin_setpoint_entity` (`input_number`) and
  `feedin_battery_power_entity` (`sensor`)) **and** the **runtime switch**
  `switch.battery_manager_early_feed_in` (Store-persisted, default ON — the
  config toggle is the opt-in). Switching either off pauses the executor and
  writes 0 once (auto mode only).
  **Präzisierung v0.38.0 (2026-09-07):** Der ausgeschaltete Laufzeitschalter
  sperrt über `FeedInParams.automatic_enabled` auch die automatische Planung
  auf ALLEN Horizont-Tagen. Die sofort angeforderte Neuberechnung veröffentlicht
  die SOC-Kurve ohne vorgezogene Einspeisung und entfernt deren Tageswerte.
  Natürlicher Export bleibt sichtbar. Die Store-Pause bleibt nach Neustart
  wirksam; Wiedereinschalten erlaubt die automatische Planung erneut. Ein
  extern manuell besessener Setpoint bleibt heute gemäß R9 sichtbar und wird
  nicht überschrieben. Folgetage bleiben auch in diesem Fall automatisch
  einspeisefrei, solange der Laufzeitschalter aus ist.
- **R9 (Manuell-Modus / Ownership).** Bei übernommener Ladesperre oder
  freigegebenen Netzladeaufträgen gilt für direkte Änderungen am zugeordneten
  Eingabehelfer die [Grundsollwertregel](F-GRID-CHARGE.md#grundsollwert-bei-netzbezug).
  Sie hat Vorrang vor der folgenden allgemeinen Erkennung. Die Frist für
  manuelle Einspeisung gilt auch dann, wenn die automatische Einspeisung
  pausiert. Am Ende der Frist hat die geprüfte Rückgabe des Grundwerts
  Vorrang vor einer automatischen Sollwertänderung.

  If the setpoint entity reads ≠ the value
  we last wrote, outside a `FEEDIN_MANUAL_GRACE_S = 360` s grace window after
  our own write (propagation lag, mirrors the F-N2 late-confirmation grace),
  the feature enters manual mode until the next midnight. The grace excuses
  **only a state still showing the value we wrote BEFORE the last write** —
  any third value is an operator action. A blanket grace was wrong: the trim
  refreshes the write timestamp every few seconds, so while it ran every
  override was judged as lag and silently overwritten (review 2026-08-03)
  (`_feedin_manual_until = tomorrow`, persisted in the Store): no further
  writes, the operator owns the setpoint. At startup the current value is
  adopted: a value differing from the persisted own value enters manual mode
  immediately. Manual reset happens automatically at midnight; the mode is
  visible as `sensor.battery_manager_feedin_mode` (auto/manual) and in
  `coordinator.data["feedin_mode"]`.
  **Additions (operator decisions 2026-08-08):**
  - A **rising edge on the runtime switch** (off → on) ends manual mode
    immediately instead of at midnight: `_feedin_manual_until` is cleared and
    the operator's current value is adopted as the baseline (so it is not
    re-judged as an override); the resumed automation re-anchors the setpoint
    to the plan in the same refresh.
  - **The plan mirrors the operator-owned setpoint for the rest of today**
    (`FeedInParams.manual_w`): today's slots book exactly that value — no
    daily target, no deadline, but the same surplus/SOC guards — so the SOC
    forecast and the card lane show reality instead of an auto plan nobody
    executes. **0 W books nothing** (no chart lane). Tomorrow plans
    automatically again only if the runtime switch is on (manual mode ends
    at midnight; R8's runtime pause persists). The manual verdict
    therefore runs at the TOP of the update cycle, before
    `build_system_config()` — one cycle later the plan would be stale.
    The executor stays hands-off throughout; this is planning honesty, not
    actuation.
- **R10 (Ereignisgesteuerter Trim, beide Richtungen).** The battery-power
  entity is a tracked input: every state update (Victron: typically every few
  seconds) fires a separate debounced telemetry path, without a multi-day
  economic search and without waiting for
  the 5-minute planning cycle. This only works because the debounce ABSORBS
  events while a window is armed instead of cancelling and restarting its
  sleep — a restart-on-every-event debounce is starved outright by an input
  that updates faster than `DEBOUNCE_SECONDS`, and the trim then never ran
  between the polls at all (review 2026-08-03). Since 0.55.1, the fast path
  retains protection and checks the held plan's validity, SOC and slot expiry.
  Its export budget deducts only delivery since that plan's input capture.
  Own setpoint confirmations update observation without trimming the same
  battery reading again. Manual ownership and real appliance-cycle changes
  request full planning; standby telemetry does not. The trim engages **only while the plan slot
  books > 0 W** — a plan value of 0 is re-anchored to 0 directly (R11), never
  trimmed. Deadband `FEEDIN_TRIM_DEADBAND_W = 50` W around zero.
  - **Downward, immediate and unthrottled:** battery discharging
    (`battery_power < −50 W` ⇒ the feed-in is eating into the battery, e.g. a
    kettle the forecast never saw) ⇒ cut the setpoint by the discharge amount,
    floored at 0. Several writes per minute are fine (internal `input_number`,
    no physical actor) — seconds of unwanted discharge, not minutes.
  - **Upward, throttled and capped:** battery charging
    (`battery_power > +50 W` ⇒ surplus booked as export is charging the
    battery instead) ⇒ raise the setpoint by the charge amount (hold the
    battery at ~0 W, work the day's target off faster), but at most one raise
    per `FEEDIN_UPWARD_MIN_INTERVAL_S = 60` s (anti-hunting against the
    external controller) and capped at `min(feedin_max_w,
    feedin_by_day_wh[today] / hours_until_midnight)`. That plan value is
    booked over the slots **from now on** and is therefore ALREADY the
    remaining amount — subtracting the energy delivered earlier today
    double-counted it, drove the cap to 0 and silently disabled the upward
    trim for the rest of the day (review 2026-08-03).
  Trim writes carry no deadband — but an **unchanged** value is never
  rewritten (a sustained discharge clamps the trim at 0, and re-writing that 0
  every pass flooded the log and hammered the state machine); 0 ↔ >0
  transitions always write (upward only once the R16 stability brake passes).
- **R11 (Re-Anchor).** The setpoint is pulled back to the plan slot value once
  the trim increments drifted beyond `FEEDIN_REANCHOR_DEADBAND_W = 25` W — the
  ONLY place this deadband applies (the trim increments are estimates; the
  plan is the anchor). Throttled to `FEEDIN_REANCHOR_MIN_INTERVAL_S = 300` s:
  this pass also runs on every debounced battery-power event, so an ungated
  re-anchor undid each throttled upward trim seconds later and the setpoint
  oscillated against the external controller for the whole window (review
  2026-08-03).
- **R12 (Fail-safes).** The G4 floor guard and the D-A8 stale-data shed force
  the setpoint to 0 dwell-exempt — an unsupervised export must not keep
  running (same argument as the load force-off); a queued write is dropped in
  `_execute_feedin` when a fail-safe tripped after queueing. Two of these
  shutdowns must work OUTSIDE the planning path, because `_apply_feedin` only
  runs on a successful cycle (review 2026-08-03):
  - **Data loss.** A SOC/forecast outage raises `UpdateFailed` before the
    executor, so `_feedin_force_zero` is called from the failure site itself
    (and by the runtime switch, which cannot rely on a refresh that raises).
    Idempotent — however long the outage lasts, the 0 is written once.
  - **Unwiring.** The setpoint entity that currently carries a non-zero value
    of ours is persisted (`feedin_owned_entity`). Clearing the wiring in the
    options flow would otherwise strand that value forever, since
    `_apply_feedin` returns before it can write the documented one-shot 0;
    `_feedin_release_orphan` runs at the top of every cycle and zeroes it.
- **R13 (Entities & Attribute).** Created only while the config toggle is on:
  `switch.battery_manager_early_feed_in` (R8) and
  `sensor.battery_manager_feedin_mode` (ENUM auto/manual, R9). SOC-forecast
  points gain `feedin` (W, rounded to 0.1) on slots with a scheduled value;
  the `daily` breakdown gains `planned_feedin_kwh` per day (from
  `PlanResult.feedin_by_day_wh`). The published trajectory is the WITH-feed-in
  one: the flat morning SOC shows in the forecast, and `lost_surplus` stays
  the export that is still lost AFTER feed-in.
- **R14 (Card).** The forecast card renders a feed-in lane under the SOC chart
  (pattern: the dc24/dc48 support lanes) with an exact per-slot energy contract.
  Adjacent slots may be drawn as one visual period, but hover always resolves
  the slot under the cursor and its own `power × slot_duration` value; it may
  not read the value from the preceding/following forecast boundary. The card
  also shows a stats line "geplante Einspeisung
  heute/morgen x/x kWh" from the `daily` breakdown (rendered only when the
  attribute exists — backend compatibility).
- **R15 (Golden-Neutralität).** Neutral defaults: `FeedInParams.enabled =
  False`, and `plan` short-circuits when disabled or `max_w == 0` — no extra
  simulation, no schedule, and the trajectory chain stays bit-identical to the
  pre-feature plan. The golden snapshots were intentionally NOT regenerated;
  the unchanged goldens ARE the neutrality verification.
- **R16 (Plan-Stabilitätsbremse, aufwärts nur; v0.25.7).** The plan anchor's
  slot-0 value is sampled every pass into a sliding
  `FEEDIN_STABLE_WINDOW_S = 180` s trace; an UPWARD setpoint write (plan
  slot, 0↔>0 transition, upward trim or re-anchor — any source) is held
  while the trace spread exceeds `FEEDIN_STABLE_SPREAD_W = 50` W. Downward
  writes (incl. →0 and every fail-safe) are NEVER braked — in doubt the
  battery charges, not the grid. Motivation (live 2026-08-08): the pass-3
  pre-drain block flickered in/out of the plan on the pass-1 remnant edge
  (fixed in F-PREDRAIN-BLOCK R9), jumping the residual target by the
  block's ~0.5–0.75 kWh on every flicker; undamped, the setpoint swung
  0↔~1 kW every 1–2 min while the stability-gated dehumidifier correctly
  stayed off. A braked write consumes no throttle cursor (it returns before
  the re-anchor stamp). Engage and release each log exactly one INFO line
  (change-gated). In-memory only — a restart re-seeds from the first pass,
  the safe direction (the brake only ever delays upward movement).

## 3. Abgrenzung (was bewusst NICHT getan wird)

- **Kein gestresstes Ziel.** The amount is the median residual (R3); pessimism
  acts only through the Z4 brake — a stressed target would systematically
  over-export energy the battery then misses at midday.
- **Kein Export-Limit-Regler.** The feature shapes a setpoint for the external
  controller; it does not limit, curtail, or meter the export itself.
- **`prevented_export_by_day_wh` unverändert.** The counterfactual keeps
  comparing base vs. alloc WITHOUT feed-in — it answers "what did the loads
  prevent", not "what was pre-shifted". Feed-in energy is reported separately
  (`feedin_by_day_wh` / `planned_feedin_kwh`).
- **Kein Cross-day-Trim-Gedächtnis.** The delivered-energy integrator is
  in-memory and resets at midnight; a restart re-anchors at the plan value and
  the startup-adoption judgement (R9), which is the safe direction.

## 4. Tests

- `tests/core/test_simulate.py` — F-FEEDIN passthrough: charge reduced, export
  +1:1, clamp to the surplus after DC cover, never discharged in a deficit
  slot, series length validated, zero series bit-identical.
- `tests/core/test_optimize.py` — F-FEEDIN section: disabled ⇒ empty and
  bit-identical; trigger only on residual export after loads; booking into the
  morning surplus; rate spread towards the deadline; HARD deadline books
  nothing at/after it; `max_w` cap; `min_soc` floor; stop at soc_max; manual
  mode books the operator value for today only (0 books nothing); Z4 brake
  trims latest-first; empty horizon.
- Goldens: **no** `gen_golden.py` run — the suite passes without a diff
  (R15 neutrality verification).
- `tests/ha/test_feedin.py` (28 tests). R16 stability brake (v0.25.7): a
  flapping plan value holds every upward write while downward stays
  immediate (incl. the trim-down), and the anchor write fires once the plan
  settles — one engage/release INFO line each. Fail-safes and write-storm guards
  (review 2026-08-03): data loss forces the setpoint to 0 exactly once however
  long the outage lasts; the runtime switch writes its 0 even while the inputs
  are stale; an unwired setpoint entity is released to 0 by the reloaded
  coordinator; a downward trim never rewrites an unchanged value; the re-anchor
  is throttled to the planning interval; an external change DURING an active
  trim enters manual mode while a lagging state does not; the upward cap
  ignores the energy delivered earlier today; a fast tracked input does not
  starve the debounce. Original set: plan-slot write with negative setpoint
  and re-anchor to 0; downward trim immediate/unthrottled; upward trim 60-s
  throttle and remaining-target rate cap; deadband writes nothing; re-anchor
  pulls a drifted setpoint back; external override ⇒ manual mode until
  midnight; runtime switch off ⇒ 0 once, surviving restart; floor guard and
  stale shed ⇒ 0; SOC at the feed-in floor blocks; startup adoption (offline
  change ⇒ manual, matching value ⇒ auto); entities exist with the config
  toggle, absent without.
