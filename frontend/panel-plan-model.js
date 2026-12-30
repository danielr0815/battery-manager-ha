import {
  coveredSegments,
  endMs,
  instantMs,
  instantUs,
  nextDayBoundary,
} from "./time.js";

// Plan slots, price intervals and switch edges have different clocks. Keep
// their original instants, including both occurrences of a repeated hour.
export const HOUR = 3600000;
export const BALANCE_FLOWS = {
  imported: "grid_import_wh",
  exported: "grid_export_wh",
  batteryCharge: "battery_charge_wh",
  batteryDischarge: "battery_discharge_wh",
};
const flowKeys = Object.keys(BALANCE_FLOWS);
const percent = (n) => Number.isFinite(n) && n >= 0 && n <= 100;
export const rows = (items) =>
  Array.isArray(items)
    ? items.slice(0, 4096).filter((v) => v && typeof v === "object")
    : [];

export function intervals(items) {
  return rows(items)
    .map((item) => ({
      ...item,
      start: instantMs(item.start),
      end: instantMs(item.end),
    }))
    .filter((item) => item.end > item.start);
}

export const inSlot = (slots, time) =>
  slots.find((s) => s.start <= time && time < s.end);

export function forecastAt(curve, time) {
  const i = curve.findIndex((point) => point.time >= time);
  if (i < 0) return;
  const point = curve[i];
  if (point.time === time) return point.soc;
  if (i) {
    const previous = curve[i - 1];
    return (
      previous.soc +
      ((time - previous.time) * (point.soc - previous.soc)) /
        (point.time - previous.time)
    );
  }
}

export function forecastCurve(curve, start, end) {
  if (!curve.length) return [];
  const first = Math.max(start, curve[0].time);
  const last = Math.min(end, curve.at(-1).time);
  if (last <= first) return [];
  return [
    { time: first, soc: forecastAt(curve, first) },
    ...curve.filter((point) => point.time > first && point.time < last),
    { time: last, soc: forecastAt(curve, last) },
  ];
}

export function planSeries(state) {
  if (!state || ["unavailable", "unknown"].includes(state.state)) return;
  const a = state.attributes;
  const curve = rows(a?.forecast).map((p) => ({
    time: instantMs(p.t),
    soc: p.soc,
    feedin: p.feedin,
  }));
  if (
    curve.length < 2 ||
    curve.length !== a.forecast.length ||
    curve.some(
      (p, i) =>
        !percent(p.soc) ||
        !Number.isFinite(p.time) ||
        (i && p.time <= curve[i - 1].time),
    )
  )
    return;
  const start = curve[0].time;
  const end = curve.at(-1).time;
  // Feed-in power belongs to the slot END. Inserting a measured supply
  // endpoint into the display curve must never change its energy or timing.
  const feedin = curve
    .slice(1)
    .flatMap((point, i) =>
      Number.isFinite(point.feedin) && point.feedin > 0
        ? [{ start: curve[i].time, end: point.time, power_w: point.feedin }]
        : [],
    );
  const outlook = a.soc_outlook;
  const estimated =
    outlook?.status === "estimated" &&
    Array.isArray(outlook.soc) &&
    outlook.soc.length === curve.length &&
    outlook.soc.every(percent) &&
    outlook.soc[0] === curve[0].soc;
  if (estimated)
    curve.forEach((point, i) => {
      point.soc = outlook.soc[i];
    });
  const operating =
    a.soc_expectation?.status === "available" &&
    a.soc_expectation.operating_forecast === true;
  const supply = estimated
    ? outlook
    : operating
      ? a.soc_expectation
      : undefined;
  const time = Number.isFinite(supply?.end_at)
    ? Math.round(supply.end_at * 1e6) / 1000
    : instantMs(supply?.end_at);
  const i = curve.findIndex((point) => point.time >= time);
  if (i > 0 && time < curve[i].time && percent(supply.end_soc)) {
    curve.splice(i, 0, { time, soc: supply.end_soc });
  }
  const slots = rows(a.consumption_forecast)
    .filter((p) => Number.isFinite(p.duration_h) && p.duration_h > 0)
    .map((p) => {
      const startUs = instantUs(p.t);
      const power = (wh) =>
        Number.isFinite(wh) && wh >= 0 ? wh / p.duration_h : undefined;
      const pv = power(p.pv_wh);
      const low = power(p.pv_p10_wh);
      const high = power(p.pv_p90_wh);
      const consumers = [p.ac_w, p.dc24_w, p.dc48_w, p.loads_w];
      const flows = flowKeys.map((key) => {
        const w = power(p[BALANCE_FLOWS[key]]);
        return [key, w < 1e-8 ? 0 : w];
      });
      return {
        ...p,
        start: startUs / 1000,
        end: endMs(startUs, p.duration_h),
        pv,
        ...(low <= pv && pv <= high && low < high ? { low, high } : {}),
        demand: consumers.every(Number.isFinite)
          ? consumers.reduce((a, b) => a + b)
          : undefined,
        ...Object.fromEntries(flows),
      };
    })
    .filter((p) => Number.isFinite(p.end) && p.start < p.end)
    .sort((a, b) => a.start - b.start);
  const prices = intervals(a.market_prices).filter((p) =>
    Number.isFinite(p.eur_per_mwh),
  );
  // A supply estimate can end mid-slot. Hourly averages would put power on
  // the wrong side of that boundary. Only use the selected curve's own data.
  const battery = intervals(a.battery_power_forecast)
    .filter((s) =>
      [s.charge_w, s.discharge_w].every((n) => Number.isFinite(n) && n >= 0),
    )
    .sort((a, b) => a.start - b.start);
  const batteryPower = battery.some((s, i) => i && battery[i - 1].end > s.start)
    ? []
    : battery;
  return { start, end, curve, slots, prices, feedin, estimated, batteryPower };
}

export function balanceTotals(slots, { start, end }) {
  const segments = coveredSegments(slots, start, end);
  return Object.fromEntries(
    flowKeys.map((key) => [
      key,
      segments.length && segments.every(([i]) => Number.isFinite(slots[i][key]))
        ? segments.reduce((sum, [i, hours]) => sum + slots[i][key] * hours, 0) /
          1000
        : undefined,
    ]),
  );
}

export function planInterval(value) {
  if (["today", "today-full", "tomorrow", "entire"].includes(value))
    return value;
  const hours = Number(value);
  return Number.isFinite(hours) && hours > 0 ? String(hours) : null;
}

export function planQuery(at, interval) {
  const params = new URLSearchParams();
  if (Number.isFinite(at)) params.set("at", at);
  if (interval) params.set("window", interval);
  return params.size ? "?" + params.toString() : "";
}

export function forecastWindow({ start, end }, hours) {
  const windowEnd = Math.min(end, start + hours * HOUR);
  return windowEnd > start
    ? { id: String(hours), start, end: windowEnd }
    : undefined;
}

export function planWindows(hass, { start, end }, overview, requested) {
  const ranges = [];
  if (!overview) {
    // Find actual local midnights. Adding 24 hours skips or repeats an hour
    // on DST weekends, and the HA time zone need not match the browser.
    const fmt = new Intl.DateTimeFormat("en-GB", {
      timeZone: hass.config?.time_zone || "UTC",
      dateStyle: "short",
    });
    let day = start;
    for (const id of ["today", "tomorrow"]) {
      if (day >= end) break;
      const boundary = nextDayBoundary(
        fmt,
        day,
        Math.min(end, day + 27 * HOUR),
      );
      ranges.push({ id, start: day, end: boundary });
      day = boundary;
    }
  }
  const durations = [24];
  if (end - start > 24 * HOUR) durations.push(48);
  if (!overview && end - start >= 168 * HOUR) durations.push(168);
  const customHours = Number(requested);
  if (!overview && customHours > 0 && !durations.includes(customHours)) {
    durations.push(customHours);
    durations.sort((a, b) => a - b);
  }
  for (const hours of durations) {
    const range = forecastWindow({ start, end }, hours);
    if (range) ranges.push(range);
  }
  if (!overview && (ranges.at(-1).end < end || requested === "entire"))
    ranges.push({ id: "entire", start, end });
  return ranges;
}

export function selectionStops(model, window, lanes) {
  const stops = new Set([window.start, window.end]);
  for (const { time } of model.curve) stops.add(time);
  for (const series of [
    model.slots,
    model.batteryPower ?? [],
    model.prices,
    ...lanes.map((l) => l.schedule),
  ]) {
    for (const { start, end } of series) {
      stops.add(start);
      stops.add(end);
    }
  }
  return Array.from(stops)
    .filter((time) => time >= window.start && time <= window.end)
    .sort((a, b) => a - b);
}

export function chargingPlans(hass, inventory) {
  if (!inventory.features.grid_charge || !hass.user?.is_admin) return [];
  return inventory.devices.flatMap((device) => {
    const state = hass.states?.[device.entities?.grid_charge];
    const job = state?.attributes?.grid_charge;
    if (
      !job?.active ||
      ["unknown", "unavailable"].includes(state.state) ||
      job.entry_id !== inventory.entry_id ||
      job.storage_id !== device.id
    )
      return [];
    return [
      {
        id: device.id,
        name: device.name,
        schedule: intervals(job.intervals).filter(
          (p) => Number.isFinite(p.power_w) && p.power_w > 0,
        ),
      },
    ];
  });
}
