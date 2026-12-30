import { dateTimeFormat, nextDayBoundary } from "./time.js";
import { num } from "./shared.js";

const refreshMs = 60000;

export function todayWindow(hass, now) {
  const format = dateTimeFormat(hass, { dateStyle: "short" });
  const date = format.format(now);
  let before = Math.floor(now) - 27 * 3600000;
  let start = Math.floor(now);
  while (start - before > 1) {
    const middle = Math.floor((start + before) / 2);
    if (format.format(middle) === date) start = middle;
    else before = middle;
  }
  return { id: "today-full", start, end: nextDayBoundary(format, now) };
}

function sources(inventory) {
  const ids =
    inventory.devices.find((device) => device.kind === "main")?.entities ?? {};
  const roles = {
    soc: ids.soc,
    power: ids.power,
    pv: ids.pv || ids.pv_generation || ids.ac_pv,
    ...(ids.grid
      ? { grid: ids.grid }
      : { imported: ids.grid_import, exported: ids.grid_export }),
  };
  return Object.fromEntries(
    Object.entries(roles).filter(
      ([, id]) =>
        id && Object.values(roles).filter((value) => value === id).length === 1,
    ),
  );
}

function reading(state, role) {
  const attrs = state.a ?? state.attributes;
  if (attrs?.restored || attrs?.assumed_state || attrs?.stale) return;
  const raw = state.s ?? state.state;
  if (typeof raw !== "number" && (typeof raw !== "string" || !raw.trim()))
    return;
  const value = num(raw);
  if (value == null) return;
  const unit = attrs?.unit_of_measurement;
  if (role === "soc") {
    if (unit === "%" && value >= 0 && value <= 100) return value;
    return;
  }
  if (attrs?.device_class && attrs.device_class !== "power") return;
  if (value < 0 && role !== "grid" && role !== "power") return;
  if (unit === "W") return value;
  if (unit === "kW" && Number.isFinite(value * 1000)) return value * 1000;
}

function segments(states, role, start, end) {
  const points = new Map();
  for (const state of Array.isArray(states) ? states : []) {
    if (!state || typeof state !== "object") continue;
    const time =
      typeof state.lu === "number"
        ? state.lu * 1000
        : Date.parse(state.last_updated);
    if (Number.isFinite(time) && time < end)
      points.set(time, reading(state, role));
  }
  const times = Array.from(points.keys()).sort((a, b) => a - b);
  const result = [];
  for (const [i, time] of times.entries()) {
    const value = points.get(time);
    const from = Math.max(start, time);
    const to = times[i + 1] ?? end;
    if (from < to && value != null)
      append(result, { start: from, end: to, value });
  }
  return result;
}

function append(series, sample) {
  const last = series.at(-1);
  if (last?.end === sample.start && last.value === sample.value)
    series[series.length - 1] = { ...last, end: sample.end };
  else series.push(sample);
}

export function recordedSeries(response, roles, start, end) {
  const result = {};
  const split = (data, positive, negative) => {
    result[positive] = data.map((s) => ({ ...s, value: Math.max(s.value, 0) }));
    result[negative] = data.map((s) => ({
      ...s,
      value: Math.max(-s.value, 0),
    }));
  };
  for (const [role, id] of Object.entries(roles)) {
    if (!Object.hasOwn(response, id)) continue;
    const data = segments(response[id], role, start, end);
    if (role === "grid") split(data, "imported", "exported");
    else if (role === "power") split(data, "batteryCharge", "batteryDischarge");
    else result[role] = data;
  }
  return result;
}

export function recordedAt(series, time) {
  let lo = 0;
  let hi = series.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (series[mid].start <= time) lo = mid + 1;
    else hi = mid;
  }
  const point = series[lo - 1];
  return point && time < point.end ? point.value : undefined;
}

function merge(old, fresh, start) {
  const result = {};
  // An omitted entity can mean that HA has just revoked its read permission.
  for (const [key, samples] of Object.entries(fresh)) {
    const before = (old[key] ?? [])
      .filter((s) => s.start < start)
      .map((s) => (s.end > start ? { ...s, end: start } : s));
    for (const sample of samples) append(before, sample);
    result[key] = before;
  }
  return result;
}

// History is scoped to the current inventory, request and local calendar day.
export class PlanHistory {
  watch(hass, inventory, range, changed) {
    if (!range) {
      this.stop();
      return;
    }
    if (this.inventory !== inventory || this.day !== range.start) {
      this.stop();
      this.inventory = inventory;
      this.day = range.start;
      const roles = sources(inventory);
      const entity_ids = Object.values(roles);
      this.data = {
        status: entity_ids.length ? "loading" : "missing",
        until: Math.min(Date.now(), range.end),
        series: {},
      };
      const read = async () => {
        const end = Math.min(Date.now(), range.end);
        if (end <= range.start) {
          this.timer = setTimeout(read, refreshMs);
          return;
        }
        if (!entity_ids.length) {
          this.data = { status: "missing", until: end, series: {} };
          this.timer = setTimeout(read, refreshMs);
          changed();
          return;
        }
        const previous = this.data;
        const start =
          previous.status === "ready"
            ? Math.max(range.start, Math.min(end, previous.until) - refreshMs)
            : range.start;
        let series;
        try {
          const result = await hass.callWS({
            type: "history/history_during_period",
            entity_ids,
            start_time: new Date(start).toISOString(),
            end_time: new Date(end).toISOString(),
            include_start_time_state: true,
            significant_changes_only: false,
            minimal_response: false,
            no_attributes: false,
          });
          if (read !== this.read) return;
          if (result && typeof result === "object" && !Array.isArray(result))
            series = merge(
              previous.series,
              recordedSeries(result, roles, start, end),
              start,
            );
        } catch {
          // A disabled recorder must leave the forecast usable.
        }
        if (read !== this.read) return;
        this.data = {
          status: series ? "ready" : "error",
          until: end,
          series: series ?? {},
        };
        this.timer = setTimeout(read, refreshMs);
        changed();
      };
      this.read = read;
      if (entity_ids.length) void read();
      else this.timer = setTimeout(read, refreshMs);
    }
    return this.data;
  }

  stop() {
    clearTimeout(this.timer);
    this.inventory = undefined;
    this.day = undefined;
    this.read = undefined;
    this.data = undefined;
  }
}

// Limit SVG geometry to its visible detail for very dense traces. Every
// contiguous run retains its own path and each time bin keeps its extremes.
export function displayedHistory(series, { start, end }) {
  const runs = [];
  let previous;
  for (const sample of series) {
    if (!previous || previous.end !== sample.start) runs.push([]);
    runs.at(-1).push(sample);
    previous = sample;
  }
  return runs.map((run) => {
    const filtered = run.map((sample, i) => {
      const earlier = run[i - 1];
      const later = run[i + 1];
      if (
        !earlier ||
        !later ||
        sample.value === 0 ||
        sample.start - earlier.start > 20000 ||
        later.start - sample.start > 20000
      )
        return sample;
      return {
        ...sample,
        value: 0.9 * sample.value + 0.05 * (earlier.value + later.value),
      };
    });
    if (filtered.length <= 4000) return filtered;
    const reduced = [];
    let first = 0;
    const column = (sample) =>
      Math.floor(((sample.start - start) * 1000) / (end - start));
    while (first < filtered.length) {
      let last = first;
      let min = first;
      let max = first;
      while (
        last + 1 < filtered.length &&
        column(filtered[last + 1]) === column(filtered[first])
      ) {
        last++;
        if (run[last].value < run[min].value) min = last;
        if (run[last].value > run[max].value) max = last;
      }
      for (const i of [...new Set([first, min, max, last])].sort(
        (a, b) => a - b,
      ))
        reduced.push(filtered[i]);
      first = last + 1;
    }
    return reduced;
  });
}
