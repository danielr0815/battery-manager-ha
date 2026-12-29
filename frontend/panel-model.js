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
export function watts(entity) {
  const number = measured(entity);
  const unit = entity?.attributes?.unit_of_measurement;
  if (number !== undefined && ["kW", "W"].includes(unit))
    return number * (unit === "kW" ? 1000 : 1);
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

export function powerFlow(
  hass,
  main,
  attributes,
  now = Date.now(),
  expire = () => {},
) {
  const result = {};
  for (const role of [
    "grid",
    "grid_import",
    "grid_export",
    "pv",
    "house",
    "power",
    "dc24",
    "dc48",
    "pv_generation",
    "ac_input",
    "ac_output",
    "psu24",
    "psu48",
  ]) {
    const source = state(hass, main, role);
    const value = watts(source);
    if (
      value == null ||
      (value < 0 && !["power", "grid", "ac_input", "ac_output"].includes(role))
    )
      continue;
    const publication = Date.parse(source.last_reported ?? source.last_updated);
    const health = list(attributes?.source_health).filter(
      (row) => row.entity_id === main.entities[role],
    );
    if (
      health.some(
        (row) =>
          row.status !== "available" &&
          !(publication > Date.parse(row.reported_at)),
      )
    )
      continue;
    // HA can omit last_reported from state subscriptions. A newer healthy
    // publication of the same value still proves the source is reporting.
    const reported = Math.max(
      publication || 0,
      ...health.map((row) => Date.parse(row.reported_at) || 0),
    );
    const maxAge = [
      "grid",
      "power",
      "ac_input",
      "ac_output",
      "psu24",
      "psu48",
    ].includes(role)
      ? 30000
      : role === "pv_generation"
        ? 60000
        : 300000;
    if (!reported || reported > now || now - reported > maxAge) continue;
    expire(reported + maxAge + 1);
    result[role] = value;
  }
  const ids = main?.entities ?? {};
  if (!ids.pv && result.pv_generation != null) result.pv = result.pv_generation;
  // Same signed AC boundary as LiveAC.measured_demand. PV generation is
  // not proof of AC coupling. Do not invent gross house demand by adding it.
  if (
    !ids.house &&
    ids.ac_grid &&
    ids.ac_grid === ids.grid &&
    new Set([ids.grid, ids.ac_input, ids.ac_output]).size === 3 &&
    [result.grid, result.ac_output, result.ac_input].every(Number.isFinite)
  )
    result.residual = Math.max(
      0,
      result.grid + result.ac_output - result.ac_input,
    );
  if (
    result.grid == null &&
    result.grid_import != null &&
    result.grid_export != null
  )
    result.grid = result.grid_import - result.grid_export;
  return result;
}

export function deviceRows(hass, inventory, attributes, powers) {
  const t = translate(hass);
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
    const problem = fault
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
    const power =
      kind === "main" && powers
        ? powers.power
        : (watts(get("power")) ?? num(charge?.power_w));
    const active =
      ["charging", "starting"].includes(charge?.status) ||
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
      (["storage", "load"].includes(kind) && power > 0) ||
      (kind === "main" && Boolean(power));
    const planned = Boolean(
      charge?.active ||
      load?.planned_energy_kwh > 0 ||
      cascade?.planned_root_energy_kwh > 0 ||
      cascade?.planned_aux_energy_kwh > 0,
    );
    const label =
      problem ||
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
                ? t("Automatik aus", "Automation off")
                : kind === "main" && power
                  ? power > 0
                    ? t("Lädt", "Charging")
                    : t("Entlädt", "Discharging")
                  : active
                    ? t("Eingeschaltet", "On")
                    : planned
                      ? t("Geplant", "Planned")
                      : power === 0 || get("input")?.state === "off"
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
    };
  });
}

export function deviceLabel(row) {
  return esc(row.displayName || row.name || row.id);
}
export function deviceValue(hass, row) {
  if (row.level != null) return quantity(hass, row.level, "%");
  if (row.power != null) return quantity(hass, row.power, "W", 0);
  const remaining = state(hass, row, "remaining");
  return available(remaining) ? quantity(hass, remaining.state, "min", 0) : "";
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

export function chargingTargets({ hass, rows }) {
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
      };
    });
}
