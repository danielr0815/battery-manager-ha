import { esc } from "./shared.js";
import { icon, state, translate } from "./panel-model.js";
import {
  feedinDecisions,
  inverterControlReport,
  loadGridGuardReport,
  operationReport,
  reserveReport,
  sourceHealthReport,
} from "./reports.js";

const controlLabels = {
  reset: ["Laufzeit zurücksetzen", "Reset runtime"],
  calibrate: ["Verbraucher kalibrieren", "Calibrate load"],
  takeover: ["Eingang manuell übernehmen", "Take manual control of input"],
  reset_fault: ["Störung quittieren", "Acknowledge fault"],
  manual24: ["Manuelle 24-V-Versorgung", "Manual 24 V support"],
  manual48: ["Manuelle 48-V-Versorgung", "Manual 48 V support"],
  feedin: ["Automatische Einspeisung", "Automatic feed-in"],
  automation: ["Automatik für Geräte", "Automatic device control"],
  vacation: ["Urlaubsmodus", "Vacation mode"],
};

const consequences = {
  reset: [
    "Die erfasste Laufzeit wird zurückgesetzt.",
    "This resets recorded runtime.",
  ],
  calibrate: [
    "Die Kalibrierung kann den Verbraucher einschalten und seine Leistung neu einlernen.",
    "Calibration may power the load and relearn its power.",
  ],
  takeover: [
    "Der Battery Manager gibt den Eingang zur manuellen Steuerung frei. Der Schaltzustand bleibt unverändert.",
    "Battery Manager releases the input for manual control. Its switch state stays unchanged.",
  ],
  reset_fault: [
    "Die Störung wird quittiert. Die Automatik kann wieder schalten.",
    "Acknowledging the fault may resume automatic switching.",
  ],
  manual24: [
    "Die manuelle 24-V-Versorgung wird geändert.",
    "This changes manual 24 V support.",
  ],
  manual48: [
    "Die manuelle 48-V-Versorgung wird geändert.",
    "This changes manual 48 V support.",
  ],
  feedin: [
    "Die automatische Einspeisung wird geändert.",
    "This changes automatic feed-in.",
  ],
  automation: [
    "Die automatische Gerätesteuerung wird geändert.",
    "This changes automatic device control.",
  ],
  vacation: [
    "Der Urlaubsmodus verändert das Verbrauchsprofil.",
    "Vacation mode changes the consumption profile.",
  ],
};
const adminServices = {
  export_learned_profiles: [
    "Verbrauchsprofile exportieren",
    "Export consumption profiles",
  ],
  export_hourly_details: [
    "Stundendetails exportieren",
    "Export hourly details",
  ],
  test_cascade_terminal: [
    "Endverbraucher vorübergehend mit Strom versorgen und prüfen",
    "Temporarily power and test the terminal load",
  ],
};
function command(context, row, role) {
  const { hass, inventory } = context;
  const t = translate(hass);
  const label = adminServices[role];
  if (label) {
    const test = role === "test_cascade_terminal";
    if (
      !hass.user?.is_admin ||
      !hass.services?.battery_manager?.[role] ||
      (test
        ? row.kind !== "cascade" || !row.path_complete
        : row.kind !== "main")
    )
      return;
    return {
      name: t(...label),
      domain: "battery_manager",
      service: role,
      data: {
        entry_id: inventory.entry_id,
        ...(test ? { cascade_id: row.id } : { download: true }),
      },
      confirm: test ? t(...label) : null,
    };
  }
  if (!row.controls?.includes(role) || !Object.hasOwn(consequences, role))
    return;
  const entity = state(hass, row, role);
  const id = row.entities[role];
  if (!entity || entity.state === "unavailable" || entity.entity_id !== id)
    return;
  const domain = id.split(".")[0];
  const button = domain === "button";
  if (!button && (domain !== "switch" || !["on", "off"].includes(entity.state)))
    return;
  const target = button ? undefined : entity.state === "on" ? "off" : "on";
  return {
    domain,
    service: button ? "press" : "turn_" + target,
    data: { entity_id: id },
    target,
    name: t(...controlLabels[role]),
    source: entity.state,
    confirm: t(...consequences[role]),
    value: button
      ? t("Ausführen", "Run")
      : target === "on"
        ? t("Einschalten", "Turn on")
        : t("Ausschalten", "Turn off"),
  };
}
const keyOf = (row, role) => JSON.stringify([row.id, role]);
export function actions(context, rows, maintenance = null) {
  const { hass, pending } = context;
  const t = translate(hass);
  return rows
    .map((row) => {
      const roles = [...(row.controls ?? []), ...Object.keys(adminServices)];
      return roles
        .map((role) => {
          const cmd = command(context, row, role);
          if (!cmd) return "";
          const upkeep = cmd.domain !== "switch";
          if (
            maintenance !== null
              ? maintenance !== upkeep
              : cmd.domain === "battery_manager" && row.kind === "main"
          )
            return "";
          const key = keyOf(row, role);
          const event = pending.get(key);
          const text = event?.blocked
            ? t(
                "Aktivierung abgelehnt. Kaskade prüfen.",
                "Activation rejected. Check cascade.",
              )
            : event?.expired
              ? t(
                  "Keine Bestätigung. Zustand vor erneutem Schalten prüfen.",
                  "No confirmation. Check state before retrying.",
                )
              : event?.error
                ? t(
                    "Aktion fehlgeschlagen. HA-Protokoll prüfen.",
                    "Action failed. Check the HA log.",
                  )
                : event?.sent
                  ? cmd.domain === "switch"
                    ? t("Warte auf Zustandsmeldung", "Awaiting state")
                    : cmd.domain === "button"
                      ? t("Tastendruck angefordert", "Press requested")
                      : t(
                          "Anfrage angenommen. HA-Benachrichtigungen prüfen.",
                          "Request accepted. Check HA notifications.",
                        )
                  : event
                    ? t("Wird angefordert …", "Requesting…")
                    : "";
          return `<div class="action"><span>${row.kind === "main" ? "" : `<small>${esc(row.displayName)}</small>`}${esc(cmd.name)}${cmd.domain === "switch" ? `<small>${cmd.source === "on" ? t("Ein", "On") : t("Aus", "Off")}</small>` : ""}${text ? `<small role="status">${text}</small>` : ""}</span>
        <button data-command="${esc(key)}" data-focus-key="${esc(key)}" ${event?.busy ? "disabled" : ""}>${cmd.value ?? t("Anfordern", "Request")}</button></div>`;
        })
        .join("");
    })
    .join("");
}
export function acknowledge({ rows, hass, pending }) {
  for (const [key, event] of pending) {
    const [id, role] = JSON.parse(key);
    const row = rows.find((item) => item.id === id);
    const entity = state(hass, row, role);
    if (
      event.sent &&
      event.target === "on" &&
      entity?.state === "off" &&
      entity !== event.before &&
      entity.attributes?.activation_blocked_reason
    ) {
      event.blocked = true;
      event.busy = false;
    }
    if (
      !row ||
      (event.id && row.entities[role] !== event.id) ||
      (event.sent &&
        event.id &&
        entity &&
        (event.target
          ? entity.state === event.target
          : entity.state !== event.source))
    ) {
      clearTimeout(event.timer);
      pending.delete(key);
    }
  }
}
export async function execute(context, key, render) {
  const { rows, hass, pending } = context;
  const [id, role] = JSON.parse(key);
  const row = rows.find((item) => item.id === id);
  if (!row || pending.get(key)?.busy) return;
  const cmd = command(context, row, role);
  if (!cmd) return;
  if (
    cmd.confirm &&
    !window.confirm(
      `${row.displayName} · ${cmd.name} ${cmd.value ?? ""}\n${cmd.confirm}`,
    )
  )
    return;
  const event = {
    busy: true,
    target: cmd.target,
    id: cmd.data.entity_id,
    source: cmd.source,
    before: state(hass, row, role),
  };
  pending.set(key, event);
  render();
  try {
    await hass.callService(cmd.domain, cmd.service, cmd.data);
    event.sent = true;
    event.busy = Boolean(event.id);
    if (event.busy)
      event.timer = setTimeout(() => {
        if (event.busy && pending.get(key) === event) {
          event.busy = false;
          event.expired = true;
          render();
        }
      }, 30000);
  } catch {
    event.busy = false;
    event.error = true;
  }
  render();
}
export function operations(context) {
  const { hass, rows, attributes: a, plan } = context;
  const t = translate(hass);
  const controls = actions(context, rows, false);
  const maintenance = actions(context, rows, true);
  const diagnostic = a
    ? inverterControlReport(hass, a, plan.state) +
      sourceHealthReport(hass, a.source_health) +
      loadGridGuardReport(hass, plan) +
      reserveReport(hass, a.reserve, a.coordinated_support, a.gate_calibration)
    : "";
  const history = a
    ? operationReport(hass, a.operation_report) +
      feedinDecisions(hass, a.feedin_decisions)
    : "";
  const block = (key, title, body) =>
    body
      ? `<details class="surface" data-view-key="${key}"><summary>${title}</summary>${body}</details>`
      : "";
  return (
    (controls
      ? `<section class="surface"><h2>${t("Steuerung", "Controls")}</h2>${controls}</section>`
      : "") +
    block(
      "history",
      t("Historie und Entscheidungen", "History and decisions"),
      history,
    ) +
    block(
      "diagnosis",
      t("Diagnose und Schutz", "Diagnostics and protection"),
      diagnostic,
    ) +
    block(
      "maintenance",
      t("Wartung", "Maintenance"),
      maintenance +
        (hass.user?.is_admin
          ? `<a class="jump" href="/developer-tools/action">${t("Verlauf reparieren und Urlaubszeiten korrigieren in HA-Aktionen", "Repair history and correct vacation periods in HA actions")}${icon("open-in-new")}</a>`
          : ""),
    )
  );
}
