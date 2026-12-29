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
