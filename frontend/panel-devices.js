import { programLabel } from "./program-label.js";
import { gridChargeRange } from "./grid-charge-view.js";
import { esc } from "./shared.js";
import { quantity } from "./presentation.js";
import {
  available,
  base,
  chargePath,
  deviceLabel,
  devicePath,
  devicePowerValue,
  deviceValue,
  gridChargeBlock,
  icon,
  moment,
  state,
  translate,
} from "./panel-model.js";
import {
  executionLines,
  inputControlReport,
  storageReport,
} from "./reports.js";
import { actions, refreshSoc } from "./panel-operations.js";
import { powerGuidance } from "./collection.js";
import {
  deviceControls,
  haDeviceLink,
  usesDeviceControls,
} from "./panel-device-controls.js";

const kinds = {
  main: ["Hauptspeicher", "Main battery"],
  load: ["Verbraucher", "Load"],
  storage: ["Speicher", "Battery"],
  cascade: ["Kaskade", "Cascade"],
  appliance: ["Haushaltsgerät", "Appliance"],
};
const symbols = {
  main: "home-battery-outline",
  storage: "battery-medium",
  load: "power-socket-eu",
  cascade: "layers-triple-outline",
  appliance: "washing-machine",
};
function matchesFilter(row, filter) {
  switch (filter) {
    case "active":
      return row.active;
    case "planned":
      return row.planned;
    case "issues":
      return !!row.problem;
    case "loads":
      return ["load", "storage"].includes(row.kind);
    case "appliances":
      return row.kind === "appliance";
    case "cascades":
      return row.kind === "cascade" || !!row.parent;
    default:
      return true;
  }
}
export function deviceFilters({ hass, rows }, filter) {
  const t = translate(hass);
  const options = [
    ["", t("Alle", "All")],
    ["active", t("Aktiv", "Active")],
    ["planned", t("Geplant", "Planned")],
    ["issues", t("Hinweise", "Alerts")],
    ["cascades", t("Kaskaden", "Cascades")],
    ["loads", t("Verbraucher", "Loads")],
    ["appliances", t("Haushaltsgeräte", "Appliances")],
  ];
  return options
    .map(([key, label], index) => {
      const count = rows.filter((row) => matchesFilter(row, key)).length;
      if (index > 3 && !count && key !== filter) return "";
      return `<a data-focus-key="filter-${key}" href="${base}/devices${key ? "/" + key : ""}" ${filter === key ? 'aria-current="page"' : ""}>${label} <span>${count}</span></a>`;
    })
    .join("");
}
function meter(row) {
  if (!Number.isFinite(row.level)) return "";
  const target = row.charge?.active && row.charge.target_soc;
  return `<span class="device-meter" aria-hidden="true"><span style="width:${row.level}%"></span>${Number.isFinite(target) && target >= 0 && target <= 100 ? `<i style="left:${target}%"></i>` : ""}</span>`;
}
function badge(row) {
  return `<span class="device-symbol">${icon(symbols[row.kind])}</span>`;
}
function entry({ hass }, row, child = false) {
  const t = translate(hass);
  const note =
    row.charge?.active && Number.isFinite(row.charge.target_soc)
      ? t("Ziel ", "Target ") + quantity(hass, row.charge.target_soc, "%")
      : row.kind === "appliance" && available(state(hass, row, "program"))
        ? programLabel(state(hass, row, "program").state, hass.language)
        : "";
  return `<a class="device ${child ? "child" : ""}" data-kind="${esc(row.kind)}" href="${devicePath(row.id)}" data-focus-key="list-${esc(row.id)}">
 ${badge(row)}<span><b>${deviceLabel(row)}</b><small class="${row.problem ? "fault" : ""}">${row.problem ? icon("alert-outline") : ""}${esc(row.label)}${note ? " · " + esc(note) : ""}</small>${row.storedText ? `<small>${esc(row.storedText)}</small>` : ""}</span>
 <strong>${deviceValue(hass, row)}${meter(row)}</strong>${icon("chevron-right")}</a>`;
}
function members(rows, row) {
  return [...(row.members ?? []), row.terminal]
    .map((id) => rows.find((r) => r.id === id))
    .filter(Boolean);
}
export function deviceList(context, filter, query) {
  const { hass, rows } = context;
  const t = translate(hass);
  const term = query.toLowerCase().trim();
  const include = (row) =>
    matchesFilter(row, filter) &&
    [
      row.name,
      row.id,
      t(...kinds[row.kind]),
      row.parent?.name,
      ...Object.values(row.entities),
    ].some((value) => value?.toLowerCase().includes(term));
  const groups = [
    [["main", "storage"], t("Speicher", "Batteries")],
    [["cascade"], t("Kaskaden", "Cascades")],
    [["load"], t("Überschussverbraucher", "Surplus loads")],
    [["appliance"], t("Haushaltsgeräte", "Appliances")],
  ];
  return (
    groups
      .map(([types, title]) => {
        const content = rows
          .filter((row) => !row.parent && types.includes(row.kind))
          .map((row) => {
            const children = members(rows, row).filter(include);
            if (!include(row) && !children.length) return "";
            return (
              (include(row)
                ? entry(context, row)
                : `<div class="device-context">${deviceLabel(row)}</div>`) +
              children.map((child) => entry(context, child, true)).join("")
            );
          })
          .join("");
        return content
          ? `<section class="device-group surface"><h2>${title}</h2>${content}</section>`
          : "";
      })
      .join("") ||
    `<p role="status">${t("Keine passenden Geräte", "No matching devices")}</p>`
  );
}

function path({ rows, hass }, parent, selected) {
  const t = translate(hass);
  const chain = members(rows, parent);
  if (!chain.length) return "";
  const parts = chain.map((row, index) => {
    const target = row.charge?.active;
    const pass =
      !target && chain.slice(index + 1).some((r) => r.charge?.active);
    const input = state(hass, row, "input");
    const label = target
      ? t("Ladeziel", "Target") +
        " " +
        quantity(hass, row.charge.target_soc, "%")
      : pass && parent.path_complete
        ? t("Durchleitung geplant", "Pass-through planned")
        : row.label;
    return `<a data-focus-key="path-${esc(row.id)}" ${row.id === selected.id ? 'aria-current="page"' : ""} href="${devicePath(row.id)}"><b>${deviceLabel(row)}</b><small>${esc(label)}</small>
        ${input ? `<small>${t("Eingang", "Input")} · ${esc(hass.formatEntityState?.(input) ?? input.state)}</small>` : ""}
        ${row.inputPower != null ? `<small>${devicePowerValue(hass, row.inputPower, row.inputPowerFallback)}</small>` : ""}</a>`;
  });
  return `<section class="device-path"><h3>${selected.id === parent.id ? t("Energiepfad", "Power path") : `<a href="${devicePath(parent.id)}">${deviceLabel(parent)} ${icon("chevron-right")}</a>`}</h3>
    ${parent.path_complete ? "" : `<p>${t("Pfad nur teilweise verfügbar", "Only part of this path is available")}</p>`}
    <div class="chain">${parent.path_complete ? t("Netz / PV", "Grid / PV") + icon("chevron-right") : ""}${parts.join(parent.path_complete ? icon("chevron-right") : "")}</div></section>`;
}
export function entities({ hass }, row, embedded = false) {
  const t = translate(hass);
  return `<details class="${embedded ? "device-readings" : "surface"}" data-view-key="entities"><summary>${t("Messwerte und HA-Details", "Readings and HA details")}</summary>
    ${[...new Set(Object.values(row.entities))]
      .map((id) => {
        const source = hass.states[id];
        return `<button type="button" class="reading" data-more="${esc(id)}" data-focus-key="more-${esc(id)}" ${source ? "" : "disabled"}>
        <span>${esc(source?.attributes?.friendly_name ?? id)}<small>${esc(id)}</small></span>
        <span>${source ? esc(hass.formatEntityState?.(source) ?? source.state) : "—"}<small>${moment(hass, source?.last_reported ?? source?.last_updated)}</small></span></button>`;
      })
      .join("")}</details>`;
}
function facts({ hass, powers, plan }, row) {
  const t = translate(hass);
  const facts = [];
  function add(label, value) {
    if (value) facts.push(`<div><dt>${label}</dt><dd>${value}</dd></div>`);
  }
  function reading(role, de, en, showMissing = false) {
    const source = state(hass, row, role);
    if (!source) {
      if (showMissing && row.entities[role]) add(t(de, en), "—");
      return;
    }
    const formatted =
      hass.formatEntityState?.(source) ??
      (source.state === "on"
        ? t("Ein", "On")
        : source.state === "off"
          ? t("Aus", "Off")
          : null) ??
      [source.state, source.attributes?.unit_of_measurement]
        .filter(Boolean)
        .join(" ");
    add(
      t(de, en),
      available(source)
        ? esc(
            role === "program"
              ? programLabel(source.state, hass.language)
              : formatted,
          )
        : "—",
    );
  }
  const watts = (value, fallback) => devicePowerValue(hass, value, fallback);
  if (row.level != null && row.power != null)
    add(t("Leistung", "Power"), watts(row.power, row.powerFallback));
  if (row.inputPower != null && row.entities.input_power !== row.entities.power)
    add(
      t("Eingangsleistung", "Input power"),
      watts(row.inputPower, row.inputPowerFallback),
    );
  if (row.kind === "storage" && row.entities.output_power)
    add(
      t("Ausgangsleistung", "Output power"),
      watts(row.outputPower, row.outputPowerFallback),
    );
  if (row.kind === "main") {
    if (row.entities.voltage48)
      add(
        t("Batteriespannung", "Battery voltage"),
        quantity(hass, powers?.voltage48, "V"),
      );
    if (plan)
      reading(
        "inverter",
        "Wechselrichter · Empfehlung",
        "Inverter recommendation",
      );
  }
  if (row.kind === "appliance") {
    reading("program", "Programm", "Program");
    if (row.power != null || row.level != null)
      reading("remaining", "Restzeit", "Time left");
    reading("expected_end", "Voraussichtliches Ende", "Expected finish");
    reading("cycle_energy", "Verbrauch im Programm", "Cycle energy");
    reading("planning_duration", "Geplante Laufzeit", "Planned duration");
    reading("planning_energy", "Geplante Energie", "Planned energy");
    reading("learning", "Lernstand", "Learning status");
  }
  if (!usesDeviceControls(row)) {
    reading("input", "Eingang", "Input");
    reading("output", "Ausgang", "Output");
  }
  reading("charge_enable", "Ladefreigabe", "Charge enable", true);
  reading("charging", "Laderückmeldung", "Charging feedback", true);
  reading("runtime", "Laufzeit", "Runtime");
  if (plan && Number.isFinite(row.load?.planning_power_w))
    add(
      t("Planungsleistung", "Planning power"),
      watts(
        row.load.planning_power_w,
        row.load.planning_power_source === "sensor_absence",
      ),
    );

  if (Number.isFinite(row.load?.planned_energy_kwh))
    add(
      t("Geplante Energie", "Planned energy"),
      quantity(hass, row.load.planned_energy_kwh, "kWh", 3),
    );
  if (
    row.load?.schedule?.length &&
    !row.load.device_disabled &&
    Array.isArray(row.load.schedule)
  ) {
    const start = row.load.schedule.find(
      (block) =>
        block &&
        block.active !== false &&
        block.on !== false &&
        Date.parse(block.start) > Date.now(),
    )?.start;
    if (start) add(t("Nächster Start", "Next start"), moment(hass, start));
  }
  if (row.kind === "cascade") {
    for (const [key, de, en] of [
      ["planned_root_energy_kwh", "Netz / PV", "Grid / PV"],
      ["planned_aux_energy_kwh", "Aus Speichern", "From batteries"],
    ]) {
      if (Number.isFinite(row.cascade?.[key]))
        add(
          t(de, en) + " · " + t("Plan", "Plan"),
          quantity(hass, row.cascade[key], "kWh", 3),
        );
    }
  }
  return facts.length ? `<dl class="device-facts">${facts.join("")}</dl>` : "";
}

function charging(context, row) {
  const { hass } = context;
  if (!row.entities.grid_charge) return "";
  const t = translate(hass);
  const job = row.charge;
  const details = [];
  if (job?.active) {
    if (Number.isFinite(job.target_soc))
      details.push(t("Ziel ", "Target ") + quantity(hass, job.target_soc, "%"));
    if (job.planned_start && job.planned_end)
      details.push(gridChargeRange(hass, job.planned_start, job.planned_end));
    if (Number.isFinite(job.need_wh))
      details.push(
        t("Bedarf ", "Needed ") + quantity(hass, job.need_wh / 1000, "kWh", 2),
      );
    if (Number.isFinite(job.cost_eur))
      details.push(
        t("Kosten ca. ", "Est. cost ") +
          quantity(hass, job.cost_eur, "€", 2, true),
      );
  }
  const blocked = gridChargeBlock(context, row);
  if (blocked && !job?.active)
    return `<p class="device-charge" role="status">${esc(blocked)}</p>`;
  return `<a class="jump device-charge" data-focus-key="detail-charge" href="${chargePath(row.id)}">${icon("battery-charging-outline")}<span>${t("Netzladung", "Grid charging")}${details.length ? `<small>${esc(details.join(" · "))}</small>` : ""}</span>${icon("chevron-right")}</a>`;
}

export function deviceDetail(context, row, filter = "") {
  const { hass } = context;
  const t = translate(hass);
  const parent = row.kind === "cascade" ? row : row.parent;
  const info = row.load ?? row.cascade;
  const lines = executionLines(
    hass,
    row.decision?.execution ?? info?.execution,
    row.load,
  );
  const switches =
    deviceControls(context, row) + actions(context, [row], false, true);
  const upkeep = actions(context, [row], true, true);
  const advice = powerGuidance(hass, row.load);
  const back =
    base + "/devices" + (filter ? "/" + encodeURIComponent(filter) : "");
  return `<a class="jump device-back" data-focus-key="back" href="${back}">${icon("arrow-left")}${t("Zur Geräteliste", "Back to devices")}</a>
 <article class="surface device-sheet" data-kind="${esc(row.kind)}">
 <div class="device-head">${badge(row)}<div><small>${t(...kinds[row.kind])}</small><h2>${deviceLabel(row)}</h2></div>
 <strong>${deviceValue(hass, row)}</strong></div>
 ${meter(row)}
 <div class="device-state ${row.problem ? "fault" : ""}">${icon(row.problem ? "alert-outline" : row.active ? "flash" : row.planned ? "calendar-clock" : "information-outline")}<span>${esc(row.label)}${row.storedText ? `<small>${esc(row.storedText)}</small>` : ""}</span></div>
 ${refreshSoc(context, row, true)}
 ${advice ? `<p>${esc(advice)}</p>` : ""}
 ${facts(context, row)}
 ${lines.map((line) => `<p>${line}</p>`).join("")}
 ${row.kind === "main" && row.entities.forecast ? `<a class="jump" data-focus-key="device-plan" href="${base}/plan">${icon("chart-line")}${t("SoC-Prognose", "SoC forecast")}${icon("chevron-right")}</a>` : ""}
 ${switches ? `<section class="device-controls"><h3>${t("Steuerung", "Controls")}</h3>${switches}</section>` : ""}
 ${charging(context, row)}
 ${parent ? path(context, parent, row) : ""}
 ${inputControlReport(hass, row.decision?.input_control ?? info?.input_control)}
 ${storageReport(hass, row.decision?.storage ?? info?.storage)}
 ${haDeviceLink(hass, row)}
 ${Object.keys(row.entities).length ? entities(context, row, true) : ""}
 ${upkeep ? `<details data-view-key="device-upkeep"><summary>${t("Wartung und manuelle Eingriffe", "Maintenance and manual control")}</summary>${upkeep}</details>` : ""}
 </article>`;
}
