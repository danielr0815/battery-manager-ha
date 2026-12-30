import { quantity } from "./presentation.js";
import {
  coveredSegments,
  endMs,
  instantUs,
  instantMs,
  selectionTime,
} from "./time.js";
import { planWindows } from "./panel-plan-model.js";

const energy = (n) => (Number.isFinite(n) && n >= 0 ? n : undefined);
const list = (value) => (Array.isArray(value) ? value : []);

// Find the previous local date boundary in HA's zone. A repeated hour counts
// twice for measured energy, even when both samples say 02:30.
function elapsedHours(timestamp, day, date) {
  let lo = Math.floor(timestamp) - 27 * 3600000;
  let hi = Math.floor(timestamp);
  while (hi - lo > 1) {
    const mid = Math.floor((lo + hi) / 2);
    if (date.format(mid) === day) hi = mid;
    else lo = mid;
  }
  return (timestamp - hi) / 3600000;
}

function remaining(a, start, end) {
  const slots = list(a.consumption_forecast)
    .map((row) => {
      const us = instantUs(row?.t);
      return {
        start: us / 1000,
        end: endMs(us, row?.duration_h),
        grid: energy(row?.grid_import_wh) / row?.duration_h,
        loads: row?.loads_w,
      };
    })
    .filter(
      (row) =>
        Number.isFinite(row.start) &&
        Number.isFinite(row.end) &&
        row.start < row.end,
    );
  const segments = coveredSegments(slots, start, end);
  const rest = (key) =>
    segments.length && segments.every(([i]) => energy(slots[i][key]) != null)
      ? segments.reduce((wh, [i, h]) => wh + slots[i][key] * h, 0) / 1000
      : undefined;
  return { grid: rest("grid"), loads: rest("loads") };
}

export function dayValues(hass, a, now = Date.now()) {
  const day = a?.daily?.[0];
  const start = instantMs(a?.forecast?.[0]?.t);
  if (!day || !Number.isFinite(start)) return;
  const timeZone = hass.config?.time_zone || "UTC";
  const date = new Intl.DateTimeFormat("sv-SE", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  });
  if (date.format(start) !== day.date || date.format(now) !== day.date) return;
  const last = instantMs(a.forecast.at(-1)?.t);
  const complete = Number.isFinite(last) && date.format(last) > day.date;
  const cutoff = instantMs(a.operation_report?.measured_until);
  const usable =
    cutoff >= start && cutoff <= last && date.format(cutoff) === day.date;
  const elapsed = usable ? elapsedHours(cutoff, day.date, date) : undefined;
  const after =
    usable && cutoff > start
      ? remaining(
          a,
          cutoff,
          planWindows(hass, { start, end: last }, false)[0].end,
        )
      : undefined;
  const matches = list(a.operation_report?.days).filter(
    (item) => item?.day === day.date && item.timezone === timeZone,
  );
  const report = matches.length === 1 ? matches[0] : undefined;
  const measured = (key) => {
    const value = report?.metrics?.[key];
    if (elapsed === 0) return 0;
    if (
      !value ||
      elapsed == null ||
      !Number.isFinite(value.coverage_hours) ||
      Math.abs(value.coverage_hours - elapsed) > 1e-8 ||
      report.gap_hours > 0 ||
      energy(value.actual_wh) === undefined
    )
      return;
    return value.actual_wh / 1000;
  };
  const actual = a.realized?.date === day.date ? a.realized : {};
  // Only sum independent, fully covered meters. Adding a cascade's
  // throughput to the member draw would count the same energy twice.
  const meters = list(a.loads)
    .map((load) => load?.load_id)
    .filter(Boolean)
    .map((id) => "load:" + id);
  const recorded = Object.keys(report?.metrics ?? {}).filter((key) =>
    key.startsWith("load:"),
  );
  const ids = meters.map((key) => a.operation_report?.sources?.[key]);
  const comparable =
    ids.every((id) => typeof id === "string" && id.length > 0) &&
    new Set(ids).size === ids.length &&
    !list(a.cascades).length &&
    meters.length > 0 &&
    meters.length === a.loads.length &&
    new Set(meters).size === meters.length &&
    recorded.length === meters.length &&
    meters.every((key) => recorded.includes(key));
  const used = comparable ? meters.map(measured) : [];
  const loads =
    used.length && used.every(Number.isFinite)
      ? used.reduce((sum, n) => sum + n, 0)
      : undefined;
  const de = hass.language?.startsWith("de");
  const archiveRow = (label, past, planned, key) =>
    past != null && after
      ? after[key] != null
        ? [label, past, after[key]]
        : [label, undefined, planned]
      : [label, past, planned];
  const entries = [
    archiveRow(
      de ? "Netzbezug" : "Grid import",
      measured("grid_import"),
      day.grid_import_kwh,
      "grid",
    ),
    archiveRow(
      de ? "Überschusslasten" : "Surplus loads",
      loads,
      day.loads_kwh,
      "loads",
    ),
    [
      de ? "Netzeinspeisung" : "Grid export",
      actual.lost_surplus_realized_kwh,
      day.lost_surplus_kwh,
      actual.lost_surplus_today_kwh,
    ],
    [
      de ? "Vermiedene Einspeisung" : "Avoided export",
      actual.prevented_export_realized_kwh,
      day.prevented_export_kwh,
      actual.prevented_export_today_kwh,
    ],
    [
      de ? "Frühe Einspeisung" : "Early feed-in",
      actual.early_feed_in_realized_kwh,
      day.planned_feedin_kwh,
    ],
  ]
    .map(([label, booked, forecast, projection]) => {
      const past = energy(booked);
      const rest = energy(forecast);
      // Realized *_today values already include the rest. Never add it again.
      const total =
        complete && past != null && rest != null
          ? (energy(projection) ?? past + rest)
          : undefined;
      return { label, past, rest, total };
    })
    .filter((row) => row.past != null || row.rest != null);
  if (entries.length)
    return {
      entries,
      start,
      complete,
      archive:
        after && (loads != null || measured("grid_import") != null)
          ? cutoff
          : undefined,
    };
}

export function dayBalance(hass, attributes, now = Date.now()) {
  const values = dayValues(hass, attributes, now);
  if (!values) return "";
  const de = hass.language?.startsWith("de");
  const { start, entries, complete, archive } = values;
  const headings = [
    de ? "Bisher" : "So far",
    complete
      ? de
        ? "Rest heute"
        : "Remaining"
      : de
        ? "Bis Planende"
        : "Until plan end",
    de ? "Gesamter Tag" : "Full day",
  ];
  const cells = entries
    .map(
      ({ label, past, rest, total }) =>
        `<tr><th scope="row">${label}</th>${[past, rest, total].map((n) => `<td>${quantity(hass, n, "kWh", 3)}</td>`).join("")}</tr>`,
    )
    .join("");
  const pastTime =
    archive && selectionTime(hass, archive) !== selectionTime(hass, start)
      ? ` · ${de ? "Archiv bis" : "Archive until"} ${selectionTime(hass, archive)}`
      : "";
  return `<div class="today-balance"><table><caption>${de ? "Plan ab" : "Forecast from"} ${selectionTime(hass, start)}${pastTime}</caption>
  <thead><tr><th scope="col">${de ? "Energie" : "Energy"}</th>${headings.map((label) => `<th scope="col">${label}</th>`).join("")}</tr></thead><tbody>${cells}</tbody></table>
  <small>${de ? "Gesamter Tag = bisher erfasst + Restprognose. Ein Strich steht für fehlende oder unvollständige Daten." : "Full day = recorded so far + remaining forecast. A dash indicates missing or incomplete data."}</small></div>`;
}
