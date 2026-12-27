import { updateDisclosure } from "./dom.js";
import { quantity } from "./presentation.js";
import { qualityLocale } from "./quality-translations.js";
import { esc, num } from "./shared.js";
import { dateTimeFormat } from "./time.js";

const PERIODS = ["24", "72", "168"];
const PLAN_STATES = ["valid", "waiting", "recalculating", "expired", "error"];
const absentState = (state) => ["unknown", "unavailable"].includes(state);
const attrs = (entity) =>
  entity?.state !== "unavailable" ? entity?.attributes : undefined;
const disagree = (values) => values.some((value) => value !== values[0]);
const knownTimes = (...values) =>
  values.map(Date.parse).filter(Number.isFinite);
const percent = (value) => Number.isFinite(value) && value >= 0 && value <= 100;
const QUALITY_KEYS = [
  "quality_entry_id",
  "quality_entity",
  "planning_status_entity",
];

export function hasQualityContract(attributes) {
  return Boolean(
    attributes && QUALITY_KEYS.some((key) => Object.hasOwn(attributes, key)),
  );
}

function registryClaims(hass, entityId) {
  const entity = hass?.entities?.[entityId];
  const entries = hass?.devices?.[entity?.device_id]?.config_entries;
  const deviceEntries =
    Array.isArray(entries) &&
    entries.length &&
    entries.every((id) => typeof id === "string" && id)
      ? entries
      : [];
  return {
    direct: entity?.config_entry_id,
    deviceEntries,
    soleOwner: disagree(deviceEntries) ? undefined : deviceEntries[0],
  };
}

export function qualityEntityEntry(hass, entityId, ...reportedEntries) {
  const { direct, deviceEntries, soleOwner } = registryClaims(hass, entityId);
  const candidates = [direct, ...reportedEntries].filter(Boolean);
  const entryId = candidates[0] ?? soleOwner;
  // A shared device only corroborates an explicitly identified entity.
  const blocked =
    disagree(candidates) ||
    (deviceEntries.length > 0 && !deviceEntries.includes(entryId));
  return { entryId, blocked };
}

function publication(plan, planning, quality) {
  const metadata = plan?.attributes?.plan_metadata;
  const activations = knownTimes(
    metadata?.activated_at,
    planning?.last_valid_at,
    quality.planning?.last_valid_at,
  );
  const captures = knownTimes(
    metadata?.captured_at,
    planning?.phase === "published" ? planning.captured_at : undefined,
    quality.planning?.phase === "published"
      ? quality.planning.captured_at
      : undefined,
  );
  const [asOf] = knownTimes(quality.as_of);
  const id = activations[0] ?? captures[0];
  return {
    id,
    mismatch: disagree(activations) || disagree(captures) || asOf < id,
  };
}

// Discover registry and publication claims independently. A conflicting
// candidate must reach read(), which vetoes contradictory assignments.
export function claimsPlan(hass, id, attributes, entryId) {
  if (!entryId || !hasQualityContract(attributes)) return false;
  const { direct, soleOwner } = registryClaims(hass, id);
  return [direct, soleOwner, attributes.quality_entry_id].includes(entryId);
}

function planSource(
  hass,
  entryId,
  previousId,
  candidates,
  discoverUnregistered,
) {
  if (!entryId) return undefined;
  const states = hass?.states ?? {};
  const isMatch = (id) => claimsPlan(hass, id, states[id]?.attributes, entryId);
  if (isMatch(previousId)) return previousId;
  const candidate = candidates?.find(isMatch);
  if (candidate) return candidate;
  if (!candidates) return Object.keys(states).find(isMatch);
  if (discoverUnregistered) {
    return Object.keys(states).find(
      (id) =>
        id.startsWith("sensor.") &&
        !Object.hasOwn(hass.entities, id) &&
        isMatch(id),
    );
  }
}

// Each card owns its disclosure and period. Diagnostic updates can refresh
// that region without replacing plots, selections or HA websocket requests.
export class QualityDisplay {
  period = "all";

  applianceSource(hass, entryId, candidates, discoverUnregistered) {
    if (entryId !== this.applianceEntryId) {
      this.applianceEntryId = entryId;
      this.applianceSourceId = undefined;
      this.references = undefined;
    }
    const sourceId = planSource(
      hass,
      entryId,
      this.applianceSourceId,
      candidates,
      discoverUnregistered,
    );
    if (sourceId) this.applianceSourceId = sourceId;
    const source = hass?.states?.[this.applianceSourceId];
    return sourceId ||
      (absentState(source?.state) && !hasQualityContract(source?.attributes))
      ? source
      : undefined;
  }

  read(hass, plan, entityId = this.applianceSourceId ?? plan?.entity_id) {
    // Keep only links, never readings or permission, through HA placeholders.
    const live = plan?.attributes;
    const reuse =
      entityId &&
      entityId === this.referenceId &&
      absentState(plan?.state) &&
      !hasQualityContract(live);
    // A standalone presence link can survive even when plan attributes
    // disappear. The live link takes precedence over any remembered one.
    const references = reuse ? { ...this.references, ...live } : live;
    this.referenceId = entityId;
    const state = (key) => {
      const id = references?.[key];
      return typeof id === "string" && id ? hass?.states?.[id] : undefined;
    };
    const quality = state("quality_entity");
    const planning = state("planning_status_entity");
    const presence = state("presence_entity");
    const input = [
      hass?.language,
      hass?.config?.time_zone,
      plan,
      hass?.entities,
      hass?.devices,
      quality,
      planning,
      presence,
    ];
    this.changed = input.some((value, i) => value !== this.input?.[i]);
    this.input = input;
    const qualityAttributes = attrs(quality);
    const modern = hasQualityContract(references);
    const planningKnown = PLAN_STATES.includes(planning?.state);
    // The availability sensor can legitimately be "unknown" before its first
    // observation while still publishing current measurements and diagnostics.
    const qualityKnown =
      percent(num(quality?.state)) ||
      (quality?.state === "unknown" &&
        Object.keys(qualityAttributes ?? {}).length > 0);
    const assignments = [
      qualityEntityEntry(hass, entityId, references?.quality_entry_id),
      ...[
        ["planning_status_entity", planning],
        ["quality_entity", quality],
      ].map(([key, entity]) =>
        qualityEntityEntry(
          hass,
          references?.[key],
          entity?.attributes?.entry_id,
          entity?.attributes?.quality_entry_id,
        ),
      ),
    ];
    const entryIds = assignments.map(({ entryId }) => entryId).filter(Boolean);
    const wrongEntry =
      modern &&
      (assignments.some(({ blocked }) => blocked) || disagree(entryIds));
    this.references =
      modern && !wrongEntry && assignments[0].entryId
        ? Object.fromEntries(
            [...QUALITY_KEYS, "presence_entity"].map((key) => [
              key,
              key === "quality_entry_id"
                ? assignments[0].entryId
                : references[key],
            ]),
          )
        : undefined;
    const owner = qualityEntityEntry(
      hass,
      references?.presence_entity,
      presence?.attributes?.entry_id,
      presence?.attributes?.quality_entry_id,
    );
    const presenceMismatch =
      owner.blocked ||
      (owner.entryId && entryIds.length && owner.entryId !== entryIds[0]);
    const currentPresence =
      wrongEntry || presenceMismatch || absentState(presence?.state)
        ? undefined
        : presence?.attributes?.presence;
    const details = wrongEntry ? {} : (qualityAttributes ?? {});
    const currentPlanning =
      planningKnown && !wrongEntry ? attrs(planning) : undefined;
    const qualityPlanning = details.planning;
    const qualityStatus = qualityPlanning?.status;
    const goByQuality =
      !currentPlanning ||
      (planning.state === "valid" &&
        PLAN_STATES.includes(qualityStatus) &&
        qualityStatus !== "valid");
    const status = goByQuality ? qualityStatus : planning.state;
    const published = publication(plan, currentPlanning, details);
    this.publication = modern ? published.id : undefined;
    const invalid =
      Boolean(this.applianceSourceId && !plan) ||
      absentState(plan?.state) ||
      wrongEntry ||
      (modern &&
        (planning?.state !== "valid" ||
          !qualityKnown ||
          qualityStatus !== "valid" ||
          published.mismatch));
    const validityChanged = invalid !== this.invalid;
    this.invalid = invalid;
    this.info = {
      ...details,
      planning: goByQuality ? qualityPlanning : currentPlanning,
      status: invalid && status === "valid" ? undefined : status,
      presence: currentPresence,
    };
    return validityChanged;
  }

  plan(state) {
    if (!state || !this.invalid || absentState(state.state)) return state;
    return { ...state, state: "unavailable" };
  }

  markup(hass) {
    return `<div id="live-quality">${this.content(hass)}</div>`;
  }

  content(hass) {
    return renderQuality(hass, this.info ?? {}, this.invalid, this.period);
  }

  update(card) {
    if (this.changed) this.refresh(card);
  }

  refresh(card) {
    const region = card.shadowRoot.getElementById("live-quality");
    if (!region) return;
    updateDisclosure(region, this.content(card._hass));
    this.bind(card);
  }

  bind(card) {
    card.shadowRoot
      .getElementById("quality-period")
      ?.addEventListener("change", (event) => {
        this.period = event.target.value;
        this.refresh(card);
      });
  }
}

function renderQuality(hass, info, invalid, period) {
  const { text, code } = qualityLocale(hass);
  const t = (key) => esc(text(key));
  const clock = dateTimeFormat(hass, {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    timeZoneName: "shortOffset",
  });
  const at = (value) => {
    const date = typeof value === "number" ? value * 1000 : Date.parse(value);
    return Number.isFinite(date) ? clock.format(date) : "—";
  };
  const number = (value, unit, signed = false) => {
    if (!Number.isFinite(value) || (unit === "%" && !percent(value)))
      return "—";
    return `${signed && value > 0 ? "+" : ""}${quantity(hass, value, unit, 2)}`;
  };
  const rows = (items) =>
    `<dl>${items.map(([label, value]) => `<dt>${t(label)}</dt><dd>${esc(value)}</dd>`).join("")}</dl>`;
  const section = (title, body) =>
    `<section class="quality-section"><h3>${t(title)}</h3>${body}</section>`;
  const disclosure = (title, body) =>
    `<details class="quality-section" data-view-key="quality-${title}"><summary>${t(title)}</summary>${body}</details>`;
  const p = info.planning;
  const s = info.supply;
  const a = info.archive;
  const handover = info.presence?.handover === "waiting";
  const status = info.status ? code(info.status) : text("unknown");
  const reason = p?.reason === "pv_forecast" ? "pv_evidence" : p?.reason;
  const current =
    p || info.status
      ? section(
          "planning",
          rows([
            ["status", status],
            ...(invalid
              ? [
                  ["reason", code(reason)],
                  ["input", code(p?.input)],
                ]
              : []),
            ...(p?.phase ? [["phase", code(p.phase)]] : []),
            ...(p?.captured_at ? [["captured_at", at(p.captured_at)]] : []),
            ...(p?.rejected_at ? [["rejected_at", at(p.rejected_at)]] : []),
            ...(p?.last_rejection?.boundary
              ? [["boundary", at(p.last_rejection.boundary)]]
              : []),
            ["last_valid_at", at(p?.last_valid_at)],
            ["duration_ms", number(p?.duration_ms, "ms")],
            ...(p?.recovered_at
              ? [
                  ["recovered_at", at(p.recovered_at)],
                  ["recovery_s", number(p.recovery_s, "s")],
                ]
              : []),
          ]),
        )
      : "";
  const entityName = (id) =>
    hass?.states?.[id]?.attributes?.friendly_name ?? id ?? "—";
  const channels = (data, kind, describe) => {
    const values = Object.entries(data ?? {}).filter(
      ([, row]) => row && typeof row === "object",
    );
    if (!values.length) return "";
    return `<h4>${t(kind)}</h4><ul class="quality-channels">${values
      .map(
        ([key, row]) =>
          `<li><strong>${esc(code(key))}</strong>${rows([
            ...describe(row),
            ["status", code(row.status)],
            ...(row.reason ? [["reason", code(row.reason)]] : []),
            ["age", number(row.age_seconds, "s")],
            ["reported_at", at(row.reported_at)],
          ])}</li>`,
      )
      .join("")}</ul>`;
  };
  const measurement = channels(s?.measurements, "measurements", (row) => [
    ["name", entityName(row.entity_id)],
    ["unit", row.unit || "—"],
    ["power", number(row.status === "valid" ? row.power_w : null, "W")],
  ]);
  const physical = channels(s?.feedback, "feedback", (row) => [
    ["name", entityName(row.binding || row.entity_id)],
    [
      "power_state",
      typeof row.state === "boolean" ? code(row.state ? "on" : "off") : "—",
    ],
  ]);
  const stability =
    !invalid && s?.stability?.enabled
      ? rows([
          ["pv_qualification", code(s.stability.pv_qualification)],
          ["psu48_qualification", code(s.stability.psu48_qualification)],
        ])
      : "";
  const estimate =
    !invalid && s?.psu48_power_source === "estimate"
      ? `<h4>${t("estimate")}</h4><p>${esc(number(s.estimated_power_w, "W"))} · ${t("estimate_note")}</p>`
      : "";
  const intervals = Array.isArray(s?.deficit_intervals)
    ? s.deficit_intervals.filter(Boolean)
    : [];
  const deficit =
    !invalid && (Number.isFinite(s?.deficit_total_wh) || intervals.length)
      ? `<h4>${t("deficit")} · ${esc(number(s.deficit_total_wh, "Wh"))}</h4><p>${t("deficit_note")}</p>${
          intervals.length
            ? `<ul class="quality-channels" data-deficit-intervals>${intervals
                .map(
                  (row) =>
                    `<li><strong>${esc(number(row.unserved_dc_wh, "Wh"))}</strong>${rows(
                      [
                        ["period", `${at(row.start)} – ${at(row.end)}`],
                        ["reason", code(row.reason)],
                        ["basis", code(row.basis)],
                      ],
                    )}</li>`,
                )
                .join("")}</ul>`
            : ""
        }`
      : "";
  const supply = [estimate, deficit, measurement, physical, stability].join("");
  const archive = a
    ? section(
        "archive",
        rows([
          ["status", code(a.restore_status)],
          ["restore_total_ms", number(a.restore_total_ms, "ms")],
          ["restore_validate_ms", number(a.restore_validate_ms, "ms")],
          ...(a.last_error ? [["last_error", a.last_error]] : []),
        ]),
      )
    : "";
  const stamp = info.as_of
    ? `<p>${t("as_of")} · ${esc(at(info.as_of))}</p>`
    : "";
  const warnings = ["storage_error", "observation_error"]
    .map((key) => (info[key] ? `<p>${t(key)} · ${esc(info[key])}</p>` : ""))
    .join("");
  const history = info.windows
    ? disclosure("history", renderHistory(info, period, t, number))
    : "";
  return `<details class="quality-details" data-view-key="operating-quality">
    <summary><span>${t("title")}</span><span class="quality-status" data-quality-status>${esc(status)}</span></summary>
    <div class="quality-body">${stamp}${warnings}${current}${history}${supply ? disclosure("supply", supply) : ""}${archive}${current || supply || archive || history ? "" : `<p>${t("missing")}</p>`}</div>
  </details>${handover ? `<p class="quality-handover" data-quality-handover>${t("waiting_handover")}</p>` : ""}`;
}

const HISTORY_GROUPS = [
  [
    "planning",
    [
      ["availability_pct", "%"],
      ["observed_s", "h"],
      ["gap_s", "h"],
      ["unavailable_s", "h"],
      ["attempts"],
      ["rejections"],
      ["retries"],
      ["interruptions"],
      ["recoveries"],
      ["planning_avg_ms", "ms"],
      ["recovery_avg_s", "s"],
    ],
  ],
  [
    "accuracy",
    [
      ["soc_samples"],
      ["soc_mae_pp", "pp"],
      ["soc_bias_pp", "pp", true],
      ["ac_mae_w", "W"],
      ["ac_bias_w", "W", true],
      ["ac_coverage_pct", "%"],
      ["grid_mae_w", "W"],
      ["grid_bias_w", "W", true],
      ["grid_coverage_pct", "%"],
    ],
  ],
  [
    "supply",
    [
      ["measurement_pct", "%"],
      ["confirmation_pct", "%"],
      ["estimate_avg_w", "W"],
      ["deficit_avg_wh", "Wh"],
    ],
  ],
  ["actuators", [["requests"], ["switches"], ["failures"], ["cancellations"]]],
  ["presence", [["absences"], ["visits"], ["returns"], ["ignored"]]],
  [
    "archive",
    [
      ["restore_avg_ms", "ms"],
      ["validation_avg_ms", "ms"],
      ["archive_errors"],
      ["archive_write_errors"],
      ["released_events"],
    ],
  ],
];

function renderHistory(info, selected, t, number) {
  const periods = PERIODS.includes(selected) ? [selected] : PERIODS;
  const row = (key, label, values) =>
    `<tr data-quality-metric="${esc(key)}"><th scope="row">${label}</th>${values.map((value, i) => `<td data-period="${periods[i]} h">${esc(value)}</td>`).join("")}</tr>`;
  const group = (title, content) =>
    `<tbody><tr class="quality-group"><th scope="rowgroup" colspan="${periods.length + 1}">${title}</th></tr>${content}</tbody>`;
  const totals = (period, key, unit, signed) => {
    const window = info.windows?.[period];
    const value = window?.[key];
    if (unit !== "h") return number(value, unit, signed);
    if (key === "gap_s" && Number.isFinite(window?.observed_s)) {
      return number(
        Math.max(0, Number(period) - window.observed_s / 3600),
        "h",
      );
    }
    return number(Number.isFinite(value) ? value / 3600 : null, "h");
  };
  const compare = HISTORY_GROUPS.map(([title, metrics]) =>
    group(
      t(title),
      metrics
        .map(([key, unit, signed]) =>
          row(
            key,
            t(key),
            periods.map((period) => totals(period, key, unit, signed)),
          ),
        )
        .join(""),
    ),
  ).join("");
  const learning = ["ac", "dc"]
    .map((path) =>
      group(
        `${t("learning")} · ${path.toUpperCase()}`,
        [
          ["samples"],
          ["coverage_pct", "%"],
          ["mae_w", "W"],
          ["bias_w", "W", true],
        ]
          .map(([key, unit, signed]) =>
            row(
              `learning_${path}_${key}`,
              t(key),
              periods.map((period) =>
                number(info.learning?.[period]?.[path]?.[key], unit, signed),
              ),
            ),
          )
          .join(""),
      ),
    )
    .join("");
  return `<label class="quality-period" for="quality-period">${t("window")}<select id="quality-period" data-focus-key="quality-period"><option value="all" ${selected === "all" ? "selected" : ""}>${t("compare")}</option>${PERIODS.map((period) => `<option value="${period}" ${selected === period ? "selected" : ""}>${period} h</option>`).join("")}</select></label>
    <p>${t("unknown_note")}</p><table aria-label="${t("history")}" data-quality-windows><thead><tr><th scope="col">${t("metric")}</th>${periods.map((period) => `<th scope="col">${period} h</th>`).join("")}</tr></thead>${compare}${learning}</table>`;
}
