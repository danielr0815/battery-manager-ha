# Betriebsleitfaden

## Inbetriebnahme von 0.80.0

1. Vor dem Update die verschlüsselte Sicherung einschließlich der HA-Datenbank
   prüfen. Version, aktive Betriebsart, laufende Aufträge und die Wahl am
   Urlaubsschalter festhalten. Die Installation setzt die gemeinsame
   [Release-Abnahme](../anforderungen/abnahme.md#fassung-13-für-0800) voraus.
2. Den verifizierten Release installieren und Home Assistant kontrolliert neu
   starten. Unter dem Gerät der Integration zuerst **Planungszustand** und
   **Letzter gültiger Plan** prüfen. Der erste gültige Plan kann erscheinen,
   während **Archivzustand** noch **Wird geladen** zeigt. Auf archivierte Daten
   erst nach erfolgreicher Wiederherstellung und Prüfung zurückgreifen.
3. SOC-Prognose, aktuelle Quellenrückmeldungen, Laufaufträge, Historie und
   die Anzeige **Betriebsqualität** auf den Karten mit dem Zustand vor dem
   Wechsel vergleichen. Ortstests zu Netzausfall, Schutz und Kalibrierung
   bleiben simuliert. Bei kritischer Abweichung die Inbetriebnahme stoppen
   und Sicherung, geprüften kompatiblen Stand und bestehende
   Schaltverpflichtungen für den Rückfall erhalten.
4. Nach 24, 72 und 168 Stunden die jeweils beobachtete Zeit, Lücken,
   Fehlerabdeckung, Verwerfungen und Archivzustand lesend prüfen. Ein
   Standortvergleich ist aussagekräftig, wenn Messgrenzen, Abdeckung und
   Prognosebezug zusammenpassen. Prognostizierte Einsparungen bleiben
   getrennt von gemessenen Ergebnissen.

### Geschützten manuellen Urlaub übergeben

Den **Urlaubsmodus** eingeschaltet lassen. In den Integrationsoptionen
**Anwesenheit und Urlaub** mit dem verwendeten Türkontakt und dem Modus
**Automatisch** öffnen. Unter **Manuellen Urlaub übergeben** die Option
**Bei der nächsten Türöffnung übergeben** auswählen und speichern.
Ein normaler Wechsel nach **Automatisch** bewahrt die manuelle Wahl.

Solange die Karte **Urlaubsübergabe wartet auf eine Türöffnung** meldet,
liegt die Schalthoheit beim Betreiber. Die tatsächliche Flanke von geschlossen
zu offen am gewählten Kontakt verbraucht die Vormerkung einmalig. Beim Start
bereits offene Türen, Initialisierung, angenommene und wiederhergestellte Werte
sowie ein Übergang von unbekannt oder nicht verfügbar auf offen lassen die
Vormerkung bestehen. Ein neuer gültiger Türzyklus kann auch nach einem Neustart
übernehmen. **Vorgemerkte Übergabe widerrufen** zieht den Auftrag zurück.
Eine manuelle Betätigung des Urlaubsschalters übernimmt die Hoheit wieder,
auch bei erneutem Einschalten.

Nach der Übergabe gilt das Urlaubsprofil während der Besuchsprüfung weiter.
Passende Melderaktivität bis fünf Sekunden vor oder nach der Türöffnung
zählt für den Eintritt. Ein rechtzeitiger Ausgang einschließlich der
eingestellten Besuchsfrist und danach belegter Leerstand erhalten den
Urlaub. Erst hinreichend bestätigte längere Rückkehr hebt das Profil auf.
Seit der Türöffnung beobachtete Intervalle ergänzen vorhandene manuelle
Zeiten ohne Doppelzählung. Kurze Abwesenheiten allein verlängern den
Planungshorizont nicht. [Urlaubsvertrag](../F-080.md#b--spezifikation-für-urlaub-und-lernen)

### Planung, Versorgung und Betriebsqualität lesen

| Anzeige | Wofür sie verwendet wird |
|---|---|
| **Planungszustand** | Zeigt Gültigkeit, ausstehende Messwerte, Neuberechnung, Ablauf oder Fehler. Grund, betroffene Eingabe, letzte Aktivierung, Laufzeit und Erholung helfen beim zeitlichen Abgleich. Bei verworfenem Plan bleibt der numerische Prognosewert unverfügbar. |
| **Betriebsqualität** | Zeigt für 24, 72 und 168 reale Stunden beobachtete Zeit, Unterbrechungen, Verwerfungen, Messabdeckung und Abweichungen zur damals veröffentlichten Prognose. Leere Kennzahlen stehen für fehlenden Nachweis. Beobachtungs- und Vergleichszeiten haben eigene Nenner. |
| **Versorgung** | Zeigt PV-, Batterie- und Bezugsleistung mit Rollen, Alter und Einheit. Batterieentladung ist negativ, Netzbezug positiv. Die physischen Rückmeldungen von 24-V-Netzteil, DC/DC-Wandler und 48-V-Netzteil sind separat von der PV-Qualifikation zu lesen. |
| **Netzteilschätzung und Defizit** | Die 48-V-Schätzung setzt die bestehende Mindestbeobachtung voraus. Sie ist eine bedingte Betriebsprognose. Die Defizite geben simulierte Fehlenergie in Wh und deren UTC-Intervalle an, einschließlich des Abschnitts nach Ablauf der Schätzung. Der Widerruf übernimmt die konservative Bilanz. Die Schaltfreigabe folgt D1 bis D3 und den bestehenden Schutzverträgen. |
| **Abweichung** | SOC wird in Prozentpunkten, AC-Verbrauch und Netzbezug in Watt gezeigt. Die gerichtete Abweichung ist Prognose minus Messung. Der mittlere absolute Fehler und die Messabdeckung ergänzen den Vergleich. Der AC-Vergleich zieht separat geplante Zusatzlasten ab. |

Die fünf Karten verwenden denselben aufklappbaren Abschnitt
**Betriebsqualität**. Die Entitäten **Planungszustand** und
**Prognoseverfügbarkeit (24 h)** bleiben bei einem Planfehler erreichbar.
Ein unbrauchbarer expliziter Bezugszähler bleibt als solcher sichtbar. Ein
geeigneter saldierter Gesamt-Netzmesser dient nur bei fehlender separater
Bezugszuordnung als Ersatz. Einspeisung entspricht dabei null Bezug.
[Betriebsqualitätsvertrag](../F-080.md#c--spezifikation-für-betriebsqualität-und-karten)

## Bestehender Betriebsleitfaden ab 0.56.0

Dieser Leitfaden verwendet neutrale Beispiele. Maßgeblich sind
[aktuelle Verträge](../CURRENT_CONTRACTS.md), der
[DC-Featurevertrag](../F-DC-PV-MARKET.md) und
[CONTRIBUTING](../../CONTRIBUTING.md). Frühere anlagenspezifische Befunde sind
historische Untersuchungen; sie sind keine allgemeine Installationsanleitung.

## Messung und Konfiguration

PV, Hausverbrauch und Netzteile liegen am gemeinsamen saldierenden Netzanschluss.
Hauslastmessung und konfigurierte Zusatzlasten dürfen nicht doppelt gebucht werden.
Beispiel: `sensor.house_power` für Hauslast, `sensor.pv_power` für PV,
`sensor.grid_power` für saldierte Netzleistung (Bezug positiv, Export negativ).
Der alternative Live-AC-Pfad benötigt alle drei vorzeichenbehafteten Messungen:
Netz, Inverter-AC-Eingang und Inverter-AC-Ausgang. DC-Leistung kommt beispielsweise
von `sensor.dc_load_power`; fehlt eine frische Messung, wird die Prognose plus
Verbrauchspuffer-Wh / eine feste Stunde verwendet.

Zusatzlasten außerhalb der Hauslastmessung erhalten `in_house_measurement: false`.
Ein Aktor gehört genau zu einer normalen Last, Kaskade oder Versorgung. Beispiel:
`switch.psu_24v`, `switch.psu_48v`, `switch.dc_converter`. Fremdautomationen dürfen
exklusiv besessene Aktoren nicht schalten. Bei vorhandenen doppelten Zuordnungen
zeigt Home Assistant eine Reparatur; betroffene Zusatzlasten können nicht starten.
Reine Lastaktoren werden geordnet freigegeben, Versorgungsschalter bleiben beim
Quellenbesitzer. Entferne die doppelte Zuordnung in den betreffenden Optionen.

## Planung nachvollziehen

Der gesamte verfügbare Prognosehorizont bestimmt den Reserveplan. Wirtschaftliche
Netzteilhaltung erhält SOC, wenn DC-Entnahme keinen benötigten PV-Speicherraum
schafft. PV übernimmt DC vorrangig, sobald Leistung, Verluste und Schutz dies
zulassen; auch eine volle Batterie verhindert die Versorgung nicht. Teil-PV
berechtigt zu keiner zusätzlichen Batterieentnahme.

Vorhandene DC-Entnahme kann zwischen netto ladenden PV-Phasen in teure Intervalle
verschoben werden. Der Marktschalter steuert diese Verteilung; hohe Preise erhöhen
weder DC-Budget noch AC-Freigabe. Ohne Budget können Netzteile auch im Peak laufen.
Die Karte erklärt PV-Versorgung, Peak-Versorgung oder SOC-Erhaltung und zeigt
verfügbares/verschobenes DC-Budget in Wh. Manuelle Vorgaben und Batterieschutz
behalten Vorrang. Die Vorschau ist ein geplanter Zustand, keine Gerätebestätigung.

## Sichere Quellenübergabe

Vor jedem Entfernen einer Quelle werden Planrevision, Gültigkeit, PV, SOC und
Netzbedingungen erneut geprüft. Bei 24 V wird die neue Quelle bestätigt, der
konfigurierte Überlappungszeitraum eingehalten und erst dann die alte entfernt.
Verzögerte Bestätigungen sind keine dauerhafte Freigabe. Bei Wolken oder veralteten
Messwerten übernimmt der gültige Plan; notwendiger Batterieschutz wartet nicht
auf eine wirtschaftliche Mindestschaltfrist. Fehlgeschlagene Rückkehr bleibt
als ausstehend diagnostiziert und wird erneut versucht.

## Installation und Abnahme

1. Konfiguration sichern; aktuellen veröffentlichten GitHub-Release über HACS
   installieren und Home Assistant neu starten. Ein lokaler Releasekandidat
   oder ein Commit auf `main` ist noch kein ausgeliefertes Update.
2. Zuordnung, Schutzschwellen, SOC und Messvorzeichen in Vorschau/Diagnose prüfen.
   24-V-Übergabe erst nach anlagenseitig geprüfter Verkabelung freigeben.
3. Optional Automatik aktivieren; bestätigte Quellenwechsel, Wolkenrückkehr,
   Schutz und Mindestschaltzeiten beobachten.
4. Bei Kaskaden Root→Leaf und Endlast konfigurieren. Nur Root erhält Input-Control.
   Fehlerursache vor Fault-Reset und bewusstem AUS→AN beheben. `shared` bedeutet
   nach einer Fremdänderung vollständige Übergabe an den anderen Besitzer.

Live-Prüfungen von Coding-Agenten erfolgen ausschließlich über den lokal
verbundenen Playwright-MCP und eine bestehende Home-Assistant-Sitzung. Ist dieser
nicht verfügbar, wird die Live-Abnahme pausiert. Zugangsdaten, private Anschlüsse
oder Tokens gehören nicht in öffentliche Dokumentation.

## Diagnosen teilen

Home-Assistant-Diagnosen, Profilexporte und Planner-Aufzeichnungen enthalten
Entity-Namen, SOC, Verbrauch, Lastlaufzeiten und gelernte Haushaltsmuster.
Secret-Redaktion anonymisiert diese Daten nicht. Vor einer öffentlichen Meldung
Inhalt prüfen und private Details entfernen. Der anonymisierte Export ist ein
separates zukünftiges Feature. Bei Sicherheitsproblemen gilt
[SECURITY](../../SECURITY.md).
