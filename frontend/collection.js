import {
  confirmationPending,
  loadUnavailable,
  powerIssue,
} from "./device-status.js";
import { esc } from "./shared.js";
import { localize } from "./translations.js";
import { quantity } from "./presentation.js";

// Keep the values sampled for the warning distinct from any later meter
// reading. A latched warning alone says nothing about today's power draw.
export function powerGuidance(hass, item) {
  const reason = powerIssue(item);
  if (!reason) return "";
  const de = hass.language?.startsWith("de");
  if (reason === "offline")
    return de
      ? "Im Ruhezustand fehlt die Messung. Die alte Warnung bleibt gespeichert, bis das Gerät im Betrieb wieder im Sollbereich liegt."
      : "No reading while idle. The earlier warning clears when the device runs within range again.";
  const { expected_power_w: expected, measured_power_w: measured } = item;
  const watts = (value) => quantity(hass, value, "W");
  const facts = [];
  if (Number.isFinite(expected))
    facts.push((de ? "Soll " : "Expected ") + watts(expected));
  if (Number.isFinite(measured))
    facts.push((de ? "bei Prüfung " : "at check ") + watts(measured));
  if (Number.isFinite(expected) && Number.isFinite(measured))
    facts.push(
      (de ? "Differenz " : "Difference ") +
        (measured > expected ? "+" : "") +
        watts(measured - expected),
    );
  const meter = item.input_control?.meter_w;
  if (Number.isFinite(meter) && measured !== meter)
    facts.push((de ? "zuletzt " : "latest ") + watts(meter));
  facts.push(
    meter === null || !Number.isFinite(measured)
      ? de
        ? "Steckdose und Leistungssensor bei Betrieb prüfen."
        : "Check the plug and meter when running."
      : de
        ? "Gerät und eingestellte Nennleistung prüfen."
        : "Check the device and configured rated power.",
  );
  return facts.join(" · ");
}

function requestGuidance(hass, events) {
  const de = hass.language?.startsWith("de");
  const messages = new Set();
  for (const event of events)
    for (const [id, request] of Object.entries(event?.actor_requests ?? {})) {
      if (
        !request ||
        request.state === "confirmed" ||
        typeof request.desired !== "boolean"
      )
        continue;
      const state = request.desired ? (de ? "Ein" : "On") : de ? "Aus" : "Off";
      if (request.state === "coordinate_changed") {
        messages.add(
          de
            ? `${id} · Frühere Anforderung „${state}“ ist nicht mehr gültig`
            : `${id} · Previous request “${state}” is no longer valid`,
        );
        continue;
      }
      messages.add(`${id} → ${state}`);
    }
  messages.add(
    de
      ? "HA prüft die Rückmeldung automatisch. Bleibt sie aus, Erreichbarkeit und Schaltzustand prüfen."
      : "HA checks feedback automatically. If it does not arrive, check connectivity and switch state.",
  );
  return [...messages].join(" · ");
}

// Filter before limiting expensive charts. Pagination also reaches identical
// names. Safety-critical lanes are reserved by the caller on every page.
export function collection(card, key, items, limit, pinned = 0) {
  const t = (k) => localize(card._hass, k);
  card._filters ??= new Map();
  const state = card._filters.get(key) || { query: "", page: 0 };
  const query = state.query.toLowerCase().trim();
  const matches = query
    ? items.filter((item) =>
        [item.name, item.load_id, item.cascade_id].some((value) =>
          String(value ?? "")
            .toLowerCase()
            .includes(query),
        ),
      )
    : items;
  const pages = Math.ceil(matches.length / limit);
  const page = Math.max(0, Math.min(state.page, pages - 1));
  // Subsequent keyboard and pointer actions must step from the page that
  // is actually displayed after a publication shrinks the collection.
  if (page !== state.page) card._filters.set(key, { ...state, page });
  const shown = matches.slice(page * limit, (page + 1) * limit);
  if (items.length <= limit && !query) return { shown, controls: "" };
  const attrs = `data-filter="${esc(key)}"`;
  const step = (delta, label) =>
    `<button type="button" ${attrs} data-step="${delta}" data-focus-key="step-${esc(key)}-${delta}" ${page + delta < 0 || page + delta >= pages ? "disabled" : ""}>${esc(t(label))}</button>`;
  const controls = `<div class="collection"><label>${esc(t("filter_name"))}<input type="search" ${attrs} data-focus-key="filter-${esc(key)}" value="${esc(state.query)}"></label>
    <span role="status">${query && !matches.length ? esc(t("filter_empty")) + " · " : ""}${items.length + pinned} ${esc(t("filter_total"))} · ${items.length - shown.length} ${esc(t("filter_hidden"))}</span>
    ${pages > 1 ? `${step(-1, "filter_previous")}<span>${page + 1} / ${pages}</span>${step(1, "filter_next")}` : ""}</div>`;
  return {
    shown,
    controls,
    hidden: items.filter((item) => !shown.includes(item)),
  };
}

export function bindCollections(card) {
  for (const control of card.shadowRoot.querySelectorAll("[data-filter]")) {
    const key = control.dataset.filter;
    control.addEventListener(control.dataset.step ? "click" : "input", () => {
      const state = card._filters.get(key) || { query: "", page: 0 };
      card._filters.set(
        key,
        control.dataset.step
          ? { ...state, page: state.page + Number(control.dataset.step) }
          : { query: control.value, page: 0 },
      );
      card._render();
    });
  }
}

// A filter or page limit may hide a chart, never its protective state.
export function protectionNotices(hass, items = [], decisions = {}, hrefFor) {
  return items
    .flatMap((item) => {
      if (item.device_disabled) return [];
      const ids = new Set(
        [
          item.load_id,
          item.terminal_load_id,
          ...(Array.isArray(item.members) ? item.members : []),
          ...(Array.isArray(item.member_details)
            ? item.member_details.map((member) => member?.load_id)
            : []),
        ].filter((id) => typeof id === "string"),
      );
      const events = [
        item.execution,
        ...[...ids].map((id) => decisions?.[id]?.execution),
      ];
      const power = powerIssue(item);
      const checks = [
        [
          events.some((event) => confirmationPending(event, item)),
          "confirmation_pending",
        ],
        [
          events.some((event) => event?.phase === "restart_reconciliation"),
          "cascade_phase_restart_reconciliation",
        ],
        [item.fault, "cascade_phase_fault"],
        [item.hands_off, "cascade_phase_hands_off"],
        [item.soc_stale, "card_stale_telemetry_blocks_execution"],
        [power && power !== "offline", power],
        [loadUnavailable(item), "card_unavailable"],
        [
          item.feedin_waiting_for_confirmation ||
            [...ids].some((id) => decisions?.[id]?.waiting_for_confirmation),
          "feedin_wait",
        ],
      ];
      const reasons = checks
        .filter(([active]) => active)
        .map(([, key]) => localize(hass, key));
      if (!reasons.length) return [];
      if (checks[0][0]) reasons.push(requestGuidance(hass, events));
      if (power && power !== "offline") reasons.push(powerGuidance(hass, item));
      const message = `${esc(item.name || item.cascade_id || item.load_id || "?")} · ${esc(reasons.join(" · "))}`;
      const href = hrefFor?.(item);
      return [
        href
          ? `<a class="fault" href="${esc(href)}"><span>${message}</span><ha-icon icon="mdi:chevron-right" aria-hidden="true"></ha-icon></a>`
          : `<p class="fault">${message}</p>`,
      ];
    })
    .join("");
}
