import { esc } from "./shared.js";
import { quantity } from "./presentation.js";
import {
  base,
  chargePath,
  deviceLabel,
  devicePath,
  devicePowerValue,
  deviceValue,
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
export function deviceFilters({ hass, rows }, filter) {
  const t = translate(hass);
  const items = [
    ["", t("Alle", "All")],
    ["active", t("Aktiv", "Active")],
    ["planned", t("Geplant", "Planned")],
    ["issues", t("Hinweise", "Alerts")],
  ];
  if (rows.some((r) => r.kind === "cascade"))
    items.push(["cascades", t("Kaskaden", "Cascades")]);
  if (rows.some((r) => ["storage", "load"].includes(r.kind)))
    items.push(["loads", t("Verbraucher", "Loads")]);
  if (rows.some((r) => r.kind === "appliance"))
    items.push(["appliances", t("Haushaltsgeräte", "Appliances")]);
  return items
    .map(
      ([id, text]) =>
        `<a href="${base}/devices${id ? "/" + id : ""}" ${id === filter ? 'aria-current="page"' : ""}>${text}</a>`,
    )
    .join("");
}
function entry({ hass }, row, child = false) {
  return `<a class="device ${child ? "child" : ""}" href="${devicePath(row.id)}" data-focus-key="list-${esc(row.id)}">
    ${icon(symbols[row.kind])}<span><b>${deviceLabel(row)}</b><small class="${row.problem ? "fault" : ""}">${esc(row.label)}${row.storedText ? " · " + esc(row.storedText) : ""}</small></span><strong>${deviceValue(hass, row)}</strong>${icon("chevron-right")}</a>`;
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
  const match = (row) =>
    [
      row.name,
      row.id,
      t(...kinds[row.kind]),
      row.parent?.name,
      ...Object.values(row.entities),
    ].some((value) => value?.toLowerCase().includes(term));
  const include = (row) =>
    match(row) &&
    {
      active: row.active,
      planned: row.planned,
      issues: Boolean(row.problem),
      loads: ["load", "storage"].includes(row.kind),
      appliances: row.kind === "appliance",
      cascades: row.kind === "cascade" || !!row.parent,
      "": true,
    }[filter];
  const result = [];
  for (const row of rows.filter((r) => !r.parent)) {
    const children = members(rows, row).filter(include);
    if (!include(row) && !children.length) continue;
    result.push(
      entry(context, row),
      ...children.map((child) => entry(context, child, true)),
    );
  }
  return (
    result.join("") ||
    `<p>${t("Keine passenden Geräte", "No matching devices")}</p>`
  );
}

function path({ rows, hass }, parent) {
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
    return `<a href="${devicePath(row.id)}"><b>${deviceLabel(row)}</b><small>${esc(label)}</small>
        ${input ? `<small>${t("Eingang", "Input")} · ${esc(hass.formatEntityState?.(input) ?? input.state)}</small>` : ""}
        ${row.inputPower != null ? `<small>${devicePowerValue(hass, row.inputPower, row.inputPowerFallback)}</small>` : ""}</a>`;
  });
  return `<section class="surface"><h2>${deviceLabel(parent)}</h2>
    ${parent.path_complete ? "" : `<p>${t("Pfad nur teilweise verfügbar", "Only part of this path is available")}</p>`}
    <div class="chain">${parent.path_complete ? t("Netz / PV", "Grid / PV") + icon("chevron-right") : ""}${parts.join(parent.path_complete ? icon("chevron-right") : "")}</div></section>`;
}
export function entities({ hass }, row) {
  const t = translate(hass);
  return `<details class="surface" data-view-key="entities"><summary>${t("Messwerte und HA-Details", "Readings and HA details")}</summary>
    ${[...new Set(Object.values(row.entities))]
      .map((id) => {
        const source = hass.states[id];
        return `<button type="button" class="reading" data-more="${esc(id)}" data-focus-key="more-${esc(id)}" ${source ? "" : "disabled"}>
        <span>${esc(source?.attributes?.friendly_name ?? id)}<small>${esc(id)}</small></span>
        <span>${source ? esc(hass.formatEntityState?.(source) ?? source.state) : "—"}<small>${moment(hass, source?.last_reported ?? source?.last_updated)}</small></span></button>`;
      })
      .join("")}</details>`;
}
export function deviceDetail(context, row) {
  const { hass } = context;
  const t = translate(hass);
  const parent = row.kind === "cascade" ? row : row.parent;
  const decision = row.decision ?? row.load ?? row.cascade;
  const lines = executionLines(hass, decision?.execution, row.load);
  if (decision?.input_control)
    lines.push(inputControlReport(hass, decision.input_control));
  if (decision?.storage) lines.push(storageReport(hass, decision.storage));
  const status = actions(context, [row]);
  const advice = powerGuidance(hass, row.load);
  return `<a class="jump" href="${base}/devices">${icon("arrow-left")}${t("Alle Geräte", "All devices")}</a>
    <section class="surface"><div class="spread"><h2>${deviceLabel(row)}</h2><strong>${deviceValue(hass, row)}</strong></div>
    <p>${t(...kinds[row.kind])} · ${esc(row.label)}</p>
    ${row.storedText ? `<p>${esc(row.storedText)}</p>` : ""}
    ${refreshSoc(context, row, true)}
    ${advice ? `<p>${esc(advice)}</p>` : ""}
    ${row.power != null ? `<p>${t("Leistung", "Power")} · ${devicePowerValue(hass, row.power, row.powerFallback)}</p>` : ""}
    ${row.load?.planning_power_source === "sensor_absence" && Number.isFinite(row.load.planning_power_w) ? `<p>${t("Planungsleistung", "Planning power")} · ${devicePowerValue(hass, row.load.planning_power_w, true)}</p>` : ""}
    ${row.entities.grid_charge ? `<a class="jump" href="${chargePath(row.id)}">${t("Netzladung", "Grid charging")}${icon("chevron-right")}</a>` : ""}
    ${lines.map((line) => `<p>${line}</p>`).join("")}${status}</section>
    ${parent ? path(context, parent) : ""}${entities(context, row)}`;
}
