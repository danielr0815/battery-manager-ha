import shared from "./styles/shared.css";
import styles from "./styles/compact.css";
import { replaceCardHTML } from "./dom.js";
import { authorizedHass, navigate, subscribeInventory } from "./panel-data.js";
import { PlanDisplay } from "./plan-state.js";
import { QualityDisplay } from "./quality.js";
import { esc } from "./shared.js";
import { localize } from "./translations.js";
import { compactText, summaryFor, targets } from "./compact-summary.js";
import { planQuery } from "./panel-plan-model.js";

export function validateView(config) {
  if (config?.view != null && !["compact", "full"].includes(config.view))
    throw new Error(compactText(null, "invalid"));
}

export function cardFieldLabel(schema) {
  return schema.name === "view"
    ? compactText(null, "view")
    : localize(null, `field_${schema.name}`);
}

function choices(hass) {
  return ["compact", "full"].map((value) => ({
    value,
    label: compactText(hass, value),
  }));
}

export function viewSchema() {
  return {
    name: "view",
    default: "compact",
    selector: { select: { mode: "dropdown", options: choices(null) } },
  };
}

export function viewEditor(hass, view = "compact") {
  return `<label>${compactText(hass, "view")}<select id="view" data-focus-key="view">${choices(
    hass,
  )
    .map(
      ({ value, label }) =>
        `<option value="${value}" ${value === view ? "selected" : ""}>${label}</option>`,
    )
    .join("")}</select></label>`;
}

// Keep the identity fields themselves. A connection may update its user
// object in place, even when the states and entity registry are unchanged.
export function sessionChanged(card, hass) {
  const previous = card._session;
  const { connection, user } = hass;
  if (
    previous &&
    previous.connection === connection &&
    previous.id === user?.id &&
    previous.admin === user?.is_admin
  )
    return false;
  card._session = { connection, id: user?.id, admin: user?.is_admin };
  return Boolean(previous);
}

export function usesInventory(hass) {
  return (
    hass?.connection?.subscribeMessage && !("batteryManagerInventory" in hass)
  );
}

// HA can assign hass before setConfig, and an editor can switch the same
// element between views. Only the active view should observe or fetch data.
export function withCardView(FullCard, kind) {
  return class extends FullCard {
    setConfig(config) {
      validateView(config);
      const full = config?.view === "full";
      const changed = this._full !== full;
      if (changed && this._full) {
        if (this._mounted) super.disconnectedCallback();
        this._closeFull();
      }
      this._full = full;
      // Preserve each type's YAML validation, defaults and ID normalisation.
      super.setConfig(config);
      if (changed) {
        this._compact?.close();
        this._compact = full ? null : new CompactView(this, kind);
        if (this._mounted && full) super.connectedCallback();
      }
      if (!full) this._compact.configure(this._config);
      if (this._latest && (changed || !full)) this.hass = this._latest;
    }

    _render() {
      if (this._full !== false) super._render();
    }

    _clearView() {
      this._clearSession?.();
      this._cancelPendingFrame?.();
      this._filters?.clear();
      this._selectedTime = null;
      this._quality = new QualityDisplay();
      if (this._planDisplay) this._planDisplay = new PlanDisplay();
      this._lastState = null;
      this._lastPresenceState = undefined;
      this._hass = undefined;
      this.shadowRoot.innerHTML = "";
    }

    _closeFull() {
      this._unsubscribeFull?.();
      this._unsubscribeFull = undefined;
      if (this._latest) this._gridCharge?.update(this._latest, []);
      this._inventory = undefined;
      this._clearView();
    }

    _applyFull(value) {
      // The panel has already scoped its state. Standalone HA cards share
      // an inventory subscription, including before the first plan exists.
      if (!usesInventory(value)) {
        super.hass = value;
        return;
      }
      if (!this._mounted) return;
      this._unsubscribeFull ??= subscribeInventory(
        value,
        (inventory) => {
          this._inventory = inventory;
          if (!inventory) this._clearView();
          super.hass = authorizedHass(this._latest, inventory);
        },
        () => {
          this._inventory = undefined;
          this._clearView();
        },
      );
      if (this._inventory) super.hass = authorizedHass(value, this._inventory);
    }

    set hass(value) {
      if (sessionChanged(this, value)) {
        this._compact?.close();
        this._closeFull();
        this._views?.clear();
        this._cursorTime = null;
        if (kind === "consumption") this._view = "end";
      }
      this._latest = value;
      if (this._full) this._applyFull(value);
      else if (this._mounted) this._compact?.update(value);
    }

    connectedCallback() {
      this._mounted = true;
      if (this._full) {
        super.connectedCallback();
        if (this._latest && !this._hass) this._applyFull(this._latest);
      } else if (this._latest) this._compact?.update(this._latest);
    }

    disconnectedCallback() {
      this._mounted = false;
      if (this._full) {
        super.disconnectedCallback();
        this._closeFull();
      } else this._compact?.close();
    }

    getCardSize() {
      return this._full ? super.getCardSize() : 3;
    }

    getGridOptions() {
      return this._full
        ? super.getGridOptions()
        : { rows: "auto", columns: 6, min_rows: 2, min_columns: 3 };
    }
  };
}

class CompactView {
  constructor(card, kind) {
    this.card = card;
    this.kind = kind;
  }

  configure(config) {
    this.config = config;
    this.quality = new QualityDisplay();
    this.previous = null;
    this.request = null;
  }

  close() {
    this.unsubscribe?.();
    this.unsubscribe = null;
    this.inventory = null;
    this.error = null;
    this.previous = null;
    this.request = null;
    this.quality = new QualityDisplay();
    this.hass = null;
  }

  update(hass) {
    this.hass = hass;
    const publish = (inventory, error) => {
      this.inventory = inventory;
      this.error = error;
      this.quality = new QualityDisplay();
      this.previous = null;
      this.request = null;
      this.render();
    };
    this.unsubscribe ??= subscribeInventory(hass, publish, () => publish(null));
    this.render();
  }

  // An idle status may survive a plan change. Require a matching snapshot
  // requested after that change, even for an A → B → A revision sequence.
  refreshAdvice(devices, valid) {
    const { hass, inventory, quality } = this;
    const candidates = valid
      ? devices.flatMap((d) => {
          const state = hass.states?.[d.entities?.status];
          const attrs = state?.attributes;
          return d.details &&
            state?.state === "idle" &&
            attrs?.entry_id === inventory.entry_id &&
            attrs.appliance_id === d.id &&
            attrs.revision != null &&
            attrs.recommendation?.allowed === true
            ? [[d.id, attrs.revision]]
            : [];
        })
      : [];
    const key = JSON.stringify([quality.publication, candidates]);
    if (this.request?.key === key) return;
    const request = { key };
    this.request = request;
    if (!candidates.length) return;
    const revisions = new Map(candidates);
    hass
      .callWS({
        type: "battery_manager/appliances",
        entry_id: inventory.entry_id,
        appliance_ids: [...revisions.keys()],
      })
      .then((result) => {
        if (
          this.request !== request ||
          result?.entry_id !== inventory.entry_id ||
          !Array.isArray(result.appliances)
        )
          return;
        request.advice = new Set(
          result.appliances
            .filter(
              (row) =>
                row?.status === "idle" &&
                row.recommendation?.allowed === true &&
                revisions.has(row.id) &&
                revisions.get(row.id) === row.revision,
            )
            .map((row) => row.id),
        );
        this.previous = null;
        this.render();
      })
      .catch(() => {
        /* Keep observations visible, withhold unverified advice. */
      });
  }

  render() {
    const { card, kind, config, inventory, error, quality } = this;
    if (!this.hass) return;
    const hass = authorizedHass(this.hass, inventory);
    const main = inventory?.devices.find((device) => device.kind === "main");
    const roles = main?.entities ?? {};
    const planId = roles.forecast;
    const plan = planId && hass.states?.[planId];
    const mismatch =
      (kind === "appliances" &&
        config.entry_id &&
        config.entry_id !== inventory?.entry_id) ||
      (config.entity && config.entity !== planId) ||
      (plan?.attributes?.quality_entry_id &&
        plan.attributes.quality_entry_id !== inventory?.entry_id);
    // Compare only known roles. A publication from an unrelated entity must
    // neither redraw the card nor scan the HA state or registry collections.
    const devices = inventory
      ? targets(kind, inventory.devices, config.appliance_ids)
      : [];
    const watched = kind === "forecast" ? (inventory?.devices ?? []) : devices;
    const input = [
      inventory,
      error,
      hass.language,
      hass.config?.time_zone,
      plan,
      mismatch,
      hass.states?.[roles.soc],
      hass.states?.[roles.quality],
      hass.states?.[roles.planning],
      hass.states?.[roles.presence],
      ...watched.flatMap((device) =>
        Object.values(device.entities ?? {}).map((id) => hass.states?.[id]),
      ),
    ];
    quality.read(hass, plan, planId);
    if (
      !quality.changed &&
      this.previous?.length === input.length &&
      input.every((value, i) => value === this.previous[i])
    )
      return;
    this.previous = input;
    if (kind === "appliances")
      this.refreshAdvice(devices, plan && !mismatch && !quality.invalid);
    const t = (key) => compactText(hass, key);
    const title = config.title ?? t(kind);
    const summary =
      !inventory || mismatch
        ? {
            value: "—",
            lines: [t(error || inventory ? "unavailable" : "loading")],
          }
        : summaryFor({
            kind,
            hass,
            inventory,
            config,
            quality,
            plan,
            devices,
            roles,
            advice: this.request?.advice,
          });
    const path = {
      forecast: "/plan",
      consumption: "/plan/consumption",
      loads: "/devices/loads",
      cascade: "/devices/cascades",
      appliances:
        config.appliance_ids?.length === 1 && !mismatch
          ? `/devices/item/${encodeURIComponent(config.appliance_ids[0])}`
          : "/devices/appliances",
    }[kind];
    const href = `/battery-manager${path}${planQuery(null, summary.window)}`;
    replaceCardHTML(
      card,
      `<style>${shared}\n${styles}</style><ha-card>
      <a data-compact="${kind}" data-focus-key="compact" href="${esc(href)}">
        <div class="compact-title"><strong>${esc(title)}</strong><span aria-hidden="true">›</span></div>
        <div class="compact-main"><span>${esc(summary.value)}</span>${summary.chart ?? ""}</div>
        ${summary.lines.map((line) => `<div class="muted">${esc(line)}</div>`).join("")}
        ${summary.warning ? `<div class="warning" role="status">${esc(summary.warning)}</div>` : ""}
      </a></ha-card>`,
    );
    card.shadowRoot
      .querySelector?.("a[data-compact]")
      ?.addEventListener("click", (event) => {
        if (
          event.defaultPrevented ||
          event.button ||
          event.ctrlKey ||
          event.shiftKey ||
          event.altKey ||
          event.metaKey
        )
          return;
        event.preventDefault();
        navigate(href);
      });
  }
}
