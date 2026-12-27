# Gezielte Netzladung · 0.81.0

## Spezifikation und Abnahme

Betreiberauftrag vom 27. Dezember 2026. Die [Fachkapitel](anforderungen/README.md) führen die einzelnen Regeln. Diese Übersicht beschreibt ihr Zusammenspiel und die Einführung.

Ein Betreiber kann für den Hauptspeicher oder einen einzelnen Zusatzspeicher einen einmaligen Zielstand in Prozent beauftragen, ändern und abbrechen. Die Sofortladung beginnt bei der ersten sicheren Gelegenheit. Bei einem Zeitfenster gelten Beginn einschließlich und Ende ausschließlich, auch über Mitternacht und bei Zeitumstellung. Ein bestätigter Zielstand beendet den Auftrag endgültig. Das normale Laden mit PV und die spätere Nutzung sind wieder möglich. Es gibt keine Wiederholung oder Haltefunktion.

Bei Preiswahl zählen die günstigsten geeigneten Abschnitte der gewählten Bezugspreisreihe. Bei Lücken entscheidet spätestens die erforderliche Restlaufzeit. Ohne PV-Prognose bleibt der Auftrag bei hinreichenden aktuellen Messungen ausführbar. Fehlende Preise sind unbekannt. Das Haus hat Vorrang vor den zusätzlichen Ladeleistungen. Parallelität ist innerhalb der konfigurierten saldierten Netzbezugsgrenze erlaubt. Frühere Fristen gehen vor, bei Gleichstand zuerst der Hauptspeicher und dann die konfigurierte Lastreihenfolge.

Der Betreiber kann die reguläre Steuerung der AC-Ladesperre separat übergeben. Mehr als 70 W Bezug für zehn Sekunden sperren, weniger als 0 W für fünf Sekunden erlauben das Laden. Dazwischen gilt die letzte reguläre Entscheidung. Netzphasen, Batterieleistung, AC-Ausgang und Ladesperre benötigen aktuelle Meldungen innerhalb von 30 Sekunden, die Netzleistung einen gültigen Messwert. Unterbrechungen setzen die Dauer zurück. Prüfung bei Start, an den Flanken und alle 30 Sekunden. Nur der aktive Hauptspeicherauftrag darf die Sperre vorübergehend aufheben. Das Ladeziel, eine Sperrentscheidung oder ein Risiko müssen auch ohne aktuellen PV-Plan durchgesetzt werden.

Zusatzspeicher dürfen mit PV und Netzstrom laden. Für den gesamten aktiven Ladeweg ist die bestätigte Sperre der AC-Entladung des Hauptspeichers erforderlich. Wer B2 auswählt, darf B1 als Durchleitung benötigen, jedoch dessen Ladung nicht mitbeauftragen. Handschaltung, Gerätegrenzen, geschützte Endlasten, fehlende Bestätigung und Netzverlust haben Vorrang. Gewöhnliche Überschusslasten erhalten keine zusätzliche Netzfreigabe. Bei Widerruf, Ablauf, Datenverlust, Neustart und Rückgabe müssen ausstehende eigene Befehle sicher abgearbeitet werden.

Die Karten und HA-Aktionen teilen die gleichen Aufträge. Die Vorschau trennt geplante Energie, Preise, Kosten und Zeiten von Messwerten, meldet Sperrgründe und kennzeichnet unerreichbare Ziele. In der Bestandskonfiguration bleibt das Verhalten unverändert.

## Entwurf

- Ein eigener reiner Zeitplaner teilt echte UTC-Intervalle an Preis-, Auftrags- und Leistungsgrenzen. Er verrechnet Ladeverluste und schaltbare oder regelbare Leistung. Eine getrennte Zustandsmaschine verfolgt die reguläre Sperrentscheidung auch während der zeitweiligen Freigabe.
- HA verwaltet pro Eintrag stabile Speicherkennungen, Aufträge, Rückstellpflichten und Messwerte. Die Freigabe wird unabhängig vom Erfolg der PV-Planung erneuert. Gespeicherte Absichten erlauben allein keinen Start. Änderungen an Geräten entwerten alte Freigaben.
- Einspeisung und Bezug teilen die Hoheit über den Sollwert. Ein Wechsel erfolgt erst nach bestätigter Rücknahme. Die externe Sollwertkorrektur bleibt erhalten. Der Wechselrichter behält genau einen Regler für sein Entladelimit. Der zusätzliche Sperrgrund gilt bis zum bestätigten Ende des letzten Zusatzauftrags. Geschaltete Speicher bleiben beim Einzelaktor beziehungsweise Kaskadenmanager.
- Die drei bestehenden Karten verwenden eine gemeinsame Eingabe mit HA-Ortszeit und serverseitiger Vorschau. Messdaten werden nur bei eindeutiger Zuordnung als geladen ausgewiesen.
- Nachweise durch virtuelle Zeit, simulierte Gerätebestätigungen, negative Konfigurationsfälle, Preisbeispiele, Aktivierung und Rückgabe, persistierte Stopps sowie Browserbedienung auf großen und kleinen Anzeigen. Keine Änderung der bisherigen Golden-Dateien vorgesehen.

## Einrichtung und Übergabe

Beide Schalter im Optionsbereich **Netzladung und Victron-Ladesperre** sind nach einem Update aus. Die Option **Einmalige Netzladeaufträge zulassen** genügt für Zusatzspeicher. Die separate Option **Victron-Ladesperre übernehmen** ist für den Hauptspeicher erforderlich. Sie aktiviert die reguläre Sperrregel auch ohne Ladeauftrag. Mit der Übernahme wechselt die Zuständigkeit für den Schalter dauerhaft, mit dem Ende eines Auftrags endet nur die vorübergehende Ladefreigabe.

1. Sichern Sie die HA-Konfiguration und den Zustand der bisherigen Automationen. Prüfen Sie vor Ort zunächst lesend, welche Entitäten welche Geräte steuern, in welchen Einheiten sie melden und ob das BMS selbstständig Lade-, Temperatur- und Zellgrenzen durchsetzt.
2. Prüfen Sie die folgende Zuordnung in den bestehenden Optionen und im neuen Abschnitt. Legen Sie die zulässigen Leistungen anhand der heutigen Anlage fest. Eine Hausgrenze begrenzt die vom Manager bestellbare Leistung, sie ersetzt weder die Absicherung des Hauses noch die geräteeigenen Grenzwerte.
3. Beenden Sie alle laufenden Aktionen der bisherigen Ladesperren-Automation und deaktivieren Sie diese gezielt. Tragen Sie die Automation als Konfliktprüfung ein. Falls sie konfiguriert ist, verhindert jeder andere Zustand als bestätigt „aus“ die Übernahme. Die Automation zur Übertragung des AC-Sollwerts muss weiterlaufen.
4. Übergeben Sie die Ladesperre zunächst ohne Ladeauftrag. Prüfen Sie die Schalterrückmeldung bei Einspeisung, in der neutralen Zone und bei Bezug. Aktivieren Sie erst danach Ladeaufträge. Prüfen Sie einen beaufsichtigten kurzen Auftrag einschließlich Abbruch, Sollwertkorrektur, wirksamem ESS-Wert und tatsächlicher Ladeleistung. Wiederholen Sie die Prüfung für jeden Ladeweg und kontrollieren Sie bei einem nachgelagerten Speicher die vorgelagerten Ladefreigaben.
5. Für die Rückgabe alle Aufträge abbrechen, bestätigte Abschaltung der eigenen Ladewege und Rücknahme des Bezugssollwerts abwarten. Bei „Wird beendet“ die fehlende Rückmeldung an der Anlage prüfen. Beide Optionen deaktivieren, dann die gesicherte Automation wieder aktivieren. Vor Ausbau, Wechsel der Entitäten oder Entfernung der Integration genauso verfahren.

| Zuordnung | Bedeutung und Prüfung |
|---|---|
| Netzverfügbarkeit und saldierte Netzleistung | Verfügbarkeit muss den Netzbetrieb bestätigen. Positive Leistung in W oder kW bedeutet Bezug. Vorrang hat die Live-AC-Messung, ersatzweise die Netzleistung der SOC-Erwartung. |
| Batterieleistung und SOC | Positiv bedeutet Ladung. Kapazität in Wh, Wirkungsgrade und SOC-Obergrenze jedes Geräts prüfen. Die zusätzliche BMS-Freigabe muss, falls zugeordnet, aktuell und eingeschaltet sein. |
| Victron-Ladesperre | DisableCharge eingeschaltet sperrt die Ladung. Drei einzelne Netzphasen und der AC-Ausgang werden für die Gültigkeitsprüfung benötigt. Diese Zuordnung ist unabhängig vom Rückmeldeschalter der Entladesperre. |
| Sollwert und Rückmeldung | Den schreibbaren AC-Sollwert der Einspeisung und den getrennten wirksamen ESS-Wert der SOC-Erwartung zuordnen. Der Helfer benötigt einen positiven Stellbereich und muss 0 erlauben. Die optionale Korrektur ist genau die Leistung, die der externe Regler in W vom Sollwert abzieht. |
| Entladelimit | Numerischer Wechselrichteraktor mit bestätigtem 0-W-Zustand. Eine konfigurierte separate Sperrrückmeldung muss ebenfalls passen. Die Sperre gilt für das ganze Haus. |
| Zusatzspeicher | Energielimit, Kapazität, Ladeleistung, SOC und Eingangsstecker einrichten. Für Durchleitung und Aufwecken werden unabhängig schaltbare Freigaben benötigt. Bei Kaskaden auch Ausgänge, Verluste und Durchleitungsgrenzen prüfen. Ein aktiver fremder Ladeweg oder eine geschützte Endlast kann den Start verhindern. |
| Bezugspreise | Ohne eigene Quelle gilt die vorhandene Marktpreisreihe. Eine eingetragene eigene HA-Reihe ersetzt diese auch bei Lücken. Das Attribut `data` enthält je Intervall `start_time` und `end_time` mit UTC-Versatz sowie `price_eur_per_mwh`, `price_ct_per_kwh` oder `price_per_kwh` in EUR/kWh. Intervalle dürfen sich nicht überlappen und höchstens eine Stunde dauern. |

## Karten und Automationen

In der Prognosekarte finden Sie die gemeinsame Übersicht. In der Verbraucher- oder Kaskadenkarte wählen Sie den einzelnen Speicher. Geben Sie das Ziel und wahlweise ein Fenster in HA-Ortszeit ein. Prüfen Sie vor der Bestätigung Vorschau, Preisquelle und ungedeckten Bedarf. In der SOC-Prognose markiert eine eigene Spur die Ladeabschnitte des Hauptspeichers auf derselben Zeitachse. Die Spur stellt vorgesehene Zeiten dar. Der tatsächliche Ladestand und die Messwerte bleiben davon getrennt.

Ein Sofortauftrag ohne Endzeit läuft als Sicherheitsbegrenzung höchstens 24 Stunden. Wer eine andere Frist braucht, gibt ein Ende an. Eine Preisoptimierung benötigt stets ein Ende. Nach dem Ziel gibt es keine automatische Nachladung.

Für Automationen sind Administrationsrechte erforderlich. Der Statussensor je Speicher enthält unter `grid_charge` unter anderem `entry_id`, `storage_id`, `soc`, `target_soc`, `planned_start`, `planned_end`, `need_wh`, `remaining_wh`, `charged_wh` und `reason`, soweit verfügbar. Verwenden Sie für den Hauptspeicher `main`, für ein Zusatzgerät dessen `storage_id`. Eine einmalige Fensterladung mit eindeutigen Zeitpunkten lässt sich beispielsweise so vorprüfen.

```yaml
action: battery_manager.start_grid_charge
data:
  storage_id: main
  target_soc: 80
  start: "2027-01-03T22:00:00+01:00"
  end: "2027-01-04T06:00:00+01:00"
  optimize: true
  preview: true
response_variable: ladevorschau
```

Verwenden Sie eigene Zeitpunkte. Zum Start `preview` weglassen oder auf `false` setzen. Für eine Sofortladung auch `start`, `end` und `optimize` weglassen. Pro Speicher ist ein Auftrag möglich. `battery_manager.update_grid_charge` ersetzt dessen Ziel und Zeitangaben vollständig und unterstützt ebenfalls die schreibfreie Vorschau. Ein Abbruch benötigt nur die Speicherkennung und gegebenenfalls die Eintragskennung.

```yaml
action: battery_manager.cancel_grid_charge
data:
  storage_id: main
```

## Grenzen der Rückmeldung

- Leistung und Restzeit werden mit aktuellen Eingangsdaten neu berechnet. Hauslastsprünge, Messverzug und Geräteanlauf können den realen Bezug kurzzeitig verändern. Sicherheitsregeln gehen auch kurz vor Ende des Fensters vor. Ein unerreichbarer Restbedarf verlängert den Auftrag nicht.
- Für gleich lange ganze Preisintervalle wählt der Planer bei Mindestlauf- und Pausenzeiten per dynamischer Programmierung zwischen zulässigen Ladeblöcken. Bei unterschiedlich langen oder nur teilweise verfügbaren Intervallen vergleicht er mehrere zulässige Pläne. Ein globales Kostenminimum ist für diese Fälle nicht nachgewiesen.
- Kosten beruhen auf den bekannten Preisen und der geschätzten Ladeenergie. Bei gemischter PV- und Netzversorgung ist das keine Abrechnung. Der Messwert für geladene Energie entsteht nur aus zeitlich zusammenhängenden, zuordenbaren Leistungswerten. Bei Durchleitung kann die Trennung von Eigenladung und Ausgangsleistung fehlen.
- Nach einem Neustart werden alte Schaltpflichten zuerst abgearbeitet. Bei geänderten Gerätebindungen gilt die frühere Bestellung nicht für das Ersatzgerät. Ein laufender Auftrag braucht erneut gültige Messungen. Fehlende Bestätigung kann die Freigabe und das Entladen der Integration blockieren.
- Bei vollständigem HA-Ausfall kann Software auf diesem Host weder einen gehaltenen ESS-Sollwert noch einen physischen Stecker abschalten. Ob ein unabhängiger Hardware-Watchdog, ein sicheres Relaisverhalten oder ein lokales Zeitlimit vorhanden ist, muss an der jeweiligen Anlage geprüft werden. Der historische Anlagenstand belegt keinen Abschaltpfad für diesen Fall. Die aktuelle Live-Prüfung, die Übergabe und ein beaufsichtigter Ausfalltest stehen vor dem Betrieb noch aus.
