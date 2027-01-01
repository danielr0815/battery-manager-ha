# Battery Manager Architektur und Betrieb

Stand 0.91.0. Battery Manager plant die Nutzung einer Hausbatterie
und steuerbarer Lasten anhand von PV, Verbrauch, SOC und optionalen Marktpreisen.
Dieser Leitfaden beschreibt das Softwareverhalten. Für die konkrete Installation
sind passende Messgrenzen, Vorzeichen und bestätigte Gerätezustände erforderlich.

## Battery Manager in der Seitenleiste

Nach der [Einrichtung](../README.md#installation) erscheint **Battery Manager**
in der Seitenleiste von Home Assistant. Sie können die Seite auch unter
`/battery-manager` auf Ihrem HA-Server öffnen. Die Integration bringt die
Oberfläche mit. Ein eigenes Dashboard oder eine zusätzliche HACS-Installation
ist dafür nicht nötig.

| Bereich | Was Sie dort prüfen können |
|---|---|
| **Übersicht** | Aktuelle Leistungsflüsse, Speicherstände, nächste Aktionen, erwarteter Tiefststand mit Uhrzeit und Tagesbilanz |
| **Planung** | Ladezustand, Verbrauch, PV-Prognose, Börsenpreise, Schaltzeiten und Bilanz für denselben Zeitpunkt |
| **Geräte** | Speicher, Kaskaden, Verbraucher und Haushaltsgeräte nach Name, Kennung oder Entität suchen und aktuelle HA-Meldungen öffnen |
| **Netzladung** | Laufende Aufträge prüfen und für einen freigegebenen Speicher ein [Ladeziel festlegen](#netzladung-für-einen-bestimmten-zielstand) |
| **Betrieb** | Automatik und Urlaub prüfen, Entscheidungen nachvollziehen und [Diagnose und Wartung](#betriebsdiagnose-und-performance) öffnen |

Auf schmalen Bildschirmen finden Sie weitere Bereiche unter **Mehr**.
Die Einrichtung ändern Administratoren über das Zahnrad im Seitenkopf
oder unter **Einstellungen → Geräte & Dienste → Battery Manager**.

Nach einem Integrationsupdate starten Sie Home Assistant neu und laden eine
bereits geöffnete Seite im Browser oder in der Companion-App neu. Fehlt der
Menüpunkt, prüfen Sie den Integrationseintrag und die Sichtbarkeit in Ihrer
Seitenleiste. Belegt bereits ein Dashboard den Pfad `/battery-manager`,
bleibt dieses erhalten. Im HA-Protokoll steht dann ein Hinweis auf den
belegten Pfad.

Wenn Sie eine externe Messquelle in HA umbenennen, folgt die Anzeige dem
Registrierungseintrag im laufenden Betrieb. Ändern Sie die zugehörige
Entitäts-ID auch in der Einrichtung des Battery Managers, bevor Sie die
Integration neu laden. Die Steuerung verwendet die gespeicherte Zuordnung.

### Einzelne Geräte prüfen

Unter **Geräte** finden Sie die Speicher, Kaskaden, Überschussverbraucher und
Haushaltsgeräte Ihrer Anlage. Filtern Sie etwa nach **Aktiv** oder **Hinweise**.
Die Suche akzeptiert auch die Gerätekennung und die Entitäts-ID. Mit **Zur
Geräteliste** gelangen Sie zur gefilterten Auswahl zurück.

Öffnen Sie ein Gerät, um seine Werte und die verfügbaren Schalter zu sehen.
Ein Strich im Ladebalken markiert das aktive Ladeziel. **Letzter Stand**
kennzeichnet einen gespeicherten Ladestand. Über **Netzladung** gelangen Sie
direkt zum ausgewählten Speicher. Bei Kaskaden zeigt die Karte den zugehörigen
Energiepfad. Tippen Sie auf ein Mitglied, um dessen Werte zu prüfen.

Unter **Messwerte und HA-Details** öffnet ein Tipp auf eine Entität die
HA-Detailansicht. Wartungsaktionen sind separat aufklappbar. Die Planung einer
Last oder Kaskade erscheint, sobald der zugehörige Plan vorliegt.

### Stromversorgung von Hand schalten

Wählen Sie unter **Geräte** den Speicher oder Verbraucher und wechseln Sie auf
**Manuell**. Beenden Sie zuerst einen vorhandenen Ladeauftrag. Die Übernahme
lässt die Schalter unverändert und bleibt nach einem Neustart bestehen.
Die automatische Steuerung kann die manuell übernommenen Schalter auch im
Schutzfall nicht mehr betätigen.

Die **Eingangssteckdose** versorgt den Speicher und kann ihn aufwecken. Je
nach Geräteeinstellung kann dabei sofort Ladestrom fließen. Der **AC-Ausgang**
versorgt angeschlossene Geräte. Bei aktivem Ausgang kann das Trennen des
Eingangs die Batterie belasten oder die Versorgung unterbrechen. Bestätigen
Sie diesen Schritt nur, wenn die Auswirkungen für die angeschlossenen Geräte
vertretbar sind. Bei unbekanntem Zustand eines zugeordneten Ausgangs bleibt
das Trennen gesperrt.

Für geplantes Laden wechseln Sie zurück auf **Automatik** und öffnen
**Netzladung**. Eine Ladefreigabe allein belegt noch keinen Ladestrom.
Bei Haushaltsgeräten mit zugeordneter Programmauswahl können Sie das Programm
im Stillstand wählen. Der Start bleibt beim Gerät. Weitere Funktionen finden
Sie über **Gerät in Home Assistant öffnen**.

### Energiefluss jetzt

Ein Pfeil zeigt, in welche Richtung die Leistung an der jeweiligen
Messstelle fließt. Je höher die Leistung, desto schneller laufen die Punkte.
Bei reduzierter Bewegung bleiben die Pfeile stehen. Auch ohne Hausmessung
können Sie so Bezug oder Einspeisung am Netzanschluss ablesen. Wie viel
Solarstrom in ein bestimmtes Gerät fließt, lässt sich daraus nicht bestimmen.

**Wechselrichter.** Der obere AC-Anschluss verbindet den Wechselrichter
mit dem AC-Verteiler. **AC-Aufnahme** bedeutet Nettoleistung zum
Wechselrichter. Bei **AC-Abgabe** zeigt der Pfeil zurück zum Verteiler.
Der Wert ergibt sich aus der Differenz zwischen AC-In und AC-Out. Dadurch
hebt sich die Durchleitung durch das Gerät in der Bilanz auf. Zwei
aktuelle, getrennte Portmessungen sind für die Anzeige erforderlich.
Bei 0 W bleibt die Verbindung ruhig. Ein Strich kennzeichnet eine offene
Messung.

Am unteren DC-Anschluss zeigen Batterie und 48-V-Kreis die Leistung an
ihren jeweiligen Messgrenzen. Die Batterie hat eine eigene Anzeige für
Laden, Entladen und Ladestand. Der AC-Saldo allein sagt nichts über die
tatsächlich in der Batterie gespeicherte Leistung aus.

**Haus und Netzteile.** Die **AC-Last gesamt** umfasst alle AC-Verbraucher
einschließlich der beiden Netzteile. Ohne direkten Gesamtlastsensor wird sie
aus Netzsaldo plus AC-Out minus AC-In plus gemessener AC-Erzeugung berechnet.
Dazu müssen die Messwerte aktuell sein. Bei 178 W Netzbezug, 108 W AC-Solar und
20 W Nettoaufnahme am AC-Port des Wechselrichters ergibt sich 266 W Gesamtlast.
Für eine AC-PV-Anlage muss der AC-Sensor die gesamte AC-Erzeugung erfassen.
Bei entsprechend eingerichtetem Victron-ESS kann dessen PV-Messung am AC-Out
verwendet werden.

Der **AC-Hausverbrauch** zieht davon die gemessene AC-Aufnahme beider Netzteile
ab. Fehlt ein Eingangsmesswert, bleibt der Wert offen. Der Tagesvergleich mit
eigenem Wohnungsverbrauchssensor hat einen separaten Messumfang.

**24 V und 48 V.** Am 48-V-Kreis erscheint die gemessene Batteriespannung
aus **DC-Topologie → Batteriespannungs-Sensor**. Für den 24-V-Kreis kann unter
**Stützpfade (Schalter und Messungen) → Spannung im 24-V-Kreis** ein eigener
Sensor ausgewählt werden. 0 V ist ein Messwert. Bei fehlender oder veralteter
Messung zeigt die Übersicht einen Strich. Spannung allein belegt keinen
Stromfluss.

Jedes Netzteil speist seinen eigenen Kreis. Der
DC/DC-Wandler bezieht Leistung aus dem 48-V-Kreis und gibt sie an den
24-V-Kreis ab. Eingang und Ausgang sind zwei Messstellen desselben Geräts.
Addieren Sie die Werte nicht. Ein bestätigtes EIN zeigt die Schaltstellung.
Erst eine Leistungsmessung belegt den Fluss. Gemessene 0 W bedeuten
Stillstand an dieser Messstelle. Fehlende oder veraltete Messungen bleiben
offen.

Wenn ein Sensor denselben Wert erneut meldet, kann die Anzeige aktuell
bleiben. Dazu prüft die geöffnete Übersicht alle 15 Sekunden die
Meldezeiten in Home Assistant. Ohne neue Meldung läuft der Wert nach
der für die Messstelle geltenden Frist ab.

**Batterieanschluss.** Ein positiver DC-Austausch bedeutet, dass Leistung
vom Batterieanschluss in den 48-V-Kreis fließt. Bei −15 W fließen 15 W
zum Anschluss zurück. Die Hausbatterie selbst kann dabei 0 W melden.
Ob sie lädt oder entlädt, zeigt ihre eigene Messung.

Die Übersicht kann bei vollständigen, stimmigen Messungen die Lasten der
beiden Kreise berechnen. Zur **24-V-Last** tragen die Ausgänge des
24-V-Netzteils und des Wandlers bei. Für die **48-V-Last** wird zur
DC-Abgabe des 48-V-Netzteils der vorzeichenbehaftete DC-Austausch addiert
und die Eingangsleistung des Wandlers abgezogen. So zählt die Versorgung
der 24-V-Geräte nur einmal.

Wo eine direkte Messung fehlt, kann die Anzeige die Last mit dem unter
**DC-Topologie** eingestellten Wirkungsgrad schätzen. Aus 34 W Aufnahme bei
90 % Wirkungsgrad folgen beispielsweise rund 31 W Abgabe. Bei bestätigtem Aus
geht der DC-Pfad mit geschätzten 0 W ein. Das Symbol ≈ kennzeichnet eine
Schätzung der Last am Ende der Leitung. Die gezeichneten Pfeile zeigen
weiterhin nur belegte Flüsse. Der verlustfreie Vorgabewert 1,0 wird nicht als
reale Wirkungsgradmessung verwendet.

Unter **Stützpfade (Schalter und Messungen)** können Sie optionale Sensoren
für die Anzeige auswählen. Verwenden Sie Leistung in W oder kW.

| Feld | Passende Messstelle |
|---|---|
| **DC-Austausch am Batterieanschluss** | Vorzeichenbehaftete Leistung zwischen Batterieanschluss und 48-V-Kreis |
| **DC/DC-Eingangsleistung** | Aufnahme des Wandlers auf der 48-V-Seite |
| **DC/DC-Ausgangsleistung** | Abgabe des Wandlers auf der 24-V-Seite |
| AC-Gesamtlastsensor | Gesamte AC-Verbraucherleistung einschließlich der Netzteile |
| AC-Solarleistung für die Lastanzeige | Gesamte AC-Erzeugungsleistung innerhalb derselben Netzbilanz |

Wenn der zugeordnete DC-Lastsensor in Home Assistant eindeutig als
Victron-DC-Systemleistung registriert ist, erkennt die Übersicht den
Austausch automatisch. Eine eigene Auswahl hat Vorrang. Standardmäßig dienen
diese drei Felder der Anzeige. Das Verbrauchslernen bleibt unverändert.

### 24-V-Quelle bei AC-gekoppelter PV wählen

Bei automatischer Führung beider Netzteile und aktivierter
ESS-Ladepfadprüfung vergleicht der Battery Manager die
benötigte AC-Leistung beider Wege für dieselbe 24-V-Last. Der Weg über den
Wandler umfasst auch das Ladegerät. Für 36 W Last braucht ein Netzteil mit
89 % rund 40,4 W. Bei 92 % Ladegerät und 93 % Wandler sind es rund 42,1 W.
Bei normalen Ladebedingungen bleibt hier das Netzteil an.

Aktivieren Sie **24-V-Stabilisierung: Wirkungsgrade messen**, wenn getrennte
Messungen für mindestens einen Pfad vorhanden sind. Ordnen Sie unter
**Stützpfade** die AC-Aufnahme und DC-Abgabe des 24-V-Netzteils oder die
DC/DC-Eingangs- und Ausgangsleistung zu. Der Vergleich nutzt nur aktuelle
Messpaare im Einzelbetrieb und merkt sich vergleichbare Lastpunkte für
höchstens 24 Stunden. Ein Neustart löscht sie. Es gibt keine Probeschaltungen.
Ohne passenden Messpunkt gelten die eingestellten Wirkungsgrade. Geben Sie
dafür typische Werte bei Ihrer Last an. Die Obergrenze von 95 % beim
Wandler ist kein Messwert. Stehen beide Wirkungsgrade noch auf 1,0 und
fehlen passende Messpaare, entfällt die wirtschaftliche Sperre. Für die
Leistungsreserve gilt die 95-%-Grenze auch dann.

Der konfigurierte ESS-Grundsollwert darf positiv sein. Der tatsächliche
Netzbezug verringert die Reserve vollständig. Bei gültigem Plan kann ein
bestätigter Solarüberschuss mit mindestens 50 W Restreserve eine zu niedrige
Prognose ausgleichen. Im Normalfall muss der Wechsel zum Wandler mindestens
2 W sparen. Ab 80 % Ladestand und 200 W Restreserve oder bei nachgewiesenem
Export am Ladeende hat der Wandler Vorrang. Die Automatik verlangt zehn
passende Minuten innerhalb von 15 Minuten und eine aktuelle Bestätigung.
Die Mindestlaufzeit je Quelle beträgt 30 Minuten. Ein laufender Wandler
bleibt bei kurzen Einbrüchen aktiv. Die Rückkehr zum Netzteil erfordert
ein anhaltendes Defizit. Schutzfunktionen behalten Vorrang.

Im Attribut `coordinated_support` des SOC-Prognosesensors finden Sie unter
`stability` die Restreserve in Watt (`qualified_margin_w`) und den
Prüfgrund (`pv_qualification`). Unter `conversion` stehen die beiden
AC-Leistungen (`psu24_ac_w` und `dcdc_ac_w`) sowie die Herkunft der
Wirkungsgrade (`measured` für gemessen, `configured` für eingestellt).
Bei `conversion_efficiency` rechtfertigt die berechnete Ersparnis den
Wechsel nicht.

### Ersatzwerte bei fehlender Leistungsmessung

Meldet ein zugeordneter Leistungssensor mindestens drei Minuten
`unknown` oder `unavailable`, kann die Live-Anzeige **≈ 0 W** als Ersatzwert
zeigen. So bleibt die nächtliche Solarpause in der Bilanz sichtbar. Ein
ursprünglich gemessener Nullwert kann nach seiner Gültigkeitsfrist und
mindestens drei Minuten ohne neue Meldung ebenfalls als Ersatzwert dienen.
Eine neue gültige Messung hat sofort Vorrang. Ein Strich bleibt bei einer
nicht belegbaren Messlücke stehen.

Aus solchen Ersatzwerten abgeleitete Lasten tragen ebenfalls **≈**. Ein
Pfeil erfordert einen belegten Leistungsfluss. Die Betriebsdiagnose führt
belegte Ersatzzeiten getrennt von tatsächlichen Messstunden. Die Planung
weist eine nachweislich inaktive Überschusslast bei längerem Sensorausfall
mit 0 W und der Herkunft **Ersatzwert bei Sensorausfall** aus. Laufende und
noch unbestätigte Lasten behalten ihre Leistungsreserve. Ein schlafender Speicher behält für geplante
Aufwach- und Ladevorgänge seine eingeplante Leistungsaufnahme.

Schaltfreigaben und Schutz prüfen ihre tatsächlichen Messwerte. Für
Spannungen, Ladestände und kumulative Zählerstände gilt der Ersatzwert
nicht.

### Was die Bilanz zeigt

**Bilanz heute** zeigt drei Spalten. **Bisher** enthält die bis zum
Planbeginn oder späteren Archivstand erfasste Energie. **Rest heute**
beginnt am jeweiligen Übergang und zeigt die Prognose bis zur
nächsten Mitternacht in der Zeitzone von Home Assistant. **Gesamter Tag**
fasst beide Anteile zusammen. Fehlen ein passender Zähler, die vollständige
Messzeit oder das Ende des Planungstags, steht beim Gesamtwert ein Strich.
Ein Wert von 0 kWh ist dagegen eine vorhandene Angabe. Frühe Einspeisung ist
bereits in der Netzeinspeisung enthalten. Vermiedene Einspeisung kann auch
aus der Laufzeit geschätzt sein.

Unter **Planung → Ladezustand → Gesamter Plan** zeigen **Hauptspeicher lädt**
und **Hauptspeicher entlädt** die Leistung in Watt, die zur SoC-Kurve gehört.
Sie enthält die Umwandlungsverluste. Die angezeigte Leistung kann deshalb
vom Momentanwert am Batterieanschluss abweichen. Bei bestätigter
Netzteilstützung kann die Prognose mit geringer Restentladung rechnen.
Entfällt der Nachweis, wird wieder vorsichtiger gerechnet.

Öffnen Sie **Planung → Bilanz → Heute**, um den bisherigen HA-Verlauf und
die Restprognose auf derselben Achse von Mitternacht bis Mitternacht zu
sehen. Die durchgezogene Ist-Linie verwendet die im HA-Recorder gespeicherten
Zeitpunkte. Sie ist bei schnellen Änderungen leicht geglättet. Die
Zeitpunktauswahl zeigt den gespeicherten Wert unverändert. Dahinter steht
die gestrichelte Prognose mit ihren jeweiligen Zeitintervallen. Je nach
Messquellen umfasst der Verlauf Netzbezug, Einspeisung, SoC, Batterieleistung
und PV-Erzeugung. Bei fehlenden Recorder-Daten bleiben die entsprechenden
Zeitabschnitte leer. **Rest heute** zeigt ausschließlich den Plan.

Unter **Planung → Bilanz** finden Sie die Energiewerte. Unter **Geplante Energie im Zeitraum**
stehen die Summen in kWh. Wählen Sie eine Uhrzeit, um die mittlere Leistung
in W und die Energie des Abschnitts in Wh zu vergleichen.

- **Netzeinspeisung** ist die prognostizierte Abgabe ins öffentliche Netz.
  Ein vorgezogener Einspeiseauftrag wird gesondert ausgewiesen.
- **Hauptspeicher lädt** zeigt die nach Ladeverlusten gespeicherte Energie.
  **Hauptspeicher entlädt** zeigt die dem Speicher entnommene Energie.
  Ein Zeitabschnitt kann mehrere Schaltzustände umfassen.
- **Netzladung → Speicher → Gemessene Ladeenergie** zeigt die einem
  konkreten Auftrag zuordenbare Messung. Die gesamte PV-Ladung des Tages
  lässt sich daraus nicht ablesen.

Ein positiver **Netz-Grundsollwert** gilt für die Regelung. Die Prognose
nimmt keinen durchgehenden Mindestbezug an. Sinkt die geschätzte Aufnahme
eines Netzteils, kann der prognostizierte Netzbezug bis auf null fallen.
Aus der verbleibenden Differenz lässt sich keine Einspeisung ableiten.

### Schlafende Speicher und Bestätigungen

Eine Gerätebestätigung ist die automatische Rückmeldung zu einer
Schaltung. Sie müssen die Speicher nicht täglich wecken. Solange sie
schlafen, hilft die letzte Messung mit Zeitangabe bei der Planung.
Vor einer Ladung ist ein aktueller Ladestand erforderlich.

Für eine neue Messung wählen Sie in der **Übersicht** das
Aktualisieren-Symbol neben dem Speicher. Der Mauszeiger oder der
Tastaturfokus zeigt **Kurz wecken und SoC lesen**. Mit **Escape** blenden
Sie den Hinweis aus. Ein Tipp auf den Gerätenamen öffnet die Details.
Die Aktion finden Sie auch unter **Geräte → Speicher**. Die Abfrage ist für Administratoren bei
eingerichteter Netzladung und geeigneten Einzelspeichern verfügbar.
Alternativ verwenden Sie die HA-Aktion
`battery_manager.refresh_storage_soc` mit `entry_id` und `storage_id`.
Kaskaden und konkurrierende Schaltaufträge sperren die Abfrage.

Nach Bestätigung sperrt der Battery Manager vorübergehend die AC-Entladung
des Hauptspeichers im Haus und schaltet den Eingang des gewählten Geräts
ein. Die Ladefreigabe bleibt aus. Die Messfreigabe endet mit der ersten
neuen Messung oder nach der eingestellten Weckzeit von höchstens
120 Sekunden. Danach stellt der Battery Manager seinen Eingang zurück,
sobald Besitz und die erforderlichen Rückmeldungen zur sicheren Abschaltung
bestätigt sind. Die Einstellung **Mindest-Einschaltdauer (min)** schützt
reguläre Last- und Ladezyklen.

Zeigt eine Matter-Steckdose noch das **Aus** von vor dem Einschaltversuch,
fragt der Battery Manager das Gerät nach Ablauf der Weckzeit einmal neu ab.
Dabei schaltet er die Steckdose nicht. Meldet sie erneut **Aus**, kann die
Rückstellung auch ohne Zustandswechsel enden. Bleibt die Meldung aus,
prüfen Sie die Erreichbarkeit der Steckdose sowie den Ein- und Ausgang
des Speichers. Eine als ungültig gekennzeichnete Anforderung beschreibt
den früheren Schaltversuch. Sie müssen den Speicher dafür nicht einschalten.

Bei einer **Leistungswarnung** vergleichen Sie die Nennleistung mit der
Messung zum Prüfzeitpunkt. Eine frühere Warnung bleibt auch im ausgeschalteten
Zustand gespeichert. Fehlt bei getrenntem Gerät die Messung, lässt sich
keine aktuelle Abweichung beziffern. Im normalen Betrieb verschwindet die
Warnung, sobald der Verbraucher wieder im Sollbereich liegt.

### Überschusslast saisonal pausieren

Deaktivieren Sie unter **Einstellungen → Geräte & Dienste → Battery Manager**
das zugehörige HA-Gerät, etwa den Entfeuchter. Die Überschusslast bleibt
eingerichtet. Ihre Automatik und die Verfügbarkeits- und Leistungswarnungen
ruhen. Der Battery Manager gibt seine Aktoren frei. Prüfen Sie vor dem
Trennen der Versorgung die tatsächliche Schalterstellung. Mit **Gerät
aktivieren** setzen Sie den Betrieb nach der vorherigen Einstellung
für **Automatik für Geräte** fort.

Unter **Betrieb** zeigen Schalter den bestätigten HA-Zustand. Warten Sie
nach einer Änderung die Rückmeldung ab. Einmalige Aktionen wie die
Kalibrierung behalten eine Taste.

### Haushaltsgeräte ohne Strom im Ruhezustand

Bearbeiten Sie das Haushaltsgerät in der Battery-Manager-Integration.
Aktivieren Sie **Gerät ist im ausgeschalteten Zustand offline** nur dann,
wenn die getrennten Quellen für Lauferkennung und Leistung nach dem
Ausschalten gemeinsam ausfallen. Die Einstellung ist standardmäßig aus.
**Beobachtung bei fehlenden Sensoren aussetzen** hat Vorrang.

Für die Übernahme als Stillstand braucht der Verbrauchslerner eine
belegte Abschaltung und eine Nullmessung vor den beiden Ausfallmeldungen
im selben Aufzeichnungslauf. Eine aktive Programmphase, widersprüchliche
Werte oder fehlende Nachweise lassen die betroffene Stunde offen. Aus
der Anzeige „Offline“ allein folgt kein Verbrauch von 0 Wh. Die Einstellung
kann bereits fehlende Aufzeichnungen nicht wiederherstellen.

### Dashboard-Karten nach dem Update

Ab 0.87.0 zeigen auch vorhandene Karten ohne Angabe von `view` automatisch
die **Kompaktansicht** mit Kennwerten und Hinweisen. Ein Tipp auf die
Prognosekarte öffnet die Planung. Die Verbrauchskarte führt zu
**Verbrauch & Solar**, die übrigen Karten zu den passenden Gerätelisten.
Ist auf der Haushaltsgerätekarte genau ein Gerät ausgewählt, öffnet sich
direkt dessen Detailseite.

Für die bisherige Darstellung wählen Sie im Karteneditor
**Kartenansicht → Ausführlich**. In YAML ergänzen Sie `view: full` auf
derselben Ebene wie `type`. Behalten Sie Ihre bisherige Entität, den Titel
und die Geräteauswahl bei.

```yaml
type: custom:battery-manager-forecast-card
entity: sensor.battery_manager_soc_forecast
view: full
```

Zurück zur kompakten Darstellung wechseln Sie mit **Kompakt** oder
`view: compact`. Die Einstellung gilt für jede Karte einzeln.
Die [Kartenbeispiele](../README.md#dashboard-cards-bundled) zeigen die
weiteren Kartentypen.

### Einen Zeitpunkt im Plan prüfen

Öffnen Sie **Planung** unter `/battery-manager/plan`. Wählen Sie heute,
morgen oder einen Zeitraum ab Planbeginn. Die Auswahl endet spätestens
am letzten verfügbaren Prognosepunkt. Sieben Tage sind nur bei einem
entsprechend langen Plan auswählbar.

Tippen oder ziehen Sie auf einer Spur. Mit der Tastatur wählen Sie das
Diagramm per Tabulatortaste und wechseln mit den Pfeiltasten zwischen
den Zeitpunkten. Pos1 und Ende springen an die Ränder. Die senkrechten
Markierungen zeigen überall denselben Zeitpunkt. Beim Wechsel etwa zu
**Bilanz** bleibt er im Link als `?at=` in Millisekunden seit der
Unix-Epoche erhalten. Die Anzeige verwendet die HA-Zeitzone. In der
doppelten Herbststunde unterscheidet der Zeitversatz die beiden Uhrzeiten.

Ein kurzer Schaltvorgang kann zwischen zwei SoC-Werten liegen. Dann
steht an diesem Zeitpunkt ein Strich beim Ladezustand. Ein Strich beim
Börsenpreis bedeutet eine Preislücke. Der Preis in €/MWh enthält keine
individuellen Tarifbestandteile. Das PV-Band von P10 bis P90 erscheint
nur für Abschnitte mit verwertbarer Bandbreite. Unter **Bilanz** beziehen
sich Watt auf die mittlere Leistung und Wattstunden auf den gesamten
angezeigten Zeitabschnitt.

Die Schaltspuren zeigen geplante Zeiten. **Rückmeldung jetzt** zeigt
den aktuell gemeldeten Zustand, auch wenn Sie im Plan eine spätere Stunde
auswählen. Beim Filtern der Gerätespuren bleiben Schutzhinweise sichtbar.
Bei fehlendem Plan können Sie weiterhin unter `/battery-manager/devices`
den Gerätezustand und unter `/battery-manager/charge` einen laufenden Auftrag
prüfen.

### Zugriffsrechte und gespeicherte Links

Welche Bereiche und Geräte erscheinen, hängt von den eingerichteten
Funktionen und den Leserechten Ihres HA-Kontos ab. Leserechte am
Prognosesensor umfassen seine gemeinsamen Planattribute. Für die
Detailhistorie eines Haushaltsgeräts benötigt das Konto zusätzlich Zugriff
auf dessen Sensoren und Datenquellen. Zur Bedienung braucht es Steuerrechte
für die jeweilige Entität. Vorschau, Start, Änderung und Abbruch einer
Netzladung sind Administratoren vorbehalten.

Gerätelinks verwenden eine stabile Kennung. Bei gleichem Namen hilft
diese Kennung, das richtige Gerät auszuwählen. Ist ein Ziel entfernt oder
nicht mehr zugänglich, prüfen Sie die Geräteliste und speichern Sie den
passenden Link neu. Das Öffnen eines Links löst keinen Schaltauftrag aus.

## Netzladung für einen bestimmten Zielstand

Öffnen Sie **Battery Manager → Netzladung** oder klappen Sie **Netzladung**
in der ausführlichen Prognose-, Verbraucher- oder Kaskadenkarte auf.
Wenn Sie ein neues Ladeziel öffnen, sind die nächsten 24 Stunden
voreingestellt. Der Zeitraum bleibt während der Eingabe gleich.
Für eine Sofortladung wählen Sie im Startmodus „So bald wie möglich“.

Für eine einmalige Vollladung wählen Sie den
Hauptspeicher und ändern den vorgeschlagenen Ziel-Ladestand zum Beispiel
von 95 auf 100 %. Prüfen Sie die Vorschau und starten Sie den Auftrag.
Die reguläre Einstellung bleibt bei 95 %. Bei Zusatzspeichern begrenzt
weiterhin das konfigurierte Ladeziel die Eingabe.

Wenn B2 über B1 versorgt wird, prüfen Sie unter **Geräte** zuerst den
Kaskadenpfad. Wählen Sie für den Auftrag nur B2 als Ladeziel. B1 dient
der Durchleitung. Kontrollieren Sie vor dem Bestätigen den letzten
gemeldeten Ladezustand, dessen Alter, den Zielwert, die geplanten Zeiten
und die geschätzten Kosten. Ein angenommener Auftrag allein belegt noch
keinen Ladestrom. Prüfen Sie dazu die gemessene Leistung und Ladeenergie.

Die [Einrichtungs- und Rückgabeanleitung](F-GRID-CHARGE.md#einrichtung-und-übergabe)
beschreibt die zwei getrennten Freigaben, die gemeinsame Hausgrenze und die
Übernahme des Victron-Schalters. Als Netzleistungsmessung genügt der aktuelle
Saldo des Hauses. Die [Aktionsbeispiele](F-GRID-CHARGE.md#karten-und-automationen)
zeigen die Vorschau und den Abbruch eines einmaligen Auftrags. Das
[Beispiel zum Hausverbrauch](F-GRID-CHARGE.md#hausverbrauch-bei-planung-und-ladung)
erklärt, wie sich kurze Lastspitzen auf die Ladung auswirken.

### Wenn ein Zusatzspeicher schläft

Für die Zeitwahl verwendet der Manager die letzte gültige Meldung desselben
Speichers und Sensors für höchstens sieben Tage. Die Karte kennzeichnet die
Schätzung und zeigt die Messzeit. Ohne verwendbaren Wert bleibt der Bedarf
unbekannt. Der Planer reserviert vorsorglich Zeit für eine Ladung ab 0 %.

Beispiel für einen Speicher mit 2 kWh Kapazität und 90 % Ladewirkungsgrad.
Von 56,8 % bis 60 % fehlen 64 Wh im Akku. Einschließlich der Verluste sind
das rund 71 Wh am Eingang, bei 350 W etwa zwölf Minuten.

Ohne gültigen Planungswert darf der Manager den Speicher innerhalb des
beauftragten Zeitfensters einmal vor der geplanten Ladung kurz aufwecken.
Die Vorschau allein löst das nicht aus. Reicht die Zeit bis zur Ladung
nicht für den Versuch und die anschließende Mindestpause, entfällt das
vorzeitige Aufwecken. Bei Einzelgeräten mit überwachten Ausgängen gilt das
auch für eine positive Mindestlaufzeit im Automatikmodus. Dann weckt der
Manager den Speicher erst zum Ladebeginn. Während der Abfrage bleibt die
Ladung gesperrt. Wie bei der Netzladung eines Zusatzspeichers gilt die
AC-Entladesperre des Hauptspeichers dabei für das ganze Haus.
Ohne Meldung endet der Versuch nach der konfigurierten Aufwachzeit.
Die Eingangssteckdose kann länger eingeschaltet bleiben, wenn die
Mindestlaufzeit noch gilt oder im Automatikmodus der Ausgang eingeschaltet
oder sein Zustand unbekannt ist. Die Ladefreigabe bleibt dabei aus.
Erst mit aktuellem Ladestand prüft er den Bedarf erneut und gibt bei Bedarf
die Ladung frei. Meldet der Speicher bereits 60 % oder mehr, endet der
Beispielauftrag. Liegt nur der gespeicherte Wert am Ziel, wartet der Auftrag
auf eine aktuelle Meldung oder den Ablauf des Zeitfensters.

### Schreibfehler beim Abbruch

Kann Home Assistant den Abbruch nicht speichern, stoppt der Manager die
Ladung trotzdem und meldet den Fehler. Bis der Widerruf gespeichert ist,
kann bei einem Neustart noch der alte Auftrag vorliegen. Prüfen Sie vor
einem Neustart, ob der Speicher wieder beschreibbar ist und der Auftrag
entfernt wurde.

### Grundsollwert

Den [Grundsollwert](F-GRID-CHARGE.md#grundsollwert-bei-netzbezug) ändern Sie
direkt am AC-Eingabehelfer in der Energiekarte. Eine manuelle Änderung beendet
laufende Netzladungen. Negative Werte gelten nur vorübergehend.

## Einrichtung und Betrieb

Pro HA-Instanz steuert ein Haupteintrag die Anlage. Bei einer Altinstallation
mit mehreren Einträgen die Reparaturmeldung prüfen und die Gerätezuordnungen
vor dem Entfernen eines Eintrags sichern. Eine Änderung nur der
Benachrichtigungsziele oder der Entwarnungen erhält die laufende Steuerung.

Für die Anwesenheitserkennung in den Optionen einen Türkontakt (Ein = offen)
und mindestens einen hohen oder normalen Präsenzmelder wählen. Ein Melder
darf nur einmal vorkommen. Für Räume mit Haustieren empfiehlt sich „Nur
unterstützend“. Ein dauerhaft aktiver unterstützender Melder beendet keinen
Urlaub. Die Auswertung verändert keine Geräteeinstellungen.

- **Beobachten** bleibt an, bis Sie eine andere Betriebsart wählen. Es zeigt
  die vermutete Abwesenheit und schaltet den Urlaubsmodus nie selbst.
- **Automatisch** beginnt nach einem neuen Türzyklus. Nach 15 ruhigen Minuten
  wird die Abwesenheit getrennt ausgewertet. Das reguläre Verbrauchsprofil
  gilt weiter. Erst nach zwölf Stunden greift das Urlaubsprofil ab Abreise.
- Bei einem kurzen Besuch darf der Gast nach genau 30 Minuten gehen. Die
  spätere Leerstandsbestätigung zählt noch. Kommt jemand vor deren Abschluss
  erneut herein, läuft die Frist seit dem ersten Eintritt weiter.
- Wer Urlaub manuell einschaltet, behält die Kontrolle. Manuelles Ausschalten
  sperrt ein erneutes automatisches Einschalten auf derselben Reise. Beim
  Verlassen der Automatik bleibt ein laufender Urlaub manuell aktiv.

Die ausführliche Verbrauchskarte zeigt wirksames Profil, Entscheidungsgrund, Sperre und
nächste Prüfung. Die Melderdetails erklären ignorierte Impulse und Restzeiten.
Die [Fachspezifikation](F-PRESENCE.md) erläutert Neustart und Ausfälle.

### Laufenden Urlaub an die Automatik übergeben

1. Den manuell eingeschalteten Urlaub eingeschaltet lassen. Unter den
   Integrationsoptionen die Präsenz öffnen und **Automatisch** wählen.
2. Unter **Manuellen Urlaub übergeben** die Option **Bei der nächsten
   Türöffnung übergeben** auswählen. Melder, Kontakt und Zeiten kontrollieren.
3. Speichern und die Vormerkung in der Präsenzdiagnose prüfen. Das Profil
   muss weiter Urlaub und die Quelle bis zur Öffnung manuell anzeigen.

Ein bereits offener Kontakt und die Wiederherstellung nach dem Start zählen
nicht als Eintritt. Nach der nächsten bestätigten Öffnung überwacht die
Automatik die Besuchsdauer. Ein rechtzeitiger Ausgang darf die vollständige
Leerstandsprüfung auch nach Ende der 30 Minuten abwarten. Wer die Vormerkung
zurücknehmen will, wählt **Vorgemerkte Übergabe widerrufen** oder betätigt
den Urlaubsschalter manuell. Beobachten läuft ohne automatische Umstellung
weiter, solange diese Betriebsart gewählt ist.

## Betrieb nach einem Neustart

Die erste Planung kann schon vor dem Betriebsarchiv bereit sein. Im Attribut
`operation_report` des SOC-Prognosesensors bedeutet `restore_status: pending`,
dass die Historie noch geladen wird. Für eine vollständige Diagnose auf
`ready` und `persistence_ready: true` warten. Bei `failed` den Wert
`last_error` und das HA-Protokoll prüfen. Das vorhandene Archiv aufbewahren.
`restore_read_ms` und `restore_validate_ms` zeigen die Dauer von Lesen und
Prüfen in Millisekunden einschließlich der Wartezeit auf den jeweiligen
Hintergrundthread.

Ein Endlasttest sichert den alten Zustand vor dem ersten Auftrag.
„Warten auf Mindestpause“ bedeutet, dass ein früher aktiver Verbraucher
noch gesperrt ist. Währenddessen keine erneute Kalibrierung anstoßen.
Fremdbedienung, fehlende Schreibbestätigung oder Schutzabschaltung können
die Wiederherstellung abbrechen. Bei einem Fehler die Reparaturmeldung und
den tatsächlichen Gerätezustand prüfen. Ein gesendeter Schaltauftrag belegt
weder eine Kontaktstellung noch die elektrische Lastübernahme.

Für einen Browserexport die Benachrichtigung mit demselben HA-Konto öffnen.
Der Link gilt eine Stunde. Ohne Benutzerkontext bleibt der Export unter
`<config>/battery_manager/`. Früher öffentlich abgelegte Exporte auf
sensible Daten prüfen und nur selbst identifizierte Dateien entfernen.

## Architektur und Planung

Der reine Python-Kern unter `custom_components/battery_manager/core/` verarbeitet
unveränderliche Eingaben und liefert einen Plan. Er importiert Home Assistant
nicht. Die HA-Schicht liest Messungen und Prognosen, verwaltet Lernzustände,
prüft Freigaben und schaltet Aktoren. Die Dashboard-Karten erklären Plan und
Ausführung; eine Empfehlung ist noch keine Gerätebestätigung.

Die Reserveplanung berücksichtigt den vollständigen verfügbaren Prognosehorizont.
Alle enthaltenen Tage können benötigten PV-Speicherraum begründen. DC-Versorgung,
Batterieschutz und physische Ausführbarkeit begrenzen wirtschaftliche Entscheidungen.
Zusatzlasten dürfen keinen zusätzlichen Netzbezug verursachen. Marktpreise
verteilen verfügbare Energie. Sie erzeugen kein zusätzliches Entnahmebudget.

Marktbericht und Quellenübersicht zeigen die bekannten Preiszeiträume in
der Zeitzone von Home Assistant. Liegen Preise für 09 bis 10 Uhr und für
11 bis 12 Uhr vor, steht die Stunde dazwischen als Preislücke in beiden
Berichten. Ein Strich beim aktuellen Wert bedeutet in dieser Lücke, dass
kein Preis für diesen Zeitpunkt vorliegt. Er steht nicht für einen Preis
von null. Nach Ablauf einer gültigen Reihe bleiben die früheren Zeiträume
sichtbar. Die Planung fällt auf die reine Energiebetrachtung zurück.

Die erste Planung startet nach Einrichtung der Entities im Hintergrund.
Telemetrie wird über schnelle Aktualisierungen verarbeitet; relevante Änderungen
lösen vollständige Planung aus. Während CPU-Arbeit bleiben Schutzprüfungen aktiv.
Gemessene Planungsdauer erhöht ab v0.57.0 den Vorlauf der nächsten Planung.
Die Freigabe bleibt fünf Minuten gültig, auch wenn die Berechnung länger dauert.

Quellen: [Code-Map](ARCHITECTURE.md), [aktuelle Verträge](CURRENT_CONTRACTS.md),
[Reserve und DC-Markt](F-DC-PV-MARKET.md).

## Quellensteuerung mit 24 V und 48 V

Eine 24-V-Übergabe bestätigt zuerst die neue Quelle, wartet die gesamte
konfigurierte Überlappung und entfernt erst danach die bisherige Quelle.
Das gilt auch bei ausgefallenem oder unbekanntem Netz. Netzrückkehr während
der Übergabe erfordert eine erneute Prüfung. Die Verkabelung muss die vorgesehene
Überlappung unterstützen.

Verspätete eigene Rückmeldungen werden dem jeweiligen Aktorauftrag zugeordnet.
Der interne Quellenzustand folgt der Bestätigung. Wirtschaftliche DC-Vorgaben
eines gültigen Plans bleiben bei aktivem AC-SOC-Schutz erhalten; abgelaufene
Vorgaben werden verworfen. Ein neuer wirtschaftlicher Netzteilstart hat einen
SOC-Abstand von einem Prozentpunkt zur DC-Vorbereitungsgrenze. Bereits laufende
Haltung nutzt die ursprüngliche Grenze. Schutz, manuelle Vorgaben und PV-Rückkehr
haben weiterhin Vorrang.

Aktoren benötigen eindeutige Besitzer. Bei Kaskaden übernimmt der Kaskadenmanager
die zugeordneten Schalter. Fremdautomationen dürfen exklusiv besessene Aktoren
nicht parallel steuern. Für 48 V gelten der eigene Quellenvertrag und die
physische Versorgung; der 24-V-Überlappungsvertrag lässt sich nicht pauschal
auf eine andere Verdrahtung übertragen.

Quellen: [Quellensteuerung](CURRENT_CONTRACTS.md),
[Kaskaden](F-CASCADE-STORAGE.md), [Laststeuerung](LOAD_CONTROL.md).

## Verbrauchslernen und Messung

Beide Netzteile können getrennte Messungen für AC-Aufnahme und DC-Abgabe erhalten.
AC-Aufnahme wird aus dem gemessenen Hausverbrauch entfernt; DC-Abgabe wird dem
DC-Verbrauch wieder zugerechnet. Messgrenzen müssen dazu passen, damit Energie
nicht doppelt gezählt wird. Fehlende oder negative Messungen bei eingeschaltetem
Netzteil liefern unbekannte Stunden, keinen Nullverbrauch. Neue Zuordnungen
gelten ab ihrer Konfigurationsepoche und ergänzen keine verlorenen Altwerte.

Ein erfolgreicher Lernlauf beweist keine frischen Messungen. Diagnose und
Verbrauchskarte zeigen letzte verwertbare Beobachtung, Stundenabdeckung,
Ausschlussgründe und Profilreife. Die Karte warnt bei leerem Vortag oder
mindestens 48 Stunden alten beziehungsweise fehlenden Messungen.

Vor Stundenbeginn verwendete P50- und verfügbare P80-Prognosen werden mit
Tagesart und Quelle gespeichert. Später vervollständigte Recorderstunden
werden gegen diese Originalprognosen bewertet. Fehlende historische P80-Werte
werden nicht durch heutige Profile ersetzt. Prognosefehler aus wenigen,
selektiv messbaren Stunden sind kein vollständiger Wochenfehler.

Quellen: [Lernvertrag](CURRENT_CONTRACTS.md),
[Messkonfiguration und Abnahme](project-knowledge/05-anlage-und-betrieb-runbook.md).

## Betriebsdiagnose und Performance

Öffnen Sie **Betrieb** unter `/battery-manager/operations` oder den
Bereich **Qualität** in einer der fünf ausführlichen Karten. Die Zeitfenster
umfassen 24, 72 und 168 reale Stunden mit Minutengenauigkeit. Das Alter
einer Vergleichsreihe und die belegte Zeit mitlesen. Eine Lücke bei der
Erfassung ist keine beobachtete Betriebsunterbrechung. Unbekannte Werte
bleiben offen. Die Qualitätsauswertung erzeugt keine Benachrichtigungen.

- **Planung** zeigt den letzten gültigen Stand und den letzten Abbruch mit
  Eingabe, Phase und Zeitpunkt. Bei fehlenden Messwerten zuerst deren
  Verfügbarkeit und Einheit prüfen. Eine ältere Kurve dient als Referenz.
- **Vergleich** verwendet die zum Messzeitpunkt bereits veröffentlichte
  Prognose. Der SOC-Fehler steht in Prozentpunkten. Die Leistungsabweichung
  ist Prognose abzüglich Messung, der mittlere absolute Fehler ignoriert das
  Vorzeichen. AC bezieht sich auf den Wohnungsverbrauch ohne BM-Zusatzlasten.
  Dafür den passenden W- oder kW-Sensor für den Tagesvergleich zuordnen.
  Beim Bezug hat der explizite Bezugszähler Vorrang. Ohne diese Zuordnung
  kann der vorhandene saldierte Netzmesser den positiven Bezug liefern.
  Energiezähler und Schätzungen ersetzen keine Leistungsmeldung.
- **Versorgung** trennt Messqualität, bestätigte Quelle und Qualifikation
  einer Übernahme. Bei fehlenden Messungen die einzelnen Eingänge PV,
  Batterie und Netz prüfen. Die mittlere geschätzte Netzteilleistung gilt
  für das angezeigte erste Intervall. Ein Defizit in Wh nach Ende einer
  Schätzung ist eine Modellrechnung. Reale Unterversorgung braucht einen
  separaten Messnachweis. Ein Zustandswechsel allein erklärt keine Ursache.
- **Lernen** vergleicht abgeschlossene Messstunden mit der Prognose von vor
  Stundenbeginn. Kurze Abwesenheiten werden weiter getrennt ausgewertet.
- **Archiv** trennt die Hintergrunddauer von Warteschlange, Datenträger,
  Dekodierung, Rekonstruktion und Prüfung. Die CPU-Zeit ist in der Laufzeit
  enthalten. Die Zahl freigegebener Ereignisse gibt keine RAM-Größe an.

Der separate Qualitätsspeicher enthält Summen und Zähler. Die Zeit vor der
Installation und die Dauer eines Neustarts werden nicht nachträglich
ergänzt. Bei einem Speicherfehler das Original sichern und das HA-Protokoll
prüfen. Die Steuerung läuft unabhängig von dieser Diagnose weiter.


Für eine Schaltanalyse Anforderungen, Gerätemeldungen, SOC, Netzstatus, PV und
den damaligen Plan gemeinsam prüfen. Serviceerfolg allein beweist weder
Gerätezustand noch elektrische Unterbrechungsfreiheit. Telemetrie kann sehr kurze
Spannungsereignisse übersehen.

Planungsdauer, Prozess-CPU und VM-Auslastung sind unterschiedliche Messgrößen.
v0.57.0 vermeidet wiederholte Reservevorbereitung und ungenutzte Quellenproben.
Ein instrumentierter lokaler Replay benötigte 27,5 % weniger Prozess-CPU bei
gleicher Energiebilanz. Das ist keine nach Installation gemessene HA-Beschleunigung.
Die Ursache früherer HA-Speicherüberläufe bleibt offen.

Untersuchungen und ihre Grenzen stehen im [Untersuchungsindex](investigations/README.md).
Einzelentscheidungen bleiben nur innerhalb der tatsächlichen Archivgrenzen
erhalten; eine Kompression stellt verlorene Historie nicht wieder her.

## Entwicklung und Release

Aktuelle Befehle und Releasefolge stehen in [CONTRIBUTING](../CONTRIBUTING.md).
Der Kern hat 100 % Line-Coverage; Gesamtprojekt und jedes HA-Modul benötigen
mindestens 95 %. Tests kontrollieren produktive Verzögerungen mit virtueller Zeit.
Beabsichtigte Planneränderungen benötigen geprüfte Golden-Snapshots.

Vor Veröffentlichung wird der exakte Commit mit dem vorgesehenen Tag validiert.
Das veröffentlichte Release wird erneut geprüft. HACS verwendet den Release-Tag;
Installation und HA-Neustart erfolgen getrennt beim Betreiber. Ein GitHub-Release
ist kein Nachweis einer Installation oder erfolgreichen Anlagenabnahme.
