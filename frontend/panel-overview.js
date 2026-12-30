import { esc } from "./shared.js";
import { quantity } from "./presentation.js";
import { selectionTime } from "./time.js";
import {
  base,
  devicePath,
  deviceValue,
  deviceLabel,
  icon,
  state,
  translate,
  upcoming,
} from "./panel-model.js";
import { protectionNotices } from "./collection.js";
import { refreshSoc } from "./panel-operations.js";
import { dayBalance } from "./day-balance.js";

export function notices({ hass, rows, attributes, quality, main }) {
  const t = translate(hass);
  const notices = [];
  if (rows.some((row) => row.source_renamed))
    notices.push(
      `<a href="${hass.user?.is_admin ? "/config/integrations/integration/battery_manager" : base + "/devices"}">${icon("alert-outline")}${t("Quelle umbenannt. Zuordnung für die Steuerung in der Einrichtung prüfen.", "Source renamed. Check the control binding in integration settings.")}${icon("chevron-right")}</a>`,
    );
  if (!attributes && main?.entities.forecast) {
    const status = quality.info.status;
    notices.push(
      `<a href="${base}/operations">${icon("chart-timeline-variant")}${status === "recalculating" ? t("Neuberechnung läuft", "Recalculating") : t("Kein gültiger Plan. Quellen prüfen", "No valid plan. Check inputs")}${icon("chevron-right")}</a>`,
    );
  }
  const warnings = rows.filter((row) => row.problem && !row.reported);
  if (warnings.length)
    notices.push(
      `<a href="${base}/devices/issues">${icon("alert-outline")}${deviceLabel(warnings[0])} · ${esc(warnings[0].problem)}${warnings.length > 1 ? ` (+${warnings.length - 1})` : ""}${icon("chevron-right")}</a>`,
    );
  const pending = state(hass, main, "vacation");
  if (pending?.state === "on")
    notices.push(
      `<a href="${base}/operations">${icon("beach")}${t("Urlaubsmodus aktiv", "Vacation mode active")}${icon("chevron-right")}</a>`,
    );
  return notices.join("");
}

export function allProtection({ hass, attributes, rows }) {
  if (!attributes) return "";
  return protectionNotices(
    hass,
    [attributes.loads, attributes.cascades].flatMap((items) =>
      Array.isArray(items) ? items.filter(Boolean) : [],
    ),
    attributes.load_decisions,
    (item) => {
      const id = item.load_id || item.cascade_id;
      return id && rows?.some((row) => row.id === id) ? devicePath(id) : "";
    },
  );
}

function energy({ hass, main, powers }) {
  const t = translate(hass);
  const nodes = [
    ["pv", t("Solar", "Solar"), 1],
    [
      "grid",
      powers.grid < 0
        ? t("Einspeisung", "Export")
        : powers.grid > 0
          ? t("Netzbezug", "Import")
          : t("Netz", "Grid"),
      1,
    ],
    ["house", t("Haus", "House"), -1],
    [
      "power",
      powers.power > 0
        ? t("Laden", "Charging")
        : powers.power < 0
          ? t("Entladen", "Discharging")
          : t("Batterie", "Battery"),
      -1,
    ],
  ].filter(
    ([role]) =>
      main?.entities[role] ||
      (role === "pv" && main?.entities.pv_generation) ||
      (role === "grid" &&
        main?.entities.grid_import &&
        main?.entities.grid_export),
  );
  const pathsMeasured = [
    ["residual", t("AC-Restlast (berechnet)", "Net AC demand (calculated)")],
    ["psu24", t("24 V · AC-Aufnahme", "24 V · AC input")],
    ["dc24", t("24 V · DC-Abgabe", "24 V · DC output")],
    ["psu48", t("48 V · AC-Aufnahme", "48 V · AC input")],
    ["dc48", t("48 V · DC-Abgabe", "48 V · DC output")],
  ].filter(([role]) =>
    role === "residual"
      ? !main?.entities.house &&
        main?.entities.ac_grid &&
        main?.entities.ac_input &&
        main?.entities.ac_output
      : main?.entities[role],
  );
  if (!nodes.length && !pathsMeasured.length) return "";
  // Each leg describes a meter relative to the bus, never a reconstructed
  // source-to-consumer allocation. Suppress arrows for contradictory evidence.
  const possible = nodes.filter(([role]) => powers[role] != null);
  const direction = ([role, , sign]) => Math.sign(powers[role]) * sign;
  const flow =
    possible.some((node) => direction(node) > 0) &&
    possible.some((node) => direction(node) < 0);
  // A line without an arrow denotes a connected meter, never an inferred
  // transfer. The centre is a junction, not another consumption meter.
  if (powers.residual != null)
    nodes.push(["residual", t("AC-Restlast*", "Net AC demand*"), -1]);
  const house = nodes.some(([role]) => role === "house" || role === "residual");
  const solar = nodes.some(([role]) => role === "pv");
  const paths = {
    pv: "M200 86V124",
    grid: "M112 154H170",
    house: "M288 154H230",
    residual: "M288 154H230",
    power: house ? "M200 222V184" : "M288 154H230",
  };
  const symbols = {
    pv: '<circle cx="12" cy="12" r="4.5"/><path d="M12 1v3m0 16v3M1 12h3m16 0h3M4 4l2 2m12 12 2 2M4 20l2-2M18 6l2-2"/>',
    grid: '<path d="M5 22 11 2h2l6 20M4 7h16M2 12h20M6 20l10-8m2 8L8 12M4 7v2m16-2v2M2 12v2m20-2v2"/>',
    house: '<path d="m2 11 10-9 10 9M5 9v12h5v-7h4v7h5V9"/>',
    power:
      '<rect x="5" y="4" width="14" height="18" rx="3"/><path d="M10 1h4m-5 17h6m-6-4h6m-6-4h6"/>',
  };
  const show = ([
    role,
    label,
  ]) => `<div class="meter ${role === "residual" ? "house" : role}" ${powers[role] == null ? "data-missing" : ""}>
    <svg viewBox="0 0 24 24" aria-hidden="true">${symbols[role === "residual" ? "house" : role]}</svg>
    <span>${label}</span>
    <strong>${quantity(hass, powers[role] == null ? undefined : Math.abs(powers[role]), "W", 0)}</strong>
  </div>`;
  const wires = nodes
    .map((node) => {
      const role = node[0];
      const dir =
        role !== "residual" && flow && powers[role] != null
          ? direction(node)
          : 0;
      const line = `<path class="link ${role === "residual" ? "house" : role}" d="${paths[role]}"/>`;
      return !dir
        ? line
        : line +
            `<path class="wire ${role} ${dir < 0 ? "reverse" : ""}" d="${paths[role]}" marker-${dir > 0 ? "end" : "start"}="url(#arrow)"/>`;
    })
    .join("");
  const diagram = `<svg class="bus" viewBox="0 0 400 308" aria-hidden="true">
    <defs><marker id="arrow" markerWidth="5" markerHeight="5" refX="4" refY="2.5" orient="auto-start-reverse"><path d="M0 0 L5 2.5 L0 5Z" fill="context-stroke"/></marker></defs>
    ${wires}
    <circle cx="200" cy="154" r="27" fill="var(--bm-control)" stroke="var(--bm-divider)"/>
    <path d="M202 138l-13 18h10l-2 14 14-20h-10z" fill="var(--bm-accent)"/>
  </svg>`;
  const layout = !house
    ? solar
      ? " without-house"
      : " without-house compact-flow"
    : solar
      ? ""
      : " without-solar";
  const dc = pathsMeasured
    .map(([role, label]) =>
      role === "residual" && powers.residual != null
        ? `<span>${t("* Aus Netz und Wechselrichter berechnet", "* Calculated from grid and inverter readings")}</span>`
        : `<span>${label} · ${quantity(hass, powers[role], "W", 0)}</span>`,
    )
    .join("");
  const missing = nodes.some(([role]) => powers[role] == null);
  return `<section class="surface energy"><h2>${t("Energiefluss jetzt", "Power now")}</h2><div class="flow${layout}">${diagram}${nodes.map(show).join("")}</div>${dc ? `<div class="dc">${dc}</div>` : ""}${missing ? `<small>${t("— Messwert fehlt oder ist veraltet", "— Reading missing or stale")}</small>` : ""}</section>`;
}

function storage(context) {
  const { hass, rows, plan, main } = context;
  const t = translate(hass);
  const stores = rows.filter((row) => ["main", "storage"].includes(row.kind));
  if (!stores.length) return "";
  const line = (
    row,
  ) => `<a class="store" href="${devicePath(row.id)}" data-focus-key="store-${esc(row.id)}">
    <div><b>${deviceLabel(row)}</b><strong>${deviceValue(hass, row)}</strong></div>
    ${row.level == null ? "" : `<meter min="0" max="100" aria-label="${deviceLabel(row)}" value="${row.level}"></meter>`}
    <div class="muted"><span>${esc(row.storedText || row.label)}</span>
    <span>${row.charge?.active ? t("Ziel", "Target") + " " + quantity(hass, row.charge.target_soc, "%") : row.level != null && row.power != null ? quantity(hass, Math.abs(row.power), "W", 0) : ""}</span></div>
  </a>${refreshSoc(context, row)}`;
  const singles = stores.filter((row) => !row.parent);
  const groups = rows
    .filter((row) => row.kind === "cascade")
    .map((parent) => {
      const members = (parent.members ?? [])
        .map((id) => stores.find((row) => row.id === id))
        .filter(Boolean);
      return members.length
        ? `<details data-view-key="stores-${esc(parent.id)}" ${stores.length <= 4 ? "open" : ""}>
      <summary>${deviceLabel(parent)} · ${members.length}</summary>${members.map(line).join("")}</details>`
        : "";
    });
  const inverter = plan && state(hass, main, "inverter");
  const extra = [
    [
      t("Prognose in einer Stunde", "Forecast in one hour"),
      plan?.attributes?.forecast?.at(-1)?.t &&
      Date.parse(plan.attributes.forecast.at(-1).t) -
        Date.parse(plan.attributes.forecast[0].t) >=
        3600000
        ? quantity(hass, plan.state, "%")
        : null,
    ],
    [
      t("Schaltschwelle", "Switching threshold"),
      plan?.attributes?.soc_threshold_percent != null &&
      plan.attributes.reserve?.mode !== "active"
        ? quantity(hass, plan.attributes.soc_threshold_percent, "%")
        : null,
    ],
    [
      t("Wechselrichter · Empfehlung", "Inverter recommendation"),
      inverter?.state === "on"
        ? t("Ein", "On")
        : inverter?.state === "off"
          ? t("Aus", "Off")
          : null,
    ],
  ].filter(([, value]) => value);
  const detail =
    extra.length && stores.length === 1 && main
      ? `<dl>${extra.map(([label, value]) => `<dt>${label}</dt><dd>${value}</dd>`).join("")}</dl><a class="jump" href="${devicePath(main.id)}">${t("Zum Hauptspeicher", "Main battery details")}${icon("chevron-right")}</a>`
      : "";
  return `<section class="surface"><h2>${t("Speicher", "Storage")}</h2>${singles.slice(0, 4).map(line).join("")}${singles.length > 4 ? `<details data-view-key="stores"><summary>${t("Weitere Speicher", "More batteries")} (${singles.length - 4})</summary>${singles.slice(4).map(line).join("")}</details>` : ""}${groups.join("")}${detail}</section>`;
}

export function overviewTop(context) {
  return energy(context) + storage(context);
}

export function overviewBottom({ hass, rows, attributes }) {
  const t = translate(hass);
  const events = upcoming(hass, rows, attributes, Date.now());
  const next = events
    .map(
      (
        item,
      ) => `<a class="event" href="${item.fallback && !(item.time <= Date.parse(attributes?.forecast?.at(-1)?.t)) ? item.fallback : base + "/plan?at=" + item.time}" data-focus-key="event-${item.time}-${esc(item.title)}">
    <time>${selectionTime(hass, item.time)}</time><span>${esc(item.title)}<small>${item.action}</small></span>${icon("chevron-right")}</a>`,
    )
    .join("");
  const balance = dayBalance(hass, attributes);
  return `<section class="surface"><h2>${t("Als Nächstes", "Up next")}</h2>${next || `<p class="muted">${t("Keine weiteren Zeiten gemeldet", "No upcoming times reported")}</p>`}</section>
  ${balance ? `<section class="surface"><h2>${t("Bilanz heute", "Today’s balance")}</h2>${balance}<a class="jump" href="${base}/plan/balance">${t("Zur Bilanz", "View balance")}${icon("chevron-right")}</a></section>` : ""}`;
}
