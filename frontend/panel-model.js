import {
  confirmationPending,
  offlineAppliance,
  powerIssue,
} from "./device-status.js";
import { localize } from "./translations.js";
import { esc, num } from "./shared.js";
import { quantity } from "./presentation.js";
import { selectionTime } from "./time.js";
import { gridChargeText } from "./grid-charge-translations.js";
import { balanceWatts, hasAcBalance, supplyPaths } from "./supply-flow.js";

export const base = "/battery-manager";
export const devicePath = (id) =>
  `${base}/devices/item/${encodeURIComponent(id)}`;
export const chargePath = (id) => `${base}/charge/${encodeURIComponent(id)}`;
export const translate = (hass) =>
  hass?.language?.startsWith("de") ? (de) => de : (_de, en) => en;
export const icon = (name) =>
  `<ha-icon aria-hidden="true" icon="mdi:${name}"></ha-icon>`;
export const list = (value) =>
  Array.isArray(value) ? value.filter(Boolean) : [];
export const available = (entity) =>
  entity && !["unknown", "unavailable"].includes(entity.state);
export const state = (hass, device, role) =>
  hass.states[device?.entities[role]];
export function moment(hass, value) {
  const ms = Date.parse(value);
  return Number.isFinite(ms) ? selectionTime(hass, ms) : "—";
}

function measured(entity) {
  if (
    !available(entity) ||
    entity.attributes?.restored ||
    entity.attributes?.assumed_state
  )
    return;
  return num(entity.state);
}
function measuredIn(entity, unitFactors) {
  const unit = entity?.attributes?.unit_of_measurement;
  if (!Object.hasOwn(unitFactors, unit)) return;
  const raw = entity.state;
  if (typeof raw !== "number" && (typeof raw !== "string" || !raw.trim()))
    return;
  const value = measured(entity) * unitFactors[unit];
  if (Number.isFinite(value)) return value;
}
const wattUnits = { kW: 1000, W: 1 };
const voltUnits = { V: 1, mV: 0.001 };
export function watts(entity) {
  return measuredIn(entity, wattUnits);
}
// A missing plan must never rehabilitate a meter rejected by its last report.
// Retain only provenance of still-authorized sources, not their old readings.
export function meterHealth(hass, main, source, previous) {
  const ids = new Set(Object.values(main?.entities ?? {}));
  const health = new Map();
  for (const [id, entry] of previous ?? [])
    if (ids.has(id)) health.set(id, entry);
  const seen = new Set();
  for (const row of list(source?.attributes?.source_health)) {
    const id = row.entity_id;
    if (!ids.has(id)) continue;
    if (seen.has(id) && health.get(id).status !== "available") continue;
    const sensor = hass.states[id];
    health.set(id, {
      entity_id: id,
      status: row.status,
      reported_at:
        row.reported_at ?? sensor?.last_reported ?? sensor?.last_updated,
    });
    seen.add(id);
  }
  return health;
}

const signed = ["power", "grid", "ac_input", "ac_output", "dc_exchange"];
const voltageRoles = ["voltage24", "voltage48"];
const powerGapMs = 180000;

function powerFallbackReady(since, now, expire) {
  if (!(since > 0 && since <= now)) return false;
  const deadline = since + powerGapMs;
  if (now >= deadline) return true;
  expire(deadline);
  return false;
}

function sharedMeters(ids) {
  const aliases = { ac_grid: "grid", pv_generation: "pv", ac_pv: "pv" };
  const seen = new Map();
  const shared = new Set();
  for (const [role, id] of Object.entries(ids)) {
    if (voltageRoles.includes(role)) continue;
    const boundary = aliases[role] ?? role;
    if (seen.has(id) && seen.get(id) !== boundary) shared.add(id);
    seen.set(id, boundary);
  }
  return shared;
}

function publishedAt(source, id, report, now) {
  const updated = Date.parse(source.last_updated);
  const native = Date.parse(source.last_reported);
  const published = Number.isFinite(native) ? native : updated;
  // HA need not broadcast a state change when a meter reports the same
  // value. A later report only applies to this exact version of the state.
  const reported = Date.parse(report?.last_reported);
  if (
    report?.entity_id === id &&
    updated === Date.parse(report.last_updated) &&
    updated <= reported &&
    reported <= now
  )
    return { publication: Math.max(published, reported), tracked: true };
  return { publication: published, tracked: Number.isFinite(native) };
}

function liveReading(
  source,
  id,
  report,
  healthRows,
  {
    now,
    expire,
    maxAge,
    voltage = false,
    allowFallback = true,
    appliance = false,
    retainWithoutReport = false,
  },
) {
  const value = measuredIn(source, voltage ? voltUnits : wattUnits);
  const attrs = source?.attributes;
  const missingPower =
    allowFallback &&
    source &&
    !available(source) &&
    Object.hasOwn(wattUnits, attrs?.unit_of_measurement) &&
    !attrs.assumed_state &&
    !attrs.restored;
  if (
    (value == null && !missingPower) ||
    (source.entity_id != null && source.entity_id !== id) ||
    attrs.stale ||
    (attrs.device_class != null &&
      attrs.device_class !== (voltage ? "voltage" : "power")) ||
    (voltage &&
      ((attrs.unit_class != null && attrs.unit_class !== "voltage") ||
        !Object.hasOwn(
          voltUnits,
          attrs.statistics_unit_of_measurement ?? attrs.unit_of_measurement,
        ))) ||
    (attrs.state_class != null && attrs.state_class !== "measurement")
  )
    return;
  const { publication, tracked } = publishedAt(source, id, report, now);
  const health = healthRows.filter((row) => row.entity_id === id);
  if (missingPower) {
    // Repeated reports of an unavailable state do not start a new gap.
    const changed = Date.parse(source.last_changed);
    if (
      changed <= publication &&
      publication <= now &&
      !health.some(
        (row) =>
          row.status !== source.state &&
          !(appliance && row.status === "expected_offline") &&
          !(changed > Date.parse(row.reported_at)),
      ) &&
      powerFallbackReady(changed, now, expire)
    )
      return { value: 0, fallback: true };
    return;
  }
  const rejected = health.filter(
    (row) =>
      row.status !== "available" &&
      !(publication > Date.parse(row.reported_at)),
  );
  if (
    rejected.some(
      (row) =>
        !(
          allowFallback &&
          value === 0 &&
          (row.status === "stale" ||
            (appliance && row.status === "expected_offline")) &&
          publication === Date.parse(row.reported_at)
        ),
    )
  )
    return;
  // HA can omit last_reported from state subscriptions. A newer healthy
  // publication of the same value still proves the source is reporting.
  // A health snapshot may describe a different voltage sample. Only the
  // meter report for this exact state version can renew its expiry.
  const reported = voltage
    ? publication
    : Math.max(
        publication || 0,
        ...health.map((row) => Date.parse(row.reported_at) || 0),
      );
  if (!reported || reported > now) return;
  const reportVerified =
    tracked ||
    health.some(
      (row) =>
        ["available", "stale"].includes(row.status) &&
        Date.parse(row.reported_at) === reported &&
        (reported === publication || row.value === value),
    );
  if (retainWithoutReport && !reportVerified && !rejected.length)
    return { value };
  if (rejected.length || now - reported > maxAge) {
    // Only a previously measured zero can cover a silent meter.
    if (
      allowFallback &&
      value === 0 &&
      reportVerified &&
      now - reported > maxAge &&
      powerFallbackReady(reported, now, expire)
    )
      return { value: 0, fallback: true };
    return;
  }
  expire(reported + maxAge + 1);
  return { value };
}

export function powerFlow(
  hass,
  main,
  attributes,
  now = Date.now(),
  expire = () => {},
) {
  const result = {};
  const ids = main?.entities ?? {};
  const shared = sharedMeters(ids);
  const estimated = new Set();
  const health = list(attributes?.source_health);
  const branches = new Map();
  for (const [name, input, output] of supplyPaths(main)) {
    branches.set(input, name);
    branches.set(output, name);
  }
  const conflicts = new Set();
  for (const role of [
    "grid",
    "grid_import",
    "grid_export",
    "pv",
    "house",
    "ac_house",
    "ac_pv",
    "power",
    "dc_exchange",
    "pv_generation",
    "ac_input",
    "ac_output",
    ...voltageRoles,
    ...branches.keys(),
  ]) {
    const id = ids[role];
    if (!id) continue;
    const branch = branches.get(role);
    const voltage = voltageRoles.includes(role);
    const allowFallback =
      !voltage &&
      !shared.has(id) &&
      !voltageRoles.some((name) => ids[name] === id);
    if (
      voltage &&
      Object.entries(ids).some(
        ([other, source]) => other !== role && source === id,
      )
    )
      continue;
    // Keep the primary battery reading at its terminal. A second assignment
    // cannot turn that meter into an AC port or the separate DC shunt.
    if (role !== "power" && shared.has(id)) {
      if (branch) conflicts.add(branch);
      continue;
    }
    const maxAge =
      voltage ||
      branch ||
      signed.includes(role) ||
      role === "ac_pv" ||
      role === "ac_house"
        ? 30000
        : role === "pv_generation"
          ? 60000
          : 300000;
    const reading = liveReading(
      state(hass, main, role),
      id,
      attributes?.power_reports?.[role],
      health,
      { now, expire, maxAge, voltage, allowFallback },
    );
    if (!reading) continue;
    if (reading.value < 0 && !signed.includes(role)) {
      if (branch) conflicts.add(branch);
      continue;
    }
    result[role] = reading.value;
    if (reading.fallback) estimated.add(role);
  }
  if (conflicts.size) result.supplyConflicts = [...conflicts];
  if (!ids.pv) {
    const candidates = ["pv_generation", "ac_pv"];
    const solar =
      candidates.find((role) => result[role] != null && !estimated.has(role)) ??
      candidates.find((role) => estimated.has(role));
    if (solar) {
      result.pv = result[solar];
      if (estimated.has(solar)) estimated.add("pv");
    }
  }
  if (ids.ac_house && result.ac_house != null) {
    result.acTotal = result.ac_house;
    if (estimated.has("ac_house")) estimated.add("acTotal");
  } else if (!ids.ac_house && hasAcBalance(ids)) {
    // Keep the signed subtotal. During export it can be negative even
    // when a separately metered AC generator supplies real AC loads.
    const total = balanceWatts(
      result.grid,
      result.ac_output,
      -result.ac_input,
      result.ac_pv,
    );
    if (total >= 0) {
      result.acTotal = total;
      if (
        ["grid", "ac_output", "ac_input", "ac_pv"].some((role) =>
          estimated.has(role),
        )
      )
        estimated.add("acTotal");
    }
  }
  if (
    (result.grid == null || estimated.has("grid")) &&
    ids.grid_import !== ids.grid_export &&
    result.grid_import != null &&
    result.grid_export != null
  ) {
    const splitEstimated =
      estimated.has("grid_import") || estimated.has("grid_export");
    // Prefer a complete measured import/export pair to a direct fallback.
    if (!splitEstimated || result.grid == null) {
      result.grid = balanceWatts(result.grid_import, -result.grid_export);
      if (splitEstimated) estimated.add("grid");
      else estimated.delete("grid");
    }
  }
  if (estimated.size) result.estimated = estimated;
  return result;
}

export function deviceRows(hass, inventory, attributes, powers, live) {
  const t = translate(hass);
  const health = list(attributes?.source_health);
  const loads = new Map(
    list(attributes?.loads).map((item) => [item.load_id, item]),
  );
  const cascades = new Map(
    list(attributes?.cascades).map((item) => [item.cascade_id, item]),
  );
  const parents = new Map();
  const names = new Map();
  for (const device of inventory.devices) {
    names.set(device.name, (names.get(device.name) ?? 0) + 1);
    if (device.kind !== "cascade") continue;
    for (const id of [...(device.members ?? []), device.terminal])
      if (id) parents.set(id, device);
  }
  return inventory.devices.map((device) => {
    const { id, kind, entities } = device;
    const parent = parents.get(id);
    const get = (role) => state(hass, device, role);
    const reading = get("grid_charge");
    const job = available(reading) ? reading.attributes?.grid_charge : null;
    const charge =
      job?.entry_id === inventory.entry_id && job.storage_id === id
        ? job
        : undefined;
    const load =
      loads.get(id) ??
      list(cascades.get(parent?.id)?.member_details).find(
        (member) => member.load_id === id,
      );
    const decision = attributes?.load_decisions?.[id];
    const cascade = cascades.get(id);
    const observation = load?.soc_observation;
    const socSource = get("soc");
    const raw = ["%", undefined].includes(
      socSource?.attributes?.unit_of_measurement,
    )
      ? measured(socSource)
      : undefined;
    const stale = Boolean(
      socSource?.attributes?.stale ||
      cascade?.aggregate_soc_stale ||
      load?.soc_stale,
    );
    const soc =
      kind === "main"
        ? raw
        : charge
          ? num(charge.soc)
          : stale
            ? undefined
            : raw;
    const stored =
      soc == null
        ? num(
            charge?.cached_soc ??
              observation?.soc_percent ??
              (stale ? raw : undefined),
          )
        : undefined;
    const cachedAt = charge?.cached_soc_at ?? observation?.observed_at;
    const level = soc ?? stored;
    const status = get("status") ?? get("phase");
    const fault =
      get("automation")?.attributes?.fault ||
      get("fault")?.state === "on" ||
      cascade?.fault ||
      ["error", "fault"].includes(status?.state);
    const pending = confirmationPending((decision ?? load)?.execution, load);
    const issue = powerIssue(load, get("warning")?.state === "on");
    const noReading = t("Keine Leistungsmessung", "No power reading");
    const inactive = issue === "offline";
    const disabled = load?.device_disabled === true;
    const problem = disabled
      ? ""
      : fault
        ? t("Störung", "Fault")
        : pending
          ? t("Bestätigung ausstehend", "Awaiting confirmation")
          : issue && !inactive
            ? issue === "card_power_draw_differs_from_expectation"
              ? t("Abweichende Leistung", "Unexpected power")
              : localize(hass, issue)
            : ["fault", "blocked", "expired"].includes(charge?.status)
              ? gridChargeText(hass, charge.status)
              : status?.state === "unavailable" ||
                  (kind === "appliance" &&
                    status?.state === "unknown" &&
                    !offlineAppliance(hass, device))
                ? t("Nicht erreichbar", "Unavailable")
                : "";
    function deviceReading(role) {
      const source = get(role);
      if (!live || !entities[role]) return { value: watts(source) };
      return liveReading(source, entities[role], null, health, {
        ...live,
        maxAge: kind === "appliance" ? 600000 : 300000,
        appliance: kind === "appliance",
        retainWithoutReport: true,
        allowFallback: !Object.entries(entities).some(
          ([other, id]) => other !== role && id === entities[role],
        ),
      });
    }
    const powerReading =
      kind === "main" && powers
        ? { value: powers.power, fallback: powers.estimated?.has("power") }
        : live && entities.power
          ? deviceReading("power")
          : { value: watts(get("power")) ?? num(charge?.power_w) };
    const inputReading = deviceReading("input_power");
    const outputReading = deviceReading("output_power");
    const power = powerReading?.value;
    const powerFallback = powerReading?.fallback;
    const measuredPower = powerFallback ? undefined : power;
    const active =
      !disabled &&
      (["charging", "starting"].includes(charge?.status) ||
        [
          "running",
          "waking",
          "waking_members",
          "root",
          "aux",
          "recovering",
          "proving",
          "testing_terminal",
        ].includes(status?.state) ||
        get("charging")?.state === "on" ||
        (["storage", "load"].includes(kind) && measuredPower > 0) ||
        (kind === "main" && Boolean(measuredPower)));
    const planned = Boolean(
      !disabled &&
      (charge?.active ||
        load?.planned_energy_kwh > 0 ||
        cascade?.planned_root_energy_kwh > 0 ||
        cascade?.planned_aux_energy_kwh > 0),
    );
    const label = disabled
      ? localize(hass, "card_device_disabled")
      : problem ||
        (inactive
          ? noReading
          : offlineAppliance(hass, device)
            ? t(
                "Offline · kein aktueller Programmstatus",
                "Offline · no current program status",
              )
            : charge?.active
              ? gridChargeText(hass, charge.status, "unknown_status")
              : available(status)
                ? (hass.formatEntityState?.(status) ?? status.state)
                : get("automation")?.state === "off"
                  ? t("Manuelle Steuerung aktiv", "Manual control active")
                  : kind === "main" && measuredPower
                    ? measuredPower > 0
                      ? t("Lädt", "Charging")
                      : t("Entlädt", "Discharging")
                    : active
                      ? t("Eingeschaltet", "On")
                      : planned
                        ? t("Geplant", "Planned")
                        : measuredPower === 0 || get("input")?.state === "off"
                          ? t("Inaktiv", "Inactive")
                          : t(
                              "Keine aktuelle Rückmeldung",
                              "No current feedback",
                            ));
    const storedText =
      stored != null
        ? t("Letzter Stand", "Last reading") + " · " + moment(hass, cachedAt)
        : "";
    return {
      ...device,
      displayName:
        names.get(device.name) > 1
          ? device.name + " · " + id
          : device.name || id,
      entities,
      parent,
      charge,
      load,
      decision,
      cascade,
      problem,
      // Detailed load protection notices are already visible above every tab.
      reported:
        !fault &&
        (pending || (load?.power_warning && !inactive)) &&
        !!loads.get(id),
      active,
      planned,
      label,
      level: level >= 0 && level <= 100 ? level : undefined,
      storedText,
      power,
      powerFallback,
      inputPower: inputReading?.value,
      inputPowerFallback: inputReading?.fallback,
      outputPower: outputReading?.value,
      outputPowerFallback: outputReading?.fallback,
    };
  });
}

export function deviceLabel(row) {
  return esc(row.displayName || row.name || row.id);
}
export function deviceValue(hass, row) {
  if (row.level != null) return quantity(hass, row.level, "%");
  if (row.power != null)
    return devicePowerValue(hass, row.power, row.powerFallback);
  const remaining = state(hass, row, "remaining");
  return available(remaining) ? quantity(hass, remaining.state, "min", 0) : "";
}
export function devicePowerValue(hass, value, fallback) {
  const formatted = quantity(hass, value, "W", 0);
  if (!fallback) return formatted;
  return `<span title="${esc(localize(hass, "card_power_reporting_gap"))}">≈ ${formatted}</span>`;
}
export function upcoming(hass, rows, attributes, now) {
  const t = translate(hass);
  const events = [];
  function add(value, title, action, fallback) {
    const time = Date.parse(value);
    if (Number.isFinite(time) && time > now)
      events.push({ time, title, action, fallback });
  }
  for (const row of rows) {
    if (row.charge?.active) {
      add(
        row.charge.planned_start,
        row.displayName,
        t("Netzladung vorgesehen", "Grid charging scheduled"),
        chargePath(row.id),
      );
      add(
        row.charge.planned_end,
        row.displayName,
        t("Voraussichtliches Ladeende", "Expected charge end"),
        chargePath(row.id),
      );
    }
    const finish = state(hass, row, "expected_end");
    if (available(finish))
      add(
        finish.state,
        row.displayName,
        t("Voraussichtliches Programmende", "Expected finish"),
        devicePath(row.id),
      );
    let end;
    for (const block of list(row.load?.schedule)) {
      if (block.on === false || block.active === false) continue;
      if (Date.parse(block.start) !== end)
        add(
          block.start,
          row.displayName,
          t("Überschuss nutzen", "Use surplus"),
          devicePath(row.id),
        );
      end = Date.parse(block.end);
    }
  }
  let previous;
  for (const block of list(attributes?.switching_schedule)) {
    if (previous && Date.parse(previous.end) === Date.parse(block.start)) {
      for (const [key, label] of [
        ["inverter_on", t("Wechselrichter", "Inverter")],
        ["dc24_on", "24 V"],
        ["dc48_on", "48 V"],
      ]) {
        if (typeof block[key] === "boolean" && previous[key] === !block[key])
          add(
            block.start,
            label,
            block[key]
              ? t("Einschalten", "Turn on")
              : t("Ausschalten", "Turn off"),
          );
      }
    }
    previous = block;
  }
  return events.sort((a, b) => a.time - b.time).slice(0, 5);
}

function chargingPathDevices(rows, target) {
  const chain = target.parent ?? (target.kind === "cascade" ? target : null);
  if (!chain) return [target];
  const ids = [...(chain.members ?? []), chain.terminal];
  return [chain, ...rows.filter((row) => ids.includes(row.id))];
}

export function affectedChargingOrders(rows, device) {
  return rows.filter(
    (target) =>
      target.charge?.active &&
      chargingPathDevices(rows, target).some((row) => row.id === device.id),
  );
}

export function deviceControlState(hass, row, role) {
  const source = state(hass, row, role);
  if (
    !source ||
    !available(source) ||
    source.attributes?.assumed_state ||
    source.attributes?.restored
  )
    return;
  return source.state;
}

export function gridChargeBlock(context, target) {
  const { hass, rows, deviceCommands } = context;
  const t = translate(hass);
  if (
    target.capabilities != null &&
    target.cascade_managed &&
    !target.parent?.path_complete
  )
    return t(
      "Netzladung gesperrt: Ladeweg unvollständig",
      "Grid charging locked: route incomplete",
    );
  const actors = chargingPathDevices(rows, target).filter(
    (row) => ["storage", "load"].includes(row.kind) && row.capabilities != null,
  );
  if (actors.some((row) => deviceCommands?.get(row.id)?.busy))
    return t("Warte auf Gerätezustand", "Waiting for device state");
  const manual = actors.find(
    (row) => deviceControlState(hass, row, "automation") !== "on",
  );
  if (manual)
    return manual.id === target.id
      ? t(
          "Für einen Ladeauftrag bitte auf „Automatik“ wechseln.",
          "Switch to Automatic to create a charging order.",
        )
      : `${manual.displayName} · ${t("Netzladung nur in Automatik", "Grid charging requires Automatic mode")}`;
  return "";
}

export function chargingTargets(context) {
  const { hass, rows } = context;
  const t = translate(hass);
  return rows
    .filter((row) => row.charge)
    .map((row) => {
      const target = row.charge;
      const info = [];
      if (row.parent?.path_complete) {
        const path = row.parent.members.slice(
          0,
          row.parent.members.indexOf(row.id),
        );
        const through = path.map(
          (id) => rows.find((r) => r.id === id)?.displayName,
        );
        if (through.length)
          info.push(t("Ladeweg über ", "Charging via ") + through.join(" → "));
      } else if (row.cascade_managed)
        info.push(t("Ladeweg unvollständig", "Route incomplete"));
      info.push(t("Ziel", "Target") + " · " + row.displayName);
      const soc = state(hass, row, "soc");
      const cached = target.soc == null;
      const when = cached
        ? target.cached_soc_at
        : (soc?.last_reported ?? soc?.last_updated);
      info.push(
        (cached
          ? t("Letzter Stand", "Last reading")
          : t("SoC-Messung", "SOC reading")) +
          " · " +
          moment(hass, when),
      );
      return {
        ...target,
        name: row.displayName,
        panelContext: info.join(" · "),
        panelBlock: gridChargeBlock(context, row),
      };
    });
}
