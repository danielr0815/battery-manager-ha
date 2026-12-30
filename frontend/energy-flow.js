import { esc } from "./shared.js";
import { quantity } from "./presentation.js";
import { translate } from "./panel-model.js";
import { balanceWatts } from "./supply-flow.js";

const symbols = {
  pv: '<circle cx="12" cy="12" r="4.5"/><path d="M12 1v3m0 16v3M1 12h3m16 0h3M4 4l2 2m12 12 2 2M4 20l2-2M18 6l2-2"/>',
  grid: '<path d="M5 22 11 2h2l6 20M4 7h16M2 12h20M6 20l10-8m2 8L8 12M4 7v2m16-2v2M2 12v2m20-2v2"/>',
  house: '<path d="m2 11 10-9 10 9M5 9v12h5v-7h4v7h5V9"/>',
  power:
    '<rect x="5" y="4" width="14" height="18" rx="3"/><path d="M10 1h4m-5 17h6m-6-4h6m-6-4h6"/>',
  hub: '<path d="m14 2-10 12h7l-1 8 10-12h-7z"/>',
  load: '<path d="M8 3v5m8-5v5M5 8h14v4a7 7 0 0 1-14 0zM12 19v3"/>',
  supply:
    '<rect x="2" y="2" width="20" height="20" rx="4"/><path d="m4 20 16-16M5 9c2-7 4 3 6-4m2 12h6"/>',
};

export function energyFlowGraph({ hass, main, powers: p, rows, supply: s }) {
  const t = translate(hass);
  const ids = main?.entities ?? {};
  const watt = (n) => {
    if (n == null) return "—";
    const value = Math.abs(n);
    // An arrow and a rounded "0 W" would contradict each other.
    if (value > 0 && value < 0.01) return "< " + quantity(hass, 0.01, "W", 2);
    return quantity(hass, value, "W", value < 1 ? 2 : 0);
  };
  const voltage = (n) => quantity(hass, n, "V", 1);
  const nodes = [];
  const paths = [];
  const notes = [];
  const hasAcBalance = ids.ac_grid && ids.ac_input && ids.ac_output;
  const hasAc = ids.ac_house || hasAcBalance || ids.house;
  const hasPSU = s.psu48 || s.psu24;
  const rail48 = s.psu48 || s.dcdc || ids.dc_exchange;
  const rail24 = s.psu24 || s.dcdc;
  const split = rail48 || rail24;
  const hasInverter = split || ids.ac_input || ids.ac_output;
  let missing = false;
  let usesFallback = false;
  const estimated = (role) => p.estimated?.has(role);
  function reading(value, format = watt) {
    if (value == null) missing = true;
    return value == null ? "—" : format(value);
  }
  function powerReading(value, fallback) {
    if (!fallback) return reading(value);
    usesFallback = true;
    return "≈ " + watt(value);
  }
  function node(id, col, row, label, value = "", icon = "", note = "") {
    nodes.push({ id, col, row, label, value, icon, note });
  }
  // The drawing direction is fixed. A negative reading reverses the arrow
  // and the particle together. Each path stops at its own measurement boundary.
  function path(id, from, to, watts, blocked = false) {
    paths.push({ id, from, to, watts: blocked ? undefined : watts });
  }
  if (ids.pv || ids.pv_generation || ids.ac_pv) {
    node("pv", 2, 1, "Solar", powerReading(p.pv, estimated("pv")), "pv");
    path("pv", "pv", "hub", p.pv, estimated("pv"));
  }
  if (ids.grid || (ids.grid_import && ids.grid_export)) {
    node(
      "grid",
      1,
      2,
      !estimated("grid") && p.grid < 0
        ? t("Einspeisung", "Export")
        : !estimated("grid") && p.grid > 0
          ? t("Netzbezug", "Import")
          : t("Netz", "Grid"),
      powerReading(p.grid, estimated("grid")),
      "grid",
    );
    path("grid", "grid", "hub", p.grid, estimated("grid"));
  }
  if (hasAc) {
    node(
      "house",
      3,
      2,
      t("AC-Last gesamt", "Total AC load"),
      powerReading(p.acTotal, estimated("acTotal")),
      "house",
    );
    path(
      "house",
      "house",
      "hub",
      -p.acTotal,
      s.acConflict || estimated("acTotal"),
    );
    if (!ids.ac_house && (!hasAcBalance || !ids.ac_pv))
      notes.push(
        t(
          "AC-Last anzeigen: Gesamtlastsensor oder Netz, AC-In, AC-Out und AC-Solarleistung zuordnen.",
          "To show total AC load, configure a total load meter or grid, AC-in, AC-out and AC solar power.",
        ),
      );
    if (
      !ids.ac_house &&
      p.ac_pv != null &&
      ids.ac_pv !== (ids.pv || ids.pv_generation || ids.ac_pv)
    )
      notes.push(
        t(
          "AC-Solarleistung in der AC-Bilanz",
          "AC solar production in the AC balance",
        ) +
          " · " +
          powerReading(p.ac_pv, estimated("ac_pv")),
      );
  }
  if (ids.power) {
    const soc = rows.find((row) => row.kind === "main")?.level;
    node(
      "power",
      hasInverter ? 1 : 2,
      3,
      p.power > 0
        ? t("Laden", "Charging")
        : p.power < 0
          ? t("Entladen", "Discharging")
          : t("Batterie", "Battery"),
      powerReading(p.power, estimated("power")),
      "power",
      soc == null ? "" : quantity(hass, soc, "%"),
    );
    path(
      "power",
      "power",
      hasInverter ? "inverterDc" : "hub",
      -p.power,
      estimated("power"),
    );
  }
  if (!nodes.length && !hasInverter && !ids.voltage24 && !ids.voltage48) return;
  if (nodes.length || hasInverter) node("hub", 2, 2, "", "", "hub");
  if (hasInverter) {
    const watts =
      ids.ac_input &&
      ids.ac_output &&
      ids.ac_input !== ids.ac_output &&
      !estimated("ac_input") &&
      !estimated("ac_output") &&
      Number.isFinite(p.ac_output)
        ? balanceWatts(p.ac_input, -p.ac_output)
        : undefined;
    node(
      "inverter",
      2,
      3,
      t("Wechselrichter", "Inverter"),
      reading(watts),
      "",
      watts > 0
        ? t("AC-Aufnahme", "AC draw")
        : watts < 0
          ? t("AC-Abgabe", "AC output")
          : "",
    );
    path("inverterAc", "hub", "inverter", watts);
  }
  if (hasPSU) {
    if (!hasAc) node("ac", 3, 2, "AC");
    if (hasAc) {
      node(
        "otherAc",
        3,
        3,
        t("AC-Hausverbrauch", "Household AC load"),
        s.otherAcEstimated ? powerReading(s.otherAc, true) : watt(s.otherAc),
      );
      path("otherAc", "house", "otherAc", s.otherAc, s.otherAcEstimated);
      notes.push(
        t(
          "AC-Last gesamt inklusive Netzteile. AC-Hausverbrauch ohne Netzteile.",
          "Total AC load includes the PSUs. Household AC load excludes them.",
        ),
      );
    }
  }
  function status(branch) {
    if (branch.conflict) return t("Widerspruch", "Conflict");
    return branch.on == null
      ? t("Unbestätigt", "Unconfirmed")
      : branch.on
        ? t("Ein", "On")
        : t("Aus", "Off");
  }
  function rail(volts, row, psu) {
    const bus = "rail" + volts;
    const name = "psu" + volts;
    const role = "voltage" + volts;
    const loadRole = "load" + volts;
    const load = s[loadRole];
    const loadEstimated = s[loadRole + "Estimated"];
    node(
      bus,
      2,
      row,
      ids[role] ? t(volts + "-V-Kreis", volts + " V rail") : volts + " V",
      ids[role] ? reading(p[role], voltage) : "",
      "",
      ids[role] && volts === 48 ? t("Batterie", "Battery") : "",
    );
    node(
      "load" + volts,
      1,
      row,
      t(volts + "-V-Last", volts + " V load"),
      s[loadRole + "Fallback"]
        ? powerReading(load, true)
        : loadEstimated
          ? "≈ " + watt(load)
          : watt(load),
      "load",
    );
    path(loadRole, bus, loadRole, load, loadEstimated);
    if (!psu) return;
    const values = [];
    if (ids[name])
      values.push("AC " + powerReading(psu.input, psu.inputFallback));
    if (ids["dc" + volts])
      values.push("DC " + powerReading(psu.output, psu.outputFallback));
    node(
      name,
      3,
      row,
      t(volts + "-V-Netzteil", volts + " V PSU"),
      values.join("\n"),
      "supply",
      status(psu),
    );
    path(
      name,
      hasAc ? "house" : "ac",
      name,
      psu.input,
      psu.conflict || s.acConflict || psu.inputFallback,
    );
    path(
      "dc" + volts,
      name,
      bus,
      psu.output,
      psu.conflict || (volts === 48 && s.dcConflict) || psu.outputFallback,
    );
  }
  if (rail48) {
    rail(48, 4, s.psu48);
    path(
      "exchange",
      "inverterDc",
      "rail48",
      p.dc_exchange,
      s.dcConflict || estimated("dc_exchange"),
    );
    if (ids.dc_exchange) {
      const direction =
        p.dc_exchange < 0
          ? t("Zum Batterieanschluss", "To battery junction")
          : p.dc_exchange > 0
            ? t("Zum 48-V-Kreis", "To 48 V circuit")
            : "";
      if (direction && !s.dcConflict)
        notes.push(
          p.dc_exchange < 0
            ? t(
                `${watt(p.dc_exchange)} vom 48-V-Kreis zum Batterieanschluss`,
                `${watt(p.dc_exchange)} from the 48 V circuit to the battery junction`,
              )
            : t(
                `${watt(p.dc_exchange)} vom Batterieanschluss zum 48-V-Kreis`,
                `${watt(p.dc_exchange)} from the battery junction to the 48 V circuit`,
              ),
        );
      node(
        "exchange",
        2,
        4,
        t("Austausch", "Exchange"),
        powerReading(p.dc_exchange, estimated("dc_exchange")),
        "",
        s.dcConflict ? "" : direction,
      );
    }
  }
  if (rail24) rail(24, 6, s.psu24);
  if (!rail48 && ids.voltage48)
    notes.push(
      t("Batteriespannung", "Battery voltage") +
        " · " +
        reading(p.voltage48, voltage),
    );
  if (!rail24 && ids.voltage24)
    notes.push(
      t("24-V-Spannung", "24 V circuit voltage") +
        " · " +
        reading(p.voltage24, voltage),
    );
  if (
    (s.load24Estimated && !s.load24Fallback) ||
    (s.load48Estimated && !s.load48Fallback)
  )
    notes.push(
      t(
        "≈ Geschätzte DC-Last aus Messwerten, Wirkungsgrad oder bestätigtem Aus.",
        "≈ Estimated DC load using readings, efficiency or a confirmed off state.",
      ),
    );
  if (s.dcdc) {
    const { input, output, conflict, inputFallback, outputFallback } = s.dcdc;
    node(
      "dcdc",
      2,
      5,
      "DC/DC",
      status(s.dcdc),
      "",
      t("48 auf 24 V", "48 to 24 V"),
    );
    path(
      "dcdc_input",
      "rail48",
      "dcdc",
      input,
      conflict || s.dcConflict || inputFallback,
    );
    path("dcdc_output", "dcdc", "rail24", output, conflict || outputFallback);
    if (ids.dcdc_input)
      node(
        "dcdc_input",
        1,
        5,
        t("Eingang", "Input"),
        powerReading(input, inputFallback),
      );
    if (ids.dcdc_output)
      node(
        "dcdc_output",
        3,
        5,
        t("Ausgang", "Output"),
        powerReading(output, outputFallback),
      );
  }
  if (s.conflict)
    notes.push(
      t(
        "Widersprüchliche Messwerte. Betroffene Pfeile sind ausgeblendet.",
        "Conflicting readings. Affected arrows are hidden.",
      ),
    );
  if (usesFallback)
    notes.push(
      t(
        "≈ Ersatzwert. Bei einer belegten Meldelücke rechnen wir ab 3 Minuten mit 0 W.",
        "≈ Fallback value. A confirmed reporting gap counts as 0 W after 3 minutes.",
      ),
    );
  if (missing)
    notes.push(
      t("— Messwert fehlt oder ist veraltet", "— Reading missing or stale"),
    );
  return { nodes, paths, notes, hasPSU, split };
}

function meter({ id, col, row, icon, label }) {
  const symbol = icon
    ? `<svg viewBox="0 0 24 24" aria-hidden="true">${symbols[icon]}</svg>`
    : "";
  const ac = id === "inverter" ? '<b class="inverter-ac">AC</b>' : "";
  const dc = id === "inverter" ? '<b class="inverter-dc">DC</b>' : "";
  const name =
    id === "inverter" && label === "Wechselrichter"
      ? "Wechsel<wbr>richter"
      : "";
  return `<div class="meter ${id}" ${id === "exchange" ? "" : `style="grid-area:${row}/${col}"`}><div class="port">${ac}${symbol}<span>${name}</span><strong></strong><small></small>${dc}</div></div>`;
}
function wire({ id }) {
  return `<g class="${id}" data-path="${id}">
    <marker id="tip-${id}" viewBox="0 0 10 10" markerWidth="10" markerHeight="10" markerUnits="userSpaceOnUse" refX="9" refY="5" orient="auto-start-reverse"><path d="M0 0 10 5 0 10 2.5 5Z"/></marker>
    <path class="link ${id}"/><path class="particle" pathLength="100"/>
  </g>`;
}
function text(element, value) {
  if (element.textContent !== value) element.textContent = value;
}

function route(a, b, backbone) {
  // The violet AC feed runs along the outside edge, past the other
  // consumers. Each separately metered PSU has its own final spur.
  if (backbone) {
    const r = Math.min(12, (backbone - a.right) / 2, (backbone - b.right) / 2);
    return `M${a.right} ${a.y} H${backbone - r} q${r} 0 ${r} ${r} V${b.y - r} q0 ${r} -${r} ${r} H${b.right}`;
  }
  if (Math.abs(a.x - b.x) < 1) {
    return a.y < b.y
      ? `M${a.x} ${a.bottom} V${b.top}`
      : `M${a.x} ${a.top} V${b.bottom}`;
  }
  return a.x < b.x
    ? `M${a.right} ${a.y} H${b.left}`
    : `M${a.left} ${a.y} H${b.right}`;
}

function batteryRoute(a, dc) {
  // Intersect the DC lead with the battery ellipse so the arrow stays
  // on a continuous diagonal even when the two columns nearly touch.
  const dx = dc.left - a.x;
  const dy = dc.y - a.y;
  const distance = Math.hypot(dx / (a.right - a.x), dy / (a.bottom - a.y));
  if (!Number.isFinite(distance) || distance <= 1) return `M${dc.left} ${dc.y}`;
  return `M${a.x + dx / distance} ${a.y + dy / distance} L${dc.left} ${dc.y}`;
}

function updatePath(group, { id, watts }) {
  const line = group.querySelector(".link");
  const sign = Math.sign(watts || 0);
  if (group.direction !== sign) {
    // When the flow reverses, mirror the animation clock as well as the
    // direction so the point turns around at its current position.
    if (group.direction && sign) {
      const current = group.querySelector(".particle").getAnimations()[0];
      if (current?.currentTime != null) {
        const period = current.effect.getTiming().duration;
        current.currentTime = period - (current.currentTime % period);
      }
    }
    group.direction = sign;
    line.classList.toggle("wire", !!sign);
    line.removeAttribute("marker-end");
    line.removeAttribute("marker-start");
    if (sign)
      line.setAttribute(
        sign > 0 ? "marker-end" : "marker-start",
        `url(#tip-${id})`,
      );
    group.classList.toggle("reverse", sign < 0);
  }
  const speed = sign
    ? 15 + Math.min(65, 20 * Math.log1p(Math.abs(watts) / 100))
    : 0;
  if (speed !== group.speed) {
    group.speed = speed;
    setSpeed(group);
  }
}

// A watt should travel equally fast on a short meter leg and on the long
// outer AC feed. Changing playbackRate preserves the current particle phase.
function setSpeed(group) {
  if (!group.speed || !group.lengthPx) return;
  const active = group.querySelector(".particle").getAnimations()[0];
  if (active) active.updatePlaybackRate(group.speed / group.lengthPx);
}

export class EnergyFlow {
  constructor(root) {
    this.root = root;
    this.resize = new ResizeObserver(() => this.layout());
  }
  destroy() {
    this.resize.disconnect();
  }
  update(context) {
    const data = energyFlowGraph(context);
    const root = this.root;
    root.hidden = !data;
    if (!data) {
      this.destroy();
      this.key = null;
      root.replaceChildren();
      return;
    }
    const { nodes, paths, notes, hasPSU, split } = data;
    const key = JSON.stringify([context.hass.language, nodes.map((n) => n.id)]);
    if (this.key !== key) {
      this.destroy();
      this.key = key;
      this.info = "";
      const t = translate(context.hass);
      root.innerHTML = `<h2>${t("Energiefluss jetzt", "Power now")}</h2>
      <div class="flow${hasPSU ? " with-ac" : ""}${split ? " extended" : ""}">
      <svg class="bus" aria-hidden="true">${paths.map(wire).join("")}</svg>
      ${nodes.map(meter).join("")}</div><div class="flow-notes"></div>`;
      this.diagram = root.querySelector(".flow");
      // CSS also restarts a particle when the OS turns reduced motion off.
      this.diagram.addEventListener("animationstart", (event) => {
        if (event.target.matches(".particle"))
          setSpeed(event.target.parentElement);
      });
      this.ports = new Map(
        nodes.map(({ id }) => [id, root.querySelector(`.meter.${id} .port`)]),
      );
      this.paths = paths.map((path) => ({
        ...path,
        group: root.querySelector(`[data-path="${path.id}"]`),
      }));
      this.resize.observe(this.diagram);
      for (const port of this.ports.values()) this.resize.observe(port);
    }
    for (const { id, label, value, note } of nodes) {
      const port = this.ports.get(id);
      text(port.querySelector("span"), label);
      text(port.querySelector("strong"), value);
      text(port.querySelector("small"), note);
      port.parentElement.toggleAttribute("data-missing", value === "—");
    }
    const info = notes.map((note) => `<small>${esc(note)}</small>`).join("");
    if (this.info !== info) {
      this.info = info;
      root.lastElementChild.innerHTML = info;
    }
    paths.forEach((path, index) => updatePath(this.paths[index].group, path));
  }
  layout() {
    const frame = this.diagram.getBoundingClientRect();
    const points = new Map();
    for (const [id, port] of this.ports) {
      const r = port.getBoundingClientRect();
      points.set(id, {
        x: r.left - frame.left + r.width / 2,
        y: r.top - frame.top + r.height / 2,
        top: r.top - frame.top - 3,
        bottom: r.bottom - frame.top + 3,
        left: r.left - frame.left - 3,
        right: r.right - frame.left + 3,
      });
      if (id === "inverter") {
        const dc = port.querySelector(".inverter-dc").getBoundingClientRect();
        points.set("inverterDc", {
          ...points.get(id),
          y: (dc.top + dc.bottom) / 2 - frame.top,
        });
      }
    }
    for (const { id, from, to, group } of this.paths) {
      const a = points.get(from),
        b = points.get(to);
      // The battery joins the left of the lower DC terminal. The shunt
      // connects below that terminal and keeps its own watt reading.
      const d =
        to === "inverterDc"
          ? batteryRoute(a, b)
          : route(a, b, id.startsWith("psu") ? frame.width - 3 : 0);
      for (const line of group.querySelectorAll(".link,.particle"))
        line.setAttribute("d", d);
      if (id === "exchange" && points.has(id)) {
        this.diagram.style.setProperty(
          "--shunt-y",
          `${(a.bottom + b.top) / 2}px`,
        );
      }
    }
    // Batch SVG geometry reads after all links have their final coordinates.
    const lengths = this.paths.map(({ group }) =>
      group.querySelector(".link").getTotalLength(),
    );
    this.paths.forEach(({ group }, i) => {
      group.lengthPx = lengths[i];
      // Keep at least one moving dot in view along long branches.
      const count = Math.max(1, Math.round(lengths[i] / 105));
      group.querySelector(".particle").style.strokeDasharray =
        "0.01 " + (100 / count - 0.01);
      setSpeed(group);
    });
  }
}
