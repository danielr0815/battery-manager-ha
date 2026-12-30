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
  subscribeInventory,
  PowerReports,
} from "./panel-data.js";
import {
  base,
  deviceRows,
  meterHealth,
  icon,
  chargingTargets,
  powerFlow,
  state,
  translate,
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
    this.clearPage();
    this.put("nav", "");
    this.put("alerts", "");
    this.put("config", "");
    this.put("version", "");
    for (const event of this.pending?.values() ?? []) clearTimeout(event.timer);
    this.pending = new Map();
    this.health = null;
    clearTimeout(this.expiry);
    this.quality = new QualityDisplay();
    this.grid.storages.clear();
    this.grid.views.clear();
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
            this.health = null;
            clearTimeout(this.expiry);
            this.grid.storages.clear();
            this.grid.views.clear();
            this.quality = new QualityDisplay();
          }
          this.inventory = inventory;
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
      navigate(link.getAttribute("href"));
      return;
    }
    if (target.closest("[data-reload]")) location.reload();
    const context = this.context;
    if (!context) return;
    const command = target.closest("[data-command]")?.dataset.command;
    if (command) void execute(context, command, this.go);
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
    };
    this.context = context;
    acknowledge(context);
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
        this.put("top", deviceDetail(context, item));
        if (item.kind === "appliance" && item.details)
          full = [
            "battery-manager-appliances-card",
            t("Programm und Lernverlauf", "Program and learning history"),
            { entry_id: inventory.entry_id, appliance_ids: [id] },
          ];
        else if (item.kind === "cascade" || item.parent)
          full = [CASCADE_CARD_TYPE, t("Kaskadenplanung", "Cascade schedule")];
        else if (item.kind !== "main" && item.kind !== "appliance")
          full = [LOADS_CARD_TYPE, t("Verbrauchsplanung", "Load schedule")];
      } else {
        const removed = section === "item" || section === "removed";
        const filter = removed ? "" : section;
        if (removed && changed) this.query = "";
        const placeholder = t("Gerät suchen", "Find device");
        this.put(
          "top",
          `${removed ? `<p role="status">${section === "item" ? t("Gerät nicht mehr verfügbar", "Device no longer available") : t("Netzladung nicht mehr verfügbar", "Grid charging no longer available")}</p>` : ""}<div class="filters">${deviceFilters(context, filter)}</div>`,
        );
        if (changed) {
          this.element("search").innerHTML =
            `<input type="search" aria-label="${placeholder}" placeholder="${placeholder}" value="${esc(this.query)}">`;
          this.element("search").oninput = (event) => {
            this.query = event.target.value;
            this.render();
          };
        }
        this.put(
          "list",
          `<section class="surface">${deviceList(context, filter, this.query)}</section>`,
        );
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
    const [tag, title, config] = full ?? [];
    if (!tag || (!config && !plan)) {
      root.replaceChildren();
      root.key = null;
      return;
    }
    const value = {
      view: "full",
      ...(config ?? { entity: main.entities.forecast }),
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
