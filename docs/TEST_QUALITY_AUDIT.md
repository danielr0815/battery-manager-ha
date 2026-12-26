# Testqualitäts- und Anforderungs-Audit

**Historischer Auditstand: 2026-09-04; ergänzt für 0.46.0 am 2026-09-26.** Ziel dieses Audits ist nicht maximale Zeilenabdeckung,
sondern die Frage, ob ein Test ein von außen beobachtbares Verhalten, eine
fachliche Regel oder einen expliziten Fehlervertrag beweist.

## Nachprüfung für 0.79.0

Vier Fälle in [test_history_recorder.py](../tests/ha/test_history_recorder.py) delegieren den Mengenvergleich vollständig an `_assert_series`. Der Helfer prüft Länge, fehlende Stunden und die tatsächlich gemessenen Stundenwerte. Die Namen der vier Aufrufer lauten

- `test_support_path_exclusions_end_to_end`
- `test_psu_counter_gap_reset_and_zero_use_single_physical_hours`
- `test_psu_dst_uses_each_counter_or_power_row_once`
- `test_psu_prior_hour_preserves_household_balance_and_state_fallbacks`

Der Zwei-Speicher-Test trennt Einrichtung, Beobachtung und Ablauf. Der geschlossene Betriebstag vergleicht Archiv und Replay mit einer eigenen Last- und Zählerrechnung. Der Test der PV-Übergabe berechnet die Messwerte im 30-Sekunden-Takt unabhängig von der rollierenden Prognose. Veränderte Schaltfolgen, fehlende Zählerstunden und eine unzulässige Änderung der Steuerung durch die Schätzung bleiben dadurch direkt beobachtbar.

## Historische Methode und Ergebnis

- Alle Testfunktionen wurden per AST auf `assert`, `pytest.raises` und
  Mock-Verifikationen geprüft. Es gibt keine tautologischen `assert True`-
  Assertions.
- Der einzige Test ohne lokale Assertion ist
  `test_support_path_exclusions_end_to_end`; er verifiziert vier vollständige
  Stundenserien über `_assert_series`, das selbst konkrete Assertions enthält.
- Die zwei zuvor reinen „darf nicht werfen“-Tests wurden gestärkt:
  `test_battery_params_valid_defaults` prüft nun die erhaltenen Grenzwerte;
  der Lovelace-YAML-Test prüft die exakte global registrierte, versionierte URL.
- Die ungedeckten HA-Zeilen wurden nach Risiko gelesen. Neue Tests wurden nur
  für benannte Verträge ergänzt: Export-Confinement/TTL, Migration,
  Diagnostics-Degradation, Cross-Field-Validierung, UI-Delegation,
  SOC-Dropout sowie Cascade-Actor-/Wake-/Safe-OFF-Fehlerpfade.
- Ein echter Befund entstand dabei: Die Nullbyte-Prüfung des Exportpfads lag
  hinter `Path.resolve()` und war damit plattformabhängig. Sie läuft nun vor
  jeder Pfadauflösung und besitzt einen expliziten Sicherheitstest.

Der damalige Audit erkannte keinen weiteren Pseudotest. Das Review für 0.46.0
identifizierte später den Quelltextfragment-Test für den Energiehover; er wurde
durch ausgeführte Energie- und Browserprüfungen ersetzt.
Nicht jeder Test zitiert eine nummerierte F-/R-Regel: Framework-Glue wird gegen
den öffentlichen HA-Vertrag oder den Modulvertrag geprüft. Ein Test ist nur
dann ausreichend, wenn seine Assertions diesen Vertrag konkret beobachten;
ein bloßer Funktionsaufruf reicht nicht.

## Traceability nach Testmodul

| Tests | Verifizierte Quelle bzw. Vertrag |
|---|---|
| `core/test_source_stability.py`, `ha/test_source_phases.py` | `F-DC-SOURCE-STABILITY`: gemeinsame Quellenblöcke, reale Preisgrenzen, rollende Phasen, physische Gleichwertigkeit, Bestätigung und Wiederherstellung |
| `core/test_reserve.py`, Reserve-Fall in `core/test_cascade.py`, `ha/test_reserve_runtime.py`, Reserve-Card-Test | `F-YEAR-ROUND-RESERVE.md`: zeitlicher Freiraum, DC-Vorrang, physische Restentladung, Strict-Surplus, getrennte Netzteilladung, persistente Absicht, sofortige Prognosesteuerung und optionale Schattenwahl, Quellenrückfall und Notfall-Sperre |
| `core/test_execution_projection.py`, `ha/test_execution_constraints.py`, `ha/test_predrain_block.py`, `frontend/cascade-card.test.mjs` | `F-EXECUTION-PROJECTION.md`: Restlaufzeit, Ladeziel, stabile Vorlaufgrenze, Gerätebestätigung, Prüffristen und Kartenbegründungen |
| `core/test_compare_plan_grids.py` | `PLAN-GRID-COMPARISON.md`: Energieerhaltung, Laufzeitsperren, tatsächliche Quellensegmente, begrenzte Offline-Arbeit und Fragmentierungs-Gegenbeispiel |
| `core/test_model.py` | physikalische Dataclass-Invarianten und unveränderte akzeptierte Werte |
| `core/test_reserve_expected_forecast.py`, ergänzte `ha/test_live_ac_runtime.py`-Regression | `CURRENT_CONTRACTS`: erwartete PV als Vorbereitungspfad ab 0.55.0, Verbrauchsrückhalt, anonymisierter Oktoberabend und bestätigte Abschaltung ohne optionale AC-Messer |
| `core/test_series.py`, `test_forecast_hours.py` | `F-PREDRAIN` F1, Forecast-Bucket-/Fallback-Verträge |
| `core/test_simulate.py` | Energieerhaltung, `DC_TOPOLOGY`, `F-PREDRAIN`, `F-FEEDIN` |
| `core/test_optimize.py` | nummerierte Regeln der `F-*.md`-Planner-Spezifikationen |
| `core/test_feedin_load_priority.py` | `F-FEEDIN` R1a: Dauerlauf, Teilstundenlücken, verzögerter Peak; `F-PREDRAIN-BLOCK` R5: begrenzte Peak-Toleranz und Mehrtageserhaltung |
| `core/test_replay.py`, `ha/test_diagnostics.py` | `PLAN-REPLAY.md`: vollständige Reproduktion, unveränderter Planstand trotz neuer Optionen |
| `core/test_evaluate_plan.py` | `PLAN-REPLAY.md`: Messabdeckung, exakte Fehlerzerlegung und ungültige Intervalle |
| `core/test_cascade.py` | `F-CASCADE-STORAGE.md` und `CASCADE-STORAGE-DESIGN.md` |
| `core/test_load_profile.py` | `CONSUMPTION_FORECAST.md`, D-C-Lernregeln |
| `core/test_power_learning.py` | `F-ROBUST-POWER.md` |
| `core/test_golden_topology.py` | bitidentischer Topologie-Regressionsvertrag |
| `core/test_golden_night_predrain.py` | bitidentischer `F-PREDRAIN`-Liveparametervertrag |
| `core/test_module_coverage_gate.py` | 100-%-Core-/95-%-HA-Gate einschließlich fehlender Messdaten |
| `ha/test_operation_history.py`, `ha/test_operation_recorder.py`, virtueller Tageslauf in `ha/test_cascade_manager.py` | `F-OPERATION-HISTORY.md`: Ereigniskorrelation, physische Messgrenzen, Zeit-/Energiezuordnung, begrenzter Store, Replay und geschlossener 24-Stunden-Lauf |
| `ha/test_appliance_learning.py` | `F-APPLIANCE-TELEMETRY.md`: Einheiten, anonymisierter historischer Lauf, vollständige Lernzyklen, Pausen, Messausfälle und Persistenz |
| `ha/test_config_flow.py` | Config-/Options-Verträge und Feature-spezifische Cross-Field-Regeln |
| `ha/test_coordinator.py` | HA→Core-Mapping und Attributverträge der jeweiligen `F-*.md` |
| `ha/test_load_switching.py` | Executorregeln aus `LOAD_CONTROL.md`, `F-EXECUTOR-GUARDS` und Last-Features |
| `ha/test_cascade_manager.py` | Actor-Ownership, Reihenfolge, Proof und Fail-closed aus `F-CASCADE-STORAGE` |
| `ha/test_support_switching.py`, `test_dc48_controller.py` | `REQUIREMENTS.md` N1a und `DC_TOPOLOGY.md` §§6–7 |
| `ha/test_feedin.py` | `F-FEEDIN.md` einschließlich R6/R7/R16 und Fail-safes |
| `ha/test_predrain_block.py` | `F-PREDRAIN-BLOCK.md` R7 und Log-Dämpfung |
| `ha/test_realized_surplus.py` | `F-REALIZED-SURPLUS.md` |
| `ha/test_dynamic_buffer.py` | dynamische Reserve-/Buffer-Verträge des Planners |
| `ha/test_stale_failsafe.py` | D-A8/G2 Stale-SOC- und Shed-Verträge |
| `ha/test_history_profile.py`, `test_history_recorder.py`, `test_history_robustness.py` | `CONSUMPTION_FORECAST.md`, D-C1–D-C9 |
| `ha/test_export_services.py` | Export-Sicherheitsvertrag in `__init__.py`: Verzeichnis, Suffix, TTL, Fehler |
| `ha/test_diagnostics.py` | Diagnostics-V7-Schema, Redaction und Fehlerdegradation |
| `ha/test_frontend.py` | Kartenressource und öffentliche Sensorattributverträge |
| `ha/test_binary_sensor.py` | konfigurationsabhängige Entity-Existenz und Registry-Bereinigung |
| `ha/test_device_per_subentry.py` | HA-2026.8-Geräte-/Subentry-Invariante und Registry-Migration |
| `ha/test_debug_utils.py` | stabile menschenlesbare Exportrepräsentation |
| `ha/test_services_metadata.py` | Übereinstimmung von Service-Metadaten und registriertem Schema |
| `ha/test_store_migration.py` | persistentes Store-Envelope und Major-/Minor-Migration |

## Durchgesetzte Coverage-Regel

Coverage bleibt ein Lückenindikator, kein Ersatz für die obige Traceability.
CI erzeugt `coverage.json`; `scripts/check_module_coverage.py` verlangt danach:

- jedes Modul unter `custom_components/battery_manager/core/`: **100 %**;
- jedes übrige Python-Modul der Integration: **mindestens 95 %**;
- jedes vorhandene Modul muss im Coverage-Bericht enthalten sein.

Damit kann ein sehr großes, gut getestetes Modul ein schwaches Nachbarmodul
nicht mehr im Gesamtdurchschnitt verstecken. Das bestehende Gesamt-Gate von
95 % bleibt als zusätzlicher Schutz bestehen.

## Review-Regel für neue Tests

Ein neuer Test soll im Namen oder Docstring den Vertrag nennen und mindestens
eine relevante Ausgabe, Zustandsänderung, Reihenfolge, Persistenzwirkung oder
Fehlerklasse prüfen. Zulässige „darf nicht werfen“-Verträge müssen zusätzlich
den erreichten Zustand beobachten. Private Methoden dürfen direkt getestet
werden, wenn sie eine sicherheitsrelevante Zustandsmaschine oder einen
fail-closed Fehlervertrag bilden; reine Implementierungsdetails ohne eigenen
Vertrag werden nicht für Coverage ausgeführt.

Mutation Testing wurde in diesem Audit nicht als CI-Gate eingeführt: Die HA-
Suite ist zustands- und zeitintensiv, und ein pauschaler Mutator würde viel
Rauschen erzeugen. Für neue Plannerregeln bleiben gezielte Gegenbeispiele und
Golden-Diffs die verbindliche Mutationsprobe.


Karten-Zustand bei HA-Aktualisierung: `frontend/cascade-card.test.mjs` prüft
verschachtelte offene/geschlossene Details anhand stabiler Tageskennungen,
Summary-Fokus, Tabellen-Scroll und Erhalt des sichtbaren Tages bei
Höhenänderungen vor der Leseposition. Der Datenstand wird weiterhin erneuert.

## Ergänzungen 0.46.0

Die [Risikomatrix](TEST_MATRIX.md) und der [Reviewnachweis](REVIEW_0.46.0.md)
führen die neuen Fehlerverträge auf. Branch-Coverage wird zusätzlich berichtet;
die bestehenden Zeilengates werden nicht abgeschwächt. Timeouttests steuern die
Zeit und prüfen die produktive Frist separat. Die lokale Playwright-Suite
beobachtet echtes DOM/Shadow DOM, Tastatur, Fokus, Scrollen und Frame-Rendering.

## Ergänzung 0.56.0

`core/test_dc_pv_market.py` beweist den Vertrag `F-DC-PV-MARKET`: konkrete
24-/48-V-Quellenpläne, unveränderte Entnahme-/Import-/Exportbudgets, echte
Ladegrenzen, fehlende/negative/Viertelstunden-/DST-Preise, Teil-PV und reale
physikalische Ausgangsflows für adversariale Kandidaten. Separate Fehlerfälle
belegen jede Sicherheitsgrenze anhand der verworfenen Entscheidung.
`ha/test_live_dc_pv.py` beobachtet bestätigte Gerätefolgen, Schutz, frische und
unbekannte Messwerte, Schaltfristen, Fehler und verzögerte PV-Rücknahme.
Frontend- und Browsertests prüfen übersetzte Plan-/Live-Gründe, Budgets und die
Unterscheidung von bestätigten und ausstehenden Quellenübergaben.

Die Reviewkorrekturen ergänzen `core/test_review_corrections.py` mit saldierter
200/100/100-Wh-Bilanz, Wirkungsgraden, gemischtem Quellengegenfall, Vergleichspfad
und ungültigen Replay-/Modellwerten. Adversariale Policy-Evidenz prüft, dass beide
begrenzten Korrekturen eine schädliche AC-Freigabe verwerfen. HA-Regressionen
prüfen jede verzögerte Bestätigung, Überlappung, Planwechsel nach Refresh/Sperre,
Schutzrückkehr ohne wirtschaftliche Wartezeit und fehlgeschlagene Wiederherstellung.
`ha/test_actor_ownership.py` plus Config-Flow-Regressionen prüfen Konflikte in
beiden Änderungsrichtungen und die letzte physische Befehlsgrenze. Eine separate
Feed-in-Regression synchronisiert auf die eigene Gerätepublikation, auch vor
Zuweisung einer von HA sofort gestarteten Hintergrundtask.

## Ergänzung 0.62.1

`core/test_joint_variants.py` reproduziert den verdeckten reinen DC-Empfänger,
den zu großen ersten Spender und einen notwendigen Tausch zweier Empfänger.
Unabhängige kartesische Enumeration aller verfügbaren Zustände kleiner echter
physikalischer Horizonte prüft den erreichten Preisnutzen. Die Enumeration
verwendet weder die Produktions-Zielbildung noch deren Spenderpfade oder
wirtschaftliche Rangfunktion. Dieselben Empfänger-/Spendergegenbeispiele
scheitern gegen den eingefrorenen 0.62.0-Suchcode.

Weitere ausführbare Verträge prüfen ursprüngliche PV-Fenster, die Priorität
einer späteren teureren Paargelegenheit, das Überspringen eines teuren Fensters
ohne Spenderbudget, Spender-Opportunitätskosten einschließlich negativer Preise,
Fünfminutenquantisierung und 30-Minuten-Phasen. Getrennte Tests erschöpfen
Konstruktion und das gemeinsame vollständige Simulationsbudget, verwerfen
physisch schädliche Maskenvorschläge und prüfen einen mehr als 1.000 Schritte
langen Spenderlauf ohne Rekursion. Diese Tests beobachten akzeptierte Flüsse,
Preisnutzen, unveränderte Bilanz oder konkrete Abbruch-/Fehlerverträge.

Der private identische Abend-Replay ist als aggregierter Nachweis in
`F-JOINT-MARKET.md` dokumentiert. Seine Verbesserung wird nicht aus synthetischen
Fällen abgeleitet und nicht auf den unveränderten Morgenfall übertragen.

`core/test_joint_diagnostics.py` prüft konkrete Teilspannen, getrennte lokale
und physische Ablehnungen, nachgewiesene Alternativen, ungeprüfte Bezeichnungen,
die Begrenzung und die herbstliche Zeitumstellung. HA-, Frontend- und
Browsertests prüfen Veröffentlichung, Erklärung und alte Payloads. Die
Replay-Regression verändert fehlende und vorhandene Diagnosefelder getrennt:
Nur damals fehlende additive Felder werden ausgeklammert; eine veränderte
aufgezeichnete Beobachtung oder Netzbilanz muss den exakten Vergleich brechen.

## Ergänzung 0.63.0

- `core/test_recharge.py`: feste Tagesanker, nominaler und pessimistischer
  Rückladenachweis, gemeinsame Zertifikate und planweite Suchgrenze.
- `core/test_storage_recovery.py`: globale Mindestziel-/Top-up-Reihenfolge,
  AC-/Speicherenergie, obere Ziele, Zeitkausalität und mehrtägige Bilanz.
- `ha/test_load_switching.py`: passthroughgeschützte Eingangsabschaltung,
  gebundene Schalthoheit, Neustart, manuelle Übernahme, verspätete Bestätigung,
  unbekannte Zustände und unabhängige Messquellen.
- `ha/test_config_flow.py`: optionale Mindestziele, neutrale fehlende Altwerte
  und Zuordnung von Ladefeedback/Steckdosenleistung.
- Frontend- und Browsertests: Ladeabsicht versus Gerätefeedback, Eingangsaufnahme,
  feste Rückladetermine, tägliche Speicherbilanz und Erhalt offener Details.

Die neue Entnahme gilt erst mit vollständigem Produktionspfad-Nachweis als
abgenommen. Ein isolierter Helpertest oder eine nominale Sensitivitätsrechnung
ersetzt weder diesen Nachweis noch das unabhängige kritische Review.
