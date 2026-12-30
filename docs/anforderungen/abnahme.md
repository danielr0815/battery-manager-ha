# Fachliche Freigabe und Prüfnachweise

<a id="fassung-15-für-0811"></a>

<a id="fassung-16-für-0812"></a>

<a id="fassung-17-für-0820"></a>

## Fassung 1.14 für 0.89.0

| Prüfszenario | Beobachtbares Ergebnis |
|---|---|
| Netzbezug ohne direkte Hausmessung | Der Pfeil am Netz bleibt sichtbar. Aus drei gültigen AC-Werten berechnet die Übersicht die AC-Restlast. Bei 218 W und zwei AC-Netzteilaufnahmen von 47 W und 51 W bleiben 120 W übrige AC-Last. Ein fehlender Eingang verhindert die Aufteilung. |
| Gleichzeitige DC-Meldungen | −15 W Austausch zum Batterieanschluss bei 0 W Batteriesaldo ergeben genau dort einen Rückfluss. Netzteile liefern nur in ihren Kreis, der Wandler nur von 48 V zu 24 V. Bei fehlender Messung belegt EIN keine Leistung. Widersprüche lassen den betroffenen Weg ruhen. |
| Optionen und Leserechte | Eine explizite Sensorwahl hat Vorrang vor der Victron-Erkennung. Gleich benannte fremde Sensoren reichen dafür nicht. Nach Entfernen einer Auswahl oder Entzug von Rechten bleibt kein Zugriff über alte Werte oder Gerätebestätigungen erhalten. |
| Anzeige und Ablauf | Auf schmalen und breiten Ansichten bleiben Pfeile bei reduzierter Bewegung sichtbar. Bei normaler Bewegung folgen Punkte der Richtung und verändern mit der Leistung ihre Geschwindigkeit. Nach Ablauf einer Messung endet die Bewegung auch ohne neue Meldung. |
| Gleichbleibende Messungen | Die Übersicht berücksichtigt eine neue Meldezeit nur für dieselbe berechtigte Quelle und dieselbe Änderungszeit. Nur die erneut gemeldete Leistung bleibt aktuell. Bei ausbleibender Antwort läuft der Wert regulär ab. Mit Verlassen der Übersicht enden die Abfragen. |
| Einzelspeicher | Das Symbol erklärt die Aktion auf Deutsch und Englisch bei Mauszeiger und Fokus. Der Gerätelink öffnet die Details. Nur eine zulässige bestätigte Abfrage sendet genau einen Auftrag an den gewählten Speicher. Zustandsmeldungen unterscheiden Messung und Rückstellung. |

Die [Prüfszenarien](../F-PANEL.md#energiefluss-und-speicherbedienung-ab-0890) werden mit lokalen HA-, Node- und Browserfällen geprüft. Vollständige lokale Profile und unabhängiges Review sind gesondert nachzuweisen. Die tatsächliche Verdrahtung und Vorzeichenkonvention einer installierten Anlage bleiben vor Ort zu beurteilen. [Vertragszuordnung](zuordnung.md#fassung-114-für-0890) · [Prüfregister](pruefregister.md)

## Fassung 1.13 für 0.88.0

| Prüfszenario | Beobachtbares Ergebnis |
|---|---|
| Kleine Anlage und fehlende Messrollen | Belegte gerichtete Pfade bleiben in schmaler und breiter Ansicht sowie mit reduzierter Bewegung verständlich. AC- und DC-Messgrenzen bleiben erkennbar. Fehlende Leistung wird kenntlich gemacht. |
| Ortskalendertag mit Messlücke und Teilintervall | Istwert seit Ortsmitternacht, Rest und Tag sind unterscheidbar. Fehlende Abdeckung unterbindet das Archivmittel oder die betreffende Tageserwartung. Bestehende realisierte Zähler zählen innerhalb ihres Geltungsbereichs. Liegt der gemessene Archivabschluss nach Planbeginn, zählt nur der anschließende Prognoseanteil. Auch eine offen gehaltene Ansicht überschreitet die Tagesgrenze ohne alte Tagesrechnung. |
| Winterverlauf mit geringer Restentladung, Quellenwechsel und fehlender AC-Leistung | Nur die passende lückenlose Beobachtung über 30 Minuten trägt die zusätzliche bedingte SOC-Anzeige. Die Lade- und Entladegrenzen passen beim Zeitsprung, beim Ende der Stützung und beim Widerruf zur ausgewählten Kurve. |
| Gerätemeldung und Betriebsaktion | Bestätigter Schlaf, ausstehende Bestätigung und messbare Leistungsabweichung sind unterscheidbar. Tastatur und Touch erreichen Schalter und einmalige Aktionen. Erst die bestätigte HA-Rückmeldung ändert den zugänglichen Schalterstatus. |
| Manuelle SOC-Abfrage mit virtueller Zeit | Unter den Schutzbedingungen darf `auto` bei schlafendem konfiguriertem Ausgang und bestätigt ausgeschaltetem Lade-Gate messen. Eine neue SOC-Meldung erhält ihren Messzeitpunkt und beendet die Freigabe vor Ablauf der Höchstdauer von 120 Sekunden. Beim F2400-Szenario mit fünf Minuten konfigurierter Mindest-Einschaltdauer erlaubt die sicher bestätigte, eigene Messabfrage nach zehn Sekunden die Rückstellung. Bei aktivem oder unbestätigtem Ausgang kann die Rückstellung länger dauern. Solange der Ladepfad nachweislich inaktiv ist, kann ein anderer Speicher nach seinen eigenen Regeln laden. Fremder Einschaltbesitz, Lade-Gate und Auftragsliste bleiben gewahrt. Fristablauf, paralleler Aufruf, fehlende Freigabe, Schreibfehler und Wiederanlauf prüfen Sperre und Rückstellpflicht. |
| Erzwungene Entfernung und offene Rückstellung | Der Controller verschwindet aus dem öffentlichen Zugriff und die normale Regelung endet. Mit verfügbarer Laufzeit bleibt die Rückstellung aktiv, ohne Laufzeit bleibt ihr Nachweis erhalten. Nach bestätigter Rückstellung in derselben HA-Sitzung werden die eintragsgebundenen Speicher gelöscht. Eigene Ausgänge und Exportvorgaben werden unter bestätigter Schalthoheit zurückgenommen. Eine fremde EIN-Kante während des Entladens oder ein neuer fremder Sollwert bleiben gewahrt. Fehlt die Schreibquittung für den Abschluss, bleiben Beobachter und alter globaler Besitzer bis zur nächsten bestätigten Speicherung aktiv. |

Die Abnahme verlangt lokale HA-, Node- und Browserbefunde, unabhängige Prüfung und alle vollständigen lokalen Profile auf stabilem Stand. [Vertragszuordnung](zuordnung.md#fassung-113-für-0880) · [Prüfregister](pruefregister.md)

## Fassung 1.12 für 0.87.1

Die [präzisierten Regeln](zuordnung.md#fassung-112-für-0871) verbinden Recorder- und Rechteprüfungen in Python mit Prüfungen der Zeitachse, Bilanz und Darstellung im Frontend. Das [Prüfregister](pruefregister.md) führt die Einzelerwartungen. Die Standortprüfung prüft die tatsächliche Zuordnung, Aktualität und Verfügbarkeit der Messquellen ohne Geräteaktion.

## Fassung 1.11 für 0.87.0

Die [Seitenleiste und die fünf Karten](06-betrieb.md#battery-manager-in-der-seitenleiste) werden mit lokalen Browserfällen, Zeitreihen und HA-Tests geprüft. Eine isolierte HA-Instanz prüft Anmeldung, Menü, Modulversion, Energiefluss, Navigation und erneutes Laden. Weitere Fälle prüfen Rechteverlust bei unveränderten Sensorwerten, verspätete Antworten, gleich benannte Speicher, B2 über B1, fehlende Pläne, Zeitumstellungen, Bedienung per Tastatur und Touch sowie schmale und vergrößerte Ansichten.

Die Nachweise für die [Vollansicht](06-betrieb.md#geräte-und-bedienoberfläche) und die [Netzladeaktionen](06-betrieb.md#gezielte-netzladung) gelten weiter. Ein lokaler Bedienfall bestätigt den angeforderten Dienst und die ausgewertete Rückmeldung. Für die tatsächliche Wirkung an der Anlage gelten weiterhin die jeweiligen Standortnachweise.

## Fassung 1.8 für 0.83.0

Der [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme) führt die prüfbaren Anforderungen des Betreiberauftrags. [Zeitplanung](03-planung.md#gezielte-netzladung) und [Schalthoheit](04-energie.md#gezielte-netzladung) werden mit virtueller Zeit, negativen Schutzfällen und simulierten Rückmeldungen geprüft. Die [Bediennachweise](06-betrieb.md#gezielte-netzladung) umfassen HA-Aktionen, Gerätezuordnung und Browserbedienung mit HA-Ortszeit. Das [Prüfregister](pruefregister.md#weitere-nachweise) führt die Testdefinitionen. Ein durchgeführter Lauf ist zusammen mit dem geprüften Quellstand zu dokumentieren.

Die [Eingabe am Helfer](anwendungsfaelle/04-energie.md#uc-0073) verlangt getrennte Prüfungen für 0 W, positive Vorgabe, befristete Einspeisung und den Abbruch laufender Netzladungen. Am Standort die Herkunft der HA-Meldungen und die tatsächliche Rückgabe prüfen.

Die Nachweise für den [Grundsollwert](../F-GRID-CHARGE.md#grundsollwert-bei-netzbezug) umfassen die unveränderte Leerlaufvorgabe, den Wechsel zur Ladung und die bestätigte Rückgabe einschließlich manueller Eingriffe und Neustart.

Die Nachweise zum [Bezugssollwert](04-energie.md#bm-ener-359) prüfen den Start und die Rücknahme ohne nutzbare optionale Korrektur, die Rückkehr zur Korrektur und ihren Ablauf nach 30 Sekunden. Auch bei 0 W Korrektur erfordern Start und Rücknahme eine passende, aktuelle ESS-Rückmeldung.

Die Standortabnahme erfordert belegte Zuordnung und Meldungszeiten für saldierte Netzleistung, AC-Ausgang und Batterieleistung sowie die korrekte Rückmeldung der Ladesperre, des Entladelimits und des ESS-Sollwerts. Vor Bestätigung der Übernahme beendet der Betreiber die bisherige konkurrierende Regelung außerhalb der Integration. Bei bereits bestätigter Übernahme muss die ausschließliche Zuständigkeit vor dem Update feststehen. Automatisierte Fälle prüfen die Übernahmebestätigung, die Unabhängigkeit von früheren Automationszuständen und die Rückstellung anhand tatsächlicher Aktorrückmeldungen. Dazu gehören Neustart mit gesperrten Freigaben, geänderte Bindungen, Meldelücken knapp über 30 Sekunden und der Abbruch des Hauptauftrags bei erkannter manueller Sperre während des Wiederanlaufs. Der Standortnachweis umfasst die Zuständigkeit und die realen Rückmeldungen. [Standortprüfung](offene-punkte.md#gap-0019)

## Fassung 1.3 für 0.80.0

Die automatischen Nachweise für A bis C stehen je Vertrag in der [Matrix](pruefregister.md#fassung-13-für-0800). Der gemeinsame Lauf führt die vollständigen Testberichte für Kern, Home Assistant und Frontend auf demselben Quellstand zusammen. Die Prüfgrenzen für Kern, Gesamtumfang und einzelne HA-Module, gezielte Zweige, Golden-Replays, statische Prüfungen und Browser gelten für Korrekturen ebenso wie für die erste Umsetzung. Eine verlinkte Testdefinition ist eine Zuordnung. Der passende JUnit-Bericht belegt ihre Ausführung. Die unabhängige fachliche und technische Abnahme wird separat dokumentiert.

| Nachweis | Prüfgrundlage |
|---|---|
| Archivleistung | Identisches Archiv, identischer rekonstruierter Inhalt einschließlich Plänen, Ereignissen und Tagesberichten. Mindestens 50 % weniger Wiederherstellungsaufwand im Vergleich, Thread-CPU und Wandzeit separat, Speicher in eigenem Lauf. |
| Planner-Leistung | 64 Schritte und mindestens 20 warme Läufe je Stand mit identischen Eingaben. Zusätzlichen CPU-Aufwand gegenüber 0.78.0 mindestens halbieren und Abweichungen für Reserve, Kaskaden, Teilstunden und Zeitumstellung begründen. Golden- und Replay-Vergleiche sichern die Semantik. |
| Veröffentlichte Oberfläche | Alle fünf Kartentypen auf Deutsch und Englisch, Tastaturbedienung sowie 320, 390, 768 und 1200 px und 200 % Zoom. Fehlende Prognose, verfügbare unabhängige Diagnosen und wartende Übergabe gehören zur Prüfung. |
| Release und Installation | Lokale und GitHub-Prüfungen, unabhängige Abnahme ohne offene hohe oder kritische Integrationsfehler, veröffentlichte Artefakte desselben Commits, verifizierte verschlüsselte Sicherung einschließlich Datenbank. Die Inbetriebnahme folgt dem [Betriebsleitfaden](../project-knowledge/05-anlage-und-betrieb-runbook.md#inbetriebnahme-von-0800). |

Die Vor-Ort-Nachweise und D1 bis D3 bleiben eigenständig. Am laufenden System werden keine Stromausfall-, Abschalt- oder Kalibrierungsexperimente durchgeführt. Die Beobachtung nach 24, 72 und 168 Stunden erfolgt lesend. [Spezifikation und Abnahmedesign](../F-080.md#d--spezifikation-für-die-abnahme-und-inbetriebnahme)

## Fassung 1.2 vom 26. Dezember 2026

Das [Prüfregister](pruefregister.md) ordnet 433 bisherigen sowie sieben neuen Regeln die Fachkapitel und Prüfsuiten zu. Die 90 zuvor offenen oder teilweise belegten Zeilen sind einzeln gekennzeichnet. Die [73 Befunde](befunde-079.md) haben einen eigenen Umsetzungs- und Prüfnachweis. Die Betreiberentscheidungen D1 bis D3 bleiben unverändert.

Der jeweilige CI-Lauf bindet die Ergebnisse an den geprüften Commit. Für die aktuelle Prüfung die [gemeinsamen Laufbelege](nachweise.md#gemeinsamer-laufbeleg) mit vollständigen Fallidentitäten verwenden. Die CSV enthält je ID den Teststatus, die Anzahl bestandener Fälle und die Fundstelle. Parametrisierte Fälle zählen einzeln. Fehlende, übersprungene und fehlgeschlagene Nachweise verhindern die Softwareabnahme. Die CSV enthält keine Haushaltsdaten.

| Offener Standortnachweis | Was automatisiert oder beobachtet wurde | Was fehlt |
|---|---|---|
| ANL-001 | Einrichtung mit leerem HA-Testeintrag | Erstinstallation über HACS auf einem frischen HA-System |
| ENER-038 | Die Überwachung erfasste am 26. Dezember über mehr als drei Minuten neun reguläre Rückmeldungen ohne positiven Zusatzbetrag. Die Grenzwerte sind simuliert. | Positiver Zusatzbetrag aus realer Leistungsreserve |
| Versorgungswechsel | KNX-Herkunft nachgewiesen, Freigaben und Ausfallpfade simuliert | Physisch gemessene vollständige Lastübernahme |
| PLAN-074 | Zeitgenaue Referenzrechnung | Vergleich mit einer realen Gerätekurve am Standort |

Für das Update gelten getrennt die [Freigabeschritte](../../CONTRIBUTING.md). Es werden keine Stromausfälle, Schutzabschaltungen oder Kalibrierungen an der laufenden Anlage ausgelöst.

## Historische Abnahme

[Zur Gesamtspezifikation](README.md) · [Zum Quellenregister](quellen.md)

**Freigabestand der Fassung 1.1 am 28. November 2026.** Der Betreiber hat D1 bis D3 ausdrücklich angenommen. Diese Entscheidungen gelten ab dieser Fassung. Für die übrige Gesamtausgabe steht die Betreiberfreigabe weiterhin aus. Die Statusfelder in den Fachkapiteln weisen die Umsetzung und die vorhandenen Tests separat aus.

<a id="entscheidungen-für-den-betreiber"></a>

## Verbindliche Betreiberentscheidungen

| Entscheidung | Verbindliche Regel | Beobachtbare Folge |
|---|---|---|
| D1 · Geltungsbereich des 24-V-Quellenwechsels | Für automatische Wechsel zwischen zwei schaltbaren 24-V-Quellen gelten in beiden Richtungen dieselben Bestätigungs- und Überlappungsregeln. Dies schließt den Betrieb ohne koordinierten Inverteraktor ein. | Die bisherige Quelle bleibt bei nur angenommenem Ziel-EIN eingeschaltet. Die volle konfigurierte Überlappung beginnt mit belastbarem Ziel-EIN und nach einer Unterbrechung von vorn. Bestätigte manuelle Übernahme und bestehender Netzausfallschutz behalten Vorrang. [Zielbestätigung](04-energie.md#bm-ener-001) · [Überlappung](04-energie.md#bm-ener-302) |
| D2 · Herkunft der Schaltbestätigung | Die aktuelle, zur Umschaltung gehörende Meldung des tatsächlichen Aktorkanals gilt als Bestätigung. Liefert der Aktor lediglich ein Befehlsecho oder einen geschätzten Wert, ist für den Nachweis eine unabhängige Zustandsrückmeldung erforderlich. | Beim Ziel-EIN wartet die Abschaltung der alten Quelle auf den belegten Zustand und die volle Überlappung. Beim AUS der alten Quelle bleiben der Abschluss und davon abhängige Schritte bis zum Nachweis offen. Eine zwischendurch angezeigte Übereinstimmung mit dem Befehl und gemessene 0 W reichen jeweils für sich allein nicht aus. [Abschluss](04-energie.md#bm-ener-004) |
| D3 · Erneuter automatischer Export nach einem Schutzimpuls | Ein neuer Export erfordert bestätigte Null am betroffenen, weiterhin automatisch geführten Sollwert, geklärte Reihenfolge der alten Aufträge und eine neue gültige Freigabe nach Wegfall aller Schutzgründe. | Kann ein altes −500 W noch eintreffen, steht der Stopp weiter aus. Wird ein alter Export später erneut wirksam oder wird seine Reihenfolge wieder unklar, ist die geordnete Null neu nachzuweisen. Eine nachweislich historische Meldung lässt einen weiterhin gültigen aktuellen Sollwert unberührt. Eine bereits belastbare Null ohne offenen Export erfordert kein erneutes Schreiben. Nach erfüllten Bedingungen darf ein neuer Auftrag ohne zusätzliche Wartefrist erfolgen. Bei bestätigter manueller Übernahme gilt die Bedienerhoheit. [Neufreigabe](04-energie.md#bm-ener-309) · [Nullnachweis](04-energie.md#bm-ener-008) |

## KNX-Rückmeldung am Standort

**Für beide 24-V-Schaltkanäle ist die Herkunft der Rückmeldung belegt.** Die HA-Konfiguration ordnet jedem Kanal eine eigene Schalt- und eine eigene Statusadresse zu. Das in HA geladene ETS-Projekt weist die Rückmeldung jeweils als Statusobjekt desselben Aktorkanals aus. Im Zehntagesfenster vom 18. bis 28. November 2026 stammten alle 194 eingegangenen Wertmeldungen der Netzteil-Statusgruppe und alle 1.467 der Wandler-Statusgruppe von diesem Aktor. Für beide Kanäle waren EIN und AUS belegt.

Im Abgleich mit dem HA-Verlauf lagen die Schalteranzeigen in vier beobachteten Schaltvorgängen 99 bis 142 Millisekunden vor dem Eingang des passenden Statustelegramms. Die frühere Anzeige kann daher keinen dieser vier Nachweise liefern. Abnahmekriterium für die Ausführung ist die passend zugeordnete Rückmeldung. Die beobachtete Verzögerung ist keine Wartezeitvorgabe. Ein Gerätestatus belegt den gemeldeten Ausgangszustand. Die tatsächliche Lastübernahme erfordert einen gesonderten elektrischen Nachweis.

Die privaten Einzelbelege, Zeitstempel, Prüfsummen und das Auswerteskript sind lokal unter `.codex-artifacts/knx-freigabe/` gesichert. Die Prüfung nutzte vorhandene Telegramme und Recorder-Einträge.

**Separat offen ist ein Messnachweis.** Für die Standortabnahme einer zusätzlichen Inverterfreigabe fehlt ein aufgezeichnetes, gültiges positives Energiebudget über das gesamte Schutzfenster mit vollständigen Quellen- und Aktorrückmeldungen. Die vorliegenden Standortpläne hatten durchgehend 0 Wh zusätzliches Budget. Der synthetische Mehrtagestest prüft die Logik unter kontrollierten Bedingungen. Er ersetzt den noch ausstehenden Standortfall nicht. [Budgetprüfung](04-energie.md#bm-ener-038) · [Mehrtagestest](../../tests/ha/test_reserve_closed_loop.py)

## Abnahmeszenarien für die drei Pilotfälle

| Fall | Gegenprobe | Erfolg bzw. erwartete Sperre |
|---|---|---|
| Sensorversorgung | Der direkt am Netz erwartete Kellerfühler ist als bindend konfiguriert und meldet `unavailable`. Danach meldet er bestätigte 0 W. | Der Ausfall entzieht die Planbarkeit des Entfeuchters. 0 W erfüllt die Messpflicht. Für die Planung gelten weiterhin die übrigen Freigaben. [Messpflicht](05-verbraucher.md#bm-last-001) · [Nullmessung](05-verbraucher.md#bm-last-014) |
| Geschaltete Messstelle | Die Waschmaschinensteckdose ist bestätigt AUS. Nach dem Einschalten meldet der Matter-Sensor zunächst den alten Zustand. Ein Fossibot liefert während des Schlafs keinen SOC. | Der ausbleibende Waschmaschinensensor wird der bekannten Versorgung zugeordnet. Der alte Zustand belegt keinen neuen Lauf. Ein gültiger letzter Fossibot-SOC derselben Bindung kann befristet in die Planung eingehen. Für Aufwecken und Laden gelten eigene Nachweise. [Haushaltsgerät](05-verbraucher.md#bm-last-062) · [Speicher](05-verbraucher.md#bm-last-032) |
| 24-V-Quellenwechsel | Die Gegenquelle zeigt zuerst angenommenes EIN, meldet dann echtes EIN und verliert ihre Bestätigung während der Überlappung. | Das erste EIN erteilt keine Abschaltfreigabe für die bisherige Quelle. Nach Unterbrechung beginnt die vollständige Überlappung mit der erneuten gültigen Bestätigung. Die Diagnose bleibt bis zum Abschluss offen. [Zielbestätigung](04-energie.md#bm-ener-001) · [Überlappung](04-energie.md#bm-ener-302) |
| Einspeise-Nullbefehl | Der alte eigene Exportauftrag erreicht den Helfer erst nach Eintritt des Schutzes. Zwischenzeitlich zeigt der Helfer den vorherigen Wert 0 W. | Der alte Anzeigewert erledigt die offene Schutzpflicht nicht. Die Rückmeldung zum überholten Export wird dem alten Auftrag zugeordnet. Bei weiterhin automatisch geführtem Helfer und fehlender neuer Freigabe folgt eine Nullkorrektur. [Bestätigung](04-energie.md#bm-ener-008) · [Verspätete Meldung](04-energie.md#bm-ener-310) |

Die konkreten Testverweise an den BM-IDs unterscheiden vorhandene Regressionen, Teilnachweise und noch auszuführende Gegenproben. Für die gemeldeten Übergangsfehler ist ein offener Prüffall eine Arbeitsgrundlage für das spätere Design und die Implementierung.

## Aufgezeichnete Daten

Für den historischen Fehlervergleich wurde je Stunde der erste vollständig auswertbare Originalplan mit 55 bis 60,1 Minuten bis zum Ende des ersten Slots gewählt. Der BMS-Vergleichswert ist der Mittelwert der letzten fünf Minuten dieses Slots. Die tatsächliche Anzeige wurde an drei Zeitpunkten nach Publikation verglichen. Für die Altcode-Gegenrechnung wurden die übrigen Planeingaben festgehalten. Der separate lokale HA-Ereignistest änderte bei gleichem Ablauf ausschließlich die AC-Portzuordnungen. Die zusätzliche Tages-Gegenprobe verwendete den wirksamen Standort-Sollwert.

Das Verzeichnis `.codex-artifacts/entkopplung-2026-11-27/replay/` enthält die Skripte und gespeicherten Resultate. In einer lokalen Kopie mit den gesicherten Messreihen lassen sich die drei Verfahren vom Projektstamm aus wiederholen. Die Skripte für die historische Gegenrechnung und Aufbereitung schreiben ihre Ergebnisdateien erneut. Für den Vergleich mit den Originalprüfsummen eine Arbeitskopie verwenden.

```bash
.venv/bin/python .codex-artifacts/entkopplung-2026-11-27/replay/historical.py
.venv/bin/python .codex-artifacts/entkopplung-2026-11-27/replay/restlast.py
.venv/bin/pytest -q .codex-artifacts/entkopplung-2026-11-27/replay/test_replay.py
```

Die ursprünglichen Messdateipfade und Eingangshashes stehen in den lokalen Ergebnisdateien. `historical.json` trägt SHA-256 `41c59dcd0b349331505b5ec5b79ef102e470d14c19ff58c0833c253fc746b538`, das Abnahmeprotokoll `acceptance.json` trägt `837a12543c325ae45beaad0e665bb9131adb2e976d572a1562dd61353acecdec`. Der nachgerechnete Altcode stammt aus dem Bezugsrelease, Git-Blob `d558270fd39924240ec697991ac5136b71c368bf`. Öffentliche Testfälle benutzen synthetische Daten. [Fachliche Auswertung der aufgezeichneten Fälle](04-energie.md#aufgezeichnete-multiplus-gegenprobe) · [Öffentliche SOC-Gegenproben](../../tests/ha/test_psu_net_discharge.py)

## Verifikation der Fassung

Die redaktionelle Prüfung erfasst eindeutige IDs, Tabellenfelder, Statusangaben, interne Links, Anker, benannte Testfunktionen und die Vorwärts- und Rückwärtszuordnung im Quellenregister. Die fachliche Prüfung verwendet konkrete Gegenbeispiele. Ein Link auf eine teilweise passende Assertion wird als Teilnachweis ausgewiesen. Die Produktivschwelle eines Ressourcenlimits ist zusätzlich per Inspektion nachzuvollziehen, wenn der Test mit einem künstlich verkleinerten Budget arbeitet.

Die lokale Belegablage dieser Fassung ist `.codex-artifacts/srs/`. Sie enthält das Eingangsmanifest, die Prüfauswahl und die vollständigen Prüfprotokolle. Änderungen am Produkt oder an der Anlage sind ein eigener Auftrag.

### Ergebnisse am 28. November 2026

Die folgende Tabelle dokumentiert die Prüfung der Vorfassung 1.0.

| Prüfung | Beobachtetes Ergebnis |
|---|---|
| Struktur und Herkunft | 427 eindeutige Anforderungen in sechs Fachkapiteln. Alle 427 sind im Quellenregister auffindbar. 806 Zuordnungszeilen erschließen 96 Quellen. Die Prüfung der lokalen Dateiziele, der Anker und der benannten Testfunktionen ergab keine Fehler. |
| Drei Pilotfälle | 197 ausgewählte HA-Testfälle bestanden. Die offen ausgewiesenen Schutzgegenproben in Kapitel 04 erfordern eigene künftige Nachweise. |
| Benannte Python-Regressionen der Fachkapitel | 454 direkt referenzierte Testfunktionen ergaben mit ihren Parametrisierungen 742 bestandene Testfälle. Die Pilotauswahl überschneidet sich mit diesem Lauf. |
| Benannte Dashboard-Testdateien | 101 einzelne JavaScript-Testfälle bestanden. |
| Statische Projektprüfung | Das Projektprofil `static` bestand mit Ruff, Formatprüfung und mypy. |
| Unabhängiges fachliches Review | Sol / Medium prüfte Verständlichkeit, Altzuordnung und Prüfnachweise. Astra / High prüfte Versorgung, Schalthoheit, Einspeisung, Reserve, Nebenläufigkeit und Datenschutz anhand von Gegenbeispielen. Sol präzisierte unter anderem die Zuständigkeit für den alten Einspeisehelfer und den Neustart während eines Zählerausfalls. Astra bestätigte den korrigierten Stand ohne verbleibenden kritischen Redaktionsbefund. |

### Prüfung der Fassung 1.1

Die damalige Strukturprüfung der 430 Anforderungen bestätigte eindeutige IDs, gültige Verweise und Rückverfolgbarkeit im Quellenregister. Die tatsächlichen Quellen der beiden KNX-Rückmeldungen und die Reihenfolge gegenüber der HA-Schalteranzeige wurden anhand der oben beschriebenen Aufzeichnungen geprüft. Die bestehenden Regressionen zu ausbleibender Zielbestätigung in beiden Betriebsarten, gesperrter Inverterfreigabe, verspätetem eigenem Export und dessen Abgrenzung von einer manuellen Übernahme ergaben 13 bestandene Testfälle. Vier weitere bestandene Fälle prüfen ein bereits gesendetes DC/DC-AUS mit ungewissem Ergebnis bei erneuter Ausführungsprüfung. Die neu verlangten Gegenproben zur Herkunft und zur erneuten Freigabe nach einem Schutzimpuls bleiben bis zu ihrem eigenen Ausführungsnachweis offen.

## Redaktionelle Abnahme und prüfbare Pilotabläufe

Die Redaktion erschließt bestehende Verträge fachlich. Sie ordnet die Regeln ihren Anwendungsfällen, Quellen und Architekturentscheidungen zu. Fachursprung B/I/E, Umsetzungsstand, beobachtete Testassertion und tatsächlicher Lauf bleiben getrennte Aussagen. Änderungen der Regelgeltung brauchen eine dokumentierte Quellenentscheidung. [Quellen nach Fachkapitel](quellen.md#quellen-nach-fachkapitel) · [Offene Punkte](offene-punkte.md)

| Ablauf | Aussage der Softwareprüfung | Ergänzender Beleg |
|---|---|---|
| [Installation und Identität](anwendungsfaelle/01-anlage.md#uc-0001) | HA-Einrichtung legt einen gültigen Haupteintrag an. Weitere Haupteinträge und widersprüchliche Bindungen werden im jeweils zugehörigen Ablauf zurückgewiesen. | [HACS-Erstinstallation](offene-punkte.md#gap-0001) auf frischer kompatibler HA-Testinstanz und [externe Freigabe](offene-punkte.md#gap-0011) des veröffentlichten Stands getrennt protokollieren. |
| [24-V-Quellenwechsel](anwendungsfaelle/04-energie.md#uc-0023) | Je Richtung und Automatikpfad zeigt die Gegenprobe angenommene und echte Rückmeldung, Unterbrechung der Überlappung sowie eine entwertete Freigabe vor AUS. | [Kanalbestätigung](abnahme.md#knx-rückmeldung-am-standort) und [physische Lastübernahme](offene-punkte.md#gap-0002) sind eigenständige Beobachtungen. |
| [Geschützter Download](anwendungsfaelle/06-betrieb.md#uc-0051) | Die verknüpften Prüffälle betreffen eigenes und fremdes Konto, fehlenden Benutzerkontext, deaktiviertes Eigentümerkonto, Abmelden im Browser, Wiederherstellung des Registers und Ablauf der Downloadfrist. Ablauf und Aufräumen betreffen den registrierten Download und seinen Inhalt. | Die [Neuanmeldung mit abgelaufenem Zugriffstoken](offene-punkte.md#gap-0017) scheitert. Bereits offene Verbindungen und automatische Erneuerung im Browser bleiben ungeprüft. Öffentliche Nachweise verwenden fachliche Identitäten ohne private Pfade oder Kontodaten. |
| [Bedingte SOC-Anzeige](anwendungsfaelle/06-betrieb.md#uc-0065) | Eine gültige Schätzung zeigt genau eine Kurve mit richtigem Endpunkt. Quellenwechsel oder unbrauchbare Evidenz veranlassen den Rückfall. Die Energieentscheidung wird anhand ihrer eigenen Regeln geprüft. | [Gemeinsame Anzeigenkonsistenz](offene-punkte.md#gap-0009) und [saisonale Prognosegüte](offene-punkte.md#gap-0008) haben getrennte Prüfaussagen. |
| [Eintragsentfernung](anwendungsfaelle/01-anlage.md#uc-0006) | Zwei befüllte Speicher bleiben beim Reload erhalten und werden beim dauerhaften Entfernen des Eintrags gelöscht. Fremde Eintragsdaten bilden die Gegenprobe. | [Separater Löschvertrag](01-anlage.md#bm-anl-029) für die beiden historischen Speicher mit [eigener Abgrenzung](offene-punkte.md#gap-0007) der übrigen Datenbereiche. |

Die öffentliche Dokumentation verweist ausschließlich anhand fachlicher Kennungen auf private Anlagenbeobachtungen. Die Rohbelege verbleiben lokal. Eine Softwareprüfung mit synthetischen Messungen und virtueller Uhr ersetzt keinen Standortnachweis für physische Lastübernahme oder reales Energiebudget. Die Standortabnahme protokolliert reguläre, lesend beobachtete Vorgänge.
