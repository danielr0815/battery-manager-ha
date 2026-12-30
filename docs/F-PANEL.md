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

### Bedienung und Prognose ab 0.88.0

Die Oberfläche verwendet den [Tagesvergleich und die Messgrenzen](BATTERY_MANAGER_GUIDE.md#was-die-bilanz-zeigt)
in Übersicht und Planung. Die Testfälle unterscheiden den doppelten
Herbststundenwert, unvollständige Zeitabdeckung, fehlende Zähler und eine
veraltete Tageskennung. Das Archiv liefert mit `measured_until` das
Ende der erfassten Zeit. Bei einem Abschluss nach Planbeginn wird nur
der Anschluss ab diesem Zeitpunkt prognostiziert. Die Verbrauchssumme
erfordert eindeutige Zähler und durchgehende Messungen aller Einzellasten.
Pfeile verlangen gerichtete, verfügbare Messungen
auf beiden Seiten. Bei reduzierter Bewegung bleiben sie statisch.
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
Das Panel merkt sich dazu pro freigegebener Quelle nur Kennung, Status und
Meldezeit. Es prüft die Messzeit auch ohne Prognose und ohne zusätzliche
Anfragen. Es verwendet die bestehenden Aktualitätsgrenzen aus
`grid_inputs.fresh` für Netz und Batterie (30 s) und aus
`source_health_snapshot` für die Betriebszähler (300 s).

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

Für die AC-Restlast gilt dieselbe Vorzeichenkonvention wie in der
Live-AC-Regelung. Ohne drei unterschiedliche, aktuelle und zugängliche
Messstellen bleibt die Restlast unbekannt. Die zusätzliche PV-Quelle
belegt keine AC-Kopplung. Der Gerätestatus veröffentlicht
`observation_block` unabhängig von der Startempfehlung. Die Anzeige
verwendet `input_control.meter_w` als Messung am Planzeitpunkt,
getrennt vom geglätteten Planungswert und der Abweichungsdiagnose.
