import {
  quantity as learningQuantity,
  dailyEnergy,
  timeAxis,
  timeRange,
} from "./presentation.js";
import { PlanDisplay } from "./plan-state.js";
import { QualityDisplay } from "./quality.js";
import { dateTimeFormat, selectionTime } from "./time.js";
import {
  consumption_card_style_0,
  consumption_card_style_1,
} from "./styles.js";
import { localize } from "./translations.js";
import {
  CONSUMPTION_CARD_TYPE,
  esc,
  num,
  AC_COLOR,
  DC48_LAYER_COLOR,
  DC24_LAYER_COLOR,
  PLANNED_LAYER_COLOR,
  DOCS_URL,
} from "./shared.js";
import {
  updateDisclosure,
  replaceCardHTML,
  restoreChartSelection,
  bindEntityButtons,
} from "./dom.js";
import { stateNotice, sourceHealthReport } from "./reports.js";

const TOTAL_COLOR = "var(--primary-text-color, #212121)";
const GRID_COLOR = "var(--battery-manager-grid-import-color, #a149bc)";

// Each value applies to an interval. Start a new segment after missing data.
function stepPath(points, values, x, y) {
  let previousEnd = null;
  return points
    .map((point, index) => {
      const value = values[index];
      if (value == null) {
        previousEnd = null;
        return "";
      }
      const height = y(value).toFixed(1);
      const start =
        previousEnd === point.time
          ? `V${height}`
          : `M${x(point.time).toFixed(1)},${height}`;
      previousEnd = point.end;
      return `${start}H${x(point.end).toFixed(1)}`;
    })
    .join("");
}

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

export function isConsumptionEntity(stateObj) {
  const cf = stateObj?.attributes?.consumption_forecast;
  return (
    Array.isArray(cf) &&
    cf.length > 1 &&
    typeof cf[0] === "object" &&
    cf[0] !== null &&
    "t" in cf[0] &&
    "ac_w" in cf[0]
  );
}

export function findConsumptionEntity(hass, entities) {
  const candidates = (entities || []).filter(
    (id) => id.startsWith("sensor.") && isConsumptionEntity(hass.states[id]),
  );
  return (
    candidates.find((id) => id.includes("soc_forecast")) || candidates[0] || ""
  );
}

export class BatteryManagerConsumptionCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = undefined;
    this._hass = undefined;
    this._lastState = undefined;
    this._planDisplay = new PlanDisplay();
    this._quality = new QualityDisplay();
    this._width = 0;
    this._chartMeta = null;
    this._kbIndex = null;
    this._shownSlot = null;
    this._rafId = null;
    this._pointerEv = null;
    this._view = "end";
    this._resizeObserver = new ResizeObserver(() => {
      const width = this.clientWidth;
      if (width && Math.abs(width - this._width) > 4) {
        this._width = width;
        this._render();
      }
    });
  }

  connectedCallback() {
    this._resizeObserver.observe(this);
  }

  disconnectedCallback() {
    this._resizeObserver.disconnect();
    this._cancelPendingFrame();
  }

  setConfig(config) {
    if (!config || typeof config !== "object") {
      throw new Error(localize(this._hass, "invalid_config"));
    }
    if (config.entity != null && typeof config.entity !== "string") {
      throw new Error(
        `${CONSUMPTION_CARD_TYPE}: ${localize(this._hass, "invalid_entity")}`,
      );
    }
    if (
      config.hours != null &&
      (typeof config.hours !== "number" || !Number.isFinite(config.hours))
    ) {
      throw new Error(
        `${CONSUMPTION_CARD_TYPE}: ${localize(this._hass, "invalid_hours")}`,
      );
    }
    this._config = { hours: 48, ...config };
    this._view = "end";
    this._selectedTime = null;
    this._lastState = undefined;
    this._lastPresenceState = undefined;
    this._render();
  }

  set hass(hass) {
    const presentationChanged =
      hass.language !== this._hass?.language ||
      hass.config?.time_zone !== this._hass?.config?.time_zone;
    this._hass = hass;
    const stateObj = this._config?.entity
      ? hass.states[this._config.entity]
      : undefined;
    const presenceState = hass.states[stateObj?.attributes?.presence_entity];
    const validityChanged = this._quality.read(hass, stateObj);
    if (
      stateObj !== this._lastState ||
      presentationChanged ||
      validityChanged
    ) {
      this._lastState = stateObj;
      this._lastPresenceState = presenceState;
      this._render();
      return;
    }
    if (presenceState !== this._lastPresenceState) {
      this._lastPresenceState = presenceState;
      const region = this.shadowRoot.getElementById("live-presence");
      if (region) updateDisclosure(region, this._presenceHTML(stateObj));
      else this._render();
    }
    this._quality.update(this);
  }

  _presenceHTML(plan) {
    const linked = plan?.attributes?.presence_entity;
    const diagnostic = this._hass?.states?.[linked];
    const presence = linked
      ? ["unknown", "unavailable"].includes(diagnostic?.state)
        ? undefined
        : diagnostic?.attributes?.presence
      : plan?.attributes?.consumption_profile?.presence;
    return this._renderPresence(presence, (key) => localize(this._hass, key));
  }

  getCardSize() {
    return 4;
  }

  getGridOptions() {
    return { rows: 4, columns: 12, min_rows: 3, min_columns: 6 };
  }

  static getStubConfig(hass, entities, entitiesFallback) {
    return {
      entity:
        findConsumptionEntity(hass, entities) ||
        findConsumptionEntity(hass, entitiesFallback),
    };
  }

  static getConfigForm() {
    return {
      computeLabel: (schema) => localize(null, `field_${schema.name}`),
      schema: [
        {
          name: "entity",
          required: true,
          selector: { entity: { domain: "sensor" } },
        },
        { name: "title", selector: { text: {} } },
        {
          name: "hours",
          default: 48,
          selector: { number: { min: 6, max: 96, step: 1, mode: "box" } },
        },
      ],
    };
  }

  _message(text) {
    return `<div class="msg">${text}</div>`;
  }

  _render() {
    try {
      this._renderInner();
    } catch (err) {
      console.error(`[${CONSUMPTION_CARD_TYPE}] render failed:`, err);
      this._renderError(err);
    }
  }

  _renderError(err) {
    if (!this.shadowRoot) {
      return;
    }
    const detail = err instanceof Error ? err.message : String(err);
    replaceCardHTML(
      this,
      `
      ${consumption_card_style_0}
      <ha-card>
        <span class="error">${esc(localize(this._hass, "render_error"))} ${esc(
          detail,
        )}</span>
        ${this._quality.markup(this._hass)}
      </ha-card>
    `,
    );
    this._quality.bind(this);
  }

  _renderInner() {
    if (!this.shadowRoot || !this._config) {
      return;
    }
    this._kbIndex = null;
    this._shownSlot = null;
    this._chartMeta = null;
    this._statsText = "";
    const hass = this._hass;
    const t = (key) => localize(hass, key);

    let body;
    let header = this._config.title;
    const liveState = hass?.states?.[this._config.entity];
    this._quality.read(hass, liveState);
    const presence = this._presenceHTML(liveState);
    const stateObj = this._quality.plan(
      this._planDisplay.read(
        this._config.entity,
        liveState,
        isConsumptionEntity,
      ),
    );

    if (!this._config.entity) {
      body = this._message(t("no_entity"));
    } else if (!stateObj) {
      body = this._message(`${t("not_found")} ${esc(this._config.entity)}`);
    } else if (!isConsumptionEntity(stateObj)) {
      body = this._message(t("no_consumption"));
      if (presence) header ??= t("chart_label_consumption");
    } else {
      header = this._config.title ?? t("chart_label_consumption");
      body = this._renderChart(stateObj, t);
      if (!this._quality.invalid)
        body +=
          this._renderSupplyLearning(
            stateObj.attributes.consumption_profile,
            t,
          ) + this._renderLearning(stateObj.attributes.consumption_profile, t);
    }

    replaceCardHTML(
      this,
      `
      ${consumption_card_style_1}
      <ha-card>
        <div class="header">
          <div class="title">${esc(header ?? "")}</div>
          <div class="stats">${this._quality.invalid ? "" : this._statsText || ""}</div>
        </div>
        ${this._quality.markup(hass)}${stateNotice(hass, stateObj, this._quality.info.planning?.last_valid_at)}<div id="live-presence">${presence}</div>${body}${this._quality.invalid ? "" : sourceHealthReport(hass, stateObj?.attributes?.source_health)}
      </ha-card>
    `,
    );
    this._quality.bind(this);
    this._attachChartHandlers();
    for (const button of this.shadowRoot.querySelectorAll(
      "[data-consumption-view]",
    )) {
      button.addEventListener("click", () => {
        if (button.dataset.consumptionView === this._view) return;
        this._view = button.dataset.consumptionView;
        this._cancelPendingFrame();
        this._render();
      });
    }
    bindEntityButtons(this);
    restoreChartSelection(this);
  }

  _renderChart(stateObj, t) {
    const a = stateObj.attributes;
    let points = a.consumption_forecast
      .filter((p) => p && p.t != null)
      .map((p) => ({
        time: new Date(p.t).getTime(),
        duration: num(p.duration_h),
        ac: num(p.ac_w) ?? 0,
        dc48: num(p.dc48_w) ?? 0,
        dc24: num(p.dc24_w) ?? 0,
        loads: num(p.loads_w) ?? 0,
        psu24: num(p.psu24_ac_w),
        psu48: num(p.psu48_ac_w),
        acTotal: num(p.ac_total_w),
        grid: num(p.grid_import_w),
        dcEstimate: num(p.dc_estimate_w),
        psuSource: p.psu_source,
        acLearned: typeof p.src === "string" && p.src.split("/")[0] === "L",
        dcLearned: typeof p.src === "string" && p.src.split("/")[1] === "L",
      }))
      .filter((p) => Number.isFinite(p.time));
    points.sort((a, b) => a.time - b.time);
    points = points.map((p, i) => ({
      ...p,
      end:
        p.time +
        (p.duration > 0
          ? Math.round(p.duration * 3600000)
          : i + 1 < points.length
            ? points[i + 1].time - p.time
            : 3600000),
    }));
    if (!points.length) return this._message(t("no_data"));
    const horizonMs = Number(this._config.hours) * 3600000;
    const cutoff = horizonMs > 0 ? points[0].time + horizonMs : Infinity;
    points = points
      .filter((p) => p.time < cutoff && p.end > p.time)
      .map((p) => ({ ...p, end: Math.min(p.end, cutoff) }));
    if (!points.length) return this._message(t("no_data"));
    const durs = points.map((p) => (p.end - p.time) / 3600000);
    const t0 = points[0].time;
    const t1 = points[points.length - 1].end;
    if (t1 <= t0) {
      return this._message(t("no_data"));
    }

    const width = Math.max((this._width || this.clientWidth || 320) - 24, 132);
    const margin = { top: 30, right: 8, bottom: 24, left: 44 };
    const plotH = 120;
    const height = margin.top + plotH + margin.bottom;
    const plotW = width - margin.left - margin.right;

    const hasAc = points.some((p) => p.acTotal != null);
    const acView = hasAc && this._view === "ac";
    const viewLabel = t(
      acView ? "consumption_view_ac" : "consumption_view_end",
    );
    const totals = points.map((p) =>
      acView ? p.acTotal : p.ac + p.dc48 + p.dc24 + p.loads,
    );
    const gridValues = acView ? points.map((p) => p.grid) : [];
    const showGrid = gridValues.some((power) => power != null);

    const layers = [
      {
        key: "ac",
        name: t(acView ? "consumption_ac_load" : "level_ac"),
        color: AC_COLOR,
      },
      ...(acView
        ? [
            {
              key: "psu48",
              name: t("consumption_psu48"),
              color: DC48_LAYER_COLOR,
            },
            {
              key: "psu24",
              name: t("consumption_psu24"),
              color: DC24_LAYER_COLOR,
            },
          ]
        : [
            { key: "dc48", name: t("level_dc48"), color: DC48_LAYER_COLOR },
            { key: "dc24", name: t("level_dc24"), color: DC24_LAYER_COLOR },
          ]),
      { key: "loads", name: t("planned_loads"), color: PLANNED_LAYER_COLOR },
    ];

    // Keep the whole stack visible when the supplied total is missing.
    const stackTotals = points.map((point) =>
      layers.reduce((sum, { key }) => sum + (point[key] ?? 0), 0),
    );
    const peak = Math.max(
      ...stackTotals,
      ...totals.filter((v) => v != null),
      ...gridValues.filter((v) => v != null),
    );
    const yMax = Math.max(100, Math.ceil((peak * 1.1) / 100) * 100);
    const x = (time) => margin.left + ((time - t0) / (t1 - t0)) * plotW;
    const y = (w) => margin.top + (1 - w / yMax) * plotH;

    const line = "var(--divider-color, #e0e0e0)";
    const text = "var(--secondary-text-color, #727272)";
    const svg = [];

    // Horizontal grid + y labels (W)
    for (const frac of [0, 0.25, 0.5, 0.75, 1]) {
      const w = Math.round(yMax * frac);
      svg.push(
        `<line x1="${margin.left}" y1="${y(w)}" x2="${width - margin.right}"
          y2="${y(w)}" stroke="${line}" stroke-width="1"/>`,
        `<text x="${margin.left - 5}" y="${y(w) + 3}" text-anchor="end"
          font-size="13" fill="${text}">${w}</text>`,
      );
    }
    svg.push(
      `<text x="${margin.left - 5}" y="${margin.top - 16}" text-anchor="end"
        font-size="13" fill="${text}">W</text>`,
    );

    const timeZone = this._hass?.config?.time_zone;
    svg.push(timeAxis(this._hass, t0, t1, x, height));
    // Only the affected consumption path dims; planned loads stay visible.
    const barMeta = [];
    points.forEach((p, i) => {
      const x0 = x(p.time);
      const bw = Math.max(x(p.time + durs[i] * 3600000) - x0 - 1, 1);
      barMeta.push({ cx: x0 + bw / 2 });
      svg.push(`<g>`);
      let cum = 0;
      for (const layer of layers) {
        const v = p[layer.key] ?? 0;
        if (v > 0.05) {
          const learned =
            layer.key === "ac"
              ? p.acLearned
              : acView || layer.key === "loads" || p.dcLearned;
          svg.push(
            `<rect data-layer="${layer.key}" opacity="${learned ? 0.88 : 0.35}" x="${x0.toFixed(1)}" y="${y(cum + v).toFixed(1)}"
              width="${bw.toFixed(1)}" height="${(y(cum) - y(cum + v)).toFixed(
                1,
              )}" fill="${layer.color}"/>`,
          );
        }
        cum += v;
      }
      svg.push("</g>");
    });

    if (acView) {
      svg.push(`<path data-series="ac-total" d="${stepPath(points, totals, x, y)}" fill="none"
        stroke="${TOTAL_COLOR}" stroke-width="1.5" stroke-linejoin="round"/>`);
    } else {
      // Total line through the bar-top midpoints.
      const totalCoords = totals
        .map((total, i) => `${barMeta[i].cx.toFixed(1)},${y(total).toFixed(1)}`)
        .join(" ");
      svg.push(
        `<polyline points="${totalCoords}" fill="none" stroke="${TOTAL_COLOR}"
        stroke-width="1.5" stroke-linejoin="round"/>`,
      );
    }
    if (showGrid) {
      const path = stepPath(points, gridValues, x, y);
      svg.push(
        `<path data-series="grid-import" d="${path}" fill="none" stroke="${GRID_COLOR}"
          stroke-width="2.5" stroke-dasharray="4 3" stroke-linejoin="round"/>`,
      );
    }

    // "now" marker at the left edge of slot 0.
    svg.push(
      `<line x1="${x(t0)}" y1="${margin.top}" x2="${x(t0)}"
        y2="${margin.top + plotH}" stroke="${text}" stroke-width="1"
        stroke-dasharray="3 3"/>`,
      `<text x="${x(t0) + 3}" y="${margin.top + 8}" font-size="13"
        fill="${text}">${t("now")} ${totals[0] == null ? "—" : `${Math.round(totals[0])} W`}</text>`,
    );

    // Hover overlay target (events attached after innerHTML assignment)
    svg.push(
      `<rect id="hover-target" x="${margin.left}" y="${margin.top}"
        width="${plotW}" height="${plotH}" fill="transparent"/>`,
      `<g id="hover-marker"></g>`,
    );

    this._chartMeta = {
      points,
      durs,
      totals,
      barMeta,
      x,
      margin,
      plotH,
      t0,
      t1,
      layers,
      acView,
    };

    // Per-day kWh sums (today / tomorrow) per layer, from W x slot hours.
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
    const dailySegments = [
      daySegments(points, t0, tomorrow),
      daySegments(points, tomorrow, boundary(2)),
    ];
    const perDay = (powerAt) =>
      dailyEnergy(
        this._hass,
        ...dailySegments.map((segments) => {
          if (!segments.length) return undefined;
          let energy = 0;
          for (const [index, duration] of segments) {
            const power = powerAt(index);
            if (power == null) return undefined;
            energy += (power * duration) / 1000;
          }
          return energy;
        }),
      );
    const totalPerDay = perDay((i) => totals[i]);
    const gridPerDay = showGrid ? perDay((i) => gridValues[i]) : "";
    const next = points[1];
    const at = dateTimeFormat(this._hass, {
      hour: "2-digit",
      minute: "2-digit",
    });
    const change = next
      ? ` · ${at.format(next.time)} ${learningQuantity(this._hass, totals[1], "W", 0)}`
      : "";
    this._statsText = `${esc(hasAc ? viewLabel : t("total"))} · ${learningQuantity(this._hass, totals[0], "W", 0)}${change} · ${esc(t("remaining_plan"))} · ${totalPerDay}`;

    const anyStatic = points.some(
      (p) => !p.acLearned || (!acView && !p.dcLearned),
    );
    const legend =
      layers
        .map(
          (layer) =>
            `<span><span class="dot" style="background:${layer.color}"></span>${esc(
              layer.name,
            )} (${perDay((i) => points[i][layer.key])})</span>`,
        )
        .join("") +
      `<span><span class="dot" style="background:${TOTAL_COLOR}"></span>${esc(
        t("total"),
      )} (${totalPerDay})</span>` +
      (showGrid
        ? `<span><span class="grid-swatch" style="border-color:${GRID_COLOR}"></span>${esc(t("consumption_grid_import"))} (${gridPerDay})</span>`
        : "") +
      (anyStatic ? `<span class="off">${esc(t("static_hint"))}</span>` : "");

    // Screen-reader summary (same pattern as the SOC chart).
    let maxP = points[0];
    let maxTotal = -Infinity;
    const whenFmt = dateTimeFormat(this._hass, {
      weekday: "short",
      hour: "2-digit",
      minute: "2-digit",
    });
    points.forEach((p, i) => {
      if (totals[i] != null && totals[i] > maxTotal) {
        maxTotal = totals[i];
        maxP = p;
      }
    });
    const summary = this._quality.invalid
      ? `${t("forecast_retained_chart")} · ${timeRange(this._hass, t0, t1)}`
      : `${timeRange(this._hass, t0, t1)} · ${hasAc ? viewLabel : t("chart_label_consumption")}: ${t("now")} ${totals[0] == null ? "—" : `${Math.round(totals[0])} W`}, ` +
        `${t("sr_max")} ${Math.round(maxTotal)} W (${whenFmt.format(
          maxP.time,
        )}).` +
        (showGrid ? ` ${t("consumption_grid_import")} (${gridPerDay}).` : "");

    return `
      ${
        hasAc
          ? `<div class="consumption-views" role="group" aria-label="${esc(t("consumption_view"))}">
        <button type="button" data-consumption-view="end" data-focus-key="consumption-end" aria-pressed="${!acView}">${esc(t("consumption_view_end"))}</button>
        <button type="button" data-consumption-view="ac" data-focus-key="consumption-ac" aria-pressed="${acView}">${esc(t("consumption_view_ac"))}</button>
      </div>`
          : ""
      }
      <svg id="chart" role="img" tabindex="0" data-focus-key="consumption-chart" style="touch-action:pan-y" aria-label="${esc(summary)}" ${this._quality.invalid ? 'aria-describedby="plan-state-warning"' : ""}
        width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">
        ${svg.join("\n")}
      </svg>
      <div class="readout" id="readout" aria-live="polite">&nbsp;</div>
      <div class="visually-hidden">${esc(summary)} ${esc(
        this._quality.invalid ? "" : this._statsText,
      )} ${esc(t("kbd_hint"))}</div>
      <div class="legend">${legend}</div>
    `;
  }

  _renderPresence(presence, t) {
    if (!presence?.state) return "";
    const label = (field, value) => {
      if (typeof value !== "string" || !value) return "—";
      const key = `presence_${field}_${value}`;
      const translated = t(key);
      return translated === key ? value : translated;
    };
    const sources = (ids) =>
      (Array.isArray(ids)
        ? ids.filter((id) => typeof id === "string").join(", ")
        : "") || "—";
    const clock = dateTimeFormat(this._hass, {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
    const at = (value) =>
      Number.isFinite(Date.parse(value))
        ? clock.format(Date.parse(value))
        : "—";
    const since = at(presence.since);
    const state = label("state", presence.state);
    const rows = [
      ["mode", label("mode", presence.mode)],
      ["source", label("source", presence.source)],
      ["since", since],
      ["duration", learningQuantity(this._hass, presence.duration, "min")],
      ["reason", label("reason", presence.reason)],
      ["active", sources(presence.active)],
      ["ignored", sources(presence.ignored)],
    ];
    const profile =
      presence.profile === "regular"
        ? "regular"
        : ["manual", "automatic"].includes(presence.source)
          ? presence.source
          : undefined;
    const context = [
      profile ? label("profile", profile) : "",
      presence.mode === "observe"
        ? t("presence_observing")
        : presence.mode
          ? `${t("presence_mode")} · ${label("mode", presence.mode)}`
          : "",
      presence.blocked ? t("presence_blocked") : "",
    ].filter(Boolean);
    const next = [
      presence.visit_at
        ? `${t("presence_visit_at")} ${at(presence.visit_at)}`
        : "",
      presence.next_action && presence.next_at
        ? `${label("next", presence.next_action)} · ${at(presence.next_at)}`
        : "",
    ].filter(Boolean);
    const sensors = Array.isArray(presence.sensors)
      ? presence.sensors.filter((sensor) => sensor?.entity_id)
      : [];
    const sensorRows = sensors.map((sensor) => {
      const detail = [
        label("level", sensor.level),
        label("signal", sensor.state),
        label("evidence", sensor.reason),
        num(sensor.remaining_s) !== undefined
          ? `${learningQuantity(this._hass, sensor.remaining_s, "s")} ${t("presence_remaining")}`
          : "",
      ].filter(Boolean);
      return `<li><strong>${esc(sensor.name || sensor.entity_id)}</strong> · ${esc(detail.join(" · "))}<br><small>${esc(sensor.entity_id)}</small></li>`;
    });
    return `
      ${context.length ? `<p class="presence-context">${esc(context.join(" "))}</p>` : ""}
      ${next.length ? `<p class="presence-next">${esc(next.join(" · "))}</p>` : ""}
      <details class="presence-details" data-view-key="consumption-presence">
        <summary>${esc(t("presence_title"))} · ${esc(state)}</summary>
        <dl>${rows.map(([key, value]) => `<dt>${esc(t(`presence_${key}`))}</dt><dd>${esc(value)}</dd>`).join("")}</dl>
        ${sensorRows.length ? `<strong>${esc(t("presence_sensors"))}</strong><ul class="sensor-evidence">${sensorRows.join("")}</ul>` : ""}
        ${["observe", "auto"].includes(presence.mode) ? `<p>${esc(label("switch", presence.mode))}</p>` : ""}
      </details>`;
  }

  _renderSupplyLearning(profile, t) {
    const psus = profile?.psu_learning;
    const estimate = profile?.dc_estimate;
    const rails = ["24", "48"].filter((rail) => psus?.[rail]);
    if (!rails.length && !estimate) return "";
    const quantity = (value, unit) =>
      esc(learningQuantity(this._hass, value, unit));
    const stale = (flag) =>
      flag === true ? ` (${esc(t("consumption_learning_stale"))})` : "";
    const psuRows = rails.map((rail) => {
      const entry = psus[rail];
      return `<tr><th scope="row">${esc(t(`consumption_psu${rail}`))}</th>
        <td>${quantity(entry.hours, "h")}</td>
        <td>${quantity(entry.on_hours, "h")}</td>
        <td>${quantity(entry.on_w, "W")}${stale(entry.stale)}</td>
        <td>${quantity(entry.ac_wh, "Wh")}</td></tr>`;
    });
    const lastUsable = Date.parse(estimate?.last_usable_at);
    const lastAt = Number.isFinite(lastUsable)
      ? dateTimeFormat(this._hass, {
          year: "numeric",
          month: "2-digit",
          day: "2-digit",
          hour: "2-digit",
          minute: "2-digit",
        }).format(lastUsable)
      : "—";
    return `
      <details class="supply-learning" data-view-key="consumption-supply-learning">
        <summary>${esc(t("consumption_supply_learning"))}</summary>
        ${
          rails.length
            ? `
          <table><caption>${esc(t("consumption_psu_learning"))}</caption>
            <thead><tr><th scope="col">${esc(t("consumption_psu_name"))}</th>
              <th scope="col">${esc(t("consumption_psu_valid_hours"))}</th>
              <th scope="col">${esc(t("consumption_psu_on_hours"))}</th>
              <th scope="col">${esc(t("consumption_psu_on_power"))}</th>
              <th scope="col">${esc(t("consumption_psu_energy"))}</th></tr></thead>
            <tbody>${psuRows.join("")}</tbody>
          </table>`
            : ""
        }
        ${
          estimate
            ? `
          <dl data-dc-estimate>
            <dt>${esc(t("consumption_dc_estimate_hours"))}</dt><dd>${quantity(estimate.hours, "h")}</dd>
            <dt>${esc(t("consumption_dc_estimate_last"))}</dt><dd>${esc(lastAt)}${stale(estimate.stale)}</dd>
            <dt>${esc(t("consumption_dc_estimate_mean"))}</dt><dd>${quantity(estimate.mean_w, "W")}</dd>
          </dl>`
            : ""
        }
      </details>`;
  }

  _renderLearning(profile, t) {
    if (
      !profile ||
      (!profile.samples &&
        !profile.coverage_detail &&
        !profile.measurement_freshness)
    )
      return "";
    const rows = [];
    for (const daytype of ["weekday", "weekend", "absence"]) {
      const minimum = profile.minimum_samples?.[daytype];
      for (let hour = 0; hour < 24; hour++) {
        const cells = ["ac", "dc"].map((path) => {
          const count = profile.samples?.[path]?.[daytype]?.[hour];
          const quality = profile.bin_quality?.[path]?.[daytype]?.[hour];
          const label = [
            "mature",
            "provisional",
            "retained",
            "fallback",
          ].includes(quality)
            ? ` · ${t(`profile_quality_${quality}`)}`
            : "";
          return (
            (count == null
              ? "—"
              : `${count}${minimum == null ? "" : ` / ${minimum}`}`) + label
          );
        });
        rows.push(
          `<tr><td>${esc(t(`profile_${daytype}`))}</td><td>${hour}:00</td><td>${esc(cells[0])}</td><td>${esc(cells[1])}</td></tr>`,
        );
      }
    }
    const exclusions = [];
    for (const [day, paths] of Object.entries(profile.excluded_hours || {})
      .sort()
      .reverse()) {
      for (const [path, hours] of Object.entries(paths)) {
        for (const [hour, reasons] of Object.entries(hours)) {
          exclusions.push(
            `<tr><td>${esc(day)} ${esc(hour)}:00</td><td>${esc(path.toUpperCase())}</td><td>${esc(reasons.map((reason) => t(`profile_reason_${reason}`)).join(", "))}</td></tr>`,
          );
        }
      }
    }
    return `${Object.entries(profile.measurement_freshness || {})
      .filter(
        ([, detail]) =>
          detail.configured && (detail.stale || detail.yesterday_empty),
      )
      .map(([path, detail]) => {
        const estimate = path === "dc" ? profile.dc_estimate : null;
        const estimateNote = estimate
          ? ` <span>${esc(t("consumption_dc_estimate_hours"))}: ${esc(learningQuantity(this._hass, estimate.hours, "h"))}${estimate.stale === true ? ` (${esc(t("consumption_learning_stale"))})` : ""}</span>`
          : "";
        return `<p role="status" data-learning-warning="${esc(path)}"><strong>${esc(path.toUpperCase())}: ${esc(t(detail.stale ? "profile_measurements_stale" : "profile_yesterday_empty"))}</strong>${estimateNote}</p>`;
      })
      .join("")}
      <details id="consumption-learning" data-view-key="consumption-learning"><summary>${esc(t("profile_details"))}</summary>
      <p>${esc(t("profile_samples_note"))}</p>
      ${Object.entries(profile.measurement_freshness || {})
        .filter(([, detail]) => detail.configured)
        .map(([path, detail]) => {
          const at = Date.parse(detail.last_usable_at);
          const last = Number.isFinite(at)
            ? dateTimeFormat(this._hass, {
                year: "numeric",
                month: "2-digit",
                day: "2-digit",
                hour: "2-digit",
                minute: "2-digit",
              }).format(at)
            : "—";
          const hours = (value) =>
            typeof value === "number" && Number.isFinite(value)
              ? learningQuantity(this._hass, value, "", 1, true)
              : "—";
          return `<p data-learning-freshness="${esc(path)}">${esc(path.toUpperCase())} · ${esc(t("profile_last_measurement"))}: ${esc(last)} · ${esc(t("profile_recent_hours"))}: ${hours(detail.recent_valid_hours)} / ${hours(detail.recent_window_hours)} h${Number.isFinite(detail.age_hours) ? ` · ${esc(t("profile_age_hours"))} ${hours(detail.age_hours)} h` : ""}</p>`;
        })
        .join("")}
      ${Object.entries(profile.coverage_detail || {})
        .map(([path, detail]) => {
          const percentage = (value) =>
            typeof value === "number" && Number.isFinite(value)
              ? `${Math.round(value * 100)} %`
              : "—";
          const hours = (value) =>
            typeof value === "number" && Number.isFinite(value)
              ? `${learningQuantity(this._hass, value, "", 1, true)} h`
              : "—";
          return `<p data-coverage-path="${esc(path)}">${esc(path.toUpperCase())} · ${esc(t("profile_window_occupancy"))}: ${percentage(detail.window_occupancy)} · ${esc(t("profile_measurement_coverage"))}: ${percentage(detail.measurement_coverage)} · ${esc(t("profile_eligible_hours"))}: ${hours(detail.valid_hours)} / ${hours(detail.eligible_hours)} · ${esc(t("profile_mature_bins"))}: ${esc(detail.mature_bins ?? "—")} / ${esc(detail.total_bins ?? "—")}${Number.isFinite(detail.uncertainty_unknown_hours) ? ` · ${esc(t("profile_without_band"))} ${hours(detail.uncertainty_unknown_hours)}` : ""}</p>`;
        })
        .join("")}
      ${typeof profile.learned_duration_fraction === "number" && Number.isFinite(profile.learned_duration_fraction) ? `<p>${esc(t("profile_learned_duration"))}: ${Math.round(profile.learned_duration_fraction * 100)} %</p>` : ""}
      ${profile.ac_valid_since ? `<p>${esc(t("profile_valid_since"))}: ${esc(dateTimeFormat(this._hass, { year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date(profile.ac_valid_since)))}</p>` : ""}
      <table><thead><tr><th>${esc(t("profile_daytype"))}</th><th>${esc(t("profile_hour"))}</th><th>AC</th><th>DC</th></tr></thead><tbody>${rows.join("")}</tbody></table>
      <p>${esc(t("profile_exclusions_note"))}</p>
      ${exclusions.length ? `<table><tbody>${exclusions.join("")}</tbody></table>` : `<p>${esc(t("profile_no_exclusions"))}</p>`}
      </details>`;
  }

  // ------------------------------------------------------------------
  // Hover crosshair + keyboard exploration (same pattern as the SOC chart)
  // ------------------------------------------------------------------

  _attachChartHandlers() {
    const target = this.shadowRoot.getElementById("hover-target");
    if (target === this._boundTarget) return;
    this._boundTarget = target;
    if (!target || !this._chartMeta) {
      return;
    }
    target.addEventListener("pointermove", (ev) => this._onPointerMove(ev));
    target.addEventListener("pointerdown", (ev) => {
      this._touchSelected = ev.pointerType === "touch";
      this._cancelPendingFrame();
      this._onHover(ev);
    });
    target.addEventListener("pointerleave", () => {
      this._cancelPendingFrame();
      if (!this._touchSelected) this._clearSlot();
    });
    target.addEventListener("pointercancel", () => {
      this._touchSelected = false;
      this._clearSlot();
    });
    const svg = this.shadowRoot.getElementById("chart");
    if (svg) {
      svg.addEventListener("keydown", (ev) => this._onKeyDown(ev));
    }
  }

  _onPointerMove(ev) {
    this._pointerEv = ev;
    if (this._rafId == null) {
      this._rafId = requestAnimationFrame(() => {
        this._rafId = null;
        const pending = this._pointerEv;
        this._pointerEv = null;
        this._onHover(pending);
      });
    }
  }

  _cancelPendingFrame() {
    if (this._rafId != null) {
      cancelAnimationFrame(this._rafId);
      this._rafId = null;
    }
    this._pointerEv = null;
  }

  _onKeyDown(ev) {
    const meta = this._chartMeta;
    if (!meta) {
      return;
    }
    const last = meta.points.length - 1;
    let index = this._kbIndex;
    switch (ev.key) {
      case "ArrowLeft":
        index = index == null ? 0 : Math.max(0, index - 1);
        break;
      case "ArrowRight":
        index = index == null ? 0 : Math.min(last, index + 1);
        break;
      case "Home":
        index = 0;
        break;
      case "End":
        index = last;
        break;
      case "Escape":
        this._clearSlot();
        return;
      default:
        return;
    }
    ev.preventDefault();
    this._showSlot(index);
  }

  _onHover(ev) {
    const meta = this._chartMeta;
    const marker = this.shadowRoot.getElementById("hover-marker");
    if (!meta || !marker) {
      return;
    }
    const svg = marker.ownerSVGElement;
    const rect = svg.getBoundingClientRect();
    if (!(rect.width > 0)) {
      return;
    }
    const px =
      ((ev.clientX - rect.left) / rect.width) * svg.viewBox.baseVal.width;
    const time =
      meta.t0 +
      ((px - meta.margin.left) /
        (svg.viewBox.baseVal.width - meta.margin.left - meta.margin.right)) *
        (meta.t1 - meta.t0);
    // Bars represent intervals, not samples nearest to their start boundary.
    const index = meta.points.findIndex((p) => p.time <= time && time < p.end);
    if (index >= 0) this._showSlot(index);
    else {
      this._clearSlot();
      this.shadowRoot.getElementById("readout").textContent = localize(
        this._hass,
        "card_no_forecast_value_at_this_time",
      );
    }
  }

  _showSlot(index) {
    const meta = this._chartMeta;
    const marker = this.shadowRoot.getElementById("hover-marker");
    const readout = this.shadowRoot.getElementById("readout");
    if (!meta || !marker || !readout) {
      return;
    }
    if (index === this._shownSlot) {
      return;
    }
    this._shownSlot = index;
    this._kbIndex = index;
    const p = meta.points[index];
    if (!p) {
      return;
    }
    this._selectedTime = p.time;
    const cx = meta.barMeta[index].cx;
    marker.innerHTML = `
      <line x1="${cx}" y1="${meta.margin.top}" x2="${cx}"
        y2="${meta.margin.top + meta.plotH}"
        stroke="var(--secondary-text-color)" stroke-width="1"
        stroke-dasharray="3 3"/>`;
    const t = (key) => localize(this._hass, key);
    const chips = [
      ...meta.layers.map(({ key, name, color }) => [name, color, p[key]]),
      [t("total"), TOTAL_COLOR, meta.totals[index]],
    ]
      .filter(([, , v]) => v > 0.05)
      .map(
        ([name, color, v]) =>
          `<span class="chip"><span class="dot" style="background:${color}"></span>${esc(
            name,
          )} ${Math.round(v)} W</span>`,
      )
      .join("");
    const when = esc(
      selectionTime(
        this._hass,
        p.time,
        meta.points.map((point) => point.time),
      ),
    );
    if (this._quality.invalid) {
      readout.innerHTML = [esc(t("forecast_retained_chart")), when, chips]
        .filter(Boolean)
        .join(" · ");
      return;
    }
    const details = [
      `AC: ${t(p.acLearned ? "profile_learned" : "profile_static")}`,
    ];
    if (meta.acView) {
      details.push(
        `${t("consumption_grid_import")}: ${p.grid == null ? "—" : `${Math.round(p.grid)} W`}`,
      );
      if (["profile", "model", "mixed"].includes(p.psuSource)) {
        details.push(
          `${t("consumption_psu_source")}: ${t(`consumption_psu_${p.psuSource}`)}`,
        );
      }
      if (p.acTotal == null) details.push(`${t("consumption_view_ac")}: —`);
    } else {
      details.push(
        `DC: ${t(p.dcLearned ? "profile_learned" : "profile_static")}`,
      );
      if (p.dcEstimate != null)
        details.push(
          `${t("consumption_dc_estimate")}: ${Math.round(p.dcEstimate)} W`,
        );
    }
    readout.innerHTML = [when, chips, ...details.map(esc)]
      .filter(Boolean)
      .join(" · ");
  }

  _clearSlot() {
    this._selectedTime = null;
    this._kbIndex = null;
    this._shownSlot = null;
    const marker = this.shadowRoot?.getElementById("hover-marker");
    const readout = this.shadowRoot?.getElementById("readout");
    if (marker) {
      marker.innerHTML = "";
    }
    if (readout) {
      readout.innerHTML = "&nbsp;";
    }
  }
}

if (!customElements.get(CONSUMPTION_CARD_TYPE)) {
  customElements.define(CONSUMPTION_CARD_TYPE, BatteryManagerConsumptionCard);

  window.customCards = window.customCards || [];
  window.customCards.push({
    type: CONSUMPTION_CARD_TYPE,
    get name() {
      return localize(null, "card_consumption");
    },
    get description() {
      return localize(null, "desc_consumption");
    },
    preview: true,
    documentationURL: DOCS_URL,
    getEntitySuggestion: (hass, entityId) => {
      if (
        entityId.startsWith("sensor.") &&
        isConsumptionEntity(hass.states[entityId])
      ) {
        return {
          config: { type: `custom:${CONSUMPTION_CARD_TYPE}`, entity: entityId },
        };
      }
      return null;
    },
  });
}
