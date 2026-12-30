import { qualityEntityEntry } from "./quality.js";

// Input and output have separate meters. A switch, a conversion efficiency
// or a planned hourly load can never substitute for either one.
const paths = [
  ["psu24", "psu24", "dc24", "support24"],
  ["psu48", "psu48", "dc48", "support48"],
  ["dcdc", "dcdc_input", "dcdc_output"],
];

// Subtracting decimal readings or converting kW to W can leave a few bits
// of rounding error. Scale to the actual operands, never to a fixed dead band.
export function balanceWatts(...terms) {
  if (!terms.every(Number.isFinite)) return;
  const total = terms.reduce((sum, term) => sum + term, 0);
  if (!Number.isFinite(total)) return;
  const roundoff = 4 * Number.EPSILON * Math.max(...terms.map(Math.abs));
  return Math.abs(total) <= roundoff ? 0 : total;
}

export function hasAcBalance(ids) {
  return Boolean(
    ids.ac_grid &&
    ids.ac_grid === ids.grid &&
    ids.ac_input &&
    ids.ac_output &&
    ids.ac_pv,
  );
}

export function supplyPaths(main) {
  const ids = main?.entities ?? {};
  return paths.filter(([name, input, output, status]) =>
    main && Object.hasOwn(main, "supply")
      ? Array.isArray(main.supply) && main.supply.includes(name)
      : ids[input] || ids[output] || (status && ids[status]),
  );
}

function feedback(hass, main, now) {
  const id = main?.entities?.quality;
  const quality = id && hass.states[id];
  const attrs = quality?.attributes;
  const publication = quality?.last_reported ?? quality?.last_updated;
  if (
    !quality?.state ||
    (quality.entity_id != null && quality.entity_id !== id) ||
    (publication != null && !(Date.parse(publication) <= now)) ||
    (attrs?.as_of != null && !(Date.parse(attrs.as_of) <= now)) ||
    ["unknown", "unavailable"].includes(quality.state) ||
    attrs?.restored ||
    attrs?.assumed_state ||
    attrs?.stale ||
    qualityEntityEntry(
      hass,
      id,
      hass.batteryManagerInventory?.entry_id,
      attrs?.quality_entry_id,
    ).blocked
  )
    return;
  return attrs?.supply?.feedback;
}

function readStatus(path, name, row, now, expire) {
  if (!row) return;
  // Same limits as rail_feedback.RAIL_REPORT_MAX_AGE and
  // dc24_stability.MAX_48_STATUS_AGE. The diagnostic reports Unix seconds.
  const maxAge = (name === "psu48" ? 15 : 65) * 60000;
  if (!Number.isFinite(row.reported_at)) return;
  const reported = Math.floor(row.reported_at * 1000);
  if (reported > now || now - reported > maxAge) return;
  expire(reported + maxAge + 1);
  if (row.status === "contradictory") path.conflict = true;
  if (
    row.status === "confirmed" &&
    !row.reason &&
    typeof row.state === "boolean" &&
    !row.assumed_state &&
    !row.restored &&
    (row.age_seconds == null ||
      (Number.isFinite(row.age_seconds) &&
        row.age_seconds >= 0 &&
        row.age_seconds * 1000 <= maxAge))
  )
    path.on = row.state;
}

function dcSide(path, side, efficiency) {
  const measured = path?.[side];
  if (Number.isFinite(measured)) {
    if (path[side + "Fallback"])
      return { watts: measured, estimated: true, fallback: true };
    return { watts: measured };
  }
  // An off device may consume standby power on AC. Only its contribution
  // to the DC circuit is assumed zero, and only for the estimated total.
  if (path?.on === false) return { watts: 0, estimated: true };
  if (!Number.isFinite(efficiency) || efficiency < 0.5 || efficiency >= 1)
    return {};
  const oppositeSide = side === "output" ? "input" : "output";
  const opposite = path?.[oppositeSide];
  if (!Number.isFinite(opposite) || path[oppositeSide + "Fallback"]) return {};
  return {
    watts: side === "output" ? opposite * efficiency : opposite / efficiency,
    estimated: true,
  };
}

function dcLoad(result, name, terms) {
  const total = balanceWatts(...terms.map(({ watts }) => watts));
  if (!Number.isFinite(total)) return;
  const estimated = terms.some((term) => term.estimated);
  if (total >= 0) {
    result[name] = total;
    if (estimated) result[name + "Estimated"] = true;
    if (terms.some((term) => term.fallback)) result[name + "Fallback"] = true;
  } else if (!estimated) {
    result.dcConflict = result.conflict = true;
  }
}

export function supplyFlow(
  hass,
  main,
  powers,
  now = Date.now(),
  expire = () => {},
) {
  const result = {};
  const ids = main?.entities ?? {};
  const allowed = Array.isArray(main?.supply_feedback)
    ? main.supply_feedback
    : [];
  const reports = allowed.length ? feedback(hass, main, now) : undefined;
  for (const [name, input, output] of supplyPaths(main)) {
    const path = {};
    for (const [side, role] of [
      ["input", input],
      ["output", output],
    ]) {
      if (!ids[role] || !Number.isFinite(powers[role])) continue;
      if (powers[role] < 0) path.conflict = true;
      else path[side] = powers[role];
      if (powers.estimated?.has(role)) path[side + "Fallback"] = true;
    }
    if (allowed.includes(name))
      readStatus(path, name, reports?.[name], now, expire);
    const observedInput = path.inputFallback ? undefined : path.input;
    const observedOutput = path.outputFallback ? undefined : path.output;
    if (
      powers.supplyConflicts?.includes(name) ||
      (path.on === false && (observedInput > 0 || observedOutput > 0)) ||
      balanceWatts(observedOutput, -observedInput) > 0
    )
      path.conflict = true;
    if (path.conflict) result.conflict = true;
    result[name] = path;
  }

  const { psu24, psu48, dcdc } = result;
  const ac = ids.ac_house || hasAcBalance(ids) ? powers.acTotal : undefined;
  const supplies = [psu24, psu48].filter(Boolean);
  // An old inventory cannot prove whether another PSU is hidden. Seeing both
  // input meters is sufficient in that case, seeing just one is not.
  if (
    supplies.length &&
    (main.psu_inputs_complete ?? supplies.length === 2) === true &&
    Number.isFinite(ac) &&
    supplies.every((path) => !path.conflict && Number.isFinite(path.input))
  ) {
    const other = balanceWatts(ac, ...supplies.map((path) => -path.input));
    const estimated =
      powers.estimated?.has("acTotal") ||
      supplies.some((path) => path.inputFallback);
    if (other >= 0) {
      result.otherAc = other;
      if (estimated) result.otherAcEstimated = true;
    } else if (!estimated) {
      result.acConflict = result.conflict = true;
    }
  }

  // The shunt sees the entire 48 V circuit, including the converter input.
  // Leave native demand open unless all constituent readings are known.
  if (main?.supply_complete === false || dcdc?.conflict) return result;
  const eta = main?.supply_efficiency;
  if (!psu48?.conflict && ids.dc_exchange) {
    const converter = dcSide(dcdc, "input", eta?.dcdc);
    dcLoad(result, "load48", [
      {
        watts: powers.dc_exchange,
        estimated: powers.estimated?.has("dc_exchange"),
        fallback: powers.estimated?.has("dc_exchange"),
      },
      dcSide(psu48, "output", eta?.psu48),
      { ...converter, watts: -converter.watts },
    ]);
  }
  if (!psu24?.conflict)
    dcLoad(result, "load24", [
      dcSide(psu24, "output", eta?.psu24),
      dcSide(dcdc, "output", eta?.dcdc),
    ]);
  return result;
}
