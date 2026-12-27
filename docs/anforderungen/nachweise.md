# Von einer Regel zum Code und zurück

Die [Gesamtprüfung](../REVIEW_0.80.0.md) beschreibt den Ausgangsstand. Für die aktuelle Zuordnung sind die sechs [Fachkapitel](README.md), das [Prüfregister](pruefregister.md) und die [Architekturentscheidungen](entscheidungen.md) maßgeblich. Die [Abnahme](abnahme.md) trennt Softwareprüfung, unabhängiges Review und Standortnachweis.

## Suchen und exportieren

Zur [Pflege und lokalen Suche](pflege.md) gehört `uv run python -m scripts.requirements export`. Die HTML-Datei läuft offline und verbindet Akteure, Regelkriterien, Entscheidungen, Symbole, Testdefinitionen, Erwartungen und Prüfpunkte in beiden Richtungen. Der Status einer Erwartung lässt sich unabhängig vom Typ filtern. Das JSON enthält alle Felder samt Hin- und Rückwegen. Die Tabelle `beziehungen.tsv` enthält jede gerichtete Beziehung genau einmal. Im Export stehen nur die Katalogdaten. Laufberichte und Anlagenbeobachtungen werden getrennt aufbewahrt.

Für die bisherigen drei Tabellen erzeugt `uv run python -m scripts.check_traceability` drei lokale UTF-8-Tabellen mit Tabulator als Trennzeichen. Mit `--output VERZEICHNIS` lässt sich das Ziel ändern. Pfade gelten ab Projektwurzel, Zeilennummern ab eins.

| Gesucht | Tabelle unter `.codex-artifacts/trace/` | Vorgehen |
|---|---|---|
| Regel und Kapitelverweis | `regeln.tsv` | Nach BM-ID filtern. Jede Zeile nennt eine Testdefinition, die primäre ADR und die zugehörigen Symbole. |
| Bedeutung eines Tests | `tests.tsv` | Nach Dateipfad und Testname suchen. Für jede direkt verlinkte Regel gibt es eine Zeile. Bei reinem Entwurfsbezug bleiben direkte BM-ID und Regelort leer. |
| Auswirkungen einer Codeänderung | `entscheidungen.tsv` | Nach `Datei:Zeile#Symbol` oder Symbolnamen suchen. Die Spalte „Zuordnung“ trennt primäre von ergänzenden Entscheidungen. Pro ADR und Symbol sind Regelorte und BM-IDs in gleicher Reihenfolge aufgeführt. Mit der ADR lassen sich in `tests.tsv` auch ergänzende Regressionstests finden. |

Beispiel für einen Einstieg über das Replay-Datenformat und einen Rückweg über das betroffene Modul

```bash
uv run python -m scripts.check_traceability
rg 'BM-BET-087' .codex-artifacts/trace/regeln.tsv
rg 'core/replay.py:' .codex-artifacts/trace/entscheidungen.tsv
rg 'ADR-085' .codex-artifacts/trace/tests.tsv
```

Der ADR-Kontext beschreibt die gemeinsam betroffenen Verträge einer Entscheidung. Er bestätigt weder die Abdeckung jeder dieser Regeln durch den jeweiligen Test noch die Ausführung jedes aufgeführten Symbols. Die ergänzenden Entscheidungen beschreiben Qualitätsprüfungen und fachliche Teilpfade wie die befristete Übergabe bestätigter Quellen. Historische Befunde bleiben als eigene [Nachweisreihe](befunde-079.md) erhalten.

## Aktualisieren und prüfen

Der [Pflegeablauf](pflege.md#arbeitsablauf) führt von der fachlichen Änderung bis zur neuen Prüfsumme. Mit `uv run python -m scripts.requirements build` die Ansichten erzeugen. Danach `uv run python -m scripts.requirements check` ausführen. Die Prüfung kontrolliert zusätzlich zu den historischen benannten Testlinks die Lebensläufe, alle Erwartungen, echte Python- und JavaScript-Deklarationen, Umbenennungen, Dokumentziele und den Stand der abgeleiteten Dateien. Komplette BM-Kennungen in den Quellen müssen registriert sein.

## Gemeinsamer Laufbeleg

Für jeden Lauf ein neues lokales Verzeichnis verwenden. Die Profile `python-full` und `frontend` liefern dieselben Berichte in ihren jeweiligen Ausgabeordnern. Deren absolute Verzeichnisse als `PY` und `JS` setzen. Der folgende Aufruf setzt voraus, dass beide Profile auf demselben, weiterhin unveränderten Stand erfolgreich waren. Die Liste der Abnahmeergebnisse bleibt lokal.

```bash
uv run python -m scripts.check_test_execution \
  --pytest "$PY/all.xml" --pytest-collection "$PY/all-collection.json" \
  --branches "$PY/branches.xml" --branches-collection "$PY/branches-collection.json" \
  --node "$JS/frontend.xml" --node-execution "$JS/frontend-execution.jsonl" \
  --browser "$JS/browser.xml" --browser-execution "$JS/browser-execution.json" \
  --csv "$PY/abnahme.csv"
```

Die Befehle zum Erzeugen der einzelnen Berichte stehen in der [CI-Konfiguration](../../.github/workflows/validate.yml). pytest sammelt die exakten Varianten vor der Ausführung und bindet sie an JUnit, den Abdeckungsmodus und den Quellstand. Bei mehreren Workern müssen die Sammlungen übereinstimmen. Zeilen- und Zweiglauf müssen dieselben Fälle ausführen. Abgewählte, doppelte, fehlgeschlagene, fehlende und übersprungene Fälle sperren den Nachweis. Node liefert zum Titel die Quelldatei. Playwright liefert Projekt, Datei, Gruppen und Titel. Das Skript vergleicht die Fallmenge der Runner mit der dokumentierten Definition, dem JUnit-Bericht und den Varianten der Prüferwartungen. Neue Titelvorlagen brauchen eine explizite Auflösung in `targets`.

Ein Aufruf nur mit JUnit ist eine Diagnose. Für die gemeinsame CSV werden alle Identitätsnachweise benötigt. „Bestanden“ bezieht sich auf die ausgeführten Kapitelverweise oder historischen Befunde. Eine Regel kann mehrere Varianten desselben Tests verwenden. Die Summe der Zeilen ist daher keine Anzahl eindeutiger Tests. Ob der beobachtete Effekt die Verpflichtung tatsächlich belegt, steht in den [Erwartungen](register/erwartungen.tsv). Die [offenen Punkte](offene-punkte.md) bleiben separat zu beurteilen.

## Messgrenzen des Betriebsarchivs

Bei der Inspektion zu [GAP-0013](offene-punkte.md#gap-0013) die in TEST-03245 geprüften Produktivwerte in den folgenden Pfaden bis zur Zählung oder Verdrängung verfolgen. Die verkleinerten Budgets der Verhaltenstests erlauben eine gezielte Überschreitung. Die tatsächlichen Grenzwerte stehen im [Vertrag zur Aufbewahrung](06-betrieb.md#bm-bet-042).

| Ziel | Prüfschritt und erwartete Beobachtung |
|---|---|
| BM-BET-042, BM-BET-140 | In [der Altersprüfung](../../custom_components/battery_manager/operation_history.py#L389) auch nach einem Uhrzeitrücksprung alle betroffenen Zeilen betrachten. TEST-03244 liest den nicht mehr zusammenhängenden Sequenzbereich aus der zweiten Generation zurück. |
| BM-BET-043 | In [allen Segmenten](../../custom_components/battery_manager/operation_archive.py#L286) und beim Schreiben der [Blöcke](../../custom_components/battery_manager/archive_storage.py#L47) dieselbe Ereignisgrenze verwenden. TEST-02488 kontrolliert die gemeinsame Summe nach dem Segmentwechsel. |
| BM-BET-044 | Vor der [Manifesttransaktion](../../custom_components/battery_manager/archive_storage.py#L1134) und dem [atomaren Schreiben](../../custom_components/battery_manager/archive_storage.py#L1192) den bestehenden Dateiumfang plus neuem Inhalt betrachten. TEST-03246 nutzt eine dünn belegte Datei und prüft die logische Dateilänge am Grenzwert und ein Byte darüber. |
| BM-BET-045 | Bei den [aufbewahrten Blöcken](../../custom_components/battery_manager/archive_storage.py#L1070) die Summe nach der Verdrängung betrachten. TEST-01338 prüft die Auswahl des ältesten Blocks. |
| BM-BET-046 | Das [logische Journal](../../custom_components/battery_manager/operation_history.py#L30) zählt komprimierte Pläne und Ereignisse. TEST-02491 prüft die Freigabe des alten Plans. Die Zahl ist keine Messung des Prozessspeichers. |
| BM-BET-047 | Den aktuellen Tag im [Berichtsfenster](../../custom_components/battery_manager/operation_history.py#L412) und den [segmentübergreifenden Bestand](../../custom_components/battery_manager/operation_archive.py#L311) mitzählen. TEST-02489 wechselt die Zeitzone und prüft das gemeinsame Budget. |

## Einzelabgleich der bisherigen Teilbelege

Die [Migrationsbilanz](migration.md) hält den ursprünglichen Stand fest. Im Folgeabgleich vom 27. Dezember 2026 wurde für alle 454 damaligen Ausnahmen mindestens eine konkrete Erwartung gegen das Einzelkriterium geprüft. Bei Mehrfachzielen blieb die gemeinsame Aussage erhalten, eine stärkere Bewertung wurde für das tatsächlich geprüfte Ziel gesondert geführt. Die [verbleibenden Ausnahmen](register/teilbelege.tsv) sind die aktuelle, schreibfrei geprüfte Differenz. Ein direkter Einzelbeleg bestätigt weder weitere Bedingungen derselben Regel noch eine Fachfreigabe.

- **Fehlerpfad im Lerner**. Der ursprüngliche Test zu BM-PLAN-084 erreichte seinen simulierten Recorder-Ausfall bei einem Altprofil ohne historische Konfiguration nicht. TEST-02007 muss den Abruf nun tatsächlich erreichen und anschließend Profilwerte, Quellbindung und Zeitstempel gemeinsam erhalten.
- **Historische Bilanz**. Die Reservefelder und das später eingeführte Netzteilfeld haben unterschiedliche Vorgänger. TEST-03251 lässt das additive Feld weg und verändert zur Gegenprobe den verbleibenden Netzbezug um 1 Wh. TEST-00895 prüft die historische Berechnung.
- **Planungshorizont**. [R4 bis R6](../F-NIGHT-RESCUE.md) trennen die erste exportierende Stunde von der Energie der gesamten zusammenhängenden Episode und vom Horizont der Lastbuchung. Diese Unterscheidung ist in BM-PLAN-049 präzisiert. TEST-00495 trennt Kandidatenindex und Energiemarge von der wirksamen Kürzung. TEST-00575 prüft die Sechs-Slot-Grenze. TEST-00494 kontrolliert, dass Lastbuchungen über die tatsächlich verkürzte Vergleichszeit hinausreichen.
- **Betriebsdaten**. TEST-03244 prüft den produktiven Archivpfad unter einem isolierten HA-Konfigurationsverzeichnis und die Trennung zweier Einträge. Das ist ein Einzelbeleg für die lokale Ablage. Eine Aussage über sämtliche möglichen ausgehenden Netzwerkverbindungen erfordert eine gesonderte Prüfung des gesamten Übertragungswegs.
- **Preisabdeckung**. Bei der Nacharbeit zu [GAP-0018](offene-punkte.md#gap-0018) verbindet die [gemeinsame Referenz](../../tests/fixtures/market-coverage.json) den HA-Sensor mit beiden Berichten. Der aktuelle Wert fehlt in der Preislücke. Die ältere Darstellung über Randzeiten ist nur für Daten ohne das neue Intervallfeld vorgesehen.
- **Verbleibender Teilbeleg**. Die reguläre Erstinstallation über HACS ist unter [GAP-0001](offene-punkte.md#gap-0001) beschrieben. Die übrigen [Standort- und Freigabeprüfungen](offene-punkte.md) gelten unabhängig von dieser Liste.
