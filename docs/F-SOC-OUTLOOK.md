# SOC, Quellen und Prognosequalität ab 0.76.0

## Spezifikation

Die automatische AC-Freigabe verlangt vor und nach dem Schalten bestätigte Quellen und aktuellen SOC oberhalb der Wechselrichtergrenze. Widersprüche zwischen physischer Rückmeldung und Schalter entwerten eine Beobachtung. Die vorsichtige Speicherplanung bleibt unabhängig von der zusätzlichen Schätzung. Die Anzeige soll die Restentladung bei aktiver Netzversorgung mit vorhandenen Messungen nachvollziehbar darstellen und die Qualität offenlegen. Ein Ausfall, Wechsel oder nicht plausibler Energiefluss beendet die Anrechnung.

PV-Zeitpunkte gelten pro physischem Zeitpunkt einmal, bei Widerspruch entfällt der betreffende Messpunkt. Echte Teilstunden und wiederholte lokale Stunden bleiben getrennt. Zeit bis zum Maximum bezeichnet die verstrichene Zeit bis zum ersten maximalen Endpunkt. Der Stundenwert des SOC-Sensors gilt für 60 verstrichene Minuten, bei kürzerem Horizont für dessen Ende. Die Herkunft geteilter Verbrauchswerte bleibt an ihre ursprüngliche Stunde gebunden. Urlaubsgrundlast gilt als statisch. Alter und Datenabdeckung bleiben sichtbar.

Kumulative Netzteilzähler dürfen keine bereits ersetzten Lücken buchen. Einheiten, Erhalt des Urlaubsmodus und Trennung zwischen echten Vorhersagen und nachträglicher Rekonstruktion sind verbindlich. Testlinks in Anforderungsdokumenten müssen auf die genannte Funktion verweisen.

## Design

Die Koordinatorgrenze normalisiert PV-Buckets mit festen Zeitzonenoffsets vor jeder Skalierung und ordnet die Herkunft anhand der originalen Stunden mit Offset zu. Fortlaufende Slotdauer ersetzt das Zählen der Slots. Die Anzeige interpoliert zwischen publizierten SOC-Endpunkten auf der UTC-Zeitachse. Der Kern entscheidet weiterhin auf seinen originalen Schaltintervallen. Ein lokaler Test verifiziert die Markdown-Verweise, ein Skript ermöglicht ihre Aktualisierung.

Die Schalt- und Lernpfade erhalten eigene Gegenproben für asynchrone Zustandswechsel, Rückmeldequalität, Statistiklücken und Quellenwechsel. Die zusätzliche Erwartung verwendet eine getrennte Beobachtung, einen eigenen Ergebnisweg und den unveränderten Schaltplan. Referenzfälle mit schwacher PV, Übergang, Sommer und Oktober sowie Zeitumstellung, überlagerte Lasten und ablaufende Telemetrie prüfen die Grenzen. Schätzungen geben keine Batterieentnahme frei.

## Schätzspur und Auswertung

Nach 30 Minuten kontinuierlicher Beobachtung darf die Karte ein bedingtes Szenario für bis zu 24 Stunden zeigen. Die Annahme ist eine fortgesetzte vergleichbare Versorgung. Reale Messnachweise bleiben vorrangig. Die Nettoentladung und die durch Wirkungsgrad begrenzte AC-Aufnahme werden zeitgewichtet, am nativen Bedarf und der zulässigen Leistung gedeckelt und niemals als Ladeleistung gewertet. Eine Quellenänderung, fehlende Aktualität, Netzausfall, anhaltend erhöhte Entladung, PV-Überschuss oder eine zusätzliche geplante Last einschließlich Rückladung beendet die Übertragung. Bereits laufende Geräte zählen bei der Prüfung der verbleibenden Netzlast nicht zur verlässlichen Grundlast. Die Anschlussrechnung nutzt den erreichten SOC und den unveränderten Schaltplan. Netzaufnahme aus dem Lernprofil wird genau einmal berücksichtigt.

Die Projektion nutzt einen eigenen Eingang und Ausgang am Kern. Vor Veröffentlichung wird die Episode erneut geprüft. Bei zweifelhafter Messlage bleibt die bestehende Anzeige erhalten. Für die spätere Bewertung werden Vorhersagen für 1, 6, 12 und 24 Stunden mit realen Beobachtungen verglichen. Stabilität und Übergänge werden getrennt ausgewiesen. Weder ein simuliertes Jahresprofil noch wenige Wintertage beweisen die Genauigkeit für ein volles Jahr.

## Betrieb und Messgrenzen

Die Konfiguration benötigt die beiden Netzteilschalter, den DC/DC-Schalter, das Entladelimit, eine aktive Spannungssteuerung, SOC, Klemmenspannung, Batterieleistung, 48-V-AC-Leistung, Netzbezug und Netzsollwert. Ein konfigurierter DC-Ausgangszähler hat Vorrang. Bleibt die qualifizierte Nettoentladung nur kurz übertragbar, kann die längere bedingte Kurve daneben stehen. Die am Netz gemessene Leistung muss den nichtnegativen Sollwert um mehr als 50 W übersteigen. Für künftige Stunden beendet bereits eine obere PV-Prognose, die die AC-Grundlast bis auf den Sollwert decken könnte, die Anrechnung.

Für das experimentelle Fenster werden höchstens 30 Sekunden alte Meldungen verwendet, beim Netzsollwert höchstens 65 Sekunden. Entladungen über 4 W dürfen maximal 30 Sekunden am Stück und zusammen 0,25 Wh oberhalb der 4-W-Linie je halbe Stunde erreichen. Der Beitrag ist höchstens die kleinste der drei Leistungen aus nativem Bedarf abzüglich gemessener Entladung, Eingangsleistung mal Wirkungsgrad und Hardwaregrenze. Das Verfahren ist eine bedingte Schätzung ohne garantierte Jahresgenauigkeit.

Das Attribut `outlook_validation` enthält je Horizont offene und abgeschlossene Vergleiche. `stable` bezeichnet durchgängige Messphasen, `transition` einen Phasenwechsel und `missing` eine unterbrochene Energieerfassung. `mae_pp` und `guard_mae_pp` sind die mittleren absoluten Abweichungen zur BMS-Anzeige in Prozentpunkten. `bias_pp` und `over_fraction` zeigen Richtung und Anteil der Überschätzungen. `mae_wh` vergleicht die aus der SOC-Kurve abgeleitete Speicheränderung mit der integrierten Batterieleistung unter Berücksichtigung der Wirkungsgrade. Nur vor dem Ziel erfasste Vorhersagen zählen. Zeitpunkte zwischen Kurvenpunkten werden interpoliert. Neustarts schließen offene Vergleiche als unterbrochen ab.
