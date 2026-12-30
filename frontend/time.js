/** HA publishes ISO instants to microseconds. Date.parse drops the last three digits. */
export function instantUs(value) {
  const parsed = Date.parse(value);
  const fraction =
    typeof value === "string" && value.match(/T\d\d:\d\d:\d\d\.\d{3}(\d{1,3})/);
  return parsed * 1000 + (fraction ? Number(fraction[1].padEnd(3, "0")) : 0);
}

export const instantMs = (value) => instantUs(value) / 1000;
export const endMs = (startUs, hours) =>
  (startUs + Math.round(hours * 3600000000)) / 1000;

/** Integrate only windows with full, unambiguous half-open coverage. */
export function coveredSegments(points, start, end) {
  if (start >= end) return [];
  const segments = [];
  let cursor = start;
  for (const [index, point] of points.entries()) {
    const from = Math.max(start, point.start);
    const to = Math.min(end, point.end);
    if (to <= from) continue;
    if (from !== cursor) return [];
    segments.push([index, (to - from) / 3600000]);
    cursor = to;
  }
  return cursor === end ? segments : [];
}

/** Calendar labels always use the configured HA zone, including accessibility. */
export function dateTimeFormat(hass, options) {
  return new Intl.DateTimeFormat(hass?.language || "en", {
    timeZone: hass?.config?.time_zone || "UTC",
    ...options,
  });
}
/** Find the end of the current local day without assuming a 24-hour day. */
export function nextDayBoundary(format, time, limit = time + 27 * 3600000) {
  const date = format.format(time);
  let low = Math.floor(time);
  let high = Math.ceil(limit);
  while (high - low > 1) {
    const middle = Math.floor((low + high) / 2);
    if (format.format(middle) === date) low = middle;
    else high = middle;
  }
  return Math.min(limit, high);
}
/** Add an offset only where two real instants share the same local hour. */
export function selectionTime(hass, time, seconds = false) {
  return dateTimeFormat(hass, {
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
    ...(seconds ? { second: "2-digit" } : {}),
    ...(repeatedTime(hass, time) ? { timeZoneName: "shortOffset" } : {}),
  }).format(time);
}
export function rangeTime(hass, { start, end }) {
  const fmt = dateTimeFormat(hass, {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    ...(offsetAt(hass, start) !== offsetAt(hass, end) ||
    repeatedTime(hass, start) ||
    repeatedTime(hass, end)
      ? { timeZoneName: "shortOffset" }
      : {}),
  });
  return fmt.format(start) + " – " + fmt.format(end);
}
export function localHour(hass, time) {
  return Number(
    new Intl.DateTimeFormat("en-GB", {
      timeZone: hass?.config?.time_zone || "UTC",
      hour: "2-digit",
      hourCycle: "h23",
    }).format(time),
  );
}
export function nextHour(hass, time) {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: hass?.config?.time_zone || "UTC",
    minute: "2-digit",
    second: "2-digit",
  }).formatToParts(time);
  const part = (key) => Number(parts.find((item) => item.type === key).value);
  return (
    time -
    part("minute") * 60000 -
    part("second") * 1000 -
    (time % 1000) +
    3600000
  );
}

// A boundary may be the only sample in a repeated hour. Compare the actual
// offsets on either side, including zones with a half-hour clock change.
export function offsetAt(hass, time) {
  const fmt = dateTimeFormat(hass, { timeZoneName: "shortOffset" });
  return fmt.formatToParts(time).find((part) => part.type === "timeZoneName")
    .value;
}

export function repeatedTime(hass, time) {
  const wall = dateTimeFormat(hass, {
    year: "numeric",
    month: "numeric",
    day: "numeric",
    hour: "numeric",
    minute: "numeric",
  });
  const label = wall.format(time);
  return [-120, -60, -30, 30, 60, 120].some(
    (minutes) => wall.format(time + minutes * 60000) === label,
  );
}
