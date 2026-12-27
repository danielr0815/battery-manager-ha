# Übernahme des Fachvertrags am 27. Dezember 2026

Die Zahlen und die damalige Arbeitsreihenfolge dokumentieren den Abschluss der **Erstmigration**. Für den nachfolgenden Abgleich gelten der [Einzelabgleich der Teilbelege](nachweise.md#einzelabgleich-der-bisherigen-teilbelege), die [Klärung der fachlichen Geltung](quellen.md#klärung-der-fachlichen-geltung) und der jeweilige Status der [Prüfpunkte](offene-punkte.md).

[Einstieg](README.md) · [Pflege](pflege.md) · [Abnahme](abnahme.md) · [Offene Punkte](offene-punkte.md)

Der Ausgangsstand war der Arbeitsbaum zu `0a540c3a3f1d8fa4fc6fbed1108421458faa7aee` einschließlich vorliegender Änderungen und neuer Dateien. Die lokale Sicherung umfasst 592 Dateien mit Einzelprüfsummen. Der SHA-256-Wert des Eingangsmanifests ist `a2804ecb1424782e5acb55c123d481a52898e8d53331896a94691adba04af998`. Ein Checkout des Commits allein würde diese Eingabe nicht rekonstruieren. Datenauszüge aus dem Betrieb, Arbeitskopien und Prüfprotokolle bleiben lokal.

## Welche Mengen haben sich geändert?

| Gegenstand | Eingang | Nach Übernahme |
|---|---:|---:|
| Markdown im Projektstamm, in docs, images und .github | 194 | 205 |
| Fachquellen mit F-Präfix | 65 | 65 |
| Regeln in den sechs Fachkapiteln | 493 | 498 |
| Architekturentscheidungen | 110 | 112 |
| Bezüge zwischen Entscheidung und Regel | 519 | 524 |
| Bezüge zwischen Entscheidung und Implementierung | 599 | 614 |
| Unterschiedliche Implementierungsziele | 553 | 566 |
| Testdefinitionen | 3.201 | 3.243 |
| Davon mit Kapitelverweis | 854 | 862 |
| Davon ausschließlich über eine Entscheidung zugeordnet | 2.347 | 2.381 |
| Einzelne Testverweise aus den Fachkapiteln | 1.029 | 1.044 |
| Testverweise der 73 historischen Befunde | 163 | 163 |

Der Vergleich zählt Pfad und qualifizierten Namen unabhängig von Zeilenverschiebungen. Die 976 Kern-, 127 Node- und 90 Browserdefinitionen bleiben erhalten. Zu 1.993 HA-Definitionen kommen vier mit sechs Fällen. Zu den 15 bisherigen projektweiten Tests kommen 38 Prüfungen des Katalogs und der Laufberichte. Die erfassten 157 Produkt-, Konfigurations-, Abhängigkeits- und Golden-Dateien werden byteweise über ihre Prüfsummen verglichen.

## Woher kommen die Abweichungen?

- Die neuen Regeln zu [Entfernung](01-anlage.md#bm-anl-029), [Hauptprognose](06-betrieb.md#bm-bet-141), [Ressourcenverbrauch](06-betrieb.md#bm-bet-142), [Verlauf](06-betrieb.md#bm-bet-143) und [später Planquelle](06-betrieb.md#bm-bet-144) lösen Zusagen aus bestehenden Quellen auf. Die [Entscheidungen](entscheidungen.md) ergänzen ADR-111 und ADR-112. ADR-094 deckt die Zuordnung der Planquelle ab. ADR-098 führt zu den Prüfwerkzeugen.
- 18 zusätzliche und drei entfallene Kapitelverweise ergeben zusammen 15 mehr. TEST-01655 und TEST-01760 belegen keine Altanlagenmigration nach BM-ENER-333. Sie bleiben beim jeweiligen Entwurf. TEST-01846 prüft unzulässige Pfade nach BM-BET-023 und gibt keine Auskunft über das Standardverzeichnis nach BM-BET-089.
- Sechs frühere Entwurfszuordnungen sind jetzt zusätzlich durch Kapitelverweise erschlossen. Ihre früheren Beziehungen bleiben im [Zusatzregister](register/zusatzbezug.tsv) mit Begründung erhalten. Keine bisherige Regel, Entscheidung oder Testdefinition entfällt. Alte Registerabschnitte behalten ihre Überschriften, früheren Einstufungen und Zusatzhinweise. Verschobene Python-Fundstellen der 0.79-Rückschau und der Archivgrenzen werden gegen die benannten Deklarationen geprüft.
- Die 65 [Anwendungsfälle](README.md#anwendungsfälle), ihre Regelbezüge und die [Entscheidungskontexte](adr-kontext.md) machen Rollen, Fehlerpfade und die Grenze zwischen belegter und rekonstruierter Begründung sichtbar. Fachstatus zum Migrationszeitpunkt sind 481 belegte, zehn rekonstruierte und sieben vorgeschlagene oder zu klärende Regeln.

## Was belegt die Migration?

Das [Erwartungsregister](register/erwartungen.tsv) enthielt zunächst 3.597 Aussagen. Davon waren 53 direkt einem Einzelkriterium zugeordnet, 967 begrenzte Teilbelege und 2.577 thematische Aussagen zum Entwurf. 44 verschiedene Regeln hatten mindestens einen als direkt bewerteten Einzelbeleg. Bei den übrigen 454 Regeln war die Begrenzung ausdrücklich festgehalten. Die [Ausnahmeliste](register/teilbelege.tsv) gibt jeweils den aktuellen Stand wieder. Ein direkt belegter Grenzfall bestätigt nicht automatisch alle übrigen Bedingungen einer Regel.

Die Erstaufnahme verwendet die konkreten Vergleiche, erwarteten Ausnahmen, Prüfhelfer und Varianten aus dem Testquelltext. Fachlich überprüfte Stichproben präzisieren insbesondere Zeitumstellung, Quellenwechsel, Budgetgrenze, Löschung, Freigabedauer, SOC und Gerätekarte. Automatisch ausgelesene Ausdrücke sind als solche zu lesen. Ihr Zusammenhang mit dem fachlichen Ziel muss bei der weiteren Einzelprüfung bestätigt werden. 173 Verweise verbinden Erwartungen mit verwandten Definitionen. Eine thematische Nachbarschaft beweist keine Fehlererkennung durch Mutation.

## Reihenfolge für die weitere Abnahme

1. Die offenen [P1-Punkte](offene-punkte.md) zur tatsächlichen Versorgung, Reihenfolge von Aktorbefehlen, Grenzen des Archivs, unabhängigen Messrollen, Löschumfang und abgelaufenen Anmeldung klären. HACS-Erstinstallation und Freigabe mit demselben Stand separat nachweisen. Standortprüfungen folgen dem [Betriebsleitfaden](../project-knowledge/05-anlage-und-betrieb-runbook.md).
2. Die P2-Nachweise zu Gerätekurve, SOC, Beobachtungsfenstern und Exportbeschreibung getrennt erbringen. Die offene P3-Einstufung dokumentieren. Eine tatsächliche Bestätigung kommt von den jeweils Zuständigen.
3. Je Fachbereich die übrigen Teilbelege zuerst gegen die Fehlerpfade und Grenzwerte lesen. Konkrete Effekte und Varianten präzisieren, Lücken benennen und bestätigte direkte Belege aus der Ausnahmeliste entfernen. Nach jedem Schritt den [Katalog neu prüfen](pflege.md#arbeitsablauf) und die [Läufe abgleichen](nachweise.md#gemeinsamer-laufbeleg).
