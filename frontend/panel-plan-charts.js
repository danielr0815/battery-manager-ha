import { esc } from "./shared.js";
import { quantity } from "./presentation.js";
import { dateTimeFormat, offsetAt } from "./time.js";

// All tracks share the same left gutter and time scale. SVG is deliberately
// text-free so narrow cards scale the geometry without squeezing labels.
export function planCharts(hass, t, model, range) {
  const { start, end } = range;
  const x = (time) => ((time - start) * 1000) / (end - start);
  const position = (time) => x(Math.max(start, Math.min(end, time)));
  const visible = (s) => s.start < end && s.end > start;
  const q = (n) => quantity(hass, n, "", 1);
  const line = (y) => `<path class="bp-grid" d="M0 ${y}H1000"/>`;
  const frame = (id, name, color, high, low, chart, unit, slim = false, path) =>
    `<div class="bp-row ${slim ? "bp-slim" : ""}" data-track="${esc(id)}" style="--ink:${color}">
      <div class="bp-legend"><span>${path ? `<a href="${esc(path)}" data-plan-path="${esc(path)}" data-focus-key="${esc(path)}">${esc(name)} ↗</a>` : esc(name)}</span><strong data-readout></strong></div>
      <div class="bp-chart">
        <div class="bp-scale">${slim ? "" : `<span>${q(high)}</span><span>${unit}</span><span>${q(low)}</span>`}</div>
        <div class="bp-plot">
          <svg aria-hidden="true" viewBox="0 0 1000 100" preserveAspectRatio="none">
            ${slim ? "" : line(0) + line(50) + line(100)}${chart}
          </svg>
          <i class="bp-cursor"></i>
        </div>
      </div>
    </div>`;
  const bar = (s, top, bottom, kind = "") =>
    `<rect class="${kind}" x="${position(s.start)}" width="${position(s.end) - position(s.start)}" y="${top}" height="${bottom - top}"/>`;
  const chart = (
    id,
    name,
    color,
    series,
    field,
    unit,
    { showBand = false, peak = 0 } = {},
  ) => {
    const slots = series.filter((s) => visible(s) && Number.isFinite(s[field]));
    const values = slots.map((s) => s[field]);
    const high = Math.max(
      values.every((v) => v === 0) ? 1 : 0,
      peak,
      ...values,
      ...(showBand ? slots.map((s) => s.high ?? 0) : []),
    );
    const low = Math.min(0, ...values);
    const y = (v) => ((high - v) * 100) / (high - low || 1);
    const bars = slots
      .map((s) => {
        const level = y(s[field]);
        const zero = y(0);
        const band =
          showBand && s.low !== undefined
            ? bar(s, y(s.high), y(s.low), "bp-band")
            : "";
        return `${band}${bar(s, Math.min(level, zero), Math.max(level, zero), "bp-area")}
        <path class="bp-stroke" d="M${position(s.start)} ${level} H${position(s.end)}"/>`;
      })
      .join("");
    return frame(
      id,
      name,
      color,
      slots.length ? high : undefined,
      slots.length ? low : undefined,
      (low < 0 ? line(y(0)) : "") + bars,
      unit,
    );
  };
  const soc = () => {
    const points = model.curve
      .map((point) => `${x(point.time)},${100 - point.soc}`)
      .join(" ");
    const floor = model.floor;
    const reserve =
      Number.isFinite(floor) && floor > 0 && floor <= 100
        ? `<rect class="bp-reserve" x="0" y="${100 - floor}" width="1000" height="${floor}"/>`
        : "";
    const threshold =
      Number.isFinite(model.threshold) &&
      model.threshold >= 0 &&
      model.threshold <= 100
        ? `<path class="bp-threshold" d="M0 ${100 - model.threshold}H1000"/>`
        : "";
    const fade = model.estimated
      ? `<defs><linearGradient id="bp-forecast-fade" gradientUnits="userSpaceOnUse" x1="${x(model.start)}" x2="${x(model.end)}"><stop offset="0" stop-color="currentColor"/><stop offset="1" stop-color="currentColor" stop-opacity=".45"/></linearGradient></defs>`
      : "";
    return frame(
      "soc",
      t("soc"),
      "var(--bm-accent)",
      100,
      0,
      `${reserve}${threshold}${fade}<polygon points="${x(model.start)},100 ${points} ${x(model.end)},100" class="bp-area"/>
       <polyline class="bp-stroke" ${model.estimated ? 'style="stroke:url(#bp-forecast-fade)"' : ""} points="${points}"/>`,
      "%",
    );
  };
  const lanes = (lane, i) =>
    frame(
      `lane-${i}`,
      lane.name,
      lane.color,
      null,
      null,
      lane.schedule
        .filter(visible)
        .map((s) => bar(s, 0, 100, s.on === false ? "bp-off" : "bp-on"))
        .join(""),
      "",
      true,
      lane.path,
    );
  const axis = () => {
    const fmt = dateTimeFormat(hass, {
      weekday: "short",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    });
    const transition = offsetAt(hass, start) !== offsetAt(hass, end);
    return `<div class="bp-axis">${[start, Math.floor((start + end) / 2), end]
      .map(
        (time) =>
          `<span>${esc(fmt.format(time))}${transition ? " " + esc(offsetAt(hass, time)) : ""}</span>`,
      )
      .join("")}</div>`;
  };
  const pairedPeak = (a, b, series = model.slots) =>
    series
      .filter(visible)
      .reduce((max, slot) => Math.max(max, slot[a] ?? 0, slot[b] ?? 0), 1);
  const gridPeak = pairedPeak("imported", "exported");
  const batteryPeak = pairedPeak("batteryCharge", "batteryDischarge");
  const storagePeak = pairedPeak("charge_w", "discharge_w", model.batteryPower);
  return {
    soc,
    charge_w: () =>
      chart(
        "charge_w",
        t("batteryCharge"),
        "var(--bp-green)",
        model.batteryPower,
        "charge_w",
        "W",
        { peak: storagePeak },
      ),
    discharge_w: () =>
      chart(
        "discharge_w",
        t("batteryDischarge"),
        "var(--bp-plum)",
        model.batteryPower,
        "discharge_w",
        "W",
        { peak: storagePeak },
      ),
    demand: () =>
      chart(
        "demand",
        t("demand"),
        "var(--bp-blue)",
        model.slots,
        "demand",
        "W",
      ),
    pv: () =>
      chart("pv", t("pv"), "var(--bp-gold)", model.slots, "pv", "W", {
        showBand: true,
      }),
    price: () =>
      chart(
        "price",
        t("price"),
        "var(--bp-plum)",
        model.prices,
        "eur_per_mwh",
        "€/MWh",
      ),
    imported: () =>
      chart(
        "imported",
        t("imported"),
        "var(--bp-blue)",
        model.slots,
        "imported",
        "W",
        { peak: gridPeak },
      ),
    exported: () =>
      chart(
        "exported",
        t("exported"),
        "var(--bp-green)",
        model.slots,
        "exported",
        "W",
        { peak: gridPeak },
      ),
    batteryCharge: () =>
      chart(
        "batteryCharge",
        t("batteryCharge"),
        "var(--bp-green)",
        model.slots,
        "batteryCharge",
        "W",
        { peak: batteryPeak },
      ),
    batteryDischarge: () =>
      chart(
        "batteryDischarge",
        t("batteryDischarge"),
        "var(--bp-plum)",
        model.slots,
        "batteryDischarge",
        "W",
        { peak: batteryPeak },
      ),
    lanes,
    axis,
  };
}
