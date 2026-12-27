import { localize } from "./translations.js";

const text = {
  title: ["Operating quality", "Betriebsqualität"],
  unknown: ["Unknown", "Unbekannt"],
  missing: [
    "Live quality diagnostics are unavailable.",
    "Live-Diagnosen zur Betriebsqualität sind nicht verfügbar.",
  ],
  as_of: ["Diagnostics as of", "Diagnosestand"],
  waiting_handover: [
    "Vacation handover is waiting for a door opening",
    "Urlaubsübergabe wartet auf eine Türöffnung",
  ],
  planning: ["Planning", "Planung"],
  status: ["Status", "Zustand"],
  reason: ["Reason", "Ursache"],
  input: ["Affected input", "Betroffene Eingabe"],
  phase: ["Phase", "Phase"],
  captured_at: ["Inputs captured", "Eingaben aufgenommen"],
  rejected_at: ["Last rejection", "Letzte Verwerfung"],
  boundary: ["Validity limit", "Gültigkeitsgrenze"],
  last_valid_at: ["Last active plan", "Letzter aktiver Plan"],
  recovered_at: ["Recovered at", "Wieder verfügbar seit"],
  duration_ms: ["Calculation time", "Rechenzeit"],
  recovery_s: ["Recovery time", "Erholungsdauer"],
  supply: ["Supply", "Versorgung"],
  measurements: ["Power measurements", "Leistungsmessungen"],
  feedback: ["Physical source feedback", "Physische Quellenrückmeldung"],
  reported_at: ["Reported at", "Gemeldet um"],
  name: ["Entity", "Entität"],
  age: ["Report age", "Alter der Meldung"],
  unit: ["Reported unit", "Gemeldete Einheit"],
  power: ["Power", "Leistung"],
  power_state: ["Reported state", "Gemeldeter Zustand"],
  pv_qualification: ["PV takeover eligibility", "Eignung zur PV-Übernahme"],
  psu48_qualification: [
    "48 V supply eligibility",
    "Eignung der 48-V-Versorgung",
  ],
  estimate: [
    "Estimated 48 V supply power",
    "Geschätzte Leistung des 48-V-Netzteils",
  ],
  estimate_note: [
    "Conditional calculation from the active plan.",
    "Bedingte Berechnung aus dem aktiven Plan.",
  ],
  deficit: [
    "Forecast DC energy shortfall",
    "Prognostiziertes DC-Energiedefizit",
  ],
  deficit_note: [
    "Simulated shortfall in the active plan. A real outage would require separate evidence.",
    "Simuliertes Defizit im aktiven Plan. Ein tatsächlicher Ausfall erfordert einen gesonderten Nachweis.",
  ],
  period: ["Period", "Zeitraum"],
  basis: ["Basis", "Grundlage"],
  archive: ["Archive", "Archiv"],
  restore_total_ms: ["Restore time", "Wiederherstellungsdauer"],
  restore_validate_ms: ["Validation time", "Validierungsdauer"],
  last_error: ["Last archive error", "Letzter Archivfehler"],
  storage_error: [
    "Quality history storage error",
    "Speicherfehler im Qualitätsverlauf",
  ],
  observation_error: [
    "Quality observation error",
    "Fehler bei der Qualitätsbeobachtung",
  ],
  history: ["History", "Verlauf"],
  window: ["Time window", "Zeitfenster"],
  compare: ["Compare all windows", "Alle Zeitfenster vergleichen"],
  metric: ["Metric", "Messgröße"],
  unknown_note: [
    "A dash indicates missing evidence. Signed errors are forecast minus measurement.",
    "Ein Strich kennzeichnet fehlende Nachweise. Abweichungen mit Vorzeichen sind Prognose minus Messwert.",
  ],
  availability_pct: [
    "Forecast availability during observation",
    "Prognoseverfügbarkeit während der Beobachtung",
  ],
  observed_s: ["Observed time", "Beobachtete Zeit"],
  gap_s: ["Time without observation", "Zeit ohne Beobachtung"],
  unavailable_s: ["Observed forecast downtime", "Beobachteter Prognoseausfall"],
  attempts: ["Planning attempts", "Planungsversuche"],
  rejections: ["Rejected plans", "Verworfene Pläne"],
  retries: ["Retries", "Wiederholungen"],
  interruptions: ["Interruptions", "Unterbrechungen"],
  recoveries: ["Recoveries", "Erholungen"],
  planning_avg_ms: ["Mean calculation time", "Mittlere Rechenzeit"],
  recovery_avg_s: ["Mean recovery time", "Mittlere Erholungsdauer"],
  soc_samples: [
    "SOC readings with a prior forecast",
    "SOC-Messungen mit vorheriger Prognose",
  ],
  soc_mae_pp: ["SOC · mean absolute error", "SOC · mittlerer absoluter Fehler"],
  soc_bias_pp: ["SOC · signed error", "SOC · Abweichung mit Vorzeichen"],
  ac_mae_w: [
    "AC consumption · mean absolute error",
    "AC-Verbrauch · mittlerer absoluter Fehler",
  ],
  ac_bias_w: [
    "AC consumption · signed error",
    "AC-Verbrauch · Abweichung mit Vorzeichen",
  ],
  ac_coverage_pct: [
    "AC consumption · compared share",
    "AC-Verbrauch · verglichener Anteil",
  ],
  grid_mae_w: [
    "Grid import · mean absolute error",
    "Netzbezug · mittlerer absoluter Fehler",
  ],
  grid_bias_w: [
    "Grid import · signed error",
    "Netzbezug · Abweichung mit Vorzeichen",
  ],
  grid_coverage_pct: [
    "Grid import · compared share",
    "Netzbezug · verglichener Anteil",
  ],
  measurement_pct: [
    "Complete supply measurements",
    "Vollständige Versorgungsmessungen",
  ],
  confirmation_pct: [
    "Confirmed 48 V source feedback",
    "Bestätigte 48-V-Quellenrückmeldungen",
  ],
  estimate_avg_w: [
    "Mean estimated 48 V supply power",
    "Mittlere geschätzte 48-V-Netzteilleistung",
  ],
  deficit_avg_wh: [
    "Mean forecast DC shortfall",
    "Mittleres prognostiziertes DC-Defizit",
  ],
  requests: ["Actuator requests", "Aktoraufträge"],
  switches: ["Observed switching events", "Beobachtete Schaltvorgänge"],
  failures: ["Actuator failures", "Fehlgeschlagene Aktoraufträge"],
  cancellations: ["Cancelled actuator requests", "Abgebrochene Aktoraufträge"],
  presence: ["Presence", "Anwesenheit"],
  absences: ["Absences", "Abwesenheiten"],
  visits: ["Visits", "Besuche"],
  returns: ["Returns", "Rückkehr"],
  ignored: ["Ignored signals", "Ignorierte Meldungen"],
  learning: [
    "Learning from published profiles",
    "Lernen aus veröffentlichten Profilen",
  ],
  samples: ["Samples", "Stichproben"],
  coverage_pct: ["Time coverage", "Zeitabdeckung"],
  mae_w: ["Mean absolute error", "Mittlerer absoluter Fehler"],
  bias_w: ["Signed error", "Abweichung mit Vorzeichen"],
  archive_errors: ["Archive errors", "Archivfehler"],
  archive_write_errors: ["Archive write errors", "Archivschreibfehler"],
  released_events: ["Archive events released", "Freigegebene Archivereignisse"],
  restore_avg_ms: ["Mean restore time", "Mittlere Wiederherstellungsdauer"],
  validation_avg_ms: ["Mean validation time", "Mittlere Validierungsdauer"],
  actuators: ["Actuators", "Aktoren"],
  accuracy: [
    "Published forecasts versus measurements",
    "Veröffentlichte Prognosen im Messvergleich",
  ],
};

const codes = {
  load_shadow: [
    "Reference plan without the additional load",
    "Vergleichsplan ohne die Zusatzlast",
  ],
  baseline: ["Baseline plan", "Basisplan"],
  standard: ["Standard planning", "Standardplanung"],
  reserve: ["Reserve planning", "Reserveplanung"],
  ess_import_target: [
    "ESS grid import target",
    "ESS-Sollwert für den Netzbezug",
  ],
  net_grid_topology_unavailable: [
    "Grid meter configuration is unavailable or conflicting",
    "Netzmessung ist nicht verfügbar oder widersprüchlich zugeordnet",
  ],
  conditional: [
    "With conditional supply estimate",
    "Mit bedingter Versorgungsschätzung",
  ],
  conservative: ["Conservative forecast", "Konservative Prognose"],
  valid: ["Valid", "Gültig"],
  waiting: ["Waiting for inputs", "Wartet auf Eingaben"],
  recalculating: ["Recalculating", "Neuberechnung"],
  expired: ["Expired", "Abgelaufen"],
  error: ["Error", "Fehler"],
  startup: ["Startup", "Start"],
  capture: ["Input capture", "Datenerfassung"],
  calculate: ["Calculation", "Berechnung"],
  authority: ["Validation before control", "Prüfung vor Steuerung"],
  actuation: ["Actuation", "Steuerung"],
  publication: ["Publication", "Veröffentlichung"],
  published: ["Published", "Veröffentlicht"],
  source_change: ["Supply source changed", "Versorgungsquelle hat gewechselt"],
  soc_missing: [
    "Battery charge reading unavailable",
    "Batterieladezustand nicht verfügbar",
  ],
  soc_threshold: [
    "Battery charge crossed a protection threshold",
    "Ladezustand hat eine Schutzschwelle überschritten",
  ],
  soc_drift: [
    "Battery charge changed during calculation",
    "Ladezustand änderte sich während der Berechnung",
  ],
  soc_coordinate: [
    "Battery charge reference changed",
    "Bezug des Ladezustands hat sich geändert",
  ],
  pv_missing: ["PV forecast unavailable", "PV-Prognose nicht verfügbar"],
  pv_evidence: ["PV evidence changed", "PV-Nachweis hat sich geändert"],
  pv_evidence_lost: [
    "PV evidence no longer valid",
    "PV-Nachweis ist nicht mehr gültig",
  ],
  price_boundary: [
    "Electricity price interval changed",
    "Strompreisintervall hat gewechselt",
  ],
  price_evidence: [
    "Electricity price data changed or became unavailable during calculation",
    "Strompreisdaten haben sich während der Berechnung geändert oder sind nicht mehr verfügbar",
  ],
  profile_evidence: [
    "The consumption profile changed during calculation",
    "Das Verbrauchsprofil hat während der Berechnung gewechselt",
  ],
  time_boundary: [
    "Planning interval changed",
    "Planungsintervall hat gewechselt",
  ],
  plan_expired: [
    "Plan exceeded its validity period",
    "Gültigkeitsdauer des Plans überschritten",
  ],
  unexpected: ["Unexpected planning error", "Unerwarteter Planungsfehler"],
  soc: ["Battery charge", "Batterieladezustand"],
  pv_forecast: ["PV forecast", "PV-Prognose"],
  pv_date: ["PV forecast dates", "Datumsbezug der PV-Prognose"],
  pv_daily_credit: ["Daily PV evidence", "Tagesnachweis für PV"],
  pv_hourly: ["Hourly PV evidence", "Stundennachweis für PV"],
  market_price: ["Electricity price", "Strompreis"],
  consumption_profile: ["Consumption profile", "Verbrauchsprofil"],
  slot: ["Planning interval", "Planungsintervall"],
  plan_age: ["Plan age", "Alter des Plans"],
  supply: ["Supply", "Versorgung"],
  ready: ["Ready", "Bereit"],
  pending: ["Restoring", "Wiederherstellung läuft"],
  idle: ["Idle", "Inaktiv"],
  failed: ["Failed", "Fehlgeschlagen"],
  cancelled: ["Cancelled", "Abgebrochen"],
  pv: ["PV generation", "PV-Erzeugung"],
  battery: ["Battery terminal power", "Leistung an der Batterie"],
  grid_import: ["Grid import", "Netzbezug"],
  ac_in: ["AC input L1", "AC-Eingang L1"],
  ac_out: ["AC output L1", "AC-Ausgang L1"],
  grid_setpoint: ["Grid import setpoint", "Sollwert Netzbezug"],
  ess_override: ["ESS grid import override", "ESS-Vorgabe für Netzbezug"],
  psu24: ["24 V power supply", "24-V-Netzteil"],
  psu48: ["48 V power supply", "48-V-Netzteil"],
  dcdc: ["DC/DC converter", "DC/DC-Wandler"],
  confirmed: ["Confirmed", "Bestätigt"],
  unconfirmed: ["Unconfirmed", "Unbestätigt"],
  missing: ["Missing", "Fehlt"],
  invalid: ["Invalid", "Ungültig"],
  stale: ["Stale", "Veraltet"],
  contradictory: ["Conflicting", "Widersprüchlich"],
  on: ["On", "Ein"],
  off: ["Off", "Aus"],
  not_configured: ["Not configured", "Nicht konfiguriert"],
  shared_binding: [
    "Sensor assigned to several inputs",
    "Sensor mehreren Eingängen zugewiesen",
  ],
  state_missing: ["Entity has no state", "Entität hat keinen Zustand"],
  unknown: ["State is unknown", "Zustand ist unbekannt"],
  unavailable: ["Entity is unavailable", "Entität ist nicht verfügbar"],
  assumed_state: ["State is assumed", "Zustand wird angenommen"],
  restored: ["Restored state", "Wiederhergestellter Zustand"],
  stale_report: ["Report is too old", "Meldung ist zu alt"],
  future_report: [
    "Report is dated in the future",
    "Meldung liegt in der Zukunft",
  ],
  negative_generation: ["Negative PV generation", "Negative PV-Erzeugung"],
  no_accepted_report: ["No accepted report", "Keine akzeptierte Meldung"],
  invalid_unit: ["Unsupported unit", "Nicht unterstützte Einheit"],
  invalid_value: ["Invalid reading", "Ungültiger Messwert"],
  feedback_not_configured: [
    "Feedback is not configured",
    "Rückmeldung ist nicht konfiguriert",
  ],
  feedback_ineligible: [
    "Feedback channel is ineligible",
    "Rückmeldekanal ist ungeeignet",
  ],
  feedback_unconfirmed: [
    "Feedback is unconfirmed",
    "Rückmeldung ist unbestätigt",
  ],
  command_unconfirmed: [
    "Command is unconfirmed",
    "Schaltauftrag ist unbestätigt",
  ],
  actor_unconfirmed: [
    "Actuator state is unconfirmed",
    "Aktorzustand ist unbestätigt",
  ],
  actor_disagrees: [
    "Feedback differs from actuator state",
    "Rückmeldung widerspricht dem Aktorzustand",
  ],
  report_predates_transition: [
    "Report predates the last transition",
    "Meldung stammt von vor dem letzten Wechsel",
  ],
  qualified: ["Qualified", "Geeignet"],
  source_unconfirmed: [
    "Source state is unconfirmed",
    "Quellenzustand ist unbestätigt",
  ],
  source_recovered: ["Source recovered", "Quelle wieder verfügbar"],
  missing_measurement: ["Measurement missing", "Messung fehlt"],
  measurement_gap: ["Measurement gap", "Messlücke"],
  converter_capacity: [
    "Converter capacity is insufficient",
    "Wandlerkapazität reicht nicht aus",
  ],
  pv_below_threshold: [
    "PV generation below threshold",
    "PV-Erzeugung unter der Schwelle",
  ],
  plan_margin: [
    "Insufficient reserve in plan",
    "Reserve im Plan reicht nicht aus",
  ],
  battery_margin: [
    "Battery reserve is insufficient",
    "Batteriereserve reicht nicht aus",
  ],
  plan_evidence_missing: ["Missing plan evidence", "Planungsnachweis fehlt"],
  grid_load_deviation: [
    "Grid power deviated from load",
    "Netzleistung wich von Last ab",
  ],
  ess_measurement_binding: [
    "ESS measurement binding is invalid",
    "ESS-Messzuordnung ist ungültig",
  ],
  ess_measurement_missing: ["ESS measurement missing", "ESS-Messwert fehlt"],
  ess_solar_path_unproven: [
    "ESS solar path is unconfirmed",
    "ESS-Solarpfad ist unbestätigt",
  ],
  ess_48v_off_unproven: [
    "48 V supply off state is unconfirmed",
    "AUS-Zustand des 48-V-Netzteils ist unbestätigt",
  ],
  "48v_off_unproven": [
    "48 V supply off state is unconfirmed",
    "AUS-Zustand des 48-V-Netzteils ist unbestätigt",
  ],
  dc_shortfall_at_storage_floor: [
    "Battery at minimum charge",
    "Batterie am Mindestladestand",
  ],
  dc_shortfall: [
    "Available DC power is insufficient",
    "Verfügbare DC-Leistung reicht nicht aus",
  ],
  supply_window_ended: [
    "Supply estimate has expired",
    "Versorgungsschätzung ist abgelaufen",
  ],
  operating: ["Operating forecast", "Betriebsprognose"],
  supply_evidence_changed: [
    "Supply evidence changed",
    "Versorgungsnachweis hat sich geändert",
  ],
  unit_missing: ["Unit missing", "Einheit fehlt"],
  not_numeric: ["Reading is not numeric", "Messwert ist nicht numerisch"],
  nonfinite: ["Reading is not finite", "Messwert ist nicht endlich"],
};

export function qualityLocale(hass) {
  const index = hass?.language?.toLowerCase().startsWith("de") ? 1 : 0;
  const code = (key) => {
    if (typeof key !== "string" || !key) return "—";
    const direct = codes[key]?.[index];
    if (direct) return direct;
    for (const prefix of [
      "soc_supply_stop_",
      "soc_expected_reason_",
      "outlook_",
    ]) {
      const label = prefix + key;
      const localized = localize(hass, label);
      if (localized !== label) return localized;
    }
    return key;
  };
  return {
    text: (key) => text[key]?.[index],
    code,
  };
}
