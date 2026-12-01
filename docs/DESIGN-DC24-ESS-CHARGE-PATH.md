# Design für den ESS-Ladepfadnachweis der 24-V-Stabilisierung

Grundlage sind [BM-ENER-337 bis 343](F-DC24-LIVE-STABILITY.md#ladepfad-bei-einphasigem-ac-gekoppeltem-ess).
Der Nachweis ist eine ausdrücklich wählbare Anlagenoption. Die bestehende
24-V-Option für Netzleistung erwartet in diesem Modus den saldierten Zähler.
AC-In und AC-Out stammen aus den vorhandenen Live-AC-Zuordnungen und der
tatsächliche Sollwert aus der bestehenden ESS-Zuordnung für die SOC-Auswertung.
Der zuvor separat zugeordnete PV- und Batterie-Leistungswert bleibt erforderlich.
Für die Anlage sind diese Werte AC-In L1 und AC-Out L1 des MultiPlus, der
tatsächliche Victron-Netzsollwert und `sensor.system_grid_total_power`.
Ein Sollwert-Helfer vor einer Automation ist als Sollwertnachweis ungeeignet.

Der Messwertcache übernimmt auch AC-In, AC-Out und den Sollwert in
Ereignisreihenfolge. Der Sollwert ist in Watt zuzuordnen. Das echte
Victron-Number-Objekt darf auch ohne Einheit verwendet werden, da es Watt
in seiner unveränderten Modbus-Skalierung liefert. Für den Nachweis zählen
höchstens 60 Sekunden alte Messwerte. Bei möglicher unabhängiger positiver
Sollwertübersteuerung ist zusätzlich der wirksame Übersteuerungswert
zuzuordnen. Während der Überlappung wird
derselbe Nachweis geprüft. Ungültige Evidenz entzieht die bestehende
Freigabe. Der saldierte positive Bezug wird weiterhin von der Reserve
abgezogen. Ein Bezug an AC-In wird unabhängig vom Netzsaldo gesperrt.
Die Differenz AC-In minus AC-Out muss aufnahmepositiv sein.

Bei konfiguriertem 48-V-Netzteil ist eine ausdrücklich zugeordnete
unabhängige Statusentität oder KNX-Statusadresse mit Absender erforderlich.
Ein separater KNX-Listener liefert diesen Nur-Lese-Nachweis. Die
48-V-Rückmeldung wird nicht als 24-V-Aktorrückmeldung und nicht als Ersatz
für die vorhandene Bestätigung der 48-V-Steuerung verwendet. Ausstehende
oder widersprechende 48-V-Aufträge sperren die PV-Freigabe. In der
Auswertung darf der unabhängige AUS-Bericht zeitlich weder vor dem letzten
bestätigten Aktorwechsel noch vor einem danach gesendeten AUS-Auftrag liegen.
Ein Stromausfall oder Verbindungsverlust erfordert wieder aktuelle Evidenz. In der
untersuchten Anlage lieferte MDT `1.1.14` den Status `2/1/2` etwa alle
zehn Minuten und bei Flankenwechseln. Die Rückmeldung gilt höchstens
15 Minuten und wird bei Verbindungsverlust verworfen. Der Statusnachweis
verändert keine Quelle und sendet
kein Telegramm.

Zuordnungswechsel werden in der Bindung der wiederherstellbaren
Mindestlaufzeit berücksichtigt. Bestehende Anlagen bleiben beim bisherigen
Modus. Das Design führt keinen neuen Schaltpfad ein. Die Mindestlaufzeit,
der Schutzvorrang und die qualifizierte 24-V-Umschaltfolge liegen weiterhin
vor beziehungsweise hinter der wirtschaftlichen PV-Freigabe.

Die Tests kombinieren PV-Ladung bei negativem AC-In mit einem kleinen
positiven Netzsaldo, Gegenfluss mit positivem AC-In bei Netto-Null,
Netzladesollwert, fehlende Daten, echten 48-V-Status und Schutzvorrang.
Die archivierten Messwerte vom 1. Dezember dienen als Gegenprobe.
