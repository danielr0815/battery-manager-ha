import {
  bindCollections,
  collection,
  protectionNotices,
} from "./collection.js";
import { updateDisclosure } from "./dom.js";
import { quantity } from "./presentation.js";
import {
  feedinDecisions,
  loadGridGuardReport,
  outlookExplanation,
  socExpectationExplanation,
} from "./reports.js";
import { esc } from "./shared.js";
import { switchingLanes } from "./switching.js";
import { dateTimeFormat, instantMs, rangeTime, selectionTime } from "./time.js";
import { localize } from "./translations.js";
import { planCharts } from "./panel-plan-charts.js";
import { PlanHistory, recordedAt, todayWindow } from "./plan-history.js";
import { dayBalance } from "./day-balance.js";
import { chargePath, devicePath } from "./panel-model.js";
import {
  BALANCE_FLOWS,
  balanceTotals,
  chargingPlans,
  forecastAt,
  forecastCurve,
  inSlot,
  intervals,
  planQuery,
  planSeries,
  planWindows,
  rows,
  selectionStops,
} from "./panel-plan-model.js";
import css from "./styles/panel-plan.css";

const words = {
  overview: ["SoC-Prognose", "SOC forecast"],
  soc: ["Ladezustand", "State of charge"],
  consumption: ["Verbrauch & Solar", "Consumption & solar"],
  prices: ["Preise", "Prices"],
  balance: ["Bilanz", "Balance"],
  plan: ["Planung", "Planning"],
  open: ["Planung öffnen", "Open plan"],
  "today-full": ["Heute", "Today"],
  today: ["Rest heute", "Rest of today"],
  tomorrow: ["Morgen", "Tomorrow"],
  24: ["24 h", "24 h"],
  48: ["48 h", "48 h"],
  168: ["7 Tage", "7 days"],
  entire: ["Gesamter Plan", "Entire plan"],
  range: ["Zeitraum", "Time range"],
  time: ["Zeitpunkt", "Selected time"],
  previous: ["Vorheriger Zeitpunkt", "Previous time"],
  next: ["Nächster Zeitpunkt", "Next time"],
  minimum: ["Minimum", "Minimum"],
  floor: ["Untergrenze", "Lower limit"],
  threshold: ["Schaltschwelle", "Switching threshold"],
  pv: ["Solarerzeugung", "Solar generation"],
  demand: ["Endverbrauch", "End use"],
  price: ["Börsenpreis", "Spot price"],
  priceHint: [
    "Börsenpreise enthalten keine individuellen Tarifbestandteile. Lücken zeigen Zeiträume ohne Preisangabe.",
    "Spot prices exclude your individual tariff charges. Gaps indicate missing prices.",
  ],
  noPrices: [
    "Für diesen Zeitraum liegen keine Börsenpreise vor.",
    "No spot prices are available for this period.",
  ],
  band: ["PV-Band P10 bis P90", "PV range P10 to P90"],
  imported: ["Netzbezug", "Grid import"],
  exported: ["Netzeinspeisung", "Grid export"],
  batteryCharge: ["Hauptspeicher lädt", "Main battery charging"],
  batteryDischarge: ["Hauptspeicher entlädt", "Main battery discharging"],
  storageBasis: [
    "Die Lade- und Entladeleistung zeigt, wie sich die gespeicherte Energie im Plan ändert. Umwandlungsverluste sind berücksichtigt.",
    "Charging and discharging show how stored energy changes in the forecast, including conversion losses.",
  ],
  gridCharge: ["Netzladeauftrag", "Grid charging order"],
  measured: ["Rückmeldung jetzt", "Reported now"],
  switching: ["Schaltplan", "Switching schedule"],
  auxiliary: ["Endlast aus Speicher", "Load supplied by storage"],
  transition: ["Umschaltung", "Switching"],
  switchHint: [
    "Die Balken zeigen geplante Betriebszeiten. Eine Rückmeldung bezieht sich auf den aktuellen Gerätezustand.",
    "Bars show planned operation. A device report refers to its current state.",
  ],
  planOnly: [
    "Prognose für den verbleibenden Tag und die Folgetage",
    "Forecast for the rest of the day and subsequent days",
  ],
  daily: ["Tagesbilanz", "Daily balance"],
  loads: ["Überschusslasten", "Surplus loads"],
  prevented: ["Vermiedene Einspeisung", "Avoided export"],
  selectedEnergy: [
    "Geplante Leistung und Energie im Zeitabschnitt",
    "Planned power and energy for the interval",
  ],
  balanceRange: [
    "Geplante Energie im Zeitraum",
    "Planned energy for the period",
  ],
  gridBaseline: ["Netz-Grundsollwert", "Grid control baseline"],
  gridBaselineHint: [
    "Die Regelung berücksichtigt diese Vorgabe. Der geplante Netzbezug kann darunter liegen.",
    "Control uses this target. Planned grid import may be lower.",
  ],
  batteryBalanceHint: [
    "Ladung gibt die gespeicherte Energie an, Entladung die dem Speicher entnommene Energie.",
    "Charging shows the energy stored. Discharging shows the energy drawn from the battery.",
  ],
  exportAdjustment: [
    "Höherer Netzteilverbrauch senkt die prognostizierte Netzeinspeisung um",
    "Higher power supply consumption reduces forecast grid export by",
  ],
  noExportOrder: [
    "Aus dieser Korrektur folgt kein Einspeiseauftrag.",
    "This adjustment does not schedule grid export.",
  ],
  advancedExport: [
    "Geplante vorgezogene Einspeisung",
    "Planned advance export",
  ],
  power: ["Mittlere Leistung", "Average power"],
  baseline: ["AC inkl. Haushaltsgeräte", "AC including appliances"],
  estimate: ["DC-Verteilung geschätzt", "Estimated DC split"],
  acTotal: [
    "AC inkl. Netzteile und Lasten",
    "AC including power supplies and loads",
  ],
  nextDay: [
    "Außerhalb des aktuellen Plans. Der erste verfügbare Zeitpunkt ist ausgewählt.",
    "Outside the current plan. The first available time is selected.",
  ],
  accepted: ["Direkter PV-Überschuss", "Direct PV surplus"],
  preemptive: ["Zielbasierte Zuteilung", "Target-based allocation"],
  limited: [
    "Die Liste zeigt die ersten 512 Zeitfenster.",
    "The list shows the first 512 intervals.",
  ],
  noSlot: [
    "Für diesen Zeitpunkt fehlt ein Verbrauchsintervall.",
    "There is no consumption interval at this time.",
  ],
  schedule: ["Zeitfenster", "Time windows"],
  noPlan: [
    "Derzeit liegt kein gültiger Plan vor.",
    "No valid plan is available.",
  ],
  actual: ["Ist (HA-Verlauf)", "Actual (HA history)"],
  expectation: ["Prognose", "Forecast"],
  transitionTime: ["Verlauf abgefragt bis", "History queried until"],
  forecastFrom: ["Prognose ab", "Forecast from"],
  historyLoading: ["Tagesverlauf wird geladen …", "Loading today’s history…"],
  historyMissing: [
    "Für den bisherigen Tag liegt kein lesbarer HA-Verlauf vor.",
    "No readable HA history is available for the elapsed part of today.",
  ],
  historyGap: [
    "Lücken zeigen fehlende Messwerte. Die Ist-Linie ist leicht geglättet, die Auswahl zeigt den gespeicherten Wert.",
    "Gaps indicate missing readings. The actual line is lightly smoothed and the cursor shows the recorded value.",
  ],
  actualBattery: [
    "Ist: Leistung am Batterieanschluss. Prognose: Änderung der gespeicherten Energie.",
    "Actual: power at the battery terminals. Forecast: change in stored energy.",
  ],
  measuredSlot: [
    "Gemessene Werte am gewählten Zeitpunkt",
    "Recorded values at the selected time",
  ],
};
const route = (section) =>
  "/battery-manager/plan" + (section === "soc" ? "" : "/" + section);
const pageLink = (path, text, active = false, query = "") =>
  `<a href="${esc(path + query)}" data-plan-path="${esc(path)}" data-focus-key="${esc(path)}" ${active ? 'aria-current="page"' : ""}>${esc(text)}</a>`;
const facts = (values) =>
  `<dl>${values.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>`;
const visibleIn = (range) => (s) => s.start < range.end && s.end > range.start;
const tone = "var(--bp-green)";

export class PanelPlan {
  constructor(hostElement, navigate) {
    this.host = hostElement;
    this.navigate = navigate;
    this.history = new PlanHistory();
    this.filters = new Map();
    this.onClick = (event) => {
      const a = event.target.closest("a[data-plan-path]");
      if (
        a &&
        !event.defaultPrevented &&
        !event.ctrlKey &&
        !event.metaKey &&
        !event.shiftKey &&
        !event.altKey &&
        event.button === 0
      ) {
        event.preventDefault();
        event.stopPropagation();
        this.navigate(a.getAttribute("href"));
      }
    };
    this.host.addEventListener("click", this.onClick);
  }

  destroy() {
    this.history.stop();
    this.host.removeEventListener("click", this.onClick);
    this.host.replaceChildren();
  }

  invalidateHistory() {
    this.history.stop();
    this.historyInvalidated = true;
    if (this.range?.id === "today-full") this.render();
  }

  update(
    hass,
    inventory,
    section,
    at,
    plan,
    interval = null,
    historyInvalidated = false,
  ) {
    const overview = section === "overview";
    const now = Date.now();
    const zone = hass.config?.time_zone;
    if (
      !overview &&
      (!(now >= this.day?.start && now < this.day?.end) || zone !== this.zone)
    ) {
      this.day = todayWindow(hass, now);
      this.tomorrow = todayWindow(hass, this.day.end);
      this.zone = zone;
    }
    const main = inventory.devices.find((d) => d.kind === "main");
    const support = ["support24", "support48"].map(
      (key) => hass.states?.[main?.entities?.[key]]?.state,
    );
    const charges = overview ? [] : chargingPlans(hass, inventory);
    const context = JSON.stringify([
      hass.language,
      hass.config?.time_zone,
      overview ? null : this.day.start,
      section,
      at,
      interval,
      historyInvalidated,
      support,
      charges,
    ]);
    if (
      this.plan === plan &&
      this.inventory === inventory &&
      this.context === context
    )
      return;
    if (inventory.entry_id !== this.inventory?.entry_id) {
      this.filters.clear();
      this.at = null;
      this.interval = null;
      this.followStart = true;
    }
    const routeChanged = at !== this.routeAt || this.section !== section;
    const intervalChanged = interval !== this.routeInterval;
    this.context = context;
    this.routeAt = at;
    this.routeInterval = interval;
    this.section = section;
    this.plan = plan;
    this.inventory = inventory;
    this.historyInvalidated = historyInvalidated;
    this.hass = hass;
    this.overview = overview;
    this.charges = charges;
    this.support = support;
    this.t = (key) =>
      words[key]?.[hass.language?.startsWith("de") ? 0 : 1] ??
      localize(hass, key);
    if ((routeChanged || intervalChanged) && Number.isFinite(at)) {
      this.at = at;
      this.followStart = false;
    } else if (at == null && (intervalChanged || routeChanged)) {
      this.followStart = true;
    }
    if (intervalChanged) this.interval = interval;
    const forecast = planSeries(plan);
    this.hasPlan = Boolean(forecast);
    if (!forecast && (overview || interval !== "today-full")) {
      this.range = undefined;
      this.history.stop();
      updateDisclosure(
        this.host,
        `<style>${css}</style><section class="bm-plan">${this.navigation()}<p role="status">${this.t("noPlan")}</p>${overview ? "" : pageLink(route(section), this.t("today-full"), false, planQuery(null, "today-full"))}</section>`,
      );
      return;
    }
    this.model = forecast ?? {
      start: this.day.start,
      end: this.day.end,
      curve: [],
      slots: [],
      prices: [],
      feedin: [],
      batteryPower: [],
    };
    const a = plan?.attributes ?? {};
    this.model.floor = a.battery_min_soc_percent;
    if (a.reserve?.mode !== "active")
      this.model.threshold = a.soc_threshold_percent;
    this.windows = forecast
      ? planWindows(hass, this.model, overview, interval)
      : [];
    if (!overview) {
      const local = [this.day];
      if (forecast) {
        for (const [id, day] of [
          ["today", this.day],
          ["tomorrow", this.tomorrow],
        ]) {
          const start = Math.max(day.start, forecast.start, now);
          const end = Math.min(day.end, forecast.end);
          if (start < end) local.push({ id, start, end });
        }
      }
      this.windows = local.concat(
        this.windows.filter(({ id }) => id !== "today" && id !== "tomorrow"),
      );
    }
    // Let an untouched view follow the rolling horizon. Only an explicit
    // selection should warn when its absolute instant expires.
    const covers = (r) =>
      this.followStart || (this.at >= r.start && this.at <= r.end);
    this.range =
      this.windows.find(
        (r) => r.id === this.interval && (interval != null || covers(r)),
      ) ??
      this.windows.find(
        (r) => ["24", "48", "168", "entire"].includes(r.id) && covers(r),
      ) ??
      this.windows.find((r) => r.id === "24");
    this.removed = this.at != null && !covers(this.range);
    if (this.removed) this.followStart = true;
    if (this.followStart) this.at = this.range.start;
    this.interval = this.range.id;
    this.render();
  }

  navigation() {
    const pages = [
      "soc",
      "consumption",
      ...(this.inventory.features.market ? ["prices"] : []),
      "balance",
    ];
    return this.overview
      ? ""
      : `<nav aria-label="${this.t("plan")}">${pages.map((id) => pageLink(route(id), this.t(id), this.section === id, planQuery(this.routeAt, this.routeInterval))).join("")}</nav>`;
  }

  tracks(range) {
    const { hass, inventory, t, model } = this;
    const a = this.plan.attributes;
    const pinned = switchingLanes(a, range.start, range.end, true, t, instantMs)
      .filter(
        (lane, i) =>
          !i || inventory.features[i === 1 ? "support24" : "support48"],
      )
      .map((lane) => ({
        ...lane,
        report:
          lane.key === "inverter_on"
            ? undefined
            : this.support[lane.key === "dc24_on" ? 0 : 1],
      }));
    if (model.feedin.some(visibleIn(range)))
      pinned.push({
        name: t("feedin_lane"),
        color: "var(--bp-gold)",
        schedule: model.feedin,
      });
    for (const charge of this.charges) {
      if (charge.schedule.some(visibleIn(range)))
        pinned.push({
          ...charge,
          path: chargePath(charge.id),
          name: `${t("gridCharge")} · ${charge.name}`,
          color: tone,
        });
    }
    const devices = new Map(inventory.devices.map((d) => [d.id, d]));
    const all = ["loads", "cascades", "appliances"].flatMap((key) =>
      rows(a[key]).map((item) => {
        const id = item.load_id ?? item.cascade_id ?? item.appliance_id;
        const schedule = intervals(item.chart_schedule ?? item.schedule).filter(
          (s) =>
            key !== "cascades" ||
            s.root_input_wh > 0 ||
            s.terminal_energy_wh > 0 ||
            s.activities?.length,
        );
        return {
          ...item,
          id,
          schedule,
          load_id: id,
          name: devices.get(id)?.name ?? item.name ?? "—",
          path: devices.has(id) ? devicePath(id) : undefined,
          color: "var(--bp-blue)",
        };
      }),
    );
    const candidates = all.filter((item) =>
      item.schedule.some(visibleIn(range)),
    );
    const duplicates = new Set();
    const seen = new Set();
    for (const item of candidates) {
      if (seen.has(item.name)) duplicates.add(item.name);
      seen.add(item.name);
    }
    for (const item of candidates) {
      if (duplicates.has(item.name) && item.id) item.name += " · " + item.id;
    }
    const adapter = {
      shadowRoot: this.host,
      _hass: hass,
      _filters: this.filters,
      _render: () => this.render(),
    };
    const { shown, controls } = collection(
      adapter,
      "plan-devices",
      candidates,
      6,
      pinned.length,
    );
    return {
      pinned,
      shown,
      controls,
      adapter,
      notices:
        protectionNotices(hass, all, a.load_decisions) +
        loadGridGuardReport(hass, this.plan),
    };
  }

  render() {
    const { hass, t, model, range, overview, section } = this;
    const fullDay = range.id === "today-full";
    const history = this.history.watch(
      hass,
      this.inventory,
      fullDay && !this.historyInvalidated ? range : null,
      () => this.render(),
    );
    this.observed = fullDay
      ? (history ?? { until: Math.min(Date.now(), range.end), series: {} })
      : null;
    if (fullDay && this.followStart) this.at = this.observed.until;
    const series = this.observed?.series;
    const hasHistory = Object.values(series ?? {}).some((s) => s.length);
    const a = this.plan?.attributes ?? {};
    const baseline = a.grid_baseline_w;
    const nav = this.navigation();
    const filters = this.windows
      .map(
        ({ id }) =>
          `<button type="button" data-window="${id}" data-focus-key="win-${id}" aria-pressed="${range.id === id}">${Number.isFinite(Number(id)) && !Object.hasOwn(words, id) ? quantity(hass, Number(id), "h", 6) : t(id)}</button>`,
      )
      .join("");
    const graph = planCharts(hass, t, model, range, this.observed);
    const plannedRange = fullDay
      ? { ...range, start: this.observed.until }
      : range;
    const forecastPoints =
      fullDay || range.id === "today"
        ? forecastCurve(model.curve, plannedRange.start, plannedRange.end)
        : model.curve.filter(
            (p) => p.time >= range.start && p.time <= range.end,
          );
    const min = forecastPoints.reduce(
      (m, p) => (!m || p.soc < m.soc ? p : m),
      null,
    );
    const summary = [
      min &&
        `${t("minimum")}${fullDay ? " · " + t("expectation") : ""} ${quantity(hass, min.soc, "%")} · ${selectionTime(hass, min.time)}`,
      !overview &&
        Number.isFinite(model.floor) &&
        `${t("floor")} ${quantity(hass, model.floor, "%")}`,
      !overview &&
        Number.isFinite(model.threshold) &&
        `${t("threshold")} ${quantity(hass, model.threshold, "%")}`,
    ]
      .filter(Boolean)
      .map((s) => `<span>${esc(s)}</span>`)
      .join("");
    const group = !overview && this.hasPlan && this.tracks(plannedRange);
    this.lanes = group ? [...group.pinned, ...group.shown] : [];
    const showPrices = this.inventory.features.market;
    const showPower =
      !overview &&
      section === "soc" &&
      (model.batteryPower.some(visibleIn(range)) ||
        series?.batteryCharge?.length ||
        series?.batteryDischarge?.length);
    const primary = overview
      ? ["soc"]
      : {
          soc: [
            "soc",
            ...(showPower ? ["charge_w", "discharge_w"] : []),
            "demand",
            "pv",
            "price",
          ],
          consumption: ["demand", "pv", "soc", "price"],
          prices: ["price", "soc", "demand", "pv"],
          balance: [
            ...Object.keys(BALANCE_FLOWS),
            "soc",
            "demand",
            "pv",
            "price",
          ],
        }[section];
    const charts = primary
      .filter((id) => id !== "price" || showPrices)
      .map((id) => graph[id]())
      .join("");
    const missingPrices = showPrices && !model.prices.some(visibleIn(range));
    const explanation = model.estimated
      ? outlookExplanation(hass, a.soc_outlook)
      : [
          socExpectationExplanation(hass, a.soc_expectation),
          a.soc_outlook?.last_stop === "power_budget"
            ? outlookExplanation(hass, a.soc_outlook)
            : "",
        ]
          .filter(Boolean)
          .join(" · ");
    const lanes = group
      ? `<section class="bp-lanes"><h3>${t("switching")}</h3>
      <p>${t("switchHint")}</p>
      ${group.notices}${group.pinned.map(graph.lanes).join("")}
      ${group.controls}${group.shown.map((lane, i) => graph.lanes(lane, group.pinned.length + i)).join("")}
      ${graph.axis()}${this.schedule(plannedRange)}</section>`
      : "";
    this.stops = selectionStops(
      {
        ...model,
        slots: overview ? [] : model.slots,
        batteryPower: showPower ? model.batteryPower : [],
        prices: overview || !showPrices ? [] : model.prices,
      },
      range,
      this.lanes,
    );
    if (fullDay) {
      const times = new Set(this.stops);
      times.add(this.observed.until);
      for (const id of primary)
        for (const { start, end } of series[
          id === "charge_w"
            ? "batteryCharge"
            : id === "discharge_w"
              ? "batteryDischarge"
              : id
        ] ?? []) {
          times.add(start);
          times.add(end);
        }
      this.stops = [...times].sort((a, b) => a - b);
    }
    const arrow = (direction, name, icon) =>
      `<button type="button" data-direction="${direction}" aria-label="${t(name)}" data-focus-key="step-${direction}">${icon}</button>`;
    updateDisclosure(
      this.host,
      `<style>${css}</style>
      <section class="bm-plan">
        ${nav}
        <div class="bp-heading">
          ${overview ? `<h3>${t("overview")}</h3>` : ""}
          <div class="bp-windows" role="group" aria-label="${t("range")}">${filters}</div>
        </div>
        <p data-plan-range>${t("range")} · ${esc(rangeTime(hass, range))}</p>
        <div class="bp-summary">${summary}</div>
        ${
          fullDay
            ? `<div class="bp-history">
          <div class="bp-key"><span class="bp-key-actual">${t("actual")}</span><span class="bp-key-plan">${t("expectation")}</span><span>${t(history?.status === "ready" ? "transitionTime" : "forecastFrom")} ${esc(selectionTime(hass, this.observed.until))}</span></div>
          <small>${t(history?.status === "loading" ? "historyLoading" : hasHistory ? "historyGap" : "historyMissing")}</small></div>`
            : ""
        }
        ${!this.hasPlan ? `<p role="status">${t("noPlan")}</p>` : ""}
        ${fullDay && (showPower || section === "balance") ? `<p>${t("actualBattery")}</p>` : showPower ? `<p>${t("storageBasis")}</p>` : ""}
        ${showPower && explanation ? `<p>${esc(explanation)}</p>` : ""}
        ${this.removed ? `<p role="status">${t("nextDay")}</p>` : ""}
        ${section === "balance" && Number.isFinite(baseline) && baseline > 0 ? `<p>${t("gridBaseline")} +${quantity(hass, baseline, "W")} · ${t("gridBaselineHint")}</p>` : ""}
        <div class="bp-time">
          ${arrow(-1, "previous", "‹")}<time aria-live="polite"></time>${arrow(1, "next", "›")}
        </div>
        <div role="slider" tabindex="0" data-focus-key="chart" aria-label="${t("time")}" aria-valuemin="${range.start}" aria-valuemax="${range.end}">
          ${charts}${graph.axis()}
        </div>
        ${
          overview
            ? pageLink(route("soc"), t("open") + " →")
            : `
          ${showPrices && (missingPrices || section === "prices") ? `<p>${t(missingPrices ? "noPrices" : "priceHint")}</p>` : ""}
          ${!showPower && explanation ? `<p>${esc(explanation)}</p>` : ""}
          <div data-slot></div>
          ${section === "balance" && this.hasPlan ? this.balance() + this.daily() : ""}
          ${lanes}
          ${feedinDecisions(hass, a.feedin_decisions)}
        `
        }
      </section>`,
    );
    if (group) bindCollections(group.adapter);
    this.bind();
    this.select(this.at, false);
  }

  schedule(range) {
    const { t, hass } = this;
    const fmt = dateTimeFormat(hass, {
      weekday: "short",
      hour: "2-digit",
      minute: "2-digit",
      timeZoneName: "shortOffset",
    });
    const details = this.lanes
      .flatMap((lane) =>
        lane.schedule
          .filter(visibleIn(range))
          .map((block) => ({ lane, block })),
      )
      .sort((a, b) => a.block.start - b.block.start);
    if (!details.length) return "";
    return `<details data-view-key="plan-switch"><summary>${t("schedule")}</summary>${details.length > 512 ? `<p>${t("limited")}</p>` : ""}<ul>${details
      .slice(0, 512)
      .map(({ lane, block }) => {
        const time = Math.max(range.start, block.start);
        const when = `${fmt.format(block.start)} – ${fmt.format(block.end)}`;
        return `<li><button type="button" data-instant="${time}" data-focus-key="edge-${esc(lane.path || lane.key || lane.name)}-${time}">${esc(when)}</button> ${esc(lane.name)} · ${esc(this.blockText(block))}</li>`;
      })
      .join("")}</ul></details>`;
  }

  daily() {
    const { hass, t } = this;
    const fmt = new Intl.DateTimeFormat(hass.language || "en", {
      timeZone: "UTC",
      weekday: "long",
      day: "numeric",
      month: "short",
    });
    const balance = dayBalance(hass, this.plan.attributes);
    return `<section class="bp-days"><h3>${t("daily")}</h3>${balance || `<p>${t("planOnly")}</p>`}
      ${rows(this.plan.attributes.daily)
        .slice(balance ? 1 : 0)
        .map((day) => {
          const dt = Date.parse(day.date + "T00:00:00Z");
          if (!Number.isFinite(dt)) return "";
          return `<h4>${esc(fmt.format(dt))}</h4>${facts(
            [
              ["imported", "grid_import_kwh"],
              ["exported", "lost_surplus_kwh"],
              ["loads", "loads_kwh"],
              ["prevented", "prevented_export_kwh"],
            ].map(([label, key]) => [
              t(label),
              quantity(hass, day[key], "kWh", 3),
            ]),
          )}`;
        })
        .join("")}</section>`;
  }

  balance() {
    const { hass, t, model, range } = this;
    const expected = this.observed
      ? {
          start: Math.max(this.observed.until, model.start),
          end: Math.min(range.end, model.end),
        }
      : range;
    const totals = balanceTotals(model.slots, expected);
    return `<section class="bp-balance"><h3>${t("balanceRange")}</h3>
      ${this.observed && expected.start < expected.end ? `<p>${esc(rangeTime(hass, expected))}</p>` : ""}
      ${facts(Object.entries(totals).map(([key, kwh]) => [t(key), quantity(hass, kwh, "kWh", 3)]))}
      <p>${t("batteryBalanceHint")}</p></section>`;
  }

  blockText(block) {
    const { t, hass } = this;
    if (!block) return "—";
    if (typeof block.on === "boolean")
      return t(block.on ? "card_on" : "card_off");
    // Auxiliary energy is measured behind the root. Never add it to import.
    if (block.root_input_wh === 0 && block.terminal_energy_wh > 0)
      return (
        t("auxiliary") +
        " · " +
        quantity(hass, block.terminal_energy_wh, "Wh", 1)
      );
    if (block.root_input_wh === 0 && block.transition_minutes > 0)
      return (
        t("transition") +
        " · " +
        quantity(hass, block.transition_minutes, "min", 1)
      );
    const unit = Number.isFinite(block.power_w) ? "W" : "Wh";
    const value = quantity(
      hass,
      block.power_w ?? block.root_input_wh ?? block.wh,
      unit,
      1,
    );
    const reason =
      block.pass === 1
        ? t("accepted")
        : block.pass === 2
          ? t("preemptive")
          : "";
    return reason ? `${value} · ${reason}` : value;
  }

  select(at, explicit = true) {
    const { hass, t, model, range, host } = this;
    if (explicit) {
      this.followStart = false;
      this.removed = false;
      host.querySelector(".bp-summary + [role=status]")?.remove();
    }
    this.at = at;
    const actual = this.observed && at < this.observed.until;
    const point = model.curve.find((p) => p.time === at);
    const slot =
      !actual && at < range.end ? inSlot(model.slots, at) : undefined;
    const stamp = selectionTime(hass, at, actual);
    const time = host.querySelector("time");
    time.textContent = stamp;
    time.dateTime = new Date(at).toISOString();
    const root = host.querySelector(".bm-plan");
    root.style.setProperty(
      "--bp-position",
      `${(100 * (at - range.start)) / (range.end - range.start)}%`,
    );
    const labels = [];
    for (const row of root.querySelectorAll("[data-track]")) {
      const name = row.dataset.track;
      let text;
      if (actual && name !== "price" && !name.startsWith("lane-")) {
        const key =
          name === "charge_w"
            ? "batteryCharge"
            : name === "discharge_w"
              ? "batteryDischarge"
              : name;
        text = quantity(
          hass,
          recordedAt(this.observed.series[key] ?? [], at),
          name === "soc" ? "%" : "W",
          2,
        );
      } else if (name === "soc")
        text = quantity(
          hass,
          this.observed || range.id === "today"
            ? forecastAt(model.curve, at)
            : point?.soc,
          "%",
        );
      else if (name === "charge_w" || name === "discharge_w")
        text = quantity(
          hass,
          at < range.end ? inSlot(model.batteryPower, at)?.[name] : undefined,
          "W",
          2,
        );
      else if (name === "price")
        text = quantity(
          hass,
          at < range.end ? inSlot(model.prices, at)?.eur_per_mwh : undefined,
          "€/MWh",
          2,
        );
      else if (name.startsWith("lane-")) {
        const lane = this.lanes[Number(name.slice(5))];
        text = this.blockText(
          !actual && at < range.end ? inSlot(lane.schedule, at) : undefined,
        );
        if (!actual && ["on", "off"].includes(lane.report))
          text += ` · ${t("measured")} ${t("card_" + lane.report)}`;
      } else {
        text = quantity(hass, slot?.[name], "W", 1);
        if (name === "pv" && slot?.low !== undefined)
          text += ` · ${t("band")} ${quantity(hass, slot.low)}–${quantity(hass, slot.high, "W")}`;
      }
      row.querySelector("[data-readout]").textContent = text;
      if (!name.startsWith("lane-"))
        labels.push(
          `${row.querySelector(".bp-legend span").textContent} ${text}`,
        );
    }
    const slider = root.querySelector('[role="slider"]');
    slider.setAttribute("aria-valuenow", String(at));
    slider.setAttribute(
      "aria-valuetext",
      [
        stamp,
        ...(this.observed ? [t(actual ? "actual" : "expectation")] : []),
        ...labels,
      ].join(" · "),
    );
    if (this.observed)
      time.textContent = stamp + " · " + t(actual ? "actual" : "expectation");
    for (const button of root.querySelectorAll("[data-direction]")) {
      button.setAttribute(
        "aria-disabled",
        String(
          Number(button.dataset.direction) < 0
            ? at === range.start
            : at === range.end,
        ),
      );
    }
    for (const link of root.querySelectorAll("[data-plan-path]")) {
      const path = link.dataset.planPath;
      link.setAttribute(
        "href",
        path + planQuery(at, path.startsWith(route("soc")) ? range.id : null),
      );
    }
    const info = root.querySelector("[data-slot]");
    if (info)
      info.innerHTML = actual
        ? `<h3>${t("measuredSlot")}</h3><p>${esc(stamp)}</p>`
        : this.slotDetails(slot);
  }

  slotDetails(slot) {
    const { hass, t, section, range } = this;
    if (!slot) return `<p>${t("noSlot")}</p>`;
    const clipped = this.observed || range.id === "today";
    const start = clipped
      ? Math.max(slot.start, this.observed?.until ?? range.start)
      : slot.start;
    const end = clipped ? Math.min(slot.end, range.end) : slot.end;
    if (start >= end) return `<p>${t("noSlot")}</p>`;
    const fraction = (end - start) / (slot.end - slot.start);
    const period = [start, end]
      .map((time) => selectionTime(hass, time))
      .join(" – ");
    if (section === "balance") {
      const fields = { pv: "pv_wh", ...BALANCE_FLOWS };
      const adjustment = slot.grid_export_adjustment_wh * fraction;
      const corrected = Number.isFinite(adjustment) && adjustment <= -0.05;
      const advance = slot.feedin_wh * fraction;
      return `<h3>${t("selectedEnergy")}</h3><p>${esc(period)}</p>
        ${facts(
          Object.entries(fields).map(([key, energy]) => [
            t(key),
            Number.isFinite(slot[key])
              ? `${quantity(hass, slot[key], "W", 1)} · ${quantity(hass, slot[key] === 0 ? 0 : slot[energy] * fraction, "Wh", 1)}`
              : "—",
          ]),
        )}
        ${corrected ? `<p>${t("exportAdjustment")} ${quantity(hass, -adjustment, "Wh", 1)}.${advance === 0 ? " " + t("noExportOrder") : ""}</p>` : ""}
        ${Number.isFinite(advance) && advance > 0 ? `<p>${t("advancedExport")} · ${quantity(hass, advance, "Wh", 1)}</p>` : ""}`;
    }
    const fields = [
      ["baseline", "ac_w"],
      ["48 V", "dc48_w"],
      ["24 V", "dc24_w"],
      ["loads", "loads_w"],
      ["acTotal", "ac_total_w"],
    ];
    return `<h3>${t("power")}</h3><p>${esc(period)} · ${t("estimate")}</p>
      ${facts(fields.map(([name, key]) => [t(name), quantity(hass, slot[key], "W", 1)]))}`;
  }

  bind() {
    const { host, stops } = this;
    const step = (direction) => {
      const at =
        direction > 0
          ? stops.find((time) => time > this.at)
          : stops.findLast((time) => time < this.at);
      if (at != null) this.select(at);
    };
    for (const button of host.querySelectorAll("[data-direction]"))
      button.onclick = () => step(Number(button.dataset.direction));
    for (const button of host.querySelectorAll("[data-window]"))
      button.onclick = () => {
        if (button.dataset.window === this.interval) return;
        this.interval = button.dataset.window;
        this.range = this.windows.find((r) => r.id === this.interval);
        this.removed = false;
        if (
          this.followStart ||
          this.at < this.range.start ||
          this.at > this.range.end
        ) {
          this.at = this.range.start;
          this.followStart = true;
        }
        this.render();
        if (!this.overview)
          this.navigate(
            route(this.section) +
              planQuery(this.followStart ? null : this.at, this.interval),
          );
      };
    for (const button of host.querySelectorAll("[data-instant]"))
      button.onclick = () => this.select(Number(button.dataset.instant));
    const slider = host.querySelector('[role="slider"]');
    slider.onkeydown = (e) => {
      const actions = {
        Home: () => this.select(stops[0]),
        End: () => this.select(stops.at(-1)),
        ArrowRight: () => step(1),
        ArrowUp: () => step(1),
        ArrowLeft: () => step(-1),
        ArrowDown: () => step(-1),
      };
      if (!Object.hasOwn(actions, e.key)) return;
      e.preventDefault();
      actions[e.key]();
    };
    for (const plot of host.querySelectorAll(".bp-plot")) {
      const pick = (event) => {
        const box = plot.getBoundingClientRect();
        const time =
          this.range.start +
          ((event.clientX - box.left) / box.width) *
            (this.range.end - this.range.start);
        let low = 0;
        let high = stops.length - 1;
        while (high - low > 1) {
          const middle = (low + high) >>> 1;
          if (stops[middle] <= time) low = middle;
          else high = middle;
        }
        const nearest =
          Math.abs(time - stops[high]) < Math.abs(time - stops[low])
            ? stops[high]
            : stops[low];
        if (nearest !== this.at) this.select(nearest);
      };
      plot.onpointerdown = (event) => {
        if (!event.isPrimary || event.button !== 0) return;
        plot.setPointerCapture(event.pointerId);
        pick(event);
      };
      plot.onpointermove = (event) => {
        if (plot.hasPointerCapture(event.pointerId)) pick(event);
      };
    }
  }
}
