import { loadUnavailable, powerIssue } from "./device-status.js";
import { withCardView } from "./compact.js";
import { collection } from "./collection.js";
import { timeRange, quantity } from "./presentation.js";
import { BatteryManagerCascadeCard } from "./cascade-card.js";
import {
  num,
  esc,
  CASCADE_ROOT_COLOR,
  LOADS_CARD_TYPE,
  DOCS_URL,
  isForecastEntity,
} from "./shared.js";
import { localize } from "./translations.js";
import { inputControlReport, storageReport } from "./reports.js";

export class BatteryManagerLoadsCard extends BatteryManagerCascadeCard {
  constructor() {
    super("load");
  }

  _cardTitle() {
    return localize(this._hass, "card_battery_manager_loads");
  }
  _emptyText() {
    return localize(this._hass, "card_no_loads_outside_cascades_configured");
  }
  getCardSize() {
    return Math.max(3, this._cascades().length * 8);
  }

  _page() {
    return collection(this, "loads", this._allCascades(), 50);
  }

  _allCascades() {
    const attrs = this._displayState()?.attributes || {};
    const managed = new Set(
      (Array.isArray(attrs.cascades) ? attrs.cascades : []).flatMap((c) =>
        c
          ? [
              ...(Array.isArray(c.members) ? c.members : []),
              ...(Array.isArray(c.member_details)
                ? c.member_details.map((m) => m?.load_id)
                : []),
              c.terminal_load_id,
            ]
          : [],
      ),
    );
    return (Array.isArray(attrs.loads) ? attrs.loads : [])
      .filter(
        (load) =>
          load &&
          typeof load === "object" &&
          (!this._config?.panel_device_id ||
            load.load_id === this._config.panel_device_id) &&
          !load.managed_by_cascade &&
          (!load.load_id || !managed.has(load.load_id)),
      )
      .map((load, index) => ({
        ...load,
        cascade_id: load.load_id || `legacy-load-${index}`,
        terminal_load_id: load.load_id,
        member_details: [],
        members: [],
        schedule: (Array.isArray(load.schedule) ? load.schedule : [])
          .filter((b) => b && typeof b === "object")
          .map((b) => ({ ...b, root_input_wh: num(b.wh), activities: [] })),
      }));
  }

  _comparisonControls() {
    const loads = this._allCascades();
    if (loads.length < 2) return "";
    const periods = new Set(
      loads.map((load, index) => this._ui(load, index).period),
    );
    const t = (key) => localize(this._hass, key);
    const options = [
      ["today", "card_today_from_now"],
      ["tomorrow", "card_tomorrow"],
      ["all", "card_full_plan"],
    ]
      .map(
        ([value, label]) =>
          `<option value="${value}" ${periods.size === 1 && periods.has(value) ? "selected" : ""}>${esc(t(label))}</option>`,
      )
      .join("");
    return `<label class="compare">${esc(t("common_period"))}<select data-focus-key="compare-period" id="compare-period">${periods.size > 1 ? `<option selected disabled>${esc(t("period_mixed"))}</option>` : ""}${options}</select></label>`;
  }

  _bindCharts() {
    super._bindCharts();
    this.shadowRoot
      .getElementById("compare-period")
      ?.addEventListener("change", (event) => {
        const period = event.target.value;
        // Apply even to loads currently filtered out. A later per-device choice
        // remains local and changes the common selector to "Individual periods".
        this._allCascades().forEach((load, index) => {
          this._ui(load, index).period = period;
        });
        this._cursorTime = null;
        this._render();
      });
  }

  _socObservation(load) {
    const observation = load.soc_observation;
    const source =
      observation?.source === "live-source"
        ? "card_soc_entity_reported"
        : observation?.source === "cached"
          ? "card_soc_cached"
          : null;
    const age = observation?.age_seconds;
    const knownAge =
      source &&
      typeof observation?.observed_at === "string" &&
      Number.isFinite(Date.parse(observation.observed_at)) &&
      typeof age === "number" &&
      Number.isFinite(age) &&
      age >= 0 &&
      age <= 7 * 24 * 3600;
    const ageText = knownAge
      ? `${this._number(age / 3600, 1)} h`
      : localize(this._hass, "card_soc_age_unknown");
    const label = localize(this._hass, "card_soc_read_for_plan");
    const value = source ? num(observation?.soc_percent) : undefined;
    return `<p class="muted" data-soc-observation aria-label="${esc(label)}">${esc(label)}: ${esc(this._number(value, 1))} % · ${esc(localize(this._hass, source || "card_soc_source_unknown"))} · ${esc(localize(this._hass, "card_soc_publication_age"))}: ${esc(ageText)}</p>`;
  }

  _renderCascade(load, index) {
    if (load.device_disabled) {
      return `<section class="cascade"><header class="section-heading"><h2>${esc(load.name || load.load_id || "?")}</h2><span class="badge">${esc(localize(this._hass, "card_device_disabled"))}</span></header></section>`;
    }
    const view = this._ui(load, index),
      blocks = this._blocks(load, view.period);
    const source =
      {
        configured: localize(this._hass, "card_configured"),
        learned: localize(this._hass, "card_learned"),
        live: localize(this._hass, "card_from_measurements"),
        saturated: localize(this._hass, "card_power_draw_saturated"),
        sensor_absence: localize(this._hass, "card_power_reporting_gap"),
      }[load.planning_power_source] || "—";
    const metrics = [
      [
        localize(this._hass, "card_today_from_plan_start"),
        `${this._number(num(load.today_kwh))} kWh`,
      ],
      [
        localize(this._hass, "card_tomorrow"),
        `${this._number(num(load.tomorrow_kwh))} kWh`,
      ],
      [
        localize(this._hass, "card_full_plan"),
        `${this._number(num(load.planned_energy_kwh))} kWh`,
      ],
      [
        localize(this._hass, "card_planning_power"),
        `${load.planning_power_source === "sensor_absence" ? "≈ " : ""}${this._number(num(load.planning_power_w), 0)} W · ${source}`,
      ],
    ];
    const state =
      load.active === true
        ? localize(this._hass, "card_recommendation_on")
        : load.active === false
          ? localize(this._hass, "card_recommendation_off")
          : localize(this._hass, "card_recommendation_unknown");
    const next = this._blocks(load, "all").find(
      (block) => block.end > Date.now(),
    );
    const t = (key) => localize(this._hass, key);
    const decision =
      this._displayState()?.attributes?.load_decisions?.[load.load_id];
    const reason =
      next?.why ||
      decision?.rejected_candidates?.[0]?.reason ||
      load.rejected_candidates?.[0]?.reason;
    const at = Date.now();
    const action = next
      ? next.start <= at
        ? `${t("plan_active")} ${this._time(next.end, true)} · ${quantity(this._hass, (next.end - at) / 60000, "min")} ${t("presence_remaining")}`
        : `${t("next_run")} · ${timeRange(this._hass, next.start, next.end)} · ${quantity(this._hass, (next.end - next.start) / 60000, "min")}`
      : t("plan_unassigned");
    return `<section class="cascade"><header class="section-heading"><h2>${esc(load.name || load.load_id || "?")}</h2>${this._quality.invalid ? "" : `<span class="badge">${esc(state)}</span>`}</header>
      ${loadUnavailable(load) ? `<p class="fault">${esc(localize(this._hass, "card_unavailable"))}</p>` : ""}
      ${powerIssue(load) === "offline" ? `<p class="muted">${esc(localize(this._hass, "card_power_missing"))}</p>` : load.power_warning ? `<p class="fault">${esc(localize(this._hass, powerIssue(load)))}</p>` : ""}
      ${load.soc_stale ? `<p class="fault">${esc(localize(this._hass, "card_stale_telemetry_blocks_execution"))}</p>` : ""}
      ${load.target_soc_percent != null && num(load.soc_percent) === undefined ? `<p class="muted" data-tentative-plan>${esc(localize(this._hass, "card_tentative_wake"))}</p>` : ""}
      ${this._quality.invalid ? "" : `<p class="next-action">${esc(action)}</p>`}
      <p class="comparison-energy">${esc(t("period_energy"))} · ${esc(t(view.period === "all" ? "card_full_plan" : view.period === "tomorrow" ? "card_tomorrow" : "card_today_from_now"))} · ${this._energyText(this._total(blocks, "root"))}</p>
      ${reason ? `<p>${esc(t("plan_reason"))} · ${esc(t(reason))}</p>` : ""}
      ${!this._quality.invalid && load.target_soc_percent != null ? this._socObservation(load) : ""}
      ${this._decisions(load)}
      ${inputControlReport(this._hass, load.input_control)}
      ${storageReport(this._hass, load.storage)}
      <details class="measurements" data-view-key="load-measure-${esc(load.cascade_id)}"><summary>${esc(t("measurements"))}</summary>
      <div class="metrics">${metrics.map(([label, value]) => `<div class="metric"><span>${esc(label)}</span><strong>${esc(value)}</strong></div>`).join("")}</div>
      ${load.target_soc_percent != null ? `<p class="muted">${esc(localize(this._hass, "card_state_of_charge_at_plan_start_charge_target"))}: ${this._number(num(load.soc_percent), 1)} % / ${this._number(num(load.target_soc_percent), 1)} %</p>` : ""}
      <p class="muted">${esc(localize(this._hass, "card_robust_power_estimate_while_running"))}: ${this._number(num(load.observed_power_w), 0)} W · ${esc(localize(this._hass, "card_last_learned_power"))}: ${this._number(num(load.learned_power_w), 0)} W</p>
      <div class="period">${[
        ["today", localize(this._hass, "card_today_from_now")],
        ["tomorrow", localize(this._hass, "card_tomorrow")],
        ["all", localize(this._hass, "card_full_plan")],
      ]
        .map(([key, label]) =>
          this._button(
            label,
            index,
            "period",
            `data-period="${key}"`,
            view.period === key,
          ),
        )
        .join("")}</div>
      <p class="muted">${esc(localize(this._hass, "card_forecast_planned_power_and_cumulative_energy_in_the_selected_period_the_recommendation_is_not_a_measured_switch_state_missing_values"))}</p>
      <div class="chart-grid">${[
        ["power", localize(this._hass, "card_power")],
        ["energy", localize(this._hass, "card_energy")],
      ]
        .map(
          ([mode, label]) =>
            `<article class="terminal"><h3>${esc(label)}</h3>${this._plot(this._series(load, "root", null, view.period, mode), label, CASCADE_ROOT_COLOR, true)}</article>`,
        )
        .join("")}</div>
      <details data-view-key="load-schedule-${esc(load.cascade_id)}"><summary>${esc(localize(this._hass, "card_planned_running_times"))}</summary>
      ${blocks.length ? `<ol class="agenda">${blocks.map((b) => `<li class="event"><time>${esc(this._time(b.start, true))} – ${esc(this._time(b.end, true))}</time><span>${this._energyText(this._energy(b, "root"))}${b.why ? ` · ${esc(localize(this._hass, b.why))}` : ""}</span></li>`).join("")}</ol>` : `<p class="muted">${esc(localize(this._hass, "card_no_running_time_planned_in_the_selected_period"))}</p>`}</details>
    </details></section>`;
  }
}

if (!customElements.get(LOADS_CARD_TYPE)) {
  customElements.define(
    LOADS_CARD_TYPE,
    withCardView(BatteryManagerLoadsCard, "loads"),
  );
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: LOADS_CARD_TYPE,
    get name() {
      return localize(null, "loads_picker_name");
    },
    get description() {
      return localize(null, "loads_picker_description");
    },
    preview: true,
    documentationURL: DOCS_URL,
    getEntitySuggestion: (hass, entityId) =>
      entityId.startsWith("sensor.") && isForecastEntity(hass.states[entityId])
        ? { config: { type: `custom:${LOADS_CARD_TYPE}`, entity: entityId } }
        : null,
  });
}
