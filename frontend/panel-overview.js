import { esc } from "./shared.js";
import { quantity } from "./presentation.js";
import { selectionTime } from "./time.js";
import {
  base,
  devicePath,
  devicePowerValue,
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

export function overviewTop(context) {
  const { hass, rows, plan, main } = context;
  const t = translate(hass);
  const stores = rows.filter((row) => ["main", "storage"].includes(row.kind));
  if (!stores.length) return "";
  const line = (
    row,
  ) => `<div class="store-row"><a class="store" href="${devicePath(row.id)}" data-focus-key="store-${esc(row.id)}">
    <div><b>${deviceLabel(row)}</b><strong>${deviceValue(hass, row)}</strong></div>
    ${row.level == null ? "" : `<meter min="0" max="100" aria-label="${deviceLabel(row)}" value="${row.level}"></meter>`}
    <div class="muted"><span>${esc(row.storedText || row.label)}</span>
    <span>${row.charge?.active ? t("Ziel", "Target") + " " + quantity(hass, row.charge.target_soc, "%") : row.level != null && row.power != null ? devicePowerValue(hass, Math.abs(row.power), row.powerFallback) : ""}</span></div>
  </a>${refreshSoc(context, row)}</div>`;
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
  ${balance ? `<section class="surface"><h2>${t("Bilanz heute", "Today’s balance")}</h2>${balance}<a class="jump" href="${base}/plan/balance?window=today-full">${t("Zur Bilanz", "View balance")}${icon("chevron-right")}</a></section>` : ""}`;
}
