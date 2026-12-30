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
const refreshRole = "refresh_storage_soc";
function canRefresh(context, row) {
  const { hass, inventory } = context;
  const job = row.charge;
  return (
    row.kind === "storage" &&
    !row.parent &&
    hass.user?.is_admin &&
    hass.services?.battery_manager?.[refreshRole] &&
    job?.entry_id === inventory.entry_id &&
    job?.storage_id === row.id &&
    job.kind === "load" &&
    !job.active &&
    job.soc == null &&
    !job.soc_refresh_pending &&
    job.soc_refresh_available === true
  );
}

export function refreshSoc(context, row, detail = false) {
  const { hass, pending } = context;
  const t = translate(hass);
  const job = row.charge;
  if (row.kind !== "storage") return "";
  const key = keyOf(row, refreshRole);
  const event = pending.get(key);
  const waiting = job?.soc_refresh_pending || event?.busy;
  const cmd = command(context, row, refreshRole);
  const minimum = Number(job?.soc_refresh_min_runtime_min);
  const reasons = {
    unsupported: t(
      "In einer Kaskade muss der gesamte Strompfad geprüft werden. Eine Einzelabfrage ist gesperrt.",
      "A cascade needs a full path check. Individual wake-up is disabled.",
    ),
    device: t(
      "Eingang und Ladefreigabe müssen aus sein. Prüfen Sie auch den Ausgang und die Abschaltregel.",
      "Input and charge enable must be off. Also check the output and the shutoff policy.",
    ),
    conflict: t(
      "Laufenden Auftrag oder Schaltvorgang abwarten.",
      "Wait for the current order or switching sequence to finish.",
    ),
    cleanup: t(
      `Rückstellung läuft. ${minimum > 0 ? `Mindestlaufzeit von ${minimum} min und ` : ""}Schalterrückmeldung abwarten.`,
      `Restoring the input. Waiting for ${minimum > 0 ? `the ${minimum} min minimum runtime and ` : ""}switch feedback.`,
    ),
    protection: t(
      "Netzschutz, freie Leistung und Messwerte prüfen.",
      "Check grid protection, available power and meter readings.",
    ),
  };
  const status = waiting
    ? job?.soc_refresh_reason === "cleanup"
      ? reasons.cleanup
      : t(
          "SoC-Abfrage läuft. Warte auf eine neue Messung.",
          "Requesting SoC. Waiting for a fresh reading.",
        )
    : event?.error
      ? t(
          "Abfrage fehlgeschlagen. Gerätezustand und HA-Protokoll prüfen.",
          "Request failed. Check the device state and HA log.",
        )
      : event?.expired
        ? t(
            "Keine Rückmeldung zur Abfrage. Eingang prüfen.",
            "No response to the request. Check the input.",
          )
        : detail && job?.soc == null && hass.user?.is_admin
          ? reasons[job?.soc_refresh_reason]
          : "";
  const note =
    detail && (row.storedText || job?.soc === null)
      ? t(
          "Im Ruhezustand ist keine regelmäßige Bestätigung nötig. HA prüft Schaltbefehle automatisch. Der letzte Ladestand dient nur der Planung.",
          "No periodic confirmation is needed while idle. HA checks switching commands automatically. The last reading is for planning only.",
        )
      : "";
  if (!note && !cmd && !status) return "";
  const spinner =
    '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 5v6h-6M20 11a8 8 0 1 0-2 6.4"/></svg>';
  const content = detail
    ? icon("refresh") + cmd?.name
    : `${spinner}<span class="wake-tip" aria-hidden="true">${cmd?.name}</span>`;
  const control = cmd
    ? `<button type="button" data-command="${esc(key)}" data-focus-key="${esc(key)}" aria-label="${esc(row.displayName)} · ${cmd.name}" ${waiting ? "disabled" : ""}>${content}</button>`
    : "";
  return `<div class="soc-refresh" data-pending="${Boolean(waiting)}">${note ? `<small>${note}</small>` : ""}${control}${status ? `<small role="status">${waiting && !cmd ? spinner : ""}${esc(status)}</small>` : ""}</div>`;
}
function command(context, row, role) {
  const { hass, inventory } = context;
  const t = translate(hass);
  if (role === refreshRole) {
    if (!canRefresh(context, row)) return;
    const seconds = Number(row.charge.soc_refresh_timeout_s);
    const min = Number(row.charge.soc_refresh_min_runtime_min);
    if (!(seconds > 0 && seconds <= 120)) return;
    return {
      name: t("Kurz wecken und SoC lesen", "Wake briefly and read SoC"),
      domain: "battery_manager",
      service: role,
      data: { entry_id: inventory.entry_id, storage_id: row.id },
      confirm: t(
        `Die Abfrage dauert bis zu ${seconds} s. ${min > 0 ? `Der Eingang bleibt mindestens ${min} min an. ` : ""}Eine fehlende Ausgangsrückmeldung kann die Abschaltung verzögern. Die AC-Entladung des Hauptspeichers wird im ganzen Haus vorübergehend gesperrt. Es wird kein Ladeauftrag erstellt.`,
        `The reading can take up to ${seconds} s. ${min > 0 ? `The input stays on for at least ${min} min. ` : ""}Missing output feedback can delay shutoff. Main battery AC discharge will temporarily be blocked for the entire house. No charging order will be created.`,
      ),
    };
  }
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
        <button type="button" data-command="${esc(key)}" data-focus-key="${esc(key)}" ${event?.busy ? "disabled" : ""} ${upkeep ? "" : `role="switch" aria-checked="${cmd.source === "on"}" aria-label="${esc(row.displayName)} · ${esc(cmd.name)}"`}>${upkeep ? (cmd.value ?? t("Anfordern", "Request")) : '<span aria-hidden="true"></span>'}</button></div>`;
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
      (role === refreshRole &&
        event.sent &&
        (row.charge?.soc_refresh_pending || row.charge?.soc != null)) ||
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
    event.busy = Boolean(event.id) || role === refreshRole;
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
