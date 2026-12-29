import {
  sessionChanged,
  usesInventory,
  withCardView,
  viewEditor,
  validateView,
} from "./compact.js";
import { subscribeInventory } from "./panel-data.js";
import { quantity } from "./presentation.js";
import { programLabel } from "./program-label.js";
import { esc, num, DOCS_URL } from "./shared.js";
import { dateTimeFormat } from "./time.js";
import { replaceCardHTML } from "./dom.js";
import { applianceText } from "./appliances-translations.js";
import { claimsPlan, QualityDisplay, qualityEntityEntry } from "./quality.js";
import { localize } from "./translations.js";

export const APPLIANCES_CARD_TYPE = "battery-manager-appliances-card";
const EDITOR_TYPE = `${APPLIANCES_CARD_TYPE}-editor`;
const WS_TYPE = "battery_manager/appliances";
const denied = (error) =>
  ["unauthorized", "not_loaded", "not_found", "forbidden"].includes(
    error?.code,
  );

// Bound rendering of diagnostic collections without creating any inferred data.
const MAX_ITEMS = 100;
const list = (value) =>
  Array.isArray(value)
    ? value
        .filter((item) => item && typeof item === "object")
        .slice(0, MAX_ITEMS)
    : [];
import { applianceStyle as STYLE } from "./styles.js";

function configValue(config) {
  validateView(config);
  if (
    !config ||
    typeof config !== "object" ||
    (config.entry_id != null && typeof config.entry_id !== "string") ||
    (config.title != null && typeof config.title !== "string") ||
    (config.appliance_ids != null &&
      (!Array.isArray(config.appliance_ids) ||
        config.appliance_ids.some((id) => typeof id !== "string")))
  ) {
    throw new Error(`${APPLIANCES_CARD_TYPE}: invalid configuration`);
  }
  const result = { ...config, entry_id: config.entry_id || "" };
  if (config.appliance_ids?.length)
    result.appliance_ids = [...new Set(config.appliance_ids)];
  else delete result.appliance_ids;
  return result;
}

export class BatteryManagerAppliancesCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._connected = false;
    this._generation = 0;
    this._inFlight = false;
    this._pending = false;
    this._scheduled = false;
    this._payload = null;
    this._error = false;
    this._quality = new QualityDisplay();
  }
  connectedCallback() {
    this._connected = true;
    this._refresh();
  }
  disconnectedCallback() {
    this._connected = false;
  }
  _clearSession() {
    this._watched = undefined;
    this._qualityCandidates = undefined;
    this._signal = undefined;
    this._generation++;
    this._payload = null;
    this._recommendationsCurrent = false;
    this._inFlight = false;
    this._pending = false;
    this._error = false;
  }
  setConfig(config) {
    this._config = configValue(config);
    this._generation++;
    this._payload = null;
    this._error = false;
    this._signal = undefined;
    this._quality = new QualityDisplay();
    this._recommendationsCurrent = false;
    this._watched = undefined;
    this._qualityCandidates = undefined;
    this._discoverUnregisteredQuality = false;
    this._readQuality();
    this._render();
    this._refresh();
  }
  set hass(hass) {
    const presentationChanged =
      hass.language !== this._hass?.language ||
      hass.config?.time_zone !== this._hass?.config?.time_zone;
    this._hass = hass;
    const states = hass.states ?? {};
    const ids = this._config?.appliance_ids;
    const matches = (id) => {
      const attrs = states[id]?.attributes;
      return (
        attrs?.entry_id === this._config?.entry_id &&
        attrs?.appliance_id &&
        (!ids || ids.includes(attrs.appliance_id))
      );
    };
    // The entity registry can arrive before an entity publishes its first
    // state. Remember those candidates, too, including during an HA reload.
    // Without a registry there is no addition signal. Inspect the snapshot
    // instead, including in-place additions in legacy dashboard adapters.
    if (
      !this._watched ||
      !hass.entities ||
      hass.entities !== this._registry ||
      hass.devices !== this._registryDevices
    ) {
      this._registry = hass.entities;
      this._registryDevices = hass.devices;
      const stateIds = Object.keys(states);
      const candidates = new Set(stateIds.filter(matches));
      const quality = new Set(
        stateIds.filter((id) => {
          const { state, attributes } = states[id] ?? {};
          const registered = hass.entities?.[id];
          // A state that precedes its registry entry may still be a
          // placeholder. Keep its ID so added plan attributes are seen.
          if (
            hass.entities &&
            !registered &&
            id.startsWith("sensor.") &&
            (state === "unavailable" || state === "unknown")
          )
            return true;
          return claimsPlan(hass, id, attributes, this._config?.entry_id);
        }),
      );
      let hasEntry = false;
      let hasUnassignedSensor = false;
      for (const [id, entry] of Object.entries(hass.entities || {})) {
        if (!id.startsWith("sensor.") || entry?.platform !== "battery_manager")
          continue;
        const assigned = qualityEntityEntry(hass, id);
        const unassigned = !assigned.entryId || assigned.blocked;
        const belongs = assigned.entryId === this._config?.entry_id;
        if (unassigned) hasUnassignedSensor = true;
        else if (belongs) hasEntry = true;
        // Published ownership can change without a new registry snapshot.
        // Index every integration sensor for plan claims, but keep the
        // device refresh signal and incomplete-registry detection scoped.
        quality.add(id);
        if (unassigned || belongs) candidates.add(id);
      }
      this._watched = [...candidates].sort();
      this._qualityCandidates = [...quality];
      // Older display registries omit entry IDs. A state can then arrive
      // without a matching registry record or any earlier state under its ID.
      this._discoverUnregisteredQuality =
        Boolean(hass.entities) && (!hasEntry || hasUnassignedSensor);
    }
    const { validityChanged, planChanged } = this._readQuality();
    const signal = this._watched
      .filter(matches)
      .map((id) => [
        id,
        states[id].attributes.appliance_id,
        states[id].attributes.revision,
        states[id].state,
      ]);
    const signalChanged =
      planChanged ||
      signal.length !== this._signal?.length ||
      signal.some((row, i) =>
        row.some((value, j) => value !== this._signal[i][j]),
      );
    if (signalChanged) {
      this._signal = signal;
      this._recommendationsCurrent = false;
      // A backend reload can repeat an old revision signal (A → B → A).
      // Invalidate by publication identity, rather than numerical revision.
      this._generation++;
      this._refresh();
    }
    if (
      presentationChanged ||
      validityChanged ||
      planChanged ||
      (this._payload && signalChanged)
    )
      this._render();
    else this._quality.update(this);
  }
  _readQuality() {
    const previousPublication = this._quality.publication;
    const previousSource = this._quality.applianceSourceId;
    const source = this._quality.applianceSource(
      this._hass,
      this._config?.entry_id,
      this._qualityCandidates,
      this._discoverUnregisteredQuality,
    );
    const validityChanged = this._quality.read(this._hass, source);
    const planChanged =
      this._quality.applianceSourceId &&
      (validityChanged ||
        this._quality.publication !== previousPublication ||
        this._quality.applianceSourceId !== previousSource);
    if (planChanged) this._recommendationsCurrent = false;
    return { validityChanged, planChanged };
  }
  getCardSize() {
    return 4;
  }
  getGridOptions() {
    return { rows: 4, columns: 12, min_rows: 2, min_columns: 6 };
  }
  static getConfigElement() {
    return document.createElement(EDITOR_TYPE);
  }
  static getStubConfig(hass) {
    const state = Object.values(hass?.states || {}).find(
      (item) => item.attributes?.appliance_id && item.attributes?.entry_id,
    );
    return { entry_id: state?.attributes.entry_id || "" };
  }
  _refresh() {
    if (!this._connected || !this._hass?.callWS || !this._config?.entry_id)
      return;
    if ("batteryManagerInventory" in this._hass) {
      const inventory = this._hass.batteryManagerInventory;
      const allowed = inventory?.devices.filter(
        (device) => device.kind === "appliance" && device.details,
      );
      if (
        inventory?.entry_id !== this._config.entry_id ||
        this._config.appliance_ids?.some(
          (id) => !allowed.some((device) => device.id === id),
        ) ||
        (!allowed.length && !this._hass.user?.is_admin)
      ) {
        this._payload = null;
        this._error = true;
        this._render();
        return;
      }
    }
    if (this._inFlight) {
      this._pending = true;
      return;
    }
    if (this._scheduled) return;
    this._scheduled = true;
    // HA may publish several compact status entities in one turn. One request
    // captures that publication; an in-flight request gets at most one successor.
    Promise.resolve().then(() => {
      this._scheduled = false;
      if (this._connected && this._config?.entry_id && this._hass?.callWS)
        return this._fetch();
    });
  }
  async _fetch() {
    this._pending = false;
    const { validityChanged, planChanged } = this._readQuality();
    if (validityChanged || planChanged) this._render();
    const generation = this._generation;
    const signal = this._signal;
    const request = { type: WS_TYPE, entry_id: this._config.entry_id };
    this._inFlight = request;
    if (this._config.appliance_ids)
      request.appliance_ids = this._config.appliance_ids;
    try {
      const value = await this._hass.callWS(request);
      if (
        value?.entry_id !== request.entry_id ||
        !Array.isArray(value.appliances) ||
        num(value.revision) === undefined
      )
        throw new Error("Invalid appliance response");
      if (!this._acceptsResponse(generation, signal)) return;
      // Revisions restart when an integration entry reloads. Request identity
      // and the captured sensor signal, rather than numerical ordering across
      // process lifetimes, decide whether a response still belongs here.
      this._payload = value;
      this._recommendationsCurrent = !this._quality.invalid;
      this._error = false;
      this._render();
    } catch (error) {
      if (this._inFlight === request && denied(error)) {
        this._payload = null;
        this._recommendationsCurrent = false;
        this._error = true;
        this._render();
      } else if (this._acceptsResponse(generation, signal)) {
        this._error = true;
        this._render();
      }
    } finally {
      if (this._inFlight === request) {
        this._inFlight = false;
        if (this._pending) this._refresh();
      }
    }
  }
  _acceptsResponse(generation, signal) {
    if (
      !this._connected ||
      generation !== this._generation ||
      signal !== this._signal
    )
      return false;
    // A snapshot can acquire its first plan while the request is in flight.
    // Bind the response to the source before rendering or accepting its advice.
    if (!this._readQuality().planChanged) return true;
    this._generation++;
    this._refresh();
    this._render();
    return false;
  }
  _t(key) {
    return applianceText(this._hass, key);
  }
  _number(value, unit = "", digits = 1) {
    return quantity(this._hass, value, unit, digits);
  }
  _time(value) {
    if (typeof value !== "string" || !value) return "—";
    const timestamp = Date.parse(value);
    return Number.isFinite(timestamp)
      ? dateTimeFormat(this._hass, {
          dateStyle: "short",
          timeStyle: "short",
        }).format(timestamp)
      : "—";
  }
  _metric(label, value, source) {
    return `<div class="metric"><span>${esc(this._t(label))}</span><strong>${esc(value)}</strong>${source ? `<small class="source">${esc(this._t(source))}</small>` : ""}</div>`;
  }
  _reasons(value) {
    return Array.isArray(value) && value.length
      ? `<ul>${value
          .slice(0, MAX_ITEMS)
          .map((reason) => `<li>${esc(this._t(reason))}</li>`)
          .join("")}</ul>`
      : "";
  }
  _details(id, label, body) {
    return `<details data-view-key="${esc(id)}"><summary>${esc(this._t(label))}</summary>${body}</details>`;
  }
  _profile(profile, device = false) {
    const count = num(profile.count) ?? 0;
    const statisticalLabel =
      count === 1 ? "single" : count > 1 ? "median" : "no_data";
    const range = (low, high, unit, factor = 1) =>
      num(low) !== undefined && num(high) !== undefined
        ? `${this._number(num(low) * factor, unit)} – ${this._number(num(high) * factor, unit)}`
        : "—";
    return `<div class="profile"><h4>${esc(device ? this._t("device_profile") : programLabel(profile.program, this._hass?.language) || this._t("unassigned"))}${profile.selected ? ` · ${esc(this._t("selected_profile"))}` : ""}</h4>
      <p class="muted">${esc(this._t(statisticalLabel))} · ${esc(this._t("samples"))}: ${esc(this._number(count, "", 0))}</p>
      <div class="metrics">${this._metric("energy", this._number(profile.energy_wh, "Wh"))}${device ? "" : this._metric("duration", num(profile.duration_h) === undefined ? "—" : this._number(num(profile.duration_h) * 60, "min"))}</div>
      <p class="muted">${esc(this._t("observed_range"))} · ${esc(this._t("energy"))}: ${esc(range(profile.energy_min_wh, profile.energy_max_wh, "Wh"))}${device ? "" : ` · ${esc(this._t("duration"))}: ${esc(range(profile.duration_min_h, profile.duration_max_h, "min", 60))}`}</p>
      <p class="muted">${esc(this._t("last_learned"))}: ${esc(this._time(profile.last_learned_at))}</p></div>`;
  }
  _history(appliance) {
    const rows = list(appliance.learning?.history);
    if (!rows.length)
      return `<p class="muted">${esc(this._t("no_history"))}</p>`;
    return `<div class="table-scroll" data-scroll-key="history-${esc(appliance.id)}"><table><thead><tr>${["program", "started_at", "ended_at", "duration", "energy", "learning"].map((key) => `<th scope="col">${esc(this._t(key))}</th>`).join("")}</tr></thead><tbody>${rows.map((row) => `<tr><td>${esc(programLabel(row.program, this._hass?.language) || this._t("unassigned"))}</td><td>${esc(this._time(row.started_at))}</td><td>${esc(this._time(row.ended_at))}</td><td>${esc(num(row.duration_h) === undefined ? "—" : this._number(num(row.duration_h) * 60, "min"))}</td><td>${esc(this._number(row.energy_wh, "Wh"))}<br><span class="muted">${esc(this._t(row.measurement_source || "none"))}</span></td><td>${esc(this._t(row.accepted ? "accepted" : "rejected"))}<br>${esc(this._t(row.complete ? "complete" : "incomplete"))}${this._reasons(row.reasons)}${this._reasons(row.warnings)}</td></tr>`).join("")}</tbody></table></div>`;
  }
  _sources(appliance) {
    const rows = list(appliance.sources);
    if (!rows.length)
      return `<p class="muted">${esc(this._t("no_sources"))}</p>`;
    return `<div class="table-scroll" data-scroll-key="sources-${esc(appliance.id)}"><table><thead><tr>${["source", "available", "last_reported"].map((key) => `<th scope="col">${esc(this._t(key))}</th>`).join("")}</tr></thead><tbody>${rows
      .map((row) => {
        const configured =
          typeof row.entity_id === "string" && row.entity_id.length > 0;
        const entity = configured
          ? `<button class="entity" data-entity-id="${esc(row.entity_id)}" data-focus-key="entity-${esc(appliance.id)}-${esc(row.kind)}" title="${esc(this._t("open_entity"))}">${esc(row.entity_id)}</button>`
          : esc(this._t("not_configured"));
        const status = !configured
          ? this._t("not_configured")
          : row.status
            ? localize(this._hass, `source_status_${row.status}`)
            : this._t(row.available ? "available" : "unavailable");
        const value =
          row.value != null
            ? `${typeof row.value === "number" ? this._number(row.value, row.unit || "") : row.value}`
            : (row.state ?? "—");
        return `<tr><td>${esc(this._t(row.kind || "unknown"))}<br>${entity}</td><td>${esc(status)}<br>${esc(value)}</td><td>${esc(this._time(row.reported_at ?? row.last_reported))}</td></tr>`;
      })
      .join("")}</tbody></table></div>`;
  }
  _appliance(appliance) {
    const observation = appliance.observation || {};
    const planning = appliance.planning || {};
    const learning = appliance.learning || {};
    // Only the compact status entity carries a revision. Other entities
    // with the same appliance ID report energy, program or time values.
    const live = this._signal?.find(
      ([, id, revision]) => id === appliance.id && revision != null,
    );
    const recommendation =
      (!this._quality.invalid &&
        this._recommendationsCurrent &&
        appliance.status === "idle" &&
        (!live || (live[3] === "idle" && live[2] === appliance.revision)) &&
        appliance.recommendation) ||
      {};
    const profiles = list(learning.profiles);
    const reported = live?.[3] ?? appliance.status;
    const status = [
      "idle",
      "running",
      "paused",
      "supply_off",
      "finished",
      "error",
      "unknown",
    ].includes(reported)
      ? reported
      : "unknown";
    const profileBody = `${learning.device_profile && typeof learning.device_profile === "object" ? this._profile(learning.device_profile, true) : ""}${profiles.map((profile) => this._profile(profile)).join("")}`;
    return `<section class="appliance" data-view-key="appliance-${esc(appliance.id)}"><div class="heading"><h3>${esc(appliance.name || appliance.id)}</h3><span class="status">${esc(this._t(status === "error" ? "device_error" : status))}</span></div>
      <p>${esc(this._t(appliance.program_source === "selected" ? "selected" : appliance.program_source === "active" ? "active" : "program"))}: ${esc(programLabel(appliance.program, this._hass?.language) || "—")}</p>
      ${status === "idle" ? `<p>${esc(this._t(recommendation.allowed === true ? "recommendation_yes" : recommendation.allowed === false ? "recommendation_no" : "recommendation_unknown"))}</p>${this._reasons(recommendation.reasons)}` : ""}
      ${status !== "idle" || [observation.power_w, observation.remaining_minutes, observation.expected_end, observation.cycle_energy_wh].some((v) => v != null) ? `<div class="metrics">${this._metric("remaining", this._number(observation.remaining_minutes, "min"), observation.remaining_source)}${this._metric("expected_end", this._time(observation.expected_end))}${this._metric("power", this._number(observation.power_w, "W"))}${this._metric("cycle_energy", this._number(observation.cycle_energy_wh, "Wh"), observation.energy_source)}</div>` : ""}
      ${observation.started_at ? `<p class="muted">${esc(this._t("started_at"))}: ${esc(this._time(observation.started_at))} · ${esc(this._t(observation.complete ? "complete" : "incomplete"))}</p>` : ""}
      ${this._details(`planning-${appliance.id}`, "planning", `<div class="metrics">${this._metric("planned_energy", this._number(planning.energy_wh, "Wh"), planning.energy_source)}${this._metric("planned_duration", this._number(planning.duration_minutes, "min"), planning.duration_source)}</div>`)}
      ${this._details(`profiles-${appliance.id}`, "profiles", `<p class="muted">${esc(this._t("learning"))}: ${esc(this._t(learning.status || "unknown"))} · ${esc(this._t("samples"))}: ${esc(this._number(learning.sample_count, "", 0))} · ${esc(this._t("last_learned"))}: ${esc(this._time(learning.last_learned_at))}</p>${this._reasons(learning.reasons)}${this._reasons(learning.warnings)}${profileBody || `<p class="muted">${esc(this._t("no_profiles"))}</p>`}<p class="muted">${esc(this._t("profile_note"))}</p>`)}
      ${this._details(`history-${appliance.id}`, "history", this._history(appliance))}
      ${this._details(`sources-${appliance.id}`, "sources", this._sources(appliance))}</section>`;
  }
  _render() {
    if (!this._config) return;
    const appliances = list(this._payload?.appliances).filter(
      (item) =>
        typeof item.id === "string" &&
        (!this._config.appliance_ids ||
          this._config.appliance_ids.includes(item.id)),
    );
    let body = appliances
      .map((appliance) => this._appliance(appliance))
      .join("");
    if (!body)
      body = `<p class="muted">${esc(this._t(!this._config.entry_id ? "choose" : this._payload ? "empty" : this._error ? "no_data" : "loading"))}</p>`;
    replaceCardHTML(
      this,
      `${STYLE}<ha-card><div class="wrap"><h2>${esc(this._config.title ?? this._t("title"))}</h2>${this._quality.markup(this._hass)}${this._error ? `<p class="warning" role="status">${esc(this._t("error"))}${this._payload ? ` ${esc(this._t("stale"))}` : ""}</p><button data-focus-key="retry" id="retry">${esc(this._t("retry"))}</button>` : ""}${body}</div></ha-card>`,
    );
    this._quality.bind(this);
    this.shadowRoot
      .getElementById("retry")
      ?.addEventListener("click", () => this._refresh());
    for (const button of this.shadowRoot.querySelectorAll("[data-entity-id]"))
      button.addEventListener("click", () =>
        this.dispatchEvent(
          new CustomEvent("hass-more-info", {
            detail: { entityId: button.dataset.entityId },
            bubbles: true,
            composed: true,
          }),
        ),
      );
  }
}

export class BatteryManagerAppliancesEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._generation = 0;
    this._entries = [];
    this._devices = [];
    this._connected = false;
  }
  connectedCallback() {
    this._connected = true;
    this._watch();
  }
  disconnectedCallback() {
    this._connected = false;
    this._close();
  }
  _close() {
    this._unwatch?.();
    this._unwatch = undefined;
    this._invalidateAccess();
  }
  _invalidateAccess() {
    this._generation++;
    this._loadingKey = undefined;
    this._loadedKey = undefined;
    this._devices = [];
    this._entries = [];
    this._error = false;
    this._granted = false;
    this._render();
  }
  _watch() {
    if (!this._connected || !this._hass) return;
    if (usesInventory(this._hass)) {
      this._unwatch ??= subscribeInventory(
        this._hass,
        (inventory) => {
          if (inventory) {
            this._granted = true;
            this._load();
          } else {
            this._invalidateAccess();
            this._error = true;
            this._render();
          }
        },
        () => this._invalidateAccess(),
      );
    }
    this._load();
  }
  setConfig(config) {
    this._config = configValue(config);
    this._generation++;
    this._loadingKey = undefined;
    this._loadedKey = undefined;
    this._render();
    this._load();
  }
  set hass(hass) {
    const changed = this._hass?.language !== hass.language;
    this._hass = hass;
    if (sessionChanged(this, hass)) this._close();
    if (changed) this._render();
    this._watch();
  }
  async _load() {
    if (!this._connected || !this._config || !this._hass?.callWS) return;
    if (usesInventory(this._hass) && !this._granted) return;
    const key = this._config.entry_id;
    if (key === this._loadedKey || key === this._loadingKey) return;
    const generation = ++this._generation;
    this._loadingKey = key;
    try {
      const [entries, devices] = await Promise.all([
        this._hass.callWS({ type: WS_TYPE }),
        key
          ? this._hass.callWS({ type: WS_TYPE, entry_id: key })
          : Promise.resolve({ appliances: [] }),
      ]);
      if (!this._connected || generation !== this._generation) return;
      this._entries = list(entries?.entries);
      this._devices = list(devices?.appliances);
      this._loadedKey = key;
      this._error = false;
    } catch (error) {
      if (!this._connected || generation !== this._generation) return;
      if (denied(error)) {
        this._entries = [];
        this._devices = [];
      }
      this._error = true;
    } finally {
      if (this._connected && generation === this._generation) {
        this._loadingKey = undefined;
        this._render();
      }
    }
  }
  _emit() {
    this.dispatchEvent(
      new CustomEvent("config-changed", {
        detail: {
          config: { type: `custom:${APPLIANCES_CARD_TYPE}`, ...this._config },
        },
        bubbles: true,
        composed: true,
      }),
    );
  }
  _render() {
    if (!this._config) return;
    const t = (key) => applianceText(this._hass, key);
    const entries = [...this._entries];
    if (
      this._config.entry_id &&
      !entries.some((entry) => entry.entry_id === this._config.entry_id)
    )
      entries.push({
        entry_id: this._config.entry_id,
        title: this._config.entry_id,
      });
    const devices = [...this._devices];
    for (const id of this._config.appliance_ids || [])
      if (!devices.some((device) => device.id === id))
        devices.push({ id, name: id });
    replaceCardHTML(
      this,
      `${STYLE}<div class="editor">${viewEditor(this._hass, this._config.view)}<label>${esc(t("entry"))}<select id="entry" data-focus-key="entry"><option value="">—</option>${entries.map((entry) => `<option value="${esc(entry.entry_id)}"${entry.entry_id === this._config.entry_id ? " selected" : ""}>${esc(entry.title)}</option>`).join("")}</select></label><label>${esc(t("devices"))}<select id="devices" data-focus-key="devices" multiple>${devices.map((device) => `<option value="${esc(device.id)}"${this._config.appliance_ids?.includes(device.id) ? " selected" : ""}>${esc(device.name)}</option>`).join("")}</select><small>${esc(t("all"))}</small></label><label>${esc(t("card_title"))}<input id="title" data-focus-key="title" value="${esc(this._config.title || "")}"></label>${this._error ? `<p class="warning">${esc(t("error"))}</p><button id="retry" data-focus-key="retry">${esc(t("retry"))}</button>` : ""}</div>`,
    );
    this.shadowRoot
      .getElementById("view")
      ?.addEventListener("change", (event) => {
        this._config.view = event.target.value;
        this._emit();
      });
    this.shadowRoot
      .getElementById("entry")
      ?.addEventListener("change", (event) => {
        this._config.entry_id = event.target.value;
        this._generation++;
        this._loadingKey = undefined;
        this._loadedKey = undefined;
        this._error = false;
        delete this._config.appliance_ids;
        this._devices = [];
        this._emit();
        this._render();
        this._load();
      });
    this.shadowRoot
      .getElementById("devices")
      ?.addEventListener("change", (event) => {
        const ids = [...event.target.selectedOptions].map(
          (option) => option.value,
        );
        if (ids.length) this._config.appliance_ids = ids;
        else delete this._config.appliance_ids;
        this._emit();
      });
    this.shadowRoot
      .getElementById("title")
      ?.addEventListener("input", (event) => {
        this._config.title = event.target.value;
        this._emit();
      });
    this.shadowRoot
      .getElementById("retry")
      ?.addEventListener("click", () => this._load());
  }
}

if (!customElements.get(APPLIANCES_CARD_TYPE)) {
  customElements.define(
    APPLIANCES_CARD_TYPE,
    withCardView(BatteryManagerAppliancesCard, "appliances"),
  );
  customElements.define(EDITOR_TYPE, BatteryManagerAppliancesEditor);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: APPLIANCES_CARD_TYPE,
    get name() {
      return `Battery Manager · ${applianceText(null, "title")}`;
    },
    get description() {
      return applianceText(null, "description");
    },
    preview: true,
    documentationURL: DOCS_URL,
  });
}
