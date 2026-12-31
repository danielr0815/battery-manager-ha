import { updateDisclosure } from "./dom.js";
import { chargingTargets, deviceRows } from "./panel-model.js";
import {
  existingGridChargeTime,
  gridChargeTimeOptions,
} from "./grid-charge-time.js";
import { gridChargeText } from "./grid-charge-translations.js";
import {
  gridChargeLive,
  gridChargePlan,
  gridChargeStatus,
  gridChargeTargetLimit,
} from "./grid-charge-view.js";
import { esc } from "./shared.js";

const keyOf = ({ entry_id, storage_id }) =>
  JSON.stringify([entry_id, storage_id]);
const zone = (hass) => hass?.config?.time_zone || "UTC";

export function gridChargeStorages(hass, kind) {
  if (hass?.batteryManagerInventory) {
    const rows = deviceRows(hass, hass.batteryManagerInventory);
    return chargingTargets({ hass, rows }).filter(
      (storage) => !kind || kind === storage.kind,
    );
  }
  return Object.values(hass?.states ?? {})
    .filter((state) => state?.state !== "unavailable")
    .map((state) => state?.attributes?.grid_charge)
    .filter(
      (storage) =>
        storage?.entry_id &&
        storage.storage_id &&
        ["main", "load", "cascade"].includes(storage.kind) &&
        (!kind || storage.kind === kind),
    )
    .sort((a, b) => Number(b.kind === "main") - Number(a.kind === "main"));
}

export function newGridChargeDraft(hass, storage, now = Date.now()) {
  const boundaries = storage.active
    ? { start: storage.start, end: storage.end }
    : {
        start: new Date(now).toISOString(),
        end: new Date(now + 24 * 60 * 60 * 1000).toISOString(),
      };
  const start = existingGridChargeTime(hass, boundaries.start);
  const end = existingGridChargeTime(hass, boundaries.end);
  return {
    active: storage.active,
    timezone: zone(hass),
    target:
      (storage.active ? storage.target_soc : null) ?? storage.max_soc ?? "",
    timing: start.local && end.local ? "window" : "now",
    boundaries,
    start: start.local,
    end: end.local,
    startOccurrence: start.occurrence,
    endOccurrence: end.occurrence,
    optimize: storage.active === true && storage.optimize === true,
  };
}

function resolveTime(hass, draft, field) {
  const options = gridChargeTimeOptions(hass, draft[field]);
  if (!options.length) return { error: "error_gap" };
  const occurrence = draft[`${field}Occurrence`];
  const selected =
    options.length === 1
      ? options[0]
      : options.find(({ index }) => index === occurrence);
  if (!selected) return { error: "error_fold" };
  const original = draft.boundaries[field];
  const old = existingGridChargeTime(hass, original);
  // Keep the exact instant captured at opening when the wall time and
  // occurrence still match, including seconds hidden by the editor.
  return {
    value:
      old.local === draft[field] && old.occurrence === selected.index
        ? original
        : selected.value,
  };
}

export function gridChargePayload(hass, draft, storage) {
  if (draft.active !== storage.active || draft.timezone !== zone(hass))
    return { error: "error_changed" };
  const target = Number(draft.target);
  if (
    !draft.target ||
    !Number.isFinite(target) ||
    target <= 0 ||
    target > gridChargeTargetLimit(storage)
  )
    return { error: "error_soc" };
  const data = {
    target_soc: target,
    optimize: draft.timing === "window" && draft.optimize,
  };
  if (draft.timing === "now") return { data };
  if (!draft.start || !draft.end) return { error: "error_required" };
  const start = resolveTime(hass, draft, "start");
  const end = resolveTime(hass, draft, "end");
  if (start.error || end.error) return { error: start.error || end.error };
  if (Date.parse(end.value) <= Date.parse(start.value))
    return { error: "error_order" };
  return { data: { ...data, start: start.value, end: end.value } };
}

function focusKey(key, field) {
  return `grid-charge-${key}-${field}`;
}

function actionButton(key, action, label, options = {}) {
  return `<button type="button" class="${options.primary ? "grid-charge-primary" : ""}"
      data-grid-action="${action}" data-focus-key="${esc(focusKey(key, action))}"
      data-focus-fallback="${esc(focusKey(key, "edit"))}"
      ${options.pending ? 'aria-disabled="true"' : ""}>${label}</button>`;
}

function occurrenceSelect(hass, draft, key, field, options) {
  const t = (id) => gridChargeText(hass, id);
  const name = `${field}Occurrence`;
  return options.length > 1
    ? `<label class="grid-charge-field"><span>${t(field)} · ${t("choose")}</span>
        <select name="${name}" data-focus-key="${esc(focusKey(key, name))}">
          <option value="">${t("choose")}</option>
          ${options
            .map(
              ({ index, offset }) =>
                `<option value="${index}" ${draft[name] === index ? "selected" : ""}>${t(index === "0" ? "first" : "second")} (${esc(offset)})</option>`,
            )
            .join("")}
        </select></label>`
    : "";
}

function editor(hass, storage, key, view) {
  const t = (id) => gridChargeText(hass, id);
  const { draft, pending, preview } = view;
  const isWindow = draft.timing === "window";
  return `<form class="grid-charge-editor" novalidate>
    <fieldset ${pending ? "disabled" : ""}>
      <div class="grid-charge-fields">
        <label class="grid-charge-field"><span>${t("target")}</span>
          <input type="number" name="target" min="0" max="${esc(gridChargeTargetLimit(storage))}" step="any"
            value="${esc(draft.target)}" data-focus-key="${esc(focusKey(key, "target"))}">
        </label>
        <label class="grid-charge-field"><span>${t("timing")}</span>
          <select name="timing" data-focus-key="${esc(focusKey(key, "timing"))}">
            <option value="now" ${isWindow ? "" : "selected"}>${t("now")}</option>
            <option value="window" ${isWindow ? "selected" : ""}>${t("window")}</option>
          </select>
        </label>
        ${
          isWindow
            ? ["start", "end"]
                .map(
                  (field) => `<div>
          <label class="grid-charge-field"><span>${t(field)}</span>
            <input type="datetime-local" name="${field}" value="${esc(draft[field])}"
              data-focus-key="${esc(focusKey(key, field))}">
          </label>
          <div data-grid-occurrence="${field}">${occurrenceSelect(hass, draft, key, field, gridChargeTimeOptions(hass, draft[field]))}</div>
        </div>`,
                )
                .join("")
            : ""
        }
      </div>
      <p class="grid-charge-muted">${isWindow ? `${t("timezone")} · ${esc(zone(hass))}` : t("immediate_hint")}</p>
      ${
        isWindow
          ? `<label class="grid-charge-check"><input type="checkbox" name="optimize"
        data-focus-key="${esc(focusKey(key, "optimize"))}" ${draft.optimize ? "checked" : ""}>${t("optimize")}</label>`
          : ""
      }
    </fieldset>
    <small data-grid-context>${esc(storage.panelContext ?? "")}</small>
    <div class="grid-charge-actions">
      ${actionButton(key, "preview", t("preview"), { pending })}
      ${actionButton(key, "submit", t(draft.active ? "save" : "submit"), { pending, primary: true })}
      ${actionButton(key, "close", t("close"), { pending })}
    </div>
    <div data-grid-preview>${preview ? `<div class="grid-charge-preview"><p class="grid-charge-subtitle">${t("preview")}</p><p>${gridChargeStatus(hass, preview)}</p>${gridChargePlan(hass, preview, `${key}-preview`)}</div>` : ""}</div>
  </form>`;
}

function feedback(hass, view) {
  const t = (id) => gridChargeText(hass, id);
  if (view?.message?.error) {
    return `<p class="grid-charge-warning" role="alert">${t(view.message.error)}${view.message.detail ? ` ${esc(view.message.detail)}` : ""}</p>`;
  }
  const status = view?.pending ? "pending" : view?.message?.status;
  return status ? `<p class="grid-charge-muted">${t(status)}</p>` : "";
}

export class GridChargeDisplay {
  constructor(card, kind) {
    this.card = card;
    this.kind = kind;
    this.storages = new Map();
    this.views = new Map();
  }

  bind() {
    if (this.bound) return;
    this.bound = true;
    const { shadowRoot } = this.card;
    shadowRoot.addEventListener("click", (event) => {
      const button = event.target.closest("[data-grid-action]");
      if (!button) return;
      const key = button.closest("[data-grid-storage]").dataset.gridStorage;
      const { gridAction } = button.dataset;
      this.act(key, gridAction);
    });
    shadowRoot.addEventListener("input", (event) => this.input(event));
    shadowRoot.addEventListener("change", (event) => this.input(event));
    shadowRoot.addEventListener("submit", (event) => {
      if (!event.target.classList.contains("grid-charge-editor")) return;
      event.preventDefault();
      const key = event.target.closest("[data-grid-storage]").dataset
        .gridStorage;
      this.act(key, "preview");
    });
  }

  update(hass, storages = gridChargeStorages(hass, this.kind)) {
    const user = JSON.stringify([hass.user?.id, hass.user?.is_admin]);
    const changedUser =
      this.user !== user || this.hass?.connection !== hass.connection;
    this.user = user;
    if (changedUser) this.views.clear();
    const previous = this.storages;
    this.hass = hass;
    this.storages = new Map(
      storages.map((storage) => [keyOf(storage), storage]),
    );
    const changedPreviews = new Set();
    for (const [key, view] of this.views) {
      const storage = this.storages.get(key);
      const old = previous.get(key);
      if (!storage) {
        this.views.delete(key);
        continue;
      }
      const limitChanged =
        gridChargeTargetLimit(storage) !== gridChargeTargetLimit(old);
      const blockChanged = storage.panelBlock !== old.panelBlock;
      const estimateChanged =
        Number.isFinite(storage.soc) !== Number.isFinite(old.soc) ||
        storage.cached_soc !== old.cached_soc ||
        storage.cached_soc_at !== old.cached_soc_at;
      if (limitChanged && view.message?.error === "error_soc")
        view.message = null;
      if (blockChanged && storage.panelBlock) view.draft = null;
      if (
        !blockChanged &&
        !limitChanged &&
        (!estimateChanged || !(view.preview || view.previewPending))
      )
        continue;
      view.preview = null;
      view.previewPending = false;
      changedPreviews.add(key);
    }
    if (!previous.size && !this.storages.size) return;
    const root = this.card.shadowRoot.querySelector("[data-grid-charge]");
    if (!root) return;
    if (
      changedUser ||
      [...previous.keys()].join("\n") !== [...this.storages.keys()].join("\n")
    ) {
      root.hidden = !this.storages.size;
      updateDisclosure(root, this.contents());
      return;
    }
    for (const [key, storage] of this.storages) {
      const old = previous.get(key);
      if (storage === old) continue;
      const item = this.item(key);
      if (!item) continue;
      if (storage.name !== old.name)
        item.querySelector(".grid-charge-name").textContent =
          storage.name || storage.storage_id;
      if (storage.panelContext !== old.panelContext)
        for (const node of item.querySelectorAll("[data-grid-context]"))
          node.textContent = storage.panelContext ?? "";
      if (
        [
          "soc",
          "cached_soc",
          "cached_soc_at",
          "target_soc",
          "max_soc",
          "max_target_soc",
          "power_w",
          "charged_wh",
          "limit_w",
          "active",
        ].some((field) => storage[field] !== old[field])
      )
        updateDisclosure(
          item.querySelector("[data-grid-readings]"),
          gridChargeLive(hass, storage),
        );
      if (
        storage.active !== old.active ||
        (storage.active &&
          (Number.isFinite(storage.soc) !== Number.isFinite(old.soc) ||
            [
              "start",
              "end",
              "planned_start",
              "planned_end",
              "need_wh",
              "cached_soc",
              "cached_soc_at",
              "remaining_wh",
              "cost_eur",
              "prices",
              "intervals",
            ].some(
              (field) =>
                JSON.stringify(storage[field]) !== JSON.stringify(old[field]),
            )))
      )
        updateDisclosure(
          item.querySelector("[data-grid-plan]"),
          storage.active ? gridChargePlan(hass, storage, key) : "",
        );
      if (storage.status !== old.status || storage.reason !== old.reason)
        updateDisclosure(
          item.querySelector(".grid-charge-condition"),
          gridChargeStatus(hass, storage),
        );
      if (storage.tariff !== old.tariff)
        item.querySelector(".grid-charge-tariff").textContent = gridChargeText(
          hass,
          storage.tariff,
          "unknown",
        );
      if (
        storage.active !== old.active ||
        storage.panelBlock !== old.panelBlock ||
        gridChargeTargetLimit(storage) !== gridChargeTargetLimit(old) ||
        changedPreviews.has(key)
      )
        this.updateControls(key);
    }
  }

  mainSchedule() {
    const main = [...this.storages.values()].find(
      (storage) => storage.kind === "main" && storage.active,
    );
    return Array.isArray(main?.intervals) ? main.intervals : [];
  }

  item(key) {
    return [
      ...this.card.shadowRoot.querySelectorAll("[data-grid-storage]"),
    ].find((item) => item.dataset.gridStorage === key);
  }

  contents() {
    const hass = this.hass;
    if (this.storages.size) this.bind();
    return `<details class="grid-charge-disclosure" data-view-key="grid-charge">
      <summary>${gridChargeText(hass, "title")}</summary>
      <div class="grid-charge-storages">${[...this.storages]
        .map(
          ([
            key,
            storage,
          ]) => `<article class="grid-charge-storage" data-grid-storage="${esc(key)}">
      <header class="grid-charge-header">
        <h3 class="grid-charge-name">${esc(storage.name || storage.storage_id)}</h3>
        <span class="grid-charge-tariff">${gridChargeText(hass, storage.tariff, "unknown")}</span>
      </header>
      <small data-grid-context>${esc(storage.panelContext ?? "")}</small>
      <p class="grid-charge-condition" aria-live="polite">${gridChargeStatus(hass, storage)}</p>
      <div class="grid-charge-reading" data-grid-readings>${gridChargeLive(hass, storage)}</div>
      <div data-grid-plan>${storage.active ? gridChargePlan(hass, storage, key) : ""}</div>
      <div class="grid-charge-controls">${this.controls(key)}</div>
    </article>`,
        )
        .join("")}</div>
    </details>`;
  }

  markup() {
    return `<section class="grid-charge" data-grid-charge ${this.storages.size ? "" : "hidden"}>${this.contents()}</section>`;
  }

  controls(key) {
    if (this.hass.user && !this.hass.user.is_admin) return "";
    const storage = this.storages.get(key);
    if (!storage) return "";
    const view = this.views.get(key);
    const t = (id) => gridChargeText(this.hass, id);
    const options = { pending: view?.pending };
    return `<div class="grid-charge-actions">
        ${view?.draft || storage.panelBlock ? "" : actionButton(key, "edit", t(storage.active ? "edit" : "new"), { ...options, primary: true })}
        ${storage.active ? actionButton(key, "cancel", t("cancel"), options) : ""}
      </div>
      ${storage.panelBlock ? `<p class="grid-charge-muted" role="status">${esc(storage.panelBlock)}</p>` : view?.draft ? editor(this.hass, storage, key, view) : ""}
      <div data-grid-feedback aria-live="polite">${feedback(this.hass, view)}</div>`;
  }

  updateControls(key, focus) {
    const node = this.item(key)?.querySelector(".grid-charge-controls");
    if (!node) return;
    updateDisclosure(node, this.controls(key));
    if (focus)
      [...node.querySelectorAll("[data-focus-key]")]
        .find((control) => control.dataset.focusKey === focusKey(key, focus))
        ?.focus({ preventScroll: true });
  }

  input(event) {
    const { target } = event;
    const form = target.closest(".grid-charge-editor");
    if (!form) return;
    const key = form.closest("[data-grid-storage]").dataset.gridStorage;
    const view = this.views.get(key);
    if (!view?.draft || view.pending) return;
    const field = target.name;
    const value = target.type === "checkbox" ? target.checked : target.value;
    if (view.draft[field] === value) return;
    view.draft[field] = value;
    const boundary = field.replace(/Occurrence$/, "");
    if (!view.draft.active && (boundary === "start" || boundary === "end"))
      view.draft.boundaries[boundary] = null;
    view.preview = null;
    view.message = null;
    if (field === "timing") {
      this.updateControls(key);
      return;
    }
    form.querySelector("[data-grid-preview]").replaceChildren();
    form.parentElement.querySelector("[data-grid-feedback]").replaceChildren();
    if (field === "start" || field === "end") {
      view.draft[`${field}Occurrence`] = "";
      const region = form.querySelector(`[data-grid-occurrence="${field}"]`);
      const options = gridChargeTimeOptions(this.hass, value);
      updateDisclosure(
        region,
        occurrenceSelect(this.hass, view.draft, key, field, options),
      );
    }
  }

  async act(key, action) {
    if (this.hass.user && !this.hass.user.is_admin) return;
    const storage = this.storages.get(key);
    if (!storage || (storage.panelBlock && action !== "cancel")) return;
    const view = this.views.get(key) ?? {};
    if (view.pending) return;
    this.views.set(key, view);
    if (action === "edit" || action === "close") {
      view.draft =
        action === "edit" ? newGridChargeDraft(this.hass, storage) : null;
      view.preview = null;
      view.message = null;
      this.updateControls(key, action === "edit" ? "target" : "edit");
      return;
    }
    const cancelling = action === "cancel";
    if (cancelling ? !storage.active : !view.draft) return;
    const actionName = cancelling
      ? "cancel"
      : storage.active
        ? "update"
        : "start";
    const preview = action === "preview";
    const { data, error } = cancelling
      ? { data: {} }
      : gridChargePayload(this.hass, view.draft, storage);
    view.message = null;
    if (error) {
      view.message = { error };
      this.updateControls(key);
      return;
    }
    view.pending = true;
    view.previewPending = preview;
    this.updateControls(key);
    try {
      const result = await this.hass.callWS({
        type: "call_service",
        domain: "battery_manager",
        service: `${actionName}_grid_charge`,
        service_data: {
          entry_id: storage.entry_id,
          storage_id: storage.storage_id,
          ...data,
          ...(preview ? { preview: true } : {}),
        },
        return_response: true,
      });
      if (preview) {
        if (!view.previewPending) return;
        if (!result?.response || keyOf(result.response) !== key)
          throw new Error();
        view.preview = result.response;
      } else {
        view.draft = null;
        view.preview = null;
        view.message = {
          status: { start: "sent", update: "updated", cancel: "stopped" }[
            actionName
          ],
        };
      }
    } catch (error) {
      if (!preview || view.previewPending)
        view.message = { error: "error_service", detail: error?.message };
    } finally {
      view.pending = false;
      view.previewPending = false;
      if (this.views.get(key) === view) this.updateControls(key);
    }
  }
}
