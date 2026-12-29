# Schnelle Rückmeldung nach Änderungen

## 1. Spezifikation

Während der Entwicklung soll eine bekannte Änderung schnell einen passenden
Fehler zeigen. Für die Abnahme bleiben alle Prüfungen auf dem abschließenden
Stand verbindlich. Beide Ziele lassen sich getrennt prüfen.

### Ausgangsmessung vom 28. Dezember 2026

Der lokale Lauf `20261228T220958-47bce86885` mit vier xdist-Prozessen
brauchte einschließlich Prüfrunner rund 33 Minuten und 30 Sekunden. Die
statischen Prüfungen und das Frontend liefen parallel zum Python-Profil.

| Python-Prüfung | Testfälle | Wandzeit |
|---|---:|---:|
| Kern ohne Home Assistant | 1 697 | 166 s |
| Alle Tests mit Zeilenabdeckung | 6 641 | 967 s |
| Alle Tests mit Zweigabdeckung | 6 641 | 842 s |

Ein separater Entwicklungslauf mit den vier Netzlademodulen dauerte bei
270 Fällen rund eine halbe Minute. Die Zahlen beschreiben diesen Quellstand.
Neue Tests müssen auch dann laufen, wenn sie in der Messung fehlen.

### Prüfkriterien

1. Die lokale Auswahl nennt ihre Eingaben, die betroffenen Testdateien oder
   Prüfprofile und den Grund für jede Erweiterung oder einen vollständigen
   Rückfall. Gleiche Eingaben ergeben dieselbe Auswahl. Bei mehreren Änderungen
   gilt die Vereinigung. Eine unbekannte Änderung darf darin nicht untergehen.
2. Bekannte Pfade und zugeordnete Anforderungen führen mindestens zu den
   zugehörigen vollständigen Testdateien einschließlich Parametrisierungen.
   Änderungen an gemeinsamen Grundlagen, unklare Zuordnungen und fehlende
   Eingaben führen zur vollständigen Prüfung. Eine leere Auswahl gilt nie als
   Erfolg. Jeder Teillauf ist ausschließlich ein Entwicklungsnachweis.
3. Beide vollständigen Python-Läufe führen weiterhin alle Tests aus. Eine andere
   Reihenfolge darf weder Identitäten noch deren Häufigkeit, Parameter,
   Reihenfolge innerhalb einer Datei oder die bestehenden Gruppen verändern.
   Jeder Worker erhält dieselbe geordnete Sammlung. Die unabhängige serielle
   Devcontainer-Prüfung bleibt erhalten.
4. Der separate Kernlauf ohne HA verlangt 100 % Zeilenabdeckung. Im
   Gesamtlauf gelten weiterhin 95 % insgesamt, 100 % pro Kernmodul und
   mindestens 95 % pro übrigem Integrationsmodul. Die Zweigabdeckung bleibt
   ein eigener vollständiger Messlauf. Der
   [Ausführungsnachweis](anforderungen/nachweise.md), statische Prüfungen,
   Registerprüfung, Bundle-Vergleich, Node- und Browserprüfungen bleiben
   verbindlich. Ein Fehler oder eine unvollständige Messung bleibt sichtbar.
5. Kürzere Wartezeiten sind nur durch vergleichbare Messläufe nachgewiesen.
   Die CI verwendet weiterhin vier Worker für die parallelen Gesamtläufe. Sechs
   Worker sind eine getrennte lokale Messvariante. Änderungen an Produktlogik,
   Testverträgen, realen Wartezeiten oder Coverage-Grenzen liegen außerhalb
   dieses Vorhabens.

## 2. Design

### Lokale Auswahl

Im Projektverzeichnis zeigt `scripts.test_plan` zuerst eine Vorschau.
Ohne Pfad oder Regel ermittelt das Werkzeug die lokalen Änderungen aus Git.
Wer Pfade oder Regeln angibt, bestimmt den zu untersuchenden Ausschnitt
selbst. Erst `--run` führt den ermittelten Plan aus, gegebenenfalls auch
die vollständigen Prüfprofile.

```bash
# Vorschau für alle lokalen Änderungen
uv run --locked python -m scripts.test_plan

# Vorschau für ein Modul und eine ergänzende Regel
uv run --locked python -m scripts.test_plan custom_components/battery_manager/grid_charge.py --rule BM-ENER-358

# Prüfplan für dieses Modul ausführen
uv run --locked python -m scripts.test_plan custom_components/battery_manager/grid_charge.py --run
```

Ein eigenständiges Werkzeug erstellt einen nachvollziehbaren Prüfplan aus
expliziten Projektpfaden oder dem lokalen Git-Stand. Bei automatischer
Ermittlung gehören Index, Arbeitsbaum und neue, nicht ignorierte Dateien dazu.
Gelöschte oder umbenannte Dateien dürfen keinen betroffenen Bereich
verschwinden lassen. Kann das Werkzeug den Umfang nicht zuverlässig
ermitteln, empfiehlt es die vollständigen Profile `python-full`, `static` und
`frontend`. Die Profile laufen über den [bestehenden Prüfrunner](CODEX_FRAMEWORK.md).
Für einen vollständigen Rückfall mit `--run` muss er unter
`$CODEX_HOME/model-policy/run.py` oder `~/.codex/model-policy/run.py`
installiert sein. Ohne Runner zeigt die Vorschau weiterhin die Auswahl.
Die Ausführung meldet die fehlende Voraussetzung als Fehler.

Die [Pfadzuordnung](../scripts/test_plan.py) bündelt fachlich gekoppelte Module.
Sie deckt Netzladung, Kaskaden, ausgewählte Schalt- und Laufzeitpfade sowie
die zugehörigen Karten und die Gerätekarte ab. Für weitere Bereiche lässt
sich die Auswahl über eine Regel-ID eingrenzen. Bei automatischer
Pfadauswahl führen nicht zugeordnete Bereiche zur vollständigen Prüfung.
Für die Netzladung umfasst sie mindestens `tests/ha/test_grid_charge.py`,
`test_grid_storage.py`, `test_grid_probe.py` und `test_grid_control.py` im
selben Verzeichnis. Geänderte Testdateien gehören selbst in die Auswahl.
Übergreifende Änderungen erweitern den Plan, etwa um Kaskaden-, Schalt-
oder Oberflächenprüfungen. Bei gemeinsamen Fixtures, Prüfinfrastruktur,
Lockfiles und unbekannten Pfaden gilt der vollständige Rückfall.

Zur Auswahl über eine Regel führt der Weg von den Zielen in
[`erwartungen.tsv`](anforderungen/register/erwartungen.tsv) über die Test-ID
zur Datei in [`tests.tsv`](anforderungen/register/tests.tsv). Zusätzliche
Bezüge und verschiedene Suiten berücksichtigen. Auch Teilbelege können
Regressionen aufdecken. Eine fehlende Regel, ein unlesbares oder inkonsistentes
benötigtes Register und fehlende Zieldateien lösen den vollständigen Rückfall
aus. Die Zuordnung ersetzt keine Abhängigkeitsanalyse. Indirekte Aufrufer
können außerhalb der Auswahl liegen.

### Reihenfolge der vollständigen Python-Läufe

Ein mit `-p scripts.pytest_order` geladenes pytest-Plugin priorisiert nur in
den dafür vorgesehenen Läufen ganze Dateien. Es sortiert die gesammelten
Testobjekte stabil anhand einer festen, versionierten Liste vollständiger
Projektpfade. Alle übrigen Dateien behalten ihre relative Reihenfolge.
Es gibt keinen lokalen Zeitcache, keine Abwahl und keine Änderung an
`scripts.requirements.execution_pytest`. Der Kernlauf und gewöhnliche
Einzelaufrufe übernehmen das Plugin nicht automatisch.

Die [erste Prioritätenliste](../scripts/pytest_order.py) folgt den sechs teuersten HA-Modulen in beiden
Messungen. Die Namen stehen jeweils für `tests/ha/test_<Name>.py`.

| Name | Zeilenlauf | Zweiglauf |
|---|---:|---:|
| `reserve_closed_loop` | 395 s | 324 s |
| `psu_forecast_display` | 187 s | 154 s |
| `load_switching` | 155 s | 148 s |
| `cascade_manager` | 145 s | 137 s |
| `load_grid_safety` | 106 s | 105 s |
| `plan_health` | 96 s | 81 s |

Die drei Fälle in `test_reserve_closed_loop.py` belegten einen Worker
zusammen fast sieben Minuten. Zwei davon endeten im Zeilenlauf an Position
6 640 und 6 641. Mit `-n 4 --dist=loadscope --no-loadscope-reorder` beachtet
xdist die vorgegebene Reihenfolge beim Zuweisen der Gruppen. Sonst sortiert
es erneut nach Fallzahl. Die bestehenden Modul- und Klassengruppen bleiben
erhalten. Abschlusszeiten und die Zuordnung zu einzelnen Workern können
weiterhin variieren.

## 3. Nachweis und Grenzen

### Vergleich auf demselben Stand

Die lokale Simulation verteilt **alle** Module nach historischen Einzelzeiten
auf den jeweils am wenigsten belegten Worker. Für vier Worker sinkt das
rechnerische Maximum im Zeilenlauf von 917 auf 655 Sekunden und im Zweiglauf
von 801 auf 582 Sekunden. Die Differenz von zusammen 481 Sekunden ist eine
Modellrechnung. Das Plugin priorisiert nur sechs Dateien. Die Simulation
berücksichtigt weder den Prozessstart noch die Vorabverteilung durch xdist,
Speicherdruck oder konkurrierende Arbeit. Der historische Lauf dient der
Auswahl der Kandidaten und ersetzt keinen aktuellen Vergleich.

| Variante | Worker | Aufruf der beiden Gesamtläufe |
|---|---:|---|
| A | 4 | `--dist=loadscope` mit der üblichen xdist-Sortierung, ohne Prioritätsplugin |
| B | 4 | `--dist=loadscope --no-loadscope-reorder` mit Prioritätsplugin |
| C, optional lokal | 6 | wie B, nur die Workerzahl ändert sich |

1. A und B auf demselben Rechner mehrfach in wechselnder Reihenfolge
   ausführen, beispielsweise A–B und B–A. Quellstand, Tests, Lockfile,
   Umgebung, Werkzeuge, sonstige Optionen und gleichzeitige Last konstant
   halten. Erst danach B und C getrennt vergleichen. Jeder Lauf erhält ein
   neues Verzeichnis unter `.codex-artifacts/`. Keine zwei Vollsuiten
   gleichzeitig starten. Bei separater Parallelisierung des Kernlaufs
   benötigt er eine eigene Coverage-Datenbank.
2. Je Lauf die Wandzeit des gesamten Profils und der einzelnen Phasen,
   den maximalen Speicherbedarf der Prozessgruppe, Testzahlen, Fehler, Abbrüche
   und Wiederholungen protokollieren. Für den Entwicklungsweg zusätzlich
   die Zeit von der Pfadauswahl bis zum ersten Testergebnis erfassen.
   Fehlende Messwerte als unbekannt kennzeichnen. Vollständige lokale
   Protokolle, Befehle und Versionen zusammen mit den Berichten aufbewahren.
3. Für jede Variante den bestehenden Identitäts- und Coverage-Nachweis
   prüfen. Zwischen A und B die sortierten Listen aller `nodeids` aus
   `all-collection.json` und `branches-collection.json` je Modus einschließlich
   Mehrfachvorkommen vergleichen. Pro Datei muss die ursprüngliche Reihenfolge
   gleich sein. Eine passende Fallzahl allein erkennt keinen ausgetauschten
   Test. Bei verändertem Stand die Messreihe neu beginnen.
4. Median und Spannweite je Variante berichten. Eine Beschleunigung gilt
   erst bei wiederholt kürzerer Gesamtzeit, gleichen Nachweisen und ohne
   zusätzliche instabile Tests als belegt. Speicherbedarf und Zeitgewinn
   gemeinsam bewerten. Bei widersprüchlichen Ergebnissen weitere Paare
   messen. Für die Rückkehr zu A das Prioritätsplugin und
   `--no-loadscope-reorder` gemeinsam aus beiden Gesamtläufen entfernen.

### Gegenproben

| Eingabe oder Störung | Beobachtbares Ergebnis |
|---|---|
| Netzladung und zusätzlicher Testpfad, vertauscht und doppelt angegeben | Gleiche Vereinigung aller betroffenen Dateien, jeder Pfad genau einmal |
| Eine Regel mit mehreren Testdateien, Varianten oder Suiten | Alle betroffenen Dateien bzw. Suiten stehen im Plan, auch bei Teilbelegen |
| Bekannter Pfad plus unbekannte Datei, gemeinsame Fixture, Löschung ohne sichere Zuordnung, fehlende Git-Basis oder leere Eingabe | Vollständiger Prüfplan mit Grund |
| Unbekannte Regel, defekte Registerverknüpfung oder fehlende Testdatei | Vollständiger Rückfall, kein erfolgreicher leerer Teillauf |
| Neues Modul ohne Zeitwert oder gleicher Dateiname in anderem Verzeichnis | Testobjekte bleiben erhalten und behalten untereinander ihre Reihenfolge |
| Gemischte Klassen und parametrisierte Fälle, wiederholte Sortierung | Identische Reihenfolge je Datei und identische Sammlung bei erneutem Sortieren |
| Ein Fall fehlt, ist doppelt, abgewählt oder durch einen anderen Fall ersetzt | Der Ausführungsnachweis oder der Identitätsvergleich scheitert |
| Worker sammeln unterschiedlich, Quellstand wechselt oder Bericht fehlt | Keine Abnahme, betroffene Läufe auf stabilem Stand wiederholen |

Die lokalen Ausgangsdaten liegen in `.codex-artifacts/sleep-soc/`
(`workflow.md`, `timings.log`, `simulation.log`, `schedule.py`) und
`.codex-artifacts/checks/20261228T220958-47bce86885/` (`run.json`, JUnit,
Sammlungen und Coverage-Berichte). Die Auswahl und Priorisierung müssen auch
in einem frischen Checkout ohne diese privaten Arbeitsnachweise funktionieren.

## 4. Spezifikation für die Entwicklung mit kurzen Regressionen

Der zusätzliche Entwicklungsmodus erweitert die oben beschriebene Dateiauswahl.
Die bestehende Vorschau und `--run` behalten ihren Vertrag. Nach jedem
zusammenhängenden Änderungsschritt soll ein fachlicher Fall innerhalb von
fünf Sekunden antworten. Die kurze Regression soll innerhalb von 15 Sekunden
enden. Maßstab sind mindestens 90 Prozent von mindestens 20 repräsentativen,
wiederholt geprüften Änderungen unter vergleichbarer Last. Ein Syntaxcheck
allein zählt nicht. Zeitgrenzen sind Messziele und dürfen keine Fälle entfernen.

| Stufe | Aufgabe |
|---|---|
| T0 | Kleine fachliche Gegenbeispiele und Schutzgrenzen zuerst |
| T1 | Betroffene Definitionen mit allen Varianten und unmittelbar gekoppelten Regressionen |
| T2 | Bereichsübergreifende Integrationsfälle im Hintergrund |
| T3 | Simulationen, große Matrizen, Wiederanlauf und vollständige Systemfolgen |
| T4 | Bestehende Abnahme auf stabilem Stand und in CI einschließlich aller Coverage- und Identitätsprüfungen |

Für Darstellung (R0) und isolierte Berechnungen (R1) genügen die passenden
Kurztests, solange keine weitere Abhängigkeit betroffen ist. Bei Planung und
Konfiguration (R2) folgen die betroffenen Nachbarbereiche, bei Aktoren,
Versorgung und Speicherung (R3) zusätzlich einschlägige Langtests. Unklare
Zuordnung (R4) löst die breite funktionale Prüfung der möglicherweise
betroffenen Technologien aus. Es gilt die Vereinigung aller betroffenen
Prüfungen mit dem höchsten erkannten Risiko.

## 5. Entwurf für die Entwicklung

Der Plan verknüpft Änderungen des Arbeitsbaums und des Index mit stabilen
Testidentitäten. Dabei berücksichtigt er frühere und aktuelle Symbole,
fachliche Zuordnungen, Abhängigkeiten und Schutzgruppen. Die tatsächliche
Ausführung muss ihre Ergebnisse von der Abnahme getrennt halten. Läufe für
überholte Quellen dürfen keinen aktuellen Erfolg melden. Ein neuer Schritt
hat Vorrang vor eigenen Hintergrundprüfungen. Nach 30 Sekunden Ruhe starten
diese gebündelt. Die Abnahme verwendet die bestehenden vollständigen Profile.

## 6. Bedienung

Einmalig die gesperrten Entwicklungsabhängigkeiten mit
`uv sync --locked --group dev` und `npm ci` installieren. Die Warteschlange
benötigt einen Git-Checkout und lokale POSIX-Dateisperren, beispielsweise unter
Linux oder WSL. Den reinen Kern kann man weiterhin separat mit pytest prüfen.
Für Browserfälle ist das im Projekt verwendete Playwright-Chromium nötig.
Für die vollständigen lokalen Profile den [Prüfrunner](CODEX_FRAMEWORK.md)
einrichten.

```bash
# Bisherige Dateivorschau und expliziter Dateilauf
uv run --locked python -m scripts.test_plan
uv run --locked python -m scripts.test_plan --run --rule BM-PLAN-049

# Neue Auswahl erklären, anschließend nach einer Änderung ausführen
uv run --locked python -m scripts.test_plan --dev --shadow
uv run --locked python -m scripts.test_plan --dev
uv run --locked python -m scripts.test_plan --dev --rule BM-LAST-098

# Einen Bereich unabhängig vom Git-Diff prüfen
uv run --locked python -m scripts.test_plan --area grid-charge
uv run --locked python -m scripts.test_plan --status

# Auf stabilem Stand alle lokalen Profile starten
uv run --locked python -m scripts.test_plan --full
```

Codex startet die Kurzregression nach zusammenhängenden Änderungen. Ein
permanenter Wächter ist nicht nötig. `--dev` vereinigt HEAD, Index,
Arbeitsbaum, neue Dateien und explizite Eingaben. `--shadow` startet keine
Ausführung. `--area` allein ist eine gezielte Auswahl. Zu den verfügbaren
Bereichen gehören `grid-charge`, `fossibot`, `cascade`, `supply`,
`optimization`, `configuration` und `ui`. Unbekannte Zuordnungen lösen
einen begründeten funktionalen Rückfall aus. Bei fehlendem Git-Zugriff kann
der lokale Ausführungsstand nicht bestätigt werden.

Kern und HA können parallel laufen. Pro pytest-Prozess haben einzeln benannte
T0-Fälle Vorrang vor den einzeln benannten T1-Fällen. Die zuerst gemeldete
bestandene Python-Variante umfasst Aufbau, Test und
Abbau. Für Node und Playwright müssen auch Titel und Varianten des jeweiligen
Berichts übereinstimmen. Reine Dokumentänderungen können ausschließlich eine
Registerprüfung auslösen. Bei Änderungen am Frontend zunächst `npm run build`
ausführen. Jeder UI-Lauf prüft die Aktualität des Bundles.

Ein erfolgreicher Vordergrundlauf kann noch offene T2/T3-Ziele enthalten.
`--status` liefert nur bei aktuellem erfolgreichem Abschluss Exitcode 0.
Ein neuer Schritt übernimmt offene Ziele und verdrängt den eigenen alten
Hintergrundlauf. Fehlende frühere Testnamen erweitern die Auswahl auf die
zuständige Technologie und das Register. Nach dem letzten Schritt 30 Sekunden
Ruhe für den Start lassen. Fehlerprotokoll prüfen, Ursache beheben, Prüfung
wiederholen. Überholte Messungen bleiben zur Diagnose lokal erhalten.
Dateisperren koordinieren Prozesse dieses Werkzeugs im selben Checkout.
Direkte Aufrufe von pytest, npm oder externen CI-Runnern separat koordinieren.

`--full` führt `python-full`, `static` und `frontend` parallel aus. Die
Vollständigkeits-, Identitäts- und Coverage-Grenzen gelten unverändert.
Nur mit `--full --reuse` darf der lokale Prüfrunner bereits erfolgreiche,
exakt passende Profile verwenden. CI samt serieller Devcontainer-Prüfung
und unabhängiges Review bleiben gesonderte Abnahmeschritte.

## 7. Auswahl pflegen und messen

Die [Kurztestgruppen](anforderungen/register/kurztests.tsv) enthalten je
Bereich, Stufe und optionalem Pfadmuster eine stabile Test-ID. Pfade, Titel,
Varianten und konkrete Erwartungen bleiben im [Register](anforderungen/README.md).
Die Zuordnung in `scripts/dev_select.py` beschreibt Risiko und Nachbarbereiche.
Mehrere Einträge für eine ID dürfen unterschiedliche Pfade schützen.
Lange Nachweise in T3 behalten sämtliche Parameter. Ein expliziter
Dateilauf mit `--run` bleibt möglich. Die kleine Kaskadenprüfung TEST-03508
prüft gezielt drei Abschaltfolgen, die Übergangsmatrix TEST-01516 bleibt
vollständig erhalten.

Beispiel für eine Änderung der Aktualitätsentscheidung in
`grid_inputs.fresh` gemäß BM-SIG-030. Zunächst den Vertrag und die
Entscheidungsgrundlage prüfen. TEST-03337 muss bei genau 30 Sekunden einen
Leistungswert und bei 31 Sekunden keinen liefern. Den Grenztest und die
Schutzgruppe aktualisieren, anschließend die [Registerpflege](anforderungen/pflege.md)
durchführen. Mit `--dev --shadow --rule BM-SIG-030` die Auswahl prüfen.
`--dev --rule BM-SIG-030` prüft zusätzlich alle Git-Änderungen. Danach
Hintergrundbefund klären, Gegenproben und Abnahme wiederholen.

```bash
# Ergänzende historische Ausführungsbeziehungen messen
uv run --locked python -m scripts.dev_context tests/core/test_grid_charge_plan.py
# Fehlervarianten isoliert einspielen und am zuständigen Kurztest prüfen
uv run --locked python -m scripts.dev_mutations
# Zeitreihe für einzelne Funktionsänderungen in zwei Durchgängen
uv run --locked python -m scripts.dev_benchmark
# Erfolgreiche lokale Kurzläufe oder ausdrücklich benannte JUnit-/Phasendaten
uv run --locked python -m scripts.dev_report
```

Die Werkzeuge schreiben ausschließlich lokale Messdaten unter
`.codex-artifacts/`. Der optionale Kontextlauf verwendet eine eigene
Coverage-Datei. Beobachtungen erweitern die statische Auswahl. Nur eine
erfolgreiche Referenz und ein geladener, durch eine fehlgeschlagene Assertion
im Testkörper erkannter Defekt zählen als Gegenprobe. Syntax-, Start- und
Fixture-Fehler gelten als unvollständig. Produktdateien bleiben unverändert.

Der Benchmark startet pro Szenario einen frischen Interpreter und misst
bis zur ersten Erfolgszeile sowie bis zum Prozessende. Er wiederholt die
vorgegebenen Funktionsänderungen in umgekehrter Reihenfolge. Eine lokale
Git-Testumgebung stellt jeweils die frühere und die aktuelle Definition
gegenüber. Produktdateien und Projektindex bleiben unverändert. Die externe
uv-Vorbereitung und konkurrierende Hintergrundläufe gehören nicht zum
isolierten Vergleich. Echte Änderungen zusätzlich mit
`--dev` messen. Der Bericht weist Ausfälle im Nenner, Lastmittel der letzten
Minute, Median, 90. Perzentil und Maximum aus. Die alte Dateiauswahl bleibt
als Vergleich erhalten. Identische Eingaben müssen dieselben Ziele ergeben.

`.codex-artifacts/test-dev/quality.json` ordnet Laufzeiten den registrierten
Definitionen zu. Unbekannte Messungen bleiben sichtbar. Gleiche
Fixture-Argumente, indirekte Assertions, große Zeitspannen, gleiche
Erwartungstexte und fehlende explizite Kurzbezüge zu Regeln kritischer
ADR-Bereiche sind Prüfkandidaten. Sie belegen für sich weder Redundanz
noch einen fachlichen Fehler. Gemischte Coverage-Profile, parallele
Ausführungen und unterschiedliche Last getrennt bewerten. Vor jeder
Zusammenlegung die vollständigen fachlichen Erwartungen vergleichen.
