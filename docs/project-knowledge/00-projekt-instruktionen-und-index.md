# Projekt-Instruktionen & Index

## Zielstand 0.80.0

Für Planverwerfung und Folgeversuch, Archivübernahme, ausdrückliche
Urlaubsübergabe und passiv beobachtete Betriebsqualität gilt
[F-080](../F-080.md). Die neue [Anforderungsmatrix](../anforderungen/pruefregister.md)
führt die Testzuordnungen. Bedienung und Inbetriebnahme stehen im
[Betriebsleitfaden](05-anlage-und-betrieb-runbook.md). Die
[Architektur](../ARCHITECTURE.md#boundaries-introduced-in-0800) beschreibt die
Zuständigkeiten der Planungs-, Diagnose- und Speicherpfade. D1 bis D3 bleiben
maßgeblich.

## Zielstand 0.79.0 · 26. Dezember 2026

[Anforderungen](../anforderungen/README.md) · [Architektur](../ARCHITECTURE.md) · [Betrieb](../BATTERY_MANAGER_GUIDE.md) · [Befunde](../F-079.md)

Die Steuerung akzeptiert einen betriebsbereiten Haupteintrag. Bestätigte
Schutzvorgänge und Mindestpausen überdauern einen Neustart. Betreiberregeln
D1 bis D3 bleiben maßgeblich. Zeitdauern laufen in UTC, Tagesgrenzen in
HA-Ortszeit. Energiezähler werden auf Wh normiert. Automatische Anwesenheit
ist optional. Downloads sind eine Stunde an das anfordernde Konto gebunden.
Die folgenden älteren Kapitel erklären die fachliche Herkunft dieser Regeln.

### Nachtrag 0.65.0: SOC-Nachführung und Netzteil-Evidenz

Der Vertrag für die getrennte Bewertung von BMS-SOC und gemessener Energie,
gemeinsame Nachführungsepisoden, neue Lernkoordinaten und die Sperre neuer
optionaler Batterieentnahmen steht in
[F-SOC-RECONCILIATION](../F-SOC-RECONCILIATION.md). Messwerte der Netzteile werden
an den bestätigten Quellenzustand und dessen Generation gebunden. Eine frische
Momentanmessung begründet noch keine zusätzliche Lieferung im Prognosehorizont.

### Nachtrag 0.63.0: Hausversorgung und Speicherziele

Der Vertrag für rückladegesicherte zusätzliche DCDC-/AC-Hausversorgung,
allgemeine Speicher-Mindestziele und die Eingangs-Schalthoheit steht in
[F-HOUSE-RECHARGE-STORAGE](../F-HOUSE-RECHARGE-STORAGE.md). Zusätzliche Entnahme
benötigt gemeinsame nominale und pessimistische Nachweise bis zu einem festen
solaren Rückladetermin. Speicher-Recovery folgt erst nach gesicherter
Hausversorgung; ein fehlendes Altziel bleibt deaktiviert. Die Politik `auto`
schützt bestätigten oder unbekannten konfigurierten Passthrough und schaltet
eigene Eingänge nach dessen Ende nachträglich ab. `keep_on` behält seinen
bisherigen ausdrücklichen Einschaltvertrag. Implementierungs- und Prüfstand:
[Übergabe](../investigations/2026-10-27-implementation-handoff.md).

### Nachtrag 0.62.1: mehrere physische Marktvarianten

Die gemeinsame Suche trennt reine DC- von AC/DC-Empfängern und prüft passende
alternative Spender sowie begrenzte Paare von Empfängerblöcken. Der exakte
Abend-Replay vom 19.10., 20:52, verschiebt 61,292 Wh in teurere bekannte
Intervalle bei identischem Import, Export und Fensterbudget; der historische
07:31-Fall bleibt physisch unverändert. Die Vertragsgrenzen und Nachweise stehen
in [F-JOINT-MARKET](../F-JOINT-MARKET.md). Lokale Masken und Konstruktion sind
begrenzt; nominale und Stressprüfungen teilen weiter insgesamt 32 vollständige
Simulationen. Ungeprüfte Alternativen bleiben ausdrücklich kenntlich.

### Aktueller Nachtrag 0.62.0

Der finale Plan verteilt vorhandene Batterieenergie gemeinsam über AC und DC nach tatsächlichen Preisen; der DC-Vorrang bleibt die konservative Referenz. Vier oder fünf Tagesstunden begrenzen die finale Belegung nicht.

Verbindlicher Vertrag: [Gemeinsame Marktverteilung](../F-JOINT-MARKET.md).

> **Einordnung 0.46.0:** Die folgenden Analysen und Nachträge dokumentieren
> historische Entscheidungen. Aktuelle Verträge: [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md),
> aktuelle Befehle und Releasefolge: [CONTRIBUTING](../../CONTRIBUTING.md),
> aktuelle Code-Map: [ARCHITECTURE](../ARCHITECTURE.md).

Ergänzung für **v0.45.1 (26.09.2026)**: Die optionale ganzjährige Reservepolitik
ist in [F-YEAR-ROUND-RESERVE](../F-YEAR-ROUND-RESERVE.md) spezifiziert; der
[Jahresbefund](../YEAR-ROUND-RESERVE-ANALYSIS-2026-09-26.md) dokumentiert die
Messgrundlage und deren Grenzen. Bei koordinierter Steuerung startet die Politik
sofort anhand der Prognosen; Schattenbetrieb ist optional, ohne 48-Stunden-Pflicht.

Für lineare Speicher-Kaskaden sind
[`../F-CASCADE-STORAGE.md`](../F-CASCADE-STORAGE.md) (Spezifikation) und
[`../CASCADE-STORAGE-DESIGN.md`](../CASCADE-STORAGE-DESIGN.md) (Design) die
aktuellen Quellen. Core-Planung: `core/cascade.py`; HA-Actor-Besitz:
`cascade_manager.py`.

**Stand: `main` @ v0.17.0 (Arbeitsstand 2026-07-31).** Diese Datei ist der Einstieg in die
Wissensbasis zum Repository **`danielr0815/battery-manager-ha`**
(<https://github.com/danielr0815/battery-manager-ha>). Sie erklärt, was das
Projekt ist, welches Wissensdokument wofür zuständig ist, über welchen Pfad man
in eine konkrete Aufgabe einsteigt — und sie enthält einen kopierfertigen Block
mit den Projekt-Instruktionen für claude.ai.

---

## 1. Was ist battery-manager-ha

Eine **Home-Assistant-Custom-Integration** (HACS-installierbar, Domain
`battery_manager`), die eine Hausbatterie (Victron/Pylontech, ~5 kWh nutzbar)
und mehrere **Überschusslasten** (Entfeuchter, Fossibot-Powerstations) so
steuert, dass PV-Überschuss eines Balkonkraftwerks maximal genutzt statt
exportiert wird — ohne je Netzstrom für Lasten zu kaufen.

Kernideen, die das Projekt von simplen Überschuss-Automationen unterscheiden:

- **Planender Optimierer statt Schwellwert-Logik:** Ein HA-freier Kern
  (`custom_components/battery_manager/core/`) simuliert den Energiefluss über
  einen 2–3-Tage-Horizont (Stundenslots), sucht die Inverter-Abschaltschwelle
  T* und allokiert Lasten in zwei Pässen (Direktüberschuss; „covered by
  otherwise-lost export" mit Latest-First-Platzierung).
- **Strict-Surplus als hartes Prinzip** (Operator-Regel): Zusatzlasten kaufen
  nie Import und laufen nie netzgespeist — abgesichert doppelt im Planner
  (Gates) und im Executor (G4-Floor-Guard).
- **Nacht-Pre-Drain:** Vor sicheren Klipptagen wird die Batterie nachts
  kontrolliert in Lasten entladen, damit der Morgenüberschuss Platz hat —
  quantilbasiert (p10/p90-Bänder des PV-Forecasters), mit α-Skalar-Fallback.
- **Lern-Schichten:** Median-basierte Ist-Leistung je Last, Verbrauchsprofile
  (p50/p80, Wochentag/Wochenende) aus der Recorder-Historie, Tank-Laufzeit des
  Entfeuchters.
- **Ehrliche Selbstauskunft:** per-Slot-`why`-Strings am Plan, `daily`-Aufriss,
  prevented_export, Diagnostics-Endpoint.

Technische Eckdaten (Stand v0.17.0):

| Punkt | Wert |
|---|---|
| Aktueller Stand | `main` @ **v0.17.0** (Arbeitsstand 2026-07-31); manifest.json + pyproject.toml versionssynchron (CI-Gate) |
| Plattformen | `sensor`, `binary_sensor`, `switch`, `button`, Diagnostics; Konfiguration komplett über Config-Flow + **Subentries** (je Last / Appliance) |
| Architekturgrenze | `core/` (model/series/simulate/optimize) importiert nichts aus `homeassistant` — pur und einzeln testbar; `coordinator.py` (~4730 Zeilen, Stand v0.17.0) ist die Ausführungs- und Zustandsschicht |
| Prognose-Lieferant | Schwester-Repo `danielr0815/balcony-solar-forecast` (15-min-PV-Prognose + p10/p90-Bänder); Kopplung + Schriftwechsel siehe Dokument 06 §5 |
| Referenz-Anlage | Live-HA des Betreibers (Victron 5 kWh, 8-Modul-Balkonanlage, Entfeuchter + 2 Fossibots); Deploy ausschließlich über GitHub-Releases + HACS |
| Tests | volle Suite nur unter WSL lauffähig (fcntl); ruff unter Windows; Golden-Tests für Planentscheidungen |

**Wofür diese Wissensbasis da ist:** Sie soll einen Assistenten (oder
Menschen) ohne Vorwissen und ohne Chatverlauf arbeitsfähig machen: Code ändern,
eine Planentscheidung forensisch nachvollziehen, den Betreiber beraten, ein
Release bauen. Sie ist destillierte Analyse, kein Ersatz für den Code — jede
Verhaltensaussage wurde gegen `main` @ v0.16.2 geprüft (die v0.17.0-Einträge
gegen den Arbeitsstand vom 2026-07-31), aber Code altert
schneller als Prosa. **Im Zweifel gilt der Code.**

---

## 2. Index der Wissensdokumente

Alle Dateien liegen in `docs/project-knowledge/`.

### `01-architektur-und-datenfluss.md`
Modul-Landkarte (jede Datei mit Verantwortung und Einstiegspunkt), der
Update-Zyklus des Coordinators (Kadenz, Reihenfolge der Schritte vom
Input-Einlesen bis zum Schalten), die Eingangsdaten (SOC, PV-Prognose +
Quantil-Bänder, gelernte Verbrauchsprofile, Appliance-Runs), die
Kern-Datentypen (`PlanInputs`, `HourSlot`, `SurplusLoadState`) und was
persistiert wird.
*Brauchst du:* zuerst, wenn du im Repo etwas suchst oder wissen musst, wo ein
Wert herkommt.

### `02-planner-und-optimizer.md`
Der HA-freie Kern exakt wie implementiert: T*-Suche mit Merge-Probe und
stetiger Terminal-Credit-Rampe (F1), Simulation, Pre-Drain (α, c1/c2,
Z-Regeln), Pass-1-/Pass-2-Lastallokation inkl. Quanten, Seamless-Spill (F9),
Gates und die R-/Z-Regelfamilie, energielimitierte Lasten (Ziel-SOC,
gate-topup), Prioritäten, exakte Semantik von lost_surplus / grid_import /
prevented_export (**Horizontsummen**, `daily`-Attribut für Tageswerte).
*Brauchst du:* wenn du eine Planentscheidung nachrechnest oder den Optimierer
änderst.

### `03-executor-und-lastregeln.md`
Die Ausführungsschicht: Empfehlungs-Binaries (zeigen den **Plan**, nicht den
Gerätezustand!), Schaltpfad mit allen Entscheidungszweigen, Gates G1/G2/G4,
Dwells (min_runtime/min_off) mit Seamless-Runs, Flicker-Continuation (F8),
Latch-Hold via Schatten-Plan (F10/F11), Power-Warning-Latch (F-L7) mit
F5-Planungs-Rückfluss, Tank-Modell (V6), Median-Power-Learning,
Grid-Support 24/48 V, Startup-Grace, INFO-Schaltprotokoll.
*Brauchst du:* wenn ein Gerät nicht (oder unerwartet) schaltet.

### `04-ha-integration-entities-services.md`
Die Außenschnittstelle: alle Entities mit Bedeutung und Live-Entity-IDs, das
Attribut-Vertragswerk des `soc_forecast`-Sensors (forecast, loads/why, daily,
quantile_coverage, gate_calibration, consumption_profile, …), Config-Flow +
Subentry-Optionen je Lastklasse (inkl. `tank_full_runtime_min`,
`in_house_measurement`, power-warning-Optionen), Buttons, Diagnostics,
Übersetzungen.
*Brauchst du:* für UI-/Konfig-Fragen und um Sensorwerte korrekt zu
interpretieren.

### `05-anlage-und-betrieb-runbook.md`
Die Referenz-Anlage und der Betrieb: Geräte- und Entity-Landkarte des
Live-Systems (Victron, EM540-Messkreis-Eigenheit!, Shelly, Fritz, Fossibots
inkl. deren Flakiness), Deploy-Rezept (GitHub-Release → HACS → Restart),
typische Diagnosewege (Floor-Guard-Trips, Latch-Zustände, stale Sensoren),
Legacy-Automatisierungen und ihr Zusammenspiel mit dem BM.
*Brauchst du:* für Betriebsfragen und Live-Forensik.

### `06-forensik-juli-2026-und-offene-punkte.md`
Das Gedächtnis: die 7-Tage-Forensik (Woche in Zahlen), die Fix-Serie F1–F11
mit Live-Heilungsnachweisen, **bewusst Verworfenes** (nicht wieder
vorschlagen!), offene Punkte/Watch-Items, die Kopplung zum
balcony-solar-forecast inkl. Abnahmekriterien, Methodik-Notizen für künftige
Forensiken.
*Brauchst du:* bevor du ein „komisches" Verhalten neu analysierst oder einen
Verbesserungsvorschlag machst.

### `07-entwicklung-tests-release.md`
Arbeitsumgebung und Konventionen: WSL-Testumgebung, ruff, Golden-Tests,
CI-Workflows (Validate mit Versions-Gate; Ruff formatiert auch
Markdown-Codeblöcke!), Release-Rezept, Feature-Doku-Konvention (F-*.md),
Review-Lektionen.
*Brauchst du:* bevor du Code änderst, testest oder released.

---

## 3. Einstiegspfade nach Aufgabentyp

| Aufgabe | Pfad |
|---|---|
| „Warum hat der BM gestern X entschieden?" | 06 §6 (Methodik) → Daten ziehen → 02 (Planner-Regeln) → 03 (Executor-Gates) |
| „Last schaltet nicht / schaltet komisch" | 03 (Schaltpfad + Gates + Latches) → 05 (Live-Entities, Log) → 06 (bekannt?) |
| Code-Änderung am Planner | 02 → 07 (Tests/Goldens) → 06 §3 (Verworfenes!) |
| Neue Last / Konfig-Frage des Betreibers | 04 (Subentry-Optionen) → 05 (Anlage) |
| Release bauen | 07 (Rezept, CI-Fallen) |
| Prognose scheint falsch | 06 §5 (Balcony-Kopplung, Abnahmekriterien) → ggf. Auftrag ans Schwester-Repo |

---

## 4. Projekt-Instruktionen für claude.ai (kopierfertig)

```
Du arbeitest am Repository danielr0815/battery-manager-ha — eine
Home-Assistant-Custom-Integration (Domain battery_manager), die eine
Victron-Hausbatterie und Überschusslasten (Entfeuchter, Fossibot-
Powerstations) mit einem planenden Optimierer steuert. Das Projektwissen
liegt in den Dokumenten 00–07 (docs/project-knowledge/); 00 enthält den
Index. Stand der Wissensbasis: main @ v0.17.0 (Arbeitsstand 2026-07-31) — bei neueren
Versionen gilt der Code bzw. das CHANGELOG.

Grundregeln:
1. Im Zweifel gilt der Code, nicht die Doku. Danach gilt: je `F-*.md` ist die
   Spezifikation **seines** Features; bei einem Konflikt zwischen einem
   F-Doc und dieser Wissensbasis gilt die Wissensbasis (sie ist gegen den
   aktuellen Code geprüft, F-Docs werden bei Supersession nur annotiert).
   `ARCHITECTURE.md` ist größtenteils aktuell (Code-Map gepflegt, Stand
   2026-07); `STRATEGY.md`, `REQUIREMENTS.md` und `ALGORITHM.md` sind
   historische Design-Records.
2. Unverhandelbare Operator-Regeln: (a) Strict-Surplus — Zusatzlasten kaufen
   nie Import und laufen nie netzgespeist (G4). (b) Lasten so spät wie
   möglich, gerade früh genug um Export zu vermeiden (Latest-First).
   (c) Geräte mit Verbrauchsbehälter (Entfeuchter) werden NIE vorsorglich
   gedrosselt oder abgeschaltet, weil ein Zustand vermutet wird — der BM
   reagiert auf gemessene Realität; Prognosen dürfen nur benachrichtigen.
   (d) Eine gelatchte/verdächtige Last darf nie strengeren Regeln unterliegen
   als dieselbe Last im Normalzustand (F11-Prinzip: Schatten-Plan).
3. Bevor du ein beobachtetes Fehlverhalten neu analysierst oder einen Fix
   vorschlägst: Dokument 06 prüfen (Fix-Serie F1–F11, bewusst Verworfenes,
   Watch-Items). Schlage nichts aus der Verworfen-Liste erneut vor.
4. Code-Änderungen: Kern-Logik gehört nach core/ (HA-frei, pur), Zustands-/
   Schaltlogik in coordinator.py. Konstanten mit Begründungs-Kommentar nach
   const.py. Neue Verhaltensregeln bekommen ein F-*.md. Tests sind Pflicht;
   die HA-Suite läuft nur unter WSL (Dokument 07). Vor jedem Push:
   ruff format + ruff check; nach Agent-Reviews: grep MUTANT.
5. Release-Disziplin: Versionen in manifest.json UND pyproject.toml bumpen
   (CI-Gate), Push auf main, CI abwarten, GitHub-Release erstellen (HACS
   trackt Releases, nicht Commits). Der Betreiber deployt via HACS.
6. Der Betreiber (Daniel) kommuniziert deutsch, technisch versiert, direkt.
   Antworte deutsch, mit konkreten Zahlen/Zeitstempeln/Entity-IDs. Bei
   Live-Diagnosen: Zeitstempel der HA-History sind UTC, lokale Zeit ist
   CEST/CET; das HA-Log schreibt Lokalzeit.
7. Die PV-Prognose kommt aus dem Schwester-Repo balcony-solar-forecast.
   Prognose-Wurzelprobleme werden nicht im BM „weggefixt", sondern als
   Arbeitsauftrag (docs/orders/-Muster) ans Schwester-Repo formuliert;
   BM-seitig sind nur Robustheit/Fallbacks (α-Skalar, p10==p90-Heuristik)
   legitim.
```

---

## 5. Pflege dieser Wissensbasis

- Bei jedem Release mit Verhaltensänderung: betroffenes Dokument anfassen und
  die Stand-Zeile aktualisieren; 06 wächst um Forensik-Erkenntnisse und
  erledigte/neue offene Punkte.
- Die Dokumente sind **destilliert**, nicht generiert — keine
  Auto-Regeneration, sondern gezielte Edits mit Code-Verifikation.
- Quelle der Wahrheit für Historie: CHANGELOG.md + GitHub-Releases; für
  Live-Zustände: die Anlage selbst (Runbook in 05).
