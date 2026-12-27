/** Calendar labels always use the configured HA zone, including accessibility. */
export function dateTimeFormat(hass, options) {
  return new Intl.DateTimeFormat(hass?.language || "en", {
    timeZone: hass?.config?.time_zone || "UTC",
    ...options,
  });
}
/** Add an offset only where two real instants share the same local hour. */
export function selectionTime(hass, time) {
  return dateTimeFormat(hass, {
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
    ...(repeatedTime(hass, time) ? { timeZoneName: "shortOffset" } : {}),
  }).format(time);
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
