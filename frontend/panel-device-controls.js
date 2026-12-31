import { programLabel } from "./program-label.js";
import {
  affectedChargingOrders,
  chargePath,
  deviceControlState,
  devicePath,
  icon,
  state,
  translate,
} from "./panel-model.js";
import { esc } from "./shared.js";

const reasons = {
  unauthorized: ["Keine Berechtigung", "Permission denied"],
  not_loaded: [
    "Battery Manager ist nicht verfügbar",
    "Battery Manager is unavailable",
  ],
  not_available: [
    "Keine aktuelle Zustandsmeldung",
    "No current state feedback",
  ],
  cascade_managed: ["Durch Kaskade gesteuert", "Controlled by the cascade"],
  shared_binding: [
    "Schalter ist mehrfach zugeordnet",
    "Switch is assigned to multiple devices",
  ],
  busy: ["Schaltvorgang läuft", "Switching in progress"],
  grid_charging: [
    "Zuerst den Netzladeauftrag stoppen",
    "Stop the grid charging order first",
  ],
  automation_required: [
    "Zuerst Automatik wieder aktivieren",
    "Restore automatic mode first",
  ],
  manual_required: ["Zuerst auf Manuell wechseln", "Switch to Manual first"],
  output_unknown: [
    "Eingang gesperrt: AC-Ausgang unbekannt",
    "Input locked: AC output state unknown",
  ],
  confirmation_required: [
    "Gerätezustand geändert. Aktion erneut prüfen.",
    "Device state changed. Review the action again.",
  ],
  appliance_not_idle: [
    "Programmwahl nur bei bestätigtem Stillstand",
    "Program selection requires confirmed idle state",
  ],
  invalid_option: [
    "Programm nicht mehr verfügbar",
    "Program is no longer available",
  ],
  service_failed: [
    "Aktion fehlgeschlagen. Gerätezustand prüfen.",
    "Action failed. Check the device state.",
  ],
  feedback_timeout: [
    "Keine Bestätigung. Zustand vor erneutem Schalten prüfen.",
    "No confirmation. Check the state before trying again.",
  ],
};

const labels = {
  automation: ["Betriebsmodus", "Operating mode"],
  input: ["Eingangssteckdose", "Input socket"],
  output: ["AC-Ausgang", "AC output"],
  selected_program: ["Programm auswählen", "Select program"],
};

const binary = (value) => ["on", "off"].includes(value);

function reason(hass, code) {
  return translate(hass)(...(reasons[code] ?? reasons.service_failed));
}

export function usesDeviceControls(row) {
  return ["storage", "load"].includes(row.kind) && row.capabilities != null;
}

function block(context, row, role, value) {
  const { hass, rows, deviceCommands, controlsRefreshing } = context;
  const cap = row.capabilities?.[role];
  if (!cap) return "unauthorized";
  if (!row.control_binding) return "not_available";
  if (deviceCommands.get(row.id)?.busy || controlsRefreshing) return "busy";
  if (cap.blocked) return cap.blocked;
  const source = state(hass, row, role);
  const reported = deviceControlState(hass, row, role);
  if (role === "selected_program") {
    if (!reported) return "not_available";
    const options = source.attributes?.options;
    if (
      value !== undefined &&
      (!Array.isArray(options) || !options.includes(value))
    )
      return "invalid_option";
  } else {
    if (!binary(reported)) return "not_available";
    if (role === "automation" && value === "on" && cap.retry_release)
      return "automation_required";
    if (role === "automation" && value === "off") {
      if (affectedChargingOrders(rows, row).length) return "grid_charging";
    }
    if (role === "input" || role === "output") {
      if (deviceControlState(hass, row, "automation") !== "off")
        return "manual_required";
      if (role === "input" && value === "off") {
        if (cap.off_blocked) return cap.off_blocked;
        if (
          row.entities.output &&
          !binary(deviceControlState(hass, row, "output"))
        )
          return "output_unknown";
      }
    }
  }
  return null;
}

function confirmText(hass, row, role, value) {
  const t = translate(hass);
  if (role === "automation")
    return value === "on"
      ? t(
          "Der Battery Manager übernimmt die Steuerung wieder und kann selbstständig schalten.",
          "Battery Manager will resume control and may switch the device automatically.",
        )
      : t(
          "Der Battery Manager gibt die Steuerung ab. Der aktuelle Schaltzustand bleibt bei der Übergabe erhalten.",
          "Battery Manager will release control. The current switch state stays in effect during the handover.",
        );
  if (role === "input" && value === "on")
    return t(
      "Beim Einschalten der Eingangssteckdose kann die Ladung sofort beginnen.",
      "Turning on the input socket may start charging immediately.",
    );
  if (role === "input" && deviceControlState(hass, row, "output") === "on")
    return t(
      "Der AC-Ausgang ist eingeschaltet. Beim Abschalten der Eingangssteckdose kann sich der Akku entladen. Angeschlossene Geräte können ihre Versorgung verlieren.",
      "The AC output is on. Turning off the input socket may discharge the battery. Connected devices may lose power.",
    );
}

function commandKey(row, role, value) {
  return esc(JSON.stringify([row.id, role, value]));
}

function modeButton(context, row, value, label, active) {
  const blocked = block(context, row, "automation", value);
  const key = commandKey(row, "automation", value);
  return `<button type="button" data-device-control="${key}" data-focus-key="${key}" aria-pressed="${active}" ${blocked || active ? "disabled" : ""}>${label}</button>`;
}

function announcement(context, row) {
  const { hass, deviceCommands } = context;
  const t = translate(hass);
  const event = deviceCommands.get(row.id);
  if (event?.error)
    return `<p class="fault" role="alert">${reason(hass, event.error)}</p>`;
  if (event?.busy)
    return `<p role="status">${
      event.role === "input" && event.value === "on"
        ? t(
            "Gerät kann aufwachen. Warte auf Schaltbestätigung …",
            "Device may be waking. Waiting for switch confirmation…",
          )
        : t("Warte auf Bestätigung …", "Waiting for confirmation…")
    }</p>`;
  if (event?.confirmed)
    return `<p role="status">${t("Zustand bestätigt", "State confirmed")}</p>`;
  return "";
}

function mode(context, row, detail) {
  const { hass, rows } = context;
  const t = translate(hass);
  if (!row.entities.automation) return "";
  const current = deviceControlState(hass, row, "automation");
  const auto = t("Automatik", "Automatic");
  const manual = t("Manuell", "Manual");
  const blocked = block(
    context,
    row,
    "automation",
    current === "on" ? "off" : "on",
  );
  const jobs = affectedChargingOrders(rows, row);
  const retryKey = commandKey(row, "automation", "off");
  const retry =
    current === "off" && row.capabilities?.automation?.retry_release;
  const showBlocked =
    blocked &&
    blocked !== "busy" &&
    !(retry && blocked === "automation_required") &&
    binary(current);
  return `<div class="action device-mode" data-device-role="automation"><span>${detail ? "" : `<a href="${devicePath(row.id)}">${esc(row.displayName)}</a><br>`}${t(...labels.automation)}
    ${binary(current) ? "" : `<small>${reason(hass, "not_available")}</small>`}
    ${retry ? `<small>${t("Übergabe noch nicht gespeichert.", "Handover has not been saved.")}</small>` : ""}
    ${showBlocked ? `<small>${reason(hass, blocked)}</small>` : ""}
    ${blocked === "grid_charging" ? jobs.map((job) => `<a class="device-control-link" href="${chargePath(job.id)}">${t("Zum Netzladeauftrag", "Open charging order")} · ${esc(job.displayName)}</a>`).join("") : ""}
    </span><div class="device-mode-options" role="group" aria-label="${t(...labels.automation)}">
      ${modeButton(context, row, "on", auto, current === "on")}
      ${modeButton(context, row, "off", manual, current === "off")}
    </div>${retry ? `<button type="button" data-device-control="${retryKey}" data-focus-key="${retryKey}-retry" ${block(context, row, "automation", "off") ? "disabled" : ""}>${t("Übergabe erneut speichern", "Retry saving handover")}</button>` : ""}</div>`;
}

function physical(context, row, role) {
  const { hass } = context;
  if (!row.entities[role]) return "";
  const t = translate(hass);
  const current = deviceControlState(hass, row, role);
  const target = current === "on" ? "off" : "on";
  const blocked = block(context, row, role, target);
  const label = t(...labels[role]);
  const caption = binary(current)
    ? current === "on"
      ? t("Ein", "On")
      : t("Aus", "Off")
    : reason(hass, "not_available");
  const control =
    row.capabilities?.[role] && binary(current)
      ? `<button type="button" role="switch" aria-label="${label}" aria-checked="${current === "on"}" data-device-control="${commandKey(row, role, target)}" data-focus-key="${commandKey(row, role)}" ${blocked ? "disabled" : ""}><span aria-hidden="true"></span></button>`
      : "";
  return `<div class="action" data-device-role="${role}"><span>${label}
    <small>${caption}</small>
    ${blocked && !["busy", "not_available"].includes(blocked) ? `<small>${reason(hass, blocked)}</small>` : ""}
    </span>${control}</div>`;
}

function program(context, row) {
  const { hass } = context;
  if (!row.capabilities?.selected_program || !row.entities.selected_program)
    return "";
  const t = translate(hass);
  const source = state(hass, row, "selected_program");
  const options = Array.isArray(source?.attributes?.options)
    ? source.attributes.options.filter((option) => typeof option === "string")
    : [];
  const blocked =
    block(context, row, "selected_program") ||
    (!options.length && "not_available");
  const key = commandKey(row, "selected_program");
  return `<label class="action device-program" data-device-role="selected_program">
    <span>${t(...labels.selected_program)}${blocked && blocked !== "busy" ? `<small>${reason(hass, blocked)}</small>` : ""}</span>
    <select aria-label="${t(...labels.selected_program)}" data-device-program="${key}" data-focus-key="${key}" ${blocked ? "disabled" : ""}>
      ${options.includes(source?.state) ? "" : `<option value="" selected disabled>—</option>`}
      ${options.map((option) => `<option value="${esc(option)}" ${option === source.state ? "selected" : ""}>${esc(programLabel(option, hass.language))}</option>`).join("")}
    </select></label>`;
}

export function deviceControls(context, row, detail = true) {
  const commands = usesDeviceControls(row)
    ? mode(context, row, detail) +
      (detail
        ? physical(context, row, "input") + physical(context, row, "output")
        : "")
    : detail && row.kind === "appliance"
      ? program(context, row)
      : "";
  return commands ? commands + announcement(context, row) : "";
}

export function haDeviceLink(hass, row) {
  if (!row.device_id) return "";
  const t = translate(hass);
  return `<a class="jump" data-focus-key="detail-ha-device" href="/config/devices/device/${encodeURIComponent(row.device_id)}">${icon("open-in-new")}${t("Gerät in Home Assistant", "Device in Home Assistant")}</a>`;
}

export function reconcileDeviceCommands(context) {
  const { rows, hass, deviceCommands } = context;
  for (const [id, event] of deviceCommands) {
    const row = rows.find((item) => item.id === id);
    if (
      !row ||
      row.entities[event.role] !== event.entity ||
      row.control_binding !== event.binding
    ) {
      clearTimeout(event.timer);
      deviceCommands.delete(id);
    } else if (
      event.awaiting &&
      deviceControlState(hass, row, event.role) === event.value
    ) {
      clearTimeout(event.timer);
      event.awaiting = false;
      event.busy = false;
      event.confirmed = true;
    } else if (
      event.confirmed &&
      deviceControlState(hass, row, event.role) !== event.value
    ) {
      deviceCommands.delete(id);
    }
  }
}

export async function executeDeviceControl(
  context,
  key,
  selection,
  render,
  refresh,
) {
  const { hass, inventory, rows, deviceCommands } = context;
  const [id, role, target] = JSON.parse(key);
  const value = selection ?? target;
  const row = rows.find((item) => item.id === id);
  if (
    !row ||
    block(context, row, role, value) ||
    (role !== "selected_program" && !binary(value))
  )
    return;
  const source = state(hass, row, role);
  const retry =
    role === "automation" &&
    value === "off" &&
    row.capabilities?.automation?.retry_release;
  if (source.state === value && !retry) return;
  const warning = confirmText(hass, row, role, value);
  if (
    warning &&
    !window.confirm(
      `${row.displayName} · ${translate(hass)(...labels[role])}\n${warning}`,
    )
  )
    return;

  const event = {
    role,
    value,
    entity: source.entity_id,
    binding: row.control_binding,
    busy: true,
  };
  deviceCommands.set(id, event);
  render();
  try {
    const result = await hass.callWS({
      type: "battery_manager/device_control",
      entry_id: inventory.entry_id,
      device_id: id,
      binding: row.control_binding,
      role,
      value,
      confirmed: Boolean(warning),
    });
    if (result?.state !== value) event.error = "feedback_timeout";
  } catch (error) {
    event.error = error?.code ?? "service_failed";
  }
  await refresh();
  if (deviceCommands.get(id) !== event) return;
  if (event.error) {
    event.busy = false;
  } else {
    event.awaiting = true;
    event.timer = setTimeout(() => {
      event.awaiting = false;
      event.busy = false;
      event.error = "feedback_timeout";
      render();
    }, 30000);
  }
  render();
}
