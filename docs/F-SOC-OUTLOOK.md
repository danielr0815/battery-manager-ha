# SOC, Quellen und Prognosequalität ab 0.77.0

## Spezifikation

Die automatische AC-Freigabe verlangt vor und nach dem Schalten bestätigte Quellen und aktuellen SOC oberhalb der Wechselrichtergrenze. Widersprüche zwischen physischer Rückmeldung und Schalter entwerten eine Beobachtung. Die vorsichtige Speicherplanung bleibt unabhängig von der angezeigten Prognose. Die Anzeige soll die Restentladung bei aktiver Netzversorgung mit vorhandenen Messungen nachvollziehbar darstellen und die Qualität offenlegen. Ein Ausfall, Wechsel oder nicht plausibler Energiefluss beendet die Anrechnung.

PV-Zeitpunkte gelten pro physischem Zeitpunkt einmal, bei Widerspruch entfällt der betreffende Messpunkt. Echte Teilstunden und wiederholte lokale Stunden bleiben getrennt. Zeit bis zum Maximum bezeichnet die verstrichene Zeit bis zum ersten maximalen Endpunkt. Der Stundenwert des SOC-Sensors gilt für 60 verstrichene Minuten, bei kürzerem Horizont für dessen Ende. Die Herkunft geteilter Verbrauchswerte bleibt an ihre ursprüngliche Stunde gebunden. Urlaubsgrundlast gilt als statisch. Alter und Datenabdeckung bleiben sichtbar.

Kumulative Netzteilzähler dürfen keine bereits ersetzten Lücken buchen. Einheiten, Erhalt des Urlaubsmodus und Trennung zwischen echten Vorhersagen und nachträglicher Rekonstruktion sind verbindlich. Testlinks in Anforderungsdokumenten müssen auf die genannte Funktion verweisen.

## Design

Die Koordinatorgrenze normalisiert PV-Buckets mit festen Zeitzonenoffsets vor jeder Skalierung und ordnet die Herkunft anhand der originalen Stunden mit Offset zu. Fortlaufende Slotdauer ersetzt das Zählen der Slots. Die Anzeige interpoliert zwischen publizierten SOC-Endpunkten auf der UTC-Zeitachse. Der Kern entscheidet weiterhin auf seinen originalen Schaltintervallen. Ein lokaler Test verifiziert die Markdown-Verweise, ein Skript ermöglicht ihre Aktualisierung.

Die Schalt- und Lernpfade erhalten eigene Gegenproben für asynchrone Zustandswechsel, Rückmeldequalität, Statistiklücken und Quellenwechsel. Die bedingte Hauptprognose verwendet eine getrennte Beobachtung, einen eigenen Ergebnisweg und den unveränderten Schaltplan. Referenzfälle mit schwacher PV, Übergang, Sommer und Oktober sowie Zeitumstellung, überlagerte Lasten und ablaufende Telemetrie prüfen die Grenzen. Schätzungen geben keine Batterieentnahme frei.

## Hauptprognose und Auswertung

Nach 30 Minuten kontinuierlicher Beobachtung verwendet der SOC-Sensor die Prognose bei fortgesetzter vergleichbarer Versorgung als Hauptwert. Maßgeblich ist das physische Ende des letzten Planintervalls, auch bei Teilstunden und Zeitumstellung. Ein explizit früheres Gültigkeitsende bleibt wirksam. Die Prognose ist mit zunehmendem Abstand zum aktuellen Zeitpunkt unsicherer. Die Karte kennzeichnet das qualitativ. Seit 0.77.1 zeigt die Karte genau eine Prognoselinie. Bei gültiger Schätzung folgt sie dem erwarteten SOC bei fortgesetzter Versorgung, sonst dem vollständigen SOC-Verlauf des Sensors. Die Werte beim Ablesen und die barrierefreie Beschreibung beziehen sich auf dieselbe Linie. Die Sicherheitskurve und die Untergrenze des Wechselrichters bleiben intern für die Planung erhalten.

Bei 22 % SOC, 0 W Restentladung und gleichbleibender Versorgung bleibt der SOC auch nach 24 Stunden bei 22 %. Bei messbarer Restentladung sinkt er entsprechend der entnommenen Energie. Die Annahme endet spätestens am Speicherboden. Der Schaltplan bestimmt weiterhin, welche Quellen und Lasten aktiv sind.

Die Nettoentladung und die durch Wirkungsgrad begrenzte AC-Aufnahme werden zeitgewichtet, am nativen Bedarf und der zulässigen Leistung gedeckelt und niemals als Ladeleistung gewertet. Eine Quellenänderung, fehlende Aktualität, Netzausfall, anhaltend erhöhte Entladung, PV-Überschuss oder eine zusätzliche geplante Last einschließlich Rückladung beendet die Übertragung. Bereits laufende Geräte zählen bei der Prüfung der verbleibenden Netzlast nicht zur verlässlichen Grundlast. Die Anschlussrechnung nutzt den erreichten SOC und den unveränderten Schaltplan. Netzaufnahme aus dem Lernprofil wird genau einmal berücksichtigt.

Die Projektion nutzt einen eigenen Eingang und Ausgang am Kern. Vor Veröffentlichung wird die Episode erneut geprüft. Die Felder `forecast[].soc`, der Stundenwert, Minimum und Maximum, Zeit bis zum Maximum, Stundenbilanz und Tageswerte beziehen sich auf dieselbe Kurve. `soc_expectation.basis` hat dabei den Wert `conditional`. Die Sicherheitskurve bleibt in `forecast[].safety_soc` verfügbar. Bei Widerruf werden die veröffentlichten Prognosewerte gemeinsam auf die Sicherheitsplanung zurückgesetzt. Bei der nächsten Planung ohne gültige Schätzung gilt die qualifizierte Betriebsprognose, sofern verfügbar, sonst die Sicherheitsplanung. Die gemessenen Tageszähler werden dabei nur einmal gebucht. Für die spätere Bewertung werden Vorhersagen für 1, 6, 12 und 24 Stunden mit realen Beobachtungen verglichen. Stabilität und Übergänge werden getrennt ausgewiesen. Weder ein simuliertes Jahresprofil noch wenige Wintertage beweisen die Genauigkeit für ein volles Jahr.

## Betrieb und Messgrenzen

Die Konfiguration benötigt die beiden Netzteilschalter, den DC/DC-Schalter, das Entladelimit, eine aktive Spannungssteuerung, SOC, Klemmenspannung, Batterieleistung, 48-V-AC-Leistung, Netzbezug und Netzsollwert. Ein konfigurierter DC-Ausgangszähler hat Vorrang. Die Gültigkeit eines strengen Messnachweises wird durch die Hochrechnung nicht verlängert. Die am Netz gemessene Leistung muss den nichtnegativen Sollwert um mehr als 50 W übersteigen. Für künftige Stunden beendet bereits eine obere PV-Prognose, die die AC-Grundlast bis auf den Sollwert decken könnte, die Anrechnung.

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
vergleichbarer Versorgung konstant.

Das Attribut `outlook_validation` enthält je Horizont offene und abgeschlossene Vergleiche. `stable` bezeichnet durchgängige Messphasen, `transition` einen Phasenwechsel und `missing` eine unterbrochene Energieerfassung. `mae_pp` und `guard_mae_pp` sind die mittleren absoluten Abweichungen zur BMS-Anzeige in Prozentpunkten. `bias_pp` und `over_fraction` zeigen Richtung und Anteil der Überschätzungen. `mae_wh` vergleicht die aus der SOC-Kurve abgeleitete Speicheränderung mit der integrierten Batterieleistung unter Berücksichtigung der Wirkungsgrade. Nur vor dem Ziel erfasste Vorhersagen zählen. Zeitpunkte zwischen Kurvenpunkten werden interpoliert. Neustarts schließen offene Vergleiche als unterbrochen ab.
