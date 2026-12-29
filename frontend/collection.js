import { confirmationPending, powerIssue } from "./device-status.js";
import { esc } from "./shared.js";
import { localize } from "./translations.js";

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
export function protectionNotices(hass, items = [], decisions = {}) {
  return items
    .flatMap((item) => {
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
        [item.available === false, "card_unavailable"],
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
      return [
        `<p class="fault">${esc(item.name || item.cascade_id || item.load_id || "?")} · ${esc(reasons.join(" · "))}</p>`,
      ];
    })
    .join("");
}
