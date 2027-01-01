# Battery Manager in der Seitenleiste ab 0.87.0

## Spezifikation und Abnahme

Der Betreiber öffnet die Anlage aus dem HA-Menü oder tippt auf eine der fünf
Karten. Ohne YAML-Änderung führt die kompakte Karte zur passenden Detailansicht.
Im Karteneditor und in YAML stellt `view: full` die bisherige Ansicht wieder her.
Die Vorgaben für die ausführlichen Karten einschließlich Betriebsqualität und
Ladeformular gelten dort weiter. Die Kompaktansicht zeigt Kennwerte, akute
Hinweise und einen Link. Die Einrichtung erfolgt über den HA-Integrationsdialog.

Die Übersicht zeigt aktuelle, belegte Energieflüsse, Speicher, nächste Aktionen,
Prognose und Tagesbilanz. Eine unbekannte Messung bleibt unbekannt. Die Planung
verbindet SoC, Verbrauch, PV, Preise und Schaltspuren über den ausgewählten
Zeitpunkt. Entscheidungen und tatsächliche Gerätemeldungen sind unterscheidbar.
Ein fehlender Plan darf weder die konfigurierten Geräte noch laufende
Netzladungen verbergen. Nur die effektive Konfiguration und die Leserechte
bestimmen die verfügbaren Bereiche.

Bei einer Kaskade kann der Betreiber etwa B2 über B1 laden. Er prüft Pfad,
Messalter, Ziel, Zeitfenster und Kosten, bevor er den Auftrag bestätigt.
B1 ist dadurch kein zweites Ladeziel. Das Formular erhält Entwürfe bei
Live-Updates. Bei fehlgeschlagener Bestätigung bleibt das Problem sichtbar.
Bedienung folgt den bestehenden HA-Rechten. Netzladung samt Vorschau bleibt
Administratoren vorbehalten. Betrieb bündelt Urlaub, Automatik, Lernen,
Historie, Diagnose und Wartung. Ein Dienstaufruf belegt keine physische Wirkung.

Die Abnahme umfasst DE und EN, helle und dunkle Themes, Tastatur und Touch,
320 bis 1920 Pixel, 200 % Zoom, ein oder viele Geräte, Namensgleichheit,
geänderte Entitäts-IDs, entfernte Ziele, Neustart und Rollenwechsel. Der
Eintrag muss nach Reload genau einmal vorhanden sein. Ein belegter Pfad
darf weder überschrieben noch beim Entladen entfernt werden.

### Korrekturen ab 0.87.1

Die [Bedienhinweise](BATTERY_MANAGER_GUIDE.md#was-die-bilanz-zeigt)
beschreiben die Messgrenzen. Bei gleicher Planung öffnen Kompaktkarte
und Planungsseite denselben Zeitausschnitt. Eine Intervallgrenze mit
Mikrosekunden bleibt bei der Auswahl und Summierung erhalten. Auch ein
gebrochenes Ende am ersten oder zweiten Kalendertag muss terminieren.

Bei 9,6 Wh Netzteilabgabe und 89 % Wirkungsgrad ergibt das Modell rund
10,8 Wh Aufnahme. Ein korrigierter Verbrauch von 7,2 Wh bei 0 Wh Bezug
und 0 Wh Einspeisung lässt beide Netzwerte auf null. Die Differenz von
rund 3,6 Wh beweist weder Netzeinspeisung noch Ladung. Ein höherer
Verbrauch kann vorhandene Einspeisung mindern. Die Prüfung umfasst auch
getrennte Import- und Exportanteile innerhalb derselben Stunde.

Die Anzeige trennt ein inaktives Ladegerät von einem offenen Schaltauftrag.
Gespeicherte Abweichungen sind keine aktuellen Leistungsmesswerte.
Fehlende Rückmeldungen während eines laufenden Programms und eine
ausgesetzte Beobachtung bleiben auch ohne Startempfehlungen sichtbar.

### Gerätebedienung ab 0.91.0

Der Betreiber übernimmt die Last dauerhaft über den bestehenden BM-Kontrollschalter.
Auch bei gemeinsam genutzten Schaltern (`shared`) ist die Übernahme möglich.
Dieser Modus regelt den Umgang mit externen Schaltvorgängen. Tatsächliche
Mehrfachzuordnungen im Battery Manager sperren die Bedienung weiterhin.
Eine Übernahme ist kein Schaltbefehl an die Steckdose. Das Panel prüft aktive
Aufträge und Rückstellungen vor der Übergabe. Nach der Übergabe kann der Betreiber
gezielt Eingang oder AC-Ausgang schalten. Beim AC-Ausgang kann er die Gegenrichtung
sofort anfordern. Eine frische Rückmeldung bestätigt den Schaltzustand bereits,
während die Geräteintegration weitere Messwerte abfragt. Der Gegenbefehl
wartet auf das Ende des vorherigen Dienstaufrufs. Bei ausbleibender Bestätigung
den Zustand am Gerät prüfen. Es gibt keine automatische Wiederholung. Eine verspätete
Rückmeldung zum aktuellen Ziel beendet den Zeithinweis. Die fehlende Freigabe
für die automatische Planung ist im manuellen Modus kein Geräteausfall.
Er bestätigt vor einer Trennung bei
eingeschaltetem Ausgang das Risiko eines Versorgungswechsels. Unbekannte
Ausgangsrückmeldung, Rechteverlust oder konkurrierender Zugriff sperren den Befehl.
Eine erneute Freigabe erfordert einen bewussten Wechsel in die Automatik.
Ladehelfer und Laderückmeldung dienen nur der Anzeige. Ladeaufträge bleiben
administratorpflichtig. Der Abbruch eines bestehenden Auftrags bleibt möglich.
Die Programmauswahl ist auf die konfigurierten Optionen bei Stillstand begrenzt.

### Bedienung und Prognose ab 0.88.0

Die Oberfläche verwendet den [Tagesvergleich und die Messgrenzen](BATTERY_MANAGER_GUIDE.md#was-die-bilanz-zeigt)
in Übersicht und Planung. Die Testfälle unterscheiden den doppelten
Herbststundenwert, unvollständige Zeitabdeckung, fehlende Zähler und eine
veraltete Tageskennung. Das Archiv liefert mit `measured_until` das
Ende der erfassten Zeit. Bei einem Abschluss nach Planbeginn wird nur
der Anschluss ab diesem Zeitpunkt prognostiziert. Die Verbrauchssumme
erfordert eindeutige Zähler und durchgehende Messungen aller Einzellasten.
Für die Flussrichtung gilt ab 0.89.0 die einzelne Messgrenze.
Binäre Betriebsfunktionen erhalten einen Schalter, dessen bestätigter
Zustand sich erst nach der HA-Rückmeldung ändert.

Die [Abfrage eines schlafenden Speichers](BATTERY_MANAGER_GUIDE.md#schlafende-speicher-und-bestätigungen)
ist eine einmalige Admin-Aktion. Der Controller bindet die Berechtigung
an den überprüften Einzelpfad. Ein alter SoC, eine abgelehnte Abfrage oder
ein angenommener Dienstaufruf gelten nicht als neue Messung. Die
Rückstellung bleibt über einen Neustart erhalten. Ein verweigerter
Zugriff oder ein konkurrierender Auftrag darf keine Aktoren schalten.

Die Leistungskurven beruhen auf `battery_power_forecast` der
[gewählten SoC-Prognose](F-SOC-OUTLOOK.md). Jede Zeile enthält ein
halboffenes Intervall `start` bis `end` und die nichtnegativen Leistungen
`charge_w` und `discharge_w` an der Speichergrenze. Ein Wechsel innerhalb
einer Stunde erhält einen eigenen Auswahlzeitpunkt. Für fehlende Werte
bleibt die Anzeige leer. Weder der Netzsaldo noch der stündliche Mittelwert
darf eine fehlende Messung oder einen fehlenden Teilabschnitt ersetzen.

### Energiefluss und Speicherbedienung ab 0.89.0

Ein Pfeil zeigt die Richtung an **einer** Messstelle. Ein aktueller
Netzbezug bleibt auch ohne direkte Hausmessung erkennbar. Dasselbe gilt
für Einspeisung, Solarleistung, Hauslast und den Saldo der Hausbatterie.
Welche Quelle einen bestimmten Verbraucher versorgt, lässt sich daraus
nicht ableiten. Die frühere Voraussetzung einer gemessenen Gegenrichtung
entfällt. Die [Bedienhinweise](BATTERY_MANAGER_GUIDE.md#energiefluss-jetzt)
erklären die Messgrenzen und die optionale Zuordnung der Sensoren.

| Prüfpunkt | Erwartung |
|---|---|
| Wechselrichter | Der Knoten am Batterieanschluss zeigt AC oben und DC unten. Der AC-Zweig zeigt die Differenz aus zwei aktuellen, getrennten Portmessungen (AC-In minus AC-Out). Positive Werte zeigen zum Wechselrichter. Negative Werte zeigen zurück zum AC-Verteiler. Bei 0 W, Ersatzwert oder offener Portmessung bewegt sich der Pfad nicht. Batterie und 48-V-Austausch zeigen ihre eigenen Messgrenzen. |
| AC-Verteilung | Eine direkte Messung aller AC-Verbraucher hat Vorrang. Ersatzweise werden Netzsaldo, AC-Out, AC-In und vollständig erfasste AC-Erzeugung derselben Anlage bilanziert. Bei 178 W Netzbezug, 108 W AC-Erzeugung und 20 W AC-Nettoaufnahme des Wechselrichters ergibt das 266 W AC-Last gesamt. Bei gemessenen AC-Eingängen von 34 W und 0 W beträgt der AC-Hausverbrauch 232 W. Eine Messlücke lässt diesen Anteil offen. |
| Netzteile und Wandler | Die beiden Netzteile speisen jeweils nur ihre 24-V- bzw. 48-V-Schiene. Der DC/DC-Wandler führt von 48 V zu 24 V. Jede Seite zeigt nur ihre eigene belegte Leistung. Eine bestätigte Schalterstellung allein begründet keinen Leistungswert. |
| Solar-Ersatzwert | Drei Minuten Ausfall eines zugeordneten Solarsensors oder drei Minuten ohne erneute Meldung eines gültigen Nullwerts ergeben in der Live-Anzeige ≈ 0 W. Die indirekte AC-Gesamtlast und der daraus berechnete AC-Hausverbrauch sind dann als Schätzungen kenntlich und zeigen keine Lastpfeile. Frische Messungen haben Vorrang. |
| Batterieanschluss | Positive DC-Systemleistung fließt vom Anschluss in den 48-V-Kreis. Bei −15 W fließen 15 W in Gegenrichtung. Gleichzeitig können an der Hausbatterie 0 W gemessen sein. Es entsteht kein Ladepfeil an der Batterie. |
| Lasten der DC-Kreise | Bei vollständigen Messungen gilt für 24 V die Summe der Ausgänge von Netzteil und Wandler. Für 48 V gilt DC-Abgabe des 48-V-Netzteils plus vorzeichenbehafteter Austausch minus Wandlereingang. Negative Ergebnisse bleiben als Widerspruch erkennbar. |
| Geschätzte DC-Last | Vorhandene DC-Messungen haben Vorrang. Bei fehlender Messung ist ein DC-Beitrag aus der Gegenseite und einem hinterlegten Wirkungsgrad zwischen 0,5 und unter 1,0 oder aus bestätigt fehlender Versorgung (Aus) schätzbar. Geschätzte Lasten tragen ≈ und erzeugen keinen Lastpfeil. Die AC-Leistungsaufnahme bleibt unabhängig davon gemessen oder unbekannt. |
| Spannung | Die Anzeige ordnet die Batteriespannung dem 48-V-Kreis und einen separat konfigurierten Sensor dem 24-V-Kreis zu. Lesen, Zeitnachweis und Einheiten werden wie bei den übrigen Messrollen geprüft. Die 24-V-Bindung ist im laufenden Eintrag änderbar. Es entstehen keine Pfade aus Spannungsmessungen. |
| Bewegung | Feste Pfeile und bewegte Punkte folgen der belegten Richtung. Mit der Leistung ändert sich die Geschwindigkeit. Fehlende, veraltete und widersprüchliche Werte sowie 0 W erzeugen am betroffenen Pfad keine Bewegung. Reduzierte Bewegung erhält die Pfeile ohne laufende Punkte. |
| Speicherübersicht | Das Aktualisieren-Symbol eines freigegebenen Einzelspeichers hat ein eigenes Tippziel neben dem Gerätelink. Mauszeiger und Tastaturfokus zeigen die lokalisierte Aktion. Erst die ausdrückliche Bestätigung durch einen Administrator löst die einmalige Abfrage aus. |

## Ganzer heutiger Tag

„Heute“ legt Ist-Verlauf und Restprognose auf dieselbe HA-Ortszeitachse.
„Rest heute“ zeigt die begrenzte Prognose. Der Tagesverlauf beginnt an der
ersten tatsächlichen Ortsmitternacht und endet an der nächsten. Der
HA-Recorder liefert beim Öffnen die Zustände für die zugelassenen Messrollen.
Solange die Ansicht offen ist, folgt einmal pro Minute ein kurzer
Ergänzungsabruf. Ein Tag-, Ansichts-, Sitzungs- oder Rechtewechsel verwirft
vorherige Daten und ausstehende Antworten.

Historie und Prognose bleiben getrennte Spuren. Der Verlauf zeigt Werte in
der Auflösung der aufgezeichneten Zustände. Leichte Glättung bei raschen
Änderungen und Verdichtung sehr dichter Linien betreffen nur die Zeichnung.
Der Cursor verwendet den ursprünglichen Wert. Messlücken bleiben offen.
Planungsslots werden am Abfrageende abgeschnitten. Die Diagramme verwenden
für gemessene Batterieleistung den Batterieanschluss. Die Planung zeigt
die Änderung der gespeicherten Energie. Die integrierte Tagesbilanz behält
ihre eigenen Energienachweise und ersetzt eine fehlende Zählerbilanz nicht
durch Leistungswerte aus dem Verlauf.

## Entwurf

Ein natives Custom Panel unter `/battery-manager` verwendet dieselbe
manifestversionierte Modul-URL wie die Lovelace-Karten. Der Lebenszyklus
ist an einen erfolgreichen Eintragsaufbau gebunden. Die Registrierung wird
getrennt vom Aktorbetrieb und vom privaten Downloadpanel behandelt.
Eine neue Version verlangt in einer laufenden Seite eine Aktualisierung.

`battery_manager/inventory` liefert eine lesende Sicht des aktiven Eintrags
mit registrierten Entitätsrollen, zugänglichen Quellen, Steuerrechten und
stabilen Gerätebeziehungen. Aktuelle Zustände kommen aus HA. Keine
Konfigurationskopie wird als Recorder-Attribut abgelegt. Das Leserecht am
bestehenden Prognosesensor umfasst weiter seine Sammelattribute.
Gerätedetails und Verweise auf weitere Quellen brauchen eigene Rechte.
Entitätsaktionen adressieren einzelne HA-Entitäten. Bei Sitzungswechsel
werden alte Antworten und Auswahlen verworfen.

Die aktive Ansicht verarbeitet relevante Zustandsänderungen. Die
Diagrammauswahl wird als absoluter Zeitpunkt geführt. Die Bestandskomponenten
für Diagnose, Diagramme und Netzladung werden wiederverwendet. Sprungziele
enthalten stabile Kennungen, niemals Befehle. Bei einem fehlenden Ziel wird
die Liste mit Hinweis angezeigt. Eine Statusaktualisierung darf weder eine
manuelle Eingabe auslösen noch den Fokus verschieben.

Zur Bedienung identifizieren Anzeigen und Rückfragen namensgleiche Ziele
zusätzlich über ihre stabile ID. Nach der Dienstantwort endet die lokale
Wartesperre bei Bestätigung oder gemeldeter Ablehnung. Nach 30 Sekunden ohne
Bestätigung zeigt die Oberfläche den Auftrag als unbestätigt und lässt eine
bewusste erneute Bedienung zu. Diese reine Anzeigeentscheidung löst keinen
Wiederholungsversuch aus und ändert keine Schaltzeit der Integration.
Der Abstand zur Netzbezugsgrenze beschreibt ausschließlich die Differenz
zwischen Grenzwert und gemessenem Bezug. Die Ladeplanung kann wegen anderer
Verbraucher und Schutzregeln weniger Leistung freigeben.

Für BM-BET-164 bleibt eine negative Quellenmeldung auch bei Planverlust
wirksam, bis eine neuere Messung oder positive Quellenmeldung vorliegt.
Das Panel merkt sich dazu pro freigegebener Quelle Kennung, Status und
Meldezeit. Es prüft die Messzeit auch ohne Prognose. Es verwendet die
bestehenden Aktualitätsgrenzen aus
`grid_inputs.fresh` für Netz und Batterie (30 s) und aus
`source_health_snapshot` für die Betriebszähler (300 s).

Bei unveränderten Messwerten kann eine erneute Meldung im normalen
HA-Zustandsstrom fehlen. Nur die geöffnete Übersicht fragt deshalb
`battery_manager/inventory` mit `power_reports: true` ab. Der erste Abruf
erfolgt beim Öffnen, der nächste 15 Sekunden nach Abschluss des vorigen.
Die Antwort enthält die Eintragskennung und für jede lesbare Leistungsrolle
des Haupteintrags mit vorhandenem Zustand die Entitätskennung,
`last_updated` und `last_reported`. Freie Entitätsabfragen sind ausgeschlossen.
Der Wert selbst stammt weiter aus dem HA-Zustand. Nur bei gleicher Rolle,
Entität und Änderungszeit kann eine neue Meldezeit die Gültigkeit
verlängern. Bei einem Abruffehler bleibt die bisherige Ablauffrist wirksam.
Seiten-, Bestands- und Sitzungswechsel verwerfen ausstehende Antworten.

BM-BET-157 umfasst Umbenennungen externer Messquellen im laufenden
Eintrag. Das Verzeichnis bindet sie über die HA-Registry-ID und prüft das
Leserecht an der aktuellen Entitäts-ID. Eine unter dem alten Namen neu
angelegte Entität darf die Rolle nicht übernehmen. Bei abweichendem Namen
weist die Oberfläche auf die notwendige Änderung der Integrationseinstellung
hin. Das Panel ändert weder die Konfiguration noch die Aktorzuordnung.

Die Bilanz übernimmt die Energieflüsse aus dem veröffentlichten Plan.
`battery_charge_wh` und `battery_discharge_wh` beziehen sich auf die
Speichergrenze. `grid_export_adjustment_wh` beschreibt die Änderung
des Exports durch die Aufnahmeprognose. Ein positiver `grid_baseline_w`
kennzeichnet den Grundsollwert der Regelung. Weder der Sollwert noch
eine Leistungsdifferenz werden als gemessene Ladung dargestellt.

Für die AC-Gesamtlast verwendet das Panel die signierte Bilanz vor der
Begrenzung der Restlastregelung. Der Ladestrom der Batterie und DC-Abgaben
sind keine AC-Verbrauchswerte. Ein allgemeiner PV-Sensor begründet keine
AC-Kopplung. Eine reine Anzeigebindung oder der konfigurierte ESS-Ladepfad mit
zugehöriger AC-PV-Messung kann die Quelle qualifizieren. Der getrennte
Wohnungsverbrauch für den Tagesvergleich liefert keinen Gesamtlastnachweis.
Der Gerätestatus veröffentlicht
`observation_block` unabhängig von der Startempfehlung. Die Anzeige
verwendet `input_control.meter_w` als Messung am Planzeitpunkt,
getrennt vom geglätteten Planungswert und der Abweichungsdiagnose.

Die optionalen Zuordnungen `dc_exchange_power_entity`,
`dcdc_input_power_entity` und `dcdc_output_power_entity` dienen der Anzeige.
Wer die [Wirkungsgradmessung](F-DC24-LIVE-STABILITY.md#lastabhängige-quellenwahl-ab-0920)
aktiviert, gibt die beiden Wandlerleistungen zusätzlich für die
24-V-Quellenwahl frei. `rail24_voltage_entity` ergänzt eine reine Anzeigeoption in V oder
mV. `battery_voltage_entity` bleibt der vorhandene Anschluss der
Batteriespannung. Das Panel ändert dessen fachliche Verwendung nicht. Ohne explizite Austauschmessung kommt ausschließlich der in der
HA-Registry eindeutig zugeordnete Victron-DC-Systemsensor der vorhandenen
DC-Lastrolle infrage. Verbrauchslernen, Plan und Aktorführung bleiben
unverändert.

Das Inventar liefert die lesbaren Messrollen `dc_exchange`, `dcdc_input`
und `dcdc_output`. `main.supply` begrenzt die Anzeige auf freigegebene
Zweige, auch bei leerer Liste. `main.supply_feedback` begrenzt die
Verwendung der bestätigten Zustände aus dem Qualitätssensor. Angaben zur
Vollständigkeit verhindern eine Aufteilung aus nur teilweise sichtbaren
Messungen. Die Leistungswerte von Netzteilen, Austausch und Wandler sind
höchstens 30 Sekunden gültig. Dieselbe Frist gilt im Panel für beide
Spannungsmessungen. Für eine bestätigte Schaltstellung gelten
die Rückmeldefristen des jeweiligen Geräts, 65 Minuten für das 24-V-Netzteil
und den Wandler sowie 15 Minuten für das 48-V-Netzteil. Ein bestätigtes AUS
bei positiver Leistung oder eine höhere Ausgangs- als Eingangsleistung
unterdrückt die Pfeile am betroffenen Zweig. Die Ansicht prüft die
Gültigkeit unabhängig von der nächsten HA-Meldung. Sie aktualisiert Werte
und Richtungen in der bestehenden Grafik, damit gleichbleibende Flüsse bei
neuen Meldungen weiterlaufen.
