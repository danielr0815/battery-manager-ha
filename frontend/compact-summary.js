import { programLabel } from "./program-label.js";
import {
  confirmationPending,
  offlineAppliance,
  loadUnavailable,
  powerIssue,
} from "./device-status.js";
import { applianceText } from "./appliances-translations.js";
import { remainingConsumption } from "./compact-series.js";
import { quantity } from "./presentation.js";
import { qualityLocale } from "./quality-translations.js";
import { MAX_POINTS, num } from "./shared.js";
import { forecastWindow, planSeries } from "./panel-plan-model.js";
import { deviceRows, upcoming, watts } from "./panel-model.js";
import { rangeTime, selectionTime } from "./time.js";
import { localize, uiLanguage } from "./translations.js";

const labels = {
  compact: ["Compact", "Kompakt"],
  full: ["Full", "Ausführlich"],
  view: ["Card view", "Kartenansicht"],
  invalid: [
    "Choose compact or full for view.",
    "Für view kompakt (compact) oder ausführlich (full) wählen.",
  ],
  forecast: ["Battery forecast", "Batterieprognose"],
  consumption: ["Consumption", "Verbrauch"],
  loads: ["Loads", "Verbraucher"],
  cascade: ["Storage cascades", "Speicherkaskaden"],
  appliances: ["Appliances", "Haushaltsgeräte"],
  loading: ["Loading installation…", "Anlage wird geladen …"],
  unavailable: [
    "Installation or selection unavailable",
    "Anlage oder Auswahl nicht verfügbar",
  ],
  plan: ["No current plan", "Kein aktueller Plan"],
  minimum: ["Expected minimum", "Erwartetes Minimum"],
  remaining: ["Today’s remaining forecast", "Prognose für den Rest des Tages"],
  forecastPower: ["Planned power", "Geplante Leistung"],
  active: ["scheduled now", "jetzt eingeplant"],
  running: ["running", "in Betrieb"],
  paused: ["paused", "pausiert"],
  idle: ["No active cycle", "Kein aktiver Durchgang"],
  advice: ["Start recommended", "Start empfohlen"],
  alerts: ["Devices requiring attention", "Geräte mit Hinweisen"],
  measured: ["Measured", "Gemessen"],
  more: ["more", "weitere"],
  on: ["switched on", "eingeschaltet"],
  grid: ["Check grid charging", "Netzladung prüfen"],
  learning: ["Learned forecast share", "Gelernter Prognoseanteil"],
  stale: ["Outdated learning data", "Veraltete Lerndaten"],
};

export function compactText(hass, key) {
  return labels[key][uiLanguage(hass).toLowerCase().startsWith("de") ? 1 : 0];
}

function list(items) {
  return Array.isArray(items) ? items.filter(Boolean) : [];
}

export function targets(kind, devices, selection) {
  if (kind === "appliances")
    return devices.filter(
      (d) => d.kind === "appliance" && (!selection || selection.includes(d.id)),
    );
  const cascades = devices.filter((d) => d.kind === "cascade");
  const managed = new Set(
    cascades.flatMap((d) => [...list(d.members), d.terminal]),
  );
  if (kind === "loads")
    return devices.filter(
      (d) =>
        ["load", "storage"].includes(d.kind) &&
        !d.cascade_managed &&
        !managed.has(d.id),
    );
  if (kind === "cascade")
    return devices.filter((d) => d.kind === "cascade" || managed.has(d.id));
  return [];
}

function reading(hass, entityId) {
  const state = entityId && hass.states?.[entityId];
  return !state || ["unknown", "unavailable"].includes(state.state)
    ? undefined
    : state;
}

function soc(hass, id) {
  const state = reading(hass, id);
  const unit = state?.attributes?.unit_of_measurement;
  if (state?.attributes?.restored || state?.attributes?.assumed_state)
    return "—";
  const value = num(state?.state);
  return value >= 0 && value <= 100 && (!unit || unit === "%")
    ? quantity(hass, value, "%")
    : "—";
}

function forecast({ hass, roles, plan, config, inventory, t }) {
  // The forecast entity's numeric state is a one-hour prediction, never SOC now.
  const value = `SOC ${soc(hass, roles.soc)}`;
  const lines = [];
  const series = planSeries(plan);
  const range = series && forecastWindow(series, config.hours);
  if (!range) return { value, lines };
  const { start: t0, end: t1 } = range;
  const visible = series.curve.filter((p) => p.time <= t1);
  const minimum = visible.reduce((a, b) => (a.soc <= b.soc ? a : b));
  lines.push(
    `${t("minimum")} ${quantity(hass, minimum.soc, "%")} · ${selectionTime(hass, minimum.time)}`,
  );
  const rows = deviceRows(hass, inventory, plan.attributes);
  const next = upcoming(
    hass,
    rows,
    plan.attributes,
    Math.max(Date.now(), t0),
  )[0];
  if (next && next.time <= t1)
    lines.push(
      `${selectionTime(hass, next.time)} · ${next.title} · ${next.action}`,
    );
  lines.push(
    `${localize(hass, "card_selected_period")} · ${rangeTime(hass, range)}`,
  );
  const firstBeyond = series.curve[visible.length];
  // The SVG clips the same connecting line as the panel at a partial horizon.
  const chartPoints = firstBeyond ? [...visible, firstBeyond] : visible;
  const stride = Math.ceil(chartPoints.length / MAX_POINTS);
  const coordinates = chartPoints
    .filter(
      (p, i) => i % stride === 0 || p === minimum || i >= visible.length - 1,
    )
    .map(
      (p) =>
        `${(((p.time - t0) * 128) / (t1 - t0) + 1).toFixed(2)},${(33 - Math.max(0, Math.min(p.soc, 100)) * 0.32).toFixed(2)}`,
    )
    .join(" ");
  const chart = `<svg viewBox="0 0 130 34" aria-hidden="true"><polyline fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" points="${coordinates}"/></svg>`;
  return { value, lines, chart, window: range.id };
}

function consumption({ hass, plan, quality, t }) {
  const attrs = plan?.attributes;
  const { energy, power } = remainingConsumption(
    hass,
    attrs?.consumption_forecast,
  );
  const lines = [];
  if (power != null)
    lines.push(`${t("forecastPower")} · ${quantity(hass, power, "W", 0)}`);
  const profile = attrs?.consumption_profile;
  const share = num(profile?.learned_duration_fraction);
  if (share >= 0 && share <= 1)
    lines.push(`${t("learning")} · ${quantity(hass, share * 100, "%", 0)}`);
  const presence =
    quality.info.presence ?? (!attrs?.presence_entity && profile?.presence);
  const mode = presence?.profile === "regular" ? "regular" : presence?.source;
  if (["regular", "automatic", "manual"].includes(mode))
    lines.push(localize(hass, `presence_profile_${mode}`));
  return {
    value: quantity(hass, energy, "kWh", 2),
    lines: [t("remaining"), ...lines],
    warning: Object.values(profile?.measurement_freshness ?? {}).some(
      (row) => row?.configured && (row.stale || row.yesterday_empty),
    )
      ? t("stale")
      : "",
  };
}

function loads({ hass, plan, devices, t }) {
  const configured = new Set(devices.map((d) => d.id));
  const items = list(plan?.attributes.loads).filter(
    (load) => configured.has(load.load_id) && !load.managed_by_cascade,
  );
  if (!devices.length)
    return {
      value: "—",
      lines: [localize(hass, "card_no_loads_outside_cascades_configured")],
    };
  const active = items.filter((load) => load.active === true);
  const known =
    items.length === devices.length &&
    items.every((load) => typeof load.active === "boolean");
  const feedback = devices.map(
    (device) =>
      reading(
        hass,
        device.entities?.[device.kind === "storage" ? "charging" : "input"],
      )?.state,
  );
  const observed = feedback.every((value) => ["on", "off"].includes(value));
  const value = observed
    ? `${feedback.filter((value) => value === "on").length} / ${devices.length} ${t("on")}`
    : known
      ? `${active.length} / ${devices.length} ${t("active")}`
      : `${devices.length} ${t("loads")}`;
  const lines = [];
  // A switched input may only be waking a storage device. Its state is not
  // evidence that power is flowing or that a recommendation was executed.
  const powers = devices.map((d) => watts(reading(hass, d.entities?.power)));
  if (powers.every(Number.isFinite))
    lines.push(
      `${t("measured")} · ${quantity(
        hass,
        powers.reduce((a, b) => a + b, 0),
        "W",
        0,
      )}`,
    );
  else if (
    active.length &&
    active.every((item) => num(item.planning_power_w) != null)
  )
    lines.push(
      `${t("forecastPower")} · ${active.some((item) => item.planning_power_source === "sensor_absence") ? "≈ " : ""}${quantity(
        hass,
        active.reduce((a, b) => a + num(b.planning_power_w), 0),
        "W",
        0,
      )}`,
    );
  const now = Date.now();
  const next = items
    .flatMap((item) =>
      list(item.schedule).map((b) => ({
        at: Date.parse(b.start),
        name: item.name || item.load_id,
      })),
    )
    .filter((b) => b.at > now)
    .sort((a, b) => a.at - b.at)[0];
  if (next)
    lines.push(
      `${localize(hass, "next_run")} · ${selectionTime(hass, next.at)} · ${next.name}`,
    );
  return { value, lines };
}

function cascade({ hass, devices, plan, t }) {
  const groups = devices.filter((d) => d.kind === "cascade");
  if (!groups.length)
    return {
      value: "—",
      lines: [localize(hass, "card_no_cascades_configured")],
    };
  const current = groups.map((device) => {
    const live = reading(hass, device.entities?.phase);
    const data =
      live?.attributes ??
      list(plan?.attributes.cascades).find((c) => c.cascade_id === device.id);
    const phase = data?.hands_off
      ? "hands_off"
      : data?.fault
        ? "fault"
        : (live?.state ?? data?.phase);
    return { device, phase };
  });
  const { device, phase } =
    current.find((c) => ["fault", "hands_off"].includes(c.phase)) ?? current[0];
  const phaseKey = `cascade_phase_${phase}`;
  const label = localize(hass, phaseKey);
  const members = list(device.members);
  const lines = [
    `${device.name} · ${label === phaseKey ? localize(hass, "cascade_phase_unknown") : label}`,
  ];
  if (groups.length > 1) lines.push(`+ ${groups.length - 1} ${t("more")}`);
  const values = members.slice(0, 2).map((id) => {
    const d = devices.find((candidate) => candidate.id === id);
    return d ? `${d.name} ${soc(hass, d.entities?.soc)}` : "—";
  });
  if (members.length > 2) values.push(`+${members.length - 2}`);
  return { value: values.join(" · ") || "—", lines };
}

function appliances({ hass, devices, t, advice }) {
  const items = devices.map((d) => ({
    d,
    status: reading(hass, d.entities?.status)?.state,
  }));
  const active = items.filter((row) =>
    ["running", "paused"].includes(row.status),
  );
  const lines = active.slice(0, 2).map(({ d, status }) => {
    const program = reading(hass, d.entities?.program)?.state;
    const remaining = reading(hass, d.entities?.remaining);
    return [
      d.name,
      programLabel(program, hass.language),
      status === "paused" && t("paused"),
      remaining &&
        quantity(
          hass,
          remaining.state,
          remaining.attributes?.unit_of_measurement || "min",
          0,
        ),
    ]
      .filter(Boolean)
      .join(" · ");
  });
  const suggested = items.find(
    ({ d, status }) => status === "idle" && advice?.has(d.id),
  );
  if (suggested) lines.push(`${t("advice")} · ${suggested.d.name}`);
  const unknown = items.some((row) => !row.status);
  const value = active.length
    ? `${active.length} ${t("running")}`
    : unknown || !items.length
      ? "—"
      : t("idle");
  if (!items.length) lines.push(applianceText(hass, "empty"));
  return { value, lines };
}

export function summaryFor(context) {
  const { kind, hass, quality, plan, devices } = context;
  const t = (key) => compactText(hass, key);
  const usable = plan && !quality.invalid;
  const attrs = usable ? plan.attributes : undefined;
  const result = { forecast, consumption, loads, cascade, appliances }[kind]({
    ...context,
    plan: usable ? plan : undefined,
    t,
  });
  const warnings = [];
  const q = qualityLocale(hass);
  if (!usable)
    warnings.push(
      quality.info.status ? q.code(quality.info.status) : t("plan"),
    );
  if (quality.info.presence?.handover === "waiting")
    warnings.push(q.text("waiting_handover"));
  if (result.warning) warnings.push(result.warning);
  if (["forecast", "loads"].includes(kind) && attrs?.load_grid_guard?.active)
    warnings.push(localize(hass, "load_grid_guard_active"));
  const byId = new Map(list(attrs?.loads).map((item) => [item.load_id, item]));
  const conditions = (
    kind === "forecast" ? context.inventory.devices : devices
  ).filter((d) => {
    const status = reading(hass, d.entities?.status);
    if (d.kind === "appliance")
      return (
        (!status && !offlineAppliance(hass, d)) || status?.state === "error"
      );
    const phase = reading(hass, d.entities?.phase);
    if (
      d.kind === "cascade" &&
      (["fault", "hands_off"].includes(phase?.state) ||
        phase?.attributes?.fault ||
        phase?.attributes?.hands_off)
    )
      return true;
    const decision = attrs?.load_decisions?.[d.id];
    const load = byId.get(d.id);
    if (load?.device_disabled) return false;
    const issue = powerIssue(
      load,
      reading(hass, d.entities?.warning)?.state === "on",
    );
    return (
      reading(hass, d.entities?.fault)?.state === "on" ||
      load?.soc_stale ||
      (issue && issue !== "offline") ||
      loadUnavailable(load) ||
      confirmationPending((decision ?? load)?.execution, load) ||
      (decision ?? load)?.execution?.phase === "restart_reconciliation" ||
      load?.feedin_waiting_for_confirmation ||
      decision?.waiting_for_confirmation
    );
  });
  if (conditions.length)
    warnings.push(
      `${t("alerts")} · ${conditions[0].name}${conditions.length > 1 ? " +" + (conditions.length - 1) : ""}`,
    );
  if (hass.user?.is_admin && ["forecast", "loads", "cascade"].includes(kind)) {
    const relevant = kind === "forecast" ? context.inventory.devices : devices;
    if (
      relevant.some((d) =>
        ["fault", "blocked", "stopping"].includes(
          reading(hass, d.entities?.grid_charge)?.state,
        ),
      )
    )
      warnings.push(t("grid"));
  }
  return { ...result, warning: warnings.join(" · ") };
}
