import shared from "./styles/shared.css";
import gridStyles from "./styles/grid-charge.css";
import qualityStyles from "./styles/quality.css";
import styles from "./styles/panel.css";
import flowStyles from "./styles/energy-flow.css";
import { EnergyFlow } from "./energy-flow.js";
import { supplyFlow } from "./supply-flow.js";
import {
  CARD_VERSION,
  esc,
  isForecastEntity,
  CONSUMPTION_CARD_TYPE,
  CASCADE_CARD_TYPE,
  LOADS_CARD_TYPE,
} from "./shared.js";
import { QualityDisplay } from "./quality.js";
import { GridChargeDisplay } from "./grid-charge.js";
import { PanelPlan } from "./panel-plan.js";
import {
  HOUR,
  planInterval,
  planQuery,
  planWindows,
} from "./panel-plan-model.js";
import { updateDisclosure } from "./dom.js";
import { quantity } from "./presentation.js";
import {
  authorizedHass,
  navigate,
  refreshInventory,
  subscribeInventory,
  PowerReports,
} from "./panel-data.js";
import {
  base,
  deviceControlState,
  deviceRows,
  meterHealth,
  icon,
  chargingTargets,
  powerFlow,
  state,
  translate,
  watts,
} from "./panel-model.js";
import {
  notices,
  overviewTop,
  overviewBottom,
  allProtection,
} from "./panel-overview.js";
import {
  deviceDetail,
  deviceFilters,
  deviceList,
  entities,
} from "./panel-devices.js";
import { operations, execute, acknowledge } from "./panel-operations.js";
import {
  executeDeviceControl,
  reconcileDeviceCommands,
} from "./panel-device-controls.js";

function programDetection(hass, row) {
  const capability = row.capabilities?.selected_program;
  if (!capability) return;
  const value = deviceControlState(hass, row, "detection");
  if (value == null || !Number.isFinite(Number(value))) return value;
  const power = watts(state(hass, row, "detection"));
  if (power == null) return;
  return power === 0 || (power > 0 && power < capability.idle_watts);
}

function controlStates(hass, inventory) {
  if (!inventory?.devices.some((row) => row.capabilities != null)) return;
  return JSON.stringify(
    inventory.devices.map((row) => {
      const get = (role) => state(hass, row, role);
      const charging = get("grid_charge")?.attributes?.grid_charge?.active;
      if (row.capabilities == null && row.kind !== "cascade")
        return [row.id, charging];
      return [
        row.id,
        ...[
          "automation",
          "input",
          "output",
          "charge_enable",
          "charging",
          "selected_program",
          "program",
          "supply_switch",
          "phase",
          "status",
        ].map((role) => deviceControlState(hass, row, role)),
        get("selected_program")?.attributes?.options,
        programDetection(hass, row),
        charging,
      ];
    }),
  );
}

function route() {
  const url = new URL(location.href);
  const [page = "", section = "", item = ""] = url.pathname
    .slice(base.length + 1)
    .split("/");
  let id;
  try {
    id = decodeURIComponent(page === "charge" ? section : item);
  } catch {
    id = "";
  }
  const at = Number(url.searchParams.get("at"));
  const interval = planInterval(url.searchParams.get("window"));
  return {
    page,
    section,
    id,
    at: Number.isFinite(at) && at > 0 ? at : null,
    interval,
  };
}
function navigation({ hass, inventory, main }, { page, interval, at }) {
  const t = translate(hass);
  const tabs = [
    ["", t("Übersicht", "Overview")],
    ...(main?.entities.forecast ? [["plan", t("Planung", "Planning")]] : []),
    ["devices", t("Geräte", "Devices")],
  ];
  if (inventory.features.grid_charge)
    tabs.push(["charge", t("Netzladung", "Grid charging")]);
  tabs.push(["operations", t("Betrieb", "Operation")]);
  const link = ([key, label]) =>
    `<a href="${base}${key ? "/" + key : ""}${key === "plan" && page === "plan" ? esc(planQuery(at, interval)) : ""}" data-focus-key="tab-${key}" ${key === page ? 'aria-current="page"' : ""}>${label}</a>`;
  const more = tabs.slice(3);
  if (!more.length) return tabs.map(link).join("");
  return `${tabs.map(link).join("")}<details class="more" data-view-key="more">
      <summary>${more.find(([key]) => key === page)?.[1] ?? t("Mehr", "More")}${icon("chevron-down")}</summary><div>${more.map(link).join("")}</div></details>`;
}
function budget({ hass, rows, powers }, id) {
  const t = translate(hass);
  const net = powers.estimated?.has("grid") ? undefined : powers.grid;
  const limit = rows.find((row) => Number.isFinite(row.charge?.limit_w))?.charge
    .limit_w;
  const missing = rows.filter((row) => row.entities.grid_charge && !row.charge);
  const denied = !hass.user?.is_admin
    ? t(
        "Nur Administratoren können Ladeaufträge bearbeiten.",
        "Only administrators can edit charging orders.",
      )
    : "";
  return `${id && !rows.some((row) => row.id === id && row.entities.grid_charge) ? `<p role="status">${t("Ladeziel nicht verfügbar", "Storage unavailable")}</p>` : ""}
    ${
      limit != null
        ? `<section class="surface budget"><div>${t("Netzgrenze", "Import limit")}<strong>${quantity(hass, limit, "W", 0)}</strong></div>
        <div>${t("Netzbezug", "Grid import")}<strong>${quantity(hass, net == null ? undefined : Math.max(0, net), "W", 0)}</strong></div>
        <div>${t("Abstand zur Bezugsgrenze", "Remaining import margin")}<strong>${quantity(hass, net == null ? undefined : Math.max(0, limit - Math.max(0, net)), "W", 0)}</strong></div></section>`
        : ""
    }
    ${denied ? `<p>${denied}</p>` : ""}
    ${missing.map((row) => `<p>${esc(row.name)} · ${t("Status nicht verfügbar", "Status unavailable")}</p>`).join("")}`;
}
function resetRegion(element, html) {
  if (element.rendered === html) return false;
  updateDisclosure(element, html);
  element.rendered = html;
  return true;
}

class BatteryManagerPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `<style>${shared}${gridStyles}${qualityStyles}${styles}${flowStyles}</style>
      <header class="toolbar"><div class="brand"><ha-menu-button></ha-menu-button><h1>Battery Manager</h1><div id="config"></div></div>
      <nav id="nav"></nav></header>
      <main tabindex="-1"><div id="version"></div><div id="alerts"></div><div id="content"></div></main>`;
    this.grid = new GridChargeDisplay(this);
    this.reports = new PowerReports();
    this.shadowRoot.addEventListener("click", (event) =>
      this.handleClick(event),
    );
    this.shadowRoot.addEventListener("change", (event) => {
      const control = event.target.closest("[data-device-program]");
      if (control)
        this.runDeviceControl(control.dataset.deviceProgram, control.value);
    });
    this.shadowRoot.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        const tip = this.shadowRoot.querySelector(
          ".soc-refresh button:is(:hover, :focus-visible) .wake-tip",
        );
        if (tip) tip.hidden = true;
      }
    });
    for (const type of ["focusin", "pointerover"])
      this.shadowRoot.addEventListener(type, (event) => {
        const tip = event.target
          .closest?.(".soc-refresh button")
          ?.querySelector(".wake-tip");
        if (tip) tip.hidden = false;
      });
    this.go = () => this.render();
  }
  element(id) {
    return this.shadowRoot.getElementById(id);
  }
  put(id, html) {
    return resetRegion(this.element(id), html);
  }
  connectedCallback() {
    window.addEventListener("location-changed", this.go);
    window.addEventListener("popstate", this.go);
    this.connect();
  }
  disconnectedCallback() {
    window.removeEventListener("location-changed", this.go);
    window.removeEventListener("popstate", this.go);
    this.reset();
  }
  reset() {
    this.reports.stop();
    this.unsubscribe?.();
    this.unsubscribe = null;
    this.inventory = null;
    this.historyInvalidated = false;
    this.inputs = null;
    this.error = null;
    this.query = "";
    this.deviceFilter = "";
    this.listReturn = null;
    this.clearPage();
    this.put("nav", "");
    this.put("alerts", "");
    this.put("config", "");
    this.put("version", "");
    for (const event of this.pending?.values() ?? []) clearTimeout(event.timer);
    this.pending = new Map();
    this.resetDeviceCommands();
    this.health = null;
    clearTimeout(this.expiry);
    this.quality = new QualityDisplay();
    this.grid.storages.clear();
    this.grid.views.clear();
  }
  resetDeviceCommands() {
    for (const event of this.deviceCommands?.values() ?? [])
      clearTimeout(event.timer);
    this.deviceCommands = new Map();
    this.controlStates = null;
    this.controlsRefresh = null;
  }
  clearPage() {
    this.flow?.destroy();
    this.flow = null;
    this.plan?.destroy();
    this.plan = null;
    this.current = null;
    this.context = null;
    this.element("content").replaceChildren();
  }
  set narrow(value) {
    this.shadowRoot.querySelector("ha-menu-button").narrow = value;
  }
  set route(_value) {
    this.render();
  }
  set hass(value) {
    const who = JSON.stringify([value.user?.id, value.user?.is_admin]);
    if (this._hass?.connection !== value.connection || this.user !== who)
      this.reset();
    this.user = who;
    this._hass = value;
    this.shadowRoot.querySelector("ha-menu-button").hass = value;
    this.connect();
  }
  connect() {
    if (!this.isConnected || !this._hass) return;
    const hass = this._hass;
    if (!this.unsubscribe) {
      this.unsubscribe = subscribeInventory(
        hass,
        (inventory, error) => {
          if (!inventory || inventory.entry_id !== this.inventory?.entry_id) {
            this.clearPage();
            for (const event of this.pending?.values() ?? [])
              clearTimeout(event.timer);
            this.pending = new Map();
            this.resetDeviceCommands();
            this.health = null;
            clearTimeout(this.expiry);
            this.grid.storages.clear();
            this.grid.views.clear();
            this.quality = new QualityDisplay();
          }
          this.inventory = inventory;
          this.controlStates = controlStates(this._hass, inventory);
          this.historyInvalidated = false;
          this.inputs = null;
          this.error = error;
          this.render();
        },
        () => {
          this.historyInvalidated = true;
          this.plan?.invalidateHistory();
        },
      );
    }
    const controls = controlStates(hass, this.inventory);
    if (this.controlStates != null && controls !== this.controlStates) {
      this.controlStates = controls;
      void this.refreshControls();
    }
    const inputs = [
      hass.language,
      hass.config?.time_zone,
      hass.entities,
      hass.services,
    ];
    for (const device of this.inventory?.devices ?? []) {
      for (const id of Object.values(device.entities))
        inputs.push(hass.states[id]);
    }
    if (!this.inputs || inputs.some((item, i) => item !== this.inputs[i])) {
      this.inputs = inputs;
      this.render();
    }
  }
  async refreshControls() {
    const request = refreshInventory(this._hass);
    if (!request) return;
    this.controlsRefresh = request;
    this.render();
    await request;
    if (this.controlsRefresh === request) {
      this.controlsRefresh = null;
      this.render();
    }
  }
  runDeviceControl(key, value) {
    const context = this.context;
    if (!context) return;
    void executeDeviceControl(context, key, value, this.go, async () => {
      if (this.deviceCommands !== context.deviceCommands) return;
      await this.refreshControls();
      return this.context;
    });
  }
  handleClick(event) {
    const target = event.target;
    const link = target.closest("a[href]");
    if (
      link &&
      !event.defaultPrevented &&
      !event.ctrlKey &&
      !event.altKey &&
      !event.shiftKey &&
      !event.metaKey &&
      event.button === 0 &&
      link.getAttribute("href").startsWith("/")
    ) {
      event.preventDefault();
      this.shadowRoot.querySelector(".more")?.removeAttribute("open");
      if (link.matches("a.device")) {
        this.listReturn = {
          key: link.dataset.focusKey,
          scroll: this.scrollTop,
          filter: this.deviceFilter,
        };
      }
      navigate(link.getAttribute("href"));
      return;
    }
    if (target.closest("[data-reload]")) location.reload();
    const context = this.context;
    if (!context) return;
    const command = target.closest("[data-command]")?.dataset.command;
    if (command) void execute(context, command, this.go);
    const device = target.closest("[data-device-control]")?.dataset
      .deviceControl;
    if (device) this.runDeviceControl(device);
    const entityId = target.closest("[data-more]")?.dataset.more;
    if (
      entityId &&
      context.rows.some((row) => Object.values(row.entities).includes(entityId))
    )
      this.dispatchEvent(
        new CustomEvent("hass-more-info", {
          detail: { entityId },
          bubbles: true,
          composed: true,
        }),
      );
  }
  render() {
    if (!this.isConnected || !this._hass) return;
    const hass = authorizedHass(this._hass, this.inventory);
    const t = translate(hass);
    const inventory = this.inventory;
    if (!inventory) {
      this.reports.stop();
      this.put("nav", "");
      this.put("config", "");
      this.put("version", "");
      this.put(
        "alerts",
        `<p role="status">${this.error === "unauthorized" ? t("Keine Leseberechtigung", "No read access") : this.error ? t("Verbindung zur Integration fehlt", "Integration unavailable") : t("Anlage wird geladen …", "Loading system…")}</p>`,
      );
      return;
    }
    const address = route();
    if (address.page === "charge" && !inventory.features.grid_charge) {
      address.page = "devices";
      address.section = "removed";
    }
    const main = inventory.devices.find((row) => row.kind === "main");
    if (address.page === "plan" && !main?.entities.forecast) {
      address.page = "devices";
      address.section = "";
    }
    const { page, section, id, at, interval } = address;
    if (page !== "devices") {
      this.listReturn = null;
      this.deviceFilter = "";
    }
    const source = state(hass, main, "forecast");
    this.quality.read(hass, source, main?.entities.forecast);
    const owner = source?.attributes?.quality_entry_id;
    const plan =
      (!owner || owner === inventory.entry_id) &&
      !this.quality.invalid &&
      isForecastEntity(source)
        ? source
        : undefined;
    const attributes = plan?.attributes;
    const now = Date.now();
    this.health = meterHealth(
      hass,
      main,
      !owner || owner === inventory.entry_id ? source : null,
      this.health,
    );
    let expires = Infinity;
    if (page === "plan" || (attributes?.daily?.length && !page)) {
      // Reuse the HA-day boundary until it changes. Avoid a date search
      // on every meter event, including nights when no events arrive.
      const zone = hass.config?.time_zone;
      if (!(now < this.midnight) || zone !== this.midnightZone) {
        this.midnight = planWindows(
          hass,
          { start: now, end: now + 27 * HOUR },
          false,
        )[0].end;
        this.midnightZone = zone;
      }
      expires = this.midnight;
    }
    const expire = (when) => {
      expires = Math.min(expires, when);
    };
    const powers = powerFlow(
      hass,
      main,
      {
        source_health: [...this.health.values()],
        power_reports: this.reports.watch(
          hass,
          !page && main ? inventory : undefined,
          this.go,
        ),
      },
      now,
      expire,
    );
    const supply = supplyFlow(hass, main, powers, now, expire);
    const rows = deviceRows(hass, inventory, attributes, powers, {
      now,
      expire,
    });
    clearTimeout(this.expiry);
    if (Number.isFinite(expires))
      this.expiry = setTimeout(this.go, expires - now);
    const context = {
      hass,
      inventory,
      rows,
      main,
      plan,
      attributes,
      powers,
      supply,
      quality: this.quality,
      pending: this.pending,
      deviceCommands: this.deviceCommands,
      controlsRefreshing: Boolean(this.controlsRefresh),
    };
    this.context = context;
    acknowledge(context);
    reconcileDeviceCommands(context);
    const item =
      page === "devices" && section === "item"
        ? rows.find((row) => row.id === id)
        : null;
    const changed =
      this.current !==
      JSON.stringify([page, section, id, Boolean(item), hass.language]);
    if (changed) {
      const initial = !this.current;
      this.clearPage();
      this.context = context;
      this.current = JSON.stringify([
        page,
        section,
        id,
        Boolean(item),
        hass.language,
      ]);
      this.element("content").innerHTML =
        `<div id="top"></div><div id="search"></div><div id="list"></div><div id="chart"></div><div id="editor"></div><div id="quality"></div><div id="bottom"></div><div id="extra"></div>`;
      this.scrollTop = 0;
      if (!initial)
        this.shadowRoot.querySelector("main").focus({ preventScroll: true });
    }
    this.put("nav", navigation(context, address));
    this.put(
      "config",
      hass.user?.is_admin
        ? `<a href="/config/integrations/integration/battery_manager" aria-label="${t("Einrichtung", "Settings")}">${icon("cog-outline")}</a>`
        : "",
    );
    this.put(
      "version",
      inventory.version &&
        CARD_VERSION !== "dev" &&
        inventory.version !== CARD_VERSION
        ? `<button data-reload>${t("Neue Version verfügbar. Seite neu laden", "New version available. Reload page")}</button>`
        : "",
    );
    this.put(
      "alerts",
      notices(context) + (page === "plan" ? "" : allProtection(context)),
    );
    let full;
    const chart = (view) => {
      this.plan ??= new PanelPlan(this.element("chart"), navigate);
      this.plan.update(
        hass,
        inventory,
        view,
        at,
        plan,
        interval,
        this.historyInvalidated,
      );
    };
    if (page === "plan") {
      chart(
        ["consumption", "prices", "balance"].includes(section)
          ? section
          : "soc",
      );
    } else if (page === "devices") {
      if (item) {
        this.put("top", deviceDetail(context, item, this.deviceFilter));
        if (item.kind === "appliance" && item.details)
          full = [
            "battery-manager-appliances-card",
            t("Programm und Lernverlauf", "Program and learning history"),
            { entry_id: inventory.entry_id, appliance_ids: [id] },
          ];
        else if (
          (item.kind === "cascade" || item.parent) &&
          rows.some((r) => r.id === (item.parent?.id ?? item.id) && r.cascade)
        )
          full = [
            CASCADE_CARD_TYPE,
            t("Kaskadenplanung", "Cascade schedule"),
            null,
            item.parent?.id ?? item.id,
          ];
        else if (
          !item.parent &&
          ["load", "storage"].includes(item.kind) &&
          item.load &&
          !item.load.managed_by_cascade
        )
          full = [
            LOADS_CARD_TYPE,
            t("Verbrauchsplanung", "Load schedule"),
            null,
            item.id,
          ];
      } else {
        const removed = section === "item" || section === "removed";
        const filter = removed ? "" : section;
        this.deviceFilter = filter;
        if (removed && changed) this.query = "";
        const placeholder = t("Gerät suchen", "Find device");
        this.put(
          "top",
          `${removed ? `<p role="status">${section === "item" ? t("Gerät nicht mehr verfügbar", "Device no longer available") : t("Netzladung nicht mehr verfügbar", "Grid charging no longer available")}</p>` : ""}<nav class="filters" aria-label="${t("Geräte filtern", "Filter devices")}">${deviceFilters(context, filter)}</nav>`,
        );
        if (changed) {
          this.element("search").innerHTML =
            `<label class="device-search">${icon("magnify")}<input type="search" aria-label="${placeholder}" placeholder="${placeholder}" value="${esc(this.query)}"></label>`;
          this.element("search").oninput = (event) => {
            this.query = event.target.value;
            this.render();
          };
        }
        this.put("list", deviceList(context, filter, this.query));
        if (changed && this.listReturn) {
          const previous = this.listReturn;
          this.listReturn = null;
          if (!removed && previous.filter === filter) {
            const opener = [
              ...this.element("list").querySelectorAll(".device"),
            ].find((link) => link.dataset.focusKey === previous.key);
            if (opener) {
              this.scrollTop = previous.scroll;
              opener.focus({ preventScroll: true });
              opener.scrollIntoView({ block: "nearest" });
            }
          }
        }
      }
    } else if (page === "operations") {
      this.put("top", operations(context));
      if (
        this.put(
          "quality",
          main?.entities.forecast
            ? `<section class="surface">${this.quality.markup(hass)}</section>`
            : "",
        )
      )
        this.quality.bind(this);
      this.put("bottom", main ? entities(context, main) : "");
      if (main?.entities.forecast)
        full = [
          CONSUMPTION_CARD_TYPE,
          t(
            "Verbrauchslernen und Profile",
            "Consumption learning and profiles",
          ),
        ];
    } else if (page === "charge") {
      this.put("top", budget(context, id));
      this.grid.update(hass, chargingTargets(context));
      if (changed) {
        this.element("editor").innerHTML = this.grid.markup();
        this.element("editor").querySelector("details").open = true;
      }
      if (
        id &&
        this.grid.item(JSON.stringify([inventory.entry_id, id])) &&
        changed
      ) {
        const key = JSON.stringify([inventory.entry_id, id]);
        this.grid.item(key).scrollIntoView({ block: "start" });
        if (hass.user?.is_admin && !this.grid.views.get(key)?.draft)
          void this.grid.act(key, "edit");
      }
    } else {
      const top = this.element("top");
      if (!this.flow) {
        top.innerHTML =
          '<section class="surface energy"></section><div class="store-area"></div>';
        this.flow = new EnergyFlow(top.firstElementChild);
      }
      this.flow.update(context);
      resetRegion(top.lastElementChild, overviewTop(context));
      if (main?.entities.forecast) chart("overview");
      else {
        this.plan?.destroy();
        this.plan = null;
      }
      this.put("bottom", overviewBottom(context));
    }
    this.details(full, context);
  }
  details(full, { hass, main, plan }) {
    const root = this.element("extra");
    const [tag, title, config, selected] = full ?? [];
    if (!tag || (!config && !plan)) {
      root.replaceChildren();
      root.key = null;
      return;
    }
    const value = {
      view: "full",
      ...(config ?? { entity: main.entities.forecast }),
      ...(selected ? { panel_device_id: selected } : {}),
    };
    const key = JSON.stringify([tag, title, value]);
    if (key !== root.key) {
      root.key = key;
      root.innerHTML = `<details data-view-key="details" class="surface"><summary>${title}</summary></details>`;
      const details = root.firstElementChild;
      details.ontoggle = () => {
        if (
          !details.open ||
          details.childElementCount > 1 ||
          !details.isConnected
        )
          return;
        const card = document.createElement(tag);
        card.setConfig(value);
        details.append(card);
        card.hass = this.context.hass;
      };
    }
    const card = root.querySelector(tag);
    if (card) card.hass = hass;
  }
}
if (!customElements.get("battery-manager-panel"))
  customElements.define("battery-manager-panel", BatteryManagerPanel);
