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
