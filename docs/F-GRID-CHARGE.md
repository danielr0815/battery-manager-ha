# Gezielte Netzladung · 0.85.0

## Spezifikation und Abnahme

Betreiberauftrag vom 27. Dezember 2026. Die [Fachkapitel](anforderungen/README.md) führen die einzelnen Regeln. Diese Übersicht beschreibt ihr Zusammenspiel und die Einführung.

Ein Betreiber kann für den Hauptspeicher oder einen einzelnen Zusatzspeicher einen einmaligen Zielstand in Prozent beauftragen, ändern und abbrechen. Die Sofortladung beginnt bei der ersten sicheren Gelegenheit. Bei einem Zeitfenster gelten Beginn einschließlich und Ende ausschließlich, auch über Mitternacht und bei Zeitumstellung. Ein bestätigter Zielstand beendet den Auftrag endgültig. Das normale Laden mit PV und die spätere Nutzung sind wieder möglich. Es gibt keine Wiederholung oder Haltefunktion.

Bei Preiswahl zählen die günstigsten geeigneten Abschnitte der gewählten Bezugspreisreihe. Bei Lücken entscheidet spätestens die erforderliche Restlaufzeit. Ohne PV-Prognose bleibt der Auftrag bei hinreichenden aktuellen Messungen ausführbar. Fehlende Preise sind unbekannt. Das Haus hat Vorrang vor den zusätzlichen Ladeleistungen. Für Vorschau und Zeitwahl zählt der erwartete AC-Verbrauch je Abschnitt. Momentane Verbrauchsspitzen begrenzen die Ausführung, ohne den gesamten späteren Bedarf festzulegen. Parallelität ist innerhalb der konfigurierten saldierten Netzbezugsgrenze erlaubt. Frühere Fristen gehen vor, bei Gleichstand zuerst der Hauptspeicher und dann die konfigurierte Lastreihenfolge.

Der Betreiber kann die reguläre Steuerung der AC-Ladesperre separat übergeben. Mehr als 70 W saldierter Bezug für zehn Sekunden sperren, weniger als 0 W für fünf Sekunden erlauben das Laden. Zwischen 0 und 70 W einschließlich gilt die letzte reguläre Entscheidung. Saldierte Netzleistung, Batterieleistung, AC-Ausgang und Ladesperre benötigen gültige Meldungen, die höchstens 30 Sekunden alt sind. Unterbrechungen setzen die Dauer zurück. Die Prüfung erfolgt beim Start, an den Flanken und alle 30 Sekunden. Nur der aktive Hauptspeicherauftrag darf die Sperre vorübergehend aufheben. Das Ladeziel, eine Sperrentscheidung oder ein Risiko müssen auch ohne aktuellen PV-Plan durchgesetzt werden.

Zusatzspeicher dürfen mit PV und Netzstrom laden. Für den gesamten aktiven Ladeweg ist die bestätigte Sperre der AC-Entladung des Hauptspeichers erforderlich. Wer B2 auswählt, darf B1 als Durchleitung benötigen, jedoch dessen Ladung nicht mitbeauftragen. Handschaltung, Gerätegrenzen, geschützte Endlasten, fehlende Bestätigung und Netzverlust haben Vorrang. Gewöhnliche Überschusslasten erhalten keine zusätzliche Netzfreigabe. Bei Widerruf, Ablauf, Datenverlust, Neustart und Rückgabe müssen ausstehende eigene Befehle sicher abgearbeitet werden.

Die Karten und HA-Aktionen teilen die gleichen Aufträge. Die Vorschau trennt geplante Energie, Preise, Kosten und Zeiten von Messwerten, meldet Sperrgründe und kennzeichnet unerreichbare Ziele. Ohne aktivierte Freigaben bleibt das Verhalten unverändert.

Für eine bestehende kleine Bezugsvorgabe kann der Betreiber einen [Grundsollwert](#grundsollwert-bei-netzbezug) festlegen. Diese Ausnahme gilt nur für den passenden Helferwert. Eine belegte manuelle Übernahme hat Vorrang.

## Entwurf

Für eine zusätzliche Messung nach [BM-LAST-098](anforderungen/05-verbraucher.md#bm-last-098) darf die Auftragsverwaltung vor dem ersten Preisabschnitt einen schlafenden Speicher ohne gültige Schätzung aufwecken. Die Messung bleibt innerhalb des Auftragsfensters und der konfigurierten Aufwachzeiten. Der Manager prüft vorab, ob die Aufwachzeit und die anschließenden Gerätepausen bis zum betroffenen Ladebeginn ausreichen. Vor dem Einschalten braucht er eine bestätigte Speicherung des Versuchs und der Rückstellpflicht. Nach einem Neustart genügt der frühere Aus-Zustand allein nicht als Nachweis, dass der Manager den Eingang eingeschaltet hat. Bei Neustart bleiben Rückstellpflichten bestehen, es gibt keinen zweiten vorzeitigen Versuch für denselben Auftrag. Fällige Ladungen haben Vorrang. Die Messung nutzt die bestehende Steuerung für Eingang und Durchleitung mit bestätigter Entladesperre und voller Leistungsreserve. Sie darf kein Lade-Gate öffnen, auch wenn während eines Schaltvorgangs Daten eintreffen. Bei Rückmeldung folgt eine neue Planung. Widerruf, Fristablauf oder verlorene Freigabe führen zur Rückstellung nach den bestehenden Regeln für Eingangsbesitz, Mindestlaufzeit und Durchleitung. Ohne Rückmeldung bleibt die reguläre Gelegenheit zum Aufwecken im Ladeabschnitt erhalten, sofern keine Gerätestörung vorliegt.

Für [BM-LAST-032](anforderungen/05-verbraucher.md#bm-last-032) und [BM-LAST-098](anforderungen/05-verbraucher.md#bm-last-098) verwenden die Planer denselben persistenten SOC-Speicher pro Gerät und Quelle. Der Netzladezyklus aktualisiert ihn auch ohne Solarprognose. Die Vorschau liest ihn nur. Bei fehlender Entität oder Meldung „unknown“ oder „unavailable“ ist ein gültiger gespeicherter Wert als Schätzung zulässig. Fehlerhafte, eingefrorene, angenommene und wiederhergestellte Messwerte gelten nicht als Schlaf. Ohne zulässige Schätzung bleibt die konservative Zeitreservierung mit unbekanntem Energiebedarf bestehen.

`soc` bleibt ein Livewert. Nur für die Schätzung enthalten Status und Vorschau zusätzlich `cached_soc` und `cached_soc_at` mit dem ursprünglichen Messzeitpunkt. Enthält ein Altbestand nur einen Lesezeitpunkt, dient dieser der Altersprüfung. Die ursprüngliche Messzeit bleibt dann unbekannt. Der Planer bestimmt daraus Bedarf, Kosten und Preisintervalle. Bei bereits gedecktem Schätzbedarf gilt `waiting_device` statt Zielerfüllung. Der Schaltpfad nutzt weiterhin ausschließlich den aktuellen Sensor. Ein steuerbarer Eingang darf bei geschlossenem Lade-Gate wecken. Tests trennen Zeitplanung, Aufwecken, tatsächliche Freigabe und Abschluss für Einzelgeräte und Kaskaden.

Für [BM-BET-150](anforderungen/06-betrieb.md#bm-bet-150) enthält der gemeinsame Kartenbereich ein natives `details` mit stabilem `data-view-key`. Die vorhandene DOM-Aktualisierung erhält Öffnungszustand und Fokus. Die Prognosespur bleibt davon unabhängig. Die Browserprüfung umfasst alle drei Karten.

Für [BM-BET-151](anforderungen/06-betrieb.md#bm-bet-151) erfasst der Karteneditor beim Öffnen eines neuen Auftrags einmal die Uhrzeit. Er addiert 24 Stunden in UTC und zeigt beide Grenzen in HA-Ortszeit. Der Entwurf bewahrt die exakten Zeitpunkte einschließlich Sekunden und der eindeutigen Zuordnung bei Zeitumstellungen. Nur aktive Aufträge liefern bestehende Grenzen und Preiswahl. Browserprüfungen verwenden eine feste Uhr.

Für [BM-BET-154](anforderungen/06-betrieb.md#bm-bet-154) trennt die Auftragsverwaltung das reguläre Ziel (`max_soc`) von der zulässigen Eingabe (`max_target_soc`). Vorschau, Annahme und Wiederanlauf nutzen dieselbe Grenze. Die Karte behält das reguläre Ziel als Vorgabe und verwendet bei älteren Servern dessen Wert auch als Grenze. Der Auftrag ändert weder den PV-Planer noch Geräte- und BMS-Schutz. Tests prüfen Eingabe, Fortsetzung über dem regulären Ziel und Rückgabe am Auftragsziel.

- Ein eigener reiner Zeitplaner teilt echte UTC-Intervalle an Preis-, Auftrags- und Leistungsgrenzen. Er verrechnet Ladeverluste und schaltbare oder regelbare Leistung. Eine getrennte Zustandsmaschine verfolgt die reguläre Sperrentscheidung auch während der zeitweiligen Freigabe.
- HA verwaltet pro Eintrag stabile Speicherkennungen, Aufträge, Rückstellpflichten und Messwerte. Die Freigabe wird unabhängig vom Erfolg der PV-Planung erneuert. Gespeicherte Absichten erlauben allein keinen Start. Änderungen an Geräten entwerten alte Freigaben.
- Einspeisung und Bezug teilen die Hoheit über den Sollwert. Ein Wechsel erfolgt erst nach bestätigter Rücknahme. Die externe Sollwertkorrektur bleibt erhalten. Der Wechselrichter behält genau einen Regler für sein Entladelimit. Der zusätzliche Sperrgrund gilt bis zum bestätigten Ende des letzten Zusatzauftrags. Geschaltete Speicher bleiben beim Einzelaktor beziehungsweise Kaskadenmanager.
- Die drei bestehenden Karten verwenden eine gemeinsame Eingabe mit HA-Ortszeit und serverseitiger Vorschau. Messdaten werden nur bei eindeutiger Zuordnung als geladen ausgewiesen.
- Nachweise durch virtuelle Zeit, simulierte Gerätebestätigungen, negative Konfigurationsfälle, Preisbeispiele, Aktivierung und Rückgabe, persistierte Stopps sowie Browserbedienung auf großen und kleinen Anzeigen. Keine Änderung der bisherigen Golden-Dateien vorgesehen.

## Einrichtung und Übergabe

Im Optionsbereich **Netzladung und Victron-Ladesperre** sind beide Schalter anfangs aus. Für Zusatzspeicher genügt **Einmalige Netzladeaufträge zulassen**. Für den Hauptspeicher ist zusätzlich **Alleinige Steuerung der Victron-Ladesperre bestätigen** erforderlich. Diese Option aktiviert die reguläre Sperrregel auch ohne Ladeauftrag. Am Ende des Auftrags endet nur die vorübergehende Ladefreigabe.

**Beim Wechsel von 0.81.0 bleiben bestehende Freigaben erhalten.** Wer die Ladesperre bereits übernommen hat, prüft vor dem Update, dass nur der Battery Manager diesen Schalter steuert und der Netzsensor bei Messausfällen keinen scheinbar gültigen Saldo liefert. Ab 0.81.1 entfallen die Abfragen der bisherigen Automation und der drei Phasen auch bei gespeicherten Zuordnungen. Ein zuvor dadurch blockierter Auftrag kann bei gültigen übrigen Voraussetzungen anlaufen.

Prüfen Sie vor dem Update auch die offenen Aufträge. Wenn Sie den AC-Ausgangssensor, die Leistungsmessung eines Zusatzspeichers oder die Endlast einer Kaskade wechseln, brechen Sie betroffene Aufträge vorher ab und warten Sie die Abschaltung ab. In 0.81.0 fehlen diese drei Zuordnungen in den gespeicherten Auftragsdaten. Beim ersten Einlesen lassen sich nur die damals gespeicherten Rollen vergleichen. Ab 0.81.1 werden auch diese drei Zuordnungen gespeichert und geprüft.

1. Sichern Sie die HA-Konfiguration und den Zustand der bisherigen Automationen. Prüfen Sie vor Ort zunächst lesend, welche Entitäten welche Geräte steuern, in welchen Einheiten sie melden und ob das BMS selbstständig Lade-, Temperatur- und Zellgrenzen durchsetzt.
2. Prüfen Sie die folgende Zuordnung in den bestehenden Optionen und im neuen Abschnitt. Legen Sie die zulässigen Leistungen anhand der heutigen Anlage fest. Eine Hausgrenze begrenzt die vom Manager bestellbare Leistung, sie ersetzt weder die Absicherung des Hauses noch die geräteeigenen Grenzwerte.
3. Deaktivieren Sie in Home Assistant die bisherige Ladesperren-Automation und beenden Sie ihre laufenden Aktionen. Prüfen Sie, dass kein anderer Regler den Schalter steuert. Der Battery Manager prüft diese Übergabe nicht selbst. Lassen Sie die separate Automation zur Übertragung des AC-Sollwerts aktiv.
4. Übergeben Sie die Ladesperre zunächst ohne Ladeauftrag. Prüfen Sie die Schalterrückmeldung bei Einspeisung, in der neutralen Zone und bei Bezug. Aktivieren Sie erst danach Ladeaufträge. Prüfen Sie einen beaufsichtigten kurzen Auftrag einschließlich Abbruch, Sollwertkorrektur, wirksamem ESS-Wert und tatsächlicher Ladeleistung. Wiederholen Sie die Prüfung für jeden Ladeweg und kontrollieren Sie bei einem nachgelagerten Speicher die vorgelagerten Ladefreigaben.
5. Für die Rückgabe alle Aufträge abbrechen, bestätigte Abschaltung der eigenen Ladewege und Rücknahme des Bezugssollwerts abwarten. Bei „Wird beendet“ die fehlende Rückmeldung an der Anlage prüfen. Beide Optionen deaktivieren, dann die gesicherte Automation wieder aktivieren. Vor Ausbau, Wechsel der Entitäten oder Entfernung der Integration genauso verfahren.

| Zuordnung | Bedeutung und Prüfung |
|---|---|
| Netzverfügbarkeit und saldierte Netzleistung | Die Verfügbarkeit muss Netzbetrieb bestätigen. Wählen Sie für das ganze Haus einen saldierenden Sensor in W oder kW. Bezug ist positiv, Einspeisung negativ. Die konfigurierte Live-AC-Netzleistung hat Vorrang. Nur wenn sie nicht zugeordnet ist, gilt die Netzleistung der SOC-Erwartung. |
| Batterieleistung und SOC | Positiv bedeutet Ladung. Kapazität in Wh, Wirkungsgrade und SOC-Obergrenze jedes Geräts prüfen. Die zusätzliche BMS-Freigabe muss, falls zugeordnet, aktuell und eingeschaltet sein. |
| Victron-Ladesperre | DisableCharge eingeschaltet sperrt die Ladung. Ordnen Sie zusätzlich den Live-AC-Ausgang zu. Die Zuordnung ist unabhängig vom Rückmeldeschalter der Entladesperre. |
| Sollwert und Rückmeldung | Den schreibbaren AC-Sollwert der Einspeisung und den getrennten wirksamen ESS-Wert der SOC-Erwartung zuordnen. Der Helfer benötigt einen positiven Stellbereich und muss 0 erlauben. Die optionale Korrektur ist genau die Leistung, die der externe Regler in W vom Sollwert abzieht. |
| Entladelimit | Numerischer Wechselrichteraktor mit bestätigtem 0-W-Zustand. Eine konfigurierte separate Sperrrückmeldung muss ebenfalls passen. Die Sperre gilt für das ganze Haus. |
| Zusatzspeicher | Energielimit, Kapazität, Ladeleistung, SOC und Eingangsstecker einrichten. Für Durchleitung und Aufwecken werden unabhängig schaltbare Freigaben benötigt. Bei Kaskaden auch Ausgänge, Verluste und Durchleitungsgrenzen prüfen. Ein aktiver fremder Ladeweg oder eine geschützte Endlast kann den Start verhindern. |
| Bezugspreise | Ohne eigene Quelle gilt die vorhandene Marktpreisreihe. Eine eingetragene eigene HA-Reihe ersetzt diese auch bei Lücken. Das Attribut `data` enthält je Intervall `start_time` und `end_time` mit UTC-Versatz sowie `price_eur_per_mwh`, `price_ct_per_kwh` oder `price_per_kwh` in EUR/kWh. Intervalle dürfen sich nicht überlappen und höchstens eine Stunde dauern. |

### Grundsollwert bei Netzbezug

Ab 0.83.0 ändern Sie den Bezug direkt in der Energiekarte am vorhandenen AC-Sollwerthelfer (`input_number`). Dazu muss der Battery Manager die Victron-Ladesperre steuern oder Netzladeaufträge müssen freigegeben sein. Die automatische Einspeisung braucht dafür nicht eingeschaltet zu sein.

| Eingabe am Helfer | Wirkung |
|---|---|
| 20 W | Der Manager merkt sich 20 W und stellt sie nach einer späteren Hauptspeicherladung wieder her. |
| −500 W | Die Einspeisung gilt vorübergehend. Die zuvor gespeicherten 20 W bleiben erhalten. |
| 0 W | Der neue Grundsollwert ist 0 W. Auch nach einer negativen Eingabe ersetzt die Null die bisherigen 20 W. |

**Eine manuelle Änderung beendet laufende Netzladeaufträge**, auch an Zusatzspeichern. Aufträge mit zukünftigem Beginn bleiben geplant. Den Sollwert nur ändern, wenn die Anlage den neuen Wert tatsächlich anfordern soll. Ein negativer Wert kann sofort eine Einspeisung auslösen.

Die manuelle Einspeisung endet zur nächsten lokalen Mitternacht oder wenn Sie den Laufzeitschalter der automatischen Einspeisung wieder einschalten. Der Manager gibt den Helfer nur dann auf den gespeicherten Wert zurück, wenn er die unveränderte Eingabe noch sicher zuordnen kann. Bei einer zwischenzeitlichen fremden Änderung, einem Wechsel des Helfers oder einem Neustart von Home Assistant die tatsächliche Vorgabe prüfen. Ein nach dem Neustart wiederhergestellter Zahlenwert allein belegt die Herkunft der Eingabe nicht. Während eines Ausfalls kann Home Assistant die Frist nicht durchsetzen.

**Beim Update** bleibt der bisherige Eintrag unter **Netzladung und Victron-Ladesperre** als Ausgangswert erhalten. Ohne Konfiguration sind es 0 W. Die erste gültige direkte Änderung am Helfer ersetzt diesen Ausgangswert für die laufende Steuerung und bleibt über einen Neustart erhalten. Das Optionsfeld zeigt weiterhin den konfigurierten Ausgangswert. Ein beim Start vorgefundener Helferwert oder das erneute Melden derselben Zahl gilt nicht als neue Eingabe.

Der Helfer muss den Grundwert in ganzen Watt darstellen können, auch bei einer Anzeige in kW. Bei freigegebenen Netzladeaufträgen muss der Wert unter der Hausgrenze liegen. Der Manager erkennt eine numerische Änderung mit direktem HA-Benutzerkontext ohne übergeordneten Kontext. Direkte API-Aufrufe mit demselben Kontext sind von der Kartenbedienung nicht unterscheidbar. Eigene Stellbefehle und Meldungen aus Automationen mit übergeordnetem Kontext ändern den gespeicherten Wert nicht.

Bei 400 W Hauslast und 1000 W Ladeleistung beträgt der angeforderte Gesamtbezug 1400 W. Die 20 W werden nicht addiert. Ein alleiniger Zusatzspeicherauftrag verändert die Vorgabe nicht.

Am Ende des Hauptauftrags den Helfer und das ESS kontrollieren. Bei 20 W Grundsollwert und 5 W externer Korrektur sind 20 W am Helfer und 15 W am ESS zu erwarten. Fällt die Korrekturmessung aus, sind es jeweils 20 W. Fehlt die Bestätigung, bleibt die Rückgabe offen.

Bei einem Neustart gilt für eine ausstehende Rückgabe der ursprünglich übernommene Wert. Ein geänderter Helfer darf keine alte Vorgabe erhalten.

Wird ein widerrufener eigener Export verspätet gemeldet, darf der Manager diesen auf 0 W stoppen. Eine extern bestätigte Rücknahme auf 0 W hebt er nicht von sich aus auf den Winterwert an. Trifft nach dem Abbruch einer Netzladung noch ein eigener Bezugsbefehl ein, darf die Steuerung ihn bei einer negativen manuellen Eingabe auf 0 W zurücknehmen. Sie startet dann keine neue Einspeisung. Vor dem nächsten Auftrag muss der Helfer wieder zum wirksamen Grundsollwert passen.

Ein positiver Grundsollwert dient als Bezugsvorgabe für das ESS. Kurzzeitige Einspeisung bei Lastwechseln bleibt möglich. Während diese Vorgabe am Helfer anliegt, darf die automatische Einspeisesteuerung sie nicht überschreiben.

### Hausverbrauch bei Planung und Ladung

Die Vorschau übernimmt aus der Verbrauchsprognose das AC-Profil mit erwarteten Geräteläufen. Separat geplante Überschusslasten werden dabei nicht pauschal als Hausbedarf reserviert. Für Lücken gilt die AC-Grundlast aus den Einstellungen einschließlich ihres Standardwerts. Nur wenn sowohl die Grundlast als auch das gesamte Profil fehlen, verwendet die Planung ersatzweise die gemessene Hauslast. Nutzen zwei Aufträge gleichzeitig denselben Kaskadenausgang, geht seine Leistung nur einmal ins Budget ein.

Beispiel mit 3.000 W Hausgrenze, 400 W erwartetem Hausverbrauch und einem Ladegerät mit maximal 2.300 W AC-Aufnahme. Der Planer kann 2.300 W für die Ladung vorsehen. Steigt der tatsächliche Hausbedarf durch einen Wasserkocher auf 2.600 W, bleiben höchstens 400 W für die Ladung. Ein schaltbares 500-W-Gerät wartet. Sobald wieder Leistung frei ist, prüft der Manager das verbleibende Ziel, die Ladezeiten und die Gerätefreigaben erneut. Eine längere Unterbrechung kann die errechnete Fertigstellung verschieben.

### Korrektur des AC-Sollwerts prüfen

Zieht die externe Steuerung eine gemessene Leistung vom Helferwert ab, wählen Sie unter **Vom AC-Sollwert abgezogene Leistung** genau diesen Leistungssensor. Ohne externen Abzug bleibt das Feld leer. Die Korrektur und die unabhängige ESS-Rückmeldung brauchen unterschiedliche Entitäten.

Ab 0.81.2 rechnet der Manager bei fehlender, ungültiger oder mehr als 30 Sekunden alter Korrekturmessung mit 0 W. Der nächste gültige Wert gilt wieder mit seinem Vorzeichen. Bei einem Grundsollwert von 0 W, einem Helferwert von 500 W und einem Abzug von 120 W erwartet der Manager 380 W am ESS. Bei Ausfall des Korrektursensors erwartet er 500 W und bei Rücknahme des Helferwerts 0 W.

Das ESS muss den jeweils erwarteten Wert mit höchstens 1 W Abweichung bestätigen. Seine Rückmeldung darf höchstens 65 Sekunden alt sein. Zieht die externe Steuerung weiterhin einen alten Messwert ab, kann der Abgleich scheitern. Eine unbestätigte Rücknahme bleibt offen. Für die übrigen Schutzsignale gibt es keinen Ersatzwert.

### Saldierte Netzleistung prüfen

Unter **Planer-Feineinstellung → Messquellen für Lernen und Tagesvergleich** finden Sie das Feld **Live-AC: saldierte Netzleistung**. Ist dort schon der Hauszähler zugeordnet, ist keine weitere Eingabe für die Netzleistung nötig. Bleibt das Feld leer, verwendet der Manager **SOC-Erwartung: saldierte Netzleistung**. Ein Ausfall des ausgewählten Sensors löst keinen Wechsel der Quelle aus.

Für die Sperrregel und die Hausgrenze zählt die Leistung aller Phasen zusammen. Bei einem aus Teilwerten berechneten Sensor prüfen Sie die Vorlage in Home Assistant. Sie muss bei fehlenden oder veralteten Eingangswerten die Summe als nicht verfügbar melden. Ersetzt sie eine ausgefallene Phase durch 0 W, kann der Battery Manager den Fehler am Zeitstempel der Summe allein nicht erkennen. Eine Leistungsbegrenzung je Phase gibt es nicht.

## Karten und Automationen

Öffnen Sie den zunächst eingeklappten Abschnitt **Netzladung**. In der Prognosekarte finden Sie die gemeinsame Übersicht. In der Verbraucher- oder Kaskadenkarte wählen Sie den einzelnen Speicher. Neue Aufträge zeigen ein Zeitfenster von jetzt bis 24 Stunden später in HA-Ortszeit. Ändern Sie bei Bedarf die Grenzen oder wählen Sie die Sofortladung. Prüfen Sie vor der Bestätigung Vorschau, Preisquelle und ungedeckten Bedarf. In der SOC-Prognose markiert eine eigene Spur die Ladeabschnitte des Hauptspeichers auf derselben Zeitachse. Die Spur stellt vorgesehene Zeiten dar. Der tatsächliche Ladestand und die Messwerte bleiben davon getrennt.

Ein Sofortauftrag ohne Endzeit läuft als Sicherheitsbegrenzung höchstens 24 Stunden. Wer eine andere Frist braucht, gibt ein Ende an. Eine Preisoptimierung benötigt stets ein Ende. Nach dem Ziel gibt es keine automatische Nachladung.

Für Automationen sind Administrationsrechte erforderlich. Der Statussensor je Speicher enthält unter `grid_charge` unter anderem `entry_id`, `storage_id`, `soc`, `max_soc`, `max_target_soc`, `target_soc`, `planned_start`, `planned_end`, `need_wh`, `remaining_wh`, `charged_wh` und `reason`, soweit verfügbar. Verwenden Sie für den Hauptspeicher `main`, für ein Zusatzgerät dessen `storage_id`. Eine einmalige Fensterladung mit eindeutigen Zeitpunkten lässt sich beispielsweise so vorprüfen.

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
- Nach einem Neustart werden offene eigene Abschaltungen auch bei deaktivierten Freigaben weiterverfolgt. Ohne Freigaben beginnt keine neue Ladung. Ein fehlender Rückmeldewert kann die Freigabe und das Entladen der Integration blockieren. Prüfen Sie in diesem Fall die tatsächliche Schalterstellung und den wirksamen ESS-Sollwert, bevor Sie die Steuerung übergeben.
- Ein laufender Auftrag braucht nach dem Neustart erneut gültige Messungen. Erkennt der Manager eine geänderte Gerätebindung, übernimmt er den alten Auftrag nicht.
- Erkennt der Manager während des eigenen Netzbezugs eine manuell gesetzte Ladesperre, beendet er den Hauptspeicherauftrag auch beim Wiederanlauf. Die Sperre bleibt in der Neutralzone erhalten. Eine eigene vorläufige Schutzsperre erlaubt die Fortsetzung, wenn Home Assistant die Rückmeldung eindeutig dem Schaltbefehl zuordnet. Fehlt diese Zuordnung, endet der Hauptspeicherauftrag vorsorglich.
- Bei vollständigem HA-Ausfall kann Software auf diesem Host weder einen gehaltenen ESS-Sollwert noch einen physischen Stecker abschalten. Ob ein unabhängiger Hardware-Watchdog, ein sicheres Relaisverhalten oder ein lokales Zeitlimit vorhanden ist, muss an der jeweiligen Anlage geprüft werden. Der historische Anlagenstand belegt keinen Abschaltpfad für diesen Fall. Die aktuelle Live-Prüfung, die Übergabe und ein beaufsichtigter Ausfalltest stehen vor dem Betrieb noch aus.
