import { esc, num } from "./shared.js";
import { localize } from "./translations.js";
import { dateTimeFormat, offsetAt, repeatedTime } from "./time.js";

export function quantity(hass, value, unit = "", digits = 1, fixed = false) {
  const number = num(value);
  if (number === undefined) return "—";
  const formatted = new Intl.NumberFormat(hass?.language || "en", {
    maximumFractionDigits: digits,
    minimumFractionDigits: fixed ? digits : 0,
  }).format(number);
  return unit ? `${formatted} ${unit}` : formatted;
}

export function dailyEnergy(hass, today, tomorrow) {
  return `${localize(hass, "day_today")} ${quantity(hass, today, "kWh", 1, true)} · ${localize(hass, "day_tomorrow")} ${quantity(hass, tomorrow, "kWh", 1, true)}`;
}

export function timeRange(hass, start, end) {
  const fmt = dateTimeFormat(hass, {
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
  const endpoint = (time) =>
    fmt.format(time) +
    (repeatedTime(hass, time) ? " " + offsetAt(hass, time) : "");
  return `${endpoint(start)} – ${endpoint(end)}`;
}

// Keep the endpoints even on narrow cards. Account for both the date and
// time when deciding how many intermediate ticks fit between them.
export function timeAxis(hass, t0, t1, x, height) {
  const fmt = dateTimeFormat(hass, {
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
  const weekday = dateTimeFormat(hass, { weekday: "short" });
  const span = x(t1) - x(t0);
  const transition =
    offsetAt(hass, t0) !== offsetAt(hass, t1) ||
    repeatedTime(hass, t0) ||
    repeatedTime(hass, t1);
  const count = Math.max(1, Math.floor(span / (transition ? 170 : 96)));
  return Array.from({ length: count + 1 }, (_, i) => {
    const time = t0 + ((t1 - t0) * i) / count;
    const label =
      span >= (transition ? 240 : 155) &&
      (count === 1 || i === 0 || i === count)
        ? `${weekday.format(time)} ${fmt.format(time)}`
        : fmt.format(time);
    const offset = transition ? offsetAt(hass, time) : "";
    const suffix = !offset
      ? ""
      : span < 170
        ? `<tspan x="${x(time)}" dy="-13">${esc(offset)}</tspan>`
        : " " + esc(offset);
    return `<text class="time-tick" x="${x(time)}" y="${height - 5}" text-anchor="${i === 0 ? "start" : i === count ? "end" : "middle"}" font-size="13">${esc(label)}${suffix}</text>`;
  }).join("");
}
