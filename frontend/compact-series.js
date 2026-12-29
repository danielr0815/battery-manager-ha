import { num } from "./shared.js";

function firstInstantOfDay(start, end, dayKey, day) {
  // Find the local date boundary without assuming a 24-hour day.
  while (start < end) {
    const midpoint = Math.floor((start + end) / 2);
    if (dayKey(midpoint) < day) start = midpoint + 1;
    else end = midpoint;
  }
  return start;
}

function daySegments(points, start, end) {
  if (start >= end) return [];
  const segments = [];
  let cursor = start;
  for (const [index, point] of points.entries()) {
    const from = Math.max(cursor, point.time);
    const to = Math.min(end, point.end);
    if (to <= from) continue;
    if (from > cursor) return [];
    segments.push([index, (to - from) / 3600000]);
    cursor = to;
  }
  return cursor === end ? segments : [];
}

export function localDaySegments(points, t0, t1, timeZone) {
  const dateFmt = new Intl.DateTimeFormat("sv-SE", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    timeZone: timeZone || "UTC",
  });
  const dayKey = (time) => dateFmt.format(time);
  const calendarDay = Date.parse(dayKey(t0));
  const boundary = (days) =>
    firstInstantOfDay(
      t0,
      Math.floor(t1),
      dayKey,
      new Date(calendarDay + days * 86400000).toISOString().slice(0, 10),
    );
  const tomorrow = boundary(1);
  return [
    daySegments(points, t0, tomorrow),
    daySegments(points, tomorrow, boundary(2)),
  ];
}

export function remainingConsumption(hass, values) {
  if (!Array.isArray(values)) return {};
  const points = values
    .filter((p) => p && Number.isFinite(Date.parse(p.t)))
    .map((p) => {
      const time = Date.parse(p.t);
      const layers = [p.ac_w, p.dc24_w, p.dc48_w, p.loads_w].map(num);
      const power = layers.every(Number.isFinite)
        ? layers.reduce((a, b) => a + b, 0)
        : undefined;
      return {
        time,
        end: time + Math.round(num(p.duration_h) * 3600000),
        power,
      };
    })
    .sort((a, b) => a.time - b.time);
  if (!points.length) return {};
  for (const [i, point] of points.entries()) {
    if (!Number.isFinite(point.end))
      point.end = points[i + 1]?.time ?? point.time + 3600000;
    if (point.end <= point.time) return {};
  }
  const [day] = localDaySegments(
    points,
    points[0].time,
    points.at(-1).end,
    hass.config?.time_zone,
  );
  const energy =
    day.length && day.every(([i]) => points[i].power != null)
      ? day.reduce(
          (sum, [i, duration]) => sum + points[i].power * duration,
          0,
        ) / 1000
      : undefined;
  return { energy, power: points[0].power };
}
