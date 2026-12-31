// Feed-in readiness can be pending even for a sleeping, switched-off load.
// Keep the controller's interlock intact. Only suppress a display warning
// when both the off report and the absence of an actuator request are known.
function idle(execution, load) {
  const requests = execution?.actor_requests;
  return (
    execution?.phase === "idle" &&
    requests != null &&
    typeof requests === "object" &&
    !Array.isArray(requests) &&
    !Object.keys(requests).length &&
    !execution.check_at &&
    load?.active === false &&
    load.input_control?.input_on !== true &&
    !load.input_control?.charging &&
    !load.input_control?.charge_enable &&
    !load.charging_active &&
    !load.input_control?.meter_w &&
    !load.observed_power_w
  );
}

export function loadUnavailable(load) {
  return (
    load?.available === false &&
    !(load.manual_control === true && load.sources_available === true)
  );
}

export function confirmationPending(execution, load) {
  // Idle feed-in readiness alone is not a request for a manual device.
  if (
    load?.manual_control === true &&
    execution?.phase === "idle" &&
    execution.actor_requests &&
    !Object.keys(execution.actor_requests).length &&
    !execution.check_at
  )
    return false;
  return Boolean(
    !load?.device_disabled &&
    execution?.confirmation_pending &&
    !(idle(execution, load) && load.input_control?.input_on === false),
  );
}

// A latched warning alone is not a measurement. A missing reading during
// operation remains actionable, as does any recorded deviation.
export function powerIssue(load, warning = false) {
  if (load?.device_disabled || (!load?.power_warning && !warning)) return;
  const reading = load?.input_control?.meter_w;
  if (reading === null) {
    if (
      load.expected_power_w === null &&
      load.measured_power_w === null &&
      idle(load.execution, load)
    )
      return "offline";
    return load.measured_power_w != null
      ? "card_power_missing_latched"
      : "card_power_missing";
  }
  if (
    Number.isFinite(reading) &&
    (!load.active || reading !== load.measured_power_w)
  )
    return "card_power_latched";
  return "card_power_draw_differs_from_expectation";
}

export function offlineAppliance(hass, device) {
  const entity = (role) => hass.states?.[device.entities?.[role]];
  const reasons = entity("status")?.attributes?.recommendation?.reasons;
  const absent = (role) =>
    ["unknown", "unavailable"].includes(entity(role)?.state);
  return (
    device.kind === "appliance" &&
    entity("status")?.state === "unknown" &&
    entity("status")?.attributes?.observation_block === null &&
    Array.isArray(reasons) &&
    !reasons.some((r) =>
      ["observation_suspended", "supply_conflict"].includes(r),
    ) &&
    device.entities.power !== device.entities.detection &&
    entity("power")?.state === "unavailable" &&
    entity("detection")?.state === "unavailable" &&
    entity("remaining")?.state === "unknown" &&
    entity("expected_end")?.state === "unknown" &&
    (!device.entities.remaining_time || absent("remaining_time"))
  );
}
