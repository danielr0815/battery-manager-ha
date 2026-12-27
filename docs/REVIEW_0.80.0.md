# Gesamtprüfung des Battery Managers 0.80.0

**Ausgangsstand** `0a540c3a`, geprüft am 27. Dezember 2026. Von 33 Befunden haben 12 Priorität P1, 16 Priorität P2 und fünf Priorität P3. Die dringendsten Abweichungen betreffen die Zuordnung von Schalthoheit, die Leistungsgrenze gemeinsamer Leitungen und die Trennung von gültigem Plan und letzter Anzeige. Die Angaben zu Zeilen und fehlenden Nachweisen gelten für den Ausgangsstand. Die Kennungen K, H, U, L, T und M dienen der Bearbeitung in diesem Review. Dauerhafte Fachverträge tragen weiterhin eine BM-ID.

## Umfang und Aussagekraft

Insgesamt wurden **493 eindeutige fachliche Kennungen** ermittelt. Die sechs [Fachkapitel](anforderungen/README.md) enthielten im Ausgangsstand 475 Anforderungen. Weitere 18 stehen in der freigegebenen [Stabilisierung der 24-V-Quellenwahl](F-DC24-LIVE-STABILITY.md). Erst die Gegenprüfung aller in Dokumentation, Tests und Produktivcode vorkommenden Kennungen gegen das Register deckte diese Lücke auf. Der Abgleich erfasste Quellen, Prüfregister und benannte Tests. Hinzu kamen die 73 historischen [Befunde von 0.79.0](anforderungen/befunde-079.md). Zur Prüfung gehörten der Python-Kern, die HA-Schicht, der lokale Replay- und Auswertungsweg, die fünf Karten, der Download, die Test- und Freigabeinfrastruktur und die Dokumentation. Bei den ausführbaren Gegenproben lag der Schwerpunkt auf physikalischen Grenzen, widersprüchlichen Zuständen und Übergängen zwischen zwei Verantwortlichen.

Ein Verweis zeigt, wo man eine Entscheidung prüft. Eine bestandene Prüfung belegt die ausgeführten Eingaben und beobachteten Resultate. Das Review enthält keine Behauptung über jede mögliche Hardwarekombination oder jede Verzweigung. Es gab keine Schalt-, Ausfall- oder Kalibrierungsexperimente an der Anlage. Die [Standortnachweise und Betriebsbeobachtungen](anforderungen/abnahme.md) bleiben separat.

### Anwendungsfälle

| Bereich | Gegenstand und Grenze | Befunde |
|---|---|---|
| [Einrichten und ändern](anforderungen/01-anlage.md) · 28 | Erstkonfiguration, Geräte und Subentries, konkurrierende Aktoren, Sensorwechsel, Altstände und Migration. HACS-Erstinstallation bleibt ein Standorttest. | H4, H5 |
| [Signale](anforderungen/02-signale.md) · 28 | PV-Tage und Zeitreihen, direkte und abgeleitete AC-Bilanz, Netzstatus, eingefrorener SOC, Frische und Nachweis der 48-V-Lieferung. Eine positive reale Zusatzreserve erfordert eine geeignete Aufzeichnung. | H2, H3 |
| [Planung](anforderungen/03-planung.md) · 95 | Verbrauchslernen, Kalender, Quantile, Puffer, Reserve aus/Shadow/aktiv, AC/DC-Aufteilung, Preise, Rückladung, Vorentnahme, frühe Einspeisung, Planung unter Last und Wiederverwendung. | K1–K6, L1, L2, L5 |
| [Energie](anforderungen/04-energie.md) · 95 plus 18 zusätzliche 24-V-Regeln | Netzwechsel, Freigaben, Rückmeldung und Überlappung, manueller Betrieb, Schutzausgänge, Sollwertbesitz, Entzug und Diagnose. Die Betreiberentscheidungen D1–D3 bleiben bindend. | H1–H4 |
| [Verbraucher](anforderungen/05-verbraucher.md) · 87 | Dauerlasten, schlafende Speicher, Gate und Eingang, Mindestlauf, Endlast, Aux, Kalibrierung, Programme, Messung und Lerndaten. | K1–K5, H1–H4, U1, U5, U7 |
| [Betrieb](anforderungen/06-betrieb.md) · 132 plus 10 Präsenzregeln | Anwesenheit, Besuch, Urlaub und Korrektur, Entitäten, Diagnose, Exporte, Wiederanlauf, Recorder, Replay, Tagesvergleich, Karten bei Ausfällen und Bedienung über Tastatur und Touch. | K6, K7, H5, U1–U10, L2–L4, L6, T1–T3 |

### Welche Designentscheidungen gelten?

Es gibt zahlreiche Entwurfsentscheidungen. Die [Codeübersicht](ARCHITECTURE.md), die F-Dokumente, [Quellenzuordnung](anforderungen/zuordnung.md) und [D1–D3](anforderungen/abnahme.md#verbindliche-betreiberentscheidungen) erklären verschiedene Ebenen. Ein einheitliches ADR-Register mit Codezielen fehlte. Das neue [Entscheidungsregister](anforderungen/entscheidungen.md) bündelt die rekonstruierten Entscheidungen. Die [Anleitung zur Rückwärtssuche](anforderungen/nachweise.md) führt von einem Test oder Symbol zurück zum fachlichen Kontext. Ein Datum allein ist kein Beleg dafür, dass ein späteres Dokument einen Vertrag für alle Betriebsarten ersetzt.

- Die ursprüngliche Gewichtung von Bezug und Einspeisung in [REQUIREMENTS](REQUIREMENTS.md) ist durch [die Vorrangfolge für Überschuss](F-STRICT-SURPLUS.md) abgelöst. Die Pflicht zur zeitgleichen Deckung bleibt auch im wirtschaftlichen Vergleich bestehen.
- Die Trennung von reinem Kern, HA-Ausführung und Beobachtung ist sinnvoll. Sie ermöglicht isolierte Gegenproben, ohne Aktoren zu bewegen. Schwachstellen liegen in der mehrfachen Umrechnung von Zeit und Leistung auf beiden Seiten dieser Grenze.
- D1 lässt keine Lücke zwischen koordinierter und älterer 24-V-Umschaltung. D2 fordert echte Rückmeldung. Für D3 und den Herkunftsnachweis gilt der genaue, begrenzte [Betreiberbeschluss](anforderungen/abnahme.md#verbindliche-betreiberentscheidungen). Ein Eintrag im Store, die Antwort eines Dienstes und eine Messung haben verschiedene Aussagekraft.
- Die Einleitungen von Architektur und CURRENT_CONTRACTS verwiesen noch auf 0.79.0. Das neuere [F-080](F-080.md) ergänzte bereits Planung, Archiv, Urlaub und Betriebsqualität. Die historischen F/U-Werte der Matrix sind keine laufende Ampel. Für freigegebene Regeln, rekonstruierte Regeln und Vorschläge bleibt die [Legende](anforderungen/README.md) maßgeblich.

## Priorisierte Befunde und Abnahmekriterien

**P1** bedeutet potenziell falsche Betriebsentscheidung oder unzutreffende Startberatung. **P2** kennzeichnet eingeschränkte Funktion, Diagnose oder Nachweisbarkeit. **P3** betrifft Bedienkomfort oder Wartung. Pfade für Python beginnen unter `custom_components/battery_manager/`. Anforderungsnummern in den Tabellen erhalten das Präfix `BM-`.

### Planer und Auswertung

| ID | Rang | Beleg und Auswirkung | Abnahme |
|---|---|---|---|
| K1 | P1 | PLAN-035/074. `core/planning_rules.py:169`, `simulation_steps.py:207`. 540 W PV und 30 W Inverter liefern zu wenig für 600 W Zusatzlast. Der einstündige Plan kauft 30 Wh zu. Zwei gleichwertige Halbintervalle verhindern die Buchung. | Gleiches Ergebnis für beide Darstellungen und Betriebsarten, PV-gedeckte Last ohne Inverter bleibt möglich. |
| K2 | P1 | LAST-037/038/072. `core/allocation.py:1818`. Bei 300 W und danach 1.300 W PV, 300 W Endlast und 300 W Speicherladung entstehen rund 171 Wh Entladung der Hausbatterie trotz ausgewiesener direkter PV. | Direkte Wiederaufladung und Zusatzladung für jedes aktive Teilintervall mit Pfadverlusten belegen. |
| K3 | P1 | PLAN-052. `core/optimize.py:1610`, `planning_rules.py:404`. Hinter einem 310-W-Pfad waren 300 W Endlast und 20 W nachgelagerter Ausgangsverbrauch aktiv. | 320 W zurückweisen, die exakte Grenze zulassen, jeden aktiven Ausgang einmal zählen. |
| K4 | P2 | PLAN-001/056/059/072, LAST-039. `core/cascade.py:189`. Zwei 20-Minuten-Fenster mit einer Stunde Lücke ergeben eine angeblich zulässige 40-minütige Aux-Laufzeit. | 30 Minuten Mindestzeit nur mit tatsächlich zusammenhängenden Intervallen erfüllen. |
| K5 | P2 | PLAN-033/043, LAST-032/072. `core/storage.py:131`, `cascade.py:545`. 0 und 20 Prozent als verschiedene Startannahmen ergeben 2.200 Wh in einem 2-kWh-Gerät. | Einheitlicher vorläufiger Ansatz ohne erfundene Entladefreigabe. Keine 110 Prozent. |
| K6 | P2 | BET-035/038/039, Berechnung der Vergleichsintervalle. `core/accounting.py:31` verteilt bekannte Teilprofile linear. Eine halbe Stunde wird anteilig mit dem Verbrauch und der PV der jeweils anderen Hälfte verglichen. | Zeitlich passende Erwartungswerte, erhaltener Gesamtbetrag und kompatible ältere Aufnahmen. |
| K7 | P2 | BET-055/058/087. `core/replay.py:107` macht ein Datum im Zeitstempelfeld zu Mitternacht. `scripts/evaluate_plan.py` und `compare_plan_grids.py` akzeptieren true als Version 1. | Datumswerte und Zeitpunkte trennen. Nur die vorgesehene ganzzahlige Version zulassen. |

### HA und Schalthoheit

| ID | Rang | Beleg und Auswirkung | Abnahme |
|---|---|---|---|
| H1 | P1 | LAST-024/034/044. `switch.py:216`, `coordinator.py:952,2631`. OFF wird vor dem verzögerten Speichern quittiert. Der bisherige Neustarttest kopiert den RAM-Zustand. Ein abrupter Neustart kann den alten Automatikzustand laden. | Sofort im RAM widerrufen, Erfolg nach nachgewiesenem Schreiben. Zweite Store-Instanz, Schreibfehler und konkurrierende Bedienung prüfen. |
| H2 | P1 | SIG-029, LAST-022/027/028/080. `load_actuation.py:1691`, `load_decision.py:318`, `coordinator.py:4366`. Im Herbst werden aus 30 Minuten 90 oder −30. Die Zweistundenschwelle löst im Frühjahr schon nach einer Stunde aus. | Verstrichene Zeit in UTC, Kalender in HA-Ortszeit. Beide Umstellungen samt Wiederaufnahme prüfen. |
| H3 | P1 | LAST-023/043, SIG-029. `coordinator.py:7437`. Bei einer angehaltenen Kaskade erfolgen null unabhängige Laststopps bis zu ihrer Freigabe. | Auch bei Blockade oder Fehler abschalten. Sperren und elektrische Reihenfolge innerhalb jedes Pfades erhalten. |
| H4 | P1 | ENER-005, Abgrenzung zum koordinierten Betrieb nach ENER-025. `runtime_restore.py:239`, `coordinator.py:5063`. Ein vom Betreiber eingeschaltetes Ersatznetzteil erbt alten Automatikbesitz. Die Gegenprobe belegt die Fehlzuordnung, keine physische Abschaltung. | Besitz an den konkreten Aktor binden. Gleichen Aktor, Wechsel, fehlende Bindung und die gesonderte Altmigration prüfen. |
| H5 | P2 | BET-025/026/090. `downloads.py:47`. Ein unlesbarer Ablaufwert kann die Wiederherstellung der übrigen privaten Exporte verhindern. | Fehlerhaften Eintrag isolieren, nur gültige, angemeldete Konten mit passender Zuordnung und Frist bedienen. |

### Dashboard und Bedienung

Die Grundstruktur nutzt vertraute HA-Farben, echte Bedienelemente und aufklappbare Details. 60 lokale Ansichten mit geöffneten Qualitätsdetails, fünf Karten, zwei Sprachen und sechs Kombinationen aus Breite und CSS-Zoom zeigten mit kurzen Namen keinen Überlauf. Bei der aktiven Auswahl und langen Namen änderte sich das Ergebnis. Die lokale Prüfung in Chromium mit synthetischen Zuständen umfasst weder einen echten Screenreader noch eine vollständige HA-Installation.

| ID | Rang | Beleg und Auswirkung | Abnahme |
|---|---|---|---|
| U1 | P1 | LAST-065/090. `frontend/appliances-card.js:167`. Wechsel von bereit zu laufend. Während der offenen und nach der fehlgeschlagenen Abfrage bleibt „Ein Start wird aktuell empfohlen“ stehen. | Veralteten Rat sofort entziehen, verfügbare Profile behalten. Erst passende frische Antwort darf wieder empfehlen. |
| U5 | P1 | BET-131. `frontend/quality.js:80`. Widerspruch zwischen Eintrag der Planquelle und Gerät öffnet beim Erstladen den Altmodus. | Widerspruch sperrt die Empfehlung. Echte Altinstallation und fremde Anlage getrennt prüfen. |
| U2 | P2 | BET-003/004/131. `frontend/quality.js:106`. Bei vollständigem Attributverlust verschwinden 155 W, Fehlerstatus und vorgemerkte Übergabe auf allen Karten. | Nur weiterhin zugehörige unabhängige Diagnosen behalten. Planentzug bleibt wirksam. |
| U3 | P2 | BET-012/013/014. `frontend/cascade-card.js:222,705`, `presentation.js:19`. Herbstlauf von 02:00 bis 02:00, identischer vorgelesener Wert, Escape wirkungslos. | Wiederholte Stunden durch Offset unterscheiden, Auswahl zuverlässig schließen. |
| U4 | P2 | BET-090/091. `frontend/download-panel.js:47`. Verbindungsfehler erscheinen als abgelaufener Link oder falsches Konto. | Neutrale Meldung mit Wiederholung bei Verbindungsausfall. Keine Auskunft über andere Konten. |
| U6 | P2 | BET-132. `frontend/styles/chart.css:66`. Ein langer ausgewählter Name erzeugt 539 px Inhalt für 318 px Breite. | Namen umbrechen, Zahl und Einheit zusammenhalten. Auch Wörter ohne Leerzeichen prüfen. |
| U7 | P2 | BET-014, Zeitwahl der Prognosekarte. `frontend/forecast-card.js:743`. Um 03:45 ist bei unverändertem Inverter die um 03:30 beendete Pumpe noch in der Auswahl. | Mit Maus und Tastatur auch Teilgrenzen erreichen, keinen SOC-Punkt erfinden. |
| U8 | P2 | BET-132. `frontend/cascade-card.js:1157`. „Prognose öffnen“ verliert bei einer inhaltsgleichen Publikation den Fokus. | Stabile, unterscheidbare Ziele je Kaskade, Zeitraum und Messgröße. |
| U9 | P3 | Vergleichstabelle. Bei 320 px und doppeltem CSS-Zoom verbleiben 134 px für vier Spalten. Wörter und Prozentangaben zerfallen. | Schmale Darstellung mit eindeutiger Zugehörigkeit von Fenstern, Zahlen und Einheiten. |
| U10 | P3 | `frontend/forecast-card.js:888`. Bei abgelaufenem Plan steht „aktiv“ in der Legende. | Den historischen Zustand auch bei isoliert vorgelesenem Eintrag erkennen lassen. |

### Lernen, Anwesenheit und Archiv

| ID | Rang | Beleg und Auswirkung | Abnahme |
|---|---|---|---|
| L1 | P1 | PLAN-075/083. `history_profile.py:916,2230` vergleicht verkettete Quellenlisten. Bei 500 und 200 W wird aus A+B beim Wechsel auf A−B weiterhin ein 700-W-Profil statt einer Bilanz von 300 W. | Direktmessung, Zufluss und Abfluss unterscheiden. Nach fehlgeschlagenem Neulernen kein unpassendes Profil freigeben. |
| L2 | P1 | PRESENCE-05/08, PLAN-080. `history_profile.py:679`. Schon ein Profil mit 23 statt 24 Werten löscht beim Reload die gültige manuelle Urlaubswahl. | Bedienentscheidung unabhängig vom berechneten Profil erhalten. Keine ungültige Wahl als EIN interpretieren. |
| L3 | P1 | PRESENCE-07. `presence_model.py:320`. Ein ungültiger Zeitstempel im Besuchszustand wird akzeptiert und kann beim ersten Diagnoseabruf die Einrichtung unterbrechen. | Optionale Angaben vor Verarbeitung prüfen. Einrichtung bleibt nutzbar und die gültige manuelle Wahl erhalten. |
| L4 | P2 | BET-134/137/140. `operation_history.py:160`. Eine zweite Archivgeneration ohne Messfelder oder mit ungültigem SOC lässt sich laden. Erst die nächste Messung scheitert. | Vor Auswahl der Generation die fortzuschreibenden Felder prüfen. Folgemessung und erneuten Start nachweisen. |
| L5 | P2 | PLAN-092. `history_profile.py:2173`. Der letzte Tag bestimmt die Schwelle für alle 14 Tage. Nach 13 Tagen zu 1.000 W und einem zu 100 W warnt das System bei 30 W statt erst über 140,36 W. | Die tatsächlich verglichene Energie und Dauer über den Zeitraum verwenden. Beide Fehlerrichtungen und unvollständige Fälle prüfen. |
| L6 | P3 | BET-126. `quality_window.py:137`. Eine ungültige Minute mit 65 Sekunden Beobachtung nach einem Sprung um acht Tage entfernt bereits die Historie. An der Fenster-API nachweisbar, im Livebetrieb unbestätigt. | Vor Kürzung und Verschieben der Zeitgrenze validieren. Nach Uhrkorrektur weiterzählen. |

### Architektur, Testqualität und Pflege

| ID | Rang | Ausgangsbefund | Anforderung an die Lösung |
|---|---|---|---|
| T1 | P2 | 924 benannte Verweise führen zu 772 verschiedenen Tests. 2.368 Definitionen haben keinen direkten BM-Bezug, davon 112 nur einen Verweis aus der historischen Befundliste. BET-087 führt zwei Tests, das Register zählt einen. Der Abschnitt „Nachtrag A“ wird falsch angesprungen. | Jede Definition mit einer Anforderung oder begründeten Entscheidung verknüpfen, das Register korrigieren. |
| T2 | P2 | Nur zwei verschiedene BM-Kennungen in den untersuchten Produktivquellen. Viele technische Entscheidungen stehen in Einzeltexten. Symbolwechsel können die Verbindung zum Vertrag unbemerkt lösen. | Bidirektionale Auflösung von Fachregel, Entscheidung und benannten Funktionen, Klassen oder Methoden. Aussagekräftige Grenzen für verschiedene Fachpfade statt einer Sammelentscheidung. |
| T3 | P2 | `scripts/check_test_execution.py` beginnt beim Dokument. Ein vorhandener benannter Python-Test kann trotz fehlender Variante genügen. Für JS werden nur die zwei bekannten Vorlagen für Sprache und Breite erweitert. | Auch von der Testsuite aus prüfen. Fehlende Definitionen, uneindeutige Belege und Grenzen der Variantenprüfung erkennbar machen. |
| M1 | P3 | Von 1.983 Python-Funktionen und Methoden einschließlich lokaler Helfer sind 45 länger als 150 Zeilen, 14 länger als 300. Besonders auffällig sind die Initialisierung im Coordinator mit 520 und die Reservesimulation mit 500 Zeilen. | Gemeinsam verantwortete Entscheidungen herauslösen. Zeitrechnung, dauerhafte Übergabe und Teilintervalle zuerst. Weitere Extraktionen jeweils zusammen mit einem prüfbaren Verhaltensvertrag. |
| M2 | P3 | `tests/ha/test_cascade_manager.py` umfasst 8.477 Zeilen, `test_load_switching.py` 6.201. Ein Neustarttest setzt den Erfolg des Schreibens voraus. Die vorhandenen Laufzeit- und Leistungsfälle verwenden oft gleichförmige Eingaben. | Fälle nach Übergabe, Störung und Wiederanlauf gliedern. Reale Store-Grenzen, konkurrierende Ereignisse, ungleiche Teilprofile und Grenzpaare als Gegenprobe verwenden. |

Die 3.140 Definitionen teilen sich auf 959 im Kern, 1.972 in HA, 125 in Node, 79 im Browser und fünf übergreifende Nachweisprüfungen auf. Davon sind im Ausgangsstand 126, 598, 28, 20 und null direkt mit Anforderungen verknüpft. Eine parametrisierte Definition kann viele ausführbare Fälle erzeugen. Beide Register erfassten alle 475 Kapitelzeilen. BM-ENER-327 bis 344 fehlten in beiden Registern. Das betrifft die wirtschaftliche Mindestlaufzeit, den Nachweis der PV-Leistung, die Prüfung des ESS-Ladepfads und den Wiederanlauf mit zwei eingeschalteten Quellen. Die Präzisierung ab 0.77.9 und die Unterscheidung zwischen Replay-Parametern und freigegebenen Anlagenparametern bleiben maßgeblich. Insbesondere K1, H1 und U6 zeigen, wie trotz einer vorhandenen Zuordnung eine relevante Eingabe fehlen kann.

### Zusätzliche Gegenproben aus der unabhängigen Nachprüfung

Weitere Varianten blieben nach der ersten Korrektur offen. Sie ergänzen die Abnahmekriterien der betreffenden Befunde.

| ID | Ergänzender Fall |
|---|---|
| K1 | Bei 600 W Zusatzlast, 30 W Inverter und 15 W Standby reichen 570 W PV nicht aus. 585 W genügen bei den übrigen Werten der Gegenprobe. Beide Betriebsarten prüfen. |
| K4 | 02:45 Uhr MESZ liegt eine halbe Stunde vor der Freigabe um 02:15 Uhr MEZ. Zeitzonen und feste Offsets müssen denselben realen Zeitpunkt ergeben. |
| K6 | Bei älteren Teilintervallen muss die Dauer der geschätzten Netzanteile je beobachtetem Kanal auch nach der Tagesabrechnung erkennbar sein. |
| H1 | Erfolgt AUS während einer offenen Bestätigung am Endgerät, darf anschließend kein neuer Einschaltbefehl am Gate beginnen. Auch der Abbruch des wartenden Aufrufers darf die begonnene Abschaltung und die dauerhafte Übergabe nicht verlieren. |
| H3 | Bleibt ein Kaskadenstopp offen, muss ein erneut eingeschalteter unabhängiger Verbraucher bei anhaltender Störung wieder abgeschaltet werden können. Eine blockierte Bereinigung einer Endlastprüfung darf den Stopp einer anderen Kaskade nicht zurückhalten. |
| U2 | Auch die separate Anwesenheitsanzeige muss einen fremden Sensor ablehnen und auf geänderte Gerätezuordnung reagieren. |
| U3 | Bei einer einzelnen Teilgrenze um 02:30 Uhr muss der Offset auch dann erscheinen, wenn es in der anderen Herbststunde keinen Messpunkt zur selben Minute gibt. |
| U5 | Gerät, Entität und Planmeldung als eigenständige Zuordnungen prüfen. Widersprüche dürfen keine Empfehlung zulassen. Das gilt auch bei unveränderter Registry und geänderter Planmeldung auf einem geteilten Gerät. |
| U10 | Ein abgelaufenes Diagramm darf den letzten Wert auch in der Grafik nicht als „jetzt“ bezeichnen. |
| T1–T3 | Fachlich falsche Verweise trotz auflösbarer Pfade prüfen. Unter anderem gehören Qualitätsfenster und Lernfehler zu verschiedenen Entscheidungen. Auch auskommentierte Testnamen und widersprüchliche Laufberichte dürfen keinen Beleg liefern. |
| K6 | Ältere vollständige Tagesberichte kennen die neue Schätzdauer noch nicht. Replay muss die ursprünglich veröffentlichten Werte vergleichen und dabei echte Abweichungen weiterhin melden. |
| L5 | Eine ältere Veröffentlichung ohne optionales P80 muss beim Start dieselbe Basisprognose liefern wie eine Veröffentlichung mit ausdrücklich leerem P80. |
| L2 | Ein fehlerhaftes Wartekennzeichen darf einen bereits bekannten Auftrag zur Urlaubsübergabe beim erneuten Laden nicht reaktivieren. |

## Plan zur Abarbeitung

1. **Schalten und Energie absichern.** K1–K5 und H1–H4 mit minimalen Gegenbeispielen und symmetrischen erlaubten Fällen prüfen. Gemeinsame Zeitbasis, eindeutige Bindung, Bestätigung und elektrische Reihenfolge bewahren. Keine schwächere Golden- oder Schutzbedingung.
2. **Beobachtung und Wiederanlauf sichern.** K6–K7, H5 und L1–L6. Archiv, manuelle Wahl und konkrete Prognosebasis auch nach einem weiteren Schreib- und Lesezyklus vergleichen. Die Diagnose darf keine neue Schaltfreigabe erteilen.
3. **Bedienung korrigieren.** U1 und U5 vor allen übrigen Darstellungsänderungen. U2–U4 und U6–U10 an frischen, abgelaufenen und teilweise vorhandenen Zuständen mit Maus, Touch und Tastatur prüfen. Die fünf Karten in beiden Sprachen behalten.
4. **Nachweise verankern.** T1–T3. Den aktuellen Registerstand und die Codeziele mit jeder Veränderung erneut prüfen. M1 und M2 beim jeweiligen Fachpaket bearbeiten. Große unabhängige Aufteilungen getrennt prüfen, damit Verhaltensänderungen erkennbar bleiben.
5. **Abnahme.** Unabhängige Prüfung der Änderungen, Core 100 %, insgesamt und je HA-Modul mindestens 95 %, separater Zweigbericht, Typen, Format, Bundle, Node und lokale Browsertests. Nur übereinstimmende Quellen und Testberichte zusammenführen.

## Zuordnung der zusätzlichen 24-V-Regeln

Die [Ergänzung im Kapitel Energie](anforderungen/04-energie.md#bm-ener-327) enthält alle 18 Regeln einschließlich des Wiederanlaufs aus Parallelbetrieb. Für die isolierte Freigabe ohne gekoppelten Zweigplan wurden 99 gegen 100 W PV und 49 gegen 50 W Entladung verglichen. Die wirksame Grenze beim ESS liegt im Test bei 251 W Wandlerbedarf. Die gemessenen 260 W abzüglich 9 W Netzbezug lassen bei 100 W Zusatzbedarf noch 151 W Reserve. 252 W Wandlerbedarf werden abgelehnt. Eine unkonfigurierte Altanlage führt vor und nach der Migration denselben wirtschaftlichen Wechsel in derselben Reihenfolge aus. Bei einer konfigurierten, später ausgefallenen PV-Messung unterbleibt dieser Auftrag.

## Stand der Strukturarbeiten

Der Kern verwendet gemeinsame Zeitvergleiche und hält die für den Planvergleich erforderlichen Teilintervalle am Fluss fest. Die HA-Schicht unterscheidet verstrichene Zeit und lokale Kalendergrenzen. Gemeinsame Helfer koordinieren unabhängige Schutzstopps und die Bestätigung geschriebener Übergaben. Die [Tests für Kaskadenübergaben](../tests/ha/test_cascade_handover.py) bilden eine eigene Gruppe. Weitere Fälle prüfen einen zweiten Store, abgelehnte Schreibvorgänge, ausbleibende Rückmeldung und andere Ereignisse während der laufenden Schaltung. Die größeren bestehenden Module bleiben Kandidaten für die nachfolgend beschriebenen Aufteilungen.

## Weiterentwicklung

Die folgenden Vorschläge erweitern den Produktumfang. Sie sind von Fehlerkorrekturen und von D1 bis D3 getrennt.

| Nutzen | Nächster Schritt | Abnahmeidee |
|---|---|---|
| Betreiber verstehen, warum eine Last nicht startet. | Die vorhandenen Sperrgründe in einer kurzen Zeile mit Zeitpunkt der nächsten Prüfung bündeln. Messlücke, manuelle Übernahme und erschöpftes Budget unterscheiden. | Aus der Karte sind Ursache und nächster sicherer Schritt ohne Aufruf der Entwicklertools erkennbar. Keine zusätzliche Schaltfläche für eine Schutzumgehung. |
| Einrichter erkennen die Wirkung einer neuen Messzuordnung vor dem Speichern. | Die effektive Bilanz als Formel und das betroffene Lernprofil in der Konfigurationsvorschau darstellen. | A+B und A−B zeigen unterschiedliche Vorzeichen. Abbrechen verändert weder Profile noch Laufzeitzustand. |
| Wartende können eine Änderung vor dem Ausrollen prüfen. | Zwei lokale Aufzeichnungen mit den bereits vorhandenen Replay-Werkzeugen nach zusätzlichem Bezug, Mindest-SOC, Schaltzahl und nicht versorgter Last vergleichen. | Gleiche Eingaben ergeben null Differenz. Fehlende Messzeiten sind separat ausgewiesen. Keine Übertragung von Haushaltsdaten. |
| Große Module bleiben änderbar. | Als eigene Arbeitspakete zunächst den Zustand je Versorgungsweg aus der Coordinator-Initialisierung lösen, anschließend Reserveschritt und Lastversand separat kapseln. Testmodule entlang derselben Verträge teilen. | Unveränderte Golden-Ergebnisse, Aktorreihenfolge, Reparaturtexte und öffentliche Attribute. Laufzeit mit identischen Eingaben und mindestens 20 warmen Durchläufen vergleichen. |

## Gegenprobe zur Planung

Zwei lokale Messreihen mit `scripts/benchmark_planner.py` vergleichen den vorherigen und den geänderten Kern. Für jedes Szenario wurden beide Stände in umgekehrter Reihenfolge wiederholt, mit je 20 warmen Aufrufen pro Block und einer getrennten Speichermessung je Stand. In allen fünf Szenarien blieben Bezug, Export, bediente und unbediente DC-Energie, AC-Ausgabe, Endenergie und die gemessenen Arbeitsschritte gleich. Beim 64-Slot-Fall lässt sich der alte Ergebnis-Hash durch Weglassen allein der neuen Teilintervallaufzeichnung reproduzieren. Die Golden-Dateien blieben unverändert.

| Szenario | CPU 0.80.0, Median in ms | CPU mit Korrekturen, Median in ms |
|---|---:|---:|
| 64 Stundenabschnitte | 44,82 | 50,93 |
| Reserve | 15,37 | 15,79 |
| Kaskade | 13,20 | 14,01 |
| Zeitumstellung im Frühjahr | 17,24 | 17,92 |
| Zeitumstellung im Herbst | 17,12 | 18,77 |

In dieser Messreihe kosteten die Korrekturen je nach Szenario 0,38 bis 6,11 ms zusätzliche CPU-Zeit im Median. Die neuen Prüfungen betreffen die physische Deckung, Pfadverluste und Zeitgrenzen. Die Flüsse enthalten nun auch Teilintervalle. Die Messung trennt den Anteil dieser Änderungen vom Einfluss paralleler Prozesse nicht zuverlässig.

Für das [historische Leistungsziel](anforderungen/abnahme.md) liefen vier Stände in wechselnder Reihenfolge mit je 80 warmen Plänen für dieselben 64 Schritte. Die CPU-Mediane betrugen 39,59 ms für 0.78.0 (`ce49da4`), 48,50 ms für 0.79.0 (`247a84b`), 33,41 ms für 0.80.0 und 33,95 ms für den korrigierten Stand. Der aktuelle Wert lag in dieser zweiten Messreihe 14,2 % unter 0.78.0 und 1,6 % über 0.80.0. Damit wurde das lokale Zeitziel in dieser Stichprobe erreicht. Die beiden Reihen zeigen zugleich, wie stark die Laufzeit schwankt.

Die physikalischen Ergebnisse stimmen ab 0.79.0 in diesem Szenario überein. 0.78.0 lieferte bei gleicher Vorgabe 4.080 statt 4.325 Wh AC und 521,65 statt 698,72 Wh Export. Diese ältere Version dient als Zeitreferenz. Alle vier Stände meldeten null Netzbezug und null unversorgte DC-Energie.

## Gegenprobe zum Betriebsarchiv

Ein synthetisches Archiv aus 0.79.0 umfasste zwölf Stunden, 864 Ereignisse, 144 gespeicherte Pläne und zwei Tagesberichte. Für jeden Stand wurde dieselbe Datei mit einer frischen Speicherinstanz geladen und in den Betriebszustand übernommen. Nach jedem Durchlauf stimmte der vollständige Inhalt einschließlich dekodierter Pläne, Ereignisse und Tagesberichte mit dem Original überein. Nach einem Aufwärmlauf folgten sieben Messungen. Die Speicherspitze wurde separat mit `tracemalloc` erfasst.

| Stand | Thread-CPU, Median in ms | Verstrichene Zeit, Median in ms | Spitzenwert in MiB |
|---|---:|---:|---:|
| 0.79.0 | 471,26 | 471,37 | 3,00 |
| 0.80.0 | 209,32 | 209,38 | 17,84 |
| Mit Korrekturen | 208,22 | 208,23 | 17,84 |

Der Rückgang der CPU-Zeit gegenüber 0.79.0 beträgt in diesem Beispiel 55,8 %. Der Speicherbedarf je Wiederherstellung ist bereits seit 0.80.0 deutlich höher. Für große Archive auf Geräten mit wenig RAM empfiehlt sich eine zusätzliche Messung mit mehreren Größen und getrennt ausgewiesener Speicherspitze des Decoders. Die Messung erfasst den lokalen Lade- und Übernahmepfad. Sie enthält keine Wartezeit in einer ausgelasteten HA-Auftragswarteschlange und liefert keine Obergrenze für den gesamten HA-Prozess.

Bei der Prognosewarnung nach PLAN-092 zählen weiterhin die letzten 14 tatsächlich verglichenen Tage. Der vorhandene Abnahmetest lässt Lücken zwischen Tagen zu. Ob eine längere Unterbrechung die Serie beenden soll, ist fachlich offen. Für die strengere Variante wäre eine maximale Lückendauer festzulegen.
