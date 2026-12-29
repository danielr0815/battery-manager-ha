// Plan slots, price intervals and switch edges have different clocks. Keep
// their original instants, including both occurrences of a repeated hour.
export const HOUR = 3600000;
const percent = (n) => Number.isFinite(n) && n >= 0 && n <= 100;
export const rows = (items) =>
  Array.isArray(items)
    ? items.slice(0, 4096).filter((v) => v && typeof v === "object")
    : [];

export function intervals(items) {
  return rows(items)
    .map((item) => ({
      ...item,
      start: Date.parse(item.start),
      end: Date.parse(item.end),
    }))
    .filter((item) => item.end > item.start);
}

export const inSlot = (slots, time) =>
  slots.find((s) => s.start <= time && time < s.end);

export function planSeries(state) {
  if (!state || ["unavailable", "unknown"].includes(state.state)) return;
  const a = state.attributes;
  const curve = rows(a?.forecast).map((p) => ({
    time: Date.parse(p.t),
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
    ? supply.end_at * 1000
    : Date.parse(supply?.end_at);
  const i = curve.findIndex((point) => point.time >= time);
  if (i > 0 && time < curve[i].time && percent(supply.end_soc)) {
    curve.splice(i, 0, { time, soc: supply.end_soc });
  }
  const slots = rows(a.consumption_forecast)
    .filter((p) => Number.isFinite(p.duration_h) && p.duration_h > 0)
    .map((p) => {
      const start = Date.parse(p.t);
      const power = (wh) =>
        Number.isFinite(wh) && wh >= 0 ? wh / p.duration_h : undefined;
      const pv = power(p.pv_wh);
      const low = power(p.pv_p10_wh);
      const high = power(p.pv_p90_wh);
      const consumers = [p.ac_w, p.dc24_w, p.dc48_w, p.loads_w];
      return {
        ...p,
        start,
        end: start + Math.round(p.duration_h * HOUR),
        pv,
        ...(low <= pv && pv <= high && low < high ? { low, high } : {}),
        demand: consumers.every(Number.isFinite)
          ? consumers.reduce((a, b) => a + b)
          : undefined,
        imported: power(p.grid_import_wh),
        exported: power(p.grid_export_wh),
      };
    })
    .filter((p) => Number.isFinite(p.end) && p.start < p.end);
  const prices = intervals(a.market_prices).filter((p) =>
    Number.isFinite(p.eur_per_mwh),
  );
  return { start, end, curve, slots, prices, feedin, estimated };
}

export function planWindows(hass, { start, end }, overview) {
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
      const label = fmt.format(day);
      let low = day;
      let high = Math.min(end, day + 27 * HOUR);
      while (high - low > 1) {
        const mid = Math.floor((high + low) / 2);
        if (fmt.format(mid) === label) low = mid;
        else high = mid;
      }
      ranges.push({ id, start: day, end: high });
      day = high;
    }
  }
  for (const hours of [24, 48, 168]) {
    if (hours === 168 && (overview || end - start < hours * HOUR)) break;
    if (hours === 48 && end - start <= 24 * HOUR) continue;
    ranges.push({
      id: String(hours),
      start,
      end: Math.min(end, start + hours * HOUR),
    });
  }
  if (!overview && ranges.at(-1).end < end)
    ranges.push({ id: "entire", start, end });
  return ranges;
}

export function selectionStops(model, window, lanes) {
  const stops = new Set([window.start, window.end]);
  for (const { time } of model.curve) stops.add(time);
  for (const series of [
    model.slots,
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
