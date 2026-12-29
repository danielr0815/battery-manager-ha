import { quantity, timeRange } from "./presentation.js";
import { esc } from "./shared.js";
import { gridChargeText } from "./grid-charge-translations.js";
import { dateTimeFormat, repeatedTime } from "./time.js";

const percent = (value) => Math.min(100, Math.max(0, value));

export function gridChargeTargetLimit(storage) {
  return Math.min(100, storage.max_target_soc ?? storage.max_soc ?? 100);
}

export function gridChargeRange(hass, start, end) {
  const beginning = Date.parse(start);
  const ending = Date.parse(end);
  return Number.isFinite(beginning) && Number.isFinite(ending)
    ? timeRange(hass, beginning, ending)
    : gridChargeText(hass, "unknown");
}

function intervals(values) {
  return (Array.isArray(values) ? values : [])
    .map((item) => ({
      start: Date.parse(item?.start),
      end: Date.parse(item?.end),
      price: item?.eur_per_mwh,
      power: item?.power_w,
    }))
    .filter(({ start, end }) => Number.isFinite(start) && end > start)
    .sort((a, b) => a.start - b.start);
}

function priceFigure(hass, job, prices, charging, t, key) {
  const timeline = [...prices, ...charging];
  if (!timeline.length) return "";
  const bounds = [Date.parse(job.start), Date.parse(job.end)].filter(
    Number.isFinite,
  );
  const start = Math.min(...bounds, ...timeline.map((period) => period.start));
  const end = Math.max(...bounds, ...timeline.map((period) => period.end));
  const x = (time) => ((time - start) * 600) / (end - start);
  const priced = prices.filter(({ price }) => Number.isFinite(price));
  const top = Math.max(0, ...priced.map(({ price }) => price));
  const bottom = Math.min(0, ...priced.map(({ price }) => price));
  const y = (price) => 6 + ((top - price) * 48) / (top - bottom || 1);
  const priceLines = priced
    .map(({ start, end, price }) => {
      const level = y(price);
      return `<path class="grid-charge-price-line" d="M${x(start)} ${level} H${x(end)}"/>`;
    })
    .join("");
  const loading = charging
    .map(
      ({ start, end }) =>
        `<rect class="grid-charge-time-band" x="${x(start)}" y="58" width="${x(end) - x(start)}" height="9"/>`,
    )
    .join("");
  const table = priced
    .map(
      ({ start, end, price }) =>
        `<li><time>${esc(timeRange(hass, start, end))}</time><span>${esc(quantity(hass, price, "€/MWh", 2))}</span></li>`,
    )
    .join("");
  return `<figure class="grid-charge-price">
    <figcaption><span class="grid-charge-price-key">${t("price")} · €/MWh</span><span class="grid-charge-band-key">${t("charging_span")}</span></figcaption>
    <svg viewBox="0 0 600 69" preserveAspectRatio="none" aria-hidden="true">
      <path class="grid-charge-axis" d="M0 ${y(0)} H600"/>${priceLines}${loading}
    </svg>
    <p class="grid-charge-axis-caption">${esc(timeRange(hass, start, end))}</p>
    ${table ? `<details data-view-key="${esc(key)}"><summary>${t("price")}</summary><ul>${table}</ul></details>` : `<p>${t("price")} · ${t("unknown")}</p>`}
  </figure>`;
}

function value(hass, input, unit, digits) {
  return Number.isFinite(input)
    ? quantity(hass, input, unit, digits)
    : gridChargeText(hass, "unknown");
}

const energy = (hass, wh) =>
  value(hass, Number.isFinite(wh) ? wh / 1000 : null, "kWh", 3);
const fact = (label, text) =>
  `<div><dt>${label}</dt><dd>${esc(text)}</dd></div>`;

function lastReportedSoc(hass, job, t, estimate = false) {
  if (Number.isFinite(job.soc) || !Number.isFinite(job.cached_soc)) return "";
  const measured = Date.parse(job.cached_soc_at);
  let timestamp = t("unknown_report_time");
  if (Number.isFinite(measured)) {
    const format = dateTimeFormat(hass, {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      ...(repeatedTime(hass, measured) ? { timeZoneName: "shortOffset" } : {}),
    });
    timestamp = `<time datetime="${new Date(measured).toISOString()}">${esc(format.format(measured))}</time>`;
  }
  const soc = quantity(hass, job.cached_soc, "%", 1);
  const label = estimate ? `<strong>${t("estimated_plan")}</strong> · ` : "";
  const hint = estimate ? `. ${t("charge_needs_live_soc")}` : "";
  return `<p class="grid-charge-muted" ${estimate ? "data-grid-estimate" : "data-grid-last-soc"}>${label}${t("last_soc_report")} ${esc(soc)} · ${timestamp}${hint}</p>`;
}

export function gridChargePlan(hass, job, key) {
  const t = (id) => gridChargeText(hass, id);
  const charging = intervals(job.intervals);
  const prices = intervals(job.prices ?? job.intervals);
  const schedule = charging
    .map(
      ({ start, end, power, price }) => `<li>
    <time>${esc(timeRange(hass, start, end))}</time>
    <span>${esc(value(hass, power, "W", 0))} · ${esc(value(hass, price, "€/MWh", 2))}</span>
  </li>`,
    )
    .join("");
  return `<div class="grid-charge-plan">
    <p class="grid-charge-subtitle">${t("plan")}</p>
    ${lastReportedSoc(hass, job, t, true)}
    <dl class="grid-charge-facts">
      ${fact(t("window"), gridChargeRange(hass, job.start, job.end))}
      ${fact(t("plan"), gridChargeRange(hass, job.planned_start, job.planned_end))}
      ${fact(t("required"), energy(hass, job.need_wh))}
      ${fact(t("deficit"), energy(hass, job.remaining_wh))}
      ${fact(t("cost"), value(hass, job.cost_eur, "€", 2))}
    </dl>
    ${job.remaining_wh > 0 ? `<p class="grid-charge-warning">${t("unreachable")}</p>` : ""}
    ${priceFigure(hass, job, prices, charging, t, key)}
    ${schedule ? `<details data-view-key="${esc(key)}-times"><summary>${t("charging_span")}</summary><ul>${schedule}</ul></details>` : `<p class="grid-charge-muted">${t("no_intervals")}</p>`}
  </div>`;
}

export function gridChargeStatus(hass, storage) {
  return `<span class="grid-charge-status" data-status="${esc(storage.status)}">${gridChargeText(hass, storage.status, "unknown_status")}</span>
    ${storage.reason ? `<span class="grid-charge-reason">${gridChargeText(hass, storage.reason, "unknown_reason")}</span>` : ""}`;
}

export function gridChargeLive(hass, storage) {
  const t = (id) => gridChargeText(hass, id);
  const knownSoc = Number.isFinite(storage.soc);
  const target = storage.active ? storage.target_soc : null;
  const soc = value(hass, storage.soc, "%", 1);
  const goal = value(hass, target, "%", 1);
  const max = value(hass, gridChargeTargetLimit(storage), "%", 1);
  return `<div class="grid-charge-soc-label">
    <span>${t("soc")} <strong>${esc(soc)}</strong></span>
    ${Number.isFinite(target) ? `<span>${t("goal")} <strong>${esc(goal)}</strong></span>` : ""}
    <span>${t("maximum")} ${esc(max)}</span>
  </div>
  <div class="grid-charge-soc" aria-hidden="true">
    ${knownSoc ? `<span class="grid-charge-fill" style="width:${percent(storage.soc)}%"></span>` : ""}
    ${Number.isFinite(target) ? `<span class="grid-charge-target" style="left:${percent(target)}%"></span>` : ""}
  </div>
  ${storage.active ? "" : lastReportedSoc(hass, storage, t)}
  <dl class="grid-charge-facts">
    ${fact(t("measured_power"), value(hass, storage.power_w, "W", 0))}
    ${fact(t("measured_charge"), energy(hass, storage.charged_wh))}
    ${fact(t("limit_w"), value(hass, storage.limit_w, "W", 0))}
  </dl>`;
}
