# SOC, Quellen und Prognosequalität ab 0.77.0

## Kleine Restentladung bei bestätigter Netzversorgung ab 0.88.0

Ein eingeschaltetes Netzteil kann einen Teil der Last decken, während der
Akku noch wenige Watt abgibt. Beispielsweise sind bei 35 W Last und
4,385 W gemessener Restentladung rund 30,615 W Stützung plausibel. Bleibt
die Versorgung gleich und gibt es keinen PV-Ertrag, entnimmt das Modell
einem 5-kWh-Speicher bei 97 % Entladewirkungsgrad rund 4,52 Wh pro Stunde.
Der SOC fällt damit in 48 Stunden um rund 4,34 Prozentpunkte. Ein
einzelner Messwert von 4 W genügt für diese Annahme nicht.

Für die **bedingte Anzeige** gibt es einen zusätzlichen Nachweis, wenn
die übliche 4-W-Grenze länger als 30 Sekunden oder ihr Energiebudget von
0,25 Wh je halber Stunde überschritten wird. Die reguläre Beobachtung,
die Vergleichsmessungen und die streng befristete Betriebsprognose behalten
ihre Grenzen. Die zusätzliche Annahme ändert keine Schaltfreigabe,
Sicherheitsreserve, Spannungsschwelle oder Ladeberechtigung.

- Beide Netzteile müssen bestätigt eingeschaltet sein. Wandler und Inverter
  müssen wie bisher nachweislich inaktiv sein. Die BMS-Koordinate, Spannung,
  Bindungen und Originalmeldungen müssen gültig sein.
- Mindestens 1800 Sekunden zusammenhängender Messzeit sind erforderlich.
  Am Netzanschluss muss der Bezug durchgehend um mehr als 50 W über dem
  nichtnegativen Sollwert liegen. Zusätzlich ist der unabhängige
  [PV-freie Messnachweis am Akku](F-SOC-RECONCILIATION.md#erwartung-aus-der-gemessenen-batterieentladung)
  erforderlich. Er berücksichtigt je Intervall den höheren der benachbarten
  Entladewerte und mindestens die aktuelle Entladung. Bei zeitlich versetzten
  Meldungen müssen beide Beobachtungen ihre eigene halbe Stunde erreichen.
- Die Anzeige lässt als Modellannahme einen zusätzlichen Messschritt von
  1 W zu. Die Restentladung darf höchstens 5 W betragen. Bei Spitzen bis
  9 W gelten oberhalb der 5-W-Linie weiterhin höchstens 30 Sekunden am
  Stück und 0,25 Wh je halber Stunde. Übersteigt der Messwert 5 W, wartet
  die Berechnung vor einer neuen Schätzung auf das Ende des Impulses.
  Eine Ladeanzeige über 1 W beendet diesen Nachweis.
- Jede gemessene 48-V-AC-Aufnahme muss über 5 W und innerhalb von 5 W
  ihres zeitgewichteten Mittels liegen. Die bisherige Plausibilitätsprüfung
  gegen die Hardwaregrenze bleibt bestehen. Für die angesetzte Restentladung
  zählt der größte Wert aus zeitgewichtetem Entladungsmittel, PV-freiem
  Batterienachweis und ungedeckter Last. Die schwächste AC-Aufnahme mal
  Wirkungsgrad und die Hardwaregrenze begrenzen die Stützung.

Die Berechnung verwendet die unveränderten Schaltentscheidungen bis zum
Ende des vergleichbaren Betriebs. Der Beitrag kann bis zum Planende gelten.
Für die Zeit nach tatsächlicher PV-Ladung gelten die bisherigen unabhängigen
Vergleichsbereiche. Diese Ausnahme erzeugt selbst keine Vergleichswerte,
keine Rückkehr nach einer PV-Übernahme und keine Überbrückung von Messlücken.
Sie ist auch beim vorläufigen Anlauf ausgeschlossen. Die Messgrundlage wird
vor Veröffentlichung erneut geprüft. Bei Widerruf wechseln SOC, Leistung,
Bilanz und Stundenwert gemeinsam zurück auf die Sicherheitsplanung.

`soc_outlook.low_draw` kennzeichnet diesen zusätzlichen Netzbezugsnachweis.
`rest_w` ist das Zeitmittel, `net_discharge_w` der eigenständige
Batterienachweis und `residual_w` die im Plan angesetzte Restentladung.
`excess_wh` und `low_draw_excess_wh` beziehen sich auf die 4-W- und die
5-W-Linie. Bei verworfener Leistungsbilanz geben `last_issue` und
`last_budget` den Grund und die zuletzt geprüften Werte an, auch während
des erneuten Anlaufs.

### Zeitliche Zuordnung der Speicherleistung

`battery_power_forecast` enthält für den gewählten Verlauf die Teilintervalle
mit `start`, `end`, `charge_w` und `discharge_w`. Beide Leistungen sind
nichtnegative Beträge an der Speichergrenze. Die gespeicherte Leistung
berücksichtigt den Ladewirkungsgrad, die entnommene Leistung die Verluste
bei der Abgabe. So ergibt die Differenz aus Ladung und Entladung mal
verstrichener Zeit die Speicheränderung. Die Werte stammen aus den
Energieflüssen vor der Rundung des SOC. Bei einem Ende des Messnachweises
innerhalb einer Stunde zeigt die Prognose beide Leistungsabschnitte.
Die Stundenbilanz enthält weiterhin ihre Summe in Wh.

## Spezifikation für kurze Messunterbrechungen nach 0.77.9

Die folgenden Regeln ändern ausschließlich die bedingte SOC-Anzeige.
Sie ersetzen für eine bereits bestätigte Versorgung die bisherigen
Abbruchregeln bei kurzen Einbrüchen der Netzreserve und bei verspäteten
48-V-AC-Meldungen. Die Karte und der Sensor zeigen weiterhin einen Verlauf.
Wechselt der gerundete BMS-Wert von 18 auf 17 %, folgt die Kurve dem
aktuellen Startwert. Bei 35 W gedecktem Bedarf, 0 W Entnahme und sonst
unverändertem Betrieb dürfen weder ein Netzbezug von 46 W für 1,998 s
bei Sollwert 0 W noch ein AC-Messalter von 30,013 s einen fiktiven
Abfall auf 5 % verursachen. Auch mehrere kurze Unterbrechungen innerhalb
einer halben Stunde sind bis zu den gemeinsamen Grenzwerten zulässig.
Kurze Ladeimpulse über 15 W unterbrechen die Schätzung. Bei stabiler
Spannung, unverändertem SOC und vergleichbarer Aufnahme darf sie nach
dem Impuls wieder einsetzen, ohne die Ladung fortzuschreiben.
Der Nutzer muss während und nach der Lücke erkennen können, dass die
Schätzung unsicherer ist.

Anhaltend zu geringer Netzbezug benötigt weiterhin einen unabhängigen
Beleg. Eine echte Entladung, ein Leistungsausfall, ein unklarer
Quellenzustand, eine abweichende BMS-Koordinate oder veraltete
Pflichtmessungen dürfen durch die Überbrückung keine zusätzliche
Stützung erhalten. Unbeobachtete Zeit liefert weder Energie noch
Vergleichsmessungen. Bei Überschreitung der Zeit- oder Energiegrenzen
endet die Ausnahme auch ohne Neuplanung. Keine Überbrückung im
vorläufigen Anlauf oder für explizit ungültige Messwerte.

Die vorhandene Behandlung der 24-V- und 48-V-Zweige, der
Spannungshysterese nach PV-Ladung und der lokalen, an Anlage und BMS
gebundenen Vergleichswerte aus 24, 48 und höchstens 72 Stunden gilt
weiter. Ein Neustart erhält die qualifizierten Vergleichswerte. Er
verwirft offene Intervalle und erfordert erneut frische Messungen für
den vorläufigen Anlauf. Schaltplan, Sicherheitskurve und die strengen
Messnachweise bleiben unverändert. Die Abnahme umfasst historische
Ereignisabstände, wiederholte Einbrüche, Grenzüberschreitungen, Ausfall
bei eingeschaltetem Relais, Neustart und jahreszeitliche PV-Wechsel.

### Design und Grenzwerte

Die folgenden Werte sind Annahmen des Anzeigemodells. Der strenge
Netznachweis im Planner und die Freigaben verwenden sie nicht.

- Erst eine regulär ausgewertete Halbstunde mit mehr als 50 W
  Netzreserve erlaubt eine kurze Abweichung. Für jeden Abschnitt zählt
  die zuletzt gemessene Leistung bis zum nächsten Bericht. Innerhalb
  der letzten 1800 s dürfen insgesamt höchstens 30 s bei 40 bis 50 W
  Reserve liegen. Die Summe der Fehlbeträge gegenüber 50 W darf
  0,05 Wh nicht übersteigen. Das entspricht beispielsweise 18 s bei
  40 W. Höhere Werte gleichen die Fehlbeträge nicht aus. Während eines
  Einbruchs begrenzt die zuletzt belegte Lieferleistung gemeinsam mit
  aktueller AC-Aufnahme und gemessener Restentladung die Anrechnung.
  Ein kleiner Einbruch begründet selbst keinen neuen Netzbeleg.
  Endet die Unsicherheit während einer laufenden Berechnung, darf der
  wieder vollständige Netzbeleg eine bereits berechnete, höchstens
  gleich starke Stützung derselben Episode bestätigen. Das gilt auch
  in Gegenrichtung. Die Anzeige identifiziert dazu die eigene
  Überbrückung am konkreten Messobjekt. Eine andere Referenz ersetzt
  den Netzbeleg bei der Veröffentlichung weiterhin nicht.
- Meldet nur der AC-Zähler verspätet, darf nach regulärer Qualifikation
  die letzte Messung höchstens 65 s alt sein. Das deckt zwei
  30-s-Berichtsintervalle mit etwas Zeit für die Übermittlung ab. Im
  gleitenden Fenster dürfen höchstens 180 s fehlen. Die gesamte Zeit
  zwischen den beiden AC-Berichten entfällt aus der Mittelung. Für die
  Mittelwerte bleiben 1800 tatsächlich beobachtete Sekunden erforderlich.
  Beim Wiederanschluss dürfen sich AC-Leistung um höchstens 5 W und
  Spannung um höchstens 0,04 V geändert haben. Der SOC muss gleich sein.
  Eine explizite Meldung `unavailable` unterliegt weiterhin der gesonderten
  Zwei-Sekunden-Regel mit sofortigem Widerruf.
- Während der Überbrückung beendet eine Entladung über 4 W die
  Anrechnung sofort. Erreicht eine Entladung über 4 W bereits die
  gesamte bestätigte Stützleistung, wird auch außerhalb einer Lücke
  der angezeigte Verlauf sofort widerrufen. Kürzere Impulse bleiben
  in der zeitgewichteten Energiebilanz enthalten. Standby bis
  einschließlich 5 W, eine ungültige
  Messung, ein Quellenwechsel oder ein Spannungsveto sperren die
  Fortführung ebenfalls. Zeitgeber überwachen die Fristen. Die
  Überbrückung ändert weder eine Relaisanforderung noch die
  Spannungsgrenzen. Die vorhandene Wh-Bilanz einer PV-Übernahme und
  ihre getrennten Wiederanlaufbedingungen gelten unverändert.
- Nach bestätigter Netzbeobachtung dürfen Ladeimpulse über 15 W
  zusammen höchstens 30 s und 0,25 Wh tatsächliche Ladeenergie je
  1800 s erreichen. Bis zur Rückkehr auf höchstens 15 W bleibt die
  Schätzung widerrufen. Spannung, SOC und AC-Aufnahme müssen die
  gleichen Toleranzen wie bei der AC-Wiederkehr einhalten. Solche
  Fenster liefern keine neue Vergleichsmessung.
- `soc_outlook` meldet die Unsicherheit über `uncertain` und
  `uncertainty_reason` (`grid_dip`, `ac_gap` oder `charge_pulse`), auch solange die
  Unterbrechung noch im Fenster liegt. `grid_dip_seconds`,
  `grid_deficit_wh`, `ac_age_seconds` und `excluded_seconds` machen
  die Grenzen prüfbar. Die ununterbrochene Zeit `grid_seconds` bleibt
  unabhängig davon nachvollziehbar.

## Spezifikation

Die automatische AC-Freigabe verlangt vor und nach dem Schalten bestätigte Quellen und aktuellen SOC oberhalb der Wechselrichtergrenze. Widersprüche zwischen physischer Rückmeldung und Schalter entwerten eine Beobachtung. Die vorsichtige Speicherplanung bleibt unabhängig von der angezeigten Prognose. Die Anzeige soll die Restentladung bei aktiver Netzversorgung mit vorhandenen Messungen nachvollziehbar darstellen und die Qualität offenlegen. Ein Ausfall, unerwarteter Wechsel oder nicht plausibler Energiefluss beendet die Anrechnung.

PV-Zeitpunkte gelten pro physischem Zeitpunkt einmal, bei Widerspruch entfällt der betreffende Messpunkt. Echte Teilstunden und wiederholte lokale Stunden bleiben getrennt. Zeit bis zum Maximum bezeichnet die verstrichene Zeit bis zum ersten maximalen Endpunkt. Der Stundenwert des SOC-Sensors gilt für 60 verstrichene Minuten, bei kürzerem Horizont für dessen Ende. Die Herkunft geteilter Verbrauchswerte bleibt an ihre ursprüngliche Stunde gebunden. Urlaubsgrundlast gilt als statisch. Alter und Datenabdeckung bleiben sichtbar.

Kumulative Netzteilzähler dürfen keine bereits ersetzten Lücken buchen. Einheiten, Erhalt des Urlaubsmodus und Trennung zwischen echten Vorhersagen und nachträglicher Rekonstruktion sind verbindlich. Testlinks in Anforderungsdokumenten müssen auf die genannte Funktion verweisen.

## Design

Die Koordinatorgrenze normalisiert PV-Buckets mit festen Zeitzonenoffsets vor jeder Skalierung und ordnet die Herkunft anhand der originalen Stunden mit Offset zu. Fortlaufende Slotdauer ersetzt das Zählen der Slots. Die Anzeige interpoliert zwischen publizierten SOC-Endpunkten auf der UTC-Zeitachse. Der Kern entscheidet weiterhin auf seinen originalen Schaltintervallen. Ein lokaler Test verifiziert die Markdown-Verweise, ein Skript ermöglicht ihre Aktualisierung.

Die Schalt- und Lernpfade erhalten eigene Gegenproben für asynchrone Zustandswechsel, Rückmeldequalität, Statistiklücken und Quellenwechsel. Die bedingte Hauptprognose verwendet eine getrennte Beobachtung, einen eigenen Ergebnisweg und den unveränderten Schaltplan. Referenzfälle mit schwacher PV, Übergang, Sommer und Oktober sowie Zeitumstellung, überlagerte Lasten und ablaufende Telemetrie prüfen die Grenzen. Schätzungen geben keine Batterieentnahme frei.

## Hauptprognose und Auswertung

Nach 30 Minuten gültiger Beobachtung verwendet der SOC-Sensor die Prognose bei fortgesetzter vergleichbarer Versorgung als Hauptwert. Maßgeblich ist das physische Ende des letzten Planintervalls, auch bei Teilstunden und Zeitumstellung. Ein explizit früheres Gültigkeitsende bleibt wirksam. Die Prognose ist mit zunehmendem Abstand zum aktuellen Zeitpunkt unsicherer. Die Karte kennzeichnet das qualitativ. Seit 0.77.1 zeigt die Karte genau eine Prognoselinie. Bei gültiger Schätzung folgt sie dem erwarteten SOC bei fortgesetzter Versorgung, sonst dem vollständigen SOC-Verlauf des Sensors. Die Werte beim Ablesen und die barrierefreie Beschreibung beziehen sich auf dieselbe Linie. Die Sicherheitskurve und die Untergrenze des Wechselrichters bleiben intern für die Planung erhalten.

Bei 22 % SOC, 0 W Restentladung und gleichbleibender Versorgung ohne PV-Ladung bleibt der SOC auch nach 24 Stunden bei 22 %. Eine durch PV oder Netzteile ungedeckte Restlast senkt ihn entsprechend der entnommenen Energie. Erreicht der Speicher dabei seine Untergrenze, endet die Annahme. Der Schaltplan bestimmt weiterhin, welche Quellen und Lasten aktiv sind.

Die Nettoentladung und die durch Wirkungsgrad begrenzte AC-Aufnahme werden zeitgewichtet, am nativen Bedarf und der zulässigen Leistung gedeckelt und niemals als Ladeleistung gewertet. Eine ungeplante Quellenänderung, fehlende Aktualität, Netzausfall, anhaltend erhöhte Entladung oder eine zusätzliche geplante Last einschließlich Rückladung beendet die Übertragung. Für den strengen Netzbezugsnachweis zählen bereits laufende Geräte nicht zur verlässlichen Grundlast. Die Anschlussrechnung nutzt den erreichten SOC und den unveränderten Schaltplan. Netzaufnahme aus dem Lernprofil wird genau einmal berücksichtigt.

Die Projektion nutzt einen eigenen Eingang und Ausgang am Kern. Vor Veröffentlichung wird die Episode erneut geprüft. Die Felder `forecast[].soc`, der Stundenwert, Minimum und Maximum, Zeit bis zum Maximum, Stundenbilanz und Tageswerte beziehen sich auf dieselbe Kurve. `soc_expectation.basis` hat dabei den Wert `conditional`. Die Sicherheitskurve bleibt in `forecast[].safety_soc` verfügbar. Bei Widerruf werden die veröffentlichten Prognosewerte gemeinsam auf die Sicherheitsplanung zurückgesetzt. Bei der nächsten Planung ohne gültige Schätzung gilt die qualifizierte Betriebsprognose, sofern verfügbar, sonst die Sicherheitsplanung. Die gemessenen Tageszähler werden dabei nur einmal gebucht. Für die spätere Bewertung werden Vorhersagen für 1, 6, 12 und 24 Stunden mit realen Beobachtungen verglichen. Stabilität und Übergänge werden getrennt ausgewiesen. Weder ein simuliertes Jahresprofil noch wenige Wintertage beweisen die Genauigkeit für ein volles Jahr.

## Bedingte Versorgung bei wechselnder PV ab 0.77.4

Die Schätzung folgt dem erwarteten Solarertrag je Teilintervall. Solange
beide Netzteile eingeplant sind, der Wechselrichter aus bleibt und die
Lasten vergleichbar bleiben, kann der PV-Lader zeitweise die Versorgung
übernehmen. Das angezeigte Enddatum bezeichnet die Dauer dieser Annahme.
Der tatsächliche 48-V-Beitrag kann innerhalb dieser Zeit schwanken.

Nach Hausverbrauch und AC-Aufnahme des 24-V-Netzteils prüft das Modell,
ob der PV-Lader den gesamten nativen 48-V-Bedarf decken kann. Dabei gelten
Standbybedarf, Wirkungsgrad und Leistungsgrenze des Laders. In diesem Fall
liefert das 48-V-Netzteil rechnerisch nichts. Nur der verbleibende Überschuss
kann nach bereits gebuchter Einspeisung den Akku laden.

Bis zur ersten tatsächlichen PV-Ladung des Speichers gilt bei schwächerem
Solarertrag der aktuell gemessene, gegebenenfalls durch lokale Vergleichswerte
begrenzte 48-V-Beitrag. Die AC-Aufnahme des
Netzteils reduziert den verfügbaren Überschuss. Verbleibende PV kann
die gemessene Restlast am Akku mindern. Eine ungedeckte Restlast senkt
den SOC entsprechend der verstrichenen Zeit und dem Entladewirkungsgrad.
Für das Erreichen der Speicheruntergrenze zählt der bis dahin berechnete
Energieinhalt einschließlich vorheriger PV-Ladung.

## Anlauf mit Vergleichsmessung ab 0.77.8

Nach einem Neustart kann die Karte die Betriebsprognose bereits nach
zehn Minuten als vorläufig anzeigen. Dafür müssen beide Netzteile
bestätigt sein. Die Messwerte müssen seit Beginn der Beobachtung
lückenlos und stabil sein, der Netzbezug muss ausreichend Abstand
zum Sollwert haben. Zusätzlich muss eine bereits qualifizierte
PV-freie Messung aus den letzten 72 Stunden zu SOC, Spannung und
AC-Aufnahme passen. Der schwächste passende Nachweis begrenzt die
Leistung. Bei Verlust der Voraussetzungen entfällt diese vorläufige
Anrechnung. Ohne Referenz gilt die reguläre Wartezeit. Für neue
Vergleichsmessungen bleiben volle 30 Minuten erforderlich.

Die Dauer und die Messgrundlage werden auch vor Veröffentlichung
geprüft. Der verkürzte Anlauf gilt ausschließlich für die Anzeige.
Er verkürzt keine Wartezeit für das Schalten oder die Sicherheitsplanung.

## Kurze geplante PV-Übernahme

Eine einzelne geplante Unterbrechung der 48-V-Versorgung mit Rückkehr
beider Netzteile innerhalb von drei Stunden darf die Anzeige mit dem
Nachweis für eine einzelne Ladung überbrücken. Während der Abschaltung
liefert das jeweilige Netzteil 0 W. Läuft der 24-V-Zweig über den
DC/DC-Wandler, zählen dessen Leistungsgrenze und Verluste zum Bedarf am
48-V-Bus. PV deckt zuerst die Last. Den Rest trägt der Akku. Erst nach
Entnahme des gespeicherten Zuwachses kann die Stützung innerhalb der
belegten SOC-Klasse wieder einsetzen. Ist das 48-V-Relais beim Planstart
noch aus, rechnet die Anzeige in den ersten fünf Minuten ohne seinen
Beitrag. Beide Zeitgrenzen sind Modellannahmen und lösen keine Schaltung aus.

Während der gemessenen Entnahme des PV-Gewinns kann die Spannung bei
zunächst höherem oder bereits wieder gleich gerundetem SOC erhöht bleiben. Die Anzeige trennt diese Messungen
von der Zeit nach Verbrauch des Gewinns. Frühere und spätere Vetos
bleiben wirksam. Die Spannungsmessungen für die Steuerung bleiben
unverändert.

Für die letzte Stunde vor dem erwarteten Wechsel merkt sich die Anzeige
die qualifizierte Messung im Arbeitsspeicher. Ab dem Wechsel integriert sie
die an den Batterieklemmen gemessene Leistung mit Lade- und
Entladewirkungsgrad. So bleibt auch bei ganzzahligem BMS-SOC ein kleiner
Energiegewinn zwischen Neuplanungen erhalten. Ein Neustart verwirft diesen
Zwischenstand. Die reguläre Messung läuft weiter und ersetzt ihn, sobald
eine neue vollständige Beobachtung vorliegt.

Fehlende oder widersprüchliche Messungen, eine andere BMS-Koordinate,
ein voller Speicher, ein zweiter Ladehub sowie eine ausbleibende
Stützung nach Verbrauch des Energiegewinns beenden die Annahme. Der
Wechselrichter muss gesperrt bleiben. Die Steuerung übernimmt weder die
Zwischenbilanz noch den prognostizierten Beitrag als Leistungsnachweis.

Ab 0.77.8 kann die Spannungsregelung das 48-V-Netzteil länger
ausgeschaltet lassen als den 24-V-Zweig. Dafür muss der 24-V-Zweig
innerhalb der ersten drei Stunden nachweislich zurückkehren und der
Akku bereits gespeicherte Energie abgeben. Die Beobachtung endet dann
spätestens drei Stunden nach Beginn dieser Entladung. Eine Neuplanung
verschiebt diesen Zeitpunkt nicht. Ein erneuter Verlust des 24-V-Zweigs
beendet die Übertragung. Die 72-Stunden-Frist für den ursprünglichen
Nachweis gilt zusätzlich.

## Spannungsabhängige Stützung nach PV-Ladung

Sobald im Plan Energie aus PV im Akku gespeichert wurde, kann die
Batteriespannung oberhalb der Ausgangsspannung des Netzteils liegen.
Ein eingeschaltetes Relais allein belegt dann keine Lieferung. Die
Prognose deckt den nativen Bedarf zuerst direkt aus verfügbarer PV.
Für die verbleibende Last berücksichtigt sie das 48-V-Netzteil nur in
einem belegten Bereich. Andernfalls übernimmt der Akku die Restlast.
Sinkt der SOC später in einen belegten Bereich, kann die Stützung dort
wieder einsetzen. Das gilt auch nach weiteren Ladephasen. Eine reine
PV-Versorgung der Last ohne gespeicherte Energie löst diese Sperre
nicht aus.

### Energiebilanz nach einer Ladung ab 0.77.8

Die Anzeige verfolgt den gespeicherten Zuwachs in Wh über **eine**
zusammenhängende PV-Ladung. Die frühere Grenze einer halben SOC-Klasse
entfällt. Bei einem Wechsel des gerundeten SOC müssen die Messwerte zu
der an den Batterieklemmen ermittelten Energiebilanz passen. Die
Rundung beider SOC-Werte wird berücksichtigt. Bei einem 5-kWh-Akku
sind beispielsweise 40 Wh ein Zuwachs um 0,8 Prozentpunkte. Die Prognose
berücksichtigt die Entladeverluste. Erst wenn der Akku die gespeicherte
Energie wieder abgegeben hat, kann das Netzteil im restlichen
Zeitabschnitt übernehmen. Die Restlast vor Stützung muss mindestens 80 %
des nativen Bedarfs erreichen. Der gestützte Verlauf muss innerhalb
der gemessenen SOC-Klasse bleiben. Eine zweite Ladung oder ein
voller Akku beendet die Übertragung. Passende lokale Vergleiche
einschließlich eines Spannungsvetos haben immer Vorrang.

Außer beim vorläufigen Anlauf ist eine lückenlose, stabile halbe
Stunde mit passender Spannung und AC-Aufnahme erforderlich. Als Grundlage dienen gemessene Null-PV,
astronomische Dunkelheit oder ein passender PV-freier Vergleich. Fehlt
ein konfigurierter PV-Zähler, ist für die Anzeige auch eine Schätzung
nach Ende der bürgerlichen Dämmerung möglich. Dafür muss die Sonne im
ganzen Fenster mindestens 6° unter dem korrigierten Horizont stehen,
der Netzbezug durchgehend ausreichend Abstand zum Sollwert haben und
jede AC-Messung mit Wirkungsgrad die native Last decken. Diese Annahme
fließt weder ins Lernen noch in die Steuerung ein.

Die Rückkehr gilt längstens 72 Stunden ab dem ältesten Beleg. Die
Anzeige prüft die Messgrundlage beim Veröffentlichen erneut. Ändert
sich die Grundlage, kann die Schätzung vorzeitig entfallen. Es gibt
keine feste Zuordnung zwischen Spannung und SOC.

### Historische Vergleichsbereiche

Die Prognose vergleicht natürliche Batteriespannungen unter Last bei
bestätigtem AUS mit der beobachteten Versorgung bei EIN. Sie prüft
getrennt nach SOC und ungestützter Entladeleistung, ob die Messungen
zur aktuellen BMS-Kalibrierung passen. Am Ende des betrachteten
Teilintervalls haben Belege aus 24 Stunden Vorrang. Bei unzureichenden
Daten kommen 48 und höchstens 72 Stunden infrage. Das Alter läuft in
der Prognose weiter. Bloße Nähe zu einem früheren SOC oder zu einer
konfigurierten Relaisschwelle genügt nicht.

Für eine positive Anrechnung rundet der Manager die SOC-Anzeige auf ganze
Prozentpunkte. Er verlangt im gleichen Bereich mindestens drei stabile
AUS-Messungen über mindestens zehn Minuten und zwei voneinander getrennte,
vollständig qualifizierte EIN-Halbstunden. Die Entladeleistung bei AUS
muss innerhalb von 20 % des nativen Bedarfs liegen. Für die spätere
Anrechnung muss der aus der PV-Bilanz verbleibende Bedarf auch zu den
einzelnen Lastmessungen passen.

Die zulässige Spannungsspanne innerhalb jeder Gruppe beträgt 0,10 V.
Der höchste AUS-Wert darf den niedrigsten EIN-Wert um höchstens 0,04 V
übersteigen. Bei mehr als 5 W Unterschied zwischen den abgeleiteten
Lieferleistungen fällt der Vergleich aus. Der Manager verwendet die
kleinste passende Leistung. Diese Toleranzen sind Modellannahmen.
Sie beschreiben keine feste Kennlinie des Akkus. Belegen bereits die
AUS-Messungen eine zu hohe Spannung, kann der Manager die Stützung
auch ohne geeignete EIN-Messung ausschließen.

Für das Alter einer EIN-Halbstunde zählt die älteste dazu verwendete
Messung. Bei den AUS-Messungen zieht der Manager vom Erfassungszeitpunkt
vorsorglich die maximal zulässigen 30 Sekunden Messalter ab. Nach einer
BMS-Neukalibrierung beginnt das neue Messfenster erst, wenn der Manager
den SOC wieder stabil verfolgen kann.

Der lokale Speicher enthält höchstens 144 zusammengefasste EIN-Halbstunden.
Ein Wechsel der Messkonfiguration oder der BMS-Kalibrierung entwertet
die früheren Vergleiche. Nach einem Neustart braucht die reguläre Schätzung erneut 30 gültige
Minuten. Für den vorläufigen Anlauf gelten die oben genannten Bedingungen.

Die prognostizierte Lieferung bleibt auf die aktuelle und die im jeweiligen
Bereich belegte Leistung begrenzt. Liegt die beobachtete Spannung über der
Netzteil-Ausgangsspannung, entfällt dort die Anrechnung. Diese Grenzen
betreffen ausschließlich die bedingte SOC-Anzeige. Die Spannungsregelung
der Relais mit ihrer eigenen Lernhistorie und die Sicherheitsplanung
bleiben unverändert.

Diese Quellenwahl ist eine Modellannahme. Ein geänderter Schaltplan,
ein abgelaufenes Messfenster oder ein tatsächlicher Widerruf der Messbasis
beenden die Anrechnung. Die Schätzung verändert weder die Schaltbefehle noch
die Sicherheitsplanung. Die Regeln gelten in allen Monaten.

## Eine Betriebsprognose bei wechselndem Netzbezug ab 0.77.5

Die aktive SOC-Prognose erfasst Batterieleistung und AC-Aufnahme getrennt
von der Dauer des ausreichenden Netzbezugs. Ein Netzbezug von höchstens
50 W über dem nichtnegativen Sollwert beendet den Netzbeleg. Er löscht
die gültige Beobachtungszeit nicht. Bei der nächsten Planung prüft der
Manager, welche Quelle die Schätzung trägt. Direkte DC-Messung hat Vorrang.

- Bei durchgehend ausreichendem Netzbezug gilt die bisherige Schätzung.
- Andernfalls braucht die Prognose über das Messfenster einen belegten
  PV-Leistungswert von 0 W oder bei fehlendem PV-Zähler nachgewiesene
  Dunkelheit. Alternativ begrenzt eine passende, höchstens 72 Stunden alte
  Messung ohne PV-Stützung die übertragbare Leistung. SOC-Bereich,
  Spannung und AC-Aufnahme müssen zusammenpassen. Die kleinste passende
  Leistung begrenzt den Beitrag. Der Vergleich endet spätestens mit Ablauf
  der verwendeten Daten. Bei höchstens 5 W AC setzt dieser Nachweis aus.
- Bei unklarer Zuordnung entfällt die Anrechnung. Bereits zurückliegende
  PV-Ladung lässt sich dadurch nicht als künftige Netzteilleistung verbuchen.
  Das gilt auch bei eingeschaltetem Relais. Die gemessene Ladeleistung wird
  nicht als dauerhafte Ladung fortgeschrieben.

Das Messfenster zählt nur tatsächlich abgedeckte Sekunden. Meldet der
AC-Zähler kurzzeitig `unavailable`, endet die publizierte Schätzung sofort.
Nur bei übereinstimmenden frischen Werten und unveränderter Versorgung
kann das Beobachtungsfenster anschließend weiterlaufen. Die Unterbrechung
darf höchstens zwei Sekunden dauern, insgesamt höchstens fünf Sekunden im
Fenster. Auch die Zeit seit der letzten gültigen AC-Meldung bis zur Rückkehr
wird aus der Integration entfernt. Die Altersgrenzen bleiben wirksam.
Unterbrochene Zeiträume liefern keine neuen Vergleichswerte.

Beim Update entfallen ältere EIN-Vergleichswerte ohne Herkunftsnachweis.
Die bisherige Schalthistorie und die Spannungsregelung bleiben erhalten.
`soc_outlook` enthält die Messzeiten, die Grundlage und bei Messabbrüchen
den betroffenen Kanal. Der Recorder erhält mit `outlook_status` nur die
kompakte Auswahl und den letzten Abbruch. Die vollständige Kurve bleibt
außerhalb des Recorders.

**Beispiel für die Schaltentscheidung.** Deckt das 48-V-Netzteil die
35 W Grundlast bei 18 % SOC, kann die Anzeige ohne weitere Entladung bei
18 % bleiben. Der Planer muss eine zusätzliche Speicherladung oder die
Freigabe des Wechselrichters weiterhin aus dem zulässigen Energiebudget
begründen. Auch bei einer vorübergehenden Messlücke schaltet die
Anzeigeberechnung keine der beiden Versorgungen um.

## Betrieb und Messgrenzen

Die Konfiguration benötigt die beiden Netzteilschalter, den DC/DC-Schalter, das Entladelimit, eine aktive Spannungssteuerung, SOC, Klemmenspannung, Batterieleistung, 48-V-AC-Leistung, Netzbezug und Netzsollwert. Ein konfigurierter DC-Ausgangszähler hat Vorrang. Die Gültigkeit eines strengen Messnachweises wird durch die Hochrechnung nicht verlängert. Für den Nachweis allein über Netzbezug muss die gemessene Leistung den nichtnegativen Sollwert durchgehend um mehr als 50 W übersteigen. Die Prüfung der oberen PV-Prognose und der künftigen Netzreserve gilt weiterhin für den strengen Netzbezugsnachweis.

Für die Messgrundlage werden höchstens 30 Sekunden alte Meldungen verwendet, beim Netzsollwert höchstens 65 Sekunden. Entladungen über 4 W dürfen maximal 30 Sekunden am Stück und zusammen 0,25 Wh oberhalb der 4-W-Linie je halbe Stunde erreichen. Der Beitrag ist höchstens die kleinste der drei Leistungen aus nativem Bedarf abzüglich gemessener Entladung, Eingangsleistung mal Wirkungsgrad und Hardwaregrenze. Das Verfahren ist eine bedingte Schätzung ohne garantierte Jahresgenauigkeit.

Seit 0.77.3 setzt die bedingte Schätzung eine Ladeanzeige bis einschließlich
+15 W im betreffenden Teilintervall mit 0 W Entnahme an. Entladungsimpulse
anderer Teilintervalle gehen vollständig in die zeitgewichtete Entnahme ein.
Ein Messwert über +15 W beendet die Episode sofort. Die Auswertung der
tatsächlichen Batterieenergie verwendet weiterhin die vorzeichenrichtigen Werte.

Für die Plausibilitätsprüfung darf die modellierte Ausgangsleistung
(zeitgewichtete AC-Aufnahme mal Wirkungsgrad) die Hardwaregrenze um
5 % der Nennleistung überschreiten. Das Band beträgt mindestens 1 W und
höchstens 3 W. Die Lade- und Leistungsschwellen sind Modellannahmen für diese
bedingte Schätzung. Beispielsweise ergeben gemessene 66,5 W AC bei einem
Wirkungsgrad von 0,89 rechnerisch 59,185 W Ausgangsleistung. Bei einer
Hardwaregrenze von 56,994 W liegt die Differenz von 2,191 W innerhalb des
Bands von rund 2,85 W. Für die Projektion selbst gilt die Hardwaregrenze
weiterhin. Bei 35 W nativem Bedarf und 0 W Restentladung bleibt der SOC nach
einem vollständigen qualifizierten Messfenster von 30 Minuten für die Dauer
vergleichbarer Versorgung ohne PV-Ladung konstant.

Das Attribut `outlook_validation` enthält je Horizont offene und abgeschlossene Vergleiche. `stable` bezeichnet durchgängige Messphasen, `transition` einen Phasenwechsel und `missing` eine unterbrochene Energieerfassung. `mae_pp` und `guard_mae_pp` sind die mittleren absoluten Abweichungen zur BMS-Anzeige in Prozentpunkten. `bias_pp` und `over_fraction` zeigen Richtung und Anteil der Überschätzungen. `mae_wh` vergleicht die aus der SOC-Kurve abgeleitete Speicheränderung mit der integrierten Batterieleistung unter Berücksichtigung der Wirkungsgrade. Nur vor dem Ziel erfasste Vorhersagen zählen. Zeitpunkte zwischen Kurvenpunkten werden interpoliert. Neustarts schließen offene Vergleiche als unterbrochen ab.
