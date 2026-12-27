import { offsetAt } from "./time.js";

const HOUR = 3600000;

function wallClock(hass) {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: hass?.config?.time_zone || "UTC",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
}

function wallLabel(clock, time) {
  const values = Object.fromEntries(
    clock.formatToParts(time).map(({ type, value }) => [type, value]),
  );
  return `${values.year}-${values.month}-${values.day}T${values.hour}:${values.minute}`;
}

export function localGridChargeTime(hass, value) {
  const time = Date.parse(value);
  return Number.isFinite(time) ? wallLabel(wallClock(hass), time) : "";
}

export function gridChargeTimeOptions(hass, value) {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value)) return [];
  const nominal = Date.parse(`${value}Z`);
  if (!Number.isFinite(nominal)) return [];
  const clock = wallClock(hass);
  // Sampling both sides of the wall date collects the offsets in use around
  // a transition. A round trip discards imaginary times in a forward jump.
  const offsets = new Set(
    [-36, 0, 36].map((hours) => {
      const probe = nominal + hours * HOUR;
      return Date.parse(`${wallLabel(clock, probe)}Z`) - probe;
    }),
  );
  return [...offsets]
    .map((offset) => nominal - offset)
    .filter((time) => wallLabel(clock, time) === value)
    .sort((a, b) => a - b)
    .map((time, index) => ({
      index: String(index),
      value: new Date(time).toISOString(),
      offset: offsetAt(hass, time),
    }));
}

export function existingGridChargeTime(hass, value) {
  const local = localGridChargeTime(hass, value);
  const options = gridChargeTimeOptions(hass, local);
  const original = Date.parse(value);
  return {
    local,
    occurrence:
      options.find(({ value }) => {
        const minute = Date.parse(value);
        return original >= minute && original < minute + 60000;
      })?.index ?? "",
  };
}
