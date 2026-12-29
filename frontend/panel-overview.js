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

export function allProtection({ hass, attributes }) {
  if (!attributes) return "";
  return protectionNotices(
    hass,
    [attributes.loads, attributes.cascades].flatMap((items) =>
      Array.isArray(items) ? items.filter(Boolean) : [],
    ),
    attributes.load_decisions,
  );
}

function energy({ hass, main, powers }) {
  const t = translate(hass);
  const nodes = [
    ["pv", "solar-power", t("Solar", "Solar"), 1],
    [
      "grid",
      "transmission-tower",
      powers.grid < 0
        ? t("Einspeisung", "Export")
        : powers.grid > 0
          ? t("Netzbezug", "Import")
          : t("Netz", "Grid"),
      1,
    ],
    ["house", "home-outline", t("Haus", "House"), -1],
    [
      "power",
      "battery-medium",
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
  const direction = ([role, , , sign]) => Math.sign(powers[role]) * sign;
  const flow =
    possible.some((node) => direction(node) > 0) &&
    possible.some((node) => direction(node) < 0);
  const show = ([role, symbol, label]) => `<div class="meter ${role}">
    ${icon(symbol)}<span>${label}</span>
    <strong>${quantity(hass, powers[role] == null ? undefined : Math.abs(powers[role]), "W", 0)}</strong>
  </div>`;
  const paths = {
    pv: "M200 86V121",
    grid: "M109 145H176",
    house: "M291 145H224",
    power: "M200 204V169",
  };
  const diagram = flow
    ? `<svg class="bus" viewBox="0 0 400 290" aria-hidden="true">
    <defs><marker id="arrow" markerWidth="5" markerHeight="5" refX="4" refY="2.5" orient="auto-start-reverse"><path d="M0 0 L5 2.5 L0 5Z" fill="context-stroke"/></marker></defs>
    ${possible.map((node) => (direction(node) ? `<path class="wire ${node[0]}" d="${paths[node[0]]}" marker-${direction(node) > 0 ? "end" : "start"}="url(#arrow)"/>` : "")).join("")}
    <circle cx="200" cy="145" r="20" fill="var(--bm-control)"/>
    <path d="M201 132l-10 15h8l-1 11 11-16h-9z" fill="currentColor"/>
  </svg>`
    : "";
  const dc = pathsMeasured
    .map(
      ([role, label]) =>
        `<span>${label} · ${quantity(hass, powers[role], "W", 0)}</span>`,
    )
    .join("");
  return `<section class="surface energy"><h2>${t("Energiefluss jetzt", "Power now")}</h2><div class="${flow ? "flow" : "readings"}">${diagram}${nodes.map(show).join("")}</div>${dc ? `<div class="dc">${dc}</div>` : ""}</section>`;
}

function storage({ hass, rows, plan, main }) {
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
  </a>`;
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
  const daily = attributes?.daily?.[0];
  const metrics = [
    [t("Netzbezug · Plan", "Grid import · plan"), daily?.grid_import_kwh],
    [t("Verbraucher · Plan", "Loads · plan"), daily?.loads_kwh],
    [t("Einspeisung · Plan", "Feed-in · plan"), daily?.lost_surplus_kwh],
    [
      t("Vermiedene Einspeisung · Ist", "Avoided export · actual"),
      attributes?.realized?.prevented_export_realized_kwh,
    ],
    [
      t("Frühe Einspeisung · Ist", "Early feed-in · actual"),
      attributes?.realized?.early_feed_in_realized_kwh,
    ],
  ].filter(([, n]) => Number.isFinite(n));
  return `<section class="surface"><h2>${t("Als Nächstes", "Up next")}</h2>${next || `<p class="muted">${t("Keine weiteren Zeiten gemeldet", "No upcoming times reported")}</p>`}</section>
  ${metrics.length ? `<section class="surface"><h2>${t("Bilanz heute", "Today’s balance")}</h2><dl>${metrics.map(([key, n]) => `<dt>${key}</dt><dd>${quantity(hass, n, "kWh", 2)}</dd>`).join("")}</dl><a class="jump" href="${base}/plan/balance">${t("Zur Bilanz", "View balance")}${icon("chevron-right")}</a></section>` : ""}`;
}
