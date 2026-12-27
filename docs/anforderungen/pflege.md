# Den Fachvertrag ändern und prüfen

[Einstieg](README.md) · [Gesamtansicht](gesamt.md) · [Quellengeltung](quellen.md) · [Offene Punkte](offene-punkte.md)

## Wo beginne ich?

Über den Anwendungsfall die betroffene Regel suchen. Der fachliche Satz und das beobachtbare Abnahmekriterium werden ausschließlich im Fachkapitel bearbeitet. Bei einer Abweichung zuerst den Geltungsbereich der Quellen klären. Der publizierte Dienst, eine Bedienungsanleitung, ein Designentwurf und eine einzelne Assertion können verschiedene Aussagen enthalten. Die [Quellengeltung](quellen.md) erklärt, wann eine Nachfolgeregel tatsächlich gilt.

| Frage | Redaktionelle Quelle |
|---|---|
| Wer macht was und was geschieht bei einer Störung? | [Anwendungsfälle](README.md#anwendungsfälle) mit geordnetem Normalablauf und Fehlerpfaden |
| Welche Verpflichtung gilt? | [Sechs Fachkapitel](README.md#kapitel) mit BM-Kennungen und ursprünglichen Verweisen |
| Warum gilt der Entwurf? | [Entscheidungen](entscheidungen.md) und [Kontext und Alternativen](adr-kontext.md) |
| Welche Testdefinition ist gemeint? | [Stabile Identitäten](register/tests.tsv) mit Repository-Pfad und qualifiziertem Namen oder originalem JS-Titel |
| Was wird tatsächlich verglichen? | [Erwartungen](register/erwartungen.tsv) einschließlich zutreffender Varianten und verwandter Tests |
| Was fehlt noch? | [Offene Punkte](offene-punkte.md), [Regeln ohne direkten Einzelbeleg](register/teilbelege.tsv) und [Abnahmebedingungen](abnahme.md) |

## Identitäten und Geltung

Die fachlichen Nummernkreise folgen den Verantwortungsbereichen. ANL umfasst Einrichtung und Lebenszyklus, SIG die Verlässlichkeit eingehender Messungen, PLAN die Berechnung, ENER die elektrische Ausführung, LAST die Verbraucher und BET die beobachtbare Oberfläche sowie den Betrieb. PRESENCE bleibt für bestehende und neue Entscheidungen zur Anwesenheit ein eigener Bereich in Kapitel 6.

Neue Nummern folgen je Bereich auf den höchsten vergebenen Wert, einschließlich zurückgezogener Kennungen. Lücken bleiben frei. Die bisherigen Formate bleiben erhalten, darunter die zweistelligen PRESENCE-Nummern. UC und GAP erhalten vier, ADR drei und TEST fünf Ziffern. Eine Prüferwartung ergänzt die Test-ID um einen eigenen fortlaufenden Suffix wie `.E01`. Zuständigkeit, Dateiname, Kapitelreihenfolge und Release beeinflussen die Identität nicht.

Bei Umbenennung dieselbe Zeile im [Testregister](register/tests.tsv) anpassen und geänderte Namen und Pfade in Kapitelverweisen, historischem Befundregister und [ergänzenden Testzuordnungen](entwurfsbezug.tsv) mitziehen. Eine Umbenennung samt altem und neuem Paar aus Pfad und Testname sowie Begründung in [umbenennungen.tsv](register/umbenennungen.tsv) anhängen. Die Prüfung gleicht den neuen Eintrag mit dem Vergleichsstand ab. Bei Teilung oder Entfall den alten Eintrag in [ids.tsv](register/ids.tsv) behalten. Zulässig sind `aktiv`, `ersetzt` mit einem Nachfolger, `aufgeteilt` mit mehreren Nachfolgern und `zurückgezogen` mit Begründung ohne Nachfolger. Nachfolger werden mit Leerzeichen getrennt. In der alten Quelldatei den bisherigen Anker außerhalb der aktiven Tabellenzeilen erhalten und auf die Stilllegung in `gesamt.md` verlinken. Die Gesamtansicht übernimmt Begründung und Nachfolger aus dem Lebenszyklus. Das historische Prüfregister weist frühere Regeln als Archivzeilen mit null aktuellen Fällen aus. Bei der Übernahme einer Regel mit direktem Einzelbeleg die zugehörige Zeile in `teilbelege.tsv` entfernen. Alte Fremdkennungen wie D1 nur zusammen mit der Ursprungsquelle nachschlagen.

## Arbeitsablauf

Voraussetzungen sind die [Projektumgebung](../../CONTRIBUTING.md), die gesperrten Python-Abhängigkeiten und `npm ci` für den Abgleich von JavaScript mit Acorn. Alle Befehle laufen im Projektstamm.

1. Vor dem ersten Eingriff den Quellstand und das Inventar lokal sichern. Die Inventardatei bleibt lokal und wird bei wiederholtem Aufruf nicht überschrieben. Für einen weiteren Vergleich ein eigenes Ziel mit `--output` wählen.
2. **Spezifikation** mit Quelle und Geltung zuerst im Fachkapitel und Anwendungsfall präzisieren. Manuelle Schritte, externen Anteil und offene Entscheidungen samt Grund, Auswirkung und Erwartung aufführen.
3. **Design** mit Begründung und Folgen aktualisieren. Pro Regel ist genau eine ADR primär. Ergänzende Entscheidungen dürfen mehrere Fachpfade betreffen. Codeverweise tragen den relativen Pfad und nach dem Zeichen `#` die Funktion, die qualifizierte Methode oder die Blueprint-Aktion.
4. **Umsetzung** des Nachweises mit positiven und negativen Fällen. Neue Testdefinitionen zunächst mit `migrate --dry-run` abgleichen, dann mit `migrate --apply` ans Register anhängen. Erster Import vergibt die IDs in sortierter Reihenfolge von Datei und Namen. Spätere Änderungen hängen nur neue Nummern an. Bei unbekanntem Entfall ist die Zuordnung ausdrücklich zu klären.
5. Die Erwartung mit ihrer Test-ID, konkretem Effekt, Zielen, Art und Varianten in die TSV-Datei eintragen. Kapitelbezüge müssen auflösbar bleiben. Tests ohne direkten Kapitelbezug erhalten in `entwurfsbezug.tsv` eine explizite ADR. [Zusatzbezüge](register/zusatzbezug.tsv) begründen weitere fachliche Verbindungen desselben Tests. Danach neue Erwartungen registrieren, den Teststand festhalten, Ansichten bauen und prüfen. Automatische Vergabe bestätigt keinen Inhalt.

```bash
uv run python -m scripts.requirements inventory
uv run python -m scripts.requirements migrate --dry-run
uv run python -m scripts.requirements migrate --apply
# Erst nach dem Prüfen der konkret geänderten Test-IDs, hier beispielsweise
# uv run python -m scripts.requirements record TEST-03202
uv run python -m scripts.requirements build
uv run python -m scripts.requirements check
uv run python -m scripts.requirements export
uv run python -m scripts.requirements compare
```

Der Befehl `build` aktualisiert die benannten Testzeilen und erzeugt `gesamt.md` und `pruefregister.md`. Bei Python-Fundstellen im Implementierungsbaum den Symbolnamen in Backticks als Linkbeschriftung verwenden. Bei gleichen Methodennamen ist die Klasse zwingend. Auch innere Servicefunktionen und Modulkonstanten können so adressiert werden. Die historischen Registerspalten und Abschnittstexte stehen in [historie.tsv](register/historie.tsv) und der [Vorlage](register/pruefregister.vorlage). Die drei alten Abschnitte und die 90 früheren offenen oder teilweise belegten Zeilen bleiben als Historie erhalten. Neue aktive Regeln erscheinen im zusätzlichen Abschnitt. Die 73 [Befunde von 0.79.0](befunde-079.md) zählen gesondert.

`check` berechnet die erwarteten Ausgaben im Speicher. Es prüft die Identitäten und Links ohne Neuschreiben und vergleicht den Lebenszyklus mit HEAD oder dem mit `--base-ref` bezeichneten Commit. Eine gelöschte Seite, ein verlorener Test, ein altes Zeilenziel, eine neue ungeklärte Nachweislücke oder eine wiederverwendete ID sperrt den Nachweis. Das Vergleichsinventar verzeichnet Zu- und Abgänge auch bei gleicher Gesamtmenge. Jede Änderung im Produkt oder an den geschützten Referenzdaten wird beim Vergleich als Abweichung gemeldet.

Nach einer Änderung des Tests die konkrete Erwartung gegen die geänderte Assertion prüfen. Erst dann mit `uv run python -m scripts.requirements record TEST-03202` für die tatsächlich geänderten IDs die Prüfsumme in [quellstand.tsv](register/quellstand.tsv) erneuern. Der Befehl nimmt mehrere IDs an und entfernt bei stillgelegten Definitionen deren Prüfsumme. Die Kontrollsumme erfasst den Text der Python-Definition samt Dekoratoren oder den JavaScript-Testaufruf. Ein Verschieben ganzer Blöcke ändert sie nicht. Testdaten, äußere Schleifen und verwendete Hilfsfunktionen brauchen weiterhin eine fachliche Prüfung. Die Laufberichte berücksichtigen auch Änderungen an diesen Dateien.

## Prüfaussage und Reichweite

Eine Erwartung ist **direkt**, wenn die benannte Beobachtung das genannte Einzelkriterium prüft. **Teilweise** begrenzt die Aussage auf den erkennbaren Ausschnitt. Bei den aus Assertions und Prüfhelfern erschlossenen Altbelegen ist das die vorsichtige Vorgabe, bis ein fachlicher Einzelabgleich den weitergehenden Schluss rechtfertigt. **Thematisch** ordnet die Erwartung dem Entwurf zu. Daraus entsteht kein unmittelbarer Fachnachweis. Ein bestandener Softwarefall kann eine fehlende Standortmessung nicht ersetzen. **Manuell**, **extern** und **offen** gehören zum Verfahren der weiteren Prüfung. Ein erledigter Punkt bleibt unter derselben Kennung nachvollziehbar.

`*` bezeichnet die gemeinsame Erwartung der Definition einschließlich ihrer fallabhängigen Bedingungen. Einzelne pytest-Parameter werden exakt wie gesammelt zwischen den äußeren eckigen Klammern angegeben. Mehrere Werte trennt ` | `. Auch führende Leerzeichen im Parameterwert sind bedeutend. Bei neuen Varianten mit anderen Sollwerten separate Zeilen ergänzen. Für zusammengehörige Mutation und Regression, positive und negative Gegenproben oder frühere Fehler andere TEST-IDs im letzten Feld angeben. Reine Hilfsfunktionen und innere Schleifen zählen nicht als separat ausgeführte Testfälle.

## Vollständiges Änderungsbeispiel

Die [ESS-Sperre](04-energie.md#bm-ener-338) gilt auch nach dem Einschalten des Wandlers. Die bisherige Eingangsprüfung TEST-01761.E02 setzt AC-In vor dem Wechsel auf +15 W und den saldierten Netzbezug auf 0 W. Für die spätere Überlappung bleibt sie ein Teilbeleg.

1. Das Abnahmekriterium von BM-ENER-338 präzisieren. Der bestehende [Vertrag zur Quellenwahl](../F-DC24-LIVE-STABILITY.md#bm-ener-338) deckt den späteren Widerruf ab. Der Anwendungsfall bleibt über die [Gesamtansicht](gesamt.md#bm-ener-338) erreichbar.
2. [ADR-108](adr-kontext.md#adr-108) verbindet die Regel mit der ESS-Prüfung. Das Netzteil bleibt bei verlorener Evidenz in Betrieb. Das Überlappungsfenster hat eine gesonderte Entscheidung.
3. Der [test_ess_positive_ac_in_revokes_dc24_overlap](../../tests/ha/test_documented_contracts.py#L50) qualifiziert den Ladepfad mit saldiert 0 W, wartet mittels virtueller Uhr bis beide Quellen eingeschaltet sind und variiert AC-In. TEST-03202.E01 prüft bei `grid-draw` mit +1 W den ausbleibenden AUS-Befehl. TEST-03202.E02 prüft bei `qualified` mit −250 W das zulässige AUS. Beide Erwartungen verlinken TEST-01761.
4. Beim erstmaligen Eintragen die beiden Varianten in `register/erwartungen.tsv` ergänzen, mit `migrate --apply` registrieren und mit `record TEST-03202` die geprüfte Definition festhalten. Auf dem bereits migrierten Stand ist kein erneutes Festhalten nötig. Den Test ausführen, beide Varianten im Laufbericht und die aktualisierten Links kontrollieren. Danach müssen eine zweite Generierung und die schreibfreie Prüfung ohne Änderung enden.

```bash
uv run pytest tests/ha/test_documented_contracts.py -q
uv run python -m scripts.requirements build
uv run python -m scripts.requirements check
uv run python -m scripts.requirements export
```

Die lokale Suche liegt unter `.codex-artifacts/requirements/export/index.html`. Dort BM-ENER-338 öffnen, den Erwartungen folgen und über TEST-03202 zur Architekturentscheidung zurückgehen. Weitere Ansichten sind `katalog.json`, `katalog.tsv` und `beziehungen.tsv`. An den öffentlichen Vertrag gehören weder Exportdateien eines Haushalts noch Diagnoseinhalte oder lokale Werkzeugprotokolle.

## Zusammengehörige Entscheidungen prüfen

Jede Zeile in [Entscheidungen](entscheidungen.md) gehört ohne Leerzeile in den zugehörigen Tabellenblock. Die erste Gruppe vergibt genau eine primäre ADR je Regel. Die ergänzenden Gruppen enthalten technische Qualitätssicherung oder fachliche Teilpfade. Beim Verschieben einer Regel die [Kontextzeile](adr-kontext.md) mitprüfen. Der Titel muss zum Beschluss passen. Jeder dort als Beleg genannte BM-Verweis muss in der vollständigen Regelmenge der Entscheidung stehen.

Bei einer neuen fachlichen Freigabe die Statuszeile anhand der gesamten Regelmenge abgleichen. B allein trägt „belegter Fachvertrag“, I oder E ohne B tragen „fachliche Validierung offen“. Bei gemischter Geltung gilt „Fachstatus je Regel“. Der Abschnitt Qualitätssicherung behält seine eigene Kennzeichnung. Der reguläre schreibfreie Check meldet Abweichungen. Ob ein Symbol die Entscheidung fachlich trägt und eine Alternative historisch diskutiert wurde, bleibt Gegenstand des Reviews.
