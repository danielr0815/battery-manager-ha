# Battery Manager · Fachvertrag

<!-- Erzeugt mit python -m scripts.requirements build. Änderungen gehören in die verlinkten Quellen. -->

[Einstieg und Begriffe](README.md) · [Prüfregister](pruefregister.md) · [Pflege](pflege.md) · [Abnahme](abnahme.md)

Der Fachstatus steht bei der einzelnen Regel. B bezeichnet einen belegten Vertrag, I eine Rekonstruktion und E einen Vorschlag. Die zweite Angabe hält den historischen Umsetzungsstand fest. Ein Testverweis allein erteilt keine Freigabe.

- [Anwendungsfälle](#teil-1) · 80
- [Fachanforderungen](#teil-2) · 563
- [Architekturentscheidungen](#teil-3) · 132
- [Offene Punkte und zusätzliche Prüfungen](#teil-4) · 19

<a id="teil-1"></a>
## Anwendungsfälle

<a id="uc-0001"></a>
#### UC-0001 · Integration erstmals einrichten

[Quelle](anwendungsfaelle/01-anlage.md#uc-0001)

**Akteur** Einrichter, HACS und Home Assistant · Battery Manager

**Ziel** Einen identifizierbaren HA-Eintrag mit passenden Geräten erhalten

**Voraussetzungen** Home Assistant mit HACS, kompatibler Paketstand

**Auslöser** Installation und Öffnen des Einrichtungsdialogs

**Normalablauf** HACS installiert das Integrationspaket. Der Dialog speichert den Haupteintrag und legt Entitäten am richtigen HA-Gerät an. Der gewählte Lasttyp und eingerichtete Versorgungspfad bestimmen Optionen und Statusanzeigen.

**Fehlerpfade** Ein weiterer Haupteintrag wird abgelehnt. Abweichende Paketidentität und Version sind getrennt am Release zu prüfen.

**Ergebnis** Die Einrichtung ist über die Domain battery_manager erreichbar. Zuordnung und angebotene Entitäten entsprechen der konfigurierten Anlage.

**Anforderungen** [BM-ANL-001](#bm-anl-001), [BM-ANL-002](#bm-anl-002), [BM-ANL-003](#bm-anl-003), [BM-ANL-004](#bm-anl-004), [BM-ANL-005](#bm-anl-005), [BM-ANL-006](#bm-anl-006)

<a id="uc-0002"></a>
#### UC-0002 · Kaskade und Aktorrollen festlegen

[Quelle](anwendungsfaelle/01-anlage.md#uc-0002)

**Akteur** Einrichter und Home Assistant · Konfigurationsdialog

**Ziel** Einen physischen Aktor eindeutig zuordnen

**Voraussetzungen** Geordnete Kaskadenmitglieder und schaltbare Lastpfade bekannt

**Auslöser** Kaskade anlegen, Mitglied oder Endlast ändern

**Normalablauf** Der Dialog bewahrt die Mitgliederfolge und prüft das vorgeschlagene Gesamtsystem einschließlich einer andernorts zugeordneten Endlast.

**Fehlerpfade** Ein neuer Konflikt wird abgewiesen. Bei einer Altzuordnung bleibt der widersprüchliche automatische Pfad gesperrt und HA meldet Reparaturbedarf.

**Ergebnis** Die gültige Konfiguration behält ihre Reihenfolge und ausschließlich eindeutig zugeordnete Aktoren erhalten automatische Aufträge.

**Anforderungen** [BM-ANL-007](#bm-anl-007), [BM-ANL-008](#bm-anl-008), [BM-ANL-009](#bm-anl-009), [BM-ANL-010](#bm-anl-010), [BM-ANL-025](#bm-anl-025), [BM-ANL-027](#bm-anl-027)

<a id="uc-0003"></a>
#### UC-0003 · Bestehende Quellen selektiv ändern

[Quelle](anwendungsfaelle/01-anlage.md#uc-0003)

**Akteur** Einrichter und Home Assistant · Konfigurationsdialog

**Ziel** Messrollen erneuern und übrige Einstellungen erhalten

**Voraussetzungen** Geladener Haupteintrag mit vorhandenen PV-, SOC- oder Leistungseingängen

**Auslöser** Neukonfiguration, Optionen oder Speicherdialog öffnen

**Normalablauf** Vorbelegte Quellen und optionale Messrollen prüfen, neue Bindungen speichern oder einzelne Bindungen ausdrücklich leeren. Für die Flussanzeige lassen sich der Austausch am Batterieanschluss sowie Eingang und Ausgang des DC/DC-Wandlers unabhängig wählen. Tagesherkunft genügt dem Dialog auch ohne Stundenwerte.

**Fehlerpfade** Eine nicht geänderte Rolle behält ihren Wert. Ein leeres optionales Leistungsfeld entfernt die frühere Bindung tatsächlich und ein gelöschtes Limit verschwindet aus dem Eintrag. Ein übersprungener gesamter Speicherschritt behält die bisherigen Felder.

**Ergebnis** Derselbe Eintrag verwendet nach erneutem Laden nur die beabsichtigten Änderungen.

**Anforderungen** [BM-ANL-011](#bm-anl-011), [BM-ANL-012](#bm-anl-012), [BM-ANL-013](#bm-anl-013), [BM-ANL-014](#bm-anl-014), [BM-ANL-026](#bm-anl-026), [BM-ANL-028](#bm-anl-028)

<a id="uc-0004"></a>
#### UC-0004 · Grenzen und Freigabeoptionen speichern

[Quelle](anwendungsfaelle/01-anlage.md#uc-0004)

**Akteur** Einrichter und Home Assistant · Konfigurationsdialog

**Ziel** Widerspruchsfreie Schutz- und Aktorgrenzen festlegen

**Voraussetzungen** Lasttyp und Versorgungsmodus ausgewählt

**Auslöser** Dialog mit SOC, Hysterese, PV-Fenster, Einspeisung oder Eingangssteuerung bestätigen

**Normalablauf** Die Konfiguration validiert Grenzreihenfolgen und prüft benötigte Sensoren, getrennte Aktoren und den Einspeise-Mindest-SOC.

**Fehlerpfade** Eine ungültige Kombination meldet den zugehörigen Feldfehler und wird nicht gespeichert.

**Ergebnis** Nur eine zulässige Kombination wird wirksam.

**Anforderungen** [BM-ANL-015](#bm-anl-015), [BM-ANL-016](#bm-anl-016), [BM-ANL-017](#bm-anl-017), [BM-ANL-018](#bm-anl-018), [BM-ANL-019](#bm-anl-019), [BM-ANL-024](#bm-anl-024)

<a id="uc-0005"></a>
#### UC-0005 · Altanlage nach Upgrade laden

[Quelle](anwendungsfaelle/01-anlage.md#uc-0005)

**Akteur** Home Assistant und Einrichter · Migration

**Ziel** Bisherige Betreiberwahl durch Migration erhalten

**Voraussetzungen** Älterer Konfigurationseintrag

**Auslöser** Einrichtung nach Aktualisierung

**Normalablauf** Bekannte Eintragsversion lesen, ausdrückliche Schwellen übernehmen, fehlende absolute Werte ableiten und fehlendes Speicherziel deaktiviert lassen.

**Fehlerpfade** Eine unbekannte künftige Hauptversion wird zurückgewiesen.

**Ergebnis** Die migrierte Anlage behält explizite Einstellungen und nutzt abgeleitete Werte nur für bisher fehlende Felder.

**Anforderungen** [BM-ANL-020](#bm-anl-020), [BM-ANL-021](#bm-anl-021), [BM-ANL-022](#bm-anl-022), [BM-ANL-023](#bm-anl-023)

<a id="uc-0006"></a>
#### UC-0006 · HA-Konfigurationseintrag dauerhaft entfernen

[Quelle](anwendungsfaelle/01-anlage.md#uc-0006)

**Akteur** Betreiber und Home Assistant · Datenhaltung

**Ziel** Den Eintrag sicher stilllegen und seine Daten entsprechend offener Rückstellpflichten entfernen

**Voraussetzungen** Vorhandener Eintrag mit eigenen Laufzeit- und Lernprofildaten

**Auslöser** Entfernen des Eintrags in Home Assistant

**Normalablauf** Einen regulären Reload zunächst mit wiederherstellbaren Daten prüfen. Beim dauerhaften Entfernen Laufzeit- und Lernprofilspeicher der betroffenen ID entfernen.

**Fehlerpfade** Reload erhält die Daten. Verweigert eine Rückstellpflicht das Entladen und HA entfernt den Eintrag trotzdem, endet die normale Bedienung. Ein noch verfügbarer Controller überwacht nur die bestehende Rückstellung. Ohne ihn bleibt das Journal lesbar.

**Ergebnis** Nach Entfernung fehlen Laufzeit- und Lernprofilspeicher. Bei erzwungener Entfernung behält eine offene Rückstellung die Reservierung und ihre Nachweise. Bestätigter Abschluss in derselben HA-Sitzung führt zur Löschung und gibt den bisherigen Besitzer frei.

**Anforderungen** [BM-ANL-029](#bm-anl-029)

<a id="uc-0066"></a>
#### UC-0066 · Netzladung oder AC-Sperre einrichten

[Quelle](anwendungsfaelle/01-anlage.md#uc-0066)

**Akteur** Einrichter und Home Assistant

**Ziel** Nur bewusst konfigurierte Netzlade- oder Sperrfunktionen aktivieren

**Voraussetzungen** Zuordnungen für Standort, Speicher und gewünschte Aktoren

**Auslöser** Netzladeoptionen ändern

**Normalablauf** 1. Vor Übernahme der AC-Ladesperre den bisherigen konkurrierenden Regler außerhalb der Integration beenden. 2. Die Übernahme bestätigen und die gezielte Netzladung separat freigeben, falls gewünscht. 3. Saldierte Netzleistungsquelle, weitere Pflichtrollen und Grenzen prüfen. 4. Optionen speichern.

**Fehlerpfade** Eine fehlende Pflichtrolle oder ein unzulässiger Grenzwert sperrt das Speichern. Ohne Übernahmebestätigung sendet der Manager keine regulären Schaltbefehle.

**Ergebnis** Die gewählten Funktionen werden mit den bestätigten Zuordnungen geladen. Der frühere Automationszustand hat keinen Einfluss auf die Freigabe. Sind beide Freigaben abgewählt, bearbeitet die Steuerung nur bereits belegte eigene Rückstellpflichten.

**Anforderungen** [BM-ANL-030](#bm-anl-030), [BM-ANL-031](#bm-anl-031), [BM-ANL-032](#bm-anl-032), [BM-ANL-033](#bm-anl-033)

<a id="uc-0007"></a>
#### UC-0007 · PV-Publikation einem Planungstag zuordnen

[Quelle](anwendungsfaelle/02-signale.md#uc-0007)

**Akteur** PV-Prognoseanbieter und Home Assistant · Planung und Ausführung

**Ziel** Nutzbare Tages- und Stundenwerte mit erkennbarer Aktualität verwenden

**Voraussetzungen** Gebundene PV-Sensoren und HA-Zeitzone

**Auslöser** Neue Publikation, Mitternacht oder Quellenausfall

**Normalablauf** Tageswert anhand des lokalen Publikationsdatums und Versatzes zuordnen. Gültige Median- und Quantilwerte derselben Publikation zusammenführen und vor einer Aktion erneut prüfen.

**Fehlerpfade** Defekte Stundenwerte einzeln verwerfen und bei Bedarf aus belegten Tagesdaten ableiten. Ausgefallene Tagesquelle höchstens 72 reale Stunden nachhalten. Fehlender heutiger Anker wird Schutzgrund.

**Ergebnis** Für jeden Planungstag ist der nutzbare PV-Stand bestimmt. Verlorene Evidenz trägt keinen Start.

**Anforderungen** [BM-SIG-002](#bm-sig-002), [BM-SIG-003](#bm-sig-003), [BM-SIG-004](#bm-sig-004), [BM-SIG-005](#bm-sig-005), [BM-SIG-006](#bm-sig-006), [BM-SIG-007](#bm-sig-007), [BM-SIG-008](#bm-sig-008)

<a id="uc-0008"></a>
#### UC-0008 · Messqualität und Ausfallzustand bewerten

[Quelle](anwendungsfaelle/02-signale.md#uc-0008)

**Akteur** Home Assistant und gebundene Messgeräte · Messwache

**Ziel** Sensorsignale nur für ihre belegte Rolle verwenden

**Voraussetzungen** Zugeordnete Messwerte für Anlage, SOC und PV

**Auslöser** Neue Meldung, Zeitablauf oder unveränderter SOC trotz Energiefluss

**Normalablauf** Einheit, Wertebereich, Herkunft und Frische je Rolle auswerten. Letzten gültigen Haus-SOC nur für den vereinbarten Planungsersatz halten.

**Fehlerpfade** Keine gültige Meldung, belegtes Einfrieren oder fortgesetzter Verlust von Tages-PV oder SOC aktiviert den zugehörigen Wächter.

**Ergebnis** Datenersatz, realer Messwert und Schutzstatus bleiben unterscheidbar.

**Anforderungen** [BM-SIG-009](#bm-sig-009), [BM-SIG-010](#bm-sig-010), [BM-SIG-028](#bm-sig-028), [BM-SIG-029](#bm-sig-029)

<a id="uc-0009"></a>
#### UC-0009 · AC-Restlast bestimmen und nach Quelle absichern

[Quelle](anwendungsfaelle/02-signale.md#uc-0009)

**Akteur** Home Assistant, AC-Messgeräte und Wechselrichter · Live-AC

**Ziel** Mit belastbarer Restlast schnelle Freigaben bewerten

**Voraussetzungen** Direkte AC-Messrollen oder vollständige indirekte Messung

**Auslöser** Neuen AC-Status erfassen oder eine Quelle neu konfigurieren

**Normalablauf** Vollständigen Dreisatz bei direkter Messung verwenden und Restlast nichtnegativ begrenzen. Ohne direkte Bindung die dafür vorgesehene Hauslast- und PV-Ableitung verwenden. SOC und Netzstatus auf Frische prüfen.

**Fehlerpfade** Eine einzelne direkte Bindung aktiviert die direkte Prüfung. Teilwerte können nicht still durch den indirekten Modus ersetzt werden.

**Ergebnis** Restlast ist nur mit gültigem Messsatz verwendbar. Direkte Bindungen lassen sich einzeln löschen.

**Anforderungen** [BM-SIG-011](#bm-sig-011), [BM-SIG-012](#bm-sig-012), [BM-SIG-013](#bm-sig-013), [BM-SIG-014](#bm-sig-014), [BM-SIG-015](#bm-sig-015)

<a id="uc-0010"></a>
#### UC-0010 · Gelieferte Energie von Schaltbereitschaft trennen

[Quelle](anwendungsfaelle/02-signale.md#uc-0010)

**Akteur** BMS, Netzteile und Home Assistant · Prognose

**Ziel** Eine belastbare erwartete SOC-Entwicklung anzeigen

**Voraussetzungen** Bestätigter Quellenpfad und zugeordnete Leistungsmessung

**Auslöser** Betriebskurve aus vollständigem Sicherheitsplan ableiten

**Normalablauf** Netzteilaufnahme und -abgabe örtlich und zeitlich zuordnen. Eine konfigurierte direkte 48-V-Messung bevorzugen. Für Nettoentladung nur das gemeinsame Originalfenster bei belegtem Quellenzustand und geeigneter PV-Lage verwenden.

**Fehlerpfade** Fehlende Direktmessung, Topologiebruch oder unvollständiges Messfenster liefert keinen zusätzlichen Leistungsbeleg. Live-AC-Portmessungen sind für den Akku-Nachweis kein Ersatz.

**Ergebnis** Nur physisch vergleichbare Teilschritte erhalten belegte Änderungen der Betriebserwartung.

**Anforderungen** [BM-SIG-016](#bm-sig-016), [BM-SIG-017](#bm-sig-017), [BM-SIG-018](#bm-sig-018), [BM-SIG-019](#bm-sig-019), [BM-SIG-020](#bm-sig-020), [BM-SIG-021](#bm-sig-021), [BM-SIG-022](#bm-sig-022), [BM-SIG-026](#bm-sig-026)

<a id="uc-0011"></a>
#### UC-0011 · Alternatives Netzbezugsfenster belegen

[Quelle](anwendungsfaelle/02-signale.md#uc-0011)

**Akteur** Standortzähler, BMS und Home Assistant · Prognose

**Ziel** Eine Netzbezugsprojektion anhand Standortmessungen tragen

**Voraussetzungen** Qualifizierte saldierte Standortmessung und Batteriesignale

**Auslöser** Ein geeigneter Netzbezugsabschnitt wird beobachtet

**Normalablauf** Herkunft der Eingänge prüfen und den Bezug über dem im Vertrag bestimmten größeren Bedarf für 30 Minuten belegen. Batterieruhe und kurze Entladeimpulse gegen ihre separaten Grenzen prüfen.

**Fehlerpfade** Unbekannte oder ungeeignete Quellen und Unterbrechungen entwerten das Fenster.

**Ergebnis** Der alternative Beleg ist für seinen qualifizierten Abschnitt nutzbar. Die Anzeige macht daraus keine Freigabe.

**Anforderungen** [BM-SIG-023](#bm-sig-023), [BM-SIG-024](#bm-sig-024), [BM-SIG-025](#bm-sig-025), [BM-SIG-027](#bm-sig-027)

<a id="uc-0067"></a>
#### UC-0067 · Netzlademessungen nachweisen

[Quelle](anwendungsfaelle/02-signale.md#uc-0067)

**Akteur** Home Assistant und Messgeräte

**Ziel** Verwendbare Zustände und Leistung für die Regelung erkennen

**Voraussetzungen** Zugeordnete Messrollen

**Auslöser** Neue Meldung oder turnusmäßige Prüfung

**Normalablauf** 1. Aktualität und Herkunft prüfen. 2. Netzsaldo, weitere Leistungswerte und Schaltzustände validieren. 3. Gültige Daten zur Berechnung weitergeben.

**Fehlerpfade** Fehlende, ungültige oder veraltete Messungen und erkennbare Meldelücken von mehr als 30 Sekunden beenden laufende Beobachtungszeiten. Das gilt auch bei Erholung vor der nächsten turnusmäßigen Prüfung.

**Ergebnis** Nur einschlägige, gültige Beobachtungen tragen eine Freigabe.

**Anforderungen** [BM-SIG-030](#bm-sig-030), [BM-SIG-031](#bm-sig-031), [BM-SIG-032](#bm-sig-032)

<a id="uc-0012"></a>
#### UC-0012 · Planungsraster und gebundene Eingänge aufbauen

[Quelle](anwendungsfaelle/03-planung.md#uc-0012)

**Akteur** Home Assistant, PV-Prognoseanbieter und Verbrauchsmessung · Planung

**Ziel** Einen physikalisch und zeitlich konsistenten Horizont abbilden

**Voraussetzungen** HA-Zeit, PV- und Verbrauchsevidenz

**Auslöser** Aufnahme der Planungsdaten

**Normalablauf** Zeitstempel und Werte prüfen, reale Teilintervalle an lokalen Grenzen bilden, Energie zuordnen und Einheiten normieren. Synthetische Tage aus zulässigen Quellen bilden und deren Energiemenge vor der Kappung erhalten.

**Fehlerpfade** Ungültige Werte werden abgewiesen. Eine fehlende zukünftige Tagessumme begrenzt die Ableitung auf belegte Slots. Daten einer fremden Bindung werden verworfen.

**Ergebnis** PV und Verbrauch liegen auf demselben realen Raster mit nachvollziehbarer Datenherkunft.

**Anforderungen** [BM-PLAN-001](#bm-plan-001), [BM-PLAN-002](#bm-plan-002), [BM-PLAN-003](#bm-plan-003), [BM-PLAN-006](#bm-plan-006), [BM-PLAN-007](#bm-plan-007), [BM-PLAN-008](#bm-plan-008), [BM-PLAN-060](#bm-plan-060)

<a id="uc-0013"></a>
#### UC-0013 · Prognoseunsicherheit über den Tag tragen

[Quelle](anwendungsfaelle/03-planung.md#uc-0013)

**Akteur** PV-Prognoseanbieter und Home Assistant · Planung

**Ziel** Vorentnahme und PV-Chance getrennt abschätzen

**Voraussetzungen** Nutzbare PV-Publikation mit optionalen Quantilen

**Auslöser** Stressprüfung oder Einschätzung verfügbarer PV

**Normalablauf** Gültige stündliche Bänder heranziehen und Lücken mit dem vereinbarten Ersatz behandeln. Vorentnahme auf dem niedrigeren Pfad bewerten und PV-Chance aus oberem Pfad und lokalem Solarfenster ableiten.

**Fehlerpfade** Unvollständige Bänder werden als begrenzte Abdeckung ausgewiesen.

**Ergebnis** Je Kalendertag sind verwendete Quantile, Ersatz und Stresspfad nachvollziehbar.

**Anforderungen** [BM-PLAN-011](#bm-plan-011), [BM-PLAN-061](#bm-plan-061), [BM-PLAN-062](#bm-plan-062), [BM-PLAN-063](#bm-plan-063)

<a id="uc-0014"></a>
#### UC-0014 · Stündliches Verbrauchsprofil lernen

[Quelle](anwendungsfaelle/03-planung.md#uc-0014)

**Akteur** Home Assistant und zugeordnete Messgeräte · Profilpflege

**Ziel** Historische Grundlast samt Herkunft und Messgrenze abbilden

**Voraussetzungen** Recorder-Daten oder direkte Leistung je Messpfad

**Auslöser** Historie übernehmen oder Lernlauf starten

**Normalablauf** Reale Stundendauer und Messgrenzen nutzen, passende Geräteanteile und getrennte Netzteile bilanzieren, Zeit- und Anwesenheitstyp wählen. Vorläufige P50-Werte und reife P80-Werte getrennt führen. Gültige Eingänge altersgewichtet lernen und Profil mitsamt Bindung und Erfolgszeit übernehmen.

**Fehlerpfade** Ungültige Stunden erhalten den rollengerechten Ersatz. Abgelaufene und fremd gebundene Profile sind unbrauchbar. Fehler einer Gerätemessung reichen nur bis zu deren AC-Messgrenze.

**Ergebnis** Jede Stunde ist zeitlich korrekt und als gelernt, vorläufig, beibehalten oder statisch identifizierbar.

**Anforderungen** [BM-PLAN-013](#bm-plan-013), [BM-PLAN-014](#bm-plan-014), [BM-PLAN-015](#bm-plan-015), [BM-PLAN-075](#bm-plan-075), [BM-PLAN-076](#bm-plan-076), [BM-PLAN-077](#bm-plan-077), [BM-PLAN-078](#bm-plan-078), [BM-PLAN-079](#bm-plan-079), [BM-PLAN-081](#bm-plan-081), [BM-PLAN-082](#bm-plan-082), [BM-PLAN-083](#bm-plan-083), [BM-PLAN-084](#bm-plan-084), [BM-PLAN-085](#bm-plan-085), [BM-PLAN-093](#bm-plan-093)

<a id="uc-0015"></a>
#### UC-0015 · Verbrauchsunsicherheit in Betriebsreserve übersetzen

[Quelle](anwendungsfaelle/03-planung.md#uc-0015)

**Akteur** Betreiber, Home Assistant und Verbrauchsmessung · Planung

**Ziel** Belastbaren Puffer aus dem passenden Verbrauchspfad erhalten

**Voraussetzungen** Gespeichertes Profil und Reservekonfiguration

**Auslöser** Verbrauchsplan, Urlaub oder Prognoseauswertung

**Normalablauf** Im Urlaub das Abwesenheitsprofil verwenden. Bis zum ersten erwarteten Überschuss die P80-P50-Differenz pfadgerecht auf Speicherenergie umrechnen und begrenzen. Prognosefehler mit ursprünglicher P50 auswerten.

**Fehlerpfade** Ohne belastbares Band gilt der feste Puffer. Anhaltend gerichteter Fehler meldet Reparaturbedarf.

**Ergebnis** Der wirksame Puffer bleibt innerhalb der Konfiguration und Netzteilschutzschwellen bleiben eigenständig.

**Anforderungen** [BM-PLAN-080](#bm-plan-080), [BM-PLAN-086](#bm-plan-086), [BM-PLAN-087](#bm-plan-087), [BM-PLAN-088](#bm-plan-088), [BM-PLAN-089](#bm-plan-089), [BM-PLAN-090](#bm-plan-090), [BM-PLAN-091](#bm-plan-091), [BM-PLAN-092](#bm-plan-092)

<a id="uc-0016"></a>
#### UC-0016 · Hausbedarf und konservative Reserve zuerst absichern

[Quelle](anwendungsfaelle/03-planung.md#uc-0016)

**Akteur** Betreiber, BMS und Home Assistant · Planung

**Ziel** Pflichtversorgung vor optionalem Einsatz sichern

**Voraussetzungen** Gültige Verbrauchs- und Quellendaten, Reservekonfiguration

**Auslöser** Neuen Horizont berechnen

**Normalablauf** Manuellen Quellenbetrieb identisch bilanzieren. Über den gesamten Horizont zunächst DC und dann zulässige AC-Entnahme nach konservativer PV-Hülle, Verbrauchspuffer und SOC-Ziel zuweisen. Binäre AC-Freigaben und Netzteilbeiträge physisch bilanzieren.

**Fehlerpfade** Kandidaten mit weniger Flattern dürfen nur nach dem vollständigen Vergleich der bereits gebuchten Lasten und Einspeisung gewählt werden.

**Ergebnis** Hausversorgung und vorhandene Reserve sind nachvollziehbar gesichert. Energie ändert den SOC nur durch Ladung und Entnahme.

**Anforderungen** [BM-PLAN-017](#bm-plan-017), [BM-PLAN-018](#bm-plan-018), [BM-PLAN-019](#bm-plan-019), [BM-PLAN-020](#bm-plan-020), [BM-PLAN-021](#bm-plan-021), [BM-PLAN-022](#bm-plan-022), [BM-PLAN-023](#bm-plan-023), [BM-PLAN-024](#bm-plan-024), [BM-PLAN-025](#bm-plan-025), [BM-PLAN-026](#bm-plan-026), [BM-PLAN-033](#bm-plan-033), [BM-PLAN-064](#bm-plan-064)

<a id="uc-0017"></a>
#### UC-0017 · Marktbelegung begrenzt verbessern

[Quelle](anwendungsfaelle/03-planung.md#uc-0017)

**Akteur** Strompreisquelle, Home Assistant und Betreiber · Planung

**Ziel** Physisch geprüfte günstigere AC- und DC-Belegung finden

**Voraussetzungen** Konservative Referenz und belegte Preisintervalle

**Auslöser** Wirtschaftliche Suche starten

**Normalablauf** Preise der realen Intervalle verwenden und fehlende Preise neutral behandeln. Geeignete Einzel- und Paartausche vollständig gegen dieselbe Referenz simulieren.

**Fehlerpfade** Erreicht die Suche ihr Budget, bleiben ungeprüfte Alternativen kenntlich. Ein unvollständig geprüfter Kandidat verdrängt die sichere Referenz nicht.

**Ergebnis** Eine vollständig geprüfte Verbesserung ersetzt die Referenz innerhalb des gemeinsamen Simulationsbudgets.

**Anforderungen** [BM-PLAN-027](#bm-plan-027), [BM-PLAN-028](#bm-plan-028), [BM-PLAN-029](#bm-plan-029), [BM-PLAN-065](#bm-plan-065), [BM-PLAN-096](#bm-plan-096), [BM-PLAN-097](#bm-plan-097), [BM-PLAN-098](#bm-plan-098), [BM-PLAN-099](#bm-plan-099)

<a id="uc-0018"></a>
#### UC-0018 · Zusatzentnahme gegen feste Rückladung absichern

[Quelle](anwendungsfaelle/03-planung.md#uc-0018)

**Akteur** PV-Prognoseanbieter, Home Assistant und BMS · Planung

**Ziel** Hausversorgung zusätzlich ermöglichen und Erholung belegbar halten

**Voraussetzungen** Fester solarer Rückladetermin und vollständige AC-/DC-Verbrauchsdaten

**Auslöser** Zusätzlichen Entnahmekandidaten prüfen

**Normalablauf** Identischen Rückladetermin im nominalen und pessimistischen Pfad mit geschützter gebuchter Energie prüfen. Gemeinsames Budget für vollständige Gegenrechnungen einhalten.

**Fehlerpfade** Fehlende Verbrauchsabdeckung, unzureichende Rückladung oder ausgeschöpftes Budget sperrt eine nicht vollständig belegte Zusatzentnahme.

**Ergebnis** Zusatzenergie ist auf die nachgewiesene Rückladung beschränkt.

**Anforderungen** [BM-PLAN-030](#bm-plan-030), [BM-PLAN-031](#bm-plan-031), [BM-PLAN-032](#bm-plan-032), [BM-PLAN-066](#bm-plan-066), [BM-PLAN-067](#bm-plan-067)

<a id="uc-0019"></a>
#### UC-0019 · Flexible Lasten aus realem Überschuss buchen

[Quelle](anwendungsfaelle/03-planung.md#uc-0019)

**Akteur** Betreiber, Home Assistant und Lastgeräte · Planung

**Ziel** Optionalen Bedarf unter Schutz früherer Buchungen bedienen

**Voraussetzungen** Hausreferenz, Lastreihenfolge und bestätigte Lastfristen

**Auslöser** Neue Kandidaten für Direktüberschuss und zeitversetzte Nutzung

**Normalablauf** Geeigneten Direktüberschuss zuerst an energielimitierte Lasten vergeben, danach die spätesten zulässigen Kandidaten prüfen. Leistungs-, Bedarfs-, Zeit- und AC-Grenzen prüfen, gelernte Leistung mit Quellenwahl anwenden und die Buchung begründen.

**Fehlerpfade** Kandidaten mit zusätzlichem Bezug, unterlaufenen Füllgrenzen oder gefährdetem Haus- bzw. Lastdienst ablehnen. Feinere Raster erfordern echte Eingangsintervalle zur Abnahme.

**Ergebnis** Teilintervalle, verhinderter Export und wirksame Lastleistung sind rückverfolgbar. Bestätigte Pausen bleiben erhalten.

**Anforderungen** [BM-PLAN-034](#bm-plan-034), [BM-PLAN-035](#bm-plan-035), [BM-PLAN-036](#bm-plan-036), [BM-PLAN-037](#bm-plan-037), [BM-PLAN-038](#bm-plan-038), [BM-PLAN-040](#bm-plan-040), [BM-PLAN-041](#bm-plan-041), [BM-PLAN-042](#bm-plan-042), [BM-PLAN-043](#bm-plan-043), [BM-PLAN-044](#bm-plan-044), [BM-PLAN-045](#bm-plan-045), [BM-PLAN-050](#bm-plan-050), [BM-PLAN-051](#bm-plan-051), [BM-PLAN-052](#bm-plan-052), [BM-PLAN-070](#bm-plan-070), [BM-PLAN-071](#bm-plan-071), [BM-PLAN-072](#bm-plan-072), [BM-PLAN-074](#bm-plan-074)

<a id="uc-0020"></a>
#### UC-0020 · Vorentnahmeblock bis zum Wiederauffüllen prüfen

[Quelle](anwendungsfaelle/03-planung.md#uc-0020)

**Akteur** Betreiber, PV-Prognoseanbieter und BMS · Planung

**Ziel** Später verloren gehenden PV-Überschuss physisch nutzbar machen

**Voraussetzungen** Erkennbarer Tagespeak und zulässiges Lastziel

**Auslöser** Kandidat für zeitverschobene Last

**Normalablauf** Dasselbe lokale Überschussfenster und den ersten relevanten Peak heranziehen. Erweiterung, Erholungsfenster, Wirkungsgrad und Blockstabilität prüfen.

**Fehlerpfade** Fehlendes PV-Fenster bei energielimitierter Last, ungesicherte Wiederauffüllung oder nicht ausreichende Stabilität verhindern die Freigabe.

**Ergebnis** Nur ein belegter Block gelangt bis zur Ausführung.

**Anforderungen** [BM-PLAN-039](#bm-plan-039), [BM-PLAN-046](#bm-plan-046), [BM-PLAN-047](#bm-plan-047), [BM-PLAN-048](#bm-plan-048), [BM-PLAN-049](#bm-plan-049), [BM-PLAN-068](#bm-plan-068), [BM-PLAN-069](#bm-plan-069)

<a id="uc-0021"></a>
#### UC-0021 · Export und Lastlauf zeitlich übergeben

[Quelle](anwendungsfaelle/03-planung.md#uc-0021)

**Akteur** Home Assistant, Netzbezugsmessung und Lastaktoren · Planung und Ausführung

**Ziel** Belastbare Planabschnitte bis zur nächsten gültigen Publikation verwenden

**Voraussetzungen** Fest gebuchte höher priorisierte Lasten und verfügbare PV

**Auslöser** Einspeisebuchung, Publikation oder Ablauf des ersten Slots

**Normalablauf** Nur verbleibenden PV-Überschuss für frühen Export prüfen, SOC-Floor und Stresspfad beachten. Bestätigte Restläufe und Mindestgrenzen auf demselben Raster führen. Planung, Lastprüfung und Replay greifen auf dieselbe Aufnahme zurück.

**Fehlerpfade** Ohne erneute gültige Freigabe endet die bisherige Befristung. Unzulässiger Nachbarslot beendet eine sonst nahtlose Verlängerung.

**Ergebnis** Export und Laufzeit lassen sich bis zum zugehörigen unveränderlichen Plan zurückverfolgen.

**Anforderungen** [BM-PLAN-053](#bm-plan-053), [BM-PLAN-054](#bm-plan-054), [BM-PLAN-055](#bm-plan-055), [BM-PLAN-056](#bm-plan-056), [BM-PLAN-057](#bm-plan-057), [BM-PLAN-058](#bm-plan-058), [BM-PLAN-059](#bm-plan-059)

<a id="uc-0022"></a>
#### UC-0022 · Veraltete Planaufnahme kontrolliert ersetzen

[Quelle](anwendungsfaelle/03-planung.md#uc-0022)

**Akteur** Home Assistant, PV-Prognoseanbieter, BMS und Preisquelle · Planung

**Ziel** Widerspruchsfrei publizieren und Rechenarbeit begrenzen

**Voraussetzungen** Eine laufende Berechnung mit eingefrorener Aufnahme

**Auslöser** Eingangswechsel während der Berechnung oder wartender Grenzlauf

**Normalablauf** Aufnahme vor Publikation prüfen und identische physische Teilintervalle innerhalb der Planung wiederverwenden. Bei behebbarer Abweichung höchstens einen unmittelbaren Folgeversuch zulassen oder den wartenden Grenzlauf übernehmen lassen.

**Fehlerpfade** Zeit-, Preis-, PV- oder SOC-Wechsel entwertet den Kandidaten. Ein weiterer ungültiger Versuch wird nicht publiziert.

**Ergebnis** Nur passende Kandidaten werden wirksam. Die lokale Messung weist Ergebnisidentität und Arbeitsanzahl aus.

**Anforderungen** [BM-PLAN-100](#bm-plan-100), [BM-PLAN-101](#bm-plan-101), [BM-PLAN-102](#bm-plan-102), [BM-PLAN-103](#bm-plan-103), [BM-PLAN-104](#bm-plan-104)

<a id="uc-0068"></a>
#### UC-0068 · Netzladezeit und Leistung bestimmen

[Quelle](anwendungsfaelle/03-planung.md#uc-0068)

**Akteur** Betreiber, Preisquelle und Netzladeplaner

**Ziel** Einmaligen Zielstand im verfügbaren Netzbezugsbudget vorsehen

**Voraussetzungen** Ziel, Zeitwahl, Gerätewerte, Verbrauchsprofil und aktuelle Standortleistung

**Auslöser** Neuer Auftrag, geänderte Prognose, neue Preise oder neuer Standortbedarf

**Normalablauf** 1. Bedarf am Eingang berechnen. 2. Zeitachse bei Preis- und Verbrauchswechseln teilen. 3. Erwarteten Hausbedarf abziehen und Restleistung nach Frist und Priorität verteilen. 4. Bei einer kurzen Lastspitze die laufende Ladung begrenzen und danach erneut prüfen.

**Fehlerpfade** Keine ausreichende Leistung, unzulässige Taktung und Preislücken begrenzen die Belegung.

**Ergebnis** Abschnitte, verbleibende Energie und Kostenschätzung sind ermittelbar.

**Anforderungen** [BM-PLAN-105](#bm-plan-105), [BM-PLAN-106](#bm-plan-106), [BM-PLAN-107](#bm-plan-107), [BM-PLAN-108](#bm-plan-108), [BM-PLAN-109](#bm-plan-109), [BM-PLAN-110](#bm-plan-110), [BM-PLAN-111](#bm-plan-111), [BM-PLAN-112](#bm-plan-112)

<a id="uc-0023"></a>
#### UC-0023 · 24-V-Quelle in beiden Richtungen wechseln

[Quelle](anwendungsfaelle/04-energie.md#uc-0023)

**Akteur** Home Assistant und beide 24-V-Quellenaktoren · Versorgungssteuerung

**Ziel** Durchgehende Versorgung mit qualifizierter Übergabe erreichen

**Voraussetzungen** Zwei automatisch geführte schaltbare 24-V-Quellen mit gültigem Ziel und Besitz

**Auslöser** Aktueller Schutz- oder Planauftrag bestimmt ein anderes Ziel

**Normalablauf** Eine bereits aktive Zielquelle kann mit einem für diesen Wechsel belastbaren EIN und ohne offenen oder unklaren AUS-Auftrag verwendet werden. Andernfalls Ziel-EIN anfordern und die zugehörige frische physische Meldung abwarten. Ab gültiger Zielbestätigung die volle konfigurierte Überlappung messen. Direkt vor AUS Ziel, Besitz, Freigabe und Evidenz prüfen und passende AUS-Meldung abwarten.

**Fehlerpfade** Angenommene Anzeige oder Diensterfolg genügt nicht. Bei unterbrochener Bestätigung beginnt die Überlappung erneut. Ein entwertetes Ziel sperrt AUS.

**Ergebnis** Bestätigtes Ziel-EIN und bestätigtes AUS der bisherigen Quelle belegen den Abschluss. Ausstehende Schritte bleiben diagnostiziert und abhängige Schritte gesperrt.

**Anforderungen** [BM-ENER-001](#bm-ener-001), [BM-ENER-002](#bm-ener-002), [BM-ENER-003](#bm-ener-003), [BM-ENER-004](#bm-ener-004), [BM-ENER-031](#bm-ener-031), [BM-ENER-301](#bm-ener-301), [BM-ENER-302](#bm-ener-302), [BM-ENER-304](#bm-ener-304), [BM-ENER-305](#bm-ener-305), [BM-ENER-321](#bm-ener-321), [BM-ENER-322](#bm-ener-322)

<a id="uc-0024"></a>
#### UC-0024 · Offenen Quellenauftrag und manuelle Übernahme klären

[Quelle](anwendungsfaelle/04-energie.md#uc-0024)

**Akteur** Betreiber, Home Assistant und KNX-Aktoren · Versorgungssteuerung

**Ziel** Versorgung und Zuständigkeit nach Ereignis oder Neustart wieder klären

**Voraussetzungen** Koordinierter 24-V-Pfad oder manuell übernommener Aktor

**Auslöser** Netzverlust, unklarer Auftragsausgang, Übernahme oder Rückgabe

**Normalablauf** Bestätigte Ersatzversorgung erhalten und erforderliche Entladesperre vor Netzteilstart belegen. Ein mindestens 30 Sekunden offenes KNX-EIN nur bei anschließendem qualifiziertem AUS bewerten, dessen Meldung höchstens fünf Minuten alt ist. Wiederholungsrisiko vor erneutem EIN dauerhaft sichern. Übernahme erst nach Klärung abschließen, bei Rückgabe alte Autorisierung verwerfen.

**Fehlerpfade** Ein möglicherweise gesendetes AUS hält die Ersatzquelle verfügbar. Nach erneutem KNX-EIN bleibt die Übernahme bis zum qualifizierten EIN-AUS-Wechsel auf derselben beobachteten Verbindung gesperrt. Netzverlust löst notwendige Versorgungswiederherstellung aus.

**Ergebnis** Bestätigter manueller Besitz bleibt auch beim Neustart wirksam. Die Automatik übernimmt nur nach erneuter Lageprüfung.

**Anforderungen** [BM-ENER-005](#bm-ener-005), [BM-ENER-025](#bm-ener-025), [BM-ENER-026](#bm-ener-026), [BM-ENER-027](#bm-ener-027), [BM-ENER-028](#bm-ener-028), [BM-ENER-303](#bm-ener-303), [BM-ENER-306](#bm-ener-306), [BM-ENER-307](#bm-ener-307), [BM-ENER-315](#bm-ener-315), [BM-ENER-324](#bm-ener-324), [BM-ENER-325](#bm-ener-325), [BM-ENER-326](#bm-ener-326)

<a id="uc-0025"></a>
#### UC-0025 · Wirtschaftliches 24-V-Ziel aus Echtmessung wählen

[Quelle](anwendungsfaelle/04-energie.md#uc-0025)

**Akteur** Home Assistant, PV- und Batteriemessung und Quellenaktoren · Versorgungssteuerung

**Ziel** Stabile Quellenauswahl unter vorhandenen Schutzgrenzen erreichen

**Voraussetzungen** Automatische Quellenwahl mit optional konfigurierter Stabilisierung

**Auslöser** PV-Rückkehr, Reserveentscheidung oder neuer Plan. Im AC-gekoppelten ESS zählt auch der Wirkungsgrad beider Pfade bei gleicher Last.

**Normalablauf** Wirtschaftliche Mindestlaufzeit und am Modus gemessene Deckung prüfen. Nach Abzug von Netzladung und zusätzlicher Wandleraufnahme die PV- oder Reservebelege bis unmittelbar vor AUS prüfen.

**Fehlerpfade** Messlücken oder verworfene Evidenz lassen die belegte versorgungsfähige Quelle bestehen und erscheinen in der Diagnose. Schutz hat Vorrang. Ohne Konfiguration bleibt der bestehende wirtschaftliche Modus wirksam.

**Ergebnis** Restlaufzeit überdauert den Neustart nur bei derselben bestätigten Bindung und Stellung.

**Anforderungen** [BM-ENER-327](#bm-ener-327), [BM-ENER-328](#bm-ener-328), [BM-ENER-329](#bm-ener-329), [BM-ENER-330](#bm-ener-330), [BM-ENER-331](#bm-ener-331), [BM-ENER-332](#bm-ener-332), [BM-ENER-333](#bm-ener-333), [BM-ENER-334](#bm-ener-334), [BM-ENER-335](#bm-ener-335), [BM-ENER-336](#bm-ener-336)

<a id="uc-0026"></a>
#### UC-0026 · ESS-Ladepfad unabhängig nachweisen

[Quelle](anwendungsfaelle/04-energie.md#uc-0026)

**Akteur** Home Assistant, ESS und 48-V-Rückmeldekanal · Versorgungssteuerung

**Ziel** PV-getragene Rückkehr auf den Wandler erkennen

**Voraussetzungen** Gewählter ESS-Pfad mit den erforderlichen AC- und Netzsignalen

**Auslöser** Wirtschaftliche PV-Rückkehr zum DC/DC-Wandler

**Normalablauf** AC-Out, AC-In, wirksamen Grundsollwert, Übersteuerung und positive Differenz für Laden bewerten. Positiven Netzbezug abziehen und ein konfiguriertes 48-V-Netzteil über ein unabhängiges qualifiziertes AUS absichern.

**Fehlerpfade** Unbekanntes Pflichtsignal, positiver AC-In oder abgelaufene Rückmeldung unterbricht die Freigabe auch während der Überlappung. Der gesonderte Exportnachweis für volle Batterie bleibt eigenständig.

**Ergebnis** Der Wandlerwechsel nutzt ausschließlich den für die gewählte ESS-Betriebsart belegten Pfad.

**Anforderungen** [BM-ENER-337](#bm-ener-337), [BM-ENER-338](#bm-ener-338), [BM-ENER-339](#bm-ener-339), [BM-ENER-340](#bm-ener-340), [BM-ENER-341](#bm-ener-341), [BM-ENER-342](#bm-ener-342), [BM-ENER-343](#bm-ener-343)

<a id="uc-0027"></a>
#### UC-0027 · Zwei bestätigte Quellen nach Wiederanlauf auflösen

[Quelle](anwendungsfaelle/04-energie.md#uc-0027)

**Akteur** Home Assistant, Inverter und 24-V-Aktoren · Versorgungssteuerung

**Ziel** Aus unerklärtem Parallelbetrieb kontrolliert zum Netzpfad wechseln

**Voraussetzungen** Zweimal bestätigtes EIN ohne belegte Vorquelle

**Auslöser** Expliziter aktueller Netzplan nach Wiederanlauf

**Normalablauf** Invertersperre und frische Überlappung belegen. Plan und Ziel bis zur Übergabe des AUS-Auftrags an den Aktordienst prüfen.

**Fehlerpfade** Nachweislich ungesendetes AUS dauerhaft stornieren. Möglicherweise gesendetes AUS bis zur passenden Rückmeldung offenhalten.

**Ergebnis** Die bestätigte Quellenlage oder ihr offener Nachweis ist eindeutig.

**Anforderungen** [BM-ENER-344](#bm-ener-344)

<a id="uc-0028"></a>
#### UC-0028 · Eigenen Export stoppen und geordnet neu freigeben

[Quelle](anwendungsfaelle/04-energie.md#uc-0028)

**Akteur** Betreiber und Home Assistant · Einspeisesteuerung

**Ziel** Schutzstopp zuverlässig am geführten Sollwert abschließen

**Voraussetzungen** Eigener Exportauftrag oder bestätigter eigener Exportwert

**Auslöser** Schutzgrund, verspätete Rückmeldung oder Wiedererreichbarkeit

**Normalablauf** Ungesendeten Auftrag widerrufen oder nach Versand Null korrigieren. Zugehörige stabile Null und Reihenfolge älterer Aufträge prüfen. Erst ohne Schutzgrund und mit neuer Freigabe weiter exportieren.

**Fehlerpfade** Frühere Null verliert ihren Abschluss, wenn überholter Export nachweislich wirksam wird oder die Reihenfolge unklar ist. Bei manueller Übernahme bleiben alte ungeklärte Aufträge diagnostiziert.

**Ergebnis** Bestätigte Null, begründete offene Pflicht oder wirksame neue Freigabe stehen fest. Eine zusätzliche Wartefrist gehört nicht zur Neufreigabe.

**Anforderungen** [BM-ENER-006](#bm-ener-006), [BM-ENER-007](#bm-ener-007), [BM-ENER-008](#bm-ener-008), [BM-ENER-009](#bm-ener-009), [BM-ENER-308](#bm-ener-308), [BM-ENER-309](#bm-ener-309), [BM-ENER-310](#bm-ener-310), [BM-ENER-311](#bm-ener-311), [BM-ENER-312](#bm-ener-312), [BM-ENER-313](#bm-ener-313), [BM-ENER-314](#bm-ener-314), [BM-ENER-323](#bm-ener-323)

<a id="uc-0029"></a>
#### UC-0029 · Laufenden Einspeise-Sollwert unter Besitzgrenzen führen

[Quelle](anwendungsfaelle/04-energie.md#uc-0029)

**Akteur** Betreiber und Home Assistant · Einspeisesteuerung

**Ziel** Export an reale Deckung und aktuelle Zuständigkeit anpassen

**Voraussetzungen** Zugeordneter Sollwerthelfer mit konfigurierter und aktiver Laufzeitoption

**Auslöser** Slotwechsel, Drift, sinkende PV, Schutz oder Fremdänderung

**Normalablauf** Eigenen Sollwert anhand Slot und nachgewiesener Tagesdeckung aktualisieren, Änderungen eigener Aufträge erkennen und Abwärtskorrekturen sofort durchführen. Bei Konfigurationsentfall den alten eigenen Wert geordnet freigeben.

**Fehlerpfade** Flattern oder Rate der Aufwärtskorrektur verhindert Erhöhung. Fremde bestätigte Änderung übergibt die Hoheit. SOC-Floor oder veraltete Daten verlangen wirksamen Nullschutz. Hoher Bezug stoppt betroffene eigene Lasten.

**Ergebnis** Die Führung respektiert den belegten Wert, den Schutzgrund und die Rolle des Bedieners.

**Anforderungen** [BM-ENER-010](#bm-ener-010), [BM-ENER-043](#bm-ener-043), [BM-ENER-044](#bm-ener-044), [BM-ENER-045](#bm-ener-045), [BM-ENER-046](#bm-ener-046), [BM-ENER-047](#bm-ener-047), [BM-ENER-048](#bm-ener-048), [BM-ENER-049](#bm-ener-049), [BM-ENER-050](#bm-ener-050), [BM-ENER-051](#bm-ener-051), [BM-ENER-355](#bm-ener-355)

<a id="uc-0030"></a>
#### UC-0030 · Versorgung und Ladepfade physisch bilanzieren

[Quelle](anwendungsfaelle/04-energie.md#uc-0030)

**Akteur** Home Assistant, Netzteile und BMS · Planung und Diagnose

**Ziel** Haus, Netzteile, Charger und Speicher wettbewerbsfrei verbuchen

**Voraussetzungen** Physikalische Eingänge oder historische Aufzeichnung

**Auslöser** Simulation oder Replay

**Normalablauf** PV entlang der festgelegten Verbrauchsreihenfolge einsetzen, gemeinsamen Charger-Durchsatz begrenzen und nur konfigurierte Einzelquelle bilanzieren. Leistung in Watt normieren und bei fehlender frischer DC-Last den vereinbarten Ersatz verwenden.

**Fehlerpfade** Fehlende 48-V-Lieferung bleibt unbekannt. Historische Daten ohne separates Bezugskonto werden mit ihrer damaligen Bilanz gelesen.

**Ergebnis** Flüsse sind pro Verbraucher, Quelle und Ladepfad mit erkennbarer Messherkunft bilanziert.

**Anforderungen** [BM-ENER-011](#bm-ener-011), [BM-ENER-012](#bm-ener-012), [BM-ENER-013](#bm-ener-013), [BM-ENER-016](#bm-ener-016), [BM-ENER-017](#bm-ener-017), [BM-ENER-024](#bm-ener-024), [BM-ENER-066](#bm-ener-066)

<a id="uc-0031"></a>
#### UC-0031 · Reserve und 48-V-Quellenphase führen

[Quelle](anwendungsfaelle/04-energie.md#uc-0031)

**Akteur** Betreiber, Home Assistant, BMS und Quellenaktoren · Versorgungssteuerung

**Ziel** Schutzbetrieb und wirtschaftliche Mindestphase richtig abgrenzen

**Voraussetzungen** Eingerichteter Pfad, belegte Spannungs- und Netzsignale sowie gewählter Reservemodus

**Auslöser** Neue Quellenphase, neue Reserveplanung oder Wiederanlauf

**Normalablauf** Batterieschutz und gültige Rückkehrbedingungen prüfen. Wirtschaftliche Frist erst mit bestätigter eigener Flanke beginnen und bei gleicher Bindung wieder übernehmen. Aufträge an Besitz, Plan und Frist koppeln.

**Fehlerpfade** Ungültiges Netzsignal und überholte Revision sperren wirtschaftliche Befehle. Unbekannte Spannung liefert keinen Leistungsbeleg. Schutz greift trotz wirtschaftlicher Frist.

**Ergebnis** Reserve versorgt zugelassene Pfade. Historische SOC-Haltewerte sind Diagnostik, und Reserve finanziert keinen gezielten Rückkauf oder rein verschobenen Notexport.

**Anforderungen** [BM-ENER-014](#bm-ener-014), [BM-ENER-015](#bm-ener-015), [BM-ENER-018](#bm-ener-018), [BM-ENER-019](#bm-ener-019), [BM-ENER-020](#bm-ener-020), [BM-ENER-021](#bm-ener-021), [BM-ENER-022](#bm-ener-022), [BM-ENER-023](#bm-ener-023), [BM-ENER-029](#bm-ener-029), [BM-ENER-030](#bm-ener-030), [BM-ENER-052](#bm-ener-052), [BM-ENER-053](#bm-ener-053), [BM-ENER-054](#bm-ener-054), [BM-ENER-055](#bm-ener-055), [BM-ENER-056](#bm-ener-056), [BM-ENER-057](#bm-ener-057), [BM-ENER-058](#bm-ener-058), [BM-ENER-059](#bm-ener-059)

<a id="uc-0032"></a>
#### UC-0032 · Inverterfreigabe live absichern

[Quelle](anwendungsfaelle/04-energie.md#uc-0032)

**Akteur** Home Assistant, Inverter und DC-Quellenaktoren · Invertersteuerung

**Ziel** Aktuellen AC-Bedarf aus belegtem Budget decken

**Voraussetzungen** Koordinierter Inverter, aktueller Quellslot und gültige AC-, SOC- und Netzwerte

**Auslöser** Neuer Bedarf oder laufender Freigabeauftrag

**Normalablauf** Bedarf im Fünf-Sekunden-Takt prüfen, automatisch geführte DC-Quellen unter gemeinsamer Hoheit abgleichen und das Budget für 35 Sekunden voller Leistung belegen. Nur 0 W oder Maximalleistung schreiben und Limit plus gegebenenfalls separaten Status bestätigen.

**Fehlerpfade** Veraltete Signale, BMS-Nachkalibrierung, Konflikt mit einer automatischen DC-Quelle oder Ablauf entziehen die Freigabe. Sperrauftrag bis zur Bestätigung verfolgen. Manuelle DC-Übernahme wird als eigene Besitzlage behandelt.

**Ergebnis** Freigabe endet spätestens mit Quellslot oder Freigabefrist. Zukünftiges Marktbudget steht nicht für einen zusätzlichen Vorgriff zur Verfügung.

**Anforderungen** [BM-ENER-035](#bm-ener-035), [BM-ENER-036](#bm-ener-036), [BM-ENER-037](#bm-ener-037), [BM-ENER-038](#bm-ener-038), [BM-ENER-039](#bm-ener-039), [BM-ENER-040](#bm-ener-040), [BM-ENER-041](#bm-ener-041), [BM-ENER-042](#bm-ener-042), [BM-ENER-316](#bm-ener-316), [BM-ENER-317](#bm-ener-317), [BM-ENER-318](#bm-ener-318), [BM-ENER-319](#bm-ener-319), [BM-ENER-320](#bm-ener-320)

<a id="uc-0033"></a>
#### UC-0033 · SOC-Betriebserwartung getrennt publizieren

[Quelle](anwendungsfaelle/04-energie.md#uc-0033)

**Akteur** Home Assistant, 48-V-Netzteil und BMS · Prognose

**Ziel** Belegte 48-V-Wirkung in der Anzeige nachvollziehen

**Voraussetzungen** Gültige Sicherheitsplanung, direkte Messung oder vollständig qualifizierte Ersatzbeobachtung

**Auslöser** Betriebskurve zur Sicherheitskurve ergänzen

**Normalablauf** Direkte konfigurierte Ausgangsmessung bevorzugen. Ersatzprojektion aus 1.800 Sekunden gemeinsamer frischer Evidenz prüfen. Quelle, Zeit und Gültigkeit vor der Publikation erneut prüfen.

**Fehlerpfade** Unvollständige oder überholte Evidenz entfernt die zusätzliche Erwartung. Keine der beiden Anzeigen erteilt selbst einen Aktorauftrag.

**Ergebnis** Die Betriebserwartung ist vom Sicherheitsplan und von steuernden Freigaben unterscheidbar.

**Anforderungen** [BM-ENER-060](#bm-ener-060), [BM-ENER-061](#bm-ener-061), [BM-ENER-062](#bm-ener-062), [BM-ENER-063](#bm-ener-063)

<a id="uc-0034"></a>
#### UC-0034 · Ladepfad am bestätigten Ziel-SOC stoppen

[Quelle](anwendungsfaelle/04-energie.md#uc-0034)

**Akteur** Home Assistant, Speicher und Ladeaktor · Ladeausführung

**Ziel** Weitere automatische Ladung am Ziel verhindern

**Voraussetzungen** Eigener geführter Ladepfad mit gültiger SOC-Rückmeldung

**Auslöser** Ziel-SOC erreicht

**Normalablauf** Ladepfad ungeachtet verbleibender Mindestlaufzeit stoppen. Gültiges AUS erfassen und erst dort die Mindestpause beginnen.

**Fehlerpfade** Unbestätigtes AUS begründet keine neue Mindestpause und bleibt als offener Ausführungsschritt sichtbar.

**Ergebnis** Der Ladepfad ist bestätigt ausgeschaltet oder der Stopp bleibt offen.

**Anforderungen** [BM-ENER-064](#bm-ener-064), [BM-ENER-065](#bm-ener-065)

<a id="uc-0035"></a>
#### UC-0035 · Widerruf auf alle Freigabekopien anwenden

[Quelle](anwendungsfaelle/04-energie.md#uc-0035)

**Akteur** Home Assistant, PV-Prognoseanbieter und betroffene Aktoren · Planung, Ausführung und Diagnose

**Ziel** Neue Starts aus entwerteter Evidenz verhindern

**Voraussetzungen** Vorläufige Berechtigung und potenziell wartende Starts aus derselben Aufnahme

**Auslöser** Planaufnahme verworfen oder PV- bzw. Eingangsverlust

**Normalablauf** Alle Teilkopien vor Folgeversuch widerrufen und erste physische Phase sowie Folgeaufträge aktuell prüfen. Diagnose zeigt Rollen, physische Rückmeldungen, geschätzte Netzteilwirkung und Fehlenergie pro UTC-Intervall getrennt.

**Fehlerpfade** Bereits überholte Teilkopien bewirken keinen Start. Fehlende Messdeckung erscheint als unbekannt.

**Ergebnis** Ausführung arbeitet mit aktueller Freigabe oder bleibt gesperrt. Diagnose zeigt den Unterschied zwischen Ursache und Wirkung.

**Anforderungen** [BM-ENER-350](#bm-ener-350), [BM-ENER-351](#bm-ener-351), [BM-ENER-352](#bm-ener-352), [BM-ENER-353](#bm-ener-353), [BM-ENER-354](#bm-ener-354)

<a id="uc-0069"></a>
#### UC-0069 · Reguläre AC-Ladesperre führen

[Quelle](anwendungsfaelle/04-energie.md#uc-0069)

**Akteur** Home Assistant, Messgeräte und Betreiber

**Ziel** Reguläre Ladesperre zeitlich stabil an die aktuelle Anlage anpassen

**Voraussetzungen** Übernommene Sperre, saldierte Netzleistung und übrige Pflichtsignale

**Auslöser** Start, Messflanke oder wiederkehrende Prüfung

**Normalablauf** 1. Netzsaldo, Datenalter und übrige Pflichtsignale prüfen. 2. Ununterbrochene Schwellenzeit ermitteln. 3. Neue reguläre Entscheidung anwenden.

**Fehlerpfade** Bei Datenlücke, erkennbarer Meldelücke von mehr als 30 Sekunden in einer Pflichtquelle oder rückläufiger Zeit beginnt die Dauer erneut. Die Schutzprüfung läuft unabhängig von der PV-Planung.

**Ergebnis** Die letzte reguläre Entscheidung steht auch nach zeitweiliger Ladefreigabe zur Rückgabe bereit.

**Anforderungen** [BM-ENER-356](#bm-ener-356), [BM-ENER-357](#bm-ener-357)

<a id="uc-0070"></a>
#### UC-0070 · Hauptspeicher beauftragen und Stellpfad zurückgeben

[Quelle](anwendungsfaelle/04-energie.md#uc-0070)

**Akteur** Betreiber, Home Assistant und Wechselrichter

**Ziel** Bezug zeitweise exklusiv führen und am Ziel sicher zurückstellen

**Voraussetzungen** Gültiger gerätegebundener Auftrag, zugeordnete Rückmeldungen und freigegebene Aktoren

**Auslöser** Freigabe, Zielstand, Abbruch, Datenverlust oder Neustart

**Normalablauf** 1. Schutz, Besitz und Grundsollwert prüfen. 2. Öffnung der AC-Sperre bestätigen. 3. Erforderlichen Gesamtbezug ohne Aufschlag des Grundsollwerts einstellen und Ladeleistung prüfen. 4. Bei Ende die Rückgabe auf den übernommenen Grundsollwert und die reguläre Sperrentscheidung bestätigen.

**Fehlerpfade** Ohne nutzbare optionale Korrekturmessung wird der ESS-Sollwert mit 0 W Korrektur abgeglichen. Die Steuerung verwendet die Korrektur wieder, sobald eine nutzbare Messung vorliegt. Unbestätigte Stellwerte verhindern Start oder Freigabe. Eine während des Bezugs erkannte manuelle Sperre beendet den Hauptauftrag auch beim Wiederanlauf. Die Pflicht zur Rücknahme der eigenen Stellbefehle bleibt davon unabhängig. Alte Rückstellpflichten werden nach Neustart vor jeder neuen Freigabe an denselben Aktoren bearbeitet, auch wenn beide Freigaben inzwischen abgewählt wurden.

**Ergebnis** Bestätigte Zielerfüllung beendet den Auftrag. Bezugs- und Exportpfad bleiben exklusiv.

**Anforderungen** [BM-BET-147](#bm-bet-147), [BM-ENER-358](#bm-ener-358), [BM-ENER-359](#bm-ener-359), [BM-ENER-360](#bm-ener-360), [BM-ENER-361](#bm-ener-361), [BM-ENER-362](#bm-ener-362), [BM-ENER-363](#bm-ener-363), [BM-ENER-364](#bm-ener-364)

<a id="uc-0073"></a>
#### UC-0073 · Grundsollwert in der Energiekarte ändern

[Quelle](anwendungsfaelle/04-energie.md#uc-0073)

**Akteur** Betreiber und Home Assistant

**Ziel** Die Bezugsvorgabe an einer Stelle ändern oder zeitweilig einspeisen

**Voraussetzungen** AC-Eingabehelfer zugeordnet, Ladesperre übernommen oder Netzladeaufträge erlaubt

**Auslöser** Der Betreiber ändert den Zahlenwert am Helfer

**Normalablauf** 1. Laufende Netzladungen abbrechen. 2. Gültige nichtnegative Eingabe speichern oder negative Eingabe vorübergehend dem Betreiber überlassen. 3. Bei Ende der manuellen Einspeisung die Rückgabe prüfen.

**Fehlerpfade** Unbekannte Herkunft und fehlende Messwerte erlauben keine Übernahme. Änderungen der Zuordnung oder eine neuere Eingabe verhindern eine veraltete Rückgabe.

**Ergebnis** Nach der nächsten Netzladung gilt der letzte übernommene Grundsollwert. Der Betreiber muss ihn nicht zusätzlich in den Optionen eintragen.

**Anforderungen** [BM-ENER-044](#bm-ener-044), [BM-ENER-361](#bm-ener-361), [BM-ENER-366](#bm-ener-366), [BM-ENER-367](#bm-ener-367), [BM-ENER-368](#bm-ener-368)

<a id="uc-0036"></a>
#### UC-0036 · Entfeuchter mit bindender Messstelle planen

[Quelle](anwendungsfaelle/05-verbraucher.md#uc-0036)

**Akteur** Betreiber, Home Assistant und Leistungsmesser · Planung

**Ziel** Abgesteckte oder nicht verfügbare Last sicher ausschließen

**Voraussetzungen** Einzelgerät mit optionaler bindender Verfügbarkeit oder Leistungsmessung

**Auslöser** Sensor verliert seine Meldung oder kehrt mit 0 W zurück

**Normalablauf** Bindungen unabhängig prüfen. Bestätigte gleichbleibende Messung einschließlich 0 W als gültig werten und die Last mit aktueller Freigabe neu bewerten.

**Fehlerpfade** Ohne Leistungsmesssensor kann die Pflichtmessung nicht aktiviert werden. Wegfall eines bindenden Signals entfernt Planbarkeit und Empfehlung.

**Ergebnis** Eine nicht verfügbare Last wird ausgeschlossen. Eine nachweislich gültige Nullmessung erfüllt die Messpflicht.

**Anforderungen** [BM-LAST-001](#bm-last-001), [BM-LAST-002](#bm-last-002), [BM-LAST-003](#bm-last-003), [BM-LAST-004](#bm-last-004), [BM-LAST-005](#bm-last-005), [BM-LAST-006](#bm-last-006), [BM-LAST-013](#bm-last-013), [BM-LAST-014](#bm-last-014), [BM-LAST-015](#bm-last-015)

<a id="uc-0037"></a>
#### UC-0037 · Ausstehende und laufende Lasten bei Sperre behandeln

[Quelle](anwendungsfaelle/05-verbraucher.md#uc-0037)

**Akteur** Betreiber, Home Assistant und Lastaktoren · Ausführung und Kaskadencontroller

**Ziel** Eigene Lastpfade schützen und fremden Besitz respektieren

**Voraussetzungen** Automatischer Start oder eigener laufender Lastpfad

**Auslöser** Bindung fällt weg, fremder Ladehelfer ist EIN oder Netzbezug steigt über die Schutzgrenze

**Normalablauf** Unmittelbar vor Start und beim Aufwecken die bindenden Freigaben erneut prüfen. Betroffene eigene Pfade getrennt und innerhalb ihrer Schutzbedingungen stoppen. In Kaskaden die Sperre auf die betroffene Stufe und ihre Nachfolger begrenzen.

**Fehlerpfade** Fremde oder unerreichbare Aktoren bleiben unangetastet. Fremd eingeschalteter Ladehelfer verhindert einen automatisch freigegebenen Start.

**Ergebnis** Der betroffene Auftrag wird verhindert oder beendet. Andere eigenständige Pfade behalten ihre gesonderte Prüfung.

**Anforderungen** [BM-LAST-007](#bm-last-007), [BM-LAST-008](#bm-last-008), [BM-LAST-009](#bm-last-009), [BM-LAST-010](#bm-last-010), [BM-LAST-011](#bm-last-011), [BM-LAST-012](#bm-last-012), [BM-LAST-023](#bm-last-023), [BM-LAST-026](#bm-last-026)

<a id="uc-0038"></a>
#### UC-0038 · Rangfolge mit Speicherzielen und Hausdienst planen

[Quelle](anwendungsfaelle/05-verbraucher.md#uc-0038)

**Akteur** Einrichter, Home Assistant und PV-Prognoseanbieter · Planung

**Ziel** Lasten in wirksamer Reihenfolge berücksichtigen

**Voraussetzungen** Konfigurierte Lasten und bekannte Tages-/Speicherziele

**Auslöser** Rangänderung oder neue Planung

**Normalablauf** Rangposition eindeutig einfügen. Niedrigere Inverter-Schwelle nur mit nominaler und pessimistischer Sicherheit wählen. Hausdienst, normale Nutzlasten und Recovery vor Top-up und Export prüfen.

**Fehlerpfade** Ein Kandidat, der erreichbar belegtes Tagesziel, Reserve oder verfügbaren Lastdienst gefährdet, wird verworfen. Ein Vorzugsziel begründet keine Aufhebung harter Grenzen.

**Ergebnis** Planung hält Rangfolge und geschützte Ziele ein. Früher Export bleibt auf Restspielraum begrenzt.

**Anforderungen** [BM-LAST-016](#bm-last-016), [BM-LAST-017](#bm-last-017), [BM-LAST-018](#bm-last-018), [BM-LAST-020](#bm-last-020), [BM-LAST-070](#bm-last-070), [BM-LAST-072](#bm-last-072), [BM-LAST-073](#bm-last-073), [BM-LAST-094](#bm-last-094)

<a id="uc-0039"></a>
#### UC-0039 · Eigene Last durch Laufzeit und Besitz führen

[Quelle](anwendungsfaelle/05-verbraucher.md#uc-0039)

**Akteur** Betreiber, Home Assistant und Lastaktor · Ausführung

**Ziel** Einen bestätigten Lauf sauber verlängern oder beenden

**Voraussetzungen** Last mit Kontrollschalter und zugeordnetem Aktor

**Auslöser** Gebuchter Start, Fristende, Ziel-SOC oder manuelle Übernahme

**Normalablauf** Start nur bei Zielmeldung bestätigen, eigenen Eingangsbesitz an seine Flanke binden, zulässige Folgeslots nahtlos nutzen und das separate Gate bei Ziel-SOC stoppen. Nach erneuter Freigabe am Kontrollschalter aktuelle Bedingungen prüfen.

**Fehlerpfade** Kontrollschalter AUS oder die Deaktivierung des zugeordneten HA-Geräts gibt die Geräteaktoren an den Betreiber ab. Die HA-Deaktivierung erhält die Einrichtung der Last und blendet ihre Betriebswarnungen aus. Bei bestätigter Gegenstellung frühestens nach 60 Sekunden erneut AUS versuchen. Eingefrorener SOC trotz bestätigter Ladung entwertet Ladeevidenz.

**Ergebnis** Ein Automatiklauf ist bestätigt und befristet oder die Bedienerhoheit ist wirksam.

**Anforderungen** [BM-LAST-021](#bm-last-021), [BM-LAST-022](#bm-last-022), [BM-LAST-024](#bm-last-024), [BM-LAST-025](#bm-last-025), [BM-LAST-027](#bm-last-027), [BM-LAST-028](#bm-last-028), [BM-LAST-033](#bm-last-033), [BM-LAST-034](#bm-last-034), [BM-LAST-095](#bm-last-095), [BM-LAST-103](#bm-last-103)

<a id="uc-0040"></a>
#### UC-0040 · Schlafenden Speicher und Eingangsregeln behandeln

[Quelle](anwendungsfaelle/05-verbraucher.md#uc-0040)

**Akteur** Betreiber, Home Assistant und Speichergerät · Planung und Ladeausführung

**Ziel** SOC-Planbarkeit und spätere Eingangssteuerung richtig trennen

**Voraussetzungen** Speicher mit bekannter Bindung und gewählter Eingangsregel

**Auslöser** SOC fehlt im Schlaf, Laden endet oder Steuerung wird konfiguriert

**Normalablauf** Letzten gültigen SOC derselben Entität bis zur vereinbarten Frist mit Herkunft und Meldezeit anzeigen. Beim Ladeende gültige Regeln für auto, keep_on oder always_off anwenden.

**Fehlerpfade** Fremde oder zu alte SOC-Bindung fällt weg. Ungeklärter Passthrough hält bei auto den eigenen Eingang verfügbar. Geschütztes Weiterbetreiben bei auto setzt getrennte Konfiguration voraus.

**Ergebnis** Die Planung zeigt Ersatzevidenz und der eigene Eingang bleibt je nach Regel versorgt oder wird abgeschaltet.

**Anforderungen** [BM-LAST-029](#bm-last-029), [BM-LAST-030](#bm-last-030), [BM-LAST-031](#bm-last-031), [BM-LAST-032](#bm-last-032), [BM-LAST-088](#bm-last-088), [BM-LAST-093](#bm-last-093)

<a id="uc-0041"></a>
#### UC-0041 · Lineare Speicherkaskade planen und bilanzieren

[Quelle](anwendungsfaelle/05-verbraucher.md#uc-0041)

**Akteur** Einrichter, Home Assistant und Speicherkaskade · Planung und Profilpflege

**Ziel** Endlast bedienen, Wiederaufladung sichern und Durchleitung korrekt abziehen

**Voraussetzungen** Lineare, zugeordnete Kaskade mit Messgrenzen und Entladeziel

**Auslöser** Kaskade planen, Konfiguration wechseln oder historische Reparatur bestätigen

**Normalablauf** Endlast vor Recovery und Top-up bedienen. Aux-Energie aus vorhandenem oder vorher gebuchtem Speicher beziehen. Historischen Abzug nur am Root und in der zur Stunde passenden Konfigurationsepoche buchen.

**Fehlerpfade** Ungültige Topologie wird verworfen. Alte Werte ohne belegte Zuordnung fließen nicht in das aktuelle Profil. Historische Neuberechnung benötigt bestätigten Zeitraum und erfüllte Voraussetzungen.

**Ergebnis** Physischer Dienst und Quellenherkunft bleiben pro Kaskadenstufe nachvollziehbar.

**Anforderungen** [BM-LAST-035](#bm-last-035), [BM-LAST-036](#bm-last-036), [BM-LAST-037](#bm-last-037), [BM-LAST-038](#bm-last-038), [BM-LAST-039](#bm-last-039), [BM-LAST-048](#bm-last-048), [BM-LAST-049](#bm-last-049), [BM-LAST-050](#bm-last-050), [BM-LAST-089](#bm-last-089)

<a id="uc-0042"></a>
#### UC-0042 · Kaskadenstufe aufwecken und Quelle wechseln

[Quelle](anwendungsfaelle/05-verbraucher.md#uc-0042)

**Akteur** Home Assistant und Kaskadenaktoren · Kaskadencontroller

**Ziel** Versorgung bis zur bestätigten Folgestufe erhalten

**Voraussetzungen** Geplanter Pfad mit eindeutiger Schalthoheit

**Auslöser** Aufwecken, Quellenwechsel, Schutzstopp oder Übernahme

**Normalablauf** Vor Aufwecken des Root die Gates schließen. Frische numerische Meldung und bestätigten Ausgang der Stufe abwarten, Quellen mit nachträglich beobachteter Leistung bestätigen und weiterhin benötigte Ausgänge erhalten. Bei Schutz zuerst Lade-Gates abschalten.

**Fehlerpfade** Alte Messung führt nicht in die Folgestufe. Ein manuell übernommenes Mitglied scheidet sofort als automatische Quelle aus.

**Ergebnis** Kaskade benutzt bestätigte Teilpfade und hält die Rückmeldungen getrennt.

**Anforderungen** [BM-LAST-040](#bm-last-040), [BM-LAST-041](#bm-last-041), [BM-LAST-042](#bm-last-042), [BM-LAST-043](#bm-last-043), [BM-LAST-044](#bm-last-044)

<a id="uc-0043"></a>
#### UC-0043 · Endlastdiagnose mit Wiederherstellung ausführen

[Quelle](anwendungsfaelle/05-verbraucher.md#uc-0043)

**Akteur** Betreiber, Home Assistant und Kaskadenaktoren · Kaskadencontroller

**Ziel** Ausgewählte Endlast elektrisch prüfen und alte Stellung zurückgeben

**Voraussetzungen** Eindeutig gewählte Kaskade und gesicherte Ausgangslage

**Auslöser** Expliziter Diagnosedienst

**Normalablauf** Prüfschritte in elektrischer Reihenfolge am gemeinsamen Aktor-Lock durchführen, Schutzereignisse koordinieren und gespeicherten Zustand vor Abschluss wiederherstellen.

**Fehlerpfade** Neustart oder unterbrochene Prüfung hält die Wiederherstellung offen und verhindert eine verfrühte Erfolgsmeldung.

**Ergebnis** Ein bestätigtes Ergebnis liegt nur mit wiederhergestellter Ausgangslage vor.

**Anforderungen** [BM-LAST-045](#bm-last-045), [BM-LAST-046](#bm-last-046), [BM-LAST-047](#bm-last-047)

<a id="uc-0044"></a>
#### UC-0044 · Haushaltsprogramm beobachten und Startfenster empfehlen

[Quelle](anwendungsfaelle/05-verbraucher.md#uc-0044)

**Akteur** Betreiber, Haushaltsgerät und Home Assistant · Gerätebeobachtung und Planung

**Ziel** Dauer und Energie eines Nutzungsprogramms ermitteln und planbar machen

**Voraussetzungen** Angelegtes Haushaltsgerät mit einzeln zugeordneten Signalen

**Auslöser** Programmauswahl, beobachteter Start, Laufende oder neue Planung

**Normalablauf** Bei Stillstand Auswahl als Vorschau verwenden, während des Laufs das erste gültige aktive Programm binden. Gemeldete Dauern bevorzugen, vollständige störungsfreie Messpaare mit Zählerdifferenz oder Leistung erfassen und 20 Paare auswerten. Restlauf im Vergleich einmal führen und geeignetes Startfenster berechnen.

**Fehlerpfade** Unvollständige Beobachtungen werden mit Grund verworfen. Fehlgeschlagene Neuplanung löscht bekannte Profile nicht.

**Ergebnis** Profil und Beobachtungen überdauern den Neustart. Betreiber startet das Gerät selbst.

**Anforderungen** [BM-LAST-051](#bm-last-051), [BM-LAST-052](#bm-last-052), [BM-LAST-053](#bm-last-053), [BM-LAST-054](#bm-last-054), [BM-LAST-055](#bm-last-055), [BM-LAST-056](#bm-last-056), [BM-LAST-057](#bm-last-057), [BM-LAST-058](#bm-last-058), [BM-LAST-059](#bm-last-059), [BM-LAST-060](#bm-last-060), [BM-LAST-061](#bm-last-061), [BM-LAST-065](#bm-last-065), [BM-LAST-074](#bm-last-074), [BM-LAST-090](#bm-last-090), [BM-LAST-091](#bm-last-091)

<a id="uc-0045"></a>
#### UC-0045 · Messausfall am geschalteten Haushaltsgerät erklären

[Quelle](anwendungsfaelle/05-verbraucher.md#uc-0045)

**Akteur** Haushaltsgerät, vorgeschaltete Steckdose und Home Assistant · Gerätebeobachtung und Verbrauchslernen

**Ziel** Erwartete Abschaltung von tatsächlicher Störung unterscheiden

**Voraussetzungen** Haushaltsgerät mit bestätigbarer vorgeschalteter Steckdose oder ausdrücklich eingerichtetem Offline-Modus

**Auslöser** Steckdose AUS, Versorgung zurück oder konfiguriertes Signal fehlt

**Normalablauf** Versorgung zuordnen und AUS als Unterbrechung registrieren. Nach EIN eine aktuelle Beobachtung für einen neuen Lauf verlangen. Geräteabzug aus gültiger Messung oder belegtem Versorgungszustand ableiten. Ausdrücklich aktivierte Offline-Erkennung nutzt belegte AUS- und 0-W-Zustände vor dem Ausfall beider Quellen.

**Fehlerpfade** Alter Sensorzustand nach EIN belegt keinen Start und Unterbrechung keinen erfolgreichen Lauf. Bei aktivierter Ausfallsperre sind fehlende Pflichtsignale blockierend. Ein Ausfall während des Betriebs oder eine Lücke im Nachweis lässt die Geräteenergie ungeklärt.

**Ergebnis** Eine erwartete Lücke führt nicht zu falschem Programmabschluss oder unberechtigtem Energieabzug.

**Anforderungen** [BM-LAST-062](#bm-last-062), [BM-LAST-063](#bm-last-063), [BM-LAST-064](#bm-last-064)

<a id="uc-0046"></a>
#### UC-0046 · Lastleistung lernen und Abweichung diagnostizieren

[Quelle](anwendungsfaelle/05-verbraucher.md#uc-0046)

**Akteur** Betreiber, Home Assistant und Leistungsmessung · Lastüberwachung

**Ziel** Belastbare Planungsleistung und Schutzgründe erkennen

**Voraussetzungen** Gesteuerte Last und passender Leistungsmesser

**Auslöser** Belegter Betrieb, Kalibrierung oder anhaltende Abweichung

**Normalablauf** Robuste Leistung schätzen und ausdrücklich gestartete Messung ausführen. Abweichung zeitlich qualifizieren und sichtbare Grenzen nennen. Gelatchte Last anhand des sonst zulässigen Starts prüfen.

**Fehlerpfade** Belegter Stillstand löscht falsche F4-Sperre. Bestätigtes Gate-AUS unterbricht neue F4-Evidenz. Behälterprognosen melden Hinweise und die kurze Fortsetzung gilt nur bei Empfehlungslücken.

**Ergebnis** Leistung und Sperrgrund sind nachvollziehbar. Behälterprognose erteilt keine Schaltanweisung.

**Anforderungen** [BM-LAST-075](#bm-last-075), [BM-LAST-076](#bm-last-076), [BM-LAST-077](#bm-last-077), [BM-LAST-078](#bm-last-078), [BM-LAST-079](#bm-last-079), [BM-LAST-080](#bm-last-080), [BM-LAST-085](#bm-last-085), [BM-LAST-086](#bm-last-086), [BM-LAST-087](#bm-last-087)

<a id="uc-0047"></a>
#### UC-0047 · Separaten Ladepausen-Blueprint betreiben

[Quelle](anwendungsfaelle/05-verbraucher.md#uc-0047)

**Akteur** Betreiber, Home Assistant und Ladegerät · separat installierte HA-Automation

**Ziel** Ladepause am Gerät mit plausibler Rückmeldung ausführen

**Voraussetzungen** Installierter Blueprint mit Eingang, Helfer und numerischem Gerätetimer

**Auslöser** Freigabeänderung, Neustart oder Rückkehr des Geräts

**Normalablauf** Bestätigten Eingang und Timer prüfen, den aktuellen Helfer nach Neustart abgleichen und fortgesetztes Laden bei gesperrter Freigabe untersuchen.

**Fehlerpfade** Eine fehlende oder unplausible Gerätemeldung trägt keine Bestätigung der Pause.

**Ergebnis** Ein bestätigter Pausenzustand oder eine begründete Abweichung ist erkennbar.

**Anforderungen** [BM-LAST-081](#bm-last-081), [BM-LAST-082](#bm-last-082), [BM-LAST-083](#bm-last-083)

<a id="uc-0071"></a>
#### UC-0071 · Zusatzspeicher einzeln oder in einer Kaskade laden

[Quelle](anwendungsfaelle/05-verbraucher.md#uc-0071)

**Akteur** Betreiber, Home Assistant und Zusatzspeicher

**Ziel** Einen gewählten Speicher mit durchgehend gesichertem Pfad laden

**Voraussetzungen** Ausgewählter Speicher, Schutz- und Aktorbindungen

**Auslöser** Anstehender Auftrag oder Rückmeldung einer Pfadstufe

**Normalablauf** 1. Bei Schlaf mit dem letzten gültigen SOC planen. 2. AC-Entladesperre bestätigen und bei Bedarf den Eingang und die Durchleitung zum Aufwecken einschalten. Ohne bekannten Wert ist das im Auftragsfenster schon vor der geplanten Ladung zur Messung zulässig. 3. Nach aktueller SOC-Meldung neu planen und nur das ausgewählte Gate bei Bedarf freigeben. 4. Eigenen Pfad bei Ende zurückstellen.

**Fehlerpfade** Schutz oder Widerruf blockiert die nächsten Stufen. Ausstehende Rückmeldungen halten die Rückstellpflicht wirksam. Nach Wiederanlauf darf die journalbedingte Abschaltung nur auf dieselben Aktoren zugreifen.

**Ergebnis** Der beauftragte Zusatzspeicher erhält die Ladefreigabe. Fremde Pfade behalten ihren Besitz.

**Anforderungen** [BM-ENER-365](#bm-ener-365), [BM-LAST-032](#bm-last-032), [BM-LAST-096](#bm-last-096), [BM-LAST-097](#bm-last-097), [BM-LAST-098](#bm-last-098), [BM-LAST-099](#bm-last-099), [BM-LAST-100](#bm-last-100), [BM-LAST-101](#bm-last-101)

<a id="uc-0079"></a>
#### UC-0079 · Ladestand eines schlafenden Einzelspeichers abfragen

[Quelle](anwendungsfaelle/05-verbraucher.md#uc-0079)

**Akteur** Administrator, Home Assistant und Zusatzspeicher

**Ziel** Aktuellen SOC ohne Ladung messen

**Voraussetzungen** Sicher gebundener schlafender Einzelspeicher mit freigegebenem Eingang, bestätigt ausgeschaltetem Lade-Gate und verfügbarer Netzladeunterstützung

**Auslöser** In der Übersicht das Aktualisieren-Symbol neben dem Speicher oder die Aktion im zugehörigen Hinweis wählen und die SOC-Abfrage ausdrücklich bestätigen. Der Dialog nennt Messfrist und mögliche spätere Rückstellung.

**Normalablauf** Freigaben serverseitig prüfen, eigenen Eingang zur Messung einschalten und neuen gültigen Live-SOC samt Messzeit übernehmen. Bei `auto` kann der konfigurierte Ausgang unter den Schutzbedingungen Schlaf melden. Den eigenen Eingang nach Messung oder Fristablauf zurückstellen, sobald die Rückmeldungen und der Besitz dies zulassen.

**Fehlerpfade** Konflikte sperren den Start. Fristablauf, Schutzverletzung und Neustart nehmen die Messfreigabe zurück. Eine ausstehende Rückstellung bleibt im Journal. Bei Entfernung eines Eintrags mit verfügbarer Laufzeit bleibt nur der Rückstellbeobachter tätig. Nach einem bestätigten AUS des Eingangs wahrt er eine neue fremde EIN-Stellung. Bei verlorenem Ladenachweis greifen Entlade- und Einspeisesperre unverzüglich.

**Ergebnis** Ein neuer gemessener Ladestand ist am richtigen Gerät sichtbar. Lade-Gate und Auftragsliste bleiben unverändert.

**Anforderungen** [BM-BET-166](#bm-bet-166), [BM-LAST-102](#bm-last-102)

<a id="uc-0048"></a>
#### UC-0048 · Prognosekarte mit aktueller Bindung lesen

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0048)

**Akteur** Betreiber und Home Assistant · Prognosekarte

**Ziel** Plan, gemessene Leistung und Datenstand unterscheiden

**Voraussetzungen** Prognosekarte in Vollansicht mit gewählter Entität

**Auslöser** Aktualisierung, Datenverlust, Entitätswechsel oder Wahl eines Zeitabschnitts

**Normalablauf** Gemeinsames Modul laden, Inverteranforderung und tatsächlichen Zustand getrennt zeigen und geplanten Export nach Intervall und Tag darstellen. Backend-Qualität und Marktdatenabdeckung anzeigen.

**Fehlerpfade** Der zuletzt bekannte Plan gilt nur für dieselbe Entität. Messenergie ohne Abdeckung bleibt unbekannt. Einspeisesteuerung wird nur bei aktivierter Konfiguration angeboten.

**Ergebnis** Planwerte und belegte Ist-Werte bleiben beim Quellenwechsel unterscheidbar.

**Anforderungen** [BM-BET-001](#bm-bet-001), [BM-BET-002](#bm-bet-002), [BM-BET-003](#bm-bet-003), [BM-BET-004](#bm-bet-004), [BM-BET-005](#bm-bet-005), [BM-BET-006](#bm-bet-006), [BM-BET-007](#bm-bet-007), [BM-BET-093](#bm-bet-093), [BM-BET-094](#bm-bet-094), [BM-BET-095](#bm-bet-095), [BM-BET-096](#bm-bet-096)

<a id="uc-0049"></a>
#### UC-0049 · Lastzeitreihen und Kaskade bedienen

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0049)

**Akteur** Betreiber und Home Assistant · Last- und Kaskadenkarten

**Ziel** Zeitlich richtige Buchungen und Quellenergie sehen

**Voraussetzungen** Ausführliche Karte mit Plan für eigenständige Lasten, Kaskaden oder Verbrauch

**Auslöser** Lastreihenfolge, Zeitwahl oder lokaler Uhrwechsel

**Normalablauf** Gewählte Last und Zeitraum erhalten, Kaskaden getrennt darstellen und gebuchte Teilintervalle sowie ankommende Speicherenergie bilanzieren. Tastaturwahl und HA-Tagesgrenzen einschließlich UTC-Offset anwenden.

**Fehlerpfade** Ohne zugehörigen Slot erscheint eine Lücke. Energiesumme endet an der gewählten Horizontgrenze.

**Ergebnis** Sortierung, doppelte Ortsstunde und zugeschnittene Energie bleiben verständlich.

**Anforderungen** [BM-BET-008](#bm-bet-008), [BM-BET-009](#bm-bet-009), [BM-BET-010](#bm-bet-010), [BM-BET-011](#bm-bet-011), [BM-BET-012](#bm-bet-012), [BM-BET-013](#bm-bet-013), [BM-BET-014](#bm-bet-014), [BM-BET-020](#bm-bet-020), [BM-BET-084](#bm-bet-084), [BM-BET-085](#bm-bet-085)

<a id="uc-0050"></a>
#### UC-0050 · Geräteinformationen in der gewählten Sprache nutzen

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0050)

**Akteur** Betreiber und Home Assistant · Geräteansicht und Meldungen

**Ziel** Geräte-, Karten- und Meldungstexte passend anzeigen

**Voraussetzungen** Konfigurierte Geräteansichten, Benutzer- und Systemsprache

**Auslöser** Karte öffnen, Sprache ändern oder neue Geräteantwort erhalten

**Normalablauf** Die Geräteansichten und bekannte Daten schon während der Erstplanung zeigen. Fremde Aktualisierungen ohne Verlust der geöffneten Ansicht verarbeiten und verspätete Planquellen dem Eintrag zuordnen. Übersetzbare Kartentexte mit Benutzersprache aktualisieren. Systemmeldungen und Exporttabellen nach Systemsprache formatieren.

**Fehlerpfade** Nicht unterstützte Sprache verwendet englische Kartenbeschriftung. Alte Antwortgenerationen werden verworfen. Ein individuell vergebener Titel bleibt erhalten.

**Ergebnis** Ansicht bleibt aktuell und zeigt individuelle Benennung sowie bekannte Daten.

**Anforderungen** [BM-BET-015](#bm-bet-015), [BM-BET-016](#bm-bet-016), [BM-BET-017](#bm-bet-017), [BM-BET-018](#bm-bet-018), [BM-BET-019](#bm-bet-019), [BM-BET-078](#bm-bet-078), [BM-BET-079](#bm-bet-079), [BM-BET-080](#bm-bet-080), [BM-BET-086](#bm-bet-086), [BM-BET-142](#bm-bet-142), [BM-BET-143](#bm-bet-143), [BM-BET-144](#bm-bet-144)

<a id="uc-0051"></a>
#### UC-0051 · Geschützten Download erstellen, abrufen und auslaufen lassen

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0051)

**Akteur** Angemeldeter Benutzer und Home Assistant · Export und Download

**Ziel** Profildaten und Stundenwerte mit kontrollierter Freigabe erhalten

**Voraussetzungen** Geladener Eintrag und für den Export geeignete Daten

**Auslöser** Exportdienst mit lokaler Zieldatei oder Download-Option

**Normalablauf** Zulässige Zielpfade und Endungen prüfen. Beim lokalen Export die Datei am privaten Ziel schreiben. Bei einem kontogebundenen Download den Inhalt unter einer undurchsichtigen Kennung für das anfordernde Konto registrieren und den Ablauf melden. Eine zusätzliche Exportdatei am angeforderten Ziel entfällt. Nach Neustart den ursprünglichen Ablauf erhalten.

**Fehlerpfade** Pfad außerhalb des Exportbereichs und fehlende Stundenplandaten erzeugen Fehler. Fremdes Konto, fehlende Anmeldung oder abgelaufene Kennung erhalten keinen Inhalt. Ohne Benutzerkontext bleibt der mögliche Export im privaten Verzeichnis. Nach 3.600 Sekunden entfallen Downloadinhalt und Hinweis. Andere Downloads behalten ihre Fristen.

**Ergebnis** Export ist lokal nutzbar oder für das anfordernde Konto bis zur gebuchten Stunde abrufbar. Die URL enthält keinen privaten Zielpfad.

**Anforderungen** [BM-BET-021](#bm-bet-021), [BM-BET-022](#bm-bet-022), [BM-BET-023](#bm-bet-023), [BM-BET-024](#bm-bet-024), [BM-BET-025](#bm-bet-025), [BM-BET-026](#bm-bet-026), [BM-BET-081](#bm-bet-081), [BM-BET-089](#bm-bet-089), [BM-BET-090](#bm-bet-090), [BM-BET-091](#bm-bet-091), [BM-BET-092](#bm-bet-092)

<a id="uc-0052"></a>
#### UC-0052 · Dienste, Gerätesnapshot und Diagnose verwenden

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0052)

**Akteur** Angemeldeter Benutzer, Einrichter und Home Assistant · Dienste und Diagnose

**Ziel** Gezielt Daten lesen oder ausdrücklich begrenzte Wartung auslösen

**Voraussetzungen** Geladene Integration und je Dienst erforderliche Berechtigung und Auswahl

**Auslöser** Geräteabfrage, Diagnosedownload, Endlasttest oder Historienreparatur

**Normalablauf** Geräteabfrage authentifizieren, geladenen Eintrag und gewünschte Geräte nach Leserecht eingrenzen und einen lernfreien Snapshot liefern. Endlasttest und Reparatur nur für die gewählte Kaskade bzw. bestätigten Zeitraum ausführen. Diagnose vor Herausgabe redigieren.

**Fehlerpfade** Fehlende Authentifizierung oder nicht eindeutige Auswahl verhindert die Aktion. Betriebsaufzeichnung verbleibt lokal.

**Ergebnis** Gewählte Daten bzw. das begrenzte Ergebnis stehen bereit, während der Lernzustand beim Lesen unverändert bleibt.

**Anforderungen** [BM-BET-027](#bm-bet-027), [BM-BET-028](#bm-bet-028), [BM-BET-029](#bm-bet-029), [BM-BET-030](#bm-bet-030), [BM-BET-031](#bm-bet-031), [BM-BET-032](#bm-bet-032), [BM-BET-033](#bm-bet-033), [BM-BET-034](#bm-bet-034)

<a id="uc-0053"></a>
#### UC-0053 · Mess- und Auftragschronik pro Tag führen

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0053)

**Akteur** Home Assistant, Messgeräte und Aktoren · Betriebsjournal

**Ziel** Verlauf mit Planbezug und Messabdeckung erklären

**Voraussetzungen** Veröffentlichter Plan und zugeordnete Beobachtungen

**Auslöser** Planwechsel, Messwert, Aktormeldung, Mitternacht oder Neustart

**Normalablauf** Abschnitte dem gültigen Plan zuordnen und physische Meldung vom Schaltauftrag trennen. Gültige Leistung bis zur Frischegrenze ansetzen und an HA-Mitternacht teilen.

**Fehlerpfade** Messlücken bleiben unbekannt. Zeit zwischen letzter Beobachtung und Wiederanlauf zählt nicht als gemessene Dauer.

**Ergebnis** Der Tagesbericht kann belegte Energie, Planbezug und Lücken getrennt ausweisen.

**Anforderungen** [BM-BET-035](#bm-bet-035), [BM-BET-036](#bm-bet-036), [BM-BET-037](#bm-bet-037), [BM-BET-038](#bm-bet-038), [BM-BET-039](#bm-bet-039), [BM-BET-040](#bm-bet-040), [BM-BET-041](#bm-bet-041)

<a id="uc-0054"></a>
#### UC-0054 · Archiv innerhalb seiner Aufbewahrungsgrenzen halten

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0054)

**Akteur** Home Assistant und Betreiber · Archivaufbewahrung

**Ziel** Details und Tagesberichte unter den beauftragten Grenzwerten speichern

**Voraussetzungen** Laufende Aufzeichnung und bestätigte Archivgrößen

**Auslöser** Neuer Ereignisblock, Kompaktierung oder Fristablauf

**Normalablauf** Zeitgrenzen mit tatsächlichen Zeitwerten auswerten, bestätigte Größen heranziehen und Detail-, Block-, logische und physische Grenzen getrennt durchsetzen. Berichtsdauer gesondert begrenzen.

**Fehlerpfade** Fehlende bestätigte Größen werden nicht als 0 angesetzt. Transaktionsdateien zählen zur Plattengrenze.

**Ergebnis** Archiv bleibt prüfbar innerhalb der zeitlichen und volumenbezogenen Grenzen.

**Anforderungen** [BM-BET-042](#bm-bet-042), [BM-BET-043](#bm-bet-043), [BM-BET-044](#bm-bet-044), [BM-BET-045](#bm-bet-045), [BM-BET-046](#bm-bet-046), [BM-BET-047](#bm-bet-047), [BM-BET-123](#bm-bet-123), [BM-BET-140](#bm-bet-140)

<a id="uc-0055"></a>
#### UC-0055 · Archiv beim Wiederanlauf übernehmen

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0055)

**Akteur** Home Assistant und Betreiber · Archivspeicher

**Ziel** Weiter starten und vorhandene Daten erhalten

**Voraussetzungen** Vorhandene oder beim ersten Start fehlende Archivdatei

**Auslöser** Setup, Wiederherstellung oder fehlgeschlagene Publikation

**Normalablauf** Einrichtung und erste Planung unabhängig vom Archiv starten. Schreibfreigabe getrennt melden. Gültige Rekonstruktion übernehmen, verbliebene Stunden bei lokal begrenzter Beschädigung erhalten und zulässige Laufzeitdaten separat führen.

**Fehlerpfade** Verweigerter Lesezugriff oder unlesbares Archiv ohne gültigen Ersatz hält die Speichersperre. Fehlgeschlagene Publikation bewahrt die letzte gespeicherte Generation.

**Ergebnis** Gültige Historie ist verfügbar oder eine begründete Schreibsperre wirkt, während Betrieb und kleine Laufzeitdaten weitergehen können.

**Anforderungen** [BM-BET-048](#bm-bet-048), [BM-BET-049](#bm-bet-049), [BM-BET-050](#bm-bet-050), [BM-BET-051](#bm-bet-051), [BM-BET-052](#bm-bet-052), [BM-BET-053](#bm-bet-053), [BM-BET-082](#bm-bet-082), [BM-BET-083](#bm-bet-083), [BM-BET-121](#bm-bet-121), [BM-BET-122](#bm-bet-122)

<a id="uc-0056"></a>
#### UC-0056 · Plan und Betriebsbericht lokal nachrechnen

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0056)

**Akteur** Fachprüfer · lokale Auswertung

**Ziel** Aufzeichnung reproduzieren und Ursachen abgrenzen

**Voraussetzungen** Gespeicherter Plan mit effektiver Konfiguration und Eingängen

**Auslöser** Replay, Archivrekonstruktion oder Rastervergleich

**Normalablauf** Unveränderten Originalplan als Referenz lesen, fehlende oder unzulässige Eingaben prüfen, Ergebnis und Abweichung einschließlich Laufzeit-/Leistungsanteil ausweisen.

**Fehlerpfade** Doppelte Beobachtungen und nicht unterstützte Datentypen werden zurückgewiesen. Vergleichsraster überschreibt das Original nicht.

**Ergebnis** Lokale Gegenrechnung liefert eine zuordenbare Abweichung oder einen verständlichen Eingabefehler.

**Anforderungen** [BM-BET-054](#bm-bet-054), [BM-BET-055](#bm-bet-055), [BM-BET-056](#bm-bet-056), [BM-BET-057](#bm-bet-057), [BM-BET-058](#bm-bet-058), [BM-BET-087](#bm-bet-087), [BM-BET-088](#bm-bet-088)

<a id="uc-0057"></a>
#### UC-0057 · Planungszustand bei langsamem Lauf sichtbar halten

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0057)

**Akteur** Home Assistant und Betreiber · Planung und Schutz

**Ziel** Bereitschaft, Schutz und Abbruch neben der wirtschaftlichen Rechnung erhalten

**Voraussetzungen** Eingerichteter Eintrag und asynchrone Planung

**Auslöser** Erststart, paralleler Auslöser, Slotablauf oder Entladen

**Normalablauf** Entitäten unabhängig vom ersten Wirtschaftslauf bereitstellen, eine Rechnung je Eintrag zulassen und separaten Diagnosestatus publizieren. Schutz während der Rechnung weiter ausführen.

**Fehlerpfade** Überholter Slot trägt keinen neuen Start. Entladen bricht ausstehende Berechnung ab und wartet auf ihr Ende.

**Ergebnis** Planung, ausstehende Eingaben und Betriebsbereitschaft bleiben gesondert sichtbar.

**Anforderungen** [BM-BET-059](#bm-bet-059), [BM-BET-060](#bm-bet-060), [BM-BET-061](#bm-bet-061), [BM-BET-062](#bm-bet-062), [BM-BET-063](#bm-bet-063), [BM-BET-120](#bm-bet-120)

<a id="uc-0058"></a>
#### UC-0058 · Reale Überschussenergie aus Zählern verbuchen

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0058)

**Akteur** Zugeordnete Energiezähler und Home Assistant · Ist-Bilanz

**Ziel** Korrigierten Export aus tatsächlich beobachteten Differenzen bestimmen

**Voraussetzungen** Zugeordneter Exportzähler und optionale externe Lastzähler

**Auslöser** Neuer Zählerstand, Ausfall, Korrektur oder Quellenwechsel

**Normalablauf** Ersten gültigen Stand als Basis setzen und Einheiten je Zähler normieren. Erwartete Differenzen ereignisgesteuert einlesen, externe Energie aus verrechenbarem Export abziehen und Restschuld mitführen. Laufzeitersatz ohne Zähler erst ab seiner belegten Basis anwenden.

**Fehlerpfade** Implausible, nicht endliche oder nach einer Ausfallmarke nicht belegte Differenzen ausschließen. Unbekannte Einheit nach dem vereinbarten kWh-Ersatz mit Hinweis behandeln. Entfernte Rolle meldet keine überholten Sensoren weiter.

**Ergebnis** Bilanz schließt neue Zähler bis zur Planpublikation ein. Korrekturschuld und gültige Basis bleiben bei Tageswechsel und Neustart erhalten.

**Anforderungen** [BM-BET-064](#bm-bet-064), [BM-BET-065](#bm-bet-065), [BM-BET-066](#bm-bet-066), [BM-BET-067](#bm-bet-067), [BM-BET-068](#bm-bet-068), [BM-BET-069](#bm-bet-069), [BM-BET-070](#bm-bet-070), [BM-BET-097](#bm-bet-097), [BM-BET-098](#bm-bet-098), [BM-BET-101](#bm-bet-101), [BM-BET-102](#bm-bet-102), [BM-BET-103](#bm-bet-103), [BM-BET-104](#bm-bet-104), [BM-BET-105](#bm-bet-105), [BM-BET-106](#bm-bet-106), [BM-BET-108](#bm-bet-108), [BM-BET-111](#bm-bet-111)

<a id="uc-0059"></a>
#### UC-0059 · Tages-Istwerte veröffentlichen und wiederherstellen

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0059)

**Akteur** Betreiber, Home Assistant und Einspeisemessung · Ist-Bilanz

**Ziel** Realisierte und geplante Energie derselben Anlage vergleichen

**Voraussetzungen** Lokale Tageszählung und Einspeiseintegral

**Auslöser** Mitternacht, Neustart oder neue Bilanzpublikation

**Normalablauf** Tageswerte neu beginnen oder bei Wiederanlauf am selben Tag gespeicherte Werte weiterführen. Monotonen Langzeitzähler und Tageswerte in kWh veröffentlichen. Identischen Ist-Block an der Prognose anzeigen.

**Fehlerpfade** Ein deaktiviertes optionales Ist-Modul beeinflusst den Planungsausgang nicht. Tageswechsel setzt das Tagesintegral zurück.

**Ergebnis** Realisierte Anteile stehen getrennt von geplantem Überschuss in Sensoren und Karte.

**Anforderungen** [BM-BET-071](#bm-bet-071), [BM-BET-072](#bm-bet-072), [BM-BET-073](#bm-bet-073), [BM-BET-074](#bm-bet-074), [BM-BET-075](#bm-bet-075), [BM-BET-076](#bm-bet-076), [BM-BET-077](#bm-bet-077), [BM-BET-107](#bm-bet-107), [BM-BET-109](#bm-bet-109), [BM-BET-110](#bm-bet-110)

<a id="uc-0060"></a>
#### UC-0060 · Frühere Kaskadenbindung sicher abschalten

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0060)

**Akteur** Einrichter, Home Assistant und Kaskadenaktoren · Kaskadencontroller

**Ziel** Alte Aktoren nach Zuordnungsänderung weiter sicher führen

**Voraussetzungen** Dauerhaft gesicherte letzte vollständige Aktorbindung

**Auslöser** Neue Konfiguration, Reload oder verlangte Abschaltung

**Normalablauf** Frühere Zuordnung und Besitz bis zur bestätigten Abschaltung nutzen.

**Fehlerpfade** Bei fehlgeschlagenem Abschalten bleiben alte Zuordnung und zugehöriger Besitz gespeichert.

**Ergebnis** Die Altbindung ist erst nach erfolgreicher Abschaltung entbehrlich.

**Anforderungen** [BM-BET-099](#bm-bet-099), [BM-BET-100](#bm-bet-100)

<a id="uc-0061"></a>
#### UC-0061 · Automatische Anwesenheit und Abwesenheit bewerten

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0061)

**Akteur** Betreiber, Home Assistant und Präsenzmelder · Anwesenheitsmodell

**Ziel** Evidenzabhängiges Profil mit manueller Hoheit erhalten

**Voraussetzungen** Wahl zwischen aus, beobachten und automatisch, optionale Tür- und Präsenzsignale

**Auslöser** Türzyklus, neuer Besuch, Leerstand oder Reload

**Normalablauf** Präsenzstärke und Dauer prüfen, Türereignisse und gemeinsamen Besuchsbeginn einordnen und Lernprofil passend umstellen. Manuelle Wahl und bestätigte Zeiten bewahren.

**Fehlerpfade** Unzureichende Präsenz oder unbestätigter Leerstand begründet keine automatische Übergabe. Beobachten ändert keine Schaltung und keinen Profilschalter.

**Ergebnis** Status, Gründe, Melderbeiträge, Profil und nächste Entscheidung sind sichtbar.

**Anforderungen** [BM-PRESENCE-01](#bm-presence-01), [BM-PRESENCE-02](#bm-presence-02), [BM-PRESENCE-03](#bm-presence-03), [BM-PRESENCE-04](#bm-presence-04), [BM-PRESENCE-05](#bm-presence-05), [BM-PRESENCE-06](#bm-presence-06), [BM-PRESENCE-07](#bm-presence-07)

<a id="uc-0062"></a>
#### UC-0062 · Manuell gewählten Urlaub ausdrücklich übergeben

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0062)

**Akteur** Betreiber, Home Assistant und Türkontakt · Anwesenheitsmodell

**Ziel** Rückkehr erkennen und Bedienerentscheidung behalten

**Voraussetzungen** Aktive manuelle Urlaubswahl und nutzbare Automatik

**Auslöser** Vormerken, widerrufen oder Wohnungstür öffnen

**Normalablauf** Übergabe ausdrücklich vormerken und erste Türöffnung als Besuchsauslöser mit regulärer Evidenz qualifizieren. Eine erneute Bedienung des Urlaubsschalters hebt die Vormerkung auf.

**Fehlerpfade** Moduswechsel allein beendet den manuellen Urlaub nicht. Ohne passende Evidenz oder nach Widerruf bleibt die Wahl geschützt.

**Ergebnis** Urlaub endet nur nach gültiger Übergabe oder Bedienung. Vorauswahl und Zustandswechsel sind erkennbar.

**Anforderungen** [BM-PRESENCE-08](#bm-presence-08), [BM-PRESENCE-09](#bm-presence-09), [BM-PRESENCE-10](#bm-presence-10)

<a id="uc-0063"></a>
#### UC-0063 · Archivgeneration und Folgeschreiben verifizieren

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0063)

**Akteur** Home Assistant und Instandhalter · Archivspeicher

**Ziel** Vollständigen, nachweislich intakten Bestand behalten

**Voraussetzungen** Dekodiertes Archiv, Chunk-Sequenz und vorhandene Sicherung

**Auslöser** Wiederverwendung, Übernahme oder Manifestwechsel

**Normalablauf** Inhalte und Sequenzfolge erneut prüfen, Replay-Pflichtangaben validieren und erst dann Sicherung rotieren. Nach Manifestwechsel bestätigte Sequenzen genau einmal aus Warteschlange und RAM entfernen. Diagnose zeigt Prüfung und Ressourcenverbrauch je Phase.

**Fehlerpfade** Widersprüchliche Generation, beschädigte Zeitangabe oder übergroßes Primärmanifest darf die intakte Sicherung nicht verdrängen.

**Ergebnis** Aktive Generation und letzte intakte Sicherung sind eindeutig. Dekodierter Plan wird nur mit nachweislich gleichen geprüften Inhalten wiederverwendet.

**Anforderungen** [BM-BET-124](#bm-bet-124), [BM-BET-125](#bm-bet-125), [BM-BET-134](#bm-bet-134), [BM-BET-135](#bm-bet-135), [BM-BET-136](#bm-bet-136), [BM-BET-137](#bm-bet-137), [BM-BET-138](#bm-bet-138), [BM-BET-139](#bm-bet-139)

<a id="uc-0064"></a>
#### UC-0064 · Passive Betriebsqualität messen und offenlegen

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0064)

**Akteur** Betreiber, Home Assistant und Messgeräte · Betriebsdiagnose

**Ziel** Prognosefehler, Messabdeckung und Aktorstatus nachvollziehen

**Voraussetzungen** Minutenbasierte Beobachtungen und zuvor publizierte Prognosen

**Auslöser** Beobachtungsfenster wählen oder Karte öffnen

**Normalablauf** Letzte 24, 72 oder 168 reale Stunden auswerten, passende Vergleichsprognose und Messgrenze wählen, Schaltanforderung, Dienst und physische Rückmeldung getrennt verdichten. Auswahl und Aufklappen in der Vollansicht der fünf Karten per Tastatur ermöglichen.

**Fehlerpfade** Unbelegte Beobachtungen bleiben unbekannt. Ein außerhalb der AC-Hausmessgrenze geplantes Gerät wird im Vergleich abgezogen. Verdichtung bleibt vom schreibgesperrten Betriebsarchiv unabhängig.

**Ergebnis** Alle ausführlichen Karten zeigen je Eintrag dieselben passiven Kennzahlen samt Abdeckung und lokaler Auswahl.

**Anforderungen** [BM-BET-126](#bm-bet-126), [BM-BET-127](#bm-bet-127), [BM-BET-128](#bm-bet-128), [BM-BET-129](#bm-bet-129), [BM-BET-130](#bm-bet-130), [BM-BET-131](#bm-bet-131), [BM-BET-132](#bm-bet-132), [BM-BET-133](#bm-bet-133)

<a id="uc-0065"></a>
#### UC-0065 · Eine bedingte SOC-Hauptkurve ablesen

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0065)

**Akteur** Betreiber und Home Assistant · SOC-Sensor und Prognosekarte

**Ziel** Erwartete SOC-Entwicklung für fortgesetzte vergleichbare Versorgung erkennen

**Voraussetzungen** Qualifiziertes Beobachtungsfenster oder ausdrücklich erlaubter vorläufiger Anlauf

**Auslöser** Planpublikation, Evidenzverlust oder Quellenänderung

**Normalablauf** Gültige Erwartung als Hauptwert und einzige Prognoselinie bis zum physischen Planende oder früherem Gültigkeitsende zeigen. Kurvenwerte, Ablesung und barrierefreie Beschreibung auf dieselbe Zeitachse beziehen. Hinweise zu Ende und Messbasis lesen. Lade- und Entladeleistung der gewählten Kurve anhand derselben Zeitmarke prüfen.

**Fehlerpfade** Beim Widerruf unmittelbar auf den Sicherheitsplan zurückfallen. Der nächste gültige Plan kann eine verfügbare qualifizierte Betriebsprognose veröffentlichen. Die getrennte Planung und Freigabe bleiben unabhängig von der Anzeige. Die Lade- und Entladeleistung fällt zusammen mit der Kurve auf den Sicherheitsplan zurück.

**Ergebnis** Auch bei einem Horizont über 24 Stunden ist die Linie konsistent und eine ausfallende Schätzung wird nicht weiter angezeigt.

**Anforderungen** [BM-BET-141](#bm-bet-141), [BM-BET-161](#bm-bet-161), [BM-SIG-026](#bm-sig-026)

<a id="uc-0072"></a>
#### UC-0072 · Netzladeauftrag in HA anzeigen und bedienen

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0072)

**Akteur** Betreiber und Home Assistant

**Ziel** Speicher auswählen und einmalige Ladung vorsehen, ändern oder abbrechen

**Voraussetzungen** Freigegebene Speicherentität, HA-Ortszeit und Administratorkonto

**Auslöser** Aufruf einer HA-Aktion oder Bedienung einer ausführlichen Karte

**Normalablauf** 1. Ziel und Zeit auswählen. 2. Serverseitige Vorschau lesen. 3. Auftrag speichern, ändern oder abbrechen. 4. Live-Status am Speicher verfolgen.

**Fehlerpfade** Bei ungültiger Ortszeit oder einem Dienstfehler bleibt der Entwurf erhalten. Sperrgründe und unerreichbare Ziele sind in der Vorschau sichtbar.

**Ergebnis** Die ausführlichen Karten und Entitäten zeigen denselben Auftragszustand sowie getrennte Plan- und Ist-Werte.

**Anforderungen** [BM-BET-145](#bm-bet-145), [BM-BET-146](#bm-bet-146), [BM-BET-148](#bm-bet-148), [BM-BET-149](#bm-bet-149), [BM-BET-150](#bm-bet-150), [BM-BET-151](#bm-bet-151), [BM-BET-152](#bm-bet-152), [BM-BET-153](#bm-bet-153), [BM-BET-154](#bm-bet-154), [BM-BET-155](#bm-bet-155), [BM-SIG-033](#bm-sig-033)

<a id="uc-0074"></a>
#### UC-0074 · Anlage aus der Seitenleiste öffnen

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0074)

**Akteur** Betreiber und Home Assistant

**Ziel** Messungen und nächste Aktionen beim aktuellen Anlagenstand überblicken

**Voraussetzungen** Geladene Integration und aktives Konto

**Auslöser** Menüeintrag wählen oder Seite neu laden

**Normalablauf** Anlage abrufen, lesbare Rollen auflösen und Flüsse, Speicher, Prognose und Tageswerte vergleichen. Pfeil und Leistung je Messstelle ablesen. Die AC-Nettoleistung des Wechselrichters vom separaten Batteriesaldo unterscheiden. AC-Aufnahme und DC-Abgabe je Netzteil, beide Seiten des Wandlers und den Austausch mit dem 48-V-Kreis vom Batteriesaldo unterscheiden. Für den örtlichen Tag die bisherige Messung, die Restprognose und die Tageserwartung ablesen.

**Fehlerpfade** Bei fehlendem Plan bleiben Messungen und Geräte zugänglich. Ein fremder Menüpfad bleibt erhalten. Ein Kontowechsel verwirft den bisherigen Bestand. Ohne drei unterschiedliche aktuelle AC-Messquellen bleibt die berechnete AC-Restlast offen. Fehlt eine neuere HA-Meldezeit, läuft auch eine bisher gleichbleibende Leistung ab. Eine fehlende Gegenmessung sperrt keine eigenständig belegte Richtung. Widersprüche stoppen die Bewegung am betroffenen Pfad. Bei reduzierter Bewegung bleibt die Richtung der gemessenen Pfade erkennbar. Eine lückenhafte Messspanne erhält einen Grund und keine zusammengeführte Tagessumme.

**Ergebnis** Die Seite zeigt die belegten Werte der zugänglichen Anlage.

**Anforderungen** [BM-BET-156](#bm-bet-156), [BM-BET-157](#bm-bet-157), [BM-BET-158](#bm-bet-158), [BM-BET-164](#bm-bet-164), [BM-BET-168](#bm-bet-168), [BM-BET-172](#bm-bet-172)

<a id="uc-0075"></a>
#### UC-0075 · Von der Kurzkarte zu den Details wechseln

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0075)

**Akteur** Dashboard-Benutzer und Home Assistant

**Ziel** Relevante Kennwerte lesen und bei Bedarf den ausführlichen Bericht öffnen

**Voraussetzungen** Eine der fünf Lovelace-Karten

**Auslöser** Karte antippen, Eingabetaste drücken oder Ansicht im Editor ändern

**Normalablauf** Kennwert und Hinweise prüfen, dem Link folgen oder im Editor die Vollansicht wählen.

**Fehlerpfade** Eine fehlende Messung bleibt unbekannt. Ein abgelaufener Plan entzieht Empfehlungen. Nach Rechteverlust entfällt die bisherige Gerätehistorie.

**Ergebnis** Das passende Ziel ist geöffnet oder die bisherige Karte mit ihrer Konfiguration sichtbar. Die Planung übernimmt den angezeigten Prognosezeitraum.

**Anforderungen** [BM-BET-159](#bm-bet-159), [BM-BET-160](#bm-bet-160), [BM-BET-162](#bm-bet-162), [BM-BET-168](#bm-bet-168)

<a id="uc-0076"></a>
#### UC-0076 · Prognose und Schaltspuren vergleichen

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0076)

**Akteur** Betreiber und Home Assistant

**Ziel** Planwerte am selben Zeitpunkt und für dieselbe Anlage vergleichen

**Voraussetzungen** Gültiger Plan und lesbare Prognose

**Auslöser** Zeitpunkt auf der Kurve auswählen oder einen Zeitlink öffnen

**Normalablauf** Zeitraum wählen, Zeitmarke verschieben, Ertrag und Verbrauch ablesen, Gerät filtern und in die Detailansicht springen. In der Bilanz Netzregelungs-Sollwert, Netzexport, Batterieladung und vorgezogene Einspeisung unterscheiden. Zum Versorgungsende springen und Lade- und Entladeleistung der dargestellten SOC-Kurve prüfen.

**Fehlerpfade** Mess- und Preislücken bleiben offen. Eine Warnung außerhalb des Filters bleibt sichtbar. Ein Planverlust zieht die Spuren zurück. Auch eine echte Lücke unter einer Millisekunde unterbricht die Abdeckung.

**Ergebnis** Zeitbezug, gewähltes Gerät und offene Bestätigungen sind eindeutig. Ein bestätigter Ruhezustand erscheint ohne offene Schaltmeldung. Eine tatsächliche Leistungsänderung innerhalb einer Stunde ist am zugehörigen Zeitpunkt ablesbar. Meldungen benennen den fehlenden Beleg und vorhandene Soll- und Istwerte.

**Anforderungen** [BM-BET-161](#bm-bet-161), [BM-BET-162](#bm-bet-162), [BM-BET-163](#bm-bet-163), [BM-BET-165](#bm-bet-165)

<a id="uc-0077"></a>
#### UC-0077 · Zusatzspeicher über einen vorgeschalteten Speicher laden

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0077)

**Akteur** Administrator und Home Assistant

**Ziel** Den vorgesehenen Speicher innerhalb des Bezugsrahmens laden

**Voraussetzungen** Freigegebener Speicher und aktive Netzladefunktion

**Auslöser** Ziel aus Übersicht oder Geräteliste öffnen

**Normalablauf** Zielkennung, Ladeweg, letzten Messzeitpunkt und Spielraum prüfen. Ziel, Zeitfenster und Kosten in der Vorschau kontrollieren und den Auftrag ausdrücklich bestätigen.

**Fehlerpfade** Ohne vollständigen Pfad entfallen unbelegte Zwischenschritte. Ein Planverlust lässt den Entwurf stehen. Beim Rollenwechsel entfällt der Zugriff.

**Ergebnis** Der Auftrag und die Schaltmeldungen sind dem gewählten Speicher zugeordnet. Der gespeicherte Speicherstand bleibt mit Zeitangabe als frühere Beobachtung erkennbar.

**Anforderungen** [BM-BET-145](#bm-bet-145), [BM-BET-148](#bm-bet-148), [BM-BET-149](#bm-bet-149), [BM-BET-166](#bm-bet-166), [BM-BET-168](#bm-bet-168)

<a id="uc-0078"></a>
#### UC-0078 · Betriebsaktion kontrolliert auslösen

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0078)

**Akteur** Berechtigter Betreiber und Home Assistant

**Ziel** Eine Einstellung ändern und den gemeldeten Zustand prüfen

**Voraussetzungen** Lesbare und für die Aktion freigegebene Entität

**Auslöser** Bedienung unter Betrieb oder auf der Gerätekarte öffnen und für einen manuellen Schaltbefehl zunächst die Last übernehmen

**Normalablauf** Ziel und Aktion prüfen, bestätigen, dann die Zustandsmeldung des Geräts abwarten. Eine binäre Einstellung per Schalter bedienen und einen einmaligen Vorgang per Schaltfläche auslösen.

**Fehlerpfade** Bei Abbruch wird kein Dienst aufgerufen. Ablehnung und fehlende Bestätigung bleiben erkennbar. Ohne Steuerrecht entfällt die Bedienung.

**Ergebnis** Der Betreiber kann den gewünschten Zustand mit der Rückmeldung vergleichen. Der zugängliche Schalterstatus entspricht der HA-Rückmeldung.

**Anforderungen** [BM-BET-158](#bm-bet-158), [BM-BET-167](#bm-bet-167), [BM-BET-168](#bm-bet-168)

<a id="uc-0080"></a>
#### UC-0080 · Ausgefallene Leistungsquelle einordnen

[Quelle](anwendungsfaelle/06-betrieb.md#uc-0080)

**Akteur** Betreiber, Administrator und Home Assistant

**Ziel** Vorübergehende Sensorausfälle in Energiefluss, Plan und Auswertung nachvollziehen

**Voraussetzungen** Eine korrekt zugeordnete Momentan-Leistungsquelle und gültiger Zeitbezug

**Auslöser** Leistungssensor fällt aus oder hört auf, seinen bestätigten Nullwert zu melden

**Normalablauf** Frist abwarten, 0 W als Ersatz ausweisen, abgeleitete Schätzungen markieren und belegte Ersatzzeit im Admin-Bericht getrennt erfassen. Der Plan berücksichtigt die Schätzung bei inaktiven Lasten.

**Fehlerpfade** Falsche Einheiten oder unklare Laufzustände bleiben ohne Freigabe aus der Schätzung. Die reale Leistungsreserve bleibt bei laufenden Lasten erhalten. Ein Neustart begrenzt die Auswertung auf belegte Zeitabschnitte.

**Ergebnis** Die nächste gültige Messung beendet die Ersatzphase, die Herkunft bleibt im Bericht erkennbar.

**Anforderungen** [BM-BET-169](#bm-bet-169), [BM-BET-170](#bm-bet-170), [BM-BET-171](#bm-bet-171)

<a id="teil-2"></a>
## Fachanforderungen

### Anlage und Konfiguration

<a id="bm-anl-001"></a>
#### BM-ANL-001 · Installationsziel

[Quelle](01-anlage.md#bm-anl-001)

**Vertrag** Der Battery Manager muss sich über HACS als Home-Assistant-Integration unter der Domäne `battery_manager` installieren lassen.

**Abnahmekriterium** Die Integration liegt nach Installation des kompatiblen Release in `custom_components/battery_manager` und ist in der HA-Integrationsauswahl auffindbar. Die Metadaten des Bezugsstands nennen HA ab 2026.8.0 und HACS ab 1.2.0.

**Quelle** HA, [Manifest](../../custom_components/battery_manager/manifest.json)

**Stand** I/R

**Prüfhinweis** [test_setup_wizard_completes_with_sectioned_steps](../../tests/ha/test_config_flow.py#L740) · HACS-Neuinstallation und Auffindbarkeit im leeren Zielsystem separat prüfen.

**Anwendungsfälle** [UC-0001](#uc-0001)

**Weitere Prüfungen** [GAP-0001](#gap-0001), [GAP-0011](#gap-0011), [GAP-0016](#gap-0016)

**Primäre ADR** [ADR-001](#adr-001)

**Ergänzende ADR** [ADR-096](#adr-096), [ADR-097](#adr-097), [ADR-098](#adr-098)

<a id="bm-anl-002"></a>
#### BM-ANL-002 · Eine geregelte Anlage

[Quelle](01-anlage.md#bm-anl-002)

**Vertrag** Der Einrichtungsdialog muss einen zweiten Battery-Manager-Haupteintrag in derselben HA-Instanz ablehnen.

**Abnahmekriterium** Bei vorhandenem Eintrag endet der zweite Einrichtungsversuch mit `single_instance_allowed`.

**Quelle** K

**Stand** I/R

**Prüfhinweis** [test_second_entry_aborts_single_instance](../../tests/ha/test_config_flow.py#L1375)

**Anwendungsfälle** [UC-0001](#uc-0001)

**Primäre ADR** [ADR-001](#adr-001)

<a id="bm-anl-003"></a>
#### BM-ANL-003 · Einrichtung über die Oberfläche

[Quelle](01-anlage.md#bm-anl-003)

**Vertrag** Der Einrichter muss eine Grundkonfiguration über die HA-Dialoge anlegen können.

**Abnahmekriterium** Gültige Angaben zu SOC, PV und Anlagendaten führen nach dem letzten Schritt zu einem Konfigurationseintrag.

**Quelle** K

**Stand** I/R

**Prüfhinweis** [test_setup_wizard_completes_with_sectioned_steps](../../tests/ha/test_config_flow.py#L740)

**Anwendungsfälle** [UC-0001](#uc-0001)

**Primäre ADR** [ADR-001](#adr-001)

<a id="bm-anl-004"></a>
#### BM-ANL-004 · Geräteidentität

[Quelle](01-anlage.md#bm-anl-004)

**Vertrag** Der Battery Manager muss eine zu einem Geräteeintrag gehörende Entität dem zugehörigen HA-Gerät zuordnen.

**Abnahmekriterium** Nach Laden des Eintrags erscheinen die Entitäten bei ihren jeweiligen Geräten.

**Quelle** G, KA

**Stand** B/R

**Prüfhinweis** [test_entities_survive_setup](../../tests/ha/test_device_per_subentry.py#L95)

**Anwendungsfälle** [UC-0001](#uc-0001)

**Primäre ADR** [ADR-002](#adr-002)

<a id="bm-anl-005"></a>
#### BM-ANL-005 · Fehlende Stützpfade

[Quelle](01-anlage.md#bm-anl-005)

**Vertrag** Der Battery Manager muss die Stützstatusanzeige auf konfigurierte Versorgungspfade beschränken.

**Abnahmekriterium** Eine Anlage ohne zugeordnetes Netzteil erhält keinen Statussensor für diesen Stützpfad.

**Quelle** DC

**Stand** B/R

**Prüfhinweis** [test_unconfigured_paths_create_no_support_sensors](../../tests/ha/test_binary_sensor.py#L69)

**Anwendungsfälle** [UC-0001](#uc-0001)

**Primäre ADR** [ADR-002](#adr-002)

<a id="bm-anl-006"></a>
#### BM-ANL-006 · Lasttyp

[Quelle](01-anlage.md#bm-anl-006)

**Vertrag** Der Einrichtungsdialog muss die Speicherparameter passend zum ausgewählten Lasttyp anbieten.

**Abnahmekriterium** Eine energielimitierte Last durchläuft den Speicherschritt. Eine Dauerlast überspringt ihn.

**Quelle** K, [Laststeuerung](../LOAD_CONTROL.md)

**Stand** B/R

**Prüfhinweis** [test_load_subentry_flow_shows_storage_for_energy_limited](../../tests/ha/test_config_flow.py#L817) und [test_load_subentry_flow_skips_storage_for_continuous_loads](../../tests/ha/test_config_flow.py#L772)

**Anwendungsfälle** [UC-0001](#uc-0001)

**Primäre ADR** [ADR-003](#adr-003)

<a id="bm-anl-007"></a>
#### BM-ANL-007 · Kaskadenreihenfolge

[Quelle](01-anlage.md#bm-anl-007)

**Vertrag** Der Battery Manager muss die vom Einrichter angegebene Reihenfolge der Kaskadenmitglieder speichern.

**Abnahmekriterium** Ein Eintrag mit zwei verschiedenen Mitgliedern enthält nach dem Speichern dieselbe Reihenfolge von Eingang zu Endlast.

**Quelle** KA

**Stand** B/R

**Prüfhinweis** [test_cascade_subentry_creates_ordered_topology](../../tests/ha/test_config_flow.py#L1912)

**Anwendungsfälle** [UC-0002](#uc-0002)

**Primäre ADR** [ADR-004](#adr-004)

<a id="bm-anl-008"></a>
#### BM-ANL-008 · Doppelte Aktorzuordnung

[Quelle](01-anlage.md#bm-anl-008)

**Vertrag** Der Battery Manager muss die Neukonfiguration eines Lastaktors ablehnen, wenn er bereits einem anderen exklusiven Steuerpfad gehört.

**Abnahmekriterium** Der zweite Einrichtungsversuch endet vor dem Speichern und lässt die bestehende Bindung wirksam.

**Quelle** KA, [Aktorbesitz](../../custom_components/battery_manager/actor_ownership.py)

**Stand** B/R

**Prüfhinweis** [test_load_flow_rejects_conflicting_actor_before_any_write](../../tests/ha/test_actor_ownership.py#L119)

**Anwendungsfälle** [UC-0002](#uc-0002)

**Primäre ADR** [ADR-005](#adr-005)

**Ergänzende ADR** [ADR-095](#adr-095)

<a id="bm-anl-009"></a>
#### BM-ANL-009 · Konflikt im Altbestand

[Quelle](01-anlage.md#bm-anl-009)

**Vertrag** Der Battery Manager muss den betroffenen automatischen Lastpfad bei einer bestehenden Doppelbelegung sperren.

**Abnahmekriterium** Eine Altbindung kollidiert mit der Versorgung. Der betroffene Pfad verliert seine Startfreigabe und der Versorgungspfad behält seinen Aktor.

**Quelle** [Betriebsvertrag](../project-knowledge/05-anlage-und-betrieb-runbook.md)

**Stand** B/R

**Prüfhinweis** [test_claims_block_complete_loads_and_cascades_but_preserve_supply](../../tests/ha/test_actor_ownership.py#L32)

**Anwendungsfälle** [UC-0002](#uc-0002)

**Primäre ADR** [ADR-005](#adr-005)

<a id="bm-anl-010"></a>
#### BM-ANL-010 · Reparaturhinweis

[Quelle](01-anlage.md#bm-anl-010)

**Vertrag** Home Assistant muss für den Betreiber einen Reparaturhinweis auf eine bestehende konkurrierende Aktorzuordnung anzeigen.

**Abnahmekriterium** Mit einem absichtlich doppelt zugeordneten Aktor ist die betroffene Bindung in der Reparaturansicht identifizierbar.

**Quelle** [Betriebsvertrag](../project-knowledge/05-anlage-und-betrieb-runbook.md)

**Stand** B/R

**Prüfhinweis** [test_legacy_collisions_recover_pure_loads_without_touching_supply](../../tests/ha/test_actor_ownership.py#L70)

**Anwendungsfälle** [UC-0002](#uc-0002)

**Primäre ADR** [ADR-005](#adr-005)

<a id="bm-anl-025"></a>
#### BM-ANL-025 · Gemeinsamer Endlastaktor

[Quelle](01-anlage.md#bm-anl-025)

**Vertrag** Die Konfiguration muss eine zweite Kaskade ablehnen, wenn ihre Endlast denselben physischen Schalter wie die Endlast einer vorhandenen Kaskade verwendet.

**Abnahmekriterium** Zwei verschiedene Endlast-IDs für denselben Schalter lösen `cascade_actor_in_use` aus.

**Quelle** RH R2

**Stand** B/R

**Prüfhinweis** [test_separate_cascades_cannot_alias_one_terminal_switch](../../tests/ha/test_config_flow.py#L2340)

**Anwendungsfälle** [UC-0002](#uc-0002)

**Primäre ADR** [ADR-004](#adr-004)

<a id="bm-anl-011"></a>
#### BM-ANL-011 · Vorbelegung

[Quelle](01-anlage.md#bm-anl-011)

**Vertrag** Der Dialog zur Neuzuordnung der Basisquellen muss die aktuelle SOC-Quelle und die drei gewählten PV-Tagesquellen anzeigen.

**Abnahmekriterium** Beim Öffnen eines bestehenden Eintrags entsprechen die vier Vorschläge den gespeicherten Entitäten.

**Quelle** PV R1

**Stand** B/R

**Prüfhinweis** [test_reconfigure_repoints_pv_and_preserves_everything_else](../../tests/ha/test_config_flow.py#L1199)

**Anwendungsfälle** [UC-0003](#uc-0003)

**Primäre ADR** [ADR-006](#adr-006)

<a id="bm-anl-012"></a>
#### BM-ANL-012 · Austausch einer Basisquelle

[Quelle](01-anlage.md#bm-anl-012)

**Vertrag** Der Battery Manager muss die geänderte Basisquellenauswahl beim erneuten Laden desselben Eintrags übernehmen.

**Abnahmekriterium** Nach Austausch der drei PV-Entitäten enthält derselbe Eintrag die drei neuen Zuordnungen.

**Quelle** PV R2

**Stand** B/R

**Prüfhinweis** [test_reconfigure_repoints_pv_and_preserves_everything_else](../../tests/ha/test_config_flow.py#L1199)

**Anwendungsfälle** [UC-0003](#uc-0003)

**Primäre ADR** [ADR-006](#adr-006)

<a id="bm-anl-013"></a>
#### BM-ANL-013 · Erhalt der übrigen Einstellungen

[Quelle](01-anlage.md#bm-anl-013)

**Vertrag** Die Neuzuordnung der Basisquellen muss die übrige Anlagenkonfiguration erhalten.

**Abnahmekriterium** SOC-Grenzen und die bereits vorhandene Last mit ihrer Leistung stehen nach dem Austausch unverändert im Eintrag.

**Quelle** PV R2, R5

**Stand** B/R

**Prüfhinweis** [test_reconfigure_repoints_pv_and_preserves_everything_else](../../tests/ha/test_config_flow.py#L1199)

**Anwendungsfälle** [UC-0003](#uc-0003)

**Primäre ADR** [ADR-006](#adr-006)

<a id="bm-anl-014"></a>
#### BM-ANL-014 · Entfernen optionaler Messquellen

[Quelle](01-anlage.md#bm-anl-014)

**Vertrag** Der Battery Manager muss das ausdrückliche Entfernen eines optional zugeordneten Leistungsmessers speichern.

**Abnahmekriterium** Eine zunächst gespeicherte Messquelle für die Betriebsaufzeichnung ist nach Leeren des Feldes nicht mehr zugeordnet. DC-Austausch, DC/DC-Eingang und DC/DC-Ausgang lassen sich für die Anzeige einzeln zuordnen und wieder leeren. Der Dialog weist Energiezähler und doppelte Zuordnungen für unterschiedliche Messgrenzen zurück. Eine reine Anzeigeänderung lässt den laufenden Controller und das Verbrauchslernen unverändert.

**Quelle** K, [Betriebsaufzeichnung](../F-OPERATION-HISTORY.md), [Energiefluss](../F-PANEL.md#energiefluss-und-speicherbedienung-ab-0890)

**Stand** B/R

**Prüfhinweis** [test_operation_measurement_sources_roundtrip_and_can_be_cleared](../../tests/ha/test_config_flow.py#L2391) · [test_display_power_sensors_setup_and_clear](../../tests/ha/test_config_flow.py#L2422) · [test_display_power_sensor_validation](../../tests/ha/test_config_flow.py#L2505) · [test_panel_display_changes_keep_running_controller](../../tests/ha/test_panel.py#L544) · [test_inventory_reserved_meter_rename_survives_display_edit](../../tests/ha/test_panel.py#L658)

**Anwendungsfälle** [UC-0003](#uc-0003)

**Primäre ADR** [ADR-006](#adr-006)

<a id="bm-anl-015"></a>
#### BM-ANL-015 · SOC-Grenzen

[Quelle](01-anlage.md#bm-anl-015)

**Vertrag** Die Konfiguration muss eine umgekehrte Reihenfolge von minimalem und maximalem Batterie-SOC ablehnen.

**Abnahmekriterium** Ein Minimum oberhalb des Maximums erzeugt einen Validierungsfehler.

**Quelle** K

**Stand** I/R

**Prüfhinweis** [test_options_flow_rejects_inverted_soc_bounds](../../tests/ha/test_config_flow.py#L1734)

**Anwendungsfälle** [UC-0004](#uc-0004)

**Primäre ADR** [ADR-007](#adr-007)

<a id="bm-anl-016"></a>
#### BM-ANL-016 · Hysterese

[Quelle](01-anlage.md#bm-anl-016)

**Vertrag** Die Konfiguration muss eine unzulässige Reihenfolge der Ein- und Ausschaltschwellen eines Stützpfads ablehnen.

**Abnahmekriterium** Liegt die Aktivierungsschwelle einer Stufe über ihrer Rückkehrschwelle, zeigt der Dialog einen Validierungsfehler.

**Quelle** K, DC

**Stand** I/R

**Prüfhinweis** [test_options_flow_rejects_bad_support_hysteresis](../../tests/ha/test_config_flow.py#L291)

**Anwendungsfälle** [UC-0004](#uc-0004)

**Primäre ADR** [ADR-007](#adr-007)

<a id="bm-anl-017"></a>
#### BM-ANL-017 · PV-Zeitfenster

[Quelle](01-anlage.md#bm-anl-017)

**Vertrag** Die Konfiguration muss eine ungültige Reihenfolge der PV-Zeitfenster ablehnen.

**Abnahmekriterium** Vertauschte Grenzen des Tagesprofils führen zu einem Feldfehler.

**Quelle** K

**Stand** I/R

**Prüfhinweis** [test_pv_step_rejects_misordered_windows](../../tests/ha/test_config_flow.py#L648)

**Anwendungsfälle** [UC-0004](#uc-0004)

**Primäre ADR** [ADR-007](#adr-007)

<a id="bm-anl-018"></a>
#### BM-ANL-018 · Einspeisevoraussetzung

[Quelle](01-anlage.md#bm-anl-018)

**Vertrag** Die Konfiguration muss die aktivierte vorgezogene Einspeisung bei fehlenden Pflichtentitäten ablehnen.

**Abnahmekriterium** Aktivieren ohne die notwendigen Zuordnungen liefert den in der Oberfläche sichtbaren Fehler.

**Quelle** V

**Stand** B/R

**Prüfhinweis** [test_options_flow_rejects_feedin_enabled_without_entities](../../tests/ha/test_config_flow.py#L1834)

**Anwendungsfälle** [UC-0004](#uc-0004)

**Primäre ADR** [ADR-007](#adr-007)

<a id="bm-anl-019"></a>
#### BM-ANL-019 · Einspeiseuntergrenze

[Quelle](01-anlage.md#bm-anl-019)

**Vertrag** Die Konfiguration muss für die vorgezogene Einspeisung einen Mindest-SOC oberhalb der Batterieuntergrenze verlangen.

**Abnahmekriterium** Ein Mindest-SOC gleich der Batterieuntergrenze wird abgewiesen.

**Quelle** V

**Stand** B/R

**Prüfhinweis** [test_options_flow_rejects_feedin_min_soc_not_above_battery_min](../../tests/ha/test_config_flow.py#L1863)

**Anwendungsfälle** [UC-0004](#uc-0004)

**Primäre ADR** [ADR-007](#adr-007)

<a id="bm-anl-020"></a>
#### BM-ANL-020 · Erhalt expliziter Grenzwerte

[Quelle](01-anlage.md#bm-anl-020)

**Vertrag** Die Migration muss bereits ausdrücklich konfigurierte Eskalationsschwellen erhalten.

**Abnahmekriterium** Nach der Migration stimmen die gespeicherten individuellen Schwellen mit den Ausgangswerten überein.

**Quelle** M, DC

**Stand** I/R

**Prüfhinweis** [test_migrate_preserves_explicit_escalation_values](../../tests/ha/test_config_flow.py#L534) · [test_migration_retains_all_explicit_support_thresholds](../../tests/ha/test_config_flow.py#L3262)

**Anwendungsfälle** [UC-0005](#uc-0005)

**Primäre ADR** [ADR-008](#adr-008)

<a id="bm-anl-021"></a>
#### BM-ANL-021 · Ältere Schwellenkonfiguration

[Quelle](01-anlage.md#bm-anl-021)

**Vertrag** Fehlen alle vier absoluten Eskalationsschwellen, muss die Migration sie aus den bisherigen Anlageneinstellungen ableiten.

**Abnahmekriterium** Bei vom Standard abweichendem Mindest-SOC entsprechen die migrierten Schwellen den bisherigen Schaltpunkten.

**Quelle** M, DC

**Stand** I/R

**Prüfhinweis** [test_migrate_backfills_escalation_thresholds_from_soc_min](../../tests/ha/test_config_flow.py#L485)

**Anwendungsfälle** [UC-0005](#uc-0005)

**Primäre ADR** [ADR-008](#adr-008)

<a id="bm-anl-022"></a>
#### BM-ANL-022 · Unbekannte Hauptversion

[Quelle](01-anlage.md#bm-anl-022)

**Vertrag** Die Migration muss einen Konfigurationseintrag mit unbekannter zukünftiger Hauptversion zurückweisen.

**Abnahmekriterium** Der Migrationsversuch liefert keine Erfolgsmeldung.

**Quelle** M

**Stand** I/R

**Prüfhinweis** [test_migrate_rejects_unknown_future_major_version](../../tests/ha/test_config_flow.py#L629)

**Anwendungsfälle** [UC-0005](#uc-0005)

**Primäre ADR** [ADR-008](#adr-008)

<a id="bm-anl-023"></a>
#### BM-ANL-023 · Altes Speicherziel

[Quelle](01-anlage.md#bm-anl-023)

**Vertrag** Der Battery Manager muss bei einem älteren Speicher ohne konfiguriertes Wiederaufladeziel die zusätzliche Zielnachladung deaktiviert lassen.

**Abnahmekriterium** Unverändertes erneutes Speichern eines alten Speichers erzeugt keine aktive Zielvorgabe.

**Quelle** S

**Stand** B/R

**Prüfhinweis** [test_storage_finish_keeps_missing_legacy_recovery_disabled](../../tests/ha/test_config_flow.py#L2795) · [test_load_subentry_flow_shows_storage_for_energy_limited](../../tests/ha/test_config_flow.py#L817)

**Anwendungsfälle** [UC-0005](#uc-0005)

**Primäre ADR** [ADR-003](#adr-003)

<a id="bm-anl-024"></a>
#### BM-ANL-024 · Unabhängige Ladefreigabe

[Quelle](01-anlage.md#bm-anl-024)

**Vertrag** Der Einrichtungsdialog muss bei der Eingangssteuerung „auto“ mit zugeordnetem Ausgang einen vom Eingang unabhängigen Ladehelfer verlangen.

**Abnahmekriterium** Die im Dialog geprüfte Kombination aus automatischem Ausgang und fehlendem Ladehelfer wird abgewiesen.

**Quelle** S, K

**Stand** B/R

**Prüfhinweis** [test_auto_output_requires_independent_charge_gate](../../tests/ha/test_config_flow.py#L2842) · [test_auto_output_requires_separate_gate_in_storage_dialog](../../tests/ha/test_config_flow.py#L3285)

**Anwendungsfälle** [UC-0004](#uc-0004)

**Primäre ADR** [ADR-003](#adr-003)

<a id="bm-anl-026"></a>
#### BM-ANL-026 · Geleerte Speicherfelder

[Quelle](01-anlage.md#bm-anl-026)

**Vertrag** Die Konfiguration muss im Speicherschritt geleerte optionale Zuordnungen und Leistungsgrenzen aus dem gespeicherten Eintrag entfernen.

**Abnahmekriterium** Wird ein altes Lade-Gate oder eine alte maximale Ladeleistung im Speicherschritt entfernt, fehlt der jeweilige Schlüssel danach. Wird der gesamte Speicherschritt beim Wechsel zur Dauerlast übersprungen, bleiben diese Werte für den späteren Wechsel zurück erhalten.

**Quelle** RH R5

**Stand** B/R

**Prüfhinweis** [test_load_reconfigure_checks_cascade_before_writing_and_clears_optional_fields](../../tests/ha/test_config_flow.py#L2269)

**Anwendungsfälle** [UC-0003](#uc-0003)

**Primäre ADR** [ADR-003](#adr-003)

<a id="bm-anl-027"></a>
#### BM-ANL-027 · Kaskadenprüfung vor dem Speichern

[Quelle](01-anlage.md#bm-anl-027)

**Vertrag** Die Konfiguration muss eine vorgeschlagene Änderung eines Kaskadenmitglieds oder einer Endlast vor Änderungen am Eintrag oder an den Geschwisterrängen gegen die vollständige betroffene Kaskade prüfen.

**Abnahmekriterium** Eine Typänderung, die ein Speichermitglied ungültig machen würde, meldet einen Kaskadenfehler und schreibt weder den Eintrag noch die Rangfolge. Die Fehlermeldung ist auf Deutsch und Englisch verfügbar.

**Quelle** RH R9

**Stand** B/R

**Prüfhinweis** [test_load_reconfigure_checks_cascade_before_writing_and_clears_optional_fields](../../tests/ha/test_config_flow.py#L2269) · [test_cascade_reconfigure_errors_are_localized_in_both_languages](../../tests/ha/test_config_flow.py#L3212)

**Anwendungsfälle** [UC-0002](#uc-0002)

**Primäre ADR** [ADR-004](#adr-004)

<a id="bm-anl-028"></a>
#### BM-ANL-028 · Basisquellentausch mit Tageswerten

[Quelle](01-anlage.md#bm-anl-028)

**Vertrag** Der Neukonfigurationsdialog muss die gewählten Sensorentitäten auch ohne Stundenwerte annehmen.

**Abnahmekriterium** Die bisherige Profilmodus-Einstellung bleibt erhalten. Fehlen nach dem Wechsel nutzbare Stundenwerte und ein verwendbarer Stunden-Cache, fällt die Prognose auf das Tagesprofil zurück.

**Quelle** PV R3

**Stand** B/R

**Prüfhinweis** [test_reconfigure_repoints_pv_and_preserves_everything_else](../../tests/ha/test_config_flow.py#L1199)

**Anwendungsfälle** [UC-0003](#uc-0003)

**Primäre ADR** [ADR-006](#adr-006)

<a id="bm-anl-029"></a>
#### BM-ANL-029 · Löschung der Laufzeit- und Lernprofilspeicher

[Quelle](01-anlage.md#bm-anl-029)

**Vertrag** Beim dauerhaften Entfernen eines HA-Konfigurationseintrags muss die Integration dessen Laufzeitspeicher und Lernprofilspeicher löschen. Verweigert eine offene Rückstellpflicht die Live-Entladung und entfernt HA den Eintrag dennoch, endet die normale Betriebsführung. Eine noch laufende Rückstellung behält vorübergehend den bisherigen Anlagenbesitz und die gespeicherten Nachweise. Wird sie in derselben HA-Sitzung bestätigt abgeschlossen, folgt die Löschung der Daten.

**Abnahmekriterium** Nach einem Reload bleiben beide befüllten Speicher desselben Eintrags verwendbar. Nach regulärer Entfernung fehlen beide Schlüssel. Die Speicher eines anderen Eintrags bleiben erhalten. Bei erzwungener Entfernung verschwindet ein noch registrierter Controller aus der öffentlichen Zuordnung. Ohne verfügbaren Laufzeitcontroller bleibt das offene Journal lesbar. Ein späterer Neustart richtet aus dem entfernten Eintrag keine Steuerung ein. Ein aktiver Rückstellbeobachter gibt den globalen Besitzer erst nach bestätigter Speicherung seiner Erledigung und Prüfung der Besitzeridentität frei. Nach bestätigter Beendigung in derselben HA-Sitzung fehlen Laufzeit- und Lernprofilspeicher auch in diesem Fall.

**Quelle** [REQUIREMENTS · Datenlokalität](../REQUIREMENTS.md#appendix-deliberate-non-requirements--scope-boundaries)

**Stand** B/80

**Prüfhinweis** Teilnachweis Lernspeicher [test_manual_vacation_survives_reload_without_presence_model](../../tests/ha/test_presence.py#L836) · [test_remove_entry_clears_owned_stores](../../tests/ha/test_documented_contracts.py#L226) · [test_manual_soc_refresh_keeps_pending_rollback_when_entry_is_removed](../../tests/ha/test_grid_charge.py#L1438) · [test_manual_soc_refresh_removal_retries_failed_completion_write](../../tests/ha/test_grid_charge.py#L1547)

**Anwendungsfälle** [UC-0006](#uc-0006)

**Weitere Prüfungen** [GAP-0006](#gap-0006), [GAP-0007](#gap-0007)

**Primäre ADR** [ADR-112](#adr-112)

<a id="bm-anl-030"></a>
#### BM-ANL-030 · Separate Freigaben

[Quelle](01-anlage.md#bm-anl-030)

**Vertrag** Der Einrichter muss gezielte Netzladung und reguläre AC-Ladesperre unabhängig aktivieren können.

**Abnahmekriterium** Bei getrennter Aktivierung werden nur die für die jeweils gewählte Betriebsart erforderlichen Bindungen und Leistungswerte verlangt.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_independent_opt_ins_validate_each_required_binding](../../tests/ha/test_grid_settings.py#L55)

**Anwendungsfälle** [UC-0066](#uc-0066)

**Primäre ADR** [ADR-113](#adr-113)

<a id="bm-anl-031"></a>
#### BM-ANL-031 · Bindungen vor Aktivierung prüfen

[Quelle](01-anlage.md#bm-anl-031)

**Vertrag** Der Einrichter muss vor der Aktivierung gültige Mess-, Schutz- und Aktorbindungen sowie positive endliche Leistungsgrenzen festlegen.

**Abnahmekriterium** Eine saldierte Netzleistungsquelle genügt für beide Betriebsarten. Fehlende Pflichtrollen, widersprüchliche Sollwertrollen und ungültige Grenzwerte werden abgewiesen. Die ESS-Rückmeldung muss vom Helfer und von der optionalen Korrekturmessung unabhängig sein. Die Optionen bieten keine Einzelphasen an. Der optionale Grundsollwert muss in ganzen Watt ab 0 angegeben werden, am Sollwerthelfer darstellbar sein und bei aktivierter Netzladung unter der Hausgrenze liegen.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_form_preserves_settings_and_constrains_power_and_switch_selection](../../tests/ha/test_grid_settings.py#L92) · [test_independent_opt_ins_validate_each_required_binding](../../tests/ha/test_grid_settings.py#L55) · [test_grid_charge_options_drop_legacy_automation](../../tests/ha/test_grid_settings.py#L64) · [test_grid_charge_baseline_must_fit_helper](../../tests/ha/test_grid_settings.py#L138) · [test_grid_charge_baseline_requires_whole_watts_below_enabled_limit](../../tests/ha/test_grid_settings.py#L119) · [test_grid_charge_options_validate_and_preserve_baseline](../../tests/ha/test_grid_settings.py#L146) · [test_preview_blocks_charge_if_ess_feedback_is_also_the_correction](../../tests/ha/test_grid_charge.py#L2488) · [test_ess_readback_cannot_also_confirm_its_own_correction](../../tests/ha/test_grid_control.py#L818) · [test_grid_charge_options_reject_shared_correction_and_ess_readback](../../tests/ha/test_grid_settings.py#L172)

**Anwendungsfälle** [UC-0066](#uc-0066)

**Weitere Prüfungen** [GAP-0019](#gap-0019)

**Primäre ADR** [ADR-113](#adr-113)

<a id="bm-anl-032"></a>
#### BM-ANL-032 · Bestätigte Übergabe der regulären Sperre

[Quelle](01-anlage.md#bm-anl-032)

**Vertrag** Der Betreiber muss vor der bestätigten Übernahme der Victron-AC-Ladesperre den bisherigen konkurrierenden Regler außerhalb der Integration beenden.

**Abnahmekriterium** Ohne bestätigte Übernahme sendet der Manager keine regulären Schaltbefehle. Das Formular bietet keine Zuordnung einer bisherigen Automation an, entfernt ihre alte Zuordnung beim Speichern der Netzladeoptionen und prüft keinen Automationszustand.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_confirmed_handover_ignores_legacy_automation_state](../../tests/ha/test_grid_settings.py#L59) · [test_grid_charge_options_drop_legacy_automation](../../tests/ha/test_grid_settings.py#L64) · [test_regular_guard_does_not_dispatch_without_confirmed_handover](../../tests/ha/test_grid_control.py#L331) · [test_start_restores_only_owned_interlock_without_takeover](../../tests/ha/test_grid_charge.py#L2183)

**Anwendungsfälle** [UC-0066](#uc-0066)

**Weitere Prüfungen** [GAP-0019](#gap-0019)

**Primäre ADR** [ADR-113](#adr-113)

<a id="bm-anl-033"></a>
#### BM-ANL-033 · Bestandsbetrieb ohne Freigabe

[Quelle](01-anlage.md#bm-anl-033)

**Vertrag** Ohne Freigabe muss die Steuerung außerhalb eigener belegter Rückstellpflichten inaktiv bleiben.

**Abnahmekriterium** Sind beide Freigaben abgewählt, entstehen weder neue Aufträge noch reguläre Schaltbefehle. Eine offene Rückstellpflicht führt ausschließlich eigene Stellbefehle an denselben Aktoren zurück. Nach Bestätigung endet die dafür aktive Überwachung.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_disabled_runtime_keeps_no_timer_or_actions](../../tests/ha/test_grid_charge.py#L2204) · [test_disabled_runtime_discards_order_without_open_stop](../../tests/ha/test_grid_charge.py#L2213) · [test_disabled_runtime_recovers_journal_until_ess_confirms_zero](../../tests/ha/test_grid_charge.py#L2230)

**Anwendungsfälle** [UC-0066](#uc-0066)

**Primäre ADR** [ADR-113](#adr-113)

### 02 Signale und Messnachweise

<a id="bm-sig-002"></a>
#### BM-SIG-002 · Datum eines PV-Tageswerts

[Quelle](02-signale.md#bm-sig-002)

**Vertrag** Der Battery Manager muss jede PV-Tagessumme dem lokalen Publikationsdatum plus Tagesversatz zuordnen.

**Abnahmekriterium** Eine verspätete gestrige Meldung bleibt an ihr Zieldatum gebunden. Nach Mitternacht übernimmt ein anderer Tagesplatz nur Evidenz für dieses Datum aus derselben erkannten Anbieterreihe.

**Quelle** AV

**Stand** B/R

**Prüfhinweis** TP · [test_rolling_roles_use_provider_series_and_local_date](../../tests/ha/test_pv_forecast_evidence.py#L100)

**Anwendungsfälle** [UC-0007](#uc-0007)

**Primäre ADR** [ADR-009](#adr-009)

<a id="bm-sig-003"></a>
#### BM-SIG-003 · Ausfallcache für Tageswerte

[Quelle](02-signale.md#bm-sig-003)

**Vertrag** Der Battery Manager muss einen bekannten Tageswert bei Quellenausfall höchstens 72 verstrichene Stunden für dasselbe Zieldatum verwenden.

**Abnahmekriterium** Die Grenze gilt auch über eine Zeitumstellung. Eine geänderte Zuordnung erbt keinen fremden Cache. Nach Neustart wird verfügbare HA-Evidenz anhand ihres ursprünglichen Zeitstempels eingeordnet.

**Quelle** AV

**Stand** B/R

**Prüfhinweis** TP · [test_cache_honours_72_absolute_hours_even_when_the_calendar_day_still_matches](../../tests/ha/test_pv_forecast_evidence.py#L118), [test_same_day_fallback_zero_unknown_rebind_and_new_publication](../../tests/ha/test_pv_forecast_evidence.py#L135)

**Anwendungsfälle** [UC-0007](#uc-0007)

**Primäre ADR** [ADR-009](#adr-009)

<a id="bm-sig-004"></a>
#### BM-SIG-004 · Fehlender PV-Tagesanker

[Quelle](02-signale.md#bm-sig-004)

**Vertrag** Die Planung muss einen fehlenden heutigen Tagesanker an die Datenverlustsicherung melden.

**Abnahmekriterium** Eine echte Null bleibt ein bekannter Wert. Fehlende Zukunftstage liefern nur einzeln belegte Stunden und erscheinen in der Diagnose als Lücke.

**Quelle** AV

**Stand** B/R

**Prüfhinweis** TP · [test_missing_today_clock_survives_fast_updates_and_reload](../../tests/ha/test_pv_forecast_evidence.py#L168), [test_same_day_fallback_zero_unknown_rebind_and_new_publication](../../tests/ha/test_pv_forecast_evidence.py#L135)

**Anwendungsfälle** [UC-0007](#uc-0007)

**Primäre ADR** [ADR-009](#adr-009)

<a id="bm-sig-005"></a>
#### BM-SIG-005 · Teilgültige Stundenprognose

[Quelle](02-signale.md#bm-sig-005)

**Vertrag** Der Battery Manager muss ungültige Stundenwerte einzeln verwerfen.

**Abnahmekriterium** Ein unmögliches Kalenderdatum löscht keine gültigen Nachbarn. Ein fehlendes oder unbrauchbares Quantil lässt gültigen Median und das gültige Gegenband nutzbar.

**Quelle** AV

**Stand** B/R

**Prüfhinweis** TH · [test_impossible_date_preserves_adjacent_published_energy](../../tests/ha/test_pv_bucket_validation.py#L57), [test_unusable_band_leaves_fresh_median_and_fresh_other_band](../../tests/ha/test_pv_bucket_validation.py#L189)

**Anwendungsfälle** [UC-0007](#uc-0007)

**Primäre ADR** [ADR-010](#adr-010)

<a id="bm-sig-006"></a>
#### BM-SIG-006 · Zusammengehörige Prognosewerte

[Quelle](02-signale.md#bm-sig-006)

**Vertrag** Der Battery Manager muss pro Stunde Median und verfügbare Quantile derselben verwendeten Publikation zuordnen.

**Abnahmekriterium** Eine frischere Stunde gewinnt als Einheit über eine gecachte Stunde. Die Tagesrolle bricht nur zeitgleiche Publikationsstände.

**Quelle** AV, PA

**Stand** B/R

**Prüfhinweis** TH · [test_fresh_hour_wins_over_cached_median_and_bands_as_a_unit](../../tests/ha/test_pv_bucket_validation.py#L297), [test_daily_role_breaks_only_equal_publication_timestamps](../../tests/ha/test_pv_bucket_validation.py#L338)

**Anwendungsfälle** [UC-0007](#uc-0007)

**Primäre ADR** [ADR-010](#adr-010)

<a id="bm-sig-007"></a>
#### BM-SIG-007 · Fehlendes Stundenprofil

[Quelle](02-signale.md#bm-sig-007)

**Vertrag** Der Battery Manager muss bei fehlender nutzbarer Stundenpublikation anhand der weiterhin belegten Stunden beziehungsweise des Tagesmodells planen.

**Abnahmekriterium** Vorübergehendes `unavailable` kann quellengebundenen Cache verwenden. Aktuell verfügbarer leerer Wert, entfernte Entität und Umbindung entziehen diesen Stundenbeleg.

**Quelle** PV, PA

**Stand** B/R

**Prüfhinweis** TH · [test_unusable_publication_uses_hourly_cache_or_daily_fallback](../../tests/ha/test_pv_bucket_validation.py#L82) · [test_pv_hourly_per_entity_cache_survives_one_unavailable](../../tests/ha/test_coordinator.py#L455)

**Anwendungsfälle** [UC-0007](#uc-0007)

**Primäre ADR** [ADR-010](#adr-010)

<a id="bm-sig-008"></a>
#### BM-SIG-008 · Widerruf nach PV-Revision

[Quelle](02-signale.md#bm-sig-008)

**Vertrag** Die Ausführung muss die verwendete PV-Evidenz vor Entnahme beziehungsweise Laststart erneut bewerten, wenn eine Tagessumme sinkt oder sich das verwendete Stundenprofil ändert.

**Abnahmekriterium** Eine zwischen Planung und Bestätigung entwertete Prognose kann alte Freigaben nicht fortsetzen.

**Quelle** AV

**Stand** B/R

**Prüfhinweis** TA · [test_telemetry_revokes_published_source_plan_when_daily_pv_collapses](../../tests/ha/test_pv_actuation_evidence.py#L333), [test_source_removal_rechecks_evidence_after_native_rail_confirmation](../../tests/ha/test_pv_actuation_evidence.py#L360)

**Anwendungsfälle** [UC-0007](#uc-0007)

**Primäre ADR** [ADR-011](#adr-011)

<a id="bm-sig-009"></a>
#### BM-SIG-009 · Rollenabhängige Signalqualität

[Quelle](02-signale.md#bm-sig-009)

**Vertrag** Der Battery Manager muss Messwerte gemäß ihrer jeweiligen Rolle auf Einheit, Wertebereich, Herkunft und erforderliche Aktualität prüfen.

**Abnahmekriterium** W und kW liefern dieselbe physische Leistung. Vorzeichen sind rollenabhängig. Die Frischeprüfung verwendet bei Anforderungen an Aktualität den Publikationszeitpunkt.

**Quelle** SZ

**Stand** B/R

**Prüfhinweis** TQ · [test_power_normalization](../../tests/ha/test_source_health.py#L38), [test_publication_timestamp_is_required_only_when_age_is_requested](../../tests/ha/test_source_health.py#L50), [test_role_statuses_and_counters_without_generic_expiry](../../tests/ha/test_source_health.py#L95)

**Anwendungsfälle** [UC-0008](#uc-0008)

**Primäre ADR** [ADR-012](#adr-012)

<a id="bm-sig-010"></a>
#### BM-SIG-010 · Hausbatterie-SOC bei Ausfall

[Quelle](02-signale.md#bm-sig-010)

**Vertrag** Der Battery Manager muss im Planungsablauf den letzten gültigen Haus-SOC bei Sensorausfall höchstens sechs Stunden zulassen.

**Abnahmekriterium** Ein ausgefallener Sensor kann bis zum Ende der Frist durch den früheren gültigen Wert überbrückt werden. Nach Ablauf fehlen Planungsdaten. Die Live-AC-Freigabe prüft einen separat gültigen Live-SOC.

**Quelle** LS, [AC-Live-Bedarf](../F-LIVE-AC-DEMAND.md#energievertrag)

**Stand** B/R

**Prüfhinweis** TC · [test_recent_soc_cache_bridges_a_short_sensor_dropout](../../tests/ha/test_coordinator.py#L2263), [test_soc_dropout_after_first_success_still_fails](../../tests/ha/test_coordinator.py#L2094)

**Anwendungsfälle** [UC-0008](#uc-0008)

**Primäre ADR** [ADR-012](#adr-012)

<a id="bm-sig-011"></a>
#### BM-SIG-011 · Direkte AC-Restlast

[Quelle](02-signale.md#bm-sig-011)

**Vertrag** Der Battery Manager muss bei direkter Zuordnung die Restlast als das Maximum aus 0 W und Netzleistung plus AC-Out minus AC-In bilden.

**Abnahmekriterium** Netzbezug, Fluss vom Netz zum AC-In und Fluss vom AC-Out zum Verbraucher zählen jeweils positiv. Export und Rückflüsse zählen in ihrer Rolle negativ. Eine DC-Batteriemessung ist für die Portrollen unzulässig. Die am AC-Verbrauchsknoten angeschlossenen Netzteile sind mit ihrer Aufnahme bereits enthalten. Separat gemessene PV und die DC-Abgabe der Netzteile werden der Restlast nicht hinzugerechnet.

**Quelle** AC, AM

**Stand** B/R

**Prüfhinweis** TL · [test_direct_ac_balance_excludes_dc_and_counts_solar_once](../../tests/ha/test_live_ac_runtime.py#L430) · [supply balances separate the signed shunt from battery power and split both PSU inputs once](../../tests/frontend/supply-flow.test.mjs#L85) · [AC readings and balances reject reused meters except for grid and PV aliases](../../tests/frontend/supply-flow.test.mjs#L627)

**Anwendungsfälle** [UC-0009](#uc-0009)

**Primäre ADR** [ADR-013](#adr-013)

<a id="bm-sig-012"></a>
#### BM-SIG-012 · Vollständige direkte AC-Bilanz

[Quelle](02-signale.md#bm-sig-012)

**Vertrag** Der schnelle AC-Pfad muss bei mindestens einer direkten Zuordnung alle drei direkten Werte verlangen.

**Abnahmekriterium** Ein fehlender, währenddessen nicht mehr frischer oder für die direkte Bilanz ungeeigneter Eingang deaktiviert diesen Messpfad. Der Pfad wechselt dabei nicht zur Hauslast-PV-Bilanz.

**Quelle** AC, AM

**Stand** B/R

**Prüfhinweis** TL · [test_direct_ac_sources_are_individually_fresh](../../tests/ha/test_live_ac_runtime.py#L455), [test_direct_ac_balance_excludes_dc_and_counts_solar_once](../../tests/ha/test_live_ac_runtime.py#L430)

**Anwendungsfälle** [UC-0009](#uc-0009)

**Primäre ADR** [ADR-013](#adr-013)

<a id="bm-sig-013"></a>
#### BM-SIG-013 · Alternative AC-Bilanz

[Quelle](02-signale.md#bm-sig-013)

**Vertrag** Der schnelle AC-Pfad muss ohne direkte Zuordnungen die gemessene Hauslast und PV-Leistung für die Restlast verwenden.

**Abnahmekriterium** Die Restlast entspricht dem Maximum aus 0 W, Hauslast minus nichtnegativer PV-Leistung und optionalem frischem Netzbezug. Netzbezug allein liefert keinen Bedarfsnachweis.

**Quelle** AC

**Stand** B/R

**Prüfhinweis** [test_alternative_ac_demand_needs_house_and_pv](../../tests/ha/test_live_ac_runtime.py#L1429) · [test_real_market_plan_keeps_energy_for_later_peak_despite_measured_load](../../tests/ha/test_live_ac_runtime.py#L807)

**Anwendungsfälle** [UC-0009](#uc-0009)

**Primäre ADR** [ADR-013](#adr-013)

<a id="bm-sig-014"></a>
#### BM-SIG-014 · Aktualität der AC-Signale

[Quelle](02-signale.md#bm-sig-014)

**Vertrag** Der schnelle Messpfad muss für seine Freigabe aktuell publizierten SOC, Netzstatus und Leistungswerte verwenden.

**Abnahmekriterium** Mehr als 30 Sekunden seit der letzten Meldung entwerten das betroffene Signal. W und kW liefern äquivalente Ergebnisse. Ein optional fehlender AC-Messer entzieht für sich allein keine planmäßige Freigabe.

**Quelle** AC, BI

**Stand** B/R

**Prüfhinweis** TL · [test_no_signal_reports_means_timer_revokes_stale_permission](../../tests/ha/test_live_ac_runtime.py#L223), [test_plan_permission_survives_missing_optional_live_meter](../../tests/ha/test_live_ac_runtime.py#L328)

**Anwendungsfälle** [UC-0009](#uc-0009)

**Primäre ADR** [ADR-013](#adr-013)

<a id="bm-sig-015"></a>
#### BM-SIG-015 · Konfiguration der AC-Messrollen

[Quelle](02-signale.md#bm-sig-015)

**Vertrag** Die Integration muss die direkten AC-Messzuordnungen speichern und einzeln wieder entfernen können.

**Abnahmekriterium** Nach erneutem Öffnen bleiben gewählte Eingänge sichtbar. Gelöschte Zuordnungen bleiben nach Laden gelöscht.

**Quelle** AC, AM

**Stand** B/R

**Prüfhinweis** TK · [test_live_ac_power_sources_are_saved_and_explicitly_clearable](../../tests/ha/test_config_flow.py#L2623)

**Anwendungsfälle** [UC-0009](#uc-0009)

**Primäre ADR** [ADR-006](#adr-006)

<a id="bm-sig-016"></a>
#### BM-SIG-016 · Spannung und Leistung

[Quelle](02-signale.md#bm-sig-016)

**Vertrag** Der Battery Manager muss Schaltbereitschaft und gelieferte Leistung getrennt bewerten.

**Abnahmekriterium** Eine gültige Spannung oder ein bekanntes Netzteilstromlimit allein erzeugt keine Leistungsgutschrift. Die Sicherheitsrechnung deckt unbelegte native 48-V-Last aus dem Akku.

**Quelle** SR, AG

**Stand** B/R

**Prüfhinweis** TN · [test_voltage_gate_and_soc_coordinate_are_independent_of_net_power](../../tests/ha/test_psu_net_discharge.py#L221) · [test_multi_hour_dark_horizon_and_soc_coordinate_are_independent_of_delivery](../../tests/core/test_psu_supply.py#L148) · [test_on_relay_and_regulated_voltage_protect_without_claiming_delivery](../../tests/core/test_reserve.py#L212)

**Anwendungsfälle** [UC-0010](#uc-0010)

**Primäre ADR** [ADR-014](#adr-014)

<a id="bm-sig-017"></a>
#### BM-SIG-017 · Direkt gemessene Netzteillieferung

[Quelle](02-signale.md#bm-sig-017)

**Vertrag** Die Betriebsprognose muss konfigurierte AC-Aufnahme und DC-Abgabe pro Netzteil zeit- und quellengebunden erfassen.

**Abnahmekriterium** Eine neue Quelle benötigt neue Publikationen. Eine fehlende frische AC-Messung wird als Lücke geführt. Ein davon unabhängig belegter DC-Wert bleibt gültig.

**Quelle** SR

**Stand** B/R

**Prüfhinweis** TO · [test_fresh_pre_off_on_point_cannot_survive_source_generation](../../tests/ha/test_psu_observation.py#L64), [test_stale_ac_is_not_fabricated_but_fresh_dc_stays_independently_valid](../../tests/ha/test_psu_observation.py#L146)

**Anwendungsfälle** [UC-0010](#uc-0010)

**Primäre ADR** [ADR-014](#adr-014)

<a id="bm-sig-018"></a>
#### BM-SIG-018 · Vorrang des DC-Abgabemessers

[Quelle](02-signale.md#bm-sig-018)

**Vertrag** Die Betriebsprognose muss bei konfiguriertem 48-V-Abgabemesser dessen Beleg verwenden.

**Abnahmekriterium** Eine gemessene Null bleibt Null. Bei einer Lücke wird sie als fehlende Evidenz geführt, auch wenn theoretisch eine Nettoentladung ableitbar wäre. Nach Neustart benötigt die Schätzung neue Messungen.

**Quelle** SR

**Stand** B/R

**Prüfhinweis** TN · [test_direct_meter_takes_priority_and_restart_requires_new_measurements](../../tests/ha/test_psu_net_discharge.py#L415)

**Anwendungsfälle** [UC-0010](#uc-0010)

**Primäre ADR** [ADR-014](#adr-014)

<a id="bm-sig-019"></a>
#### BM-SIG-019 · Topologie des Akku-Nachweises

[Quelle](02-signale.md#bm-sig-019)

**Vertrag** Der Akku-Nachweis muss die bestätigte Topologie für das gesamte Beobachtungsfenster prüfen.

**Abnahmekriterium** Beide Netzteile sind bestätigt EIN, DC/DC ist AUS, das gemeldete Inverterlimit ist null und die Batteriespannung übersteigt die Netzteil-Ausgangsspannung nicht. Zugeordnete Netz- und Sperrrückmeldungen müssen durchgängig zur Topologie passen. Unterbrechungen setzen das Fenster zurück.

**Quelle** SR

**Stand** B/R

**Prüfhinweis** TN · [test_grid_feedback_requires_new_evidence_after_interruption_or_source_switch](../../tests/ha/test_psu_net_discharge.py#L303), [test_grid_disconnect_and_rebound_between_battery_reports_resets_immediately](../../tests/ha/test_psu_net_discharge.py#L326)

**Anwendungsfälle** [UC-0010](#uc-0010)

**Primäre ADR** [ADR-015](#adr-015)

<a id="bm-sig-020"></a>
#### BM-SIG-020 · Gemeinsame Akku-Messdauer

[Quelle](02-signale.md#bm-sig-020)

**Vertrag** Der Akku-Nachweis muss mindestens 30 Minuten gemeinsame Originalmeldungen für SOC, Batteriespannung und Batterieleistung verlangen.

**Abnahmekriterium** Nur Abstände bis 30 Sekunden zählen. Für jedes Intervall gilt die höhere benachbarte Entladeleistung, mindestens die jüngste Leistung für die Fortsetzung. Mehr als 1 W Ladung oder mehr als 10 W Entladespannweite beginnen einen neuen Messabschnitt.

**Quelle** SR

**Stand** B/R

**Prüfhinweis** TN · [test_assumed_or_restored_state_and_gap_in_any_required_channel_disqualify](../../tests/ha/test_psu_net_discharge.py#L202)

**Anwendungsfälle** [UC-0010](#uc-0010)

**Primäre ADR** [ADR-015](#adr-015)

<a id="bm-sig-021"></a>
#### BM-SIG-021 · Nacht- und PV-Nullbeleg

[Quelle](02-signale.md#bm-sig-021)

**Vertrag** Der Akku-Nachweis muss für den regulären Nettoentladungspfad gemessene PV-Null oder durchgehende astronomische Nacht belegen.

**Abnahmekriterium** Mit zugeordnetem PV-Messer wird durchgehende PV-Null verlangt. Ohne Zuordnung zählt eine Sonnenhöhe von höchstens −18°. Ein unbestätigter Abschnitt oder die Morgendämmerung begrenzt das Fenster, auch bei fehlenden lokalen Dämmerungsereignissen.

**Quelle** SR

**Stand** B/R

**Prüfhinweis** TN · [test_daylight_veto_and_measured_pv_are_independent_of_live_ac](../../tests/ha/test_psu_net_discharge.py#L233), [test_twilight_between_two_fresh_observations_breaks_coverage](../../tests/ha/test_psu_net_discharge.py#L540), [test_missing_dawn_stops_at_first_uncertified_interval](../../tests/ha/test_psu_net_discharge.py#L496)

**Anwendungsfälle** [UC-0010](#uc-0010)

**Primäre ADR** [ADR-015](#adr-015)

<a id="bm-sig-022"></a>
#### BM-SIG-022 · Unabhängigkeit der AC-Ports

[Quelle](02-signale.md#bm-sig-022)

**Vertrag** Der Akku-Nachweis muss von den für Live-AC verwendeten AC-Port-Messwerten unabhängig bleiben.

**Abnahmekriterium** Wechselnde, rückläufige oder fehlende Portwerte unterbrechen den Akku-Nachweis nicht. Die Umbindung reiner AC-Portrollen löscht keine aktuelle Batterieevidenz.

**Quelle** SR, AM

**Stand** B/L

**Prüfhinweis** TN · [test_live_only_port_mapping_changes_preserve_battery_observation](../../tests/ha/test_psu_net_discharge.py#L261), [test_grid_observation_continues_through_independent_live_port_changes](../../tests/ha/test_psu_net_discharge.py#L874)

**Anwendungsfälle** [UC-0010](#uc-0010)

**Primäre ADR** [ADR-015](#adr-015)

<a id="bm-sig-023"></a>
#### BM-SIG-023 · Standortnachweis für Netzbezug

[Quelle](02-signale.md#bm-sig-023)

**Vertrag** Der Battery Manager muss für den alternativen Netzbezugsnachweis saldierte Standortmessung und wirksamen Netzbezugs-Sollwert prüfen.

**Abnahmekriterium** Ein reiner Wechselrichterport neben einem anders zugeordneten Standortzähler ist ungeeignet. Ein ausdrücklich als Standortzähler belegter Messpunkt kann mit dem wirksamen Sollwert auch bei einer Live-AC-Zuordnung verwendet werden.

**Quelle** SR, AM

**Stand** B/L

**Prüfhinweis** TN · [test_explicit_pcc_conflicting_with_a_known_converter_port](../../tests/ha/test_psu_net_discharge.py#L734), [test_shared_live_port_is_observed_as_pcc_only](../../tests/ha/test_psu_net_discharge.py#L951), [test_grid_power_requires_units_and_usable_setpoint_feedback](../../tests/ha/test_psu_net_discharge.py#L924)

**Anwendungsfälle** [UC-0011](#uc-0011)

**Primäre ADR** [ADR-016](#adr-016)

<a id="bm-sig-024"></a>
#### BM-SIG-024 · Stetiger Bezug oberhalb des Sollwerts

[Quelle](02-signale.md#bm-sig-024)

**Vertrag** Der Netzbezugsnachweis muss 30 Minuten durchgehenden Bezug von mehr als 50 W über dem größeren Wert aus null und Sollwert verlangen.

**Abnahmekriterium** Der Sollwert darf bis 65 Sekunden zwischen Originalmeldungen liegen. Andere beteiligte Messungen dürfen bis 30 Sekunden auseinanderliegen. Ein geänderter Sollwert oder ein unterschrittener Bezug setzt den Nachweis zurück.

**Quelle** SR

**Stand** B/R

**Prüfhinweis** TN · [test_grid_import_requires_thirty_minutes_of_common_coverage](../../tests/ha/test_psu_net_discharge.py#L586), [test_grid_setpoint_changes_reset_even_above_both_targets](../../tests/ha/test_psu_net_discharge.py#L796), [test_grid_setpoint_report_jitter_and_missed_report](../../tests/ha/test_psu_net_discharge.py#L904)

**Anwendungsfälle** [UC-0011](#uc-0011)

**Primäre ADR** [ADR-016](#adr-016)

<a id="bm-sig-025"></a>
#### BM-SIG-025 · Ruhe und kurze Entladeimpulse

[Quelle](02-signale.md#bm-sig-025)

**Vertrag** Der Netzbezugsnachweis muss Batterieruhe und kurze Entladeimpulse anhand ihrer Grenzen bewerten.

**Abnahmekriterium** Ruhe liegt innerhalb ±1 W. Erlaubte Entladeimpulse bis 4 W dauern höchstens 30 Sekunden einzeln und zusammen höchstens 60 Sekunden in 30 Minuten. Impulsenergie zählt, während eines offenen Impulses pausiert die Fortschreibung.

**Quelle** SR

**Stand** B/R

**Prüfhinweis** TN · [test_short_discharge_pulse_preserves_the_grid_window_with_its_energy](../../tests/ha/test_psu_net_discharge.py#L620), [test_pulse_does_not_hide_a_grid_margin_break](../../tests/ha/test_psu_net_discharge.py#L676)

**Anwendungsfälle** [UC-0011](#uc-0011)

**Primäre ADR** [ADR-016](#adr-016)

<a id="bm-sig-026"></a>
#### BM-SIG-026 · Begrenzte Fortschreibung

[Quelle](02-signale.md#bm-sig-026)

**Vertrag** Die Betriebsprognose muss belegte Batterieentladung nur für physisch vergleichbare Teilschritte fortschreiben. Die bedingte SOC-Anzeige darf nach 30 Minuten kontinuierlich bestätigter Netzversorgung zusätzlich eine kleine PV-freie Nettoentladung fortschreiben. Sie benötigt lückenlose Telemetrie, passende Versorgung und BMS-Koordinate, mehr als 50 W Netzreserve und stabile, plausible AC-Aufnahme. Der zusätzliche Nachweis gilt für die Anzeige nach der vollen Messzeit.

**Abnahmekriterium** Die Fortschreibung endet bei Wechsel der Versorgung, einsetzender Ladung, DC-Unterversorgung oder erreichter Speichergrenze. Sie bleibt auf belegte Dauer und maximal 48 Stunden begrenzt. Der alternative Netzbezugspfad endet spätestens nach einer Stunde ab dem letzten gemeinsam belegten Zeitpunkt und verlangt plausiblen Netzbezug unter hoher PV-Annahme. Schwankende Messwerte bis 9 W sind bei konservativ höchstens 5 W Restentladung zulässig, wenn Ausschläge oberhalb 5 W jeweils höchstens 30 Sekunden und zusammen höchstens 0,25 Wh je 30 Minuten beanspruchen. Lücken, Quellenwechsel, unplausible oder ausbleibende AC-Leistung und zu hohe Entladung entziehen den Beleg. Plan und Veröffentlichung prüfen jeweils denselben Nachweis. Die Diagnose benennt den Abbruchgrund auch beim erneuten Anlauf der Messung. Strenge Nachweise und Vergleichslernen verwenden ihre bisherigen Grenzen.

**Quelle** SR · [Betriebsprognose](../F-SOC-OUTLOOK.md)

**Stand** B/R

**Prüfhinweis** TF · [test_battery_net_expectation_is_limited_to_observed_night](../../tests/ha/test_psu_forecast_display.py#L196), [test_grid_import_expectation_publishes_only_observed_partial_slot](../../tests/ha/test_psu_forecast_display.py#L339) · [test_low_draw_closed_pulse_checks_rolling_energy_without_trimming](../../tests/ha/test_outlook_references.py#L978) · [test_low_draw_excess_selects_its_own_open_pulse_limit](../../tests/ha/test_outlook_references.py#L955) · [test_low_draw_needs_independent_proof_and_revokes_between_plans](../../tests/ha/test_outlook_references.py#L769) · [test_low_draw_rejection_keeps_the_budget_diagnostic](../../tests/ha/test_outlook_references.py#L825) · [test_low_draw_standby_and_closed_pulse_recheck_the_active_proof](../../tests/ha/test_outlook_references.py#L884) · [test_low_draw_waits_for_last_independent_report_and_rechecks_at_publication](../../tests/ha/test_outlook_references.py#L846) · [test_small_winter_discharge_keeps_conditional_soc_and_matching_power](../../tests/ha/test_psu_forecast_display.py#L916)

**Anwendungsfälle** [UC-0010](#uc-0010), [UC-0065](#uc-0065)

**Weitere Prüfungen** [GAP-0008](#gap-0008)

**Primäre ADR** [ADR-017](#adr-017)

<a id="bm-sig-027"></a>
#### BM-SIG-027 · Diagnose der Messrollen

[Quelle](02-signale.md#bm-sig-027)

**Vertrag** Die Integration muss die Verwendbarkeit der Eingänge für den Netzbezugsnachweis anhand ihrer tatsächlichen Messrolle veröffentlichen.

**Abnahmekriterium** Diagnose trennt Standortleistung und wirksamen Sollwert. Konflikt oder Datenlücke erscheinen in der jeweiligen Rolle.

**Quelle** SR, AM

**Stand** B/L

**Prüfhinweis** TQ · [test_grid_expectation_source_health_matches_measurement_roles](../../tests/ha/test_source_health.py#L170)

**Anwendungsfälle** [UC-0011](#uc-0011)

**Primäre ADR** [ADR-016](#adr-016)

<a id="bm-sig-028"></a>
#### BM-SIG-028 · Eingefrorener Haus-SOC

[Quelle](02-signale.md#bm-sig-028)

**Vertrag** Der Wächter muss unveränderten Haus-SOC zwischen einschließlich 21 % und 89 % bei übermäßiger nachgewiesener Energiebewegung als ungültig behandeln.

**Abnahmekriterium** Ab 300 W zählt Leistung mal Zeit zum Nachweis. Unterhalb pausiert die Erfassung. Eine zugeordnete aktuelle Batterieleistung hat Vorrang, ihr Ausfall pausiert den Nachweis. Nur Anlagen ohne Zuordnung nutzen den letzten gültigen Plan. Ein geänderter SOC oder das Verlassen des Fensters löst die Sperre.

**Quelle** LS

**Stand** B/R

**Prüfhinweis** TS · [test_watchdog_prefers_measured_battery_power_over_divergent_plan](../../tests/ha/test_stale_failsafe.py#L565), [test_watchdog_latches_frozen_soc_and_unlatches_on_change](../../tests/ha/test_stale_failsafe.py#L616), [test_watchdog_exempt_soc_clears_an_existing_latch](../../tests/ha/test_stale_failsafe.py#L823)

**Anwendungsfälle** [UC-0008](#uc-0008)

**Primäre ADR** [ADR-012](#adr-012)

<a id="bm-sig-029"></a>
#### BM-SIG-029 · Längerer Verlust von Pflichtdaten

[Quelle](02-signale.md#bm-sig-029)

**Vertrag** Der Battery Manager muss bei fortbestehendem Verlust einer gültigen Tages-PV-Prognose oder des Haus-SOC nach zwei Stunden den Schutzstopp für kontrollierte Überschusslasten auslösen.

**Abnahmekriterium** Planabhängige Entitäten werden vorher unverfügbar. Der Schutz widerruft Starts und stoppt eigene Pfade nach ihrer Eingangsregel. Beginn und Sperre überdauern einen Neustart. Rückkehr gültiger Daten entlässt die Sperre.

**Quelle** LS, AV

**Stand** B/R

**Prüfhinweis** TS · [test_no_shed_before_two_hours](../../tests/ha/test_stale_failsafe.py#L249), [test_shed_after_two_hours_switches_loads_off_and_raises_issue](../../tests/ha/test_stale_failsafe.py#L276), [test_shed_latch_survives_reload_and_does_not_refire](../../tests/ha/test_stale_failsafe.py#L499) · [test_elapsed_runtime_deadline_and_shed_across_berlin_clock_change](../../tests/ha/test_stale_failsafe.py#L988) · [test_independent_shed_drains_paths_despite_blocked_cascade](../../tests/ha/test_stale_failsafe.py#L1032) · [test_shed_retries_new_load_edge_while_cascade_lock_is_held](../../tests/ha/test_stale_failsafe.py#L1103)

**Anwendungsfälle** [UC-0008](#uc-0008)

**Primäre ADR** [ADR-018](#adr-018)

<a id="bm-sig-030"></a>
#### BM-SIG-030 · Aktuelle Standortmessung

[Quelle](02-signale.md#bm-sig-030)

**Vertrag** Die Netzladeberechnung muss einen gültigen, aktuellen saldierten Netzleistungswert verwenden.

**Abnahmekriterium** Eine echte Meldung ist bis einschließlich 30 Sekunden gültig. Ältere, zukünftige, restaurierte und angenommene Werte liefern keine Leistung.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_site_measurement_requires_recent_real_publication](../../tests/ha/test_grid_inputs.py#L123) · [test_grid_meter_prefers_live_sum_then_reuses_existing_site_binding](../../tests/ha/test_grid_settings.py#L83)

**Anwendungsfälle** [UC-0067](#uc-0067)

**Primäre ADR** [ADR-114](#adr-114)

<a id="bm-sig-031"></a>
#### BM-SIG-031 · Bestätigter Ladezustand

[Quelle](02-signale.md#bm-sig-031)

**Vertrag** Ein Ladezustand darf nur aus einer gültigen zugeordneten Meldung abgeleitet werden.

**Abnahmekriterium** Ein außerhalb des Bereichs liegender oder als veraltet erkannter Hauptspeicherwert und ein unbelegter Zusatzspeicherwert verhindern die Freigabe oder die Zielbestätigung.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_main_soc_requires_valid_range_and_no_stale_latch](../../tests/ha/test_grid_inputs.py#L132) · [test_unsafe_soc_does_not_authorize_an_existing_input](../../tests/ha/test_grid_storage.py#L244)

**Anwendungsfälle** [UC-0067](#uc-0067)

**Primäre ADR** [ADR-114](#adr-114)

<a id="bm-sig-032"></a>
#### BM-SIG-032 · Messgrundlage der regulären Sperre

[Quelle](02-signale.md#bm-sig-032)

**Vertrag** Die reguläre AC-Ladesperre muss saldierte Netzleistung, Batterieleistung, AC-Ausgang und den Sperrzustand aktuell belegen. Die saldierte Leistung ist der einzige Netzleistungsnachweis.

**Abnahmekriterium** Die Meldungen dürfen höchstens 30 Sekunden alt sein. Ein fehlender gültiger Nachweis oder eine erkennbare Meldelücke von mehr als 30 Sekunden in einer Pflichtquelle beendet die laufende Beobachtungsdauer. Das gilt auch bei Erholung vor der nächsten turnusmäßigen Prüfung. Eine erneute Freigabe erfordert wieder die volle Schwellenzeit. Alte Phasenzuordnungen bleiben bei der Auswertung und der Signalüberwachung unberücksichtigt.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_regular_guard_requires_fresh_observations_and_unbroken_thresholds](../../tests/ha/test_grid_control.py#L136) · [test_regular_guard_holds_inhibit_without_valid_net_grid_power](../../tests/ha/test_grid_control.py#L166) · [test_main_order_ignores_legacy_phase_bindings](../../tests/ha/test_grid_charge.py#L2164) · [test_regular_guard_restarts_dwell_after_report_gap](../../tests/ha/test_grid_control.py#L185)

**Anwendungsfälle** [UC-0067](#uc-0067)

**Weitere Prüfungen** [GAP-0019](#gap-0019)

**Primäre ADR** [ADR-114](#adr-114)

<a id="bm-sig-033"></a>
#### BM-SIG-033 · Zugeordnete Ladeenergie

[Quelle](02-signale.md#bm-sig-033)

**Vertrag** Die Anzeige muss gemessene Ladeenergie aus eindeutig zugeordneten gültigen Leistungswerten bilden.

**Abnahmekriterium** Bestätigte Ladeleistung wird über die Beobachtungsdauer integriert. Eine ungültige Rückmeldung liefert keinen Ladeleistungswert.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_main_charge_completes_only_at_live_soc_then_restores_interlock](../../tests/ha/test_grid_charge.py#L458) · [test_portable_charge_waits_for_confirmed_discharge_block_and_stops_on_grid_loss](../../tests/ha/test_grid_charge.py#L419)

**Anwendungsfälle** [UC-0072](#uc-0072)

**Primäre ADR** [ADR-121](#adr-121)

### Planung, Prognosen und Reserven

<a id="bm-plan-001"></a>
#### BM-PLAN-001 · Zeit- und Eingangsgrenzen

[Quelle](03-planung.md#bm-plan-001)

**Vertrag** Der BM muss vor der Berechnung endliche physikalische Werte, positive Slotdauern sowie chronologische Slots und eindeutige Geräte-IDs verlangen.

**Abnahmekriterium** NaN, unmögliche Dauer, rückwärts geordnete Slots und doppelte IDs werden abgewiesen.

**Quelle** [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Planung und Lernen

**Stand** B/R

**Prüfhinweis** [test_invalid_physical_and_time_inputs_stop_before_dispatch](../../tests/core/test_planner_intervals.py#L527) · [test_duplicate_ids_rejected_even_without_matching_configuration](../../tests/core/test_planner_intervals.py#L162) · [test_overlaps_rejected_and_gaps_block_only_affected_runs](../../tests/core/test_planner_intervals.py#L140)

**Anwendungsfälle** [UC-0012](#uc-0012)

**Primäre ADR** [ADR-019](#adr-019)

<a id="bm-plan-002"></a>
#### BM-PLAN-002 · Gemeinsames Zeitraster

[Quelle](03-planung.md#bm-plan-002)

**Vertrag** Der BM muss PV und Verbrauch auf demselben Raster realer Stunden bis zur lokalen Mitternacht bilanzieren.

**Abnahmekriterium** Der Herbsttag enthält zwei unterschiedlich versetzte lokale Stunden, und Tagesenergie bleibt beim Zeitwechsel erhalten.

**Quelle** [REVIEW-HARDENING](../F-REVIEW-HARDENING.md) R6, [PLAN-TIMING](../F-PLAN-TIMING.md) Gemeinsame Zeitachse

**Stand** B/R

**Prüfhinweis** [test_dst_slots_conserve_real_elapsed_energy](../../tests/core/test_series.py#L428)

**Anwendungsfälle** [UC-0012](#uc-0012)

**Primäre ADR** [ADR-019](#adr-019)

<a id="bm-plan-003"></a>
#### BM-PLAN-003 · Teilintervalle

[Quelle](03-planung.md#bm-plan-003)

**Vertrag** Der BM muss Energie und Unsicherheit eines Teilintervalls proportional zu seiner realen Dauer verwenden.

**Abnahmekriterium** Teilung einer Stunde ändert weder deren Gesamtenergie noch ihren anteilig angewendeten Unsicherheitspuffer.

**Quelle** [PLAN-TIMING](../F-PLAN-TIMING.md) Vertrag, Gemeinsame Zeitachse, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Schutzstopps

**Stand** B/R

**Prüfhinweis** [test_split_slots_keep_original_hour_uncertainty](../../tests/ha/test_planning_time.py#L359)

**Anwendungsfälle** [UC-0012](#uc-0012)

**Primäre ADR** [ADR-019](#adr-019)

<a id="bm-plan-006"></a>
#### BM-PLAN-006 · Identität rollierender PV-Reihen

[Quelle](03-planung.md#bm-plan-006)

**Vertrag** Der BM muss bei einem Rollenwechsel nur dieselbe nach Integration, Eintrag, Gerät und gemeinsamer eindeutiger ID erkennbare Prognosereihe weiterverwenden.

**Abnahmekriterium** Registrierte Geschwister wechseln rollenweise zum passenden Datum, unabhängige Entitäten bleiben getrennt.

**Quelle** [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) PV-Prognosen

**Stand** B/R

**Prüfhinweis** [test_rolling_roles_use_provider_series_and_local_date](../../tests/ha/test_pv_forecast_evidence.py#L100)

**Anwendungsfälle** [UC-0012](#uc-0012)

**Primäre ADR** [ADR-009](#adr-009)

<a id="bm-plan-007"></a>
#### BM-PLAN-007 · Fehlende Zukunftstage

[Quelle](03-planung.md#bm-plan-007)

**Vertrag** Der BM muss bei fehlender zukünftiger Tagessumme ausschließlich die für dieses Datum belegten Stunden verwenden.

**Abnahmekriterium** Eine einzelne belegte Stunde am mittleren Tag erzeugt keine flächige Tagesschätzung und bleibt von echter Null unterscheidbar.

**Quelle** [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) PV-Prognosen

**Stand** B/R

**Prüfhinweis** [test_hourly_evidence_fills_only_its_slots_on_unknown_middle_day](../../tests/ha/test_pv_forecast_evidence.py#L152)

**Anwendungsfälle** [UC-0012](#uc-0012)

**Primäre ADR** [ADR-010](#adr-010)

<a id="bm-plan-008"></a>
#### BM-PLAN-008 · Tagesenergieeinheit

[Quelle](03-planung.md#bm-plan-008)

**Vertrag** Der BM muss die Energieeinheit der PV-Tagessumme umrechnen und bei älteren Sensoren ohne Einheit kWh annehmen.

**Abnahmekriterium** Äquivalente Wh- und kWh-Eingaben gelangen mit derselben Energie in den Planner.

**Quelle** [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Schutzstopps

**Stand** B/R

**Prüfhinweis** [test_pv_daily_energy_units_reach_planner_and_keep_unitless_legacy](../../tests/ha/test_pv_forecast_evidence.py#L241)

**Anwendungsfälle** [UC-0012](#uc-0012)

**Primäre ADR** [ADR-009](#adr-009)

<a id="bm-plan-011"></a>
#### BM-PLAN-011 · Bänder und Ersatzfaktoren

[Quelle](03-planung.md#bm-plan-011)

**Vertrag** Der BM muss für Unsicherheitsprüfungen gültige stündliche Quantilbänder nutzen und lückenhafte oder kollabierte Bänder durch skalare Faktoren ersetzen.

**Abnahmekriterium** Mit gemischter Abdeckung verwendet jede entscheidende Stunde ihre verfügbare Quelle, ohne Quantile bleiben die Goldenergebnisse erhalten.

**Quelle** [QUANTILE-BANDS](../F-QUANTILE-BANDS.md) R3, R4, R8, R9, R10, R11, R12

**Stand** B/R

**Prüfhinweis** [test_z4_stress_follows_p10_evidence](../../tests/core/test_optimize.py#L3219)

**Anwendungsfälle** [UC-0013](#uc-0013)

**Primäre ADR** [ADR-020](#adr-020)

<a id="bm-plan-013"></a>
#### BM-PLAN-013 · P50-Kontinuität

[Quelle](03-planung.md#bm-plan-013)

**Vertrag** Der BM muss bereinigte gültige Verbrauchsmessungen bereits unterhalb der Reifemenge als vorläufige P50-Schätzung verwenden.

**Abnahmekriterium** Eine einzelne gültige Beobachtung kann P50 aktualisieren und eine Stunde ohne Beobachtung behält ihren alten Wert.

**Quelle** [PROFILE-CONTINUITY](../F-PROFILE-CONTINUITY.md) R1, R2, R5, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Planung und Lernen

**Stand** B/R

**Prüfhinweis** [test_profile_survives_loss_of_samples_and_recovers_with_new_evidence](../../tests/core/test_load_profile.py#L203) · [test_profile_policy_upgrade_reaggregates_once_without_recleaning_history](../../tests/ha/test_learning_evidence.py#L72)

**Anwendungsfälle** [UC-0014](#uc-0014)

**Primäre ADR** [ADR-021](#adr-021)

<a id="bm-plan-014"></a>
#### BM-PLAN-014 · P80-Reifemenge

[Quelle](03-planung.md#bm-plan-014)

**Vertrag** Der BM muss P80 erst bei genügend gültigen Vergleichstagen neu berechnen.

**Abnahmekriterium** Bei fehlendem gültigem Band bleibt der feste SOC-Puffer wirksam, P50 wird unabhängig davon weiter gelernt.

**Quelle** [PROFILE-CONTINUITY](../F-PROFILE-CONTINUITY.md) R3

**Stand** B/R

**Prüfhinweis** [test_aggregate_median_per_daytype_and_min_samples](../../tests/core/test_load_profile.py#L150) · [test_sparse_weekends_and_retained_hours_survive_learning_and_reload](../../tests/ha/test_learning_evidence.py#L35) · [test_provisional_load_uses_fixed_buffer_without_measured_band](../../tests/ha/test_dynamic_buffer.py#L252)

**Anwendungsfälle** [UC-0014](#uc-0014)

**Primäre ADR** [ADR-021](#adr-021)

<a id="bm-plan-015"></a>
#### BM-PLAN-015 · Qualität pro Profilstunde

[Quelle](03-planung.md#bm-plan-015)

**Vertrag** Der BM muss die Herkunft einer Verbrauchsstunde als etabliert, vorläufig, beibehalten oder statisch ausweisen.

**Abnahmekriterium** Alle vier Fälle erscheinen in Diagnose und Karte mit unterscheidbaren Qualitätswerten.

**Quelle** [PROFILE-CONTINUITY](../F-PROFILE-CONTINUITY.md) R4

**Stand** B/R

**Prüfhinweis** [test_sparse_weekends_and_retained_hours_survive_learning_and_reload](../../tests/ha/test_learning_evidence.py#L35) · [test_fetch_days_balance_cleaning_and_completeness](../../tests/ha/test_history_recorder.py#L290) · [consumption explains sparse and retained estimates (${language})](../../tests/browser/cards.spec.mjs#L403)

**Anwendungsfälle** [UC-0014](#uc-0014)

**Primäre ADR** [ADR-021](#adr-021)

<a id="bm-plan-060"></a>
#### BM-PLAN-060 · Stündliche PV-Evidenz bevorzugen

[Quelle](03-planung.md#bm-plan-060)

**Vertrag** Gültige AC-Perioden übernehmen. Synthetische Volltage erhalten vor Leistungskappung die Tagesmenge auf dem realen Kalendertag. Bei Teilbelegung nur den ursprünglichen Fensteranteil der Restmenge je freiem Intervall verwenden. Vergangene Zeit bleibt abgezogen.

**Abnahmekriterium** 8 kWh synthetisch ergeben 8 kWh. Mit je 1 kWh für 07–10 Uhr und den Standardfenstern ergeben sich 3 kWh belegt plus 60 % von 5 kWh Rest, insgesamt 6 kWh. Ab 13 Uhr bleiben ohne Stundenwerte 1,6 kWh.

**Quelle** [PREDRAIN](../F-PREDRAIN.md) F1, [F-079](../F-079.md) K03, D02

**Stand** B/79

**Prüfhinweis** [test_pv_hourly_prefers_explicit_ac_curve](../../tests/ha/test_coordinator.py#L708) · [test_pv_hourly_gap_spreads_residual_over_uncovered_hours](../../tests/core/test_series.py#L200) · [test_synthetic_pv_uses_complete_local_calendar_days](../../tests/core/test_planner_intervals.py#L60)

**Anwendungsfälle** [UC-0012](#uc-0012)

**Primäre ADR** [ADR-010](#adr-010)

<a id="bm-plan-061"></a>
#### BM-PLAN-061 · Pessimistischer PV-Stress

[Quelle](03-planung.md#bm-plan-061)

**Vertrag** Der BM muss die Vorentnahme für energielimitierte Einzelbuchungen im zweiten Durchgang gegen den niedrigeren PV-Pfad und die entsprechende Schutzgrenze prüfen.

**Abnahmekriterium** Eine nur im Median akzeptable Buchung fällt bei unzureichendem P10 beziehungsweise Ersatzfaktor weg.

**Quelle** [PREDRAIN](../F-PREDRAIN.md) F3, L2, L3, [QUANTILE-BANDS](../F-QUANTILE-BANDS.md) R5, [PREDRAIN-BLOCK](../F-PREDRAIN-BLOCK.md) R5

**Stand** B/R

**Prüfhinweis** [test_t4_alpha_stress_gate_protects_inverter_reserve](../../tests/core/test_optimize.py#L1752) · [test_gate_parity_z4_stress_binds_energy_limited_bets](../../tests/core/test_optimize.py#L2268)

**Anwendungsfälle** [UC-0013](#uc-0013)

**Primäre ADR** [ADR-020](#adr-020)

<a id="bm-plan-062"></a>
#### BM-PLAN-062 · Optimistischer Speicherraum

[Quelle](03-planung.md#bm-plan-062)

**Vertrag** Der BM muss die Chance auf zusätzliche PV mit oberer Prognose und lokalem Solarfenster für das Vorentnahme-Gate bewerten.

**Abnahmekriterium** Ableitbares Tagesfenster und manuell gesetzte Grenze ändern nur die geeigneten Vorentnahmekandidaten.

**Quelle** [PREDRAIN](../F-PREDRAIN.md) F4, L6

**Stand** B/R

**Prüfhinweis** [test_t13_pv_window_derivation_and_override](../../tests/core/test_optimize.py#L1851)

**Anwendungsfälle** [UC-0013](#uc-0013)

**Primäre ADR** [ADR-020](#adr-020)

<a id="bm-plan-063"></a>
#### BM-PLAN-063 · Quantilabdeckung sichtbar

[Quelle](03-planung.md#bm-plan-063)

**Vertrag** Der BM muss pro Kalendertag die verwendete Quantilabdeckung ausweisen.

**Abnahmekriterium** Eine Teilabdeckung weist Band- und Ersatzstunden unterscheidbar aus.

**Quelle** [QUANTILE-BANDS](../F-QUANTILE-BANDS.md) R7

**Stand** B/R

**Prüfhinweis** [test_quantile_coverage_attribute_wiring](../../tests/ha/test_coordinator.py#L1976) · [test_release_in_dark_half_of_banded_hour_preserves_coverage](../../tests/ha/test_planner_pause.py#L94) · [test_soc_forecast_publishes_mixed_quantile_coverage](../../tests/ha/test_coordinator.py#L2541)

**Anwendungsfälle** [UC-0013](#uc-0013)

**Primäre ADR** [ADR-020](#adr-020)

<a id="bm-plan-075"></a>
#### BM-PLAN-075 · Vollständige Zählerbilanz

[Quelle](03-planung.md#bm-plan-075)

**Vertrag** Der BM muss ohne direkte Messquelle eine Verbrauchsstunde eines Pfades aus der Summe der Zuflüsse abzüglich der Abflüsse bilden und dafür alle gebundenen Zähler verlangen.

**Abnahmekriterium** Fehlt in einer Stunde ein benötigter Zählerwert, wird nur die betroffene Bilanzstunde als fehlend behandelt.

**Quelle** [Verbrauchsprognose](../CONSUMPTION_FORECAST.md) D-C1

**Stand** B/R

**Prüfhinweis** [test_fetch_days_balance_cleaning_and_completeness](../../tests/ha/test_history_recorder.py#L290)

**Anwendungsfälle** [UC-0014](#uc-0014)

**Primäre ADR** [ADR-022](#adr-022)

**Ergänzende ADR** [ADR-102](#adr-102)

<a id="bm-plan-076"></a>
#### BM-PLAN-076 · Bereinigung selbst geschalteter Verbräuche

[Quelle](03-planung.md#bm-plan-076)

**Vertrag** Der BM muss in der historischen Grundlast nur Geräteanteile abziehen, die hinter ihrem Messpunkt liegen und für deren Stunde ein zulässiger Beleg vorliegt.

**Abnahmekriterium** Ein außerhalb des Messpunkts liegender Verbraucher bleibt unberührt, bestätigte stromlose Stunde kann bei entsprechender Konfiguration 0 Wh liefern.

**Quelle** [Verbrauchsprognose](../CONSUMPTION_FORECAST.md) D-C2

**Stand** B/L

**Prüfhinweis** [test_meter_behind_switched_supply_only_cleans_proven_hours](../../tests/ha/test_history_recorder.py#L1346)

**Anwendungsfälle** [UC-0014](#uc-0014)

**Primäre ADR** [ADR-022](#adr-022)

**Ergänzende ADR** [ADR-102](#adr-102)

<a id="bm-plan-077"></a>
#### BM-PLAN-077 · Korrektur gemessener Netzteilanteile

[Quelle](03-planung.md#bm-plan-077)

**Vertrag** Der BM muss bei getrennten Netzteilmessungen die gemessene AC-Aufnahme aus AC entfernen und die gemessene DC-Abgabe zu DC ergänzen.

**Abnahmekriterium** Aufnahme und Abgabe wirken entsprechend ihrer Messgrenzen. Fehlende Abgabe bei aktivem Netzteil gilt als ungeklärt.

**Quelle** [Verbrauchsprognose](../CONSUMPTION_FORECAST.md) D-C2

**Stand** B/R

**Prüfhinweis** [test_measured_psu_input_and_output_learn_during_coordinated_operation](../../tests/ha/test_history_recorder.py#L517)

**Anwendungsfälle** [UC-0014](#uc-0014)

**Primäre ADR** [ADR-022](#adr-022)

<a id="bm-plan-078"></a>
#### BM-PLAN-078 · Verbrauchsstunden nach Tagtyp

[Quelle](03-planung.md#bm-plan-078)

**Vertrag** Der BM muss bereinigten Verbrauch für AC und DC getrennt nach Werktag, Wochenende und Abwesenheit sowie lokaler Stunde lernen.

**Abnahmekriterium** Lokale Stunde bestimmt das Lernfach und Sonntagswerte verändern Werktagswerte nicht.

**Quelle** [Verbrauchsprognose](../CONSUMPTION_FORECAST.md) D-C3

**Stand** B/R

**Prüfhinweis** [test_aggregate_median_per_daytype_and_min_samples](../../tests/core/test_load_profile.py#L150)

**Anwendungsfälle** [UC-0014](#uc-0014)

**Primäre ADR** [ADR-023](#adr-023)

**Ergänzende ADR** [ADR-102](#adr-102)

<a id="bm-plan-079"></a>
#### BM-PLAN-079 · Feiertage über Workday

[Quelle](03-planung.md#bm-plan-079)

**Vertrag** Der BM muss das konfigurierte Workday-Signal für den Feiertagstyp und die nachfolgenden Horizontdaten verwenden.

**Abnahmekriterium** Eine als frei gemeldete Zukunftszeit verwendet auch werktags das Wochenendprofil. Ein fehlgeschlagener Dienst fällt auf den Kalender zurück.

**Quelle** [Verbrauchsprognose](../CONSUMPTION_FORECAST.md) D-C3, § 5.3

**Stand** B/R

**Prüfhinweis** [test_bias_watchdog_and_future_daytypes](../../tests/ha/test_history_recorder.py#L929)

**Anwendungsfälle** [UC-0014](#uc-0014)

**Primäre ADR** [ADR-023](#adr-023)

<a id="bm-plan-080"></a>
#### BM-PLAN-080 · Manueller Urlaubsmodus

[Quelle](03-planung.md#bm-plan-080)

**Vertrag** Der BM muss bei aktivem Urlaub über den ganzen Horizont das Abwesenheitsprofil einsetzen.

**Abnahmekriterium** Eine unbesetzte Abwesenheitsstunde verwendet nur `base_w` ohne statisches Zusatzfenster.

**Quelle** [Verbrauchsprognose](../CONSUMPTION_FORECAST.md) D-C4

**Stand** B/R

**Prüfhinweis** [test_vacation_mode_uses_base_load_without_absence_bins](../../tests/ha/test_history_profile.py#L419)

**Anwendungsfälle** [UC-0015](#uc-0015)

**Primäre ADR** [ADR-023](#adr-023)

<a id="bm-plan-081"></a>
#### BM-PLAN-081 · Wattreihe zu Intervallenergie

[Quelle](03-planung.md#bm-plan-081)

**Vertrag** Der BM muss den verfügbaren stündlichen Verbrauch in Watt im tatsächlichen Zeitintervall über dessen Dauer in Wh umrechnen.

**Abnahmekriterium** Eine halbe Stunde enthält die halbe Energie derselben vollständigen Stunde.

**Quelle** [Verbrauchsprognose](../CONSUMPTION_FORECAST.md) D-C5

**Stand** B/R

**Prüfhinweis** [test_learned_series_overrides_static_profile](../../tests/core/test_series.py#L124)

**Anwendungsfälle** [UC-0014](#uc-0014)

**Primäre ADR** [ADR-023](#adr-023)

<a id="bm-plan-082"></a>
#### BM-PLAN-082 · Stundenweiser Fallback

[Quelle](03-planung.md#bm-plan-082)

**Vertrag** Der BM muss außerhalb des Urlaubs nur fehlende bzw. ungültige Stunden durch das jeweilige statische Profil ersetzen.

**Abnahmekriterium** Eine verkürzte Lernreihe lässt gültige Stunden unverändert und fällt nur anschließend zurück.

**Quelle** [Verbrauchsprognose](../CONSUMPTION_FORECAST.md) D-C5, D-C6

**Stand** B/R

**Prüfhinweis** [test_learned_series_shorter_than_horizon_falls_back](../../tests/core/test_series.py#L141)

**Anwendungsfälle** [UC-0014](#uc-0014)

**Primäre ADR** [ADR-023](#adr-023)

<a id="bm-plan-083"></a>
#### BM-PLAN-083 · Falsche Bindung oder altes Profil

[Quelle](03-planung.md#bm-plan-083)

**Vertrag** Der BM muss ein abgelaufenes oder an eine andere Quelle gebundenes Lernprofil nicht für die Planung freigeben.

**Abnahmekriterium** Nach Überschreitung der Altersgrenze oder Quellenwechsel liefert der Lernpfad kein Profil für die Planung.

**Quelle** [Verbrauchsprognose](../CONSUMPTION_FORECAST.md) D-C6

**Stand** B/R

**Prüfhinweis** [test_profiles_for_planning_binding_mismatch_returns_none](../../tests/ha/test_history_profile.py#L228) · [test_profile_roles_survive_unsuccessful_learning_and_reload](../../tests/ha/test_history_profile.py#L632)

**Anwendungsfälle** [UC-0014](#uc-0014)

**Primäre ADR** [ADR-024](#adr-024)

<a id="bm-plan-084"></a>
#### BM-PLAN-084 · Atomare Lernübernahme

[Quelle](03-planung.md#bm-plan-084)

**Vertrag** Der BM muss Profil, Quellenbindung und Erfolgszeitpunkt erst nach erfolgreichem Abschluss gemeinsam übernehmen.

**Abnahmekriterium** Ein Fehler im Recorder bewahrt den letzten gültigen Stand.

**Quelle** [Verbrauchsprognose](../CONSUMPTION_FORECAST.md) D-C6

**Stand** B/R

**Prüfhinweis** [test_run_learning_failure_keeps_old_profile](../../tests/ha/test_history_profile.py#L250) · [test_failed_source_change_preserves_committed_profile](../../tests/ha/test_history_robustness.py#L257)

**Anwendungsfälle** [UC-0014](#uc-0014)

**Primäre ADR** [ADR-024](#adr-024)

<a id="bm-plan-085"></a>
#### BM-PLAN-085 · Gewichtete Verbrauchsquantile

[Quelle](03-planung.md#bm-plan-085)

**Vertrag** Der BM muss gültige P50- und P80-Verbrauchsbeobachtungen im rollierenden Fenster nach Alter gewichten.

**Abnahmekriterium** Bei Regelwerten von 120 Tagen Fenster und 30 Tagen Halbwertszeit erhalten 30 Tage alte Werte das halbe Gewicht eines neuen Werts, P80 liegt mindestens bei P50.

**Quelle** [Verbrauchsprognose](../CONSUMPTION_FORECAST.md) D-C7

**Stand** B/R

**Prüfhinweis** [test_aggregate_weights_follow_recent_days](../../tests/core/test_load_profile.py#L439)

**Anwendungsfälle** [UC-0014](#uc-0014)

**Primäre ADR** [ADR-021](#adr-021)

<a id="bm-plan-086"></a>
#### BM-PLAN-086 · Kritisches Pufferfenster

[Quelle](03-planung.md#bm-plan-086)

**Vertrag** Der BM muss den dynamischen Puffer aus dem Abschnitt bis zum ersten vorhergesagten PV-Überschuss berechnen.

**Abnahmekriterium** Findet sich kein PV-Überschuss, zählt der verfügbare Horizont.

**Quelle** [Verbrauchsprognose](../CONSUMPTION_FORECAST.md) D-C8

**Stand** B/R

**Prüfhinweis** [test_window_stops_at_first_surplus_slot](../../tests/ha/test_dynamic_buffer.py#L93)

**Anwendungsfälle** [UC-0015](#uc-0015)

**Primäre ADR** [ADR-025](#adr-025)

<a id="bm-plan-087"></a>
#### BM-PLAN-087 · Pfadwirkungsgrad des Puffers

[Quelle](03-planung.md#bm-plan-087)

**Vertrag** Der BM muss die P80-P50-Differenz passend zum Entladepfad auf Speicherenergie umrechnen.

**Abnahmekriterium** AC rechnet mit Entlade- und Inverterwirkungsgrad, DC nur mit Entladewirkungsgrad.

**Quelle** [Verbrauchsprognose](../CONSUMPTION_FORECAST.md) D-C8

**Stand** B/R

**Prüfhinweis** [test_eta_conversion_differs_between_ac_and_dc](../../tests/ha/test_dynamic_buffer.py#L123)

**Anwendungsfälle** [UC-0015](#uc-0015)

**Primäre ADR** [ADR-025](#adr-025)

<a id="bm-plan-088"></a>
#### BM-PLAN-088 · Mindest- und Höchstpuffer

[Quelle](03-planung.md#bm-plan-088)

**Vertrag** Der BM muss den dynamischen SOC-Puffer auf die konfigurierten Grenzen begrenzen.

**Abnahmekriterium** Ein rechnerisch höherer Bedarf ergibt den Höchstwert und eine geringere Bandbreite bleibt mindestens beim unteren gültigen Wert.

**Quelle** [Verbrauchsprognose](../CONSUMPTION_FORECAST.md) D-C8

**Stand** B/R

**Prüfhinweis** [test_buffer_clamps_to_configured_maximum](../../tests/ha/test_dynamic_buffer.py#L173)

**Anwendungsfälle** [UC-0015](#uc-0015)

**Primäre ADR** [ADR-025](#adr-025)

<a id="bm-plan-089"></a>
#### BM-PLAN-089 · Puffer bei fehlenden Bändern

[Quelle](03-planung.md#bm-plan-089)

**Vertrag** Der BM muss den festen SOC-Puffer einsetzen, wenn kein Pfad ein belastbares Verbrauchsband liefert.

**Abnahmekriterium** Vorläufiges P50 ohne P80 verwendet den festen Puffer. Mit einem belegten Band zählen nur die belegten Zeitabschnitte zur Unsicherheit.

**Quelle** [Verbrauchsprognose](../CONSUMPTION_FORECAST.md) D-C8

**Stand** B/R

**Prüfhinweis** [test_provisional_load_uses_fixed_buffer_without_measured_band](../../tests/ha/test_dynamic_buffer.py#L252)

**Anwendungsfälle** [UC-0015](#uc-0015)

**Primäre ADR** [ADR-025](#adr-025)

<a id="bm-plan-090"></a>
#### BM-PLAN-090 · Unabhängige Netzteilschwellen

[Quelle](03-planung.md#bm-plan-090)

**Vertrag** Der BM muss Schutzschwellen der Netzteile vom dynamischen Verbrauchspuffer entkoppeln.

**Abnahmekriterium** Ein höherer Puffer verschärft den Planungsspielraum für optionale Entladung, verschiebt aber keine physische Netzteilschutzschwelle.

**Quelle** [Verbrauchsprognose](../CONSUMPTION_FORECAST.md) D-C8

**Stand** B/R

**Prüfhinweis** [test_planning_buffer_does_not_move_physical_protection](../../tests/core/test_optimize.py#L5659) · [test_dc48_activate_soc_configurable](../../tests/core/test_optimize.py#L537) · [test_refresh_reports_dynamic_source_with_learned_quantiles](../../tests/ha/test_dynamic_buffer.py#L222)

**Anwendungsfälle** [UC-0015](#uc-0015)

**Primäre ADR** [ADR-025](#adr-025)

<a id="bm-plan-091"></a>
#### BM-PLAN-091 · Auswertung von ursprünglicher Prognose

[Quelle](03-planung.md#bm-plan-091)

**Vertrag** Der BM muss MAE und systematische Abweichung für AC und DC aus ursprünglich verwendeter P50-Prognose einschließlich wirksamer statischer Ersatzwerte gegenüber bereinigten Istwerten ermitteln.

**Abnahmekriterium** Eine Urlaubstunde mit statischer Basis erscheint im Vergleich. Nicht historisch vorhandene Prognosen werden später nicht rekonstruiert.

**Quelle** [Verbrauchsprognose](../CONSUMPTION_FORECAST.md) D-C9

**Stand** B/R

**Prüfhinweis** [test_vacation_static_fallback_is_reconstruction_only](../../tests/ha/test_history_recorder.py#L1033) · [test_legacy_energy_recovery_without_p80_preserves_manual_choice](../../tests/ha/test_learning_evidence.py#L284)

**Anwendungsfälle** [UC-0015](#uc-0015)

**Primäre ADR** [ADR-026](#adr-026)

<a id="bm-plan-092"></a>
#### BM-PLAN-092 · Anhaltende systematische Abweichung

[Quelle](03-planung.md#bm-plan-092)

**Vertrag** Der BM muss einen Reparaturhinweis bei anhaltendem einseitigen Prognosefehler auslösen.

**Abnahmekriterium** Der Tagesvergleich erzeugt bei 14 Tagen über 15 Prozent den Hinweis auf die betroffene Messung.

**Quelle** [Verbrauchsprognose](../CONSUMPTION_FORECAST.md) D-C9

**Stand** B/R

**Prüfhinweis** [test_bias_watchdog_and_future_daytypes](../../tests/ha/test_history_recorder.py#L929) · [test_watchdog_uses_energy_of_compared_hours](../../tests/ha/test_history_profile.py#L666)

**Anwendungsfälle** [UC-0015](#uc-0015)

**Primäre ADR** [ADR-026](#adr-026)

<a id="bm-plan-093"></a>
#### BM-PLAN-093 · AC- und DC-Profile unabhängig lernen

[Quelle](03-planung.md#bm-plan-093)

**Vertrag** Der BM muss eine Lücke der AC-Gerätedaten auf die betroffene Messgrenze beschränken.

**Abnahmekriterium** Eine AC-Gerätelücke sperrt keine unabhängig vollständig belegte DC-Stunde.

**Quelle** [Verbrauchsprognose](../CONSUMPTION_FORECAST.md) D-C2

**Stand** B/L

**Prüfhinweis** [test_appliance_exclusion_and_coverage_rule](../../tests/ha/test_history_recorder.py#L829)

**Anwendungsfälle** [UC-0014](#uc-0014)

**Primäre ADR** [ADR-022](#adr-022)

<a id="bm-plan-017"></a>
#### BM-PLAN-017 · Hausverbrauch zuerst

[Quelle](03-planung.md#bm-plan-017)

**Vertrag** Der BM muss die normale Hausversorgung vor allen optionalen Lasten einplanen.

**Abnahmekriterium** Eine optionale Last entfällt, wenn sie eine vermeidbare Unterdeckung der Hausversorgung erzwingt.

**Quelle** [HOUSE-SUPPLY](../F-HOUSE-SUPPLY.md) R1, R2, [HOUSE-RECHARGE-STORAGE](../F-HOUSE-RECHARGE-STORAGE.md) Hausversorgung, [REQUIREMENTS](../REQUIREMENTS.md) Z2, Z3

**Stand** B/R

**Prüfhinweis** [test_house_supply_removes_avoidable_surplus_load](../../tests/core/test_house_supply.py#L59)

**Anwendungsfälle** [UC-0016](#uc-0016)

**Primäre ADR** [ADR-027](#adr-027)

**Ergänzende ADR** [ADR-101](#adr-101)

<a id="bm-plan-018"></a>
#### BM-PLAN-018 · Einheitliche manuelle Basis

[Quelle](03-planung.md#bm-plan-018)

**Vertrag** Der BM muss manuell erzwungene Quellen in Referenz und Kandidaten identisch bilanzieren.

**Abnahmekriterium** PV-Vorrang ändert eine vorgegebene manuelle Quelle nicht und deren ohnehin bestehender Bezug finanziert keinen zusätzlichen Lastimport.

**Quelle** [HOUSE-SUPPLY](../F-HOUSE-SUPPLY.md) R3, [FIXED-SUPPORT-ALLOCATION](../F-FIXED-SUPPORT-ALLOCATION.md) R1, R3, R4

**Stand** B/R

**Prüfhinweis** [test_manual_source_survives_pv_priority](../../tests/core/test_dc_pv_market.py#L95)

**Anwendungsfälle** [UC-0016](#uc-0016)

**Primäre ADR** [ADR-027](#adr-027)

<a id="bm-plan-019"></a>
#### BM-PLAN-019 · Durchgehender Reservehorizont

[Quelle](03-planung.md#bm-plan-019)

**Vertrag** Der BM muss den gesamten verfügbaren Horizont ohne Neustart des Reservefensters an lokaler Mitternacht auswerten.

**Abnahmekriterium** Benötigter Speicherraum am dritten Tag kann heutige Entscheidungen beeinflussen, auch wenn die ersten zwei Tage keinen AC-Bedarf begründen.

**Quelle** [RESERVE-DC-FIRST](../F-RESERVE-DC-FIRST.md) Verbindliche Regeln, [RESERVE-SOC-PRESERVATION](../F-RESERVE-SOC-PRESERVATION.md) Horizont, [RESERVE-LOAD-PRIORITY](../F-RESERVE-LOAD-PRIORITY.md) Vertrag, [YEAR-ROUND-RESERVE](../F-YEAR-ROUND-RESERVE.md) Vertrag, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Reservebetrieb

**Stand** B/R

**Prüfhinweis** [test_september_day_three_is_considered_without_a_midnight_reset](../../tests/core/test_reserve_live_regression.py#L84) · [test_third_day_deadline_can_use_the_preceding_evening](../../tests/core/test_reserve_reachability.py#L79)

**Anwendungsfälle** [UC-0016](#uc-0016)

**Primäre ADR** [ADR-027](#adr-027)

<a id="bm-plan-020"></a>
#### BM-PLAN-020 · Natürlicher DC-Bedarf zuerst

[Quelle](03-planung.md#bm-plan-020)

**Vertrag** Der BM muss zuerst natürlichen DC-Verbrauch zur nötigen Vorbereitung der konservativen Reservebasis nutzen.

**Abnahmekriterium** Wenn natürliche DC-Entnahme den gesamten Speicherraum erzeugt, enthält die Referenz keine zusätzliche AC-Entladung.

**Quelle** [RESERVE-DC-FIRST](../F-RESERVE-DC-FIRST.md) Verbindliche Regeln, [RESERVE-LOAD-PRIORITY](../F-RESERVE-LOAD-PRIORITY.md) Vertrag, [COORDINATED-DC-SUPPORT](../F-COORDINATED-DC-SUPPORT.md) R2, R3

**Stand** B/R

**Prüfhinweis** [test_dc_alone_creates_space_so_no_ac_is_required](../../tests/core/test_reserve_priority.py#L69)

**Anwendungsfälle** [UC-0016](#uc-0016)

**Primäre ADR** [ADR-028](#adr-028)

<a id="bm-plan-021"></a>
#### BM-PLAN-021 · AC nur für verbleibenden Raum

[Quelle](03-planung.md#bm-plan-021)

**Vertrag** Der BM muss das verbleibende konservative AC-Budget nach nutzbarer Restleistung und bei Gleichstand nach späterer Zeit vor PV-Deadline zuweisen.

**Abnahmekriterium** Teilintervalle werden nach W verglichen und stärkere Gelegenheiten nach der relevanten PV-Deadline ersetzen keine frühere Pflicht.

**Quelle** [RESERVE-LOAD-PRIORITY](../F-RESERVE-LOAD-PRIORITY.md) Vertrag, [MARKET-AC-PRIORITY](../F-MARKET-AC-PRIORITY.md) Konservative Referenz

**Stand** B/R

**Prüfhinweis** [test_only_required_ac_uses_highest_load_then_latest_window](../../tests/core/test_reserve_priority.py#L46)

**Anwendungsfälle** [UC-0016](#uc-0016)

**Primäre ADR** [ADR-028](#adr-028)

<a id="bm-plan-022"></a>
#### BM-PLAN-022 · Obere PV-Abweichung begrenzen

[Quelle](03-planung.md#bm-plan-022)

**Vertrag** Der BM muss für Reservevorbereitung die normale PV-Prognose mit 25 Prozent der physisch begrenzten oberen Abweichung ansetzen.

**Abnahmekriterium** P90 wird nicht vollständig als verbindliche PV verwendet und bei Skalar 1,20 beträgt der Zuschlag ohne Band fünf Prozent.

**Quelle** [MARKET-AC-PRIORITY](../F-MARKET-AC-PRIORITY.md) Erwartete PV, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Erwartete PV

**Stand** B/R

**Prüfhinweis** [test_p90_and_scalar_add_only_bounded_uncertainty_to_expected_budget](../../tests/core/test_reserve.py#L150)

**Anwendungsfälle** [UC-0016](#uc-0016)

**Primäre ADR** [ADR-028](#adr-028)

<a id="bm-plan-023"></a>
#### BM-PLAN-023 · Verbrauchsrückhalt vor optionalem AC

[Quelle](03-planung.md#bm-plan-023)

**Vertrag** Der BM muss vor optionaler AC-Entnahme den zukünftigen nominalen DC-Bedarf samt Verbrauchspuffer zurückhalten.

**Abnahmekriterium** Bei knapper Anfangsenergie darf natürlicher DC weiterlaufen und optionales AC erhält kein Budget.

**Quelle** [RESERVE-LOAD-PRIORITY](../F-RESERVE-LOAD-PRIORITY.md) Vertrag, [MARKET-AC-PRIORITY](../F-MARKET-AC-PRIORITY.md) Erwartete PV

**Stand** B/R

**Prüfhinweis** [test_earlier_ac_cannot_force_later_dc_grid_support](../../tests/core/test_reserve_priority.py#L55)

**Anwendungsfälle** [UC-0016](#uc-0016)

**Primäre ADR** [ADR-028](#adr-028)

<a id="bm-plan-024"></a>
#### BM-PLAN-024 · Weiches Ziel am Solarhöhepunkt

[Quelle](03-planung.md#bm-plan-024)

**Vertrag** Der BM muss das weiche 85-Prozent-SOC-Ziel mit der Unsicherheitshülle über die kleinere Energieobergrenze verbinden.

**Abnahmekriterium** Ohne netto ladende PV folgt aus dem weichen Ziel keine optionale AC-Entladung und das Ziel verändert die physische Ladegrenze nicht.

**Quelle** [MARKET-AC-PRIORITY](../F-MARKET-AC-PRIORITY.md) Erwartete PV, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Erwartete PV

**Stand** B/R

**Prüfhinweis** [test_sunless_horizon_does_not_discharge_just_to_reach_85](../../tests/core/test_reserve_soft_ceiling.py#L69) · [test_unreachable_soft_peak_does_not_change_the_physical_charging_limit](../../tests/core/test_reserve_soft_ceiling.py#L62) · [test_soft_peak_uses_normal_pv_without_adding_the_uncertainty_twice](../../tests/core/test_reserve_soft_ceiling.py#L20)

**Anwendungsfälle** [UC-0016](#uc-0016)

**Primäre ADR** [ADR-028](#adr-028)

<a id="bm-plan-025"></a>
#### BM-PLAN-025 · Leistungsschritte mit Nebenverbrauch

[Quelle](03-planung.md#bm-plan-025)

**Vertrag** Der BM muss geplante binäre AC-Freigaben in vollständigen Fünf-Minuten-Schritten inklusive Standby budgetieren.

**Abnahmekriterium** Ein Restbudget unter dem Energiebedarf des vollen Schritts bleibt ungenutzt.

**Quelle** [BINARY-INVERTER](../F-BINARY-INVERTER.md) R1, R2

**Stand** B/R

**Prüfhinweis** [test_tiny_budget_does_not_run_inverter_at_partial_power](../../tests/core/test_reserve_priority.py#L191)

**Anwendungsfälle** [UC-0016](#uc-0016)

**Primäre ADR** [ADR-028](#adr-028)

<a id="bm-plan-026"></a>
#### BM-PLAN-026 · Zusätzliche DC-Entnahme zweckbinden

[Quelle](03-planung.md#bm-plan-026)

**Vertrag** Der BM muss bereits belegtes DC-Budget und eine dadurch entfallende beiläufige 48-V-Netzteilladung bei allen marginalen Wechseln verrechnen.

**Abnahmekriterium** Wegfall der Ladung vergrößert das Budget nicht und ein End-SOC-Rückgang wird abgewiesen.

**Quelle** [DC-PV-MARKET](../F-DC-PV-MARKET.md) R2, R2a, [DC-SOURCE-BLOCKS](../F-DC-SOURCE-BLOCKS.md) R3

**Stand** B/R

**Prüfhinweis** [test_peak_shift_preserves_budget_without_assuming_incidental_psu_charge](../../tests/core/test_dc_pv_market.py#L356) · [test_shift_validation_rejects_each_observable_regression](../../tests/core/test_dc_pv_market.py#L177) · [test_peak_shift_accounts_for_forgone_incidental_psu_charge](../../tests/core/test_dc_pv_market.py#L411)

**Anwendungsfälle** [UC-0016](#uc-0016)

**Primäre ADR** [ADR-028](#adr-028)

<a id="bm-plan-027"></a>
#### BM-PLAN-027 · Zeitlich gebündelte Quellenplanung

[Quelle](03-planung.md#bm-plan-027)

**Vertrag** Der BM muss in der konservativen DC-Marktverteilung zunächst nach Preisband wählen und zulässige Nachbarschritte bis zu 30 realen Minuten bündeln.

**Abnahmekriterium** Die Bündelung endet an Preisgrenze, Pflichtquellen oder Restbudget.

**Quelle** [DC-SOURCE-BLOCKS](../F-DC-SOURCE-BLOCKS.md) R2, R3

**Stand** B/R

**Prüfhinweis** [test_block_stops_at_price_or_compulsory_or_already_selected_boundary](../../tests/core/test_dc_source_blocks.py#L81)

**Anwendungsfälle** [UC-0017](#uc-0017)

**Primäre ADR** [ADR-029](#adr-029)

<a id="bm-plan-028"></a>
#### BM-PLAN-028 · Nicht gedeckte Preisintervalle

[Quelle](03-planung.md#bm-plan-028)

**Vertrag** Der BM muss fehlende Einzelintervalle zeitanteilig neutral gewichten.

**Abnahmekriterium** Ein fehlender Preis am Folgetag entfernt keinen bekannten Peak-Bonus und Teildeckung mischt Neutralgewicht nur für ungedeckte Dauer.

**Quelle** [MARKET-AC-PRIORITY](../F-MARKET-AC-PRIORITY.md) Intervallweiser Preisrückfall, [DC-PV-MARKET](../F-DC-PV-MARKET.md) R2

**Stand** B/R

**Prüfhinweis** [test_partially_priced_step_retains_bonus_only_for_covered_seconds](../../tests/core/test_market.py#L290)

**Anwendungsfälle** [UC-0017](#uc-0017)

**Primäre ADR** [ADR-029](#adr-029)

<a id="bm-plan-029"></a>
#### BM-PLAN-029 · Gemeinsame Marktverteilung

[Quelle](03-planung.md#bm-plan-029)

**Vertrag** Der BM muss nach der konservativen Referenz AC und DC gemeinsam nach tatsächlichen Preisen unter gemeinsamen physischen Grenzen verteilen.

**Abnahmekriterium** Ein teures Fenster darf begrenzte AC/DC-Energie neu zuordnen, ohne das gemeinsame Budget und die Importbedingung zu verletzen.

**Quelle** [JOINT-MARKET](../F-JOINT-MARKET.md) Gemeinsame AC/DC-Verteilung, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Gemeinsame AC/DC-Marktverteilung

**Stand** B/R

**Prüfhinweis** [test_peak_can_exchange_dc_within_joint_energy_and_total_import_contract](../../tests/core/test_market.py#L52)

**Anwendungsfälle** [UC-0017](#uc-0017)

**Primäre ADR** [ADR-029](#adr-029)

<a id="bm-plan-030"></a>
#### BM-PLAN-030 · Feste Rückladetermine

[Quelle](03-planung.md#bm-plan-030)

**Vertrag** Der BM muss zusätzliche Hausentnahme ausschließlich gegen unveränderten überprüfbaren Rückladetermin zulassen.

**Abnahmekriterium** Eine kleine erste Ladung ersetzt den festgelegten Termin nicht und ein späterer Anker finanziert keine frühere Zusage nachträglich.

**Quelle** [HOUSE-RECHARGE-STORAGE](../F-HOUSE-RECHARGE-STORAGE.md) Rückladebeleg, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Hausversorgung

**Stand** B/R

**Prüfhinweis** [test_small_first_recharge_cannot_replace_the_fixed_later_anchor](../../tests/core/test_recharge.py#L128)

**Anwendungsfälle** [UC-0018](#uc-0018)

**Primäre ADR** [ADR-030](#adr-030)

<a id="bm-plan-031"></a>
#### BM-PLAN-031 · Lückenloser Rückladebeleg

[Quelle](03-planung.md#bm-plan-031)

**Vertrag** Der BM muss bis zum festen Rückladetermin durchgehende AC- und DC-Verbrauchsdaten verlangen.

**Abnahmekriterium** Eine Lücke im Inneren des Intervalls verhindert den Beleg auch bei bekannten benachbarten Stunden.

**Quelle** [HOUSE-RECHARGE-STORAGE](../F-HOUSE-RECHARGE-STORAGE.md) Rückladebeleg, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Schutzstopps

**Stand** B/R

**Prüfhinweis** [test_consumption_coverage_gap_between_known_intervals_cannot_be_zero_filled](../../tests/core/test_recharge.py#L618)

**Anwendungsfälle** [UC-0018](#uc-0018)

**Primäre ADR** [ADR-030](#adr-030)

<a id="bm-plan-032"></a>
#### BM-PLAN-032 · Doppelbuchung des Rückladebelegs verhindern

[Quelle](03-planung.md#bm-plan-032)

**Vertrag** Der BM muss bereits belegte Rückladung gegen zusätzliche Lasten und andere Quellen schützen.

**Abnahmekriterium** Ein DC-Beleg kann weder für AC noch ein anderes Netzteil ausgegeben werden und die gebuchten optionalen Lasten werden gegen die Hauszusage erneut geprüft.

**Quelle** [HOUSE-RECHARGE-STORAGE](../F-HOUSE-RECHARGE-STORAGE.md) Rückladebeleg

**Stand** B/R

**Prüfhinweis** [test_dc_certificate_cannot_be_spent_on_ac_or_another_psu](../../tests/core/test_recharge.py#L208)

**Anwendungsfälle** [UC-0018](#uc-0018)

**Primäre ADR** [ADR-030](#adr-030)

<a id="bm-plan-033"></a>
#### BM-PLAN-033 · Speicherinhalt aus Energieflüssen

[Quelle](03-planung.md#bm-plan-033)

**Vertrag** Der BM muss Speicherenergie ausschließlich durch physische Ladung und Entnahme verändern.

**Abnahmekriterium** Ein geändertes Dispatch-Ziel teleportiert keinen Energieinhalt und fehlender SOC bleibt als Messwert unbekannt.

**Quelle** [REVIEW-HARDENING](../F-REVIEW-HARDENING.md) R12, [HOUSE-RECHARGE-STORAGE](../F-HOUSE-RECHARGE-STORAGE.md) Speicherziele

**Stand** B/R

**Prüfhinweis** [test_idle_soc_is_conserved_outside_dispatch_targets](../../tests/core/test_cascade.py#L1486) · [test_missing_soc_remains_unknown_in_core_flow](../../tests/core/test_cascade.py#L1504) · [test_real_unknown_soc_payload_cannot_draw_fabricated_charge](../../tests/ha/test_cascade_manager.py#L4458) · [test_unknown_member_soc_preserves_physical_charge_identity](../../tests/core/test_cascade.py#L2133)

**Anwendungsfälle** [UC-0016](#uc-0016)

**Primäre ADR** [ADR-031](#adr-031)

<a id="bm-plan-064"></a>
#### BM-PLAN-064 · Physische Gleichwertigkeit von Quellenblöcken

[Quelle](03-planung.md#bm-plan-064)

**Vertrag** Der BM muss nach vollständiger Last- und Einspeisebuchung eine Variante mit weniger Netzteilflanken nur nach vollständiger Gleichwertigkeitsprüfung übernehmen.

**Abnahmekriterium** Der freigegebene geglättete Plan behält stündliche Netzenergien, DC-Versorgung, Nebenladung und Mindest- und End-SOC, sonst bleibt der geprüfte Marktplan.

**Quelle** [DC-SOURCE-STABILITY](../F-DC-SOURCE-STABILITY.md) R2, [DC-SOURCE-BLOCKS](../F-DC-SOURCE-BLOCKS.md) R3

**Stand** B/R

**Prüfhinweis** [test_market_pipeline_removes_four_edges_at_identical_hourly_energy](../../tests/core/test_source_stability.py#L233)

**Anwendungsfälle** [UC-0016](#uc-0016)

**Primäre ADR** [ADR-029](#adr-029)

<a id="bm-plan-065"></a>
#### BM-PLAN-065 · Volle Marktprüfung

[Quelle](03-planung.md#bm-plan-065)

**Vertrag** Der BM muss eine AC/DC-Marktumbuchung vollständig physikalisch nachsimulieren und gegen die konservative Ausgangsbasis prüfen.

**Abnahmekriterium** Zusätzliche DC-Unterversorgung, erhöhte Entnahme sowie ungünstige Import- oder Exportänderung machen den Kandidaten ungültig.

**Quelle** [JOINT-MARKET](../F-JOINT-MARKET.md) Vollständiger physischer Nachweis, [DC-PV-MARKET](../F-DC-PV-MARKET.md) R2

**Stand** B/R

**Prüfhinweis** [test_shift_validation_rejects_each_observable_regression](../../tests/core/test_dc_pv_market.py#L177)

**Anwendungsfälle** [UC-0017](#uc-0017)

**Primäre ADR** [ADR-029](#adr-029)

<a id="bm-plan-066"></a>
#### BM-PLAN-066 · Rückladebeleg nominal und unter Stress

[Quelle](03-planung.md#bm-plan-066)

**Vertrag** Der BM muss einen zusätzlichen Rückladebeleg im nominalen und pessimistischen Pfad am selben festen Termin prüfen.

**Abnahmekriterium** Eine nur im nominalen Lauf gedeckte Rückladung wird verworfen.

**Quelle** [HOUSE-RECHARGE-STORAGE](../F-HOUSE-RECHARGE-STORAGE.md) Rückladebeleg

**Stand** B/R

**Prüfhinweis** [test_nominal_and_stress_must_pass_the_same_earliest_reference_anchor](../../tests/core/test_recharge.py#L245)

**Anwendungsfälle** [UC-0018](#uc-0018)

**Primäre ADR** [ADR-030](#adr-030)

<a id="bm-plan-067"></a>
#### BM-PLAN-067 · Begrenzte Rückladesuche

[Quelle](03-planung.md#bm-plan-067)

**Vertrag** Der BM muss das gemeinsame Budget für vollständige Rückladeproben über optionale Gegenrechnungen hinweg beibehalten.

**Abnahmekriterium** Mehrere Gegenrechnungen nutzen zusammen höchstens 32 Proben und ein ausgeschöpfter Suchraum eröffnet keinen unbelegten Kandidaten.

**Quelle** [HOUSE-RECHARGE-STORAGE](../F-HOUSE-RECHARGE-STORAGE.md) Rückladebeleg, [PLANNING-LATENCY](../F-PLANNING-LATENCY.md) Verbindliche Regeln

**Stand** B/R

**Prüfhinweis** [test_optional_probes_and_identical_input_clones_share_the_32_proof_limit](../../tests/core/test_recharge.py#L820)

**Anwendungsfälle** [UC-0018](#uc-0018)

**Primäre ADR** [ADR-030](#adr-030)

<a id="bm-plan-034"></a>
#### BM-PLAN-034 · Absolutes Import-Gate

[Quelle](03-planung.md#bm-plan-034)

**Vertrag** Der BM muss optionale Lasten nur buchen, wenn der Import des Kandidaten im gesamten Horizont höchstens 50 Wh über der Referenz ohne flexible Lasten liegt. Referenz und Kandidat verwenden dieselben manuellen Quellen.

**Abnahmekriterium** Ein Kandidat oberhalb der absoluten Toleranz wird auch bei vermiedenem Export abgewiesen. Ein fester manueller Netzteilbezug zählt in beiden Verläufen gleich.

**Quelle** [STRICT-SURPLUS](../F-STRICT-SURPLUS.md) R1, [FIXED-SUPPORT-ALLOCATION](../F-FIXED-SUPPORT-ALLOCATION.md) R3, [NIGHT-RESCUE](../F-NIGHT-RESCUE.md) R3, [GATE-PARITY](../F-GATE-PARITY.md) Geltungsbereich, [RESIDUAL-TOPUP](../F-RESIDUAL-TOPUP.md) R5, [REQUIREMENTS](../REQUIREMENTS.md) L3

**Stand** B/R

**Prüfhinweis** [test_s3_regression_loads_never_cause_grid_import](../../tests/core/test_optimize.py#L112) · [test_r1_import_capped_at_slack_never_scales_with_rescue](../../tests/core/test_optimize.py#L2420)

**Anwendungsfälle** [UC-0019](#uc-0019)

**Primäre ADR** [ADR-027](#adr-027)

<a id="bm-plan-035"></a>
#### BM-PLAN-035 · Gleichwertiger Floor-Schutz

[Quelle](03-planung.md#bm-plan-035)

**Vertrag** Der BM muss bei einer Zusatzbuchung deren Versorgbarkeit sowie die Versorgbarkeit aller früheren Buchungen erneut prüfen, jeweils einschließlich des SOC an beiden Intervallenden.

**Abnahmekriterium** Netzgespeiste und am Cutoff unversorgbare Buchungen werden abgewiesen. Rein PV-gedeckte Last darf auch bei ausgeschaltetem Inverter bestehen.

**Quelle** [STRICT-SURPLUS](../F-STRICT-SURPLUS.md) R2, [EXECUTOR-GUARDS](../F-EXECUTOR-GUARDS.md) R13, R14

**Stand** B/R

**Prüfhinweis** [test_r2_pv_served_inverter_off_allowed_grid_fed_and_cutoff_refused](../../tests/core/test_optimize.py#L3789) · [test_full_slot_respects_delivered_inverter_power](../../tests/core/test_planner_intervals.py#L549) · [test_inverter_standby_does_not_attribute_psu_import_to_served_load](../../tests/core/test_planner_intervals.py#L573)

**Anwendungsfälle** [UC-0019](#uc-0019)

**Primäre ADR** [ADR-032](#adr-032)

**Ergänzende ADR** [ADR-101](#adr-101)

<a id="bm-plan-036"></a>
#### BM-PLAN-036 · Echter Wiederaufladepunkt

[Quelle](03-planung.md#bm-plan-036)

**Vertrag** Der BM muss eine energielimitierte Einzelbuchung des zweiten Durchgangs im vollständigen Stressfenster bis zur ersten tatsächlichen Wiederauffüllung auf `soc_max − 0,1` Prozentpunkte prüfen, sonst bis zum Horizontende.

**Abnahmekriterium** Ein früherer Anstieg unterhalb der Auffüllgrenze beendet das Fenster nicht. Liegt vor der Wiederauffüllung eine Nacht oder reicht die Buchung danach noch weiter, bleibt diese Zeit in der Bewertung.

**Quelle** [STRICT-SURPLUS](../F-STRICT-SURPLUS.md) R3, [NIGHT-RESCUE](../F-NIGHT-RESCUE.md) R6, R8, R9, R13, [PREDRAIN](../F-PREDRAIN.md) Stressfenster, [PREDRAIN-BLOCK](../F-PREDRAIN-BLOCK.md) R5

**Stand** B/R

**Prüfhinweis** [test_fix7_stress_window_extends_over_spill_past_recovery](../../tests/core/test_optimize.py#L2454) · [test_refill_index_settles_at_first_actual_refill](../../tests/core/test_optimize.py#L1878)

**Anwendungsfälle** [UC-0019](#uc-0019)

**Primäre ADR** [ADR-033](#adr-033)

<a id="bm-plan-037"></a>
#### BM-PLAN-037 · Gegenfaktisch verhinderter Export

[Quelle](03-planung.md#bm-plan-037)

**Vertrag** Der BM muss den verhinderten Export als nichtnegative Tagesdifferenz zwischen der Referenz ohne flexible Lasten und dem Verlauf mit akzeptierten Lasten berechnen, jeweils ohne Netzteile.

**Abnahmekriterium** Manuell fixierte Netzteilaufnahme ändert den Tageswert nicht. Bei höherem Export mit Lasten bleibt der Wert null.

**Quelle** [STRICT-SURPLUS](../F-STRICT-SURPLUS.md) R4, [PERDAY-SURPLUS](../F-PERDAY-SURPLUS.md) R1, R2, R3

**Stand** B/R

**Prüfhinweis** [test_r4_prevented_export_reports_the_no_loads_counterfactual](../../tests/core/test_optimize.py#L3870)

**Anwendungsfälle** [UC-0019](#uc-0019)

**Primäre ADR** [ADR-034](#adr-034)

<a id="bm-plan-038"></a>
#### BM-PLAN-038 · Ladeziel vor optionalem Top-up

[Quelle](03-planung.md#bm-plan-038)

**Vertrag** Der BM muss gebuchte Zusatzlasten an die Hausbatterie-Füllgrenze binden.

**Abnahmekriterium** Kleiner Restbedarf wird bei bereits vollem Speicher und ausreichender PV gebucht, während ein Kandidat ohne Auffüllung abgewiesen wird.

**Quelle** [STRICT-SURPLUS](../F-STRICT-SURPLUS.md) R5, [PEAK-FILL](../F-PEAK-FILL.md) R1, R2, R3

**Stand** B/R

**Prüfhinweis** [test_at_max_topup_hysteresis_rejects_until_pv_refills](../../tests/core/test_optimize.py#L5097)

**Anwendungsfälle** [UC-0019](#uc-0019)

**Primäre ADR** [ADR-034](#adr-034)

<a id="bm-plan-039"></a>
#### BM-PLAN-039 · Keine tageübergreifende Tages-Vorentnahme

[Quelle](03-planung.md#bm-plan-039)

**Vertrag** Der BM muss Vorentnahme tagsüber auch bei schwach positiver PV nur durch den Export desselben lokalen Kalendertags begründen.

**Abnahmekriterium** Schwache positive PV zählt als Tag. Eine geeignete Vorentnahme vor Tagesanbruch bleibt nach den übrigen Freigaben möglich.

**Quelle** [STRICT-SURPLUS](../F-STRICT-SURPLUS.md) R6, [PREDRAIN-BLOCK](../F-PREDRAIN-BLOCK.md) R1

**Stand** B/R

**Prüfhinweis** [test_r6_suppresses_daylight_afternoon_crossday_below_strong_cutoff](../../tests/core/test_optimize.py#L4146)

**Anwendungsfälle** [UC-0020](#uc-0020)

**Primäre ADR** [ADR-033](#adr-033)

<a id="bm-plan-040"></a>
#### BM-PLAN-040 · Wirksame Lastpriorität

[Quelle](03-planung.md#bm-plan-040)

**Vertrag** Der BM muss alle konkurrierenden Buchungen in derselben wirksamen Lastreihenfolge bewerten.

**Abnahmekriterium** Bei knappem Überschuss erhält die höher priorisierte Last den Kandidaten zuerst und ausreichend Energie erlaubt parallele Lasten.

**Quelle** [LOAD-PRIORITY](../F-LOAD-PRIORITY.md) R3, R7, R8, [GATE-PARITY](../F-GATE-PARITY.md) Priorität, [PLANNER-HONESTY](../F-PLANNER-HONESTY.md) R7, R8, R9, [PREDRAIN-BLOCK](../F-PREDRAIN-BLOCK.md) R8, [RESCUE-EXPORT](../F-RESCUE-EXPORT.md) R3, [REQUIREMENTS](../REQUIREMENTS.md) D1

**Stand** B/R

**Prüfhinweis** [test_pass1_load_outer_config_order_priority_scarce_surplus](../../tests/core/test_optimize.py#L1456)

**Anwendungsfälle** [UC-0019](#uc-0019)

**Primäre ADR** [ADR-035](#adr-035)

<a id="bm-plan-041"></a>
#### BM-PLAN-041 · Direkter Export zuerst

[Quelle](03-planung.md#bm-plan-041)

**Vertrag** Der BM muss für energielimitierte Lasten im ersten Durchgang den frühesten geeigneten direkten Überschuss buchen.

**Abnahmekriterium** Ein unmittelbar exportierendes gültiges Fenster gewinnt vor einem späteren ebenfalls geeigneten Slot.

**Quelle** [RESCUE-EXPORT](../F-RESCUE-EXPORT.md) R1, [RESIDUAL-TOPUP](../F-RESIDUAL-TOPUP.md) R6, [PLANNER-HONESTY](../F-PLANNER-HONESTY.md) R7, R11

**Stand** B/R

**Prüfhinweis** [test_pass1_rescues_present_export_before_a_later_feasible_slot](../../tests/core/test_optimize.py#L1264)

**Anwendungsfälle** [UC-0019](#uc-0019)

**Primäre ADR** [ADR-035](#adr-035)

<a id="bm-plan-042"></a>
#### BM-PLAN-042 · Spätester gültiger Vorentnahmeslot

[Quelle](03-planung.md#bm-plan-042)

**Vertrag** Der BM muss im zweiten Durchgang den spätesten gültigen Kandidaten zuerst prüfen.

**Abnahmekriterium** Bei zwei physisch gleich zulässigen Slots erscheint die Restladung im späteren.

**Quelle** [RESCUE-EXPORT](../F-RESCUE-EXPORT.md) R2, R6, [RESIDUAL-TOPUP](../F-RESIDUAL-TOPUP.md) R3, R4

**Stand** B/R

**Prüfhinweis** [test_pass2_residual_books_latest_of_two_feasible_slots](../../tests/core/test_optimize.py#L1181)

**Anwendungsfälle** [UC-0019](#uc-0019)

**Primäre ADR** [ADR-035](#adr-035)

<a id="bm-plan-043"></a>
#### BM-PLAN-043 · Restbudget statt Scheinbuchung

[Quelle](03-planung.md#bm-plan-043)

**Vertrag** Der BM muss energielimitierte Lasten höchstens bis zum verfügbaren Restbedarf buchen.

**Abnahmekriterium** Eine gesättigte Last belegt weder im ersten noch zweiten Durchgang zusätzliche Energie.

**Quelle** [RESCUE-EXPORT](../F-RESCUE-EXPORT.md) R4, [RESIDUAL-TOPUP](../F-RESIDUAL-TOPUP.md) R5

**Stand** B/R

**Prüfhinweis** [test_saturated_energy_limited_load_offers_no_pass2_energy](../../tests/core/test_optimize.py#L4877)

**Anwendungsfälle** [UC-0019](#uc-0019)

**Primäre ADR** [ADR-035](#adr-035)

<a id="bm-plan-044"></a>
#### BM-PLAN-044 · Laufzeitquanten und Slotenergie

[Quelle](03-planung.md#bm-plan-044)

**Vertrag** Der BM muss in Teilstunden das größte zulässige Laufzeitquantum unter Leistungs-, Energie- und Mindestlaufzeitgrenze wählen.

**Abnahmekriterium** Ein vollständiger gültiger Slot bleibt erster Kandidat, sonst wird das größtmögliche gültige Quantum mit seiner exakten Leistung mal Dauer gebucht.

**Quelle** [SUBHOUR-ALLOCATION](../F-SUBHOUR-ALLOCATION.md) R1, R2, R3, R4, R5, R6, R11, R12, [RESIDUAL-TOPUP](../F-RESIDUAL-TOPUP.md) R1, R2, R11

**Stand** B/R

**Prüfhinweis** [test_quantised_hours_whole_slot_first_is_regression_anchor](../../tests/core/test_optimize.py#L880)

**Anwendungsfälle** [UC-0019](#uc-0019)

**Primäre ADR** [ADR-035](#adr-035)

<a id="bm-plan-045"></a>
#### BM-PLAN-045 · Kleine Gate-Restladung

[Quelle](03-planung.md#bm-plan-045)

**Vertrag** Der BM muss für einen gezielt stoppbaren Ladepfad einen letzten kürzeren Kandidaten ab 50 Wh nach denselben Schutzprüfungen zulassen.

**Abnahmekriterium** Ein kleinerer oder unzulässiger Kandidat bleibt ungebucht, zulässige Teilenergie erscheint als passende Restlaufzeit.

**Quelle** [GATE-TOPUP](../F-GATE-TOPUP.md) R1, R2, R3, R4, R5, R6, R7

**Stand** B/R

**Prüfhinweis** [test_gate_topup_stall_band_needs_an_already_running_physical_charge](../../tests/core/test_optimize.py#L1313) · [test_gate_topup_de_minimis_floor_books_nothing](../../tests/core/test_optimize.py#L1348) · [test_gate_topup_candidate_list_semantics](../../tests/core/test_optimize.py#L1361)

**Anwendungsfälle** [UC-0019](#uc-0019)

**Primäre ADR** [ADR-035](#adr-035)

<a id="bm-plan-046"></a>
#### BM-PLAN-046 · Tagesbezogener Vorentnahmeblock

[Quelle](03-planung.md#bm-plan-046)

**Vertrag** Der BM muss je Tag den ersten relevanten Überschusspeak nach PV-Profil zur Vorentnahmebegrenzung verwenden.

**Abnahmekriterium** Vor dem ersten geeigneten Peak wird höchstens der danach verbleibende Tagesüberschuss in einem zusammenhängenden möglichst späten Lauf absorbiert.

**Quelle** [PREDRAIN-BLOCK](../F-PREDRAIN-BLOCK.md) R1, R2, R3, R4, R5, R6

**Stand** B/R

**Prüfhinweis** [test_predrain_block_books_one_block_ending_at_todays_peak](../../tests/core/test_optimize.py#L2545) · [test_predrain_block_shorter_than_min_runtime_is_dropped](../../tests/core/test_optimize.py#L2830) · [test_two_export_windows_share_one_latest_block_before_the_first_peak](../../tests/core/test_predrain_proofs.py#L140)

**Anwendungsfälle** [UC-0020](#uc-0020)

**Primäre ADR** [ADR-036](#adr-036)

<a id="bm-plan-047"></a>
#### BM-PLAN-047 · Kürzung an eigener Buchung

[Quelle](03-planung.md#bm-plan-047)

**Vertrag** Der BM muss einen Vorentnahmeblock an einer bestehenden Buchung derselben Last nur in zulässiger Mindestlänge enden lassen.

**Abnahmekriterium** Eine eigene bestehende Buchung wird weder überschrieben noch doppelt bilanziert.

**Quelle** [PREDRAIN-BLOCK](../F-PREDRAIN-BLOCK.md) R9

**Stand** B/R

**Prüfhinweis** [test_pass2_candidate_overlapping_pass1_booking_is_dropped](../../tests/core/test_optimize.py#L4665) · [test_predrain_block_ends_at_own_pass1_booking](../../tests/core/test_optimize.py#L2930)

**Anwendungsfälle** [UC-0020](#uc-0020)

**Primäre ADR** [ADR-036](#adr-036)

<a id="bm-plan-048"></a>
#### BM-PLAN-048 · Wirkungsgrad der Vorentnahme

[Quelle](03-planung.md#bm-plan-048)

**Vertrag** Der BM muss den Wiederauffüllbedarf zeitverschobener Lasten anhand der verfügbaren AC-Batterie-AC-Wirkungsgrade berechnen.

**Abnahmekriterium** Die Rechnung verwendet den Faktor Hin- und Rückwandlung in `(1 − Toleranz) × Lastenergie × Wirkungsgrad`.

**Quelle** [NIGHT-RESCUE](../F-NIGHT-RESCUE.md) R1, R2, R12

**Stand** B/R

**Prüfhinweis** [test_predrain_block_detour_not_repaid_is_refused](../../tests/core/test_optimize.py#L2850) · [test_round_trip_efficiency_changes_the_actual_block_decision](../../tests/core/test_predrain_proofs.py#L66) · [test_storage_pass2_uses_round_trip_at_the_booking_boundary](../../tests/core/test_predrain_proofs.py#L99)

**Anwendungsfälle** [UC-0020](#uc-0020)

**Primäre ADR** [ADR-033](#adr-033)

<a id="bm-plan-049"></a>
#### BM-PLAN-049 · Begrenzter Schwellenvergleich

[Quelle](03-planung.md#bm-plan-049)

**Vertrag** Der BM muss den Schwellenvergleich am belegten Ende des relevanten Erholungsfensters begrenzen, mit mindestens sechs Slots.

**Abnahmekriterium** Die Grenze liegt beim ersten exportierenden Slot der gewählten Vollladephase, frühestens beim sechsten Slot. Für deren Energiemarge zählt die gesamte zusammenhängende Phase. Ohne belegte Begrenzung bleibt der volle Horizont erhalten. Lastbuchungen verwenden immer den vollen Horizont.

**Quelle** [NIGHT-RESCUE](../F-NIGHT-RESCUE.md) R4, R4a, R4b, R5, R6, R7, R10, R11

**Stand** B/R

**Prüfhinweis** [test_merge_probe_uses_whole_clip_episode_not_first_slot](../../tests/core/test_optimize.py#L3526) · [test_merge_bounded_threshold_ignores_post_clip_hoarding](../../tests/core/test_optimize.py#L3441) · [test_threshold_merge_bound_floor_and_absence](../../tests/core/test_optimize.py#L3606)

**Anwendungsfälle** [UC-0020](#uc-0020)

**Primäre ADR** [ADR-033](#adr-033)

<a id="bm-plan-050"></a>
#### BM-PLAN-050 · Erklärte Lastbuchungen

[Quelle](03-planung.md#bm-plan-050)

**Vertrag** Der BM muss jede geplante Lastbuchung beim auslösenden Durchgang mit einer zugeordneten Begründung ausweisen.

**Abnahmekriterium** Begründungs- und Buchungsvektor haben dieselbe Länge und dieselbe Reihenfolge.

**Quelle** [PLANNER-HONESTY](../F-PLANNER-HONESTY.md) R12, R13, R14, R15, [QUANTILE-BANDS](../F-QUANTILE-BANDS.md) R6

**Stand** B/R

**Prüfhinweis** [test_reasons_align_one_to_one_with_allocations](../../tests/core/test_optimize.py#L1497) · [test_pass2_preemptive_charging_when_sun_window_too_short](../../tests/core/test_optimize.py#L579)

**Anwendungsfälle** [UC-0019](#uc-0019)

**Primäre ADR** [ADR-035](#adr-035)

<a id="bm-plan-051"></a>
#### BM-PLAN-051 · Geplante Leistungsaufnahme

[Quelle](03-planung.md#bm-plan-051)

**Vertrag** Der BM muss gültig gelernte Leistung für die Lastbuchung verwenden und sonst auf die konfigurierte Leistung zurückfallen.

**Abnahmekriterium** Ein frischer Eintrag bleibt ohne Lernwert verwendbar und eine gültige gelernte Leistung erscheint im Lastsnapshot.

**Quelle** [PLANNER-HONESTY](../F-PLANNER-HONESTY.md) R1, R4, R6, [ROBUST-POWER](../F-ROBUST-POWER.md) Vertrag, [POWER-CALIBRATION](../F-POWER-CALIBRATION.md) Vertrag

**Stand** B/R

**Prüfhinweis** [test_planning_power_precedence_measured_learned_nominal](../../tests/core/test_optimize.py#L1397) · [test_planning_power_sensor_and_calibration_button_entities](../../tests/ha/test_load_switching.py#L3495)

**Anwendungsfälle** [UC-0019](#uc-0019)

**Primäre ADR** [ADR-037](#adr-037)

<a id="bm-plan-052"></a>
#### BM-PLAN-052 · Durchleitungsgrenze

[Quelle](03-planung.md#bm-plan-052)

**Vertrag** Der BM muss jede Allokationsphase auf die gleichzeitige Leistung hinter der gemeinsamen AC-Durchleitung begrenzen.

**Abnahmekriterium** Kürzere Laufzeit zieht die momentane Geräteleistung nicht künstlich unter die Pfadgrenze.

**Quelle** [REVIEW-HARDENING](../F-REVIEW-HARDENING.md) R10, [HOUSE-RECHARGE-STORAGE](../F-HOUSE-RECHARGE-STORAGE.md) Speicherziele

**Stand** B/R

**Prüfhinweis** [test_root_passthrough_caps_bound_simultaneous_power](../../tests/core/test_cascade.py#L1519) · [test_root_limit_includes_only_active_downstream_losses](../../tests/core/test_cascade.py#L2079) · [test_aux_passthrough_excludes_own_and_upstream_losses](../../tests/core/test_cascade.py#L2181)

**Anwendungsfälle** [UC-0019](#uc-0019)

**Primäre ADR** [ADR-032](#adr-032)

<a id="bm-plan-068"></a>
#### BM-PLAN-068 · Flatterprüfung des Vorentnahmeblocks

[Quelle](03-planung.md#bm-plan-068)

**Vertrag** Der BM muss einen geplanten Vorentnahmeblock erst bei der dafür erforderlichen Stabilität zur Ausführung freigeben.

**Abnahmekriterium** Ein kurzlebiger oder geänderter Block erhält vor erfüllter Stabilitätsprüfung keine Einschaltfreigabe.

**Quelle** [PREDRAIN-BLOCK](../F-PREDRAIN-BLOCK.md) R7

**Stand** B/R

**Prüfhinweis** [test_evidence_counts_resets_and_enforces_the_time_floor](../../tests/ha/test_predrain_block.py#L207) · [test_block_actuation_waits_for_stability](../../tests/ha/test_predrain_block.py#L87)

**Anwendungsfälle** [UC-0020](#uc-0020)

**Primäre ADR** [ADR-036](#adr-036)

<a id="bm-plan-069"></a>
#### BM-PLAN-069 · Kein energielimitierter Kandidat ohne PV

[Quelle](03-planung.md#bm-plan-069)

**Vertrag** Der BM muss energielimitierte Vorentnahme auf Zeitfenster mit positiver PV beschränken.

**Abnahmekriterium** Ein ansonsten zulässiger Nachtkandidat ohne PV bleibt ungebucht.

**Quelle** [PREDRAIN](../F-PREDRAIN.md) L5, [GATE-PARITY](../F-GATE-PARITY.md) L5, [REQUIREMENTS](../REQUIREMENTS.md) D1

**Stand** B/R

**Prüfhinweis** [test_gate_parity_daylight_rule_blocks_fb_night_predrain](../../tests/core/test_optimize.py#L2335)

**Anwendungsfälle** [UC-0020](#uc-0020)

**Primäre ADR** [ADR-033](#adr-033)

<a id="bm-plan-070"></a>
#### BM-PLAN-070 · Lastleistungswert nach Neustart

[Quelle](03-planung.md#bm-plan-070)

**Vertrag** Der BM muss den gültig gelernten Lastleistungswert persistieren.

**Abnahmekriterium** Nach Neustart liefert derselbe Lastschlüssel wieder die zuvor gelernte Leistung.

**Quelle** [PLANNER-HONESTY](../F-PLANNER-HONESTY.md) R3, [ROBUST-POWER](../F-ROBUST-POWER.md) Coordinator

**Stand** B/R

**Prüfhinweis** [test_learned_power_persists_and_prunes_vanished_loads](../../tests/ha/test_load_switching.py#L3648) · [test_planning_power_sensor_and_calibration_button_entities](../../tests/ha/test_load_switching.py#L3495)

**Anwendungsfälle** [UC-0019](#uc-0019)

**Primäre ADR** [ADR-037](#adr-037)

<a id="bm-plan-071"></a>
#### BM-PLAN-071 · Planungswert sichtbar

[Quelle](03-planung.md#bm-plan-071)

**Vertrag** Der BM muss die konfigurierte, gemessene und wirksame gelernte Planungsleistung in der Lastdiagnose unterscheidbar angeben.

**Abnahmekriterium** Nach Lernen und ohne Lernwert ist jeweils nachvollziehbar, welcher Wert in die Buchung einfließt.

**Quelle** [PLANNER-HONESTY](../F-PLANNER-HONESTY.md) R5, [ROBUST-POWER](../F-ROBUST-POWER.md) Coordinator

**Stand** B/R

**Prüfhinweis** [test_planning_power_sensor_and_calibration_button_entities](../../tests/ha/test_load_switching.py#L3495)

**Anwendungsfälle** [UC-0019](#uc-0019)

**Primäre ADR** [ADR-037](#adr-037)

<a id="bm-plan-072"></a>
#### BM-PLAN-072 · Wirkliche Mindestpausen

[Quelle](03-planung.md#bm-plan-072)

**Vertrag** Der BM muss planerische Startfreigaben an bestätigte Zeitstempel und die jeweilige Mindestpause binden.

**Abnahmekriterium** Ein Start vor einer bekannten Frist wird nicht in einem Planslot gebucht und bestehender bestätigter Lauf erhält keine neue Startpause.

**Quelle** [PLAN-TIMING](../F-PLAN-TIMING.md) Vertrag, [SEAMLESS-RUNS](../F-SEAMLESS-RUNS.md) Operator model of min_off

**Stand** B/R

**Prüfhinweis** [test_planning_does_not_spend_flicker_continuation_budget](../../tests/ha/test_planning_time.py#L58) · [test_aux_and_load_release_wait_until_second_autumn_hour](../../tests/core/test_cascade.py#L2206)

**Anwendungsfälle** [UC-0019](#uc-0019)

**Primäre ADR** [ADR-039](#adr-039)

<a id="bm-plan-074"></a>
#### BM-PLAN-074 · Intervallgenaue Gleichzeitigkeit

[Quelle](03-planung.md#bm-plan-074)

**Vertrag** Der BM muss zur Abnahme einer künftigen verfeinerten Planung echte Eingangsintervalle der PV und Laufzeiten auf identischer Zeitachse prüfen.

**Abnahmekriterium** 500 W konstante PV können eine halbstündige 1-kW-Last nicht allein wegen gleicher Stundenenergie ohne Netzbezug decken.

**Quelle** [SUBHOUR-ALLOCATION](../F-SUBHOUR-ALLOCATION.md) R4, [PLAN-TIMING](../F-PLAN-TIMING.md) Grenzen und Abnahme

**Stand** E/?

**Prüfhinweis** [test_half_hour_run_matches_minute_grid_and_protects_the_allocator](../../tests/core/test_planner_intervals.py#L236) · [test_pv_periods_follow_the_selected_publication_and_survive_replay](../../tests/core/test_planner_intervals.py#L273) · Referenzrechnung mit synthetischen Messpunkten. Reale Gerätekurve am Standort getrennt nachweisen. · [test_full_slot_respects_delivered_inverter_power](../../tests/core/test_planner_intervals.py#L549) · [test_storage_prefix_requires_concurrent_generation](../../tests/core/test_storage_recovery.py#L1315)

**Anwendungsfälle** [UC-0019](#uc-0019)

**Weitere Prüfungen** [GAP-0004](#gap-0004)

**Primäre ADR** [ADR-032](#adr-032)

<a id="bm-plan-053"></a>
#### BM-PLAN-053 · Einspeisung nach Lasten

[Quelle](03-planung.md#bm-plan-053)

**Vertrag** Der BM muss frühe Einspeisung erst nach vollständiger Buchung höher priorisierter Lasten aus verbleibendem Medianexport ableiten.

**Abnahmekriterium** Fehlender verbleibender Export verhindert die Buchung und vorhandener Export wird auf die Tageszielmenge begrenzt.

**Quelle** [FEEDIN](../F-FEEDIN.md) R1, R3, R15

**Stand** B/R

**Prüfhinweis** [test_feedin_needs_residual_export_after_loads](../../tests/core/test_optimize.py#L5189) · [test_feedin_books_residual_into_morning_surplus](../../tests/core/test_optimize.py#L5197)

**Anwendungsfälle** [UC-0021](#uc-0021)

**Primäre ADR** [ADR-038](#adr-038)

<a id="bm-plan-054"></a>
#### BM-PLAN-054 · PV-Durchleitung für frühen Export

[Quelle](03-planung.md#bm-plan-054)

**Vertrag** Der BM muss frühen Export nur aus belegtem PV-Überschuss nach Hauslast und tatsächlicher Netzteil-AC-Aufnahme bis zur zulässigen Rate und Frist buchen.

**Abnahmekriterium** PV, die ein Netzteil versorgt, erscheint nicht als steuerbarer früher Export, die Batterie entlädt dafür nicht.

**Quelle** [FEEDIN](../F-FEEDIN.md) R2, R4, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Schutzstopps

**Stand** B/R

**Prüfhinweis** [test_feedin_schedule_and_daily_energy_reserve_psu_ac_intake](../../tests/core/test_optimize.py#L5549)

**Anwendungsfälle** [UC-0021](#uc-0021)

**Primäre ADR** [ADR-038](#adr-038)

<a id="bm-plan-055"></a>
#### BM-PLAN-055 · SOC- und Stressbedingung der Einspeisung

[Quelle](03-planung.md#bm-plan-055)

**Vertrag** Der BM muss frühe Einspeisung am SOC-Floor sperren und die fertige Zeitreihe unter Stress erneut prüfen.

**Abnahmekriterium** Ein nur für den aktuellen Tag belegter Export ist zulässig, wenn Median- und Stresspfad die Versorgung und Speicherenergie bis Tagesende bestätigen.

**Quelle** [FEEDIN](../F-FEEDIN.md) R5, R6, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) PV-Prognosen

**Stand** B/R

**Prüfhinweis** [test_same_day_feedin_proof_only_when_nominal_and_stressed_paths_reunite](../../tests/core/test_optimize.py#L5440)

**Anwendungsfälle** [UC-0021](#uc-0021)

**Primäre ADR** [ADR-038](#adr-038)

<a id="bm-plan-056"></a>
#### BM-PLAN-056 · Projektion bekannter Ausführungsgrenzen

[Quelle](03-planung.md#bm-plan-056)

**Vertrag** Der BM muss bestätigte Restlaufzeiten und bekannte Ausführungsgrenzen in den gleichen Planzeitraum einrechnen.

**Abnahmekriterium** Split an bekannten Grenzen erhält die Stundenenergie und ausgeschlossene oder nicht versorgbare Last bleibt gesperrt.

**Quelle** [EXECUTION-PROJECTION](../F-EXECUTION-PROJECTION.md) Vertrag, [PLAN-TIMING](../F-PLAN-TIMING.md) Ausführung, [SEAMLESS-RUNS](../F-SEAMLESS-RUNS.md) Vertrag

**Stand** B/R

**Prüfhinweis** [test_known_end_and_stability_boundaries_preserve_hourly_energy](../../tests/core/test_execution_projection.py#L48)

**Anwendungsfälle** [UC-0021](#uc-0021)

**Primäre ADR** [ADR-039](#adr-039)

<a id="bm-plan-057"></a>
#### BM-PLAN-057 · Befristung trotz langer Berechnung

[Quelle](03-planung.md#bm-plan-057)

**Vertrag** Der BM muss vor Ablauf der weiterhin fünf Minuten gültigen Freigabe anhand der letzten Planungsdauer neu rechnen.

**Abnahmekriterium** Bei zu lang dauernder Berechnung bleibt die alte Freigabe abgelaufen.

**Quelle** [PLANNING-LATENCY](../F-PLANNING-LATENCY.md) Vertrag, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Rechenaufwand

**Stand** B/R

**Prüfhinweis** [test_budget_refresh_is_requested_before_expiry](../../tests/ha/test_live_ac_runtime.py#L400) · [test_reserve_age_limit_rejects_before_the_next_slot](../../tests/ha/test_plan_health.py#L1030) · [test_psu_only_plan_replans_before_expiry_using_worker_time](../../tests/ha/test_planning_time.py#L165) · [test_reserve_plan_finishing_at_expiry_is_never_published](../../tests/ha/test_planning_time.py#L319)

**Anwendungsfälle** [UC-0021](#uc-0021)

**Primäre ADR** [ADR-040](#adr-040)

<a id="bm-plan-058"></a>
#### BM-PLAN-058 · Gemeinsame zeitgebundene Gegenrechnung

[Quelle](03-planung.md#bm-plan-058)

**Vertrag** Der BM muss für normale Planung, Lastprüfung und Replay dieselbe unveränderliche Eingangs- und Quellenbasis verwenden.

**Abnahmekriterium** Legacy-Eingang bleibt lesbar und unveränderte Slotdaten sind trotz erweitertem Horizont wiederverwendbar.

**Quelle** [PLAN-REPLAY](../PLAN-REPLAY.md) Reproduzierbarkeit, [PLANNING-LATENCY](../F-PLANNING-LATENCY.md) Vertrag, [DC-PV-MARKET](../F-DC-PV-MARKET.md) R4

**Stand** B/R

**Prüfhinweis** [test_expanded_horizon_reuses_only_unchanged_slot_inputs](../../tests/core/test_planning_performance.py#L64)

**Anwendungsfälle** [UC-0021](#uc-0021)

**Primäre ADR** [ADR-019](#adr-019)

<a id="bm-plan-059"></a>
#### BM-PLAN-059 · Durchgehender zusammenhängender Lastlauf

[Quelle](03-planung.md#bm-plan-059)

**Vertrag** Der BM muss eine bestätigte Last über nahtlos anschließende zulässige Buchungsgrenzen hinweg als denselben Lauf führen.

**Abnahmekriterium** Genehmigte gleiche Last läuft über die Rastergrenze ohne Flanke, ihre Laufzeit läuft nur bis zur ersten echten Lücke.

**Quelle** [SEAMLESS-RUNS](../F-SEAMLESS-RUNS.md) Vertrag, [PLAN-TIMING](../F-PLAN-TIMING.md) Ausführung, [SUBHOUR-ALLOCATION](../F-SUBHOUR-ALLOCATION.md) R7, R8, R9, R10, R13, R14, [RESIDUAL-TOPUP](../F-RESIDUAL-TOPUP.md) R7, R8, R9

**Stand** B/R

**Prüfhinweis** [test_active_run_hours_sums_contiguous_block_from_slot0](../../tests/core/test_optimize.py#L1083) · [test_aux_dwell_uses_contiguous_instants_across_fold](../../tests/core/test_cascade.py#L2106) · [test_interrupted_aux_must_pay_new_start_and_dwell](../../tests/core/test_cascade.py#L2156)

**Anwendungsfälle** [UC-0021](#uc-0021)

**Primäre ADR** [ADR-039](#adr-039)

<a id="bm-plan-096"></a>
#### BM-PLAN-096 · Rückfall bei fehlendem Nachweis

[Quelle](03-planung.md#bm-plan-096)

**Vertrag** Der Planer muss die sichere Referenzbelegung erhalten, solange kein vollständig geprüfter besserer Tausch vorliegt.

**Abnahmekriterium** Ein preislich attraktiver, in der physischen Prüfung gescheiterter Tausch gelangt nicht in den ausgegebenen Plan.

**Quelle** Gemeinsame Marktverteilung, vollständiger physischer Nachweis

**Stand** B/R

**Prüfhinweis** [test_failed_balanced_physical_proof_never_publishes_an_unproved_allocation](../../tests/core/test_joint_variants.py#L393)

**Anwendungsfälle** [UC-0017](#uc-0017)

**Primäre ADR** [ADR-041](#adr-041)

<a id="bm-plan-097"></a>
#### BM-PLAN-097 · Budget für Variantenprüfungen

[Quelle](03-planung.md#bm-plan-097)

**Vertrag** Die gemeinsame Marktsuche muss die Zahl vollständiger nominaler und pessimistischer Simulationen zusammen auf 32 begrenzen.

**Abnahmekriterium** Bei erschöpftem Budget startet keine weitere Vollsimulation.

**Quelle** Gemeinsame Marktverteilung, begrenzte Suche

**Stand** B/R

**Prüfhinweis** [test_no_complete_proof_is_started_when_shared_budget_is_already_exhausted](../../tests/core/test_joint_variants.py#L369) und Inspektion des Grenzwerts im Quellvertrag.

**Anwendungsfälle** [UC-0017](#uc-0017)

**Primäre ADR** [ADR-041](#adr-041)

<a id="bm-plan-098"></a>
#### BM-PLAN-098 · Ungeprüfte Alternativen

[Quelle](03-planung.md#bm-plan-098)

**Vertrag** Der Marktbericht muss beim Erreichen einer Suchgrenze kenntlich machen, dass Alternativen ungeprüft blieben.

**Abnahmekriterium** Eine begrenzte Konstruktion, die keine bessere Belegung findet, meldet keine physische Unmöglichkeit.

**Quelle** Gemeinsame Marktverteilung, begrenzte Suche

**Stand** B/R

**Prüfhinweis** [test_local_construction_limit_never_claims_a_physical_impossibility](../../tests/core/test_joint_variants.py#L469)

**Anwendungsfälle** [UC-0017](#uc-0017)

**Primäre ADR** [ADR-041](#adr-041)

<a id="bm-plan-099"></a>
#### BM-PLAN-099 · Gemeinsame Spender

[Quelle](03-planung.md#bm-plan-099)

**Vertrag** Die Marktsuche muss einen zulässigen paarweisen Tausch berücksichtigen können, wenn zwei teure Empfänger nur gemeinsam mit den verfügbaren Spendern ausgeglichen werden können.

**Abnahmekriterium** Der Prüffall mit zwei einzeln nicht ausgleichbaren Empfängern findet den gemeinsamen zulässigen Vorschlag im Suchbudget.

**Quelle** Gemeinsame Marktverteilung, Korrektur 0.62.1

**Stand** B/R

**Prüfhinweis** [test_two_receivers_share_donors_when_neither_receiver_can_balance_alone](../../tests/core/test_joint_variants.py#L233)

**Anwendungsfälle** [UC-0017](#uc-0017)

**Primäre ADR** [ADR-041](#adr-041)

<a id="bm-plan-100"></a>
#### BM-PLAN-100 · Eingänge bis zur Freigabe prüfen

[Quelle](03-planung.md#bm-plan-100)

**Vertrag** Der BM muss einen Kandidaten verwerfen, wenn Zeit-, Preis-, PV- oder SOC-Evidenz seiner Aufnahme vor der Freigabe ungültig wird oder das wirksame Verbrauchsprofil wechselt.

**Abnahmekriterium** UTC-/Preisgrenze, Ausfall oder Änderung der Preisreihe, Wechsel zwischen Urlaub und Normalbetrieb, PV-Revision, SOC-Drift und Schwellenwechsel verwerfen den Kandidaten. Der direkte Folgeversuch nimmt aktuelle Eingaben auf. Nur dessen Aktivierung setzt den letzten gültigen Zeitstempel.

**Quelle** [F-080 A](../F-080.md#a--spezifikation-für-stabilität-und-leistung)

**Stand** B/80

**Prüfhinweis** [test_real_refresh_rejects_stale_input_and_immediately_recovers](../../tests/ha/test_plan_health.py#L111) · [test_reserve_age_limit_rejects_before_the_next_slot](../../tests/ha/test_plan_health.py#L1030) · [test_market_price_evidence_is_revalidated_before_plan_acceptance](../../tests/ha/test_plan_health.py#L1136) · [test_presence_or_profile_change_discards_inflight_plan](../../tests/ha/test_plan_health.py#L1197)

**Anwendungsfälle** [UC-0022](#uc-0022)

**Primäre ADR** [ADR-011](#adr-011)

<a id="bm-plan-101"></a>
#### BM-PLAN-101 · Serieller Folgeversuch und Entladen

[Quelle](03-planung.md#bm-plan-101)

**Vertrag** Ein behebbarer Eingangswechsel muss höchstens einen unmittelbaren Folgeversuch derselben Auslösergruppe auslösen. Entladen muss ihn beenden.

**Abnahmekriterium** Ein zweiter Eingangswechsel stoppt die Kette. Fehlender SOC und unerwartete Fehler erzeugen keine Wiederholungsschleife. Nach Entladen beginnt keine weitere Aufnahme.

**Quelle** [F-080 A](../F-080.md#a--spezifikation-für-stabilität-und-leistung)

**Stand** B/80

**Prüfhinweis** [test_second_discard_stops_and_independent_entity_remains_available](../../tests/ha/test_plan_health.py#L208) · [test_missing_soc_and_unexpected_failure_do_not_spin](../../tests/ha/test_plan_health.py#L261) · [test_unload_drains_retry_before_another_capture](../../tests/ha/test_plan_health.py#L338) · [test_successful_refresh_already_covers_queued_boundary](../../tests/ha/test_authority_guard_edges.py#L146) · [test_shutdown_inside_actuation_does_not_accept_plan_health](../../tests/ha/test_authority_guard_edges.py#L187) · [test_retry_already_covers_the_armed_sensor_debounce](../../tests/ha/test_authority_guard_edges.py#L211)

**Anwendungsfälle** [UC-0022](#uc-0022)

**Primäre ADR** [ADR-040](#adr-040)

<a id="bm-plan-102"></a>
#### BM-PLAN-102 · Äquivalenz bei Wiederverwendung

[Quelle](03-planung.md#bm-plan-102)

**Vertrag** Innerhalb einer Planung darf der BM identische physische Teilintervalle und Aggregationen wiederverwenden. Geltende Teilzeiten, Flüsse, Entscheidungen und Prüfbudgets bleiben erhalten.

**Abnahmekriterium** Treffer, veränderte Buchung, separater Planungslauf und beide UTC-Abschnitte der Herbststunde ergeben den unveränderten vollständigen Planpfad. Goldens und Replay prüfen den ausgegebenen Plan.

**Quelle** [F-080 A](../F-080.md#a--spezifikation-für-stabilität-und-leistung)

**Stand** B/80

**Prüfhinweis** [test_physics_hits_keep_every_probe_replay_and_new_worker_independent](../../tests/core/test_allocation_reuse.py#L36) · [test_partial_hour_aggregate_keeps_both_utc_intervals_on_dst_fold](../../tests/core/test_allocation_reuse.py#L159) · [test_joint_proof_budget_is_identical_with_and_without_flow_hits](../../tests/core/test_allocation_reuse.py#L199) · [test_golden_scenarios_unchanged](../../tests/core/test_golden_topology.py#L284) · [test_night_predrain_golden_unchanged](../../tests/core/test_golden_night_predrain.py#L122) · [test_recording_reproduces_complete_plan_and_detects_changed_inputs](../../tests/core/test_replay.py#L13)

**Anwendungsfälle** [UC-0022](#uc-0022)

**Primäre ADR** [ADR-042](#adr-042)

<a id="bm-plan-103"></a>
#### BM-PLAN-103 · Vergleichbare Planner-Messung

[Quelle](03-planung.md#bm-plan-103)

**Vertrag** Die lokale Planner-Messung muss Ergebnisidentität und Arbeitsanzahl ausweisen. CPU- und Wandzeit werden je Wiederholung erfasst, die Speicherspitze in einem eigenen Lauf.

**Abnahmekriterium** Der 64-Slot-Test prüft unveränderten Ergebnis-Hash, Arbeitszähler und Mediane. Eine Aufzeichnung mit vorgegebenem Kernpfad bleibt ein zulässiger Messeingang.

**Quelle** [F-080 A](../F-080.md#a--spezifikation-für-stabilität-und-leistung)

**Stand** B/80

**Prüfhinweis** [test_hourly_benchmark_keeps_work_and_physical_result_stable](../../tests/core/test_benchmark_planner.py#L30) · [test_benchmark_reads_ha_recording_with_explicit_core_and_no_memory_run](../../tests/core/test_benchmark_planner.py#L55)

**Anwendungsfälle** [UC-0022](#uc-0022)

**Primäre ADR** [ADR-042](#adr-042)

<a id="bm-plan-104"></a>
#### BM-PLAN-104 · Vorrang für einen wartenden HA-Grenzlauf

[Quelle](03-planung.md#bm-plan-104)

**Vertrag** Ein bereits wartender HA-Grenzlauf kann die unmittelbare Wiederholung einer verworfenen Aufnahme ersetzen.

**Abnahmekriterium** Die Verarbeitung bleibt seriell. Ein inzwischen bereitstehender Grenzlauf verarbeitet die aktuellen Eingaben. Auch wenn der Folgeversuch scheitert, entsteht keine dritte Aufnahme für dieselbe Grenze.

**Quelle** [F-080 A/B](../F-080.md#ab--ergänzung-nach-prüfung-der-schaltberechtigungen)

**Stand** B/80

**Prüfhinweis** [test_waiting_ha_boundary_refresh_supersedes_immediate_retry](../../tests/ha/test_plan_health.py#L741) · [test_rejected_retry_and_boundary_share_one_followup](../../tests/ha/test_authority_limits.py#L821)

**Anwendungsfälle** [UC-0022](#uc-0022)

**Primäre ADR** [ADR-040](#adr-040)

<a id="bm-plan-105"></a>
#### BM-PLAN-105 · Reale Auftragsgrenzen

[Quelle](03-planung.md#bm-plan-105)

**Vertrag** Die Netzladeplanung muss den Beginn einschließen und das Ende ausschließen.

**Abnahmekriterium** Zeitfenster können Mitternacht überschreiten und bleiben bei Zeitumstellung durch UTC-Intervalle eindeutig. Am Ende gibt es kein neues Ladeintervall.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_confirmed_target_and_elapsed_end_produce_no_offer](../../tests/core/test_grid_charge_plan.py#L62) · [test_fall_back_uses_each_occurrence_of_the_local_hour_once](../../tests/core/test_grid_charge_plan.py#L380) · [test_immediate_respects_inclusive_start_and_accounts_for_input_losses](../../tests/core/test_grid_charge_plan.py#L50) · [test_partial_second_rounding_does_not_make_the_target_unreachable](../../tests/core/test_grid_charge_plan.py#L356) · [test_finite_window_expires_at_its_exclusive_end](../../tests/ha/test_grid_charge.py#L512) · [test_immediate_and_explicit_orders_are_stored_as_utc_intervals](../../tests/ha/test_grid_inputs.py#L69)

**Anwendungsfälle** [UC-0068](#uc-0068)

**Primäre ADR** [ADR-115](#adr-115)

<a id="bm-plan-106"></a>
#### BM-PLAN-106 · Sofortbedarf mit Ladeverlusten

[Quelle](03-planung.md#bm-plan-106)

**Vertrag** Ein Sofortauftrag muss die erste geeignete Gelegenheit nutzen und die Verluste im Bedarf am Eingang berücksichtigen.

**Abnahmekriterium** 500 Wh Speicherbedarf mit 80 Prozent Wirkungsgrad ergeben 625 Wh am Eingang. Der frühestmögliche Abschnitt wird belegt.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_immediate_respects_inclusive_start_and_accounts_for_input_losses](../../tests/core/test_grid_charge_plan.py#L50)

**Anwendungsfälle** [UC-0068](#uc-0068)

**Primäre ADR** [ADR-115](#adr-115)

<a id="bm-plan-107"></a>
#### BM-PLAN-107 · Preiswahl im Zeitfenster

[Quelle](03-planung.md#bm-plan-107)

**Vertrag** Die optimierte Netzladung muss passende reale Preisabschnitte der gewählten Bezugspreisreihe nach Preis belegen.

**Abnahmekriterium** Günstigere geeignete Abschnitte haben Vorrang. Bei gleichem Preis gilt der frühere Abschnitt. Überlappende Preisintervalle sind ungültig. Ein Verbrauchswechsel innerhalb eines Tarifs darf bei unverändert nutzbarer Ladeleistung die günstigste zulässige Zeitwahl nicht verschlechtern.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_overlapping_prices_are_rejected](../../tests/core/test_grid_charge_plan.py#L349) · [test_price_optimization_uses_cheapest_real_segments_with_early_tie_break](../../tests/core/test_grid_charge_plan.py#L72) · [test_price_window_waits_for_selected_tariff_and_limit_releases_without_pv](../../tests/ha/test_grid_charge.py#L524) · [test_allocation_uses_selected_tariff_and_marks_unknown_or_unreachable_preview](../../tests/ha/test_grid_inputs.py#L198) · [test_house_load_profile_controls_price_selection_with_fallback_gaps](../../tests/core/test_grid_charge_plan.py#L157) · [test_redundant_forecast_edges_preserve_fixed_charger_price_selection](../../tests/core/test_grid_charge_plan.py#L236)

**Anwendungsfälle** [UC-0068](#uc-0068)

**Primäre ADR** [ADR-115](#adr-115)

<a id="bm-plan-108"></a>
#### BM-PLAN-108 · Frist bei Preislücken

[Quelle](03-planung.md#bm-plan-108)

**Vertrag** Fehlende Bezugspreise müssen unbekannt bleiben und dürfen die fristgerechte Ladung nicht verhindern.

**Abnahmekriterium** Der Plan belegt nötige Restzeit bei Preislücken spätestens zum erforderlichen Zeitpunkt. Sobald unbekannte Leistungskosten einfließen, bleibt die Kostenschätzung unbekannt.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_price_gaps_are_unknown_and_dispatch_by_remaining_time](../../tests/core/test_grid_charge_plan.py#L114)

**Anwendungsfälle** [UC-0068](#uc-0068)

**Primäre ADR** [ADR-115](#adr-115)

<a id="bm-plan-109"></a>
#### BM-PLAN-109 · Hausbedarf vor Zusatzladung

[Quelle](03-planung.md#bm-plan-109)

**Vertrag** Die Netzladeplanung muss je Zeitabschnitt den erwarteten AC-Hausverbrauch vor den Ladeaufträgen berücksichtigen. Für die Ausführung gilt zusätzlich die aktuell gemessene saldierte Hausgrenze.

**Abnahmekriterium** Eine Lastspitze ändert bei gleicher Verbrauchsprognose, Zeit und gleichem SOC weder spätere Ladeabschnitte noch Plankosten. Live zählt eigene gemessene Ladung genau einmal. Regelbare Ladung wird bei Engpässen reduziert, unteilbare Lasten warten. Nach Entlastung wird die offene Restladung im gültigen Zeitfenster erneut geprüft.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_house_headroom_is_required_for_an_indivisible_charger](../../tests/core/test_grid_charge_plan.py#L297) · [test_house_load_step_at_discharge_confirmation_prevents_gate_start](../../tests/ha/test_grid_charge.py#L2824) · [test_parallel_orders_reserve_house_headroom_after_a_real_load_step](../../tests/ha/test_grid_charge.py#L2541) · [test_headroom_counts_discharge_and_deducts_own_measured_loads_once](../../tests/ha/test_grid_inputs.py#L142) · [test_binary_single_charger_requires_full_device_capacity](../../tests/ha/test_grid_storage.py#L629) · [test_forecast_budget_reserves_parallel_charging_and_passthrough](../../tests/core/test_grid_charge_plan.py#L171) · [test_forecast_budget_still_applies_with_no_fallback_headroom](../../tests/core/test_grid_charge_plan.py#L290) · [test_house_load_pause_respects_restart_and_minimum_dwell](../../tests/core/test_grid_charge_plan.py#L256) · [test_house_load_profile_controls_price_selection_with_fallback_gaps](../../tests/core/test_grid_charge_plan.py#L157) · [test_house_load_without_import_limit_uses_legacy_headroom](../../tests/core/test_grid_charge_plan.py#L281) · [test_redundant_forecast_edges_preserve_fixed_charger_price_selection](../../tests/core/test_grid_charge_plan.py#L236) · [test_shared_route_output_reservations_follow_staggered_orders](../../tests/core/test_grid_charge_plan.py#L198) · [test_shared_route_outputs_are_counted_once_for_parallel_orders](../../tests/core/test_grid_charge_plan.py#L186) · [test_house_load_step_limits_execution_without_changing_forecast](../../tests/ha/test_grid_charge.py#L2581) · [test_live_dispatch_reserves_shared_cascade_outputs_once](../../tests/ha/test_grid_charge.py#L2681) · [test_live_headroom_keeps_deadline_priority_and_full_portable_power](../../tests/ha/test_grid_charge.py#L2648) · [test_allocation_uses_expected_load_and_configured_fallback](../../tests/ha/test_grid_inputs.py#L289) · [test_consumption_forecast_uses_only_valid_utc_ac_intervals](../../tests/ha/test_grid_inputs.py#L249) · [test_forecast_reserves_shared_cascade_outputs_once](../../tests/ha/test_grid_inputs.py#L406)

**Anwendungsfälle** [UC-0068](#uc-0068)

**Primäre ADR** [ADR-116](#adr-116)

<a id="bm-plan-110"></a>
#### BM-PLAN-110 · Parallelität und Reihenfolge

[Quelle](03-planung.md#bm-plan-110)

**Vertrag** Bestehen mehrere geeignete Aufträge, muss die Planung das freie Bezugsbudget in der Auftragsreihenfolge aufteilen.

**Abnahmekriterium** Frühere Fristen gehen vor. Bei gleicher Frist gehen Hauptspeicher und konfigurierte Lastreihenfolge vor. Regelbare Teilnehmer nutzen verbleibende Leistung parallel.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_deadline_then_input_priority_with_parallel_adjustable_charging](../../tests/core/test_grid_charge_plan.py#L125) · [test_parallel_orders_reserve_house_headroom_after_a_real_load_step](../../tests/ha/test_grid_charge.py#L2541) · [test_live_headroom_keeps_deadline_priority_and_full_portable_power](../../tests/ha/test_grid_charge.py#L2648)

**Anwendungsfälle** [UC-0068](#uc-0068)

**Primäre ADR** [ADR-116](#adr-116)

<a id="bm-plan-111"></a>
#### BM-PLAN-111 · Gerätezeiten im Zeitplan

[Quelle](03-planung.md#bm-plan-111)

**Vertrag** Der Plan muss Mindestlaufzeit und frühesten Wiederanlauf auch über Preisgrenzen berücksichtigen.

**Abnahmekriterium** Kurze unzulässige Restfenster bleiben frei. Passende benachbarte Preisabschnitte können einen zusammenhängenden Mindestlauf tragen.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_earliest_restart_and_minimum_rest_across_price_intervals](../../tests/core/test_grid_charge_plan.py#L369) · [test_indivisible_charger_skips_infeasible_minimum_on_time](../../tests/core/test_grid_charge_plan.py#L363) · [test_minimum_on_time_spans_real_price_boundaries](../../tests/core/test_grid_charge_plan.py#L304) · [test_price_selection_can_combine_two_separate_minimum_on_runs](../../tests/core/test_grid_charge_plan.py#L323) · [test_price_selection_extends_a_run_through_its_minimum_dwell](../../tests/core/test_grid_charge_plan.py#L312) · [test_price_selection_preserves_a_fractional_tail_with_two_legal_runs](../../tests/core/test_grid_charge_plan.py#L463) · [test_too_short_residual_headroom_keeps_the_lower_priority_charger_off](../../tests/core/test_grid_charge_plan.py#L340) · [test_storage_mapping_keeps_device_maximum_and_reserves_largest_demand](../../tests/ha/test_grid_inputs.py#L156) · [test_nonuniform_tariff_boundaries_keep_two_legal_zero_price_runs](../../tests/core/test_grid_charge_plan.py#L499) · [test_uniform_price_search_combines_cheapest_compatible_runs](../../tests/core/test_grid_charge_plan.py#L481) · [test_house_load_pause_respects_restart_and_minimum_dwell](../../tests/core/test_grid_charge_plan.py#L256)

**Anwendungsfälle** [UC-0068](#uc-0068)

**Primäre ADR** [ADR-116](#adr-116)

<a id="bm-plan-112"></a>
#### BM-PLAN-112 · Durchleitungsbedarf einplanen

[Quelle](03-planung.md#bm-plan-112)

**Vertrag** Zusatzbedarf einer Durchleitung ist als Leistungspflicht zu berücksichtigen.

**Abnahmekriterium** Jeder gemeinsame Ausgang zählt pro Zeitabschnitt einmal. Eine bereits in der Messung enthaltene Durchleitung bleibt Teil der aktuellen Hausbasis. Eine Buchung für B2 erzeugt ausschließlich dessen Ladebedarf.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_passthrough_reserves_power_without_creating_a_second_charge](../../tests/core/test_grid_charge_plan.py#L147) · [test_active_passthrough_stays_in_house_demand_without_a_second_booking](../../tests/ha/test_grid_inputs.py#L319) · [test_new_b2_path_reserves_b1_overhead_before_the_site_meter_sees_it](../../tests/ha/test_grid_inputs.py#L363) · [test_forecast_budget_reserves_parallel_charging_and_passthrough](../../tests/core/test_grid_charge_plan.py#L171) · [test_shared_route_output_reservations_follow_staggered_orders](../../tests/core/test_grid_charge_plan.py#L198) · [test_shared_route_outputs_are_counted_once_for_parallel_orders](../../tests/core/test_grid_charge_plan.py#L186) · [test_live_dispatch_reserves_shared_cascade_outputs_once](../../tests/ha/test_grid_charge.py#L2681) · [test_forecast_reserves_shared_cascade_outputs_once](../../tests/ha/test_grid_inputs.py#L406)

**Anwendungsfälle** [UC-0068](#uc-0068)

**Primäre ADR** [ADR-116](#adr-116)

### Energie, Schutz und Schalthoheit

<a id="bm-ener-321"></a>
#### BM-ENER-321 · Nachweise in beiden Automatikpfaden

[Quelle](04-energie.md#bm-ener-321)

**Vertrag** Der BM muss in beiden Richtungen eines automatischen 24-V-Quellenwechsels dieselben Nachweise für EIN, Überlappung und AUS verlangen, mit oder ohne koordinierte Invertersteuerung.

**Abnahmekriterium** In beiden Pfaden bleibt bei fehlendem Ziel-EIN die alte Quelle eingeschaltet. Erst nach belastbarem EIN startet die volle Überlappung, erst nach belastbarem AUS ist der Wechsel abgeschlossen. Die manuelle Schalthoheit und der bestehende Schutz bei Netzverlust gelten weiter.

**Quelle** Übergänge 24V-01, 24V-02, 24V-04, D1

**Stand** B/T

**Prüfhinweis** [test_real_rail_return_waits_for_current_reports_of_both_relays](../../tests/ha/test_energy_safety_proofs.py#L54) · [test_dc24_waits_for_qualified_knx_status](../../tests/ha/test_support_switching.py#L827) · [test_dc24_identical_on_report_preserves_only_unbroken_freshness](../../tests/ha/test_support_switching.py#L937) · [test_grid_freshness_remains_required_during_durable_rail_off](../../tests/ha/test_support_switching.py#L1616)

**Anwendungsfälle** [UC-0023](#uc-0023)

**Weitere Prüfungen** [GAP-0002](#gap-0002)

**Primäre ADR** [ADR-043](#adr-043)

<a id="bm-ener-001"></a>
#### BM-ENER-001 · Belastbare Zielbestätigung

[Quelle](04-energie.md#bm-ener-001)

**Vertrag** Der BM muss bei einem automatischen Quellenwechsel die bisherige Quelle eingeschaltet lassen, bis das tatsächliche EIN der Zielquelle für die aktuelle Umschaltung nach D2 belegt ist. Bestätigtes, weiterhin gültiges EIN darf verwendet werden, sofern kein offener oder unklarer AUS-Auftrag entgegensteht.

**Abnahmekriterium** In beiden Richtungen unterbleibt AUS bei ausstehendem Dienst, alleiniger Dienstquittung, angenommenem, wiederhergestelltem, unbekanntem, nicht verfügbarem oder altem EIN. Erst aktuelle, passende Bestätigung ermöglicht den nächsten Schritt.

**Quelle** Übergänge 24V-01, D2

**Stand** B/T

**Prüfhinweis** [test_real_rail_return_waits_for_current_reports_of_both_relays](../../tests/ha/test_energy_safety_proofs.py#L54) · [test_dc24_waits_for_qualified_knx_status](../../tests/ha/test_support_switching.py#L827) · [test_dc24_identical_on_report_preserves_only_unbroken_freshness](../../tests/ha/test_support_switching.py#L937) · [test_grid_freshness_remains_required_during_durable_rail_off](../../tests/ha/test_support_switching.py#L1616)

**Anwendungsfälle** [UC-0023](#uc-0023)

**Weitere Prüfungen** [GAP-0002](#gap-0002)

**Primäre ADR** [ADR-043](#adr-043)

<a id="bm-ener-002"></a>
#### BM-ENER-002 · Dauer der bestätigten Überlappung

[Quelle](04-energie.md#bm-ener-002)

**Vertrag** Der BM muss die volle konfigurierte Überlappung ab gültiger Zielbestätigung messen.

**Abnahmekriterium** Virtuelle Zeit zeigt keine Anrechnung vor Bestätigung.

**Quelle** Übergänge 24V-02

**Stand** B/T

**Prüfhinweis** [test_real_rail_return_waits_for_current_reports_of_both_relays](../../tests/ha/test_energy_safety_proofs.py#L54) · [test_dc24_waits_for_qualified_knx_status](../../tests/ha/test_support_switching.py#L827) · [test_dc24_identical_on_report_preserves_only_unbroken_freshness](../../tests/ha/test_support_switching.py#L937) · [test_grid_freshness_remains_required_during_durable_rail_off](../../tests/ha/test_support_switching.py#L1616)

**Anwendungsfälle** [UC-0023](#uc-0023)

**Primäre ADR** [ADR-043](#adr-043)

<a id="bm-ener-301"></a>
#### BM-ENER-301 · Freigabe vor AUS

[Quelle](04-energie.md#bm-ener-301)

**Vertrag** Der BM muss Zielbestätigung, Besitz, Freigabe und Überlappung unmittelbar vor AUS erneut prüfen.

**Abnahmekriterium** Der Verlust eines Kriteriums unmittelbar vor AUS verhindert den Auftrag.

**Quelle** Übergänge 24V-02, D1

**Stand** B/T

**Prüfhinweis** [test_real_rail_return_waits_for_current_reports_of_both_relays](../../tests/ha/test_energy_safety_proofs.py#L54) · [test_dc24_waits_for_qualified_knx_status](../../tests/ha/test_support_switching.py#L827) · [test_cold_parallel_revocation_requires_fresh_overlap](../../tests/ha/test_dc24_stability.py#L636) · [test_grid_return_during_overlap_respects_revoked_supply_plan](../../tests/ha/test_week_review_regressions.py#L181)

**Anwendungsfälle** [UC-0023](#uc-0023)

**Primäre ADR** [ADR-043](#adr-043)

<a id="bm-ener-302"></a>
#### BM-ENER-302 · Unterbrochene Überlappung

[Quelle](04-energie.md#bm-ener-302)

**Vertrag** Der BM muss nach einer unterbrochenen Überlappung ab erneuter gültiger Bestätigung die volle Dauer verlangen.

**Abnahmekriterium** Nach Verlust und Wiederkehr der Zielbestätigung oder Freigabe zählt die ganze Überlappung erneut.

**Quelle** Übergänge 24V-02, D1

**Stand** B/?

**Prüfhinweis** [test_real_rail_return_waits_for_current_reports_of_both_relays](../../tests/ha/test_energy_safety_proofs.py#L54) · [test_dc24_waits_for_qualified_knx_status](../../tests/ha/test_support_switching.py#L827) · [test_dc24_identical_on_report_preserves_only_unbroken_freshness](../../tests/ha/test_support_switching.py#L937) · [test_grid_freshness_remains_required_during_durable_rail_off](../../tests/ha/test_support_switching.py#L1616)

**Anwendungsfälle** [UC-0023](#uc-0023)

**Primäre ADR** [ADR-043](#adr-043)

<a id="bm-ener-003"></a>
#### BM-ENER-003 · Überholter Wechsel

[Quelle](04-energie.md#bm-ener-003)

**Vertrag** Der BM muss die Umschaltfreigabe bei geänderten Netz-, Plan-, Ziel- oder Moduszuständen neu bewerten.

**Abnahmekriterium** Netzausfall, Netzrückkehr, Planablauf, Ziel- und Moduswechsel entwerten die alte Freigabe. Eine frühere Rückmeldung gibt keinen überholten Folgeschritt frei.

**Quelle** Übergänge 24V-03

**Stand** E/?

**Prüfhinweis** [test_real_rail_return_waits_for_current_reports_of_both_relays](../../tests/ha/test_energy_safety_proofs.py#L54) · [test_cold_parallel_revocation_requires_fresh_overlap](../../tests/ha/test_dc24_stability.py#L636) · [test_grid_return_during_overlap_respects_revoked_supply_plan](../../tests/ha/test_week_review_regressions.py#L181)

**Anwendungsfälle** [UC-0023](#uc-0023)

**Primäre ADR** [ADR-043](#adr-043)

<a id="bm-ener-303"></a>
#### BM-ENER-303 · Unklares AUS

[Quelle](04-energie.md#bm-ener-303)

**Vertrag** Der BM muss bei unklarem Ausgang eines gesendeten AUS die bestätigte Ersatzquelle verfügbar halten, bis Zustand oder Schutz eine Fortsetzung erlauben.

**Abnahmekriterium** Ein Transportfehler oder eine verspätete AUS-Rückmeldung lässt die bestätigte Ersatzquelle eingeschaltet.

**Quelle** Übergänge 24V-03, Verträge

**Stand** B/R

**Prüfhinweis** Reserve: [test_late_psu24_off_cannot_authorize_dc_dc_shutdown](../../tests/ha/test_reserve_runtime.py#L476), [test_pending_dcdc_off_preserves_psu24_until_rail_is_confirmed](../../tests/ha/test_reserve_runtime.py#L517).

**Anwendungsfälle** [UC-0024](#uc-0024)

**Primäre ADR** [ADR-043](#adr-043)

<a id="bm-ener-322"></a>
#### BM-ENER-322 · Quellqualifizierter Kanalzustand

[Quelle](04-energie.md#bm-ener-322)

**Vertrag** Der BM muss EIN und AUS für jeden Schaltaktor anhand eines frischen, zum aktuellen Vorgang passenden und für den tatsächlichen Kanalzustand qualifizierten Istsignals bestätigen. Bei einem ungeeigneten Schaltkanal bleibt die Bestätigung bis zu einer geeigneten unabhängigen Rückmeldung für denselben Aktor aus.

**Abnahmekriterium** Auf einen Auftrag folgt zuerst ein identischer HA-Schalterzustand aus dem Befehl und danach die echte Kanalrückmeldung. Erst letztere darf für EIN die Überlappung beginnen oder für AUS beim Abschluss zählen. Eine Dienstquittung, ein Echo, eine Leistungsanzeige von `0 W`, `assumed_state` sowie alte, wiederhergestellte oder nicht zugeordnete Zustände genügen nicht. Eine gleichbleibende oder zyklische Rückmeldung zählt erst nach Prüfung von Herkunft, Frische und Vorgangsbezug.

**Quelle** Übergänge 24V-01 und 24V-04, D2

**Stand** B/T

**Prüfhinweis** [test_real_rail_return_waits_for_current_reports_of_both_relays](../../tests/ha/test_energy_safety_proofs.py#L54) · [test_dc24_waits_for_qualified_knx_status](../../tests/ha/test_support_switching.py#L827)

**Anwendungsfälle** [UC-0023](#uc-0023)

**Weitere Prüfungen** [GAP-0002](#gap-0002)

**Primäre ADR** [ADR-044](#adr-044)

<a id="bm-ener-324"></a>
#### BM-ENER-324 · Unerfülltes KNX-EIN

[Quelle](04-energie.md#bm-ener-324)

**Vertrag** Der BM muss im koordinierten Betrieb einen seit mindestens 30 Sekunden offenen EIN-Auftrag des KNX-DC/DC-Wandlers als unerfüllt markieren, wenn danach ein qualifiziertes AUS gemeldet wurde und dessen Meldung höchstens fünf Minuten alt ist.

**Abnahmekriterium** Das gemeldete AUS steht für die Istlage bereit. Der bisherige EIN-Auftrag bleibt im Auftragsbuch erhalten.

**Quelle** [Wiederaufnahme nach unbestätigtem KNX-EIN](../F-SAFE-TRANSITIONS.md#wiederaufnahme-nach-unbestätigtem-knx-ein)

**Stand** B/L

**Prüfhinweis** 0.72.1 · [test_knx_dcdc_reports_off_after_unconfirmed_on](../../tests/ha/test_support_switching.py#L1429)

**Anwendungsfälle** [UC-0024](#uc-0024)

**Primäre ADR** [ADR-044](#adr-044)

<a id="bm-ener-325"></a>
#### BM-ENER-325 · Erneutes EIN nach qualifiziertem AUS

[Quelle](04-energie.md#bm-ener-325)

**Vertrag** Der BM muss vor einem erneuten EIN des qualifiziert AUS gemeldeten DC/DC-Wandlers das Wiederholungsrisiko dauerhaft im Auftragsbuch sichern.

**Abnahmekriterium** Bei einer fehlgeschlagenen Buchung bleibt der neue Auftrag unversandt. Bei weiterhin gültiger Schutz- und Aktorfreigabe kann die neue EIN-Anforderung gesendet werden.

**Quelle** [Wiederaufnahme nach unbestätigtem KNX-EIN](../F-SAFE-TRANSITIONS.md#wiederaufnahme-nach-unbestätigtem-knx-ein)

**Stand** B/L

**Prüfhinweis** 0.72.1 · [test_knx_dcdc_reports_off_after_unconfirmed_on](../../tests/ha/test_support_switching.py#L1429) · [test_live_ess_retries_qualified_unmet_knx_converter_on](../../tests/ha/test_dc24_live_selection.py#L398)

**Anwendungsfälle** [UC-0024](#uc-0024)

**Primäre ADR** [ADR-044](#adr-044)

<a id="bm-ener-326"></a>
#### BM-ENER-326 · Manuelle Übergabe nach wiederholtem KNX-EIN

[Quelle](04-energie.md#bm-ener-326)

**Vertrag** Der BM muss die manuelle Übergabe nach einem erneuten KNX-EIN bis zu einem qualifizierten EIN-AUS-Wechsel durch den gemeinsamen automatischen Quellenwechsel auf derselben beobachteten KNX-Verbindung sperren.

**Abnahmekriterium** Nach AUS-Auftrag und beobachtetem Zustandswechsel darf die Übergabe fortfahren. Eine neue AUS-Meldung nach Neustart oder Verbindungsverlust klärt den physischen Zustand. Die Übergabe bleibt bis zu einem vollständigen Wechsel gesperrt.

**Quelle** [Wiederaufnahme nach unbestätigtem KNX-EIN](../F-SAFE-TRANSITIONS.md#wiederaufnahme-nach-unbestätigtem-knx-ein)

**Stand** B/L

**Prüfhinweis** 0.72.1 · [test_knx_dcdc_reports_off_after_unconfirmed_on](../../tests/ha/test_support_switching.py#L1429)

**Anwendungsfälle** [UC-0024](#uc-0024)

**Primäre ADR** [ADR-044](#adr-044)

<a id="bm-ener-004"></a>
#### BM-ENER-004 · Vollständiger Abschluss

[Quelle](04-energie.md#bm-ener-004)

**Vertrag** Der BM muss den Wechsel erst bei nach D2 bestätigtem EIN der Zielquelle und bestätigtem AUS der alten Quelle abschließen.

**Abnahmekriterium** Bei unklarem AUS bleibt der Wechsel offen. Erst mit dem gültigen AUS-Beleg bei fortbestehendem gültigem Ziel-EIN erscheint der Abschluss.

**Quelle** Übergänge 24V-04, D2, Verträge

**Stand** B/T

**Prüfhinweis** [test_real_rail_return_waits_for_current_reports_of_both_relays](../../tests/ha/test_energy_safety_proofs.py#L54) · [test_dc24_waits_for_qualified_knx_status](../../tests/ha/test_support_switching.py#L827) · [test_failed_return_cannot_release_inverter](../../tests/ha/test_coordinated_actuation.py#L153) · [test_return_removes_support_before_releasing_inverter](../../tests/ha/test_coordinated_actuation.py#L124)

**Anwendungsfälle** [UC-0023](#uc-0023)

**Weitere Prüfungen** [GAP-0002](#gap-0002)

**Primäre ADR** [ADR-043](#adr-043)

<a id="bm-ener-304"></a>
#### BM-ENER-304 · Ausstehender Schritt

[Quelle](04-energie.md#bm-ener-304)

**Vertrag** Der BM muss bei unklarer Rückmeldung den ausstehenden Schritt mit Grund anzeigen.

**Abnahmekriterium** Bei verzögertem AUS benennt die Diagnose den noch offenen Schritt und fehlenden Nachweis.

**Quelle** Übergänge 24V-04, Verträge

**Stand** E/?

**Prüfhinweis** [test_real_rail_return_waits_for_current_reports_of_both_relays](../../tests/ha/test_energy_safety_proofs.py#L54) · [test_cold_parallel_grid_plan_waits_for_new_overlap_and_delayed_off](../../tests/ha/test_dc24_stability.py#L438)

**Anwendungsfälle** [UC-0023](#uc-0023)

**Primäre ADR** [ADR-043](#adr-043)

<a id="bm-ener-305"></a>
#### BM-ENER-305 · Abhängige Inverterfreigabe

[Quelle](04-energie.md#bm-ener-305)

**Vertrag** Der BM muss automatische Schritte sperren, die eine abgeschlossene Umschaltung erfordern.

**Abnahmekriterium** Bei unbestätigtem AUS des automatisch geführten Netzteils bleibt die davon abhängige Inverterfreigabe aus.

**Quelle** Übergänge 24V-04, Verträge

**Stand** B/T

**Prüfhinweis** [test_real_rail_return_waits_for_current_reports_of_both_relays](../../tests/ha/test_energy_safety_proofs.py#L54) · [test_failed_return_cannot_release_inverter](../../tests/ha/test_coordinated_actuation.py#L153) · [test_return_removes_support_before_releasing_inverter](../../tests/ha/test_coordinated_actuation.py#L124)

**Anwendungsfälle** [UC-0023](#uc-0023)

**Primäre ADR** [ADR-043](#adr-043)

<a id="bm-ener-306"></a>
#### BM-ENER-306 · Bestätigte Entladesperre vor Netzteilstart

[Quelle](04-energie.md#bm-ener-306)

**Vertrag** Der BM muss die bei Schutzbedarf notwendige Entladesperre bestätigen, bevor er einen automatischen Netzteilstart anfordert.

**Abnahmekriterium** Kehrt das Netz bei niedrigem SOC während des Abschaltens zurück, geht die bestätigte Entladesperre dem Startauftrag voraus. Bei ausstehender Bestätigung bleibt der Start gesperrt.

**Quelle** Übergänge 24V-04, Verträge

**Stand** B/R

**Prüfhinweis** Reserve: [test_grid_return_checkpoints](../../tests/ha/test_reserve_runtime.py#L326), [test_grid_restore_pending_retries_without_breaking_rail](../../tests/ha/test_reserve_runtime.py#L438).

**Anwendungsfälle** [UC-0024](#uc-0024)

**Primäre ADR** [ADR-045](#adr-045)

<a id="bm-ener-315"></a>
#### BM-ENER-315 · DC/DC-Versorgung bei Netzausfall

[Quelle](04-energie.md#bm-ener-315)

**Vertrag** Der BM muss bei Netzverlust im automatisch geführten koordinierten 24-V-Pfad eine notwendige Wiederherstellung der DC/DC-Versorgung veranlassen, bevor er auf die Inverterrückmeldung wartet.

**Abnahmekriterium** Ist der DC/DC im automatischen Pfad ausgeschaltet und für den Rückfall erforderlich, wird sein Einschaltauftrag auch bei ausbleibender Inverterrückmeldung zuerst gesendet, sobald ein etwaiger eigener offener DC/DC-AUS-Auftrag geklärt ist (BM-ENER-303). Bei bestätigter manueller Übergabe des 24-V-Pfads unterbleibt der automatische DC/DC-Auftrag.

**Quelle** Übergänge 24V-04, Verträge, DC-Stützung R5

**Stand** B/R

**Prüfhinweis** Reserve: [test_grid_loss_restores_dc_before_waiting_for_dead_inverter](../../tests/ha/test_reserve_runtime.py#L142). Koord: [test_grid_loss_leaves_handed_over_actors_untouched](../../tests/ha/test_coordinated_actuation.py#L508).

**Anwendungsfälle** [UC-0024](#uc-0024)

**Primäre ADR** [ADR-045](#adr-045)

<a id="bm-ener-005"></a>
#### BM-ENER-005 · Manuell übernommene Aktoren

[Quelle](04-energie.md#bm-ener-005)

**Vertrag** Der BM muss die Bedienerhoheit für übernommene Aktoren während der Übernahme wahren.

**Abnahmekriterium** Bedieneränderungen führen zu keinem automatischen Gegenauftrag für den übernommenen Aktor.

**Quelle** Übergänge 24V-05

**Stand** B/R

**Prüfhinweis** [test_handover_and_restart_cannot_revive_interrupted_rail_overlap](../../tests/ha/test_energy_safety_proofs.py#L301) · [test_manual_handover_survives_restart](../../tests/ha/test_coordinated_actuation.py#L665) · [test_legacy_ownership_requires_matching_psu_binding](../../tests/ha/test_support_switching.py#L1988)

**Anwendungsfälle** [UC-0024](#uc-0024)

**Primäre ADR** [ADR-046](#adr-046)

<a id="bm-ener-307"></a>
#### BM-ENER-307 · Neubewertung nach Handbetrieb

[Quelle](04-energie.md#bm-ener-307)

**Vertrag** Der BM muss nach Rückgabe an die Automatik die aktuelle bestätigte Lage neu bewerten.

**Abnahmekriterium** Alte Überlappungszeit, alter Sollzustand und früherer Auftrag geben nach Rückgabe oder Neustart keinen automatischen Folgeschritt frei.

**Quelle** Übergänge 24V-05

**Stand** E/?

**Prüfhinweis** [test_handover_and_restart_cannot_revive_interrupted_rail_overlap](../../tests/ha/test_energy_safety_proofs.py#L301) · [test_manual_handover_survives_restart](../../tests/ha/test_coordinated_actuation.py#L665)

**Anwendungsfälle** [UC-0024](#uc-0024)

**Primäre ADR** [ADR-046](#adr-046)

<a id="bm-ener-327"></a>
#### BM-ENER-327 · Wirtschaftliche Mindestlaufzeit

[Quelle](04-energie.md#bm-ener-327)

**Vertrag** Eine weiterhin zulässige Quelle bleibt bis zum Ablauf ihrer wirtschaftlichen Mindestlaufzeit aktiv. Neuplanung startet die Frist nicht neu.

**Abnahmekriterium** Im Replay sperrt die Prüfung bei 1.799 s und bewertet bei 1.800 s das aktuelle Ziel neu. Ein fremder Schutzgrund verkürzt die Frist nicht.

**Quelle** [24 V](../F-DC24-LIVE-STABILITY.md#bm-ener-327)

**Stand** B/R

**Prüfhinweis** [test_continuous_window_boundaries_and_discontinuity](../../tests/ha/test_dc24_stability.py#L114) · [test_unrelated_global_48v_reason_cannot_bypass_dc24_gate](../../tests/ha/test_dc24_stability.py#L302)

**Anwendungsfälle** [UC-0025](#uc-0025)

**Primäre ADR** [ADR-104](#adr-104)

<a id="bm-ener-328"></a>
#### BM-ENER-328 · PV-Nachweis vor Wandlerbetrieb

[Quelle](04-energie.md#bm-ener-328)

**Vertrag** Ohne gekoppelten Zweigplan erfordert die PV-Rückkehr mindestens 100 W gemessene PV über das ganze Fenster. Mit Zweigplan gilt die gestufte Deckungsprüfung. Ein voller, aktuell gültiger Überschussnachweis darf bei AC-gekoppeltem ESS die knappe Solarprognose ersetzen. Die Auswahl vergleicht die Verluste am Lastpunkt und bevorzugt den Wandler bei reichlicher PV.

**Abnahmekriterium** Im einfachen Messfenster über 300 Sekunden bleiben bei 99 W PV die bisherigen Quellen aktiv. Bei 100 W und ausreichender Reserve schaltet der Wandler vor dem Netzteil-AUS ein. Im ESS bleibt bei kleinen Unterschieden die aktuelle Quelle aktiv. Größere Vorteile oder reichliche Solarenergie brauchen ein stabiles Fenster.

**Quelle** [24 V](../F-DC24-LIVE-STABILITY.md#bm-ener-328)

**Stand** B/R

**Prüfhinweis** [test_live_window_blocks_then_admits_the_planned_transfer](../../tests/ha/test_dc24_stability.py#L134) · [test_overlap_losing_live_pv_keeps_the_previous_source](../../tests/ha/test_dc24_stability.py#L168) · [test_five_minute_surplus_does_not_start_a_pv_transfer](../../tests/ha/test_pv_takeover.py#L284) · [test_stable_pv_replaces_the_two_sources_after_separate_windows](../../tests/ha/test_pv_takeover.py#L217) · [test_unplanned_rail_window_exact_power_thresholds](../../tests/ha/test_dc24_stability.py#L1396) · [test_alias_or_rebinding_invalidates_previously_learned_efficiency](../../tests/ha/test_dc24_efficiency.py#L298) · [test_comparable_historical_efficiency_caps_dcdc_and_expires](../../tests/ha/test_dc24_efficiency.py#L130) · [test_freshness_pair_skew_and_clock_reversal](../../tests/ha/test_dc24_efficiency.py#L268) · [test_implausible_pair_is_never_learned](../../tests/ha/test_dc24_efficiency.py#L289) · [test_invalid_meter_does_not_size_or_learn](../../tests/ha/test_dc24_efficiency.py#L256) · [test_legacy_and_configured_two_watt_threshold](../../tests/ha/test_dc24_efficiency.py#L105) · [test_measured_psu_output_preserves_plan_floor_and_dcdc_is_opt_in](../../tests/ha/test_dc24_efficiency.py#L88) · [test_overlap_and_previous_source_cannot_establish_load_point](../../tests/ha/test_dc24_efficiency.py#L194) · [test_psu_input_estimates_rail_and_compare_excludes_charger_standby](../../tests/ha/test_dc24_efficiency.py#L65) · [test_knx_witness_refresh_works_with_a_low_forecast](../../tests/ha/test_dc24_live_selection.py#L276) · [test_live_override_is_revoked_before_psu_off](../../tests/ha/test_dc24_live_selection.py#L165) · [test_low_solar_forecast_needs_fifty_watts_after_load_and_import](../../tests/ha/test_dc24_live_selection.py#L125) · [test_psu_efficiency_yields_only_to_proven_pv_priority](../../tests/ha/test_dc24_live_selection.py#L149) · [test_window_accepts_ten_minutes_but_requires_current_margin](../../tests/ha/test_dc24_live_selection.py#L207) · [test_live_ess_retries_qualified_unmet_knx_converter_on](../../tests/ha/test_dc24_live_selection.py#L398)

**Anwendungsfälle** [UC-0025](#uc-0025)

**Primäre ADR** [ADR-105](#adr-105)

**Ergänzende ADR** [ADR-099](#adr-099)

<a id="bm-ener-329"></a>
#### BM-ENER-329 · Reserve nach Wandlerübernahme

[Quelle](04-energie.md#bm-ener-329)

**Vertrag** Der Ladeüberschuss muss nach Abzug möglicher Netzladung und zusätzlicher Wandleraufnahme nichtnegativ bleiben. Bei voller Batterie darf der Zweigplan belegten nutzbaren Export berücksichtigen.

**Abnahmekriterium** 80 W reichen für 100 W Zusatzbedarf nicht aus. 180 W können ausreichen. Null Ladung allein belegt keinen Überschuss.

**Quelle** [24 V](../F-DC24-LIVE-STABILITY.md#bm-ener-329)

**Stand** B/R

**Prüfhinweis** [test_live_window_blocks_then_admits_the_planned_transfer](../../tests/ha/test_dc24_stability.py#L134) · [test_measurement_listener_observes_reports_and_unloads](../../tests/ha/test_dc24_stability.py#L234) · [test_full_battery_can_replace_24v_supply_on_verified_export](../../tests/ha/test_pv_takeover.py#L348) · [test_48v_switches_without_525w_margin_and_24v_includes_dcdc_losses](../../tests/ha/test_pv_takeover.py#L246) · [test_measured_psu_output_preserves_plan_floor_and_dcdc_is_opt_in](../../tests/ha/test_dc24_efficiency.py#L88) · [test_reserve_uses_efficiency_at_the_larger_plan_load](../../tests/ha/test_dc24_efficiency.py#L169) · [test_low_solar_forecast_needs_fifty_watts_after_load_and_import](../../tests/ha/test_dc24_live_selection.py#L125) · [test_larger_measured_rail_load_counts_against_takeover_margin](../../tests/ha/test_dc24_live_selection.py#L226) · [test_overlap_load_growth_below_plan_uses_measured_efficiency](../../tests/ha/test_dc24_live_selection.py#L237)

**Anwendungsfälle** [UC-0025](#uc-0025)

**Primäre ADR** [ADR-105](#adr-105)

**Ergänzende ADR** [ADR-099](#adr-099)

<a id="bm-ener-330"></a>
#### BM-ENER-330 · Entladung vor Reservehaltung

[Quelle](04-energie.md#bm-ener-330)

**Vertrag** Die prognosebedingte Reservehaltung über das Netzteil verlangt im einfachen Messfenster durchgehend mindestens 50 W Entladung. Bei gekoppelter Regelung gilt das Defizit gegenüber dem zulässigen Plan. Die gemessene Schienenlast darf die Leistungsgrenze des Zielnetzteils nicht überschreiten.

**Abnahmekriterium** Nach 300 Sekunden im einfachen Messfenster halten 49 W Entladung den Wandler aktiv. Bei 50 W schaltet das Netzteil vor dem Wandler-AUS ein. Eine zulässige Nachtentnahme ist kein Mehrbedarf.

**Quelle** [24 V](../F-DC24-LIVE-STABILITY.md#bm-ener-330)

**Stand** B/R

**Prüfhinweis** [test_live_window_blocks_then_admits_the_planned_transfer](../../tests/ha/test_dc24_stability.py#L134) · [test_night_plan_allows_expected_battery_discharge](../../tests/ha/test_pv_takeover.py#L385) · [test_night_discharge_above_the_plan_returns_24v_then_48v](../../tests/ha/test_pv_takeover.py#L429) · [test_unplanned_rail_window_exact_power_thresholds](../../tests/ha/test_dc24_stability.py#L1396) · [test_measured_converter_load_limits_psu_return](../../tests/ha/test_dc24_live_selection.py#L471) · [test_psu_return_rechecks_load_after_inverter_block](../../tests/ha/test_dc24_live_selection.py#L495)

**Anwendungsfälle** [UC-0025](#uc-0025)

**Primäre ADR** [ADR-105](#adr-105)

**Ergänzende ADR** [ADR-099](#adr-099)

<a id="bm-ener-331"></a>
#### BM-ENER-331 · Fehlende Live-Messung

[Quelle](04-energie.md#bm-ener-331)

**Vertrag** Ohne vollständigen Nachweis bleibt der bestätigte versorgungsfähige Pfad bei PV- und Reserveentscheidungen erhalten.

**Abnahmekriterium** 0 W bleibt ein Messwert. Wird die eingerichtete PV-Messung nach einem gültigen Fenster unverfügbar, bleibt die Quelle aktiv und die Diagnose meldet `missing_measurement`. Ein Marktauftrag ersetzt bei gekoppelten Netzteilen keinen erforderlichen PV-Nachweis.

**Quelle** [24 V](../F-DC24-LIVE-STABILITY.md#bm-ener-331)

**Stand** B/R

**Prüfhinweis** [test_only_qualified_power_enters_the_window](../../tests/ha/test_dc24_stability.py#L292) · [test_market_does_not_replace_pv_proof_for_both_power_supplies](../../tests/ha/test_dc24_stability.py#L312) · [test_missing_battery_reports_restart_the_precheck_window](../../tests/ha/test_pv_takeover.py#L698) · [test_unmetered_economic_request_survives_migration_but_not_signal_loss](../../tests/ha/test_dc24_stability.py#L1435)

**Anwendungsfälle** [UC-0025](#uc-0025)

**Primäre ADR** [ADR-105](#adr-105)

<a id="bm-ener-332"></a>
#### BM-ENER-332 · Schutzvorrang

[Quelle](04-energie.md#bm-ener-332)

**Vertrag** Netzverlust und Batterieschutz werden sofort unabhängig von wirtschaftlicher Laufzeit und Messfenster behandelt. Besitz, Auftrag, Bestätigung und Überlappung gelten weiter.

**Abnahmekriterium** Eine Sekunde nach Wechsel beginnt die Schutzfolge bei Netzausfall oder niedrigem SOC mit Netz auch ohne Live-PV.

**Quelle** [24 V](../F-DC24-LIVE-STABILITY.md#bm-ener-332)

**Stand** B/R

**Prüfhinweis** [test_protection_ignores_the_live_window_and_minimum_run](../../tests/ha/test_dc24_stability.py#L199)

**Anwendungsfälle** [UC-0025](#uc-0025)

**Primäre ADR** [ADR-106](#adr-106)

<a id="bm-ener-333"></a>
#### BM-ENER-333 · Altanlage ohne Messzuordnung

[Quelle](04-energie.md#bm-ener-333)

**Vertrag** Ohne Einrichtung der Stabilisierung bleibt das bisherige wirtschaftliche Verhalten erhalten. Fehlende Evidenz nach Einrichtung gibt keine Rückfallfreigabe.

**Abnahmekriterium** Ohne Messzuordnung bleibt die Folge Wandler-EIN vor Netzteil-AUS bei der Migration von Version 1 auf 2.5 unverändert. Ein späterer Ausfall der eingerichteten PV-Messung sperrt diesen wirtschaftlichen Wechsel.

**Quelle** [24 V](../F-DC24-LIVE-STABILITY.md#bm-ener-333)

**Stand** B/R

**Prüfhinweis** [test_unmetered_economic_request_survives_migration_but_not_signal_loss](../../tests/ha/test_dc24_stability.py#L1435)

**Anwendungsfälle** [UC-0025](#uc-0025)

**Primäre ADR** [ADR-106](#adr-106)

<a id="bm-ener-334"></a>
#### BM-ENER-334 · Ablehnungsgrund

[Quelle](04-energie.md#bm-ener-334)

**Vertrag** Bei einem verworfenen wirtschaftlichen Quellenziel zeigt die Diagnose den wirksamen Sperrgrund.

**Abnahmekriterium** Die Fälle unterscheiden Mindestlaufzeit, Fenster oder Leistungsreserve, fehlende Messung und Widerruf in der Überlappung.

**Quelle** [24 V](../F-DC24-LIVE-STABILITY.md#bm-ener-334)

**Stand** B/R

**Prüfhinweis** [test_market_does_not_replace_pv_proof_for_both_power_supplies](../../tests/ha/test_dc24_stability.py#L312) · [test_live_window_blocks_then_admits_the_planned_transfer](../../tests/ha/test_dc24_stability.py#L134) · [test_overlap_losing_live_pv_keeps_the_previous_source](../../tests/ha/test_dc24_stability.py#L168) · [test_invalidated_source_drops_current_conversion_diagnostics](../../tests/ha/test_dc24_live_selection.py#L540)

**Anwendungsfälle** [UC-0025](#uc-0025)

**Primäre ADR** [ADR-106](#adr-106)

<a id="bm-ener-335"></a>
#### BM-ENER-335 · Freigabe während der Überlappung

[Quelle](04-energie.md#bm-ener-335)

**Vertrag** Vor AUS gelten die aktuelle Übergangsevidenz und das gleiche Ziel. Nachgewiesene Wandleraufnahme wird nur einmal abgezogen. Ohne Zuordnung zählt der volle Abzug.

**Abnahmekriterium** PV-Verlust oder Messlücke sperren AUS. Die erwartete Entlastung nach Netzteil-EIN allein widerruft den vorangegangenen Entladenachweis nicht.

**Quelle** [24 V](../F-DC24-LIVE-STABILITY.md#bm-ener-335)

**Stand** B/R

**Prüfhinweis** [test_overlap_losing_live_pv_keeps_the_previous_source](../../tests/ha/test_dc24_stability.py#L168) · [test_overlap_freezes_an_unproven_reserve_release](../../tests/ha/test_dc24_stability.py#L1182) · [test_live_dropout_latches_for_the_inflight_plan](../../tests/ha/test_dc24_stability.py#L257) · [test_overlapping_reports_do_not_hide_a_temporary_margin_loss](../../tests/ha/test_dc24_stability.py#L1153) · [test_bound_pv_takeover_rechecks_same_psu_booking](../../tests/ha/test_dc24_live_selection.py#L314) · [test_overlap_load_growth_below_plan_uses_measured_efficiency](../../tests/ha/test_dc24_live_selection.py#L237)

**Anwendungsfälle** [UC-0025](#uc-0025)

**Primäre ADR** [ADR-107](#adr-107)

<a id="bm-ener-336"></a>
#### BM-ENER-336 · Restlaufzeit nach Neustart

[Quelle](04-energie.md#bm-ener-336)

**Vertrag** Eine gespeicherte Restlaufzeit gilt nur bei erneut bestätigter gleicher Bindung und Quellenstellung.

**Abnahmekriterium** Gleiche Stellung erhält die Frist. Eine andere belegte Stellung startet ihre eigene Frist. Die Live-Fenster beginnen neu.

**Quelle** [24 V](../F-DC24-LIVE-STABILITY.md#bm-ener-336)

**Stand** B/R

**Prüfhinweis** [test_reload_uses_original_deadline_after_matching_report](../../tests/ha/test_dc24_stability.py#L215)

**Anwendungsfälle** [UC-0025](#uc-0025)

**Primäre ADR** [ADR-104](#adr-104)

<a id="bm-ener-337"></a>
#### BM-ENER-337 · ESS-Ladepfad über AC-Out

[Quelle](04-energie.md#bm-ener-337)

**Vertrag** Im gewählten ESS-Modus verlangt die PV-Freigabe eine frische negative Leistung an AC-Out L1.

**Abnahmekriterium** AC-Out mit 0 W genügt trotz PV nicht.

**Quelle** [24 V](../F-DC24-LIVE-STABILITY.md#bm-ener-337)

**Stand** B/R

**Prüfhinweis** [test_ess_evidence_requires_a_solar_charge_path](../../tests/ha/test_dc24_stability.py#L1256)

**Anwendungsfälle** [UC-0026](#uc-0026)

**Primäre ADR** [ADR-108](#adr-108)

<a id="bm-ener-338"></a>
#### BM-ENER-338 · ESS-Bezug am MultiPlus

[Quelle](04-energie.md#bm-ener-338)

**Vertrag** Positiver AC-In L1 unterbricht die ESS-PV-Freigabe auch während der Überlappung.

**Abnahmekriterium** Schon positiver AC-In bei saldiert 0 W sperrt. Bei positivem AC-In nach Wandler-EIN bleibt das Netzteil eingeschaltet. Mit unverändert qualifiziertem Ladepfad darf es nach der Überlappung abschalten.

**Quelle** [24 V](../F-DC24-LIVE-STABILITY.md#bm-ener-338)

**Stand** B/R

**Prüfhinweis** [test_ess_evidence_requires_a_solar_charge_path](../../tests/ha/test_dc24_stability.py#L1256) · [test_ess_positive_ac_in_revokes_dc24_overlap](../../tests/ha/test_documented_contracts.py#L50)

**Anwendungsfälle** [UC-0026](#uc-0026)

**Primäre ADR** [ADR-108](#adr-108)

<a id="bm-ener-339"></a>
#### BM-ENER-339 · ESS-Netzsollwert

[Quelle](04-energie.md#bm-ener-339)

**Vertrag** Für die PV-Freigabe ist ein positiver ESS-Sollwert nur in Höhe des gültigen wirksamen Grundsollwerts ohne laufenden Netzladeauftrag zulässig. Eine positive Übersteuerung oder fehlende Evidenz sperrt weiter.

**Abnahmekriterium** Bei 20 W Grundsollwert sind 20 W zulässig, 21 W und jede positive Übersteuerung sperren. Der gemessene positive Bezug wird vollständig abgezogen. Ein fehlender Pflichtwert erlaubt keinen Rückfall.

**Quelle** [24 V](../F-DC24-LIVE-STABILITY.md#bm-ener-339)

**Stand** B/R

**Prüfhinweis** [test_ess_evidence_requires_a_solar_charge_path](../../tests/ha/test_dc24_stability.py#L1256) · [test_ess_explicit_but_incomplete_configuration_fails_closed](../../tests/ha/test_dc24_stability.py#L1285) · [test_exact_idle_target_and_full_import_bound](../../tests/ha/test_dc24_live_selection.py#L109) · [test_live_override_is_revoked_before_psu_off](../../tests/ha/test_dc24_live_selection.py#L165) · [test_missing_ess_sample_discards_the_earlier_window](../../tests/ha/test_dc24_live_selection.py#L193) · [test_bound_pv_takeover_rechecks_same_psu_booking](../../tests/ha/test_dc24_live_selection.py#L314)

**Anwendungsfälle** [UC-0026](#uc-0026)

**Primäre ADR** [ADR-108](#adr-108)

<a id="bm-ener-340"></a>
#### BM-ENER-340 · ESS-Nachweis für 48-V-AUS

[Quelle](04-energie.md#bm-ener-340)

**Vertrag** Vor dem Wandlerwechsel verlangt die ESS-Prüfung bei konfiguriertem 48-V-Netzteil ein qualifiziertes unabhängiges AUS. Die Gültigkeit muss die Überlappung abdecken.

**Abnahmekriterium** Alte oder widersprechende Meldungen sperren. Bei KNX gelten nur Statusadresse und passender Absender. Eine Abfrage allein genügt nicht.

**Quelle** [24 V](../F-DC24-LIVE-STABILITY.md#bm-ener-340)

**Stand** B/R

**Prüfhinweis** [test_ess_independent_48v_witness_must_follow_actor_and_command](../../tests/ha/test_dc24_stability.py#L1310) · [test_ess_knx_true_off_qualifies_and_on_revokes_inflight_admission](../../tests/ha/test_dc24_stability.py#L1342) · [test_ess_reads_knx_witness_before_expiry_and_checks_the_sender](../../tests/ha/test_pv_takeover.py#L1231) · [test_ess_24v_requires_a_full_window_after_48v_confirmation](../../tests/ha/test_pv_takeover.py#L1201) · [test_knx_witness_refresh_works_with_a_low_forecast](../../tests/ha/test_dc24_live_selection.py#L276)

**Anwendungsfälle** [UC-0026](#uc-0026)

**Primäre ADR** [ADR-109](#adr-109)

**Ergänzende ADR** [ADR-099](#adr-099)

<a id="bm-ener-341"></a>
#### BM-ENER-341 · ESS-Bilanzschranke

[Quelle](04-energie.md#bm-ener-341)

**Vertrag** Bei belegtem ESS-Ladepfad mindert der positive saldierte Netzbezug die verfügbare Ladeleistung.

**Abnahmekriterium** 260 W Ladung abzüglich 9 W Bezug und 100 W Wandlerbedarf ergeben 151 W Reserve. Im Gegenlauf sind insgesamt 251 W Wandlerbedarf zulässig. 252 W führen zur Sperre mit `battery_margin`.

**Quelle** [24 V](../F-DC24-LIVE-STABILITY.md#bm-ener-341)

**Stand** B/R

**Prüfhinweis** [test_ess_evidence_requires_a_solar_charge_path](../../tests/ha/test_dc24_stability.py#L1256) · [test_ess_import_reduces_effective_converter_headroom](../../tests/ha/test_dc24_stability.py#L1419) · [test_exact_idle_target_and_full_import_bound](../../tests/ha/test_dc24_live_selection.py#L109)

**Anwendungsfälle** [UC-0026](#uc-0026)

**Primäre ADR** [ADR-108](#adr-108)

<a id="bm-ener-342"></a>
#### BM-ENER-342 · ESS nur nach ausdrücklicher Wahl

[Quelle](04-energie.md#bm-ener-342)

**Vertrag** Ohne ESS-Wahl bleibt die bisherige qualifizierte Netzbilanz gültig. Im gewählten ESS-Modus darf ein fehlender Nachweis diese Regel nicht ersatzweise aktivieren.

**Abnahmekriterium** Eine unvollständige ESS-Zuordnung verweigert den wirtschaftlichen Wechsel. Schutz bleibt möglich.

**Quelle** [24 V](../F-DC24-LIVE-STABILITY.md#bm-ener-342)

**Stand** B/R

**Prüfhinweis** [test_ess_explicit_but_incomplete_configuration_fails_closed](../../tests/ha/test_dc24_stability.py#L1285) · [test_victron_target_units_and_ess_topology_without_alternate_psu](../../tests/ha/test_dc24_stability.py#L1266) · [test_live_window_blocks_then_admits_the_planned_transfer](../../tests/ha/test_dc24_stability.py#L134)

**Anwendungsfälle** [UC-0026](#uc-0026)

**Primäre ADR** [ADR-108](#adr-108)

<a id="bm-ener-343"></a>
#### BM-ENER-343 · Positive AC-Aufnahme beim ESS-Laden

[Quelle](04-energie.md#bm-ener-343)

**Vertrag** Für den Ladepfad muss AC-In minus AC-Out positiv sein. Der gesonderte Exportnachweis bei voller Batterie ist kein Ladebeleg.

**Abnahmekriterium** AC-In von −250 W und AC-Out von −150 W genügen trotz positiver Batterieleistung nicht.

**Quelle** [24 V](../F-DC24-LIVE-STABILITY.md#bm-ener-343)

**Stand** B/R

**Prüfhinweis** [test_ess_evidence_requires_a_solar_charge_path](../../tests/ha/test_dc24_stability.py#L1256)

**Anwendungsfälle** [UC-0026](#uc-0026)

**Primäre ADR** [ADR-108](#adr-108)

**Ergänzende ADR** [ADR-099](#adr-099)

<a id="bm-ener-344"></a>
#### BM-ENER-344 · Wiederanlauf aus Parallelbetrieb

[Quelle](04-energie.md#bm-ener-344)

**Vertrag** Bei zwei bestätigt aktiven Quellen ohne bekannten früheren Einzelpfad darf nur ein aktueller ausdrücklicher Netzversorgungsplan bei verfügbarem Netz, verifizierter Umschaltung und durchgehend bestätigter Invertersperre den Wandler nach neuer voller Überlappung abschalten.

**Abnahmekriterium** Unklare Rückmeldung, fehlende Schalthoheit, Gegenauftrag oder Widerruf sperren. Ein ungesendeter widerrufener Auftrag wird dauerhaft storniert. Ein möglicherweise versandter bleibt bis zur Rückmeldung offen. Erst bestätigtes Wandler-AUS beginnt die exklusive Netzphase.

**Quelle** [24 V](../F-DC24-LIVE-STABILITY.md#wiederanlauf-mit-zwei-bestätigten-quellen-bm-ener-344)

**Stand** B/R

**Prüfhinweis** [test_cold_parallel_grid_plan_waits_for_new_overlap_and_delayed_off](../../tests/ha/test_dc24_stability.py#L438) · [test_cold_parallel_declines_unproven_grid_transfer](../../tests/ha/test_dc24_stability.py#L541) · [test_cold_parallel_overlap_does_not_start_with_unqualified_block](../../tests/ha/test_dc24_stability.py#L590) · [test_cold_parallel_revocation_requires_fresh_overlap](../../tests/ha/test_dc24_stability.py#L636) · [test_cold_parallel_restore_does_not_replace_revoked_protection](../../tests/ha/test_dc24_stability.py#L751) · [test_cold_parallel_grid_return_cannot_reuse_initial_psu_on](../../tests/ha/test_dc24_stability.py#L801) · [test_cold_parallel_restart_recovers_only_a_cancelled_booking](../../tests/ha/test_dc24_stability.py#L851) · [test_cold_parallel_reload_cancels_only_undispatched_off](../../tests/ha/test_dc24_stability.py#L930) · [test_cold_parallel_booking_cannot_dispatch_a_released_load_actor](../../tests/ha/test_dc24_stability.py#L1024) · [test_cold_parallel_booking_rejects_unprocessed_block_edges](../../tests/ha/test_dc24_stability.py#L1061) · [test_cold_parallel_confirmed_off_records_the_exclusive_source](../../tests/ha/test_dc24_stability.py#L1108)

**Anwendungsfälle** [UC-0027](#uc-0027)

**Primäre ADR** [ADR-110](#adr-110)

<a id="bm-ener-006"></a>
#### BM-ENER-006 · Vorrang der Null

[Quelle](04-energie.md#bm-ener-006)

**Vertrag** Der BM muss einen wirksamen Stoppgrund vor einer automatischen Exportanforderung behandeln, auch ohne erfolgreichen neuen Plan.

**Abnahmekriterium** SOC-Untergrenze, fehlende oder alte Daten und deaktivierte Automatik setzen unabhängig voneinander das Nullziel durch. Bestehende Schutzschwellen behalten ihre Auslöser.

**Quelle** Übergänge NULL-01, Einspeisung R7–R9, R12

**Stand** B/T

**Prüfhinweis** [test_active_export_stops_when_new_booking_loses_soc_and_runtime_permission](../../tests/ha/test_feedin.py#L1974) · [test_short_soc_stop_withdraws_inflight_export](../../tests/ha/test_feedin.py#L1316)

**Anwendungsfälle** [UC-0028](#uc-0028)

**Primäre ADR** [ADR-047](#adr-047)

<a id="bm-ener-007"></a>
#### BM-ENER-007 · Widerruf vor Versand

[Quelle](04-energie.md#bm-ener-007)

**Vertrag** Der BM muss einen gebuchten Exportauftrag bei einem Schutzstopp vor dem Versand verwerfen.

**Abnahmekriterium** Schutz vor Versand verhindert das Schreiben von `−500 W`. Ein zuvor bereits eigener aktiver Export wird durch den Stopp auf `0 W` zurückgeführt.

**Quelle** Übergänge NULL-02, Einspeisung R12

**Stand** B/T

**Prüfhinweis** [test_active_export_stops_when_new_booking_loses_soc_and_runtime_permission](../../tests/ha/test_feedin.py#L1974) · [test_short_soc_stop_withdraws_inflight_export](../../tests/ha/test_feedin.py#L1316) · [test_stop_during_durable_booking_keeps_existing_zero](../../tests/ha/test_feedin.py#L1433)

**Anwendungsfälle** [UC-0028](#uc-0028)

**Primäre ADR** [ADR-047](#adr-047)

<a id="bm-ener-308"></a>
#### BM-ENER-308 · Nullkorrektur nach Versand

[Quelle](04-energie.md#bm-ener-308)

**Vertrag** Der BM muss nach Versand eines überholten Exportauftrags baldmöglichst auf `0 W` korrigieren.

**Abnahmekriterium** Schutz nach Versand erzeugt ohne wirtschaftliche Wartefrist eine Nullkorrektur, auch nach verspäteter Quittung oder Dienstfehler.

**Quelle** Übergänge NULL-02, D3

**Stand** B/T

**Prüfhinweis** [test_active_export_stops_when_new_booking_loses_soc_and_runtime_permission](../../tests/ha/test_feedin.py#L1974) · [test_short_soc_stop_withdraws_inflight_export](../../tests/ha/test_feedin.py#L1316)

**Anwendungsfälle** [UC-0028](#uc-0028)

**Primäre ADR** [ADR-047](#adr-047)

<a id="bm-ener-309"></a>
#### BM-ENER-309 · Neue Freigabe erst nach geordneter Null

[Quelle](04-energie.md#bm-ener-309)

**Vertrag** Der BM muss nach jedem wirksamen Schutzstopp eine erneute automatische Exportfreigabe von geordneter bestätigter Null am richtigen, weiterhin vom BM geführten Sollwerthelfer, dem Wegfall aller Schutzgründe und einer neuen gültigen Freigabeprüfung abhängig machen.

**Abnahmekriterium** Auch nach kurzem Schutzimpuls bleibt der alte Auftrag entwertet. Eine alte oder neue Freigabe vor Abschluss eines überholten Schreibauftrags oder vor dem Nullnachweis bleibt unwirksam. Erst danach kann eine erneut geprüfte, gültige Freigabe den nächsten Exportauftrag erlauben.

**Quelle** Übergänge NULL-02 bis NULL-04, D3

**Stand** B/?

**Prüfhinweis** [test_active_export_stops_when_new_booking_loses_soc_and_runtime_permission](../../tests/ha/test_feedin.py#L1974) · [test_short_soc_stop_withdraws_inflight_export](../../tests/ha/test_feedin.py#L1316) · [test_ordered_stop_after_old_export_feedback](../../tests/ha/test_ordered_export_stop.py#L20)

**Anwendungsfälle** [UC-0028](#uc-0028)

**Weitere Prüfungen** [GAP-0005](#gap-0005)

**Primäre ADR** [ADR-047](#adr-047)

<a id="bm-ener-008"></a>
#### BM-ENER-008 · Bestätigung des Nullziels

[Quelle](04-energie.md#bm-ener-008)

**Vertrag** Der BM muss den Stopp erst mit bestätigten `0 W` am richtigen und weiterhin von ihm geführten Sollwerthelfer abschließen, sobald die Befehlsreihenfolge geklärt ist und keine überholten eigenen Schreibaufträge mehr offen sind.

**Abnahmekriterium** Ein zwischenzeitliches `0 W`, eine Dienstquittung, ein Echo, eine alte Meldung oder die Null des Ersatzhelfers schließt den Stopp nicht ab. Erst der bestätigte Wert am betroffenen Helfer nach Klärung der alten Aufträge erfüllt den Nullnachweis.

**Quelle** Übergänge NULL-03, D3

**Stand** B/?

**Prüfhinweis** [test_unavailable_old_helper_retains_zero_obligation_through_reload_with_replacement](../../tests/ha/test_feedin.py#L2078) · [test_pending_export_stop_identifies_reason_until_real_zero](../../tests/ha/test_feedin.py#L2031) · [test_late_contextless_confirmation_requires_unambiguous_export_order](../../tests/ha/test_feedin.py#L2373) · [test_short_soc_stop_withdraws_inflight_export](../../tests/ha/test_feedin.py#L1316) · [test_ordered_stop_after_old_export_feedback](../../tests/ha/test_ordered_export_stop.py#L20)

**Anwendungsfälle** [UC-0028](#uc-0028)

**Weitere Prüfungen** [GAP-0005](#gap-0005)

**Primäre ADR** [ADR-047](#adr-047)

<a id="bm-ener-310"></a>
#### BM-ENER-310 · Späte Wirkung eines alten Exportauftrags

[Quelle](04-energie.md#bm-ener-310)

**Vertrag** Der BM muss den früheren Nullabschluss als ungültig behandeln, wenn ein überholter eigener Exportauftrag tatsächlich wieder wirksam wird oder seine Befehlsreihenfolge erneut unklar ist. Vor einer erneuten Freigabe ist am weiterhin vom BM geführten Helfer erneut geordnete Null erforderlich. Eine zwischenzeitliche Freigabe gilt ausschließlich für ihren eigenen Auftrag.

**Abnahmekriterium** Nach bestätigter Null und neuem Exportauftrag wird der alte Wert erneut wirksam oder sein Ausgang unklar. In beiden Fällen bleibt eine erneute Freigabe bis zur bestätigten geordneten Null gesperrt. Eine rein historische Meldung bei nachweislich unverändertem und gültigem neuem Sollwert löst keinen Schreibauftrag aus.

**Quelle** Übergänge NULL-03, D3

**Stand** B/?

**Prüfhinweis** [test_old_current_export_reopens_stop_but_historical_event_does_not](../../tests/ha/test_feedin.py#L1366) · [test_contextless_same_export_leaves_order_unconfirmed](../../tests/ha/test_feedin.py#L1469) · [test_ordered_stop_after_old_export_feedback](../../tests/ha/test_ordered_export_stop.py#L20)

**Anwendungsfälle** [UC-0028](#uc-0028)

**Weitere Prüfungen** [GAP-0005](#gap-0005)

**Primäre ADR** [ADR-047](#adr-047)

<a id="bm-ener-009"></a>
#### BM-ENER-009 · Gleichzeitige Schutzgründe

[Quelle](04-energie.md#bm-ener-009)

**Vertrag** Der BM muss die erneute Exportfreigabe sperren, bis sämtliche wirksamen Schutzgründe entfallen sind.

**Abnahmekriterium** Zwei überlappende Gründe halten den Export nach Wegfall des ersten gesperrt. Der Wegfall aller Gründe ersetzt den Nullnachweis und die neue Freigabe nicht.

**Quelle** Übergänge NULL-04, D3, Einspeisung

**Stand** B/?

**Prüfhinweis** [test_unavailable_old_helper_retains_zero_obligation_through_reload_with_replacement](../../tests/ha/test_feedin.py#L2078) · [test_pending_export_stop_identifies_reason_until_real_zero](../../tests/ha/test_feedin.py#L2031) · [test_data_loss_forces_setpoint_to_zero_exactly_once](../../tests/ha/test_feedin.py#L917) · [test_stop_during_durable_booking_keeps_existing_zero](../../tests/ha/test_feedin.py#L1433) · [test_active_export_stops_when_new_booking_loses_soc_and_runtime_permission](../../tests/ha/test_feedin.py#L1974)

**Anwendungsfälle** [UC-0028](#uc-0028)

**Primäre ADR** [ADR-047](#adr-047)

<a id="bm-ener-311"></a>
#### BM-ENER-311 · Stabile Null ohne Wiederholschreiben

[Quelle](04-energie.md#bm-ener-311)

**Vertrag** Der BM muss bereits bestätigte stabile Null am richtigen, weiterhin vom BM geführten Helfer als ausreichenden Nullnachweis verwenden, wenn kein überholter eigener Schreibauftrag mehr offen ist.

**Abnahmekriterium** Meldet der Helfer bei einem kurzen Schutzimpuls weiterhin bestätigt stabile `0 W` und gibt es keinen offenen älteren Auftrag, erfolgt kein zusätzlicher Nullauftrag. Eine vorläufige Nullanzeige bei offenem Auftrag reicht dafür nicht.

**Quelle** Übergänge NULL-04, D3

**Stand** B/T

**Prüfhinweis** [test_unavailable_old_helper_retains_zero_obligation_through_reload_with_replacement](../../tests/ha/test_feedin.py#L2078) · [test_pending_export_stop_identifies_reason_until_real_zero](../../tests/ha/test_feedin.py#L2031) · [test_data_loss_forces_setpoint_to_zero_exactly_once](../../tests/ha/test_feedin.py#L917) · [test_stop_during_durable_booking_keeps_existing_zero](../../tests/ha/test_feedin.py#L1433)

**Anwendungsfälle** [UC-0028](#uc-0028)

**Primäre ADR** [ADR-047](#adr-047)

<a id="bm-ener-323"></a>
#### BM-ENER-323 · Keine zusätzliche Sperrfrist nach Schutzstopp

[Quelle](04-energie.md#bm-ener-323)

**Vertrag** Der BM muss eine erneute Exportfreigabe ohne zusätzliche Wartefrist aus dem früheren Schutzstopp zulassen, sobald alle aktuellen Freigabebedingungen nach D3 erfüllt sind.

**Abnahmekriterium** Mit bestätigter geordneter Null, ohne offene überholte Aufträge, ohne wirksamen Schutzgrund und mit neuer gültiger Freigabe entfällt die Schutzsperre im ersten regulären Prüflauf. Bestehende andere Freigabebedingungen gelten weiter.

**Quelle** Übergänge NULL-02 bis NULL-04, D3

**Stand** B/?

**Prüfhinweis** [test_active_export_stops_when_new_booking_loses_soc_and_runtime_permission](../../tests/ha/test_feedin.py#L1974) · [test_short_soc_stop_withdraws_inflight_export](../../tests/ha/test_feedin.py#L1316) · [test_ordered_stop_after_old_export_feedback](../../tests/ha/test_ordered_export_stop.py#L20)

**Anwendungsfälle** [UC-0028](#uc-0028)

**Weitere Prüfungen** [GAP-0005](#gap-0005)

**Primäre ADR** [ADR-047](#adr-047)

<a id="bm-ener-312"></a>
#### BM-ENER-312 · Diagnose eines offenen Stopps

[Quelle](04-energie.md#bm-ener-312)

**Vertrag** Der BM muss einen unbestätigten Stopp mit Auslöser diagnostizieren.

**Abnahmekriterium** Bei unerreichbarem Sollwert, Time-out oder widersprüchlicher Meldung zeigt die Diagnose den ausstehenden Stopp samt Grund.

**Quelle** Übergänge NULL-04, Einspeisung

**Stand** E/?

**Prüfhinweis** [test_unavailable_old_helper_retains_zero_obligation_through_reload_with_replacement](../../tests/ha/test_feedin.py#L2078) · [test_pending_export_stop_identifies_reason_until_real_zero](../../tests/ha/test_feedin.py#L2031) · [test_ordered_stop_after_old_export_feedback](../../tests/ha/test_ordered_export_stop.py#L20)

**Anwendungsfälle** [UC-0028](#uc-0028)

**Weitere Prüfungen** [GAP-0005](#gap-0005)

**Primäre ADR** [ADR-048](#adr-048)

<a id="bm-ener-313"></a>
#### BM-ENER-313 · Fortsetzung und Sollwertbesitz

[Quelle](04-energie.md#bm-ener-313)

**Vertrag** Der BM muss denselben offenen Nullbefehl für den betroffenen automatisch geführten Sollwert bei dessen Wiedererreichbarkeit ohne neuen Plan fortsetzen.

**Abnahmekriterium** Nach Neustart oder Umzuordnung gilt der offene Nullbefehl weiterhin dem alten automatisch geführten Helfer. Eine neue Zuordnung allein sendet keinen Nullbefehl an den Ersatzhelfer.

**Quelle** Übergänge NULL-04, Einspeisung

**Stand** E/T

**Prüfhinweis** [test_unavailable_old_helper_retains_zero_obligation_through_reload_with_replacement](../../tests/ha/test_feedin.py#L2078) · [test_pending_export_stop_identifies_reason_until_real_zero](../../tests/ha/test_feedin.py#L2031) · [test_rewired_old_helper_can_stop_while_replacement_has_own_stop](../../tests/ha/test_feedin.py#L1501)

**Anwendungsfälle** [UC-0028](#uc-0028)

**Weitere Prüfungen** [GAP-0005](#gap-0005)

**Primäre ADR** [ADR-048](#adr-048)

<a id="bm-ener-010"></a>
#### BM-ENER-010 · Manuelle Sollwertübernahme

[Quelle](04-energie.md#bm-ener-010)

**Vertrag** Der BM muss weitere automatische Schreibaufträge für einen bestätigten Bedienerwert für die Dauer des manuellen Besitzes unterbinden.

**Abnahmekriterium** Verspätete eigene Meldung allein bewirkt keine Bedienerübernahme. Solange der Bediener den Wert besitzt, sendet BM keinen weiteren Auftrag an den Helfer.

**Quelle** Übergänge NULL-05, Einspeisung R8–R9

**Stand** B/R

**Prüfhinweis** [test_operator_takes_over_while_old_export_is_unconfirmed](../../tests/ha/test_feedin.py#L1405) · [test_lagging_setpoint_state_is_not_read_as_an_override](../../tests/ha/test_feedin.py#L1087)

**Anwendungsfälle** [UC-0029](#uc-0029)

**Primäre ADR** [ADR-048](#adr-048)

<a id="bm-ener-314"></a>
#### BM-ENER-314 · Alter Auftrag bei Bedienerübernahme

[Quelle](04-energie.md#bm-ener-314)

**Vertrag** Der BM muss ungeklärte alte eigene Aufträge bei bestätigter Bedienerübernahme weiter diagnostizieren.

**Abnahmekriterium** Nach einer Bedienerübernahme bleibt ein älterer offener Exportauftrag in der Diagnose erkennbar.

**Quelle** Übergänge NULL-05, Einspeisung R8–R9

**Stand** E/?

**Prüfhinweis** [test_operator_takes_over_while_old_export_is_unconfirmed](../../tests/ha/test_feedin.py#L1405) · [test_lagging_setpoint_state_is_not_read_as_an_override](../../tests/ha/test_feedin.py#L1087) · [test_running_export_rechecks_permission_after_service](../../tests/ha/test_feedin.py#L2183) · [test_ordered_stop_after_old_export_feedback](../../tests/ha/test_ordered_export_stop.py#L20)

**Anwendungsfälle** [UC-0028](#uc-0028)

**Weitere Prüfungen** [GAP-0005](#gap-0005)

**Primäre ADR** [ADR-048](#adr-048)

<a id="bm-ener-011"></a>
#### BM-ENER-011 · Saldierender AC-Anschluss

[Quelle](04-energie.md#bm-ener-011)

**Vertrag** Der BM muss PV nacheinander für Haus und gebuchte Lasten, tatsächliche AC-Aufnahme der Netzteile, Charger und Export bilanzieren.

**Abnahmekriterium** Nur die verbleibende Netzteilaufnahme zählt als Netzbezug und PV-gedeckte Aufnahme wird nicht als vermiedener Import ausgegeben.

**Quelle** [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Quellenbesitz, [COORDINATED-DC-SUPPORT](../F-COORDINATED-DC-SUPPORT.md) R1, [DC-PV-MARKET](../F-DC-PV-MARKET.md) R1

**Stand** B/R

**Prüfhinweis** [test_pv_covered_psu_intake_is_not_counted_as_avoided_grid_import](../../tests/core/test_recharge.py#L889) · [test_inverter_standby_does_not_attribute_psu_import_to_served_load](../../tests/core/test_planner_intervals.py#L573)

**Anwendungsfälle** [UC-0030](#uc-0030)

**Primäre ADR** [ADR-031](#adr-031)

<a id="bm-ener-012"></a>
#### BM-ENER-012 · Historische Netzteilbilanz

[Quelle](04-energie.md#bm-ener-012)

**Vertrag** Der BM muss ältere Aufzeichnungen ohne separates Feld für Netzteil-Netzbezug mit ihrem historischen Bilanzvertrag lesen.

**Abnahmekriterium** Ein Replay ohne das additive Feld behält seinen bestehenden Energieausweis.

**Quelle** [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Quellenbesitz, [COORDINATED-DC-SUPPORT](../F-COORDINATED-DC-SUPPORT.md) R6

**Stand** B/R

**Prüfhinweis** [test_recording_before_reserve_extension_remains_replayable](../../tests/core/test_reserve.py#L182) · [test_losses_and_charger_limit_allocate_solar_only_once](../../tests/core/test_review_corrections.py#L36) · [test_replay_preserves_energy_without_separate_psu_import](../../tests/core/test_reserve.py#L353)

**Anwendungsfälle** [UC-0030](#uc-0030)

**Primäre ADR** [ADR-022](#adr-022)

<a id="bm-ener-013"></a>
#### BM-ENER-013 · Charger-Durchsatz

[Quelle](04-energie.md#bm-ener-013)

**Vertrag** Der BM muss Versorgung, Ladegerät-Eigenbedarf und Batterieladung auf den gemeinsamen Charger-Durchsatz begrenzen.

**Abnahmekriterium** Unterdimensionierter Charger lässt die nicht lieferbare DC-Energie in der Bilanz sichtbar.

**Quelle** [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Planung und Lernen, [COORDINATED-DC-SUPPORT](../F-COORDINATED-DC-SUPPORT.md) R1

**Stand** B/R

**Prüfhinweis** [test_inverter_floor_and_charge_power_limit_remain_physical](../../tests/core/test_reserve.py#L94) · [test_dc_shortfall_cannot_bypass_charger_total_rating](../../tests/core/test_simulate.py#L710)

**Anwendungsfälle** [UC-0030](#uc-0030)

**Primäre ADR** [ADR-031](#adr-031)

<a id="bm-ener-014"></a>
#### BM-ENER-014 · Erhalt vorhandener Reserve

[Quelle](04-energie.md#bm-ener-014)

**Vertrag** Der BM muss in aktiver Reserve bestätigte verfügbare Netzteile vorschlagen, wenn native Entnahme keinen benötigten Speicherraum schafft.

**Abnahmekriterium** Im dunklen Szenario bleibt die Reserve erhalten, soweit tatsächlich verfügbare Quellen die Schienen versorgen.

**Quelle** [RESERVE-SOC-PRESERVATION](../F-RESERVE-SOC-PRESERVATION.md) Wirtschaftliche Haltung, [RESERVE-DC-FIRST](../F-RESERVE-DC-FIRST.md) Verbindliche Regeln, [YEAR-ROUND-RESERVE](../F-YEAR-ROUND-RESERVE.md) Vertrag, [COORDINATED-DC-SUPPORT](../F-COORDINATED-DC-SUPPORT.md) R2, R3

**Stand** B/R

**Prüfhinweis** [test_dark_week_preserves_rail_energy_without_invented_48v_output](../../tests/core/test_reserve.py#L46)

**Anwendungsfälle** [UC-0031](#uc-0031)

**Primäre ADR** [ADR-028](#adr-028)

<a id="bm-ener-015"></a>
#### BM-ENER-015 · Rückkehr zu PV

[Quelle](04-energie.md#bm-ener-015)

**Vertrag** Der BM muss bei ausreichender PV automatische wirtschaftliche Netzteilhaltung freigeben, soweit Quellenbesitz und Schutz es erlauben.

**Abnahmekriterium** Eine frische vollständig deckende PV-Prognose kann eine Haltung aufheben und unbekannte PV erhält keine Freigabe.

**Quelle** [DC-PV-MARKET](../F-DC-PV-MARKET.md) R1, R3, [RESERVE-SOC-PRESERVATION](../F-RESERVE-SOC-PRESERVATION.md) PV-Rückkehr

**Stand** B/R

**Prüfhinweis** [test_new_pv_forecast_releases_economic_support_without_waiting_for_recovery](../../tests/core/test_reserve.py#L302)

**Anwendungsfälle** [UC-0031](#uc-0031)

**Primäre ADR** [ADR-028](#adr-028)

**Ergänzende ADR** [ADR-099](#adr-099)

<a id="bm-ener-016"></a>
#### BM-ENER-016 · Bestätigte Schaltbereitschaft

[Quelle](04-energie.md#bm-ener-016)

**Vertrag** Der BM muss fehlende 48-V-Liefermessung als unbekannte physische Abgabe behandeln.

**Abnahmekriterium** Relais-EIN und geregelte Spannung können Schutzbereitschaft anzeigen, erzeugen aber keine gesicherte gelieferte Energie.

**Quelle** [COORDINATED-DC-SUPPORT](../F-COORDINATED-DC-SUPPORT.md) R4, [ADAPTIVE-48V-GATE](../F-ADAPTIVE-48V-GATE.md) Quellenbeleg, [SOC-RECONCILIATION](../F-SOC-RECONCILIATION.md) Quellenbelege

**Stand** B/R

**Prüfhinweis** [test_on_relay_and_regulated_voltage_protect_without_claiming_delivery](../../tests/core/test_reserve.py#L212)

**Anwendungsfälle** [UC-0030](#uc-0030)

**Primäre ADR** [ADR-014](#adr-014)

<a id="bm-ener-017"></a>
#### BM-ENER-017 · Nur vorhandene Netzteile

[Quelle](04-energie.md#bm-ener-017)

**Vertrag** Der BM muss im Einzelquellenbetrieb ausschließlich das konfigurierte Netzteil bilanzieren.

**Abnahmekriterium** Eine reine 48-V-Konfiguration erzeugt keine geplante 24-V-Quelle oder 24-V-Lieferung.

**Quelle** [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Einzelquellenbetrieb, [COORDINATED-DC-SUPPORT](../F-COORDINATED-DC-SUPPORT.md) R1, R2

**Stand** B/R

**Prüfhinweis** [test_single_48v_entry_recommends_only_the_configured_supply](../../tests/ha/test_support_switching.py#L266)

**Anwendungsfälle** [UC-0030](#uc-0030)

**Primäre ADR** [ADR-028](#adr-028)

<a id="bm-ener-018"></a>
#### BM-ENER-018 · Nachgewiesene 48-V-Schalthysterese

[Quelle](04-energie.md#bm-ener-018)

**Vertrag** Der BM muss für adaptive 48-V-Stütze die Spannungs- und SOC-Bedingungen der aktuellen Quellenphase wahren.

**Abnahmekriterium** Ein Messverlauf mit Hysterese löst die vorgesehenen Übergänge und Rückkehr zur Batterie aus.

**Quelle** [ADAPTIVE-48V-GATE](../F-ADAPTIVE-48V-GATE.md) Schaltgrenzen, [FIXED-SUPPORT-ALLOCATION](../F-FIXED-SUPPORT-ALLOCATION.md) R5

**Stand** B/R

**Prüfhinweis** [test_live_hysteresis_dwells_and_return_to_battery](../../tests/ha/test_voltage_gate_runtime.py#L198)

**Anwendungsfälle** [UC-0031](#uc-0031)

**Primäre ADR** [ADR-050](#adr-050)

<a id="bm-ener-019"></a>
#### BM-ENER-019 · Ungültige Spannungsmessung

[Quelle](04-energie.md#bm-ener-019)

**Vertrag** Der BM muss bei ungültiger Spannung Schutzbereitschaft von einem Leistungsnachweis unterscheiden.

**Abnahmekriterium** Bei Schutzbedarf bleibt Bereitschaft möglich, während unbekannte Leistung null gutgeschrieben bekommt.

**Quelle** [ADAPTIVE-48V-GATE](../F-ADAPTIVE-48V-GATE.md) Messfehler, [COORDINATED-DC-SUPPORT](../F-COORDINATED-DC-SUPPORT.md) R4

**Stand** B/R

**Prüfhinweis** [test_invalid_voltage_allows_readiness_but_never_power_credit](../../tests/ha/test_voltage_gate_runtime.py#L264)

**Anwendungsfälle** [UC-0031](#uc-0031)

**Primäre ADR** [ADR-050](#adr-050)

<a id="bm-ener-020"></a>
#### BM-ENER-020 · Schutzvorrang im Quellenbetrieb

[Quelle](04-energie.md#bm-ener-020)

**Vertrag** Der BM muss Batterieschutz unabhängig von wirtschaftlicher Mindestphase ausführen.

**Abnahmekriterium** Die frische Bestätigung eines anderen Netzteils verzögert die Niedrig-SOC-Reaktion nicht.

**Quelle** [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Quellenbesitz, [DC-SOURCE-STABILITY](../F-DC-SOURCE-STABILITY.md) Schutzvorrang, [COORDINATED-DC-SUPPORT](../F-COORDINATED-DC-SUPPORT.md) R5, [FIXED-SUPPORT-ALLOCATION](../F-FIXED-SUPPORT-ALLOCATION.md) R2

**Stand** B/R

**Prüfhinweis** [test_another_psus_new_phase_cannot_delay_low_soc_protection](../../tests/ha/test_source_phases.py#L212)

**Anwendungsfälle** [UC-0031](#uc-0031)

**Primäre ADR** [ADR-050](#adr-050)

**Ergänzende ADR** [ADR-099](#adr-099), [ADR-100](#adr-100)

<a id="bm-ener-021"></a>
#### BM-ENER-021 · Wirtschaftlicher Neustartabstand

[Quelle](04-energie.md#bm-ener-021)

**Vertrag** Der BM muss den erhöhten SOC-Abstand für jeden wirtschaftlichen Neustart im Horizont prüfen.

**Abnahmekriterium** Laufende Haltung nutzt die bisherige Grenze, ein Neustart benötigt einen zusätzlichen SOC-Prozentpunkt.

**Quelle** [DC-SOURCE-BLOCKS](../F-DC-SOURCE-BLOCKS.md) R1, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Rechenaufwand

**Stand** B/R

**Prüfhinweis** [test_hysteresis_applies_after_the_first_forecast_step](../../tests/core/test_dc_source_blocks.py#L107)

**Anwendungsfälle** [UC-0031](#uc-0031)

**Primäre ADR** [ADR-051](#adr-051)

<a id="bm-ener-022"></a>
#### BM-ENER-022 · Quellenphase ab Bestätigung

[Quelle](04-energie.md#bm-ener-022)

**Vertrag** Der BM muss die wirtschaftliche Zeitphase erst mit bestätigter physischer Schaltflanke beginnen lassen.

**Abnahmekriterium** Verspätetes EIN verlängert die Zeit ab Auftrag nicht künstlich und späteres Replanning setzt den Fristbeginn nicht zurück.

**Quelle** [DC-SOURCE-STABILITY](../F-DC-SOURCE-STABILITY.md) Quellenphasen, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Stabile Netzteilphasen

**Stand** B/R

**Prüfhinweis** [test_late_confirmation_starts_phase_only_after_observed_edge](../../tests/ha/test_source_phases.py#L59)

**Anwendungsfälle** [UC-0031](#uc-0031)

**Primäre ADR** [ADR-051](#adr-051)

**Ergänzende ADR** [ADR-100](#adr-100)

<a id="bm-ener-023"></a>
#### BM-ENER-023 · Historische Phase beim Neustart

[Quelle](04-energie.md#bm-ener-023)

**Vertrag** Der BM muss eine wiederhergestellte Phase nur an dieselbe gültige Aktorbindung mit ihrer ursprünglichen Frist binden.

**Abnahmekriterium** Neustart erhält die Frist und geänderter Aktor entwertet sie.

**Quelle** [DC-SOURCE-STABILITY](../F-DC-SOURCE-STABILITY.md) Neustart, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Stabile Netzteilphasen

**Stand** B/R

**Prüfhinweis** [test_source_phase_restore_retains_deadline_and_invalidates_changed_actor](../../tests/ha/test_source_phases.py#L85)

**Anwendungsfälle** [UC-0031](#uc-0031)

**Primäre ADR** [ADR-051](#adr-051)

<a id="bm-ener-024"></a>
#### BM-ENER-024 · Fester DC-Messersatz

[Quelle](04-energie.md#bm-ener-024)

**Vertrag** Der BM muss ohne frische DC-Leistung einen von Slotrest und Stundengrenze unabhängigen Ersatz verwenden.

**Abnahmekriterium** Der Ersatz verwendet Prognose-Watt plus Verbrauchspuffer-Wh je feste Stunde mit 10 Prozent Startreserve.

**Quelle** [DC-PV-MARKET](../F-DC-PV-MARKET.md) R3, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Quellenbesitz

**Stand** B/R

**Prüfhinweis** [test_dc_fallback_is_independent_of_hour_boundary](../../tests/ha/test_live_dc_pv.py#L313) · [test_live_pv_requires_start_margin_then_full_coverage](../../tests/core/test_dc_pv_market.py#L108)

**Anwendungsfälle** [UC-0030](#uc-0030)

**Primäre ADR** [ADR-052](#adr-052)

<a id="bm-ener-052"></a>
#### BM-ENER-052 · Voraussetzungen der 24-V-Übernahme

[Quelle](04-energie.md#bm-ener-052)

**Vertrag** Der BM muss automatische 24-V-Übernahme nur bei frischem Netzsignal und vom Betreiber bestätigtem autonomen Rückfall freigeben.

**Abnahmekriterium** Ohne bestätigten Rückfall bleibt die 24-V-Schiene am DC/DC, während unabhängiger 48-V-Schutz möglich bleibt.

**Quelle** [YEAR-ROUND-RESERVE](../F-YEAR-ROUND-RESERVE.md) Ausführung und Rückfall, [COORDINATED-DC-SUPPORT](../F-COORDINATED-DC-SUPPORT.md) R5

**Stand** B/R

**Prüfhinweis** [test_unverified_rail_cannot_be_transferred_by_active_policy](../../tests/ha/test_reserve_runtime.py#L864)

**Anwendungsfälle** [UC-0031](#uc-0031)

**Primäre ADR** [ADR-045](#adr-045)

<a id="bm-ener-053"></a>
#### BM-ENER-053 · Gültiger Netzstatus

[Quelle](04-energie.md#bm-ener-053)

**Vertrag** Der BM muss unbekannte, nicht verfügbare und länger als 30 Sekunden unveränderte Netzberichte ohne neue Publikation als fehlende Netzfreigabe behandeln.

**Abnahmekriterium** Gültige Netzzustände liefern nur innerhalb ihrer tatsächlichen Meldefrist eine Freigabe.

**Quelle** [YEAR-ROUND-RESERVE](../F-YEAR-ROUND-RESERVE.md) Ausführung und Rückfall, [COORDINATED-DC-SUPPORT](../F-COORDINATED-DC-SUPPORT.md) R2

**Stand** B/R

**Prüfhinweis** [test_grid_signal_requires_known_fresh_state](../../tests/ha/test_reserve_runtime.py#L729)

**Anwendungsfälle** [UC-0031](#uc-0031)

**Primäre ADR** [ADR-045](#adr-045)

<a id="bm-ener-054"></a>
#### BM-ENER-054 · Reserve ohne Lernwartezeit

[Quelle](04-energie.md#bm-ener-054)

**Vertrag** Der BM muss aktive Reserve mit koordiniertem Inverter und gültigen Eingaben sofort verwenden, sofern explizit Aus oder Schatten nicht gewählt ist.

**Abnahmekriterium** Koordinierter Altbestand ohne Modus startet aktiv ohne 48-Stunden-Historie, Schatten führt weiterhin die bisherige Politik aus.

**Quelle** [YEAR-ROUND-RESERVE](../F-YEAR-ROUND-RESERVE.md) Ausführung und Rückfall

**Stand** B/R

**Prüfhinweis** [test_existing_coordinated_installation_defaults_active_without_history](../../tests/ha/test_reserve_runtime.py#L830)

**Anwendungsfälle** [UC-0031](#uc-0031)

**Primäre ADR** [ADR-028](#adr-028)

<a id="bm-ener-055"></a>
#### BM-ENER-055 · Kein künstliches Halteziel

[Quelle](04-energie.md#bm-ener-055)

**Vertrag** Der BM muss historische SOC-Haltewerte ausschließlich als Diagnose führen.

**Abnahmekriterium** Historische Nullreferenz verhindert keine Schutzversorgung und erzeugt ohne solaren Nachweis keinen neuen Steuerwert.

**Quelle** [RESERVE-SOC-PRESERVATION](../F-RESERVE-SOC-PRESERVATION.md) Regeln, [RESERVE-DC-FIRST](../F-RESERVE-DC-FIRST.md) Verbindliche Regeln, [YEAR-ROUND-RESERVE](../F-YEAR-ROUND-RESERVE.md) Physische Lieferfähigkeit und gespeichertes Ziel

**Stand** B/R

**Prüfhinweis** [test_zero_historical_reference_cannot_turn_off_low_soc_support](../../tests/ha/test_reserve_policy.py#L61)

**Anwendungsfälle** [UC-0031](#uc-0031)

**Primäre ADR** [ADR-028](#adr-028)

<a id="bm-ener-056"></a>
#### BM-ENER-056 · Keine Netzladung für Reserve

[Quelle](04-energie.md#bm-ener-056)

**Vertrag** Der BM muss aus Reservehaltung keinen gezielten Ladeauftrag zum Rückkauf von Batterieenergie ableiten.

**Abnahmekriterium** Dunkle Reserveplanung erhält keine Netzladevorgabe und ungesicherte Netzteillieferung finanziert keine AC-Entladung.

**Quelle** [YEAR-ROUND-RESERVE](../F-YEAR-ROUND-RESERVE.md) Anforderungen und Priorität, [RESERVE-SOC-PRESERVATION](../F-RESERVE-SOC-PRESERVATION.md) Regeln, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Reservebetrieb

**Stand** B/R

**Prüfhinweis** [test_supply_voltage_does_not_fund_battery_or_ac_discharge_in_darkness](../../tests/core/test_reserve.py#L224)

**Anwendungsfälle** [UC-0031](#uc-0031)

**Primäre ADR** [ADR-028](#adr-028)

<a id="bm-ener-057"></a>
#### BM-ENER-057 · Kein speichergetriebener Notexport

[Quelle](04-energie.md#bm-ener-057)

**Vertrag** Der BM muss Reserveenergie für einen automatischen Notexport sperren, wenn nur zeitliches Verschieben derselben Einspeisung nachweisbar ist.

**Abnahmekriterium** Bei unverändertem Gesamtexport wird ein früherer Export für denselben Überschuss abgewiesen.

**Quelle** [YEAR-ROUND-RESERVE](../F-YEAR-ROUND-RESERVE.md) Notfalleinspeisung

**Stand** B/R

**Prüfhinweis** [test_emergency_export_cannot_merely_shift_the_same_export_earlier](../../tests/core/test_reserve.py#L134)

**Anwendungsfälle** [UC-0031](#uc-0031)

**Primäre ADR** [ADR-028](#adr-028)

<a id="bm-ener-058"></a>
#### BM-ENER-058 · Wirtschaftliche Phase befristen

[Quelle](04-energie.md#bm-ener-058)

**Vertrag** Der BM muss je Netzteil eine wirtschaftliche Phase von 30 realen Minuten ab bestätigter eigener EIN- oder AUS-Flanke begrenzen.

**Abnahmekriterium** Wiederholte Befehle und eine zweite Quelle starten keine neue Frist für die erste Quelle.

**Quelle** [DC-SOURCE-STABILITY](../F-DC-SOURCE-STABILITY.md) R1

**Stand** B/R

**Prüfhinweis** [test_confirmed_psu_phases_are_independent_and_not_renewed_by_replanning](../../tests/ha/test_source_phases.py#L35)

**Anwendungsfälle** [UC-0031](#uc-0031)

**Primäre ADR** [ADR-051](#adr-051)

<a id="bm-ener-059"></a>
#### BM-ENER-059 · Überholte Phase erklären

[Quelle](04-energie.md#bm-ener-059)

**Vertrag** Der BM muss einen wegen zwischenzeitlich bestätigter Quellenphase überholten Entwurf als solchen diagnostizieren.

**Abnahmekriterium** Ein älterer Entwurf wird mit geändertem Quellenphasen-Kontext verworfen.

**Quelle** [DC-SOURCE-STABILITY](../F-DC-SOURCE-STABILITY.md) R3, R4

**Stand** B/R

**Prüfhinweis** [test_plan_captured_before_a_new_confirmation_cannot_reverse_it](../../tests/ha/test_source_phases.py#L158)

**Anwendungsfälle** [UC-0031](#uc-0031)

**Primäre ADR** [ADR-051](#adr-051)

<a id="bm-ener-025"></a>
#### BM-ENER-025 · Bedienerhoheit je Schiene

[Quelle](04-energie.md#bm-ener-025)

**Vertrag** Der BM muss bei einer manuellen Übergabe im koordinierten Betrieb die zugehörigen Aktoren an den Bediener übergeben. Die 24-V-Übergabe umfasst Netzteil und DC/DC-Wandler. Die 48-V-Übergabe umfasst das Netzteil.

**Abnahmekriterium** Im 24-V-Handbetrieb bleiben Netzteil und Wandler bei Netzverlust unter Bedienerhoheit. Die 48-V-Übergabe bleibt bei fehlender Inverterrückmeldung möglich.

**Quelle** [COORDINATED-DC-SUPPORT](../F-COORDINATED-DC-SUPPORT.md) R5, Manuelle Übergabe ab 0.70.0, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Quellenbesitz

**Stand** B/R

**Prüfhinweis** [test_grid_loss_leaves_handed_over_actors_untouched](../../tests/ha/test_coordinated_actuation.py#L508), [test_manual_24_hands_over_converter_regardless_of_feedback](../../tests/ha/test_coordinated_actuation.py#L229), [test_manual_48_handover_is_independent_of_inverter_feedback](../../tests/ha/test_coordinated_actuation.py#L243)

**Anwendungsfälle** [UC-0024](#uc-0024)

**Primäre ADR** [ADR-046](#adr-046)

<a id="bm-ener-026"></a>
#### BM-ENER-026 · Offener eigener Auftrag vor Übergabe

[Quelle](04-energie.md#bm-ener-026)

**Vertrag** Der BM muss eine manuelle Übergabe von der Klärung eines offenen BM-Schaltauftrags abhängig machen.

**Abnahmekriterium** Ausstehender Auftrag hält die Übergabe offen, bis der einzelne zugehörige Aktor bestätigt.

**Quelle** [COORDINATED-DC-SUPPORT](../F-COORDINATED-DC-SUPPORT.md) Manuelle Übergabe ab 0.70.0

**Stand** B/R

**Prüfhinweis** [test_handover_waits_for_single_real_automatic_actor_acknowledgement](../../tests/ha/test_coordinated_actuation.py#L359)

**Anwendungsfälle** [UC-0024](#uc-0024)

**Primäre ADR** [ADR-046](#adr-046)

<a id="bm-ener-027"></a>
#### BM-ENER-027 · Persistierte Übergabe

[Quelle](04-energie.md#bm-ener-027)

**Vertrag** Der BM muss bestätigten manuellen Besitz beim Neustart wieder berücksichtigen.

**Abnahmekriterium** Neustart sendet keinen automatischen Gegenauftrag für ein manuell übergebenes Netzteil.

**Quelle** [COORDINATED-DC-SUPPORT](../F-COORDINATED-DC-SUPPORT.md) Manuelle Übergabe ab 0.70.0

**Stand** B/R

**Prüfhinweis** [test_manual_handover_survives_restart](../../tests/ha/test_coordinated_actuation.py#L665)

**Anwendungsfälle** [UC-0024](#uc-0024)

**Primäre ADR** [ADR-046](#adr-046)

<a id="bm-ener-028"></a>
#### BM-ENER-028 · Rückgabe entwertet alte Freigabe

[Quelle](04-energie.md#bm-ener-028)

**Vertrag** Der BM muss bei Rückgabe aus Handbetrieb ausstehende alte automatische Quellenfreigaben entwerten.

**Abnahmekriterium** Ein zuvor wartender Quellenauftrag wird mit der Rückgabe wirkungslos.

**Quelle** [COORDINATED-DC-SUPPORT](../F-COORDINATED-DC-SUPPORT.md) Manuelle Übergabe ab 0.70.0

**Stand** B/R

**Prüfhinweis** [test_handback_invalidates_queued_source_permission](../../tests/ha/test_reserve_policy.py#L424)

**Anwendungsfälle** [UC-0024](#uc-0024)

**Primäre ADR** [ADR-046](#adr-046)

<a id="bm-ener-029"></a>
#### BM-ENER-029 · Quellenaktoren exklusiv

[Quelle](04-energie.md#bm-ener-029)

**Vertrag** Der BM muss eine gemeinsame Aktorzuordnung in Konfiguration und vor Befehlen durchsetzen.

**Abnahmekriterium** Ein mit einer Last kollidierender Versorgungsaktor bleibt dem Quellenbesitzer zugeordnet, die betroffene Last wird gesperrt.

**Quelle** [COORDINATED-DC-SUPPORT](../F-COORDINATED-DC-SUPPORT.md) R5, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Quellenbesitz

**Stand** B/R

**Prüfhinweis** [test_legacy_collisions_recover_pure_loads_without_touching_supply](../../tests/ha/test_actor_ownership.py#L70) · [test_claims_block_complete_loads_and_cascades_but_preserve_supply](../../tests/ha/test_actor_ownership.py#L32)

**Anwendungsfälle** [UC-0031](#uc-0031)

**Primäre ADR** [ADR-005](#adr-005)

**Ergänzende ADR** [ADR-095](#adr-095)

<a id="bm-ener-030"></a>
#### BM-ENER-030 · Planrevision des Auftrags

[Quelle](04-energie.md#bm-ener-030)

**Vertrag** Der BM muss verzögerte automatische Quellenaufträge an gültige Planrevision und Ablaufzeit binden.

**Abnahmekriterium** Planersetzung oder Ablauf zwischen Anforderung und Bestätigung widerruft den überholten Folgeschritt.

**Quelle** [COORDINATED-DC-SUPPORT](../F-COORDINATED-DC-SUPPORT.md) R5, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Quellenbesitz

**Stand** B/R

**Prüfhinweis** [test_plan_captured_before_a_new_confirmation_cannot_reverse_it](../../tests/ha/test_source_phases.py#L158) · [test_source_recovery_rechecks_dc48_after_confirmation](../../tests/ha/test_authority_limits.py#L402) · [test_source_recovery_rechecks_economic_permission_after_overlap](../../tests/ha/test_authority_limits.py#L240) · [test_each_confirmation_rechecks_permission_before_next_removal](../../tests/ha/test_live_dc_pv.py#L184) · [test_waiting_source_request_cannot_overwrite_new_plan](../../tests/ha/test_live_dc_pv.py#L280)

**Anwendungsfälle** [UC-0031](#uc-0031)

**Weitere Prüfungen** [GAP-0015](#gap-0015)

**Primäre ADR** [ADR-053](#adr-053)

**Ergänzende ADR** [ADR-099](#adr-099), [ADR-100](#adr-100)

<a id="bm-ener-031"></a>
#### BM-ENER-031 · Überlappung nach verspätetem EIN im Release

[Quelle](04-energie.md#bm-ener-031)

**Vertrag** Der BM muss beim koordinierten 24-V-Wechsel die volle konfigurierte Überlappung nach einem verspäteten realen EIN der Zielquelle einhalten, sofern vorher keine angenommene EIN-Zwischenmeldung vorliegt.

**Abnahmekriterium** Bis zur realen EIN-Rückmeldung bleibt die bisherige Quelle eingeschaltet. Danach erhalten beide Quellen die volle Überlappungszeit. Der bekannte Fehler bei einer vorherigen EIN-Meldung mit `assumed_state` ist in BM-ENER-001 und BM-ENER-002 erfasst.

**Quelle** [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Netzrückkehr, [COORDINATED-DC-SUPPORT](../F-COORDINATED-DC-SUPPORT.md) R5

**Stand** B/R

**Prüfhinweis** [test_late_first_source_receives_full_overlap_before_old_source_off](../../tests/ha/test_week_review_regressions.py#L255)

**Anwendungsfälle** [UC-0023](#uc-0023)

**Primäre ADR** [ADR-043](#adr-043)

<a id="bm-ener-035"></a>
#### BM-ENER-035 · AC-Hysterese

[Quelle](04-energie.md#bm-ener-035)

**Vertrag** Der BM muss bei weiterhin zulässiger Live-Freigabe den AC-Bedarf im Fünf-Sekunden-Takt mit einer Einschaltgrenze von 100 W und einer zehnminütigen Ausschaltfrist unter 50 W bewerten.

**Abnahmekriterium** Ohne Schutzsperre und mit zulässigen Quellen und ausreichendem Energiebudget beginnt die Freigabe ab 100 W. Bedarf ab 50 W setzt die laufende Ausschaltfrist zurück. Ein wirksamer Schutzgrund beendet die Freigabe sofort.

**Quelle** [LIVE-AC-DEMAND](../F-LIVE-AC-DEMAND.md) Energievertrag, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Schnelle AC-Freigabe

**Stand** B/R

**Prüfhinweis** [test_pause_has_ten_minute_hysteresis_across_fresh_plans](../../tests/ha/test_live_ac_runtime.py#L129), [test_protection_bypasses_hold](../../tests/ha/test_live_ac_runtime.py#L169)

**Anwendungsfälle** [UC-0032](#uc-0032)

**Weitere Prüfungen** [GAP-0003](#gap-0003)

**Primäre ADR** [ADR-054](#adr-054)

<a id="bm-ener-316"></a>
#### BM-ENER-316 · Quellenprüfung vor AC-Auftrag

[Quelle](04-energie.md#bm-ener-316)

**Vertrag** Der BM muss vor einem neuen Live-AC-Freigabeauftrag die automatisch geführten DC-Quellen unter der gemeinsamen Aktorsperre erneut prüfen.

**Abnahmekriterium** Wird beim Warten auf die Sperre eine automatisch geführte DC-Quelle aktiv, erhält der Inverter keinen Freigabeauftrag.

**Quelle** [LIVE-AC-DEMAND](../F-LIVE-AC-DEMAND.md#energievertrag) Energievertrag

**Stand** B/R

**Prüfhinweis** [test_fast_path_waits_for_source_owner_and_rechecks](../../tests/ha/test_live_ac_runtime.py#L289)

**Anwendungsfälle** [UC-0032](#uc-0032)

**Primäre ADR** [ADR-053](#adr-053)

<a id="bm-ener-317"></a>
#### BM-ENER-317 · Widerruf bei verzögerter Inverterbestätigung

[Quelle](04-energie.md#bm-ener-317)

**Vertrag** Der BM muss eine noch zu bestätigende Live-AC-Freigabe zurücknehmen, wenn während des Freigabeauftrags eine automatisch geführte DC-Quelle die Freigabe unzulässig macht.

**Abnahmekriterium** Wird die automatische 48-V-Quelle während der Inverterbestätigung aktiv, folgt dem Freigabeauftrag ein Auftrag über 0 W und die Freigabe wird nicht als erteilt veröffentlicht.

**Quelle** [LIVE-AC-DEMAND](../F-LIVE-AC-DEMAND.md#energievertrag) Energievertrag

**Stand** B/R

**Prüfhinweis** [test_delayed_release_cannot_survive_new_psu_request](../../tests/ha/test_live_ac_runtime.py#L271) · [test_release_revoked_during_number_confirmation](../../tests/ha/test_supply_permissions.py#L75)

**Anwendungsfälle** [UC-0032](#uc-0032)

**Primäre ADR** [ADR-053](#adr-053)

<a id="bm-ener-318"></a>
#### BM-ENER-318 · Manuell geführte DC-Quellen

[Quelle](04-energie.md#bm-ener-318)

**Vertrag** Der BM muss eine eigenständig zulässige Live-AC-Freigabe auch bei eingeschalteten, manuell übernommenen DC-Netzteilen berücksichtigen.

**Abnahmekriterium** Bei bestätigter Übernahme beider Schienen kann das Inverterlimit oberhalb 0 W bleiben, auch wenn beide Netzteile EIN und der übernommene DC/DC-Wandler AUS melden. Alle übrigen AC-Freigabebedingungen gelten.

**Quelle** [COORDINATED-DC-SUPPORT](../F-COORDINATED-DC-SUPPORT.md#manuelle-übergabe-ab-0700) Manuelle Übergabe ab 0.70.0

**Stand** B/R

**Prüfhinweis** [test_manual_relays_and_converter_do_not_revoke_live_ac](../../tests/ha/test_live_ac_runtime.py#L206)

**Anwendungsfälle** [UC-0032](#uc-0032)

**Primäre ADR** [ADR-053](#adr-053)

<a id="bm-ener-319"></a>
#### BM-ENER-319 · Unbestätigte Invertersperre

[Quelle](04-energie.md#bm-ener-319)

**Vertrag** Der BM muss einen Inverter-Sperrauftrag bei fortbestehendem Schutzgrund bis zur Bestätigung weiterverfolgen.

**Abnahmekriterium** Bleibt ein Auftrag über 0 W zunächst unbestätigt, erfolgt bei fortbestehendem Schutz kein Freigabeauftrag. Ein weiterer Prüflauf prüft die Sperrrückmeldung und fordert 0 W erneut an, wenn das Limit noch abweicht.

**Quelle** [LIVE-AC-DEMAND](../F-LIVE-AC-DEMAND.md#diagnose-lebenszyklus-und-nachweise) Diagnose, Lebenszyklus und Nachweise

**Stand** B/R

**Prüfhinweis** [test_revocation_retries_until_confirmed](../../tests/ha/test_live_ac_runtime.py#L258)

**Anwendungsfälle** [UC-0032](#uc-0032)

**Primäre ADR** [ADR-053](#adr-053)

<a id="bm-ener-320"></a>
#### BM-ENER-320 · Bestätigung der Live-AC-Freigabe

[Quelle](04-energie.md#bm-ener-320)

**Vertrag** Der BM muss eine Inverterfreigabe erst bei bestätigtem Limit und gegebenenfalls bestätigter separater Inverterrückmeldung veröffentlichen.

**Abnahmekriterium** Bei ausstehender Bestätigung bleibt die Freigabeanzeige aus. Sie wechselt bei bestätigter Maximalleistung und weiterhin gültigen Freigabebedingungen auf EIN.

**Quelle** [LIVE-AC-DEMAND](../F-LIVE-AC-DEMAND.md#diagnose-lebenszyklus-und-nachweise) Diagnose, Lebenszyklus und Nachweise

**Stand** B/R

**Prüfhinweis** [test_kw_and_pending_confirmation_are_not_assumed_success](../../tests/ha/test_live_ac_runtime.py#L246), [test_failed_return_cannot_release_inverter](../../tests/ha/test_coordinated_actuation.py#L153)

**Anwendungsfälle** [UC-0032](#uc-0032)

**Primäre ADR** [ADR-053](#adr-053)

<a id="bm-ener-036"></a>
#### BM-ENER-036 · Frische der Live-Signale

[Quelle](04-energie.md#bm-ener-036)

**Vertrag** Der BM muss die schnelle Freigabe bei SOC, verwendeten AC-Messwerten oder Netzstatus älter als 30 Sekunden entziehen.

**Abnahmekriterium** Ausbleibende Signale entfernen die Live-Freigabe per Timer ohne weiteren Planlauf.

**Quelle** [LIVE-AC-DEMAND](../F-LIVE-AC-DEMAND.md) Messquellen und Regelstabilität

**Stand** B/R

**Prüfhinweis** [test_no_signal_reports_means_timer_revokes_stale_permission](../../tests/ha/test_live_ac_runtime.py#L223)

**Anwendungsfälle** [UC-0032](#uc-0032)

**Primäre ADR** [ADR-013](#adr-013)

<a id="bm-ener-037"></a>
#### BM-ENER-037 · Binäre Stellgröße

[Quelle](04-energie.md#bm-ener-037)

**Vertrag** Der BM muss im koordinierten Inverterpfad ausschließlich 0 W oder die konfigurierte Maximalleistung schreiben.

**Abnahmekriterium** Bei Restbudget unterhalb voller Leistung wird AUS gewählt und kein kleiner Zwischenwert geschrieben.

**Quelle** [BINARY-INVERTER](../F-BINARY-INVERTER.md) R1, R2, R3, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Binäre Inverterfreigabe

**Stand** B/R

**Prüfhinweis** [test_small_remaining_budget_switches_off_instead_of_throttling](../../tests/ha/test_live_ac_runtime.py#L476)

**Anwendungsfälle** [UC-0032](#uc-0032)

**Primäre ADR** [ADR-054](#adr-054)

<a id="bm-ener-038"></a>
#### BM-ENER-038 · Sicherheitsfenster für volle Leistung

[Quelle](04-energie.md#bm-ener-038)

**Vertrag** Der BM muss für laufende und neue Inverterfreigaben das Energiebudget für das 35-Sekunden-Fenster zur vollen Leistung verlangen.

**Abnahmekriterium** Selbst eine Planfreigabe fällt bei unzureichendem Headroom unverzüglich aus, auch ohne optionale AC-Messwerte.

**Quelle** [BINARY-INVERTER](../F-BINARY-INVERTER.md) R3, R4, [LIVE-AC-DEMAND](../F-LIVE-AC-DEMAND.md) Energievertrag

**Stand** B/R

**Prüfhinweis** [test_planned_full_permission_is_guarded_without_optional_load_meters](../../tests/ha/test_live_ac_runtime.py#L494)

**Anwendungsfälle** [UC-0032](#uc-0032)

**Weitere Prüfungen** [GAP-0003](#gap-0003)

**Primäre ADR** [ADR-054](#adr-054)

<a id="bm-ener-039"></a>
#### BM-ENER-039 · Ablauf der Freigabe

[Quelle](04-energie.md#bm-ener-039)

**Vertrag** Der BM muss die Live-Freigabe auf die Freigabefrist von höchstens fünf Minuten und den aktuellen Quellslot beschränken.

**Abnahmekriterium** Überholte Freigabe oder abgelaufener Quellslot erlauben keinen weiteren Auftrag.

**Quelle** [BINARY-INVERTER](../F-BINARY-INVERTER.md) R4, [LIVE-AC-DEMAND](../F-LIVE-AC-DEMAND.md) Energievertrag

**Stand** B/R

**Prüfhinweis** [test_price_boundary_expires_permission_and_schedules_replanning](../../tests/ha/test_live_ac_runtime.py#L883) · [test_live_ac_cannot_reuse_permission_after_age_or_source_slot](../../tests/ha/test_live_ac_runtime.py#L928)

**Anwendungsfälle** [UC-0032](#uc-0032)

**Weitere Prüfungen** [GAP-0003](#gap-0003)

**Primäre ADR** [ADR-054](#adr-054)

<a id="bm-ener-040"></a>
#### BM-ENER-040 · Kein eigenständiger Marktvorgriff

[Quelle](04-energie.md#bm-ener-040)

**Vertrag** Der BM muss bei finaler gemeinsamer AC/DC-Marktverteilung zusätzliche Live-Vorgriffe auf späteres Marktbudget sperren.

**Abnahmekriterium** Eine überraschende aktuelle AC-Last verbraucht kein bestätigtes späteres Marktfenster des gemeinsamen Plans.

**Quelle** [JOINT-MARKET](../F-JOINT-MARKET.md) Live-Ausführung, [MARKET-AC-PRIORITY](../F-MARKET-AC-PRIORITY.md) Live-Vorziehen, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Gemeinsame Verteilung

**Stand** B/R

**Prüfhinweis** [test_real_market_plan_keeps_energy_for_later_peak_despite_measured_load](../../tests/ha/test_live_ac_runtime.py#L807)

**Anwendungsfälle** [UC-0032](#uc-0032)

**Primäre ADR** [ADR-054](#adr-054)

<a id="bm-ener-041"></a>
#### BM-ENER-041 · SOC-Koordinatenwechsel

[Quelle](04-energie.md#bm-ener-041)

**Vertrag** Der BM muss nach beobachteter oberer BMS-Nachkalibrierung zusätzliche Entnahme aus alten Freigaben sperren.

**Abnahmekriterium** Ein Koordinatenwechsel während der Bestätigung des Inverters entzieht die physische Freigabe und erfordert nach Stabilisierung einen neuen Plan.

**Quelle** [SOC-RECONCILIATION](../F-SOC-RECONCILIATION.md) Koordinatenwechsel, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) SOC-Nachführung

**Stand** B/R

**Prüfhinweis** [test_coordinate_changes_during_inverter_ack_are_physically_revoked](../../tests/ha/test_live_ac_runtime.py#L1089)

**Anwendungsfälle** [UC-0032](#uc-0032)

**Primäre ADR** [ADR-050](#adr-050)

<a id="bm-ener-042"></a>
#### BM-ENER-042 · Zeitgebundener Leistungsnachweis

[Quelle](04-energie.md#bm-ener-042)

**Vertrag** Der BM muss Leistungsevidenz anhand der Publikationszeit an Quelle und Phase binden.

**Abnahmekriterium** Eine Lücke verlängert die feste Frist zur Prüfung nicht, fremde oder verspätete Messungen ersetzen keinen aktuellen Beleg.

**Quelle** [REVIEW-HARDENING](../F-REVIEW-HARDENING.md) R1, [SOC-RECONCILIATION](../F-SOC-RECONCILIATION.md) Quellenbelege

**Stand** B/R

**Prüfhinweis** [test_equal_power_publications_prove_output_and_schedule_refresh](../../tests/ha/test_cascade_manager.py#L4415) · [test_power_proof_timeout_stops_terminal_without_fresh_feedback](../../tests/ha/test_cascade_manager.py#L4436) · [test_old_source_cannot_extend_power_proof_after_handover](../../tests/ha/test_energy_safety_proofs.py#L258)

**Anwendungsfälle** [UC-0032](#uc-0032)

**Primäre ADR** [ADR-014](#adr-014)

<a id="bm-ener-060"></a>
#### BM-ENER-060 · Gemeinsam belegtes Netzfenster

[Quelle](04-energie.md#bm-ener-060)

**Vertrag** Der BM muss für die zeitlich begrenzte SOC-Netzbezugsprojektion 1.800 Sekunden gemeinsam belegter frischer Standort- und Sollwertberichte verlangen.

**Abnahmekriterium** Meldelücken über 30 Sekunden am Standort oder 65 Sekunden am Sollwert unterbrechen den Nachweis und bei Aktor- oder Rollenwechsel zählen frische Berichte.

**Quelle** [SOC-RECONCILIATION](../F-SOC-RECONCILIATION.md) Kurzfristige SOC-Erwartung bei anhaltendem Netzbezug, [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) 48-V-Nachweis

**Stand** B/L

**Prüfhinweis** [test_grid_import_requires_thirty_minutes_of_common_coverage](../../tests/ha/test_psu_net_discharge.py#L586)

**Anwendungsfälle** [UC-0033](#uc-0033)

**Primäre ADR** [ADR-016](#adr-016)

<a id="bm-ener-061"></a>
#### BM-ENER-061 · Sicherheitskurve vor Betriebsprognose

[Quelle](04-energie.md#bm-ener-061)

**Vertrag** Der BM muss die 48-V-Betriebsprognose ausschließlich als zusätzliche Erwartung nach Fertigstellung des Sicherheitsplans ableiten.

**Abnahmekriterium** Ausfall des Betriebsnachweises entzieht die Erwartung, Sicherheitskurve und Freigabebudget bleiben bei identischen übrigen Eingängen gleich.

**Quelle** [SOC-RECONCILIATION](../F-SOC-RECONCILIATION.md) Betriebsprognose ab 0.69.0, [LIVE-AC-DEMAND](../F-LIVE-AC-DEMAND.md) Diagnose und Nachweise

**Stand** B/R

**Prüfhinweis** [test_psu_milliseconds_at_five_minute_edge](../../tests/core/test_psu_supply.py#L112) · [test_psu_evidence_is_explained_on_forecast_sensor](../../tests/ha/test_psu_forecast_display.py#L107)

**Anwendungsfälle** [UC-0033](#uc-0033)

**Weitere Prüfungen** [GAP-0008](#gap-0008)

**Primäre ADR** [ADR-017](#adr-017)

<a id="bm-ener-062"></a>
#### BM-ENER-062 · Wiederprüfung vor Veröffentlichung

[Quelle](04-energie.md#bm-ener-062)

**Vertrag** Der BM muss den 48-V-Nachweis vor Publikation einer Betriebskurve erneut prüfen.

**Abnahmekriterium** Meldestillstand oder Verlust der bestätigten Quelle führt zur Anzeige der Sicherheitskurve.

**Quelle** [SOC-RECONCILIATION](../F-SOC-RECONCILIATION.md) Diagnose in der Prognosekarte

**Stand** B/R

**Prüfhinweis** [test_psu_snapshot_is_withdrawn_before_first_ha_publication](../../tests/ha/test_psu_forecast_display.py#L825) · [test_stale_channel_removes_published_curve_without_another_plan](../../tests/ha/test_outlook.py#L466) · [test_partial_hour_soc_sensor_snapshot_reverts_on_supply_loss](../../tests/ha/test_psu_forecast_display.py#L648) · [the published partial-hour SOC stays consistent across inputs until supply is revoked](../../tests/browser/review-regressions.spec.mjs#L115)

**Anwendungsfälle** [UC-0033](#uc-0033)

**Weitere Prüfungen** [GAP-0009](#gap-0009)

**Primäre ADR** [ADR-017](#adr-017)

<a id="bm-ener-063"></a>
#### BM-ENER-063 · Direkte Ausgabemessung hat Vorrang

[Quelle](04-energie.md#bm-ener-063)

**Vertrag** Der BM muss vor dem Batterie-Netto-Ersatzpfad die konfigurierte direkte 48-V-Ausgangsmessung verwenden.

**Abnahmekriterium** Die direkte Messung ersetzt den Ersatzpfad und wird bei fehlender Evidenz nicht mit einer gesicherten Ausgabe verwechselt.

**Quelle** [SOC-RECONCILIATION](../F-SOC-RECONCILIATION.md) Erwartungskurve bei gemessener 48-V-Lieferung

**Stand** B/R

**Prüfhinweis** [test_direct_meter_takes_priority_and_restart_requires_new_measurements](../../tests/ha/test_psu_net_discharge.py#L415)

**Anwendungsfälle** [UC-0033](#uc-0033)

**Primäre ADR** [ADR-014](#adr-014)

<a id="bm-ener-043"></a>
#### BM-ENER-043 · Zwei Einspeisefreigaben

[Quelle](04-energie.md#bm-ener-043)

**Vertrag** Der BM muss automatische vorgezogene Einspeisung nur bei aktivierter Konfigurationsoption und aktivem Laufzeitschalter ausführen.

**Abnahmekriterium** Ein ausgeschalteter Laufzeitschalter bleibt nach Neustart aus und sperrt die Automatik.

**Quelle** [FEEDIN](../F-FEEDIN.md) R7, R8

**Stand** B/R

**Prüfhinweis** [test_runtime_switch_off_survives_restart](../../tests/ha/test_feedin.py#L594)

**Anwendungsfälle** [UC-0029](#uc-0029)

**Primäre ADR** [ADR-049](#adr-049)

<a id="bm-ener-044"></a>
#### BM-ENER-044 · Bediener-Sollwert

[Quelle](04-energie.md#bm-ener-044)

**Vertrag** Der BM muss eine bestätigte fremde Sollwertänderung außerhalb der Grundwertübernahme nach BM-ENER-366 bis zur lokalen Mitternacht oder ausdrücklichen Wiederfreigabe als manuell führen.

**Abnahmekriterium** Der Bedienerwert bleibt im aktualisierten Plan wirksam und ein Einschalten des Laufzeitschalters beendet die automatische Haltezeit des Bedienereingriffs.

**Quelle** [FEEDIN](../F-FEEDIN.md) R9

**Stand** B/R

**Prüfhinweis** [test_external_override_enters_manual_mode_until_midnight](../../tests/ha/test_feedin.py#L424) · [test_feedin_rising_edge_ends_managed_manual_export_before_midnight](../../tests/ha/test_feedin.py#L2730)

**Anwendungsfälle** [UC-0029](#uc-0029), [UC-0073](#uc-0073)

**Primäre ADR** [ADR-048](#adr-048)

<a id="bm-ener-045"></a>
#### BM-ENER-045 · Herkunft vor Übernahme

[Quelle](04-energie.md#bm-ener-045)

**Vertrag** Der BM muss verzögerte eigene Sollwertmeldungen als solche behandeln.

**Abnahmekriterium** Eine verzögerte Rückmeldung eines eigenen Schreibauftrags erzeugt keine manuelle Übernahme.

**Quelle** [FEEDIN](../F-FEEDIN.md) R9

**Stand** B/R

**Prüfhinweis** [test_lagging_setpoint_state_is_not_read_as_an_override](../../tests/ha/test_feedin.py#L1087)

**Anwendungsfälle** [UC-0029](#uc-0029)

**Primäre ADR** [ADR-048](#adr-048)

<a id="bm-ener-046"></a>
#### BM-ENER-046 · Laufende Exportkorrektur

[Quelle](04-energie.md#bm-ener-046)

**Vertrag** Der BM muss Abwärtskorrekturen sofort anwenden und Aufwärtskorrekturen auf höchstens eine je Minute begrenzen.

**Abnahmekriterium** Virtuelle Zeit zeigt unmittelbaren Abwärts-Trim und gedrosselte Erhöhung.

**Quelle** [FEEDIN](../F-FEEDIN.md) R10

**Stand** B/R

**Prüfhinweis** [test_upward_trim_throttled_to_one_raise_per_minute](../../tests/ha/test_feedin.py#L313)

**Anwendungsfälle** [UC-0029](#uc-0029)

**Primäre ADR** [ADR-049](#adr-049)

<a id="bm-ener-047"></a>
#### BM-ENER-047 · Rückkehr zur Plangröße

[Quelle](04-energie.md#bm-ener-047)

**Vertrag** Der BM muss den driftenden Sollwert im normalen Planungstakt auf die Vorgabe des aktuellen Slots zurückführen.

**Abnahmekriterium** Der Sollwert wird reankert, ein zusätzlicher Reanchor im selben Intervall unterbleibt.

**Quelle** [FEEDIN](../F-FEEDIN.md) R11

**Stand** B/R

**Prüfhinweis** [test_reanchor_is_throttled_to_the_planning_interval](../../tests/ha/test_feedin.py#L1017)

**Anwendungsfälle** [UC-0029](#uc-0029)

**Primäre ADR** [ADR-049](#adr-049)

<a id="bm-ener-048"></a>
#### BM-ENER-048 · Bekannter Schutzstopp im Release

[Quelle](04-energie.md#bm-ener-048)

**Vertrag** Der BM muss bei aktivem SOC-Floor oder Schutz wegen veralteter Daten einen automatischen Sollwert von 0 W veranlassen.

**Abnahmekriterium** Ein ungestörter Schreibpfad erreicht unter jedem dieser Gründe 0 W.

**Quelle** [FEEDIN](../F-FEEDIN.md) R12

**Stand** B/R

**Prüfhinweis** [test_floor_guard_and_stale_shed_force_zero](../../tests/ha/test_feedin.py#L627)

**Anwendungsfälle** [UC-0029](#uc-0029)

**Primäre ADR** [ADR-047](#adr-047)

<a id="bm-ener-049"></a>
#### BM-ENER-049 · Gelöste Einspeisezuordnung

[Quelle](04-energie.md#bm-ener-049)

**Vertrag** Der BM muss bei entfallener Konfiguration einen BM-geführten alten Sollwert durch Nullsetzen freigeben.

**Abnahmekriterium** Entfernte Sensorzuordnung erzeugt den Nullbefehl für den zuvor BM-geführten Helfer, manueller Besitz bleibt erhalten.

**Quelle** [FEEDIN](../F-FEEDIN.md) R8, R9, [REVIEW-HARDENING](../F-REVIEW-HARDENING.md) R7

**Stand** B/R

**Prüfhinweis** [test_removing_battery_sensor_releases_owned_export_setpoint](../../tests/ha/test_feedin.py#L1239)

**Anwendungsfälle** [UC-0029](#uc-0029)

**Primäre ADR** [ADR-048](#adr-048)

<a id="bm-ener-050"></a>
#### BM-ENER-050 · Exportflattern nur aufwärts begrenzen

[Quelle](04-energie.md#bm-ener-050)

**Vertrag** Der BM muss Erhöhungen bei flatternder Planvorgabe zurückhalten.

**Abnahmekriterium** Auch während Planflattern bleibt eine Abwärtskorrektur sofort möglich.

**Quelle** [FEEDIN](../F-FEEDIN.md) R16

**Stand** B/R

**Prüfhinweis** [test_downward_trim_stays_immediate_during_plan_flap](../../tests/ha/test_feedin.py#L1206)

**Anwendungsfälle** [UC-0029](#uc-0029)

**Primäre ADR** [ADR-049](#adr-049)

<a id="bm-ener-051"></a>
#### BM-ENER-051 · Unabhängiger Schutzstopp pro Last

[Quelle](04-energie.md#bm-ener-051)

**Vertrag** Der BM muss betroffene BM-geführte Lasten bei hohem gemessenem Netzbezug unabhängig stoppen.

**Abnahmekriterium** Ein offener Schaltvorgang einer Last versperrt den Schutzstopp für eine andere Last nicht.

**Quelle** [CURRENT_CONTRACTS](../CURRENT_CONTRACTS.md) Schutzstopps, Gemessener Netzbezug, [EXECUTOR-GUARDS](../F-EXECUTOR-GUARDS.md) R12, R13

**Stand** B/R

**Prüfhinweis** [test_grid_guard_stops_independent_load_while_start_waits](../../tests/ha/test_load_grid_safety.py#L818)

**Anwendungsfälle** [UC-0029](#uc-0029)

**Primäre ADR** [ADR-018](#adr-018)

<a id="bm-ener-064"></a>
#### BM-ENER-064 · Ziel-SOC-Stopp mit Lade-Gate

[Quelle](04-energie.md#bm-ener-064)

**Vertrag** Der BM muss bei erreichtem Ziel-SOC den gesteuerten Ladepfad unabhängig von seiner laufenden Mindestzeit stoppen, wenn ein eigenes Lade-Gate vorliegt.

**Abnahmekriterium** Ziel-SOC bei aktivem Gate stoppt sofort, während ein Pfad ohne Gate die normale Mindestzeit wahrt.

**Quelle** [EXECUTOR-GUARDS](../F-EXECUTOR-GUARDS.md) R1, R3, R4

**Stand** B/R

**Prüfhinweis** [test_target_soc_stop_is_dwell_exempt_with_enable_gate](../../tests/ha/test_load_switching.py#L3782)

**Anwendungsfälle** [UC-0034](#uc-0034)

**Primäre ADR** [ADR-059](#adr-059)

<a id="bm-ener-065"></a>
#### BM-ENER-065 · Bestätigtes AUS bestimmt Neustartpause

[Quelle](04-energie.md#bm-ener-065)

**Vertrag** Der BM muss die Mindestpause nach Ziel-SOC-Stopp an die tatsächliche AUS-Bestätigung binden.

**Abnahmekriterium** Sofortiger Stopp am Ziel erlaubt keinen sofortigen Wiederstart während der Mindestpause.

**Quelle** [EXECUTOR-GUARDS](../F-EXECUTOR-GUARDS.md) R2, R4

**Stand** B/R

**Prüfhinweis** [test_target_soc_stop_min_off_still_gates_re_on](../../tests/ha/test_load_switching.py#L3846)

**Anwendungsfälle** [UC-0034](#uc-0034)

**Primäre ADR** [ADR-059](#adr-059)

<a id="bm-ener-066"></a>
#### BM-ENER-066 · Unabhängige Leistungsnormierung

[Quelle](04-energie.md#bm-ener-066)

**Vertrag** Der BM muss elektrische Leistungswerte zentral in Watt umrechnen und nicht endliche Werte oder unbekannte Einheiten verwerfen.

**Abnahmekriterium** Gültige W und kW ergeben denselben physikalischen Wert, einheitenlose Altwerte bleiben als W lesbar.

**Quelle** [REVIEW-HARDENING](../F-REVIEW-HARDENING.md) R3

**Stand** B/R

**Prüfhinweis** [test_power_units_and_invalid_numbers_at_input_boundary](../../tests/ha/test_coordinator.py#L2311)

**Anwendungsfälle** [UC-0030](#uc-0030)

**Primäre ADR** [ADR-012](#adr-012)

<a id="bm-ener-350"></a>
#### BM-ENER-350 · Widerruf vor dem Folgeversuch

[Quelle](04-energie.md#bm-ener-350)

**Vertrag** Der BM muss beim Verlust von PV- oder Eingangsevidenz die vorläufige Schaltfreigabe vor dem Folgeversuch widerrufen. Eigenständig belegte heutige Exportfreigabe gewährt keinen neuen PV-Start.

**Abnahmekriterium** Ein Evidenzwechsel während der Ausführung widerruft den vorläufigen Datensatz. Wartende Netzteil-EIN-Aufträge mit alten Eingängen und PV-Starts aus einem behaltenen Exportdatensatz werden gesperrt.

**Quelle** [F-080 A](../F-080.md#a--spezifikation-für-stabilität-und-leistung)

**Stand** B/80

**Prüfhinweis** [test_late_pv_withdrawal_revokes_tentative_authority_before_retry](../../tests/ha/test_plan_health.py#L370) · [test_late_input_loss_rejects_queued_supply_on](../../tests/ha/test_plan_health.py#L906) · [test_retained_today_export_record_cannot_fund_new_pv_starts](../../tests/ha/test_plan_health.py#L404)

**Anwendungsfälle** [UC-0035](#uc-0035)

**Weitere Prüfungen** [GAP-0015](#gap-0015)

**Primäre ADR** [ADR-011](#adr-011)

<a id="bm-ener-351"></a>
#### BM-ENER-351 · Einzelne Kanäle der Versorgungsmessung

[Quelle](04-energie.md#bm-ener-351)

**Vertrag** Die Diagnose muss PV-, Batterie- und Netzbezugsleistung den konfigurierten Rollen zuordnen und je Kanal Wert, Einheit, Alter und Ursache bei unbrauchbarer Evidenz melden.

**Abnahmekriterium** Fehlende, veraltete, unplausible oder falsch belegte PV- und ESS-Kanäle erscheinen mit ihrer Ursache. Negative Werte kennzeichnen an der Batterie Entladung und am Netz Export.

**Quelle** [F-080 A](../F-080.md#a--spezifikation-für-stabilität-und-leistung)

**Stand** B/80

**Prüfhinweis** [test_pv_rejection_is_assigned_to_the_individual_channel](../../tests/ha/test_supply_diagnostics.py#L64) · [test_duplicate_bindings_and_missing_ess_channels_remain_visible](../../tests/ha/test_supply_diagnostics.py#L97)

**Anwendungsfälle** [UC-0035](#uc-0035)

**Primäre ADR** [ADR-052](#adr-052)

<a id="bm-ener-352"></a>
#### BM-ENER-352 · Physische Rückmeldung je Quelle

[Quelle](04-energie.md#bm-ener-352)

**Vertrag** Die Prognose muss Rückmeldungen der Versorgungsaktoren getrennt von PV-Qualifikation und Netzteilschätzung anbieten.

**Abnahmekriterium** Der eigene 48-V-Rückmeldekanal meldet Frische, Herkunft und Widerspruch. Ein Aktorecho, eine Annahme oder eine zeitlich unpassende Antwort genügt nicht.

**Quelle** [F-080 A](../F-080.md#a--spezifikation-für-stabilität-und-leistung)

**Stand** B/80

**Prüfhinweis** [test_physical_48v_witness_distinguishes_state_age_and_order](../../tests/ha/test_supply_diagnostics.py#L125) · [test_knx_48v_diagnostics_do_not_use_the_actor_echo](../../tests/ha/test_supply_diagnostics.py#L164)

**Anwendungsfälle** [UC-0035](#uc-0035)

**Primäre ADR** [ADR-052](#adr-052)

**Ergänzende ADR** [ADR-099](#adr-099)

<a id="bm-ener-353"></a>
#### BM-ENER-353 · Zeitliche Bilanz der DC-Defizite

[Quelle](04-energie.md#bm-ener-353)

**Vertrag** Der BM muss die Fehlenergie des veröffentlichten Betriebsverlaufs je UTC-Intervall und Ursache angeben und ungerundet summieren. Der Widerruf ersetzt die Bilanz durch die konservative Kurve.

**Abnahmekriterium** Speicherboden und Ende der Schätzung teilen die Bilanz an der tatsächlichen Zeitgrenze. Alte aggregierte Flüsse bleiben als Stundenauflösung kenntlich. Nach Evidenzverlust stimmen die neuen Zeilen und die Summe mit der Ersatzkurve überein.

**Quelle** [F-080 A](../F-080.md#a--spezifikation-für-stabilität-und-leistung)

**Stand** B/80

**Prüfhinweis** [test_storage_limit_deficit_from_the_remaining_elapsed_forecast](../../tests/ha/test_supply_diagnostics.py#L186) · [test_legacy_slot_energy_is_split_at_expiry_through_the_autumn_fold](../../tests/ha/test_supply_diagnostics.py#L250) · [test_real_sensor_replaces_conditional_deficit_intervals_on_grid_loss](../../tests/ha/test_supply_diagnostics.py#L289)

**Anwendungsfälle** [UC-0035](#uc-0035)

**Primäre ADR** [ADR-017](#adr-017)

**Ergänzende ADR** [ADR-101](#adr-101)

<a id="bm-ener-354"></a>
#### BM-ENER-354 · Widerruf der aufgenommenen Schaltberechtigung

[Quelle](04-energie.md#bm-ener-354)

**Vertrag** Alle Teilkopien und noch wartenden Starts derselben Aufnahme müssen gemeinsam widerrufen werden. Der erste physische Last- oder Einspeiseabschnitt begrenzt die Veröffentlichung.

**Abnahmekriterium** Ersetzte Aufnahmen können keine wartenden PV-Aktoren mehr freigeben. Ein zuvor belegter Tagesexport bleibt innerhalb seiner geprüften Leistung und Frist. Die Grenze des ersten physischen Abschnitts gilt bei verspäteter Veröffentlichung und beim Entfernen einer Quelle im Betrieb mit oder ohne Reserve. Nach Ablauf der Preisfreigabe bleiben weiter benötigte Altquellen eingeschaltet. Bei der Wiederherstellung wird die wirtschaftliche Entlastung nach der Überlappung erneut geprüft. Ein erneuter Spannungsabfall verhindert das Abschalten auch bei bereits blockierter Wechselrichterlast. Nach jeder Bestätigung gilt die aktuelle Frist. Einzeln und gemeinsam gesteuerte Quellen behalten ihren Schutz auch nach Wartezeit am Aktor. Ausgetauschte Aktoren übernehmen keine frühere Freigabe. Unter der Aktivierungsschwelle bleibt das erforderliche Netzteil auch bei erwarteter PV-Leistung an.

**Quelle** [F-080 A/B](../F-080.md#ab--ergänzung-nach-prüfung-der-schaltberechtigungen)

**Stand** B/80

**Prüfhinweis** [test_two_replaced_captures_cannot_fund_waiting_pv_actors](../../tests/ha/test_plan_health.py#L481) · [test_feed_in_copy_cannot_exceed_today_proof_after_pv_returns](../../tests/ha/test_plan_health.py#L514) · [test_first_physical_period_limits_publication](../../tests/ha/test_plan_health.py#L697) · [test_manual_supply_handover_discards_candidate_before_authority](../../tests/ha/test_plan_health.py#L296) · [test_source_transfer_cannot_cross_real_load_end](../../tests/ha/test_authority_limits.py#L452) · [test_expired_price_plan_keeps_both_required_legacy_sources_on](../../tests/ha/test_authority_limits.py#L201) · [test_source_recovery_rechecks_economic_permission_after_overlap](../../tests/ha/test_authority_limits.py#L240) · [test_live_voltage_protection_blocks_queued_source_removal](../../tests/ha/test_authority_limits.py#L327) · [test_source_recovery_rechecks_dc48_after_confirmation](../../tests/ha/test_authority_limits.py#L402) · [test_legacy_off_rechecks_physical_support_and_wiring](../../tests/ha/test_authority_limits.py#L97) · [test_coordinated_transfer_does_not_dispatch_old_binding_after_overlap](../../tests/ha/test_authority_limits.py#L167) · [test_legacy_protective_soc_overrides_pv_based_off](../../tests/ha/test_support_switching.py#L237) · [test_coordinate_recovery_with_only_the_psu_rechecks_report](../../tests/ha/test_authority_guard_edges.py#L45) · [test_waiting_manual_parallel_psu_toggle_uses_its_bound_relay](../../tests/ha/test_authority_guard_edges.py#L108) · [test_late_off_recovers_only_a_physically_needed_source](../../tests/ha/test_legacy_supply_protection.py#L109) · [test_unreliable_soc_after_lock_wait_does_not_authorize_psu_off](../../tests/ha/test_legacy_supply_protection.py#L241) · [test_reloaded_parallel_legacy_source_keeps_its_physical_soc_protection](../../tests/ha/test_legacy_supply_protection.py#L275) · [test_economic_legacy_start_still_observes_switch_interval](../../tests/ha/test_legacy_supply_protection.py#L298) · [test_stale_native_off_does_not_authorize_protection_for_foreign_feedback](../../tests/ha/test_legacy_supply_protection.py#L334) · [test_protection_requires_a_confirmed_off_report](../../tests/ha/test_authority_guard_edges.py#L365) · [test_legacy_recovery_checks_report_need_and_owner_after_lock_wait](../../tests/ha/test_authority_guard_edges.py#L387) · [test_parallel_psu_rechecks_fresh_soc_immediately_before_off_dispatch](../../tests/ha/test_authority_guard_edges.py#L428) · [test_off_reply_must_be_qualified_and_preserve_manual_precedence](../../tests/ha/test_legacy_supply_protection.py#L412) · [test_reloaded_off_permission_is_bound_to_original_converter](../../tests/ha/test_legacy_supply_protection.py#L543) · [test_registered_parallel_psu24_requires_qualified_feedback_before_economic_off](../../tests/ha/test_legacy_supply_protection.py#L688) · [test_parallel_dc24_off_books_only_dispatched_switches](../../tests/ha/test_legacy_supply_protection.py#L797) · [test_expired_pv_retry_requires_the_live_confirmed_48v_path](../../tests/ha/test_pv_takeover.py#L949) · [test_waiting_load_rechecks_plan_evidence_during_cascade](../../tests/ha/test_plan_health.py#L1288) · [test_coordinate_hold_restores_48v_only_with_current_physical_authority](../../tests/ha/test_pv_takeover.py#L1040) · [test_pv_retry_48v_permission_expires_from_the_confirmed_off_attempt](../../tests/ha/test_pv_takeover.py#L1078) · [test_waiting_economic_source_switch_revalidates_current_plan_evidence](../../tests/ha/test_source_plan_evidence.py#L62) · [test_live_inverter_rechecks_published_price_and_profile_evidence](../../tests/ha/test_live_ac_runtime.py#L705) · [test_pv_source_release_needs_current_dc_forecast_or_measured_demand](../../tests/ha/test_source_plan_evidence.py#L296) · [test_legacy_revoked_psu_off_ack_requires_new_confirmed_overlap](../../tests/ha/test_soc_coordinate_corrections.py#L233) · [test_legacy_revoked_source_await_preserves_the_previously_confirmed_supply](../../tests/ha/test_soc_coordinate_corrections.py#L100) · [test_voltage_cutoff_revoked_during_ac_block_keeps_switch_interval](../../tests/ha/test_startup_sources.py#L275)

**Anwendungsfälle** [UC-0035](#uc-0035)

**Weitere Prüfungen** [GAP-0015](#gap-0015)

**Primäre ADR** [ADR-011](#adr-011)

<a id="bm-ener-355"></a>
#### BM-ENER-355 · Begrenzung des laufenden und übergebenen Exports

[Quelle](04-energie.md#bm-ener-355)

**Vertrag** Der laufende Export muss beim Verlust der Deckung sofort auf die noch belegte Tagesleistung oder den bestehenden Schutzstopp zurückgehen. Eine übergebene Reduktion muss vor und nach Bestätigung innerhalb beider Leistungsgrenzen bleiben und die neue Frist beachten.

**Abnahmekriterium** Die verspätete Rückmeldung verlängert die Preis- oder Einspeisefrist nicht. Ein Verlust an PV-Evidenz kürzt sofort den aktiven Exportüberschuss. Dieselbe negative Batteriemeldung löst bei Schnellpfad und Folgeplanung nur eine Kürzung aus. Ausgelöste zu hohe Aufträge werden nach ihrer Bestätigung gestoppt. Eine wartende Kürzung gilt am betroffenen Sollwert. Ohne automatischen Besitz unterbleibt der Befehl. Eine Reduktion berücksichtigt auch einen inzwischen gefallenen Istwert, eine engere Deckungsgrenze und einen ausgetauschten Sollwertgeber.

**Quelle** [Nachtrag A](../F-080.md#nachtrag-a--einheitliche-grenze-aller-berechtigungen)

**Stand** B/80

**Prüfhinweis** [test_confirmed_handover_reduction_keeps_new_expiry](../../tests/ha/test_authority_limits.py#L518) · [test_pv_loss_immediately_reduces_running_export](../../tests/ha/test_authority_limits.py#L625) · [test_negative_report_is_trimmed_once_across_fast_pass_and_retry](../../tests/ha/test_authority_limits.py#L906) · [test_pv_reduction_stays_below_confirmed_export_during_booking](../../tests/ha/test_authority_limits.py#L659) · [test_unknown_setpoint_requires_a_stop_only_when_evidence_is_lost](../../tests/ha/test_feedin_pv_limits.py#L57) · [test_pv_event_stops_an_expired_permission_without_waiting_for_its_timer](../../tests/ha/test_feedin_pv_limits.py#L93) · [test_lost_pv_does_not_command_a_helper_without_automatic_exposure](../../tests/ha/test_feedin_pv_limits.py#L112) · [test_over_limit_export_already_sent_is_stopped_after_its_acknowledgment](../../tests/ha/test_feedin_pv_limits.py#L150) · [test_pv_event_checks_the_queued_reduction_for_this_helper](../../tests/ha/test_feedin_pv_limits.py#L194) · [test_pv_revocation_does_not_transfer_export_authority_between_helpers](../../tests/ha/test_authority_limits.py#L721) · [test_pv_reduction_rechecks_feedback_before_starting_a_booking](../../tests/ha/test_authority_limits.py#L744) · [test_new_lower_cap_cancels_booked_export_before_dispatch](../../tests/ha/test_authority_limits.py#L771) · [test_unload_keeps_stop_obligation_without_rearming_reduction_deadline](../../tests/ha/test_authority_guard_edges.py#L251) · [test_empty_plan_can_only_release_existing_export](../../tests/ha/test_authority_guard_edges.py#L317) · [test_feedin_rechecks_profile_through_durable_booking](../../tests/ha/test_feedin_pv_limits.py#L245) · [test_running_export_rechecks_profile_before_requesting_refresh](../../tests/ha/test_feedin_pv_limits.py#L326) · [test_feed_in_reduction_transfers_authority_only_on_timely_confirmation](../../tests/ha/test_feedin.py#L2277) · [test_retired_export_can_only_reduce_with_both_plans](../../tests/ha/test_plan_health.py#L570)

**Anwendungsfälle** [UC-0029](#uc-0029)

**Weitere Prüfungen** [GAP-0015](#gap-0015)

**Primäre ADR** [ADR-049](#adr-049)

<a id="bm-ener-356"></a>
#### BM-ENER-356 · Hysterese der regulären AC-Ladesperre

[Quelle](04-energie.md#bm-ener-356)

**Vertrag** Die reguläre Steuerung muss nach zehn durchgehenden Sekunden über 70 W Bezug sperren und nach fünf durchgehenden Sekunden unter 0 W freigeben.

**Abnahmekriterium** Die Grenzen gelten strikt. Dazwischen bleibt die letzte Entscheidung wirksam. Lücken, Gegensignale und rückläufige Zeit unterbrechen die Dauer.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_clock_reversal_restarts_guard_timing](../../tests/core/test_grid_charge_plan.py#L454) · [test_guard_uses_strict_thresholds_and_exact_continuous_durations](../../tests/core/test_grid_charge_plan.py#L430) · [test_invalid_power_unsets_the_pending_guard_timer](../../tests/core/test_grid_charge_plan.py#L446)

**Anwendungsfälle** [UC-0069](#uc-0069)

**Primäre ADR** [ADR-117](#adr-117)

<a id="bm-ener-357"></a>
#### BM-ENER-357 · Unabhängige Schutzprüfung

[Quelle](04-energie.md#bm-ener-357)

**Vertrag** Die Netzladesteuerung muss bei Start, an relevanten Signalflanken und spätestens alle 30 Sekunden prüfen.

**Abnahmekriterium** Zielstand und Störungen werden auch bei fehlender PV-Prognose verarbeitet. Fehler im eigenen Lauf widerrufen laufende Erlaubnisse.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_price_window_waits_for_selected_tariff_and_limit_releases_without_pv](../../tests/ha/test_grid_charge.py#L524) · [test_runtime_failure_withdraws_active_permission_and_clears_ess_request](../../tests/ha/test_grid_charge.py#L2099) · [test_start_restores_only_valid_bound_order_and_tracks_soc_events](../../tests/ha/test_grid_charge.py#L660)

**Anwendungsfälle** [UC-0069](#uc-0069)

**Primäre ADR** [ADR-117](#adr-117)

<a id="bm-ener-358"></a>
#### BM-ENER-358 · Befristete Freigabe der Hauptspeicherladung

[Quelle](04-energie.md#bm-ener-358)

**Vertrag** Nur ein zur Ausführung berechtigter Hauptspeicherauftrag darf die reguläre AC-Ladesperre vorübergehend öffnen.

**Abnahmekriterium** Der Bezug wird erst nach bestätigter Öffnung angefordert. Ausbleibende Rückmeldung verhindert die Anforderung und begrenzt Wiederholungen.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_unconfirmed_interlock_never_dispatches_charge_and_limits_retry](../../tests/ha/test_grid_control.py#L365) · [test_unseen_interlock_release_requires_a_new_blocked_report](../../tests/ha/test_grid_control.py#L482)

**Anwendungsfälle** [UC-0070](#uc-0070)

**Weitere Prüfungen** [GAP-0019](#gap-0019)

**Primäre ADR** [ADR-118](#adr-118)

<a id="bm-ener-359"></a>
#### BM-ENER-359 · Bestätigter Bezugssollwert

[Quelle](04-energie.md#bm-ener-359)

**Vertrag** Beim Start, während der Ladung und bei der Rückgabe muss der Manager die optionale AC-Korrektur vom angeforderten Sollwert abziehen. Ohne Zuordnung oder bei fehlender, ungeeigneter, nicht verfügbarer, ungültiger oder zu alter Messung setzt er die Korrektur mit 0 W an.

**Abnahmekriterium** Eine nutzbare Korrektur gilt bis einschließlich 30 Sekunden mit ihrem Vorzeichen und wird nach Erholung wieder verwendet. Die tatsächliche ESS-Rückmeldung muss höchstens 65 Sekunden alt sein und darf höchstens 1 W vom erwarteten Wert abweichen. Ein unbestätigter Sollwert oder fehlende Ladeleistung verhindert den laufenden Ladezustand. Nach ausbleibender Ladeleistung endet der Startversuch. Eine unbestätigte Rücknahme bleibt offen.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_confirmed_charge_modulation_does_not_trigger_start_timeout](../../tests/ha/test_grid_charge.py#L2810) · [test_main_order_faults_if_charger_power_never_appears](../../tests/ha/test_grid_charge.py#L501) · [test_main_import_waits_for_confirmed_interlock_and_corrected_ess_readback](../../tests/ha/test_grid_control.py#L207) · [test_unsafe_or_unconfirmed_import_cannot_be_reported_as_running](../../tests/ha/test_grid_control.py#L394) · [test_main_import_applies_recovered_correction_until_it_expires](../../tests/ha/test_grid_control.py#L281) · [test_main_import_uses_zero_for_unusable_correction_and_waits_for_ess](../../tests/ha/test_grid_control.py#L259) · [test_main_stop_with_failed_correction_requires_fresh_ess_zero](../../tests/ha/test_grid_control.py#L304) · [test_positive_baseline_allows_main_order_and_restores_after_ess_confirmation](../../tests/ha/test_grid_charge.py#L2412) · [test_positive_baseline_keeps_protection_until_independent_feedback](../../tests/ha/test_grid_control.py#L601) · [test_positive_baseline_returns_exact_kw_after_restart](../../tests/ha/test_grid_control.py#L572) · [test_ess_readback_cannot_also_confirm_its_own_correction](../../tests/ha/test_grid_control.py#L818)

**Anwendungsfälle** [UC-0070](#uc-0070)

**Weitere Prüfungen** [GAP-0019](#gap-0019)

**Primäre ADR** [ADR-118](#adr-118)

<a id="bm-ener-360"></a>
#### BM-ENER-360 · Exklusive Hoheit über Bezug und Export

[Quelle](04-energie.md#bm-ener-360)

**Vertrag** Bezug und Einspeisung müssen sich den geführten Sollwert exklusiv teilen.

**Abnahmekriterium** Ein unerledigter Exportstopp verhindert Bezug. Auch während eines eigenen Bezugs muss ein nachweislich widerrufener eigener Export auf 0 W gestoppt werden. Eine bestehende positive Vorgabe darf nur bei Übereinstimmung mit dem wirksamen Grundsollwert für eine Ladung übernommen werden. Die Einspeisesteuerung lässt diese Vorgabe im Leerlauf bestehen. Bis zur bestätigten Rückgabe bleibt der Export gesperrt.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_cancel_keeps_import_exclusive_until_ess_confirms_zero](../../tests/ha/test_grid_charge.py#L779) · [test_unsafe_or_unconfirmed_import_cannot_be_reported_as_running](../../tests/ha/test_grid_control.py#L394) · [test_unseen_import_is_countermanded_with_new_zero_reports](../../tests/ha/test_grid_control.py#L451) · [test_delayed_ess_zero_with_open_order_resumes_without_event_chatter](../../tests/ha/test_grid_charge.py#L2921) · [test_matching_grid_baseline_preserves_existing_manual_hold](../../tests/ha/test_feedin.py#L2620) · [test_positive_grid_baseline_blocks_export_after_durable_booking](../../tests/ha/test_feedin.py#L2799) · [test_positive_grid_baseline_keeps_delayed_export_stop](../../tests/ha/test_feedin.py#L2752) · [test_positive_grid_baseline_protects_setpoint_from_feedin](../../tests/ha/test_feedin.py#L2584) · [test_positive_baseline_gates_orders_without_rewriting_idle_setpoint](../../tests/ha/test_grid_charge.py#L2449) · [test_positive_baseline_does_not_dispatch_at_or_below_baseline](../../tests/ha/test_grid_control.py#L646) · [test_revoked_export_echo_stops_during_owned_import](../../tests/ha/test_feedin.py#L2829) · [test_positive_baseline_rechecks_export_stop_and_helper_steps_during_booking](../../tests/ha/test_grid_control.py#L724)

**Anwendungsfälle** [UC-0070](#uc-0070)

**Primäre ADR** [ADR-118](#adr-118)

<a id="bm-ener-361"></a>
#### BM-ENER-361 · Besitz bei Rückgabe beachten

[Quelle](04-energie.md#bm-ener-361)

**Vertrag** Bei Rückgabe des Bezugssollwerts und der AC-Ladesperre muss der Manager tatsächliche Aktorrückmeldungen und belegte manuelle Eingriffe beachten.

**Abnahmekriterium** Der Manager gibt einen eigenen erhöhten Bezug auf den zuvor übernommenen Grundsollwert zurück. Ohne Einstellung sind das 0 W. Ein reiner Zusatzauftrag belässt den Helfer unverändert. Eine unabhängig bestätigte externe Rücknahme auf 0 W darf den Bezug beenden, ohne den Helfer wieder anzuheben. Nicht zuordenbare Änderungen halten die Pflicht offen. Bei eigener Rückgabe gilt die letzte reguläre Sperrentscheidung unter Beachtung manueller Verschärfungen. Eine während des eigenen positiven Sollwerts erkannte manuelle Sperre beendet den zugehörigen Hauptauftrag auch beim Wiederanlauf. Die Sperre bleibt bei Rückgabe bis zu einer neuen vollen Freigabedauer bestehen. Eine belegte eigene vorläufige Schutzsperre wird bei der Rückgabe weiterhin als eigener Befehl behandelt. Der Zustand einer früheren Ladesperren-Automation sperrt weder Ladeauftrag noch eigene Rückstellung.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_existing_foreign_import_setpoint_is_neither_replaced_nor_zeroed](../../tests/ha/test_grid_charge.py#L2396) · [test_external_zero_ends_the_paid_order_without_another_start_request](../../tests/ha/test_grid_charge.py#L2786) · [test_main_import_waits_for_confirmed_interlock_and_corrected_ess_readback](../../tests/ha/test_grid_control.py#L207) · [test_regular_restoration_ignores_legacy_automation_state](../../tests/ha/test_grid_control.py#L440) · [test_release_preserves_manual_owner_but_waits_on_unattributed_changes](../../tests/ha/test_grid_control.py#L426) · [test_manual_interlock_block_survives_end_of_grid_override](../../tests/ha/test_grid_control.py#L504) · [test_main_order_ignores_legacy_automation_state](../../tests/ha/test_grid_charge.py#L2144) · [test_own_protection_block_allows_regular_release_after_restart](../../tests/ha/test_grid_control.py#L526) · [test_restart_cancels_active_main_order_after_manual_interlock_block](../../tests/ha/test_grid_charge.py#L818) · [test_restart_keeps_active_main_order_after_own_protection_block](../../tests/ha/test_grid_charge.py#L860) · [test_positive_baseline_allows_main_order_and_restores_after_ess_confirmation](../../tests/ha/test_grid_charge.py#L2412) · [test_positive_baseline_gates_orders_without_rewriting_idle_setpoint](../../tests/ha/test_grid_charge.py#L2449) · [test_positive_baseline_keeps_protection_until_independent_feedback](../../tests/ha/test_grid_control.py#L601) · [test_positive_baseline_preserves_setpoint_changed_during_booking](../../tests/ha/test_grid_control.py#L622) · [test_positive_baseline_accepts_confirmed_external_zero_without_raising_it](../../tests/ha/test_grid_control.py#L752) · [test_positive_baseline_does_not_restore_confirmed_modulation_predecessor](../../tests/ha/test_grid_control.py#L660) · [test_positive_baseline_waits_for_new_zero_reports_after_unseen_import](../../tests/ha/test_grid_control.py#L773) · [test_positive_baseline_countermands_unseen_modulation_before_releasing_ess](../../tests/ha/test_grid_control.py#L693) · [test_direct_helper_baseline_round_trip_and_restart](../../tests/ha/test_grid_charge.py#L2956) · [test_grid_journal_write_failure_preserves_main_protective_stop](../../tests/ha/test_grid_charge.py#L1890) · [test_disabled_grid_orders_still_withdraw_previous_import_with_read_only_journal](../../tests/ha/test_grid_charge.py#L2270)

**Anwendungsfälle** [UC-0070](#uc-0070), [UC-0073](#uc-0073)

**Primäre ADR** [ADR-118](#adr-118)

<a id="bm-ener-362"></a>
#### BM-ENER-362 · Rückstellung über Neustart und Bindungswechsel

[Quelle](04-energie.md#bm-ener-362)

**Vertrag** Eine offene Rückstellpflicht für den Hauptspeicher muss dieselbe Anlage auch nach einem Neustart mit abgewählter Netzladung und abgewählter regulärer Schalthoheit weiter schützen.

**Abnahmekriterium** Eigener Bezug und Sperrenübernahme werden an den nachweislich gleichen Stellrollen bestätigt zurückgenommen. Für eine offene Rückgabe zählt der bei der Übernahme gesicherte Grundsollwert. Ein alter Eintrag ohne Grundsollwert verwendet 0 W. Bis zur Quittung bleibt die Schutzsperre wirksam und die Laufzeit führt ausschließlich ihre Rückstellung aus, solange beide Freigaben abgewählt sind. Ersatzaktoren erhalten keine alten Befehlsrechte. Ein wegen manueller Sperre beendeter Hauptauftrag bleibt auch nach bestätigter Rücknahme beendet. Eine eigene vorläufige Schutzsperre erlaubt die erneute Prüfung des gespeicherten Auftrags.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_restart_pays_down_prior_import_before_new_permission](../../tests/ha/test_grid_charge.py#L796) · [test_restart_with_active_order_waits_for_confirmed_ess_zero](../../tests/ha/test_grid_charge.py#L2743) · [test_revocation_after_durable_booking_preserves_prior_request_for_recovery](../../tests/ha/test_grid_charge.py#L2499) · [test_restart_recovers_stop_obligation_only_for_same_actors](../../tests/ha/test_grid_control.py#L341) · [test_restart_preserves_unconfirmed_ess_zero_across_successive_restarts](../../tests/ha/test_grid_control.py#L549) · [test_start_restores_only_owned_interlock_without_takeover](../../tests/ha/test_grid_charge.py#L2183) · [test_disabled_runtime_recovers_journal_until_ess_confirms_zero](../../tests/ha/test_grid_charge.py#L2230) · [test_disabled_runtime_does_not_restore_journal_to_changed_actors](../../tests/ha/test_grid_charge.py#L2309) · [test_disabled_runtime_retains_protective_stop_with_missing_readback](../../tests/ha/test_grid_charge.py#L2335) · [test_restart_cancels_active_main_order_after_manual_interlock_block](../../tests/ha/test_grid_charge.py#L818) · [test_restart_keeps_active_main_order_after_own_protection_block](../../tests/ha/test_grid_charge.py#L860) · [test_positive_baseline_binding_change_discards_stored_order](../../tests/ha/test_grid_charge.py#L2477) · [test_positive_baseline_returns_exact_kw_after_restart](../../tests/ha/test_grid_control.py#L572) · [test_positive_baseline_restart_reduces_owned_setpoint_without_configured_readback](../../tests/ha/test_grid_control.py#L799) · [test_grid_charge_baseline_change_cancels_order_when_reload_waits](../../tests/ha/test_grid_settings.py#L185)

**Anwendungsfälle** [UC-0070](#uc-0070)

**Primäre ADR** [ADR-119](#adr-119)

<a id="bm-ener-363"></a>
#### BM-ENER-363 · Einmaliges Ziel am bestätigten SOC

[Quelle](04-energie.md#bm-ener-363)

**Vertrag** Der Hauptspeicherauftrag muss bei bestätigtem Erreichen des Ziel-SOC endgültig enden und seine temporären Stellgrößen zurückgeben.

**Abnahmekriterium** Ein ungültiger SOC beendet den Auftrag nicht als erfüllt. Nach dem Abschluss führt ein späterer Rückgang des SOC nicht zum Wiederanlauf.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_main_charge_completes_only_at_live_soc_then_restores_interlock](../../tests/ha/test_grid_charge.py#L458)

**Anwendungsfälle** [UC-0070](#uc-0070)

**Primäre ADR** [ADR-119](#adr-119)

<a id="bm-ener-364"></a>
#### BM-ENER-364 · Vorrang bestehender Hauptspeicherschutzregeln

[Quelle](04-energie.md#bm-ener-364)

**Vertrag** Ein Hauptspeicherauftrag muss bestehenden Netz-, BMS-, Leistungs- und Besitzschutz beachten.

**Abnahmekriterium** Bei aktivem Schutz, konkurrierender Kalibrierung oder fremdem Sollwertbesitz wird kein eigener Bezugsbefehl versandt.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_main_order_respects_existing_safety_and_actor_ownership](../../tests/ha/test_grid_charge.py#L2126)

**Anwendungsfälle** [UC-0070](#uc-0070)

**Primäre ADR** [ADR-118](#adr-118)

<a id="bm-ener-365"></a>
#### BM-ENER-365 · Bestätigte Entladesperre beim Zusatzspeicher

[Quelle](04-energie.md#bm-ener-365)

**Vertrag** Die AC-Entladung des Hauptspeichers muss entlang des aktiven Zusatzladepfads bestätigt gesperrt bleiben.

**Abnahmekriterium** Vor Bestätigung steht der Zusatzpfad still. Netzverlust widerruft den eigenen Ladepfad. Die Sperre wird nach dem bestätigten Ende des letzten Pfads freigegeben.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_portable_charge_waits_for_confirmed_discharge_block_and_stops_on_grid_loss](../../tests/ha/test_grid_charge.py#L419) · [test_recommendation_only_storage_does_not_inhibit_house_discharge](../../tests/ha/test_grid_charge.py#L2877) · [test_failed_portable_stop_still_withdraws_main_ess_request](../../tests/ha/test_grid_charge.py#L2890)

**Anwendungsfälle** [UC-0071](#uc-0071)

**Weitere Prüfungen** [GAP-0019](#gap-0019)

**Primäre ADR** [ADR-120](#adr-120)

<a id="bm-ener-366"></a>
#### BM-ENER-366 · Grundsollwert direkt vorgeben

[Quelle](04-energie.md#bm-ener-366)

**Vertrag** Bei aktiver Netzladefreigabe oder übernommener Ladesperre muss der Manager gültige direkte Benutzereingaben ab 0 W am zugeordneten AC-Eingabehelfer dauerhaft als Grundsollwert übernehmen.

**Abnahmekriterium** Eine numerische Änderung in W oder kW mit direktem Nutzerkontext ersetzt die Vorgabe einschließlich 0 W und übersteht einen Neustart derselben Bindung. Es gelten die Grenzen aus BM-ANL-031. Ohne Eingabe gilt die konfigurierte Vorgabe. Startwerte, eigene Befehle, Automationen und reine Attributmeldungen ändern sie nicht.

**Quelle** [Direkte Eingabe](../F-GRID-CHARGE.md#grundsollwert-bei-netzbezug)

**Stand** B/L

**Prüfhinweis** [test_direct_setpoint_keeps_import_baseline_and_zero_releases_manual_export](../../tests/ha/test_feedin.py#L2659) · [test_direct_helper_baseline_round_trip_and_restart](../../tests/ha/test_grid_charge.py#L2956) · [test_direct_helper_baseline_survives_enabling_paid_orders](../../tests/ha/test_grid_charge.py#L2990) · [test_direct_helper_rejects_bad_provenance_and_targets](../../tests/ha/test_grid_charge.py#L3068) · [test_direct_helper_edit_before_start_preserves_existing_journal](../../tests/ha/test_grid_charge.py#L3173) · [test_direct_helper_ignores_startup_and_non_numeric_reports](../../tests/ha/test_grid_charge.py#L3212)

**Anwendungsfälle** [UC-0073](#uc-0073)

**Primäre ADR** [ADR-118](#adr-118)

<a id="bm-ener-367"></a>
#### BM-ENER-367 · Vorübergehende Einspeisung

[Quelle](04-energie.md#bm-ener-367)

**Vertrag** Eine direkte negative Eingabe am selben Helfer muss den gespeicherten Grundwert erhalten und der manuellen Frist aus BM-ENER-044 folgen.

**Abnahmekriterium** Nach Fristende oder ausdrücklicher Wiederfreigabe kehrt der unverändert zuordenbare Helfer auf den letzten gültigen Grundwert zurück. Bei neuerer Eingabe, unklarer Zuordnung oder entzogener Freigabe darf die alte Rückgabe keinen Wert überschreiben. Ein Neustart verlängert die Frist nicht.

**Quelle** [Direkte Eingabe](../F-GRID-CHARGE.md#grundsollwert-bei-netzbezug)

**Stand** B/L

**Prüfhinweis** [test_direct_export_returns_to_baseline_at_midnight_with_feedin_disabled](../../tests/ha/test_feedin.py#L2698) · [test_direct_setpoint_keeps_import_baseline_and_zero_releases_manual_export](../../tests/ha/test_feedin.py#L2659) · [test_feedin_rising_edge_ends_managed_manual_export_before_midnight](../../tests/ha/test_feedin.py#L2730) · [test_direct_helper_temporary_export_hands_back_only_owned_value](../../tests/ha/test_grid_charge.py#L3013) · [test_direct_helper_discards_invalid_manual_journal](../../tests/ha/test_grid_charge.py#L3244) · [test_direct_helper_holds_automation_until_return_echo](../../tests/ha/test_grid_charge.py#L3268) · [test_direct_helper_new_zero_survives_late_return_echo](../../tests/ha/test_grid_charge.py#L3374) · [test_direct_helper_rechecks_ownership_after_booking_return](../../tests/ha/test_grid_charge.py#L3292) · [test_direct_helper_expiry_respects_withdrawn_permission](../../tests/ha/test_grid_charge.py#L3584) · [test_direct_helper_pending_return_does_not_resume_after_ha_restart](../../tests/ha/test_grid_charge.py#L3522) · [test_direct_helper_retries_failed_return_with_same_command](../../tests/ha/test_grid_charge.py#L3486) · [test_direct_helper_edit_before_start_revokes_journalled_return](../../tests/ha/test_grid_charge.py#L3601)

**Anwendungsfälle** [UC-0073](#uc-0073)

**Primäre ADR** [ADR-118](#adr-118)

<a id="bm-ener-368"></a>
#### BM-ENER-368 · Vorrang einer direkten Eingabe

[Quelle](04-energie.md#bm-ener-368)

**Vertrag** Eine direkte manuelle Änderung des AC-Helfers muss alle bereits begonnenen Netzladeaufträge dauerhaft abbrechen.

**Abnahmekriterium** Auch beim Start und bei parallelen Haupt- und Zusatzaufträgen erlöschen die Ladefreigaben. Der Manager gibt eigene Ladewege sicher zurück und lässt den eingegebenen Wert bestehen. Ein verspäteter eigener Bezug darf eine neuere Nullvorgabe nicht anheben. Bei negativer Eingabe darf der Manager diesen Bezug auf 0 W stoppen. Aufträge mit zukünftigem Beginn bleiben geplant.

**Quelle** [Direkte Eingabe](../F-GRID-CHARGE.md#grundsollwert-bei-netzbezug)

**Stand** B/L

**Prüfhinweis** [test_direct_helper_cancels_started_orders_preserves_future_window](../../tests/ha/test_grid_charge.py#L3091) · [test_direct_helper_during_delayed_import_repairs_only_own_echo](../../tests/ha/test_grid_charge.py#L3128) · [test_direct_helper_edit_before_start_preserves_existing_journal](../../tests/ha/test_grid_charge.py#L3173) · [test_direct_helper_external_zero_clears_old_control_after_restart](../../tests/ha/test_grid_charge.py#L3426) · [test_direct_helper_late_import_after_manual_ess_feedback](../../tests/ha/test_grid_charge.py#L3321) · [test_direct_helper_new_zero_survives_late_return_echo](../../tests/ha/test_grid_charge.py#L3374) · [test_direct_helper_revokes_unsent_import_booking_without_stale_owner](../../tests/ha/test_grid_charge.py#L3551) · [test_direct_helper_edit_before_start_revokes_journalled_return](../../tests/ha/test_grid_charge.py#L3601) · [test_manual_grid_cancellation_releases_even_from_action_with_unwritable_journal](../../tests/ha/test_grid_charge.py#L2074)

**Anwendungsfälle** [UC-0073](#uc-0073)

**Primäre ADR** [ADR-118](#adr-118)

### 05 Verbraucher

<a id="bm-last-001"></a>
#### BM-LAST-001 · Planung bei ausgefallenem Pflichtsensor

[Quelle](05-verbraucher.md#bm-last-001)

**Vertrag** Der Battery Manager muss eine Last aus der planbaren Menge nehmen, wenn die für diese Last aktivierte Pflichtmessung keinen bestätigten endlichen Messwert ab 0 W liefert.

**Abnahmekriterium** Bei fehlendem, nicht numerischem, negativem, geschätztem oder wiederhergestelltem Wert oder bei `unknown` beziehungsweise `unavailable` ist die Last als unverfügbar eingestuft. NaN und positive Unendlichkeit sind ebenfalls ungültig.

**Quelle** AV, LS

**Stand** B/L

**Prüfhinweis** [test_independent_meter_and_optional_power_feedback](../../tests/ha/test_load_availability.py#L21) · [test_power_feedback_opt_in_requires_usable_reading](../../tests/ha/test_load_availability.py#L49)

**Anwendungsfälle** [UC-0036](#uc-0036)

**Primäre ADR** [ADR-055](#adr-055)

<a id="bm-last-002"></a>
#### BM-LAST-002 · Optionale Leistungsmessung

[Quelle](05-verbraucher.md#bm-last-002)

**Vertrag** Der Battery Manager muss bei ausgeschalteter Pflichtmessung eine Last auch ohne eigenen Leistungsmesswert anhand der übrigen Freigaben bewerten.

**Abnahmekriterium** Ohne eigenen Leistungsmesswert bleibt bei gültiger separater Freigabe eine aktive Empfehlung möglich.

**Quelle** AV, LS

**Stand** B/L

**Prüfhinweis** TV · [test_independent_meter_and_optional_power_feedback](../../tests/ha/test_load_availability.py#L21)

**Anwendungsfälle** [UC-0036](#uc-0036)

**Primäre ADR** [ADR-055](#adr-055)

<a id="bm-last-003"></a>
#### BM-LAST-003 · Bindende Verfügbarkeitsentität

[Quelle](05-verbraucher.md#bm-last-003)

**Vertrag** Der Battery Manager muss die zugeordnete Verfügbarkeitsentität als von der Leistungsmessung unabhängige Freigabe anwenden.

**Abnahmekriterium** Fehlend, `off`, `unknown`, `unavailable` sowie geschätzte oder wiederhergestellte Zustände sperren die Last. Gültige Zustände wie `on` oder der numerische Messwert 0 W bestehen die Prüfung. Ein gültiger Pflichtmesswert hebt eine Sperre der Verfügbarkeitsentität nicht auf.

**Quelle** AV, LS

**Stand** B/L

**Prüfhinweis** [test_independent_meter_and_optional_power_feedback](../../tests/ha/test_load_availability.py#L21) · [test_power_feedback_opt_in_requires_usable_reading](../../tests/ha/test_load_availability.py#L49)

**Anwendungsfälle** [UC-0036](#uc-0036)

**Primäre ADR** [ADR-055](#adr-055)

<a id="bm-last-004"></a>
#### BM-LAST-004 · Voreinstellung der Pflichtmessung

[Quelle](05-verbraucher.md#bm-last-004)

**Vertrag** Die Konfiguration muss die Pflichtmessung standardmäßig deaktivieren.

**Abnahmekriterium** Beim Anlegen einer Last ist die Voreinstellung Aus.

**Quelle** AV, LS

**Stand** B/L

**Prüfhinweis** TK · [test_load_requires_mapped_power_sensor_when_outage_blocks_load](../../tests/ha/test_config_flow.py#L2864)

**Anwendungsfälle** [UC-0036](#uc-0036)

**Primäre ADR** [ADR-055](#adr-055)

<a id="bm-last-005"></a>
#### BM-LAST-005 · Gültigkeit bei unverändertem Messwert

[Quelle](05-verbraucher.md#bm-last-005)

**Vertrag** Der Battery Manager muss einen bestätigten, gleichbleibenden Pflichtmesswert bis zu einer Zustandsänderung als gültig behandeln.

**Abnahmekriterium** Ein bestätigter Wert bleibt bei fortschreitender Uhr gültig. Die Meldung `unavailable` sperrt ihn sofort.

**Quelle** LS

**Stand** B/L

**Prüfhinweis** [test_independent_meter_and_optional_power_feedback](../../tests/ha/test_load_availability.py#L21) · [test_power_feedback_opt_in_requires_usable_reading](../../tests/ha/test_load_availability.py#L49) · [test_required_zero_power_feedback_stays_valid_until_unavailable](../../tests/ha/test_load_availability.py#L80)

**Anwendungsfälle** [UC-0036](#uc-0036)

**Primäre ADR** [ADR-055](#adr-055)

<a id="bm-last-006"></a>
#### BM-LAST-006 · Widerruf beim Ausfall

[Quelle](05-verbraucher.md#bm-last-006)

**Vertrag** Der Battery Manager muss beim Ausfall einer bindenden Freigabe eine bestehende aktive Empfehlung als inaktiv veröffentlichen.

**Abnahmekriterium** Nach Entfernen der Freigabeentität stehen `available` und `active` für die Last auf falsch, während die vorherige Planung noch vorliegt.

**Quelle** AV, LS

**Stand** B/L

**Prüfhinweis** TV · [test_availability_loss_stops_owned_run_and_preserves_foreign_input](../../tests/ha/test_load_availability.py#L185)

**Anwendungsfälle** [UC-0036](#uc-0036)

**Primäre ADR** [ADR-056](#adr-056)

<a id="bm-last-007"></a>
#### BM-LAST-007 · Ausstehender Start

[Quelle](05-verbraucher.md#bm-last-007)

**Vertrag** Die Ausführung muss eine bindende Lastfreigabe unmittelbar vor einem noch ausstehenden Einschaltauftrag erneut prüfen.

**Abnahmekriterium** Wird die Freigabe nach dem Einreihen des Starts entzogen, bleibt der Einschaltauftrag aus.

**Quelle** AV, LS

**Stand** B/L

**Prüfhinweis** TV · [test_pending_on_dropped_and_foreign_or_unreachable_path_untouched](../../tests/ha/test_load_availability.py#L106)

**Anwendungsfälle** [UC-0037](#uc-0037)

**Primäre ADR** [ADR-056](#adr-056)

<a id="bm-last-008"></a>
#### BM-LAST-008 · Stopp bei Freigabeverlust

[Quelle](05-verbraucher.md#bm-last-008)

**Vertrag** Der Battery Manager muss einen erreichbaren, von ihm gestarteten Einzellastpfad bei Freigabeverlust unter Wahrung der Eingangssteuerung stoppen.

**Abnahmekriterium** Der eigene Ladehelfer erhält auch während der Mindestlaufzeit einen Ausschaltauftrag. Ein eigener, nicht durch die Eingangsregeln geschützter Eingang erhält anschließend OFF. Für die Passthrough-Gegenprobe gilt BM-LAST-029.

**Quelle** AV, LS, ES

**Stand** B/L

**Prüfhinweis** [test_availability_loss_stops_owned_run_and_preserves_foreign_input](../../tests/ha/test_load_availability.py#L185)

**Anwendungsfälle** [UC-0037](#uc-0037)

**Primäre ADR** [ADR-056](#adr-056)

<a id="bm-last-009"></a>
#### BM-LAST-009 · Fremde oder unerreichbare Aktoren

[Quelle](05-verbraucher.md#bm-last-009)

**Vertrag** Die Ausführung muss bei Freigabeverlust fremd geführte oder unerreichbare Aktoren unangetastet lassen.

**Abnahmekriterium** Eine fremd eingeschaltete Steckdose bleibt an. Bei fehlender Erreichbarkeit ergeht kein Ausschaltauftrag an die Steckdose.

**Quelle** AV, LS

**Stand** B/L

**Prüfhinweis** TV · [test_pending_on_dropped_and_foreign_or_unreachable_path_untouched](../../tests/ha/test_load_availability.py#L106), [test_availability_loss_stops_owned_run_and_preserves_foreign_input](../../tests/ha/test_load_availability.py#L185)

**Anwendungsfälle** [UC-0037](#uc-0037)

**Primäre ADR** [ADR-056](#adr-056)

<a id="bm-last-010"></a>
#### BM-LAST-010 · Fremder Ladehelfer

[Quelle](05-verbraucher.md#bm-last-010)

**Vertrag** Die Ausführung muss den Start eines verfügbarkeitsgesicherten Pfads bei fremd eingeschaltetem Ladehelfer unterdrücken.

**Abnahmekriterium** Ist der Ladehelfer bereits fremd eingeschaltet oder wird er vor dem Eingangsauftrag manuell übernommen, bleibt der Eingang aus und es entsteht keine Laufzeitfrist.

**Quelle** AV

**Stand** B/L

**Prüfhinweis** TV · [test_existing_foreign_gate_does_not_start_availability_guarded_input](../../tests/ha/test_load_availability.py#L127), [test_foreign_gate_edge_at_input_dispatch_never_sends_input_on](../../tests/ha/test_load_availability.py#L149)

**Anwendungsfälle** [UC-0037](#uc-0037)

**Primäre ADR** [ADR-056](#adr-056)

<a id="bm-last-011"></a>
#### BM-LAST-011 · Planbarer Kaskadenabschnitt

[Quelle](05-verbraucher.md#bm-last-011)

**Vertrag** Der Battery Manager muss eine bindende Sperre im Plan auf das betroffene Kaskadenglied und seine nachgelagerten Lasten anwenden.

**Abnahmekriterium** Ein Ausfall der Endlast lässt beide vorgelagerten Speicher planbar. Der Ausfall des zweiten Speichers lässt den ersten Speicher planbar. Beim Ausfall des ersten Speichers ist die gesamte Kette unverfügbar.

**Quelle** AV, LS

**Stand** B/L

**Prüfhinweis** TV · [test_cascade_planner_only_blocks_unavailable_suffix](../../tests/ha/test_load_availability.py#L233)

**Anwendungsfälle** [UC-0037](#uc-0037)

**Primäre ADR** [ADR-057](#adr-057)

<a id="bm-last-012"></a>
#### BM-LAST-012 · Kaskadenfreigabe in der Ausführung

[Quelle](05-verbraucher.md#bm-last-012)

**Vertrag** Der Kaskadencontroller muss die bindenden Freigaben des angeforderten Pfads auch während des Aufweckens und vor weiteren Einschaltaufträgen prüfen.

**Abnahmekriterium** Der Ausfall einer benötigten Freigabe entzieht einen angenommenen Start. Ein ausstehender Folgeaktor erhält keinen Einschaltauftrag und der betroffene eigene Pfad wird sicher beendet. Eigenständiges vorgelagertes Laden bleibt bei einer dafür irrelevanten nachgelagerten Sperre möglich.

**Quelle** AV, LS

**Stand** B/L

**Prüfhinweis** TC · [test_explicit_load_outage_revokes_accepted_wake_and_recovers](../../tests/ha/test_cascade_manager.py#L7296), [test_cascade_source_lost_during_root_on_never_opens_next_gate](../../tests/ha/test_cascade_manager.py#L7341), [test_root_recovery_ignores_unneeded_load_witness](../../tests/ha/test_cascade_manager.py#L7376)

**Anwendungsfälle** [UC-0037](#uc-0037)

**Primäre ADR** [ADR-057](#adr-057)

<a id="bm-last-013"></a>
#### BM-LAST-013 · Rückkehr der Freigabe

[Quelle](05-verbraucher.md#bm-last-013)

**Vertrag** Der Battery Manager muss die Last nach Rückkehr ihrer bindenden Signale neu bewerten.

**Abnahmekriterium** Nach einem Wechsel von `unavailable` auf einen gültigen Zustand wird eine neue Planung ausgelöst. Bei erfüllten übrigen Freigaben ist die Last wieder in der planbaren Menge.

**Quelle** LS

**Stand** B/L

**Prüfhinweis** [test_restored_zero_witness_publishes_new_available_plan](../../tests/ha/test_load_availability.py#L296)

**Anwendungsfälle** [UC-0036](#uc-0036)

**Primäre ADR** [ADR-055](#adr-055)

<a id="bm-last-014"></a>
#### BM-LAST-014 · Bestätigte Nullmessung

[Quelle](05-verbraucher.md#bm-last-014)

**Vertrag** Der Battery Manager muss bestätigte 0 W als gültige Pflichtmessung anerkennen.

**Abnahmekriterium** Ein gemeldeter Wert von 0 W besteht die Leistungsmessprüfung. Ein nur geschätzter oder wiederhergestellter Nullwert besteht sie nicht.

**Quelle** AV, LS

**Stand** B/L

**Prüfhinweis** TV · [test_power_feedback_opt_in_requires_usable_reading](../../tests/ha/test_load_availability.py#L49)

**Anwendungsfälle** [UC-0036](#uc-0036)

**Primäre ADR** [ADR-055](#adr-055)

<a id="bm-last-015"></a>
#### BM-LAST-015 · Sensorzuordnung für Pflichtmessung

[Quelle](05-verbraucher.md#bm-last-015)

**Vertrag** Die Konfiguration muss die aktivierte Pflichtmessung an einen zugeordneten Leistungssensor binden.

**Abnahmekriterium** Ein Versuch, die Pflichtmessung ohne Leistungssensor zu aktivieren, liefert am Sensorfeld einen Fehler. Nach Zuordnung kann gespeichert werden.

**Quelle** AV, LS

**Stand** B/L

**Prüfhinweis** TK · [test_load_requires_mapped_power_sensor_when_outage_blocks_load](../../tests/ha/test_config_flow.py#L2864)

**Anwendungsfälle** [UC-0036](#uc-0036)

**Primäre ADR** [ADR-055](#adr-055)

<a id="bm-last-016"></a>
#### BM-LAST-016 · Hausversorgung vor Zusatzlast

[Quelle](05-verbraucher.md#bm-last-016)

**Vertrag** Der Planner muss vor der Lastallokation eine niedrigere skalare Inverter-Schwelle bevorzugen, wenn diese gleichzeitig Netzbezug und Export verringert und die Reserve erhält.

**Abnahmekriterium** Unter den gültigen Schwellen gewinnt der geringste Netzbezug, bei Gleichstand die niedrigere Schwelle. Reiner Inverter-Eigenverbrauch ohne Importersparnis lässt die Referenz bestehen.

**Quelle** HV

**Stand** B/R

**Prüfhinweis** [Hausversorgungsplanung](../../tests/core/test_house_supply.py) · [test_house_supply_removes_avoidable_surplus_load](../../tests/core/test_house_supply.py#L59), [test_no_surplus_keeps_terminal_value_policy](../../tests/core/test_house_supply.py#L118), [test_idle_draw_alone_does_not_justify_longer_inverter_operation](../../tests/core/test_house_supply.py#L129)

**Anwendungsfälle** [UC-0038](#uc-0038)

**Primäre ADR** [ADR-027](#adr-027)

<a id="bm-last-017"></a>
#### BM-LAST-017 · Rang der Last

[Quelle](05-verbraucher.md#bm-last-017)

**Vertrag** Die Konfiguration muss pro Last eine eindeutige Rangposition in der wirksamen Reihenfolge anbieten.

**Abnahmekriterium** Position 1 hat Vorrang. Einfügen auf Position 1 verschiebt bestehende Ränge. Neue Lasten ohne Änderung des vorgeschlagenen Rangs werden hinten angefügt.

**Quelle** LP

**Stand** B/R

**Prüfhinweis** TK · [test_load_priority_create_at_position_one_shifts_all](../../tests/ha/test_config_flow.py#L1168), [test_load_priority_create_default_leaves_siblings_untouched](../../tests/ha/test_config_flow.py#L1066)

**Anwendungsfälle** [UC-0038](#uc-0038)

**Primäre ADR** [ADR-035](#adr-035)

<a id="bm-last-018"></a>
#### BM-LAST-018 · Rangänderung und Altbestand

[Quelle](05-verbraucher.md#bm-last-018)

**Vertrag** Die Konfiguration muss eine neue Rangposition durch Verschieben der betroffenen Nachbarn konsistent einfügen.

**Abnahmekriterium** Positionen außerhalb der Liste werden begrenzt. Ein unveränderter Rang schreibt keine Nachbarn neu. Alte Einträge ohne Rang werden stabil eingeordnet.

**Quelle** LP

**Stand** B/R

**Prüfhinweis** TK · [test_load_priority_insert_shift_on_reconfigure](../../tests/ha/test_config_flow.py#L1099), [test_load_priority_clamps_and_resave_is_write_free](../../tests/ha/test_config_flow.py#L1120)

**Anwendungsfälle** [UC-0038](#uc-0038)

**Primäre ADR** [ADR-035](#adr-035)

<a id="bm-last-094"></a>
#### BM-LAST-094 · Reservebeleg der niedrigeren Inverter-Schwelle

[Quelle](05-verbraucher.md#bm-last-094)

**Vertrag** Der Planner muss eine niedrigere skalare Schwelle nur bei eingehaltenem nominalem und pessimistischem Reserveverlauf über den gesamten Horizont übernehmen.

**Abnahmekriterium** Jeder SOC bleibt mindestens auf dem größeren Wert aus Grundgrenze inklusive Puffer und zeitabhängiger Inverterreserve. Die Pessimistik nutzt verfügbare P10-Werte oder den eingestellten Ersatzfaktor. Eine frühe Wiederfüllung entbindet folgende Intervalle nicht.

**Quelle** HV

**Stand** B/R

**Prüfhinweis** [Hausversorgungsplanung](../../tests/core/test_house_supply.py) · [test_pessimistic_shortage_keeps_reserve_even_with_nominal_surplus](../../tests/core/test_house_supply.py#L101), [test_house_supply_removes_avoidable_surplus_load](../../tests/core/test_house_supply.py#L59)

**Anwendungsfälle** [UC-0038](#uc-0038)

**Primäre ADR** [ADR-027](#adr-027)

<a id="bm-last-020"></a>
#### BM-LAST-020 · Vorrang vor vorgezogener Einspeisung

[Quelle](05-verbraucher.md#bm-last-020)

**Vertrag** Der Planner muss eine automatische vorgezogene Einspeisung von nachweisbar fortlaufendem Dienst der verfügbaren Dauerlasten abhängig machen.

**Abnahmekriterium** Eine unterbrochene oder unbelegte Lastversorgung vor dem maßgeblichen PV-Maximum sperrt die Vorverlagerung. Ein manueller Sollwert spiegelt die ausdrückliche Vorgabe.

**Quelle** PL, [Einspeisung](../F-FEEDIN.md)

**Stand** B/R

**Prüfhinweis** TE · [test_feedin_requires_every_continuous_load_to_run](../../tests/core/test_feedin_load_priority.py#L104), [test_feedin_missing_or_truncated_duration_evidence_fails_closed](../../tests/core/test_feedin_load_priority.py#L97), [test_feedin_manual_setpoint_still_mirrors_operator_with_idle_load](../../tests/core/test_feedin_load_priority.py#L119) · [test_feedin_allows_full_service_until_peak_but_not_required_after_peak](../../tests/core/test_feedin_load_priority.py#L72) · [test_feedin_waits_for_uninterrupted_load_service](../../tests/core/test_feedin_load_priority.py#L64)

**Anwendungsfälle** [UC-0038](#uc-0038)

**Primäre ADR** [ADR-038](#adr-038)

<a id="bm-last-021"></a>
#### BM-LAST-021 · Nur bestätigte Schaltstellung

[Quelle](05-verbraucher.md#bm-last-021)

**Vertrag** Der Battery Manager muss eine Schaltanforderung für diese Last erst mit gemeldeter Zielstellung als bestätigt behandeln.

**Abnahmekriterium** Ein erfolgreicher Serviceaufruf ohne passende Zustandsmeldung startet keine Laufzeit. Normale Lasten warten höchstens 30 Sekunden. Eine zulässige späte Bestätigung startet die Laufzeit an der beobachteten Flanke.

**Quelle** SC

**Stand** B/R

**Prüfhinweis** TB · [test_service_acknowledgement_does_not_start_dwell](../../tests/ha/test_load_confirmation.py#L23), [test_confirmation_timeout_uses_production_deadline](../../tests/ha/test_load_confirmation.py#L81), [test_late_on_arms_booked_runtime_at_physical_edge](../../tests/ha/test_load_confirmation.py#L678)

**Anwendungsfälle** [UC-0039](#uc-0039)

**Primäre ADR** [ADR-056](#adr-056)

<a id="bm-last-022"></a>
#### BM-LAST-022 · Begrenzte Schaltwiederholung

[Quelle](05-verbraucher.md#bm-last-022)

**Vertrag** Die Ausführung muss eine unbestätigte Abschaltung bei bekannter Gegenstellung frühestens nach 60 Sekunden wiederholen.

**Abnahmekriterium** `unknown`, `unavailable` und bestätigtes OFF lösen keinen erneuten OFF-Auftrag aus. Nach Neustart bleiben offene Bestätigung und Frist erhalten.

**Quelle** SC

**Stand** B/R

**Prüfhinweis** TB · [test_failed_off_retries_only_known_state_after_sixty_seconds](../../tests/ha/test_load_confirmation.py#L99), [test_reload_keeps_pending_off_and_retry_timestamp](../../tests/ha/test_load_confirmation.py#L370)

**Anwendungsfälle** [UC-0039](#uc-0039)

**Primäre ADR** [ADR-056](#adr-056)

**Ergänzende ADR** [ADR-103](#adr-103)

<a id="bm-last-023"></a>
#### BM-LAST-023 · Unabhängige Schutzabschaltung

[Quelle](05-verbraucher.md#bm-last-023)

**Vertrag** Der Battery Manager muss betroffene Lasten unabhängig voneinander abschalten können.

**Abnahmekriterium** Ein auf Bestätigung wartendes Gerät blockiert den Stopp eines anderen betroffenen Geräts nicht.

**Quelle** SC, GN

**Stand** B/R

**Prüfhinweis** TB · [test_unconfirmed_off_does_not_block_another_load_shutdown](../../tests/ha/test_load_confirmation.py#L167) · [test_independent_shed_drains_paths_despite_blocked_cascade](../../tests/ha/test_stale_failsafe.py#L1032) · [test_shed_retries_new_load_edge_while_cascade_lock_is_held](../../tests/ha/test_stale_failsafe.py#L1103) · [test_terminal_cleanup_only_blocks_its_own_safety_stop](../../tests/ha/test_cascade_handover.py#L137)

**Anwendungsfälle** [UC-0037](#uc-0037)

**Primäre ADR** [ADR-018](#adr-018)

<a id="bm-last-024"></a>
#### BM-LAST-024 · Manuelle Aktorübergabe

[Quelle](05-verbraucher.md#bm-last-024)

**Vertrag** Der Battery Manager muss bei OFF am BM-Kontrollschalter alle Aktoren des Geräts an den Betreiber abgeben.

**Abnahmekriterium** Weder Schutz, Kalibrierung, Neustart noch eine späte Antwort erzeugt während der Freigabe Gerätebefehle. Offene Absichten, Eingangsbesitz und Laufzeitfristen erlöschen.

**Quelle** SC, ES

**Stand** B/R

**Prüfhinweis** TM · [test_disabled_device_is_untouched_by_guards_cleanup_and_all_owners](../../tests/ha/test_load_control_release.py#L198), [test_restart_revokes_legacy_requests_and_preserves_old_wiring](../../tests/ha/test_load_control_release.py#L244) · [test_handover_is_durable_before_delayed_save](../../tests/ha/test_load_control_release.py#L938)

**Anwendungsfälle** [UC-0039](#uc-0039)

**Primäre ADR** [ADR-058](#adr-058)

<a id="bm-last-025"></a>
#### BM-LAST-025 · Wiederaufnahme nach Übergabe

[Quelle](05-verbraucher.md#bm-last-025)

**Vertrag** Der Battery Manager muss nach erneutem ON frische Freigaben für die Ausführung verwenden.

**Abnahmekriterium** Ein verzögerter alter Auftrag kann nach OFF und ON keinen Besitzerstatus erneuern. Ein schon aktiver Eingang wird allein durch seinen ON-Zustand nicht übernommen.

**Quelle** SC, ES

**Stand** B/R

**Prüfhinweis** TM · [test_off_on_during_confirmation_cannot_restore_old_input_ownership](../../tests/ha/test_load_control_release.py#L303), TB · [test_release_cancels_deadline_and_resume_does_not_adopt_manual_input](../../tests/ha/test_load_confirmation.py#L145)

**Anwendungsfälle** [UC-0039](#uc-0039)

**Primäre ADR** [ADR-058](#adr-058)

<a id="bm-last-026"></a>
#### BM-LAST-026 · Gemessener Netzbezug

[Quelle](05-verbraucher.md#bm-last-026)

**Vertrag** Die Ausführung muss bei frischem bestätigtem Netzbezug über 50 W automatische Starts sperren und laufende automatische Überschusslasten auch innerhalb der Mindestlaufzeit stoppen.

**Abnahmekriterium** Prognostizierte PV und eine Inverterempfehlung überstimmen die Messung nicht. Eine über 30 Sekunden alte Eingangsmessung zählt nicht als Ist-Bezug.

**Quelle** GN, SU

**Stand** B/R

**Prüfhinweis** TN · [test_actual_import_overrides_pv_forecast_inverter_and_min_runtime](../../tests/ha/test_load_grid_safety.py#L72), [test_import_during_confirmation_revokes_start](../../tests/ha/test_load_grid_safety.py#L145), [test_stale_or_partial_measurements_do_not_fabricate_import](../../tests/ha/test_load_grid_safety.py#L288)

**Anwendungsfälle** [UC-0037](#uc-0037)

**Primäre ADR** [ADR-059](#adr-059)

<a id="bm-last-027"></a>
#### BM-LAST-027 · Gebuchte Laufzeit

[Quelle](05-verbraucher.md#bm-last-027)

**Vertrag** Der Battery Manager muss bestätigte automatische Läufe nach den gebuchten Laufzeitgrenzen führen.

**Abnahmekriterium** Ein normaler kurzzeitiger Planwechsel verkürzt die Mindestlaufzeit nicht. Ein Batterieschutzstopp wirkt sofort.

**Quelle** LS, NL

**Stand** B/R

**Prüfhinweis** TS · [test_plan_flap_does_not_switch_off_before_min_runtime](../../tests/ha/test_load_switching.py#L2887), [test_floor_guard_forces_off_despite_min_runtime](../../tests/ha/test_load_switching.py#L2953) · [test_elapsed_runtime_deadline_and_shed_across_berlin_clock_change](../../tests/ha/test_stale_failsafe.py#L988)

**Anwendungsfälle** [UC-0039](#uc-0039)

**Primäre ADR** [ADR-039](#adr-039)

<a id="bm-last-028"></a>
#### BM-LAST-028 · Nahtlose Verlängerung

[Quelle](05-verbraucher.md#bm-last-028)

**Vertrag** Der Battery Manager muss einen zulässig beaufsichtigten Lauf am Fristende ohne Schaltunterbrechung verlängern, wenn der neue Plan unmittelbar Anschlusszeit bucht.

**Abnahmekriterium** Eine Anschlussbuchung verlängert um ihre bestätigte Dauer und setzt keine Mindestauszeit. Ein energielimitierter Lauf ohne geeignete aktuelle Rückmeldung endet an der gebuchten Frist.

**Quelle** NL, LS

**Stand** B/R

**Prüfhinweis** TS · [test_deadline_extends_seamlessly_when_plan_rebooks](../../tests/ha/test_load_switching.py#L1816), [test_extension_uses_booked_run_not_min_runtime](../../tests/ha/test_load_switching.py#L1861), [test_energy_limited_without_power_sensor_never_extends](../../tests/ha/test_load_switching.py#L1991)

**Anwendungsfälle** [UC-0039](#uc-0039)

**Primäre ADR** [ADR-039](#adr-039)

<a id="bm-last-029"></a>
#### BM-LAST-029 · Auto-Eingang und Passthrough

[Quelle](05-verbraucher.md#bm-last-029)

**Vertrag** Die Eingangsregel `auto` muss eigene Eingänge nach Ladeende bei eingeschaltetem oder unklarem konfiguriertem AC-Ausgang erhalten.

**Abnahmekriterium** ON schützt auch bei gemessenen 0 W. Ein später bestätigtes Ausgangs-OFF erlaubt die eigene fristgerechte Abschaltung. Fremdeingänge verbleiben in der Hand des Bedieners.

**Quelle** ES, LS

**Stand** B/R

**Prüfhinweis** TS · [test_auto_input_holds_for_mapped_output_even_at_zero_w](../../tests/ha/test_load_switching.py#L5006), [test_external_off_then_on_does_not_reacquire_input](../../tests/ha/test_load_switching.py#L5152), [test_output_off_cleanup_works_without_plan_and_preserves_charge_timestamps](../../tests/ha/test_load_switching.py#L5050)

**Anwendungsfälle** [UC-0040](#uc-0040)

**Primäre ADR** [ADR-060](#adr-060)

<a id="bm-last-030"></a>
#### BM-LAST-030 · Keep-on-Eingang

[Quelle](05-verbraucher.md#bm-last-030)

**Vertrag** Die Eingangsregel `keep_on` muss einen bereits eingeschalteten Eingang bei Ladestopp eingeschaltet lassen.

**Abnahmekriterium** Der Ladehelfer kann abschalten, ohne den Eingang zu trennen. Diese Eingangsregel allein startet keinen bereits ausgeschalteten Eingang.

**Quelle** ES, LS

**Stand** B/R

**Prüfhinweis** TS · [test_keep_on_diagnosis_names_policy_independently_of_output](../../tests/ha/test_load_switching.py#L5620)

**Anwendungsfälle** [UC-0040](#uc-0040)

**Primäre ADR** [ADR-060](#adr-060)

<a id="bm-last-031"></a>
#### BM-LAST-031 · Getrennter Ladeaktor

[Quelle](05-verbraucher.md#bm-last-031)

**Vertrag** Die Konfiguration muss `auto` mit Ausgangsrückmeldung und geschützt weiter versorgtem Eingang an eine getrennte Ladefreigabe binden.

**Abnahmekriterium** Eine neue Konfiguration ohne getrenntes Lade-Gate wird abgewiesen. Im Altbestand mit nur einem Aktor bleibt der einfache Ladestopp über den Eingang möglich.

**Quelle** ES

**Stand** B/R

**Prüfhinweis** TK · [test_auto_output_requires_independent_charge_gate](../../tests/ha/test_config_flow.py#L2842)

**Anwendungsfälle** [UC-0040](#uc-0040)

**Primäre ADR** [ADR-003](#adr-003)

<a id="bm-last-032"></a>
#### BM-LAST-032 · Ladebedarfs-SOC eines schlafenden Geräts

[Quelle](05-verbraucher.md#bm-last-032)

**Vertrag** Für schlafende Zusatzspeicher müssen Überschussplanung und einmalige Netzladeplanung einschließlich Vorschau den letzten gültigen SOC desselben Speichers und derselben Entität höchstens sieben Tage verwenden.

**Abnahmekriterium** Wiederholtes Einlesen verlängert die Gültigkeit nicht. Danach ist der SOC unbekannt und begründet bei ansonsten zulässiger Last vorläufigen Ladebedarf. Ein noch gültiger Wert am Ladeziel begründet keinen Ladebedarf. Der Cache ist über Neustarts verwendbar. Bei 56,8 % und Ziel 60 % zählen 3,2 Prozentpunkte für Energie, Zeitwahl und Kostenschätzung. Die Karte kennzeichnet den gespeicherten Wert mit Meldungszeit.

**Quelle** SG, LS, [Netzladevertrag](../F-GRID-CHARGE.md#entwurf)

**Stand** B/L

**Prüfhinweis** TS · [test_soc_cache_survives_sleeping_device](../../tests/ha/test_load_switching.py#L442), [test_cached_soc_timestamp_preserves_its_instant_for_core_clock](../../tests/ha/test_load_switching.py#L460), [test_sleeping_storage_does_not_renew_soc_or_disable_charging](../../tests/ha/test_load_switching.py#L5986) · [test_cached_aux_soc_expires_after_elapsed_week_across_fold](../../tests/core/test_cascade.py#L2251) · [grid charge labels sleeping storage estimates in status and preview until live SOC returns](../../tests/browser/grid-charge.spec.mjs#L324) · [test_sleeping_storage_soc_estimate_plans_only_the_cheap_top_up](../../tests/ha/test_grid_charge.py#L566) · [test_grid_cache_requires_sleep_and_a_valid_publication_from_same_source](../../tests/ha/test_grid_storage.py#L286)

**Anwendungsfälle** [UC-0040](#uc-0040), [UC-0071](#uc-0071)

**Primäre ADR** [ADR-061](#adr-061)

**Ergänzende ADR** [ADR-103](#adr-103)

<a id="bm-last-033"></a>
#### BM-LAST-033 · Eingefrorener Last-SOC

[Quelle](05-verbraucher.md#bm-last-033)

**Vertrag** Die Ausführung muss dauerhaft unveränderten SOC trotz bestätigter Ladeleistung als ungültige Ladeevidenz behandeln.

**Abnahmekriterium** Eine belegte Ladephase mit eingefrorenem SOC sperrt die Last. Ein gültiger geänderter SOC hebt die Sperre auf. Stillstand unter der wirksamen Standby-Schwelle liefert keinen Ladebeleg.

**Quelle** LS, SG

**Stand** B/R

**Prüfhinweis** TS · [test_stale_soc_latches_and_warns_once](../../tests/ha/test_load_switching.py#L3895), [test_stale_soc_unlatches_on_changed_reading](../../tests/ha/test_load_switching.py#L3928), [test_stale_soc_taper_and_idle_reset_evidence](../../tests/ha/test_load_switching.py#L3957)

**Anwendungsfälle** [UC-0039](#uc-0039)

**Primäre ADR** [ADR-061](#adr-061)

<a id="bm-last-034"></a>
#### BM-LAST-034 · Eingangshistorie und Schalthoheit

[Quelle](05-verbraucher.md#bm-last-034)

**Vertrag** Die Ausführung muss den Eingangsbesitz an ihre eigene bestätigte Einschaltflanke und die Entitätszuordnung binden.

**Abnahmekriterium** Ein manueller Eingriff kann Besitz widerrufen. Neue Zuordnung oder Schalthistorie eines Fremdaktors erzeugen keinen eigenen Besitz.

**Quelle** ES, SC

**Stand** B/R

**Prüfhinweis** TB · [test_only_our_on_edge_can_acquire_load_input](../../tests/ha/test_load_confirmation.py#L822), [test_runtime_wiring_change_revokes_old_input_without_claiming_new_on](../../tests/ha/test_load_confirmation.py#L635) · [test_handover_is_durable_before_delayed_save](../../tests/ha/test_load_control_release.py#L938)

**Anwendungsfälle** [UC-0039](#uc-0039)

**Primäre ADR** [ADR-060](#adr-060)

<a id="bm-last-093"></a>
#### BM-LAST-093 · Ausdrückliche Eingangsabschaltung

[Quelle](05-verbraucher.md#bm-last-093)

**Vertrag** Die Eingangsregel `always_off` muss einen erreichbaren Eingang beim regulären Ende eines vom Battery Manager geführten Ladevorgangs abschalten.

**Abnahmekriterium** Beim regulären Ende erhält auch ein schon vor dem Laden eingeschalteter Eingang OFF. Bei Verlust einer bindenden Lastfreigabe gelten BM-LAST-008 und BM-LAST-009. Ein fremd geführter Eingang bleibt dann eingeschaltet.

**Quelle** LS, [Eingangssteuerung](../F-HOUSE-RECHARGE-STORAGE.md#eingangssteuerung)

**Stand** B/R

**Prüfhinweis** [test_availability_loss_stops_owned_run_and_preserves_foreign_input](../../tests/ha/test_load_availability.py#L185) · [test_policy_always_off_switches_foreign_plug_off](../../tests/ha/test_load_switching.py#L219)

**Anwendungsfälle** [UC-0040](#uc-0040)

**Primäre ADR** [ADR-060](#adr-060)

<a id="bm-last-095"></a>
#### BM-LAST-095 · Ladeziel mit separatem Gate

[Quelle](05-verbraucher.md#bm-last-095)

**Vertrag** Die Ausführung muss bei bestätigtem Ziel-SOC ein separates Lade-Gate trotz noch laufender Mindestlaufzeit auf OFF setzen.

**Abnahmekriterium** Unterhalb des Ziels gilt die Mindestlaufzeit. Ein reiner Eingangsaktor bleibt ohne andere Schutzgründe an seine Mindestlaufzeit gebunden. Nach Zielstopp gilt die konfigurierte Mindestauszeit.

**Quelle** LS

**Stand** B/R

**Prüfhinweis** TS · [test_target_soc_stop_is_dwell_exempt_with_enable_gate](../../tests/ha/test_load_switching.py#L3782), [test_target_soc_stop_below_target_keeps_dwell](../../tests/ha/test_load_switching.py#L3804), [test_target_soc_stop_plug_only_keeps_dwell](../../tests/ha/test_load_switching.py#L3825), [test_target_soc_stop_min_off_still_gates_re_on](../../tests/ha/test_load_switching.py#L3846)

**Anwendungsfälle** [UC-0039](#uc-0039)

**Primäre ADR** [ADR-059](#adr-059)

<a id="bm-last-035"></a>
#### BM-LAST-035 · Gültige lineare Kaskade

[Quelle](05-verbraucher.md#bm-last-035)

**Vertrag** Die Konfiguration muss eine physisch gültige lineare Kaskade verlangen.

**Abnahmekriterium** Sie enthält mindestens einen Speicher und eine nicht energielimitierte Endlast. Speicher verfügen über SOC, Gate, Output und Outputleistung. Nur der erste Speicher hat den Eingangsschalter. Doppelte Bindungen, ungeeignete Grenzen und unvollständige Idle-Parameter werden abgewiesen.

**Quelle** KS

**Stand** B/R

**Prüfhinweis** TK · [test_cascade_subentry_creates_ordered_topology](../../tests/ha/test_config_flow.py#L1912), [test_cascade_validator_rejects_each_unsafe_topology_contract](../../tests/ha/test_config_flow.py#L2095), [test_cascade_validator_rejects_load_or_actor_owned_by_another_chain](../../tests/ha/test_config_flow.py#L2198)

**Anwendungsfälle** [UC-0041](#uc-0041)

**Primäre ADR** [ADR-004](#adr-004)

<a id="bm-last-036"></a>
#### BM-LAST-036 · Vorrang der Endlast

[Quelle](05-verbraucher.md#bm-last-036)

**Vertrag** Der Planner muss in jeder Kaskade direkte Versorgung der Endlast vor Wiederaufladung und zusätzlicher Speicherladung buchen.

**Abnahmekriterium** Eine Recovery oder Aux-Buchung kann bereits zulässigen direkten Endlastdienst nicht verdrängen.

**Quelle** KS

**Stand** B/R

**Prüfhinweis** TP · [test_aux_replan_must_preserve_existing_direct_terminal_service](../../tests/core/test_cascade.py#L1817)

**Anwendungsfälle** [UC-0041](#uc-0041)

**Primäre ADR** [ADR-062](#adr-062)

<a id="bm-last-037"></a>
#### BM-LAST-037 · Wiederaufladung aus direkter PV

[Quelle](05-verbraucher.md#bm-last-037)

**Vertrag** Der Planner muss Wiederaufladung bis zum Kaskaden-Entladeziel mit zeitgleicher verbleibender PV-Leistung belegen.

**Abnahmekriterium** Umgelenkte Ladung der Hausbatterie senkt gleich viel Restexport desselben lokalen Tages und lässt geschützte SOC-Ziele bestehen. Solarenergie am Folgetag deckt kein heutiges Defizit.

**Quelle** KS

**Stand** B/R

**Prüfhinweis** TP · [test_recovery_uses_parallel_direct_pv_before_early_feedin](../../tests/core/test_cascade.py#L696), [test_recovery_does_not_postpone_house_charge_without_same_day_export](../../tests/core/test_cascade.py#L915), [test_sunny_following_day_does_not_mask_bad_cascade_recovery_today](../../tests/core/test_cascade.py#L743) · [test_cascade_charge_requires_simultaneous_pv](../../tests/core/test_cascade.py#L2068)

**Anwendungsfälle** [UC-0041](#uc-0041)

**Primäre ADR** [ADR-062](#adr-062)

<a id="bm-last-038"></a>
#### BM-LAST-038 · Zusätzliche Speicherladung

[Quelle](05-verbraucher.md#bm-last-038)

**Vertrag** Der Planner muss freie PV für Ladungen oberhalb des Kaskaden-Entladeziels erst nach gesicherter erreichbarer Recovery vergeben.

**Abnahmekriterium** Ein Top-up verwendet nur tragfähigen Restexport seines Slots und verschlechtert kein erreichbares Tagesend-Entladeziel eines Mitglieds.

**Quelle** KS

**Stand** B/R

**Prüfhinweis** TP · [test_preexisting_recovery_debt_outranks_member_topup_and_early_feedin](../../tests/core/test_cascade.py#L658), [test_post_terminal_retry_uses_residual_export_for_member_topup](../../tests/core/test_cascade.py#L1108) · [test_cascade_charge_requires_simultaneous_pv](../../tests/core/test_cascade.py#L2068)

**Anwendungsfälle** [UC-0041](#uc-0041)

**Primäre ADR** [ADR-062](#adr-062)

<a id="bm-last-039"></a>
#### BM-LAST-039 · Belegte Aux-Entladung

[Quelle](05-verbraucher.md#bm-last-039)

**Vertrag** Der Planner muss Aux-Energie aus schon nutzbarer oder vorher nachweislich gebuchter Speicherladung beziehen.

**Abnahmekriterium** Keine Entladung überlappt Laden am selben Mitglied. Verbrauch bleibt innerhalb des belegten nutzbaren Budgets und reicht keine zukünftige Ladung vor.

**Quelle** KS

**Stand** B/R

**Prüfhinweis** TP · [test_forecast_spends_only_prior_charging_across_days](../../tests/core/test_cascade.py#L123), [test_aux_discharge_never_overlaps_member_charge](../../tests/core/test_cascade.py#L1287)

**Anwendungsfälle** [UC-0041](#uc-0041)

**Primäre ADR** [ADR-062](#adr-062)

<a id="bm-last-040"></a>
#### BM-LAST-040 · Aufwecken in elektrischer Reihenfolge

[Quelle](05-verbraucher.md#bm-last-040)

**Vertrag** Der Kaskadencontroller muss vor Freigabe der Folgestufe die aktuelle Stufe mit einer neuen numerischen Publikation nach dem Zuschalten und einem bestätigten Ausgang belegen.

**Abnahmekriterium** Die Gates sind vor Root-Wake aus. Eine vor der Versorgung gespeicherte Meldung reicht nicht. Ein neuer, zahlenmäßig unveränderter Originalbericht kann Aufwachen belegen. Ein zutreffender erneuter Output-Auftrag bleibt an die absolute Wake-Frist gebunden.

**Quelle** KS

**Stand** B/R

**Prüfhinweis** TC · [test_root_wakes_each_member_before_its_output_is_enabled](../../tests/ha/test_cascade_manager.py#L2227), [test_root_start_waits_for_delayed_output_confirmation](../../tests/ha/test_cascade_manager.py#L2192)

**Anwendungsfälle** [UC-0042](#uc-0042)

**Primäre ADR** [ADR-057](#adr-057)

<a id="bm-last-041"></a>
#### BM-LAST-041 · Bestätigung des geschalteten Pfads

[Quelle](05-verbraucher.md#bm-last-041)

**Vertrag** Der Kaskadencontroller muss gewählte Quellen mit nach der Umschaltung beobachteter Leistung bestätigen.

**Abnahmekriterium** Zwei nachfolgende Messungen mit mindestens 60 Sekunden Abstand belegen den Pfad. Ein abgelaufenes Belegfenster ohne frische Rückmeldung löst Safe-OFF aus.

**Quelle** KS

**Stand** B/R

**Prüfhinweis** TC · [test_power_proof_timeout_stops_terminal_without_fresh_feedback](../../tests/ha/test_cascade_manager.py#L4436)

**Anwendungsfälle** [UC-0042](#uc-0042)

**Primäre ADR** [ADR-057](#adr-057)

<a id="bm-last-042"></a>
#### BM-LAST-042 · Versorgung beim Kaskadenwechsel

[Quelle](05-verbraucher.md#bm-last-042)

**Vertrag** Der Kaskadencontroller muss beim Quellenwechsel weiterhin benötigte bestätigte Ausgänge erhalten, soweit die elektrische Exklusivität und Schutzregeln es erlauben.

**Abnahmekriterium** Root→Aux kann die Endlast eingeschaltet lassen. Aux→Root lässt weiterhin benötigte Ausgänge stehen. Blockierte Eingänge werden nicht eingeschaltet.

**Quelle** KS

**Stand** B/R

**Prüfhinweis** TC · [test_root_to_aux_keeps_terminal_powered](../../tests/ha/test_cascade_manager.py#L5199), [test_aux_to_root_preserves_still_needed_outputs](../../tests/ha/test_cascade_manager.py#L5127), [test_aux_to_root_respects_blocked_input](../../tests/ha/test_cascade_manager.py#L5174)

**Anwendungsfälle** [UC-0042](#uc-0042)

**Primäre ADR** [ADR-057](#adr-057)

<a id="bm-last-043"></a>
#### BM-LAST-043 · Geordnete Kaskadenabschaltung

[Quelle](05-verbraucher.md#bm-last-043)

**Vertrag** Der Kaskadencontroller muss beim Schutzstopp Lade-Gates vor vorgelagerten Ausgängen abschalten.

**Abnahmekriterium** Keine noch aktive Gate-Freigabe bleibt bei Entzug des vorgelagerten Outputs bestehen. Manuell abgegebene Aktoren werden dabei nicht beansprucht.

**Quelle** KS, SC

**Stand** B/R

**Prüfhinweis** TC · [test_safe_off_withdraws_all_gates_before_upstream_outputs](../../tests/ha/test_cascade_manager.py#L5727), [test_member_release_keeps_manual_actors_and_stops_only_claimed_enabled_path](../../tests/ha/test_cascade_manager.py#L6387) · [test_disable_during_leaf_confirmation_prevents_next_gate_start](../../tests/ha/test_cascade_handover.py#L18)

**Anwendungsfälle** [UC-0042](#uc-0042)

**Primäre ADR** [ADR-063](#adr-063)

<a id="bm-last-044"></a>
#### BM-LAST-044 · Abgegebenes Mitglied

[Quelle](05-verbraucher.md#bm-last-044)

**Vertrag** Der Kaskadencontroller muss die Nutzung eines an den Betreiber abgegebenen Mitglieds als Quelle sofort beenden.

**Abnahmekriterium** Die laufende Absicht verfällt. Späte Bestätigung übernimmt den freigegebenen Aktor nicht wieder. Geordnetes Stoppen betrifft nur eigene noch freigegebene Aktoren.

**Quelle** SC

**Stand** B/R

**Prüfhinweis** TC · [test_member_release_keeps_manual_actors_and_stops_only_claimed_enabled_path](../../tests/ha/test_cascade_manager.py#L6387), [test_cascade_late_confirmation_cannot_reclaim_after_member_off_on](../../tests/ha/test_cascade_manager.py#L6425) · [test_cancelled_disable_retains_one_tracked_stop](../../tests/ha/test_cascade_handover.py#L82)

**Anwendungsfälle** [UC-0042](#uc-0042)

**Primäre ADR** [ADR-058](#adr-058)

<a id="bm-last-045"></a>
#### BM-LAST-045 · Ausgelöster Endlasttest

[Quelle](05-verbraucher.md#bm-last-045)

**Vertrag** Der Kaskadencontroller muss eine ausdrückliche Endlastdiagnose für die ausgewählte Kaskade in der elektrischen Reihenfolge ausführen.

**Abnahmekriterium** `battery_manager.test_cascade_terminal` nimmt das Kaskadengerät entgegen. Mit Leistungssensor verlangt der Lauf nach Aktivierung frische Leistung ab der Standby-Schwelle. Ohne Sensor hält er den Pfad 60 Sekunden.

**Quelle** KD

**Stand** B/R

**Prüfhinweis** TC · [test_terminal_tool_action_requires_fresh_running_power_and_restores](../../tests/ha/test_cascade_manager.py#L3808), [test_terminal_tool_action_without_sensor_holds_then_restores](../../tests/ha/test_cascade_manager.py#L3658)

**Anwendungsfälle** [UC-0043](#uc-0043)

**Primäre ADR** [ADR-064](#adr-064)

<a id="bm-last-046"></a>
#### BM-LAST-046 · Ausgangszustand nach Endlasttest

[Quelle](05-verbraucher.md#bm-last-046)

**Vertrag** Die Endlastdiagnose muss den vorab gespeicherten Aktorzustand vor Erfolg und nach einem Neustart wiederherstellen.

**Abnahmekriterium** Ein Abbruch behält die geschützte Wiederherstellung. Misslingt sie, werden Fehler und Safe-OFF ausgelöst.

**Quelle** KD

**Stand** B/R

**Prüfhinweis** TC · [test_terminal_tool_action_failure_and_restart_restore_snapshot](../../tests/ha/test_cascade_manager.py#L3889), [test_terminal_tool_action_restore_failure_faults_and_safe_offs](../../tests/ha/test_cascade_manager.py#L4020)

**Anwendungsfälle** [UC-0043](#uc-0043)

**Primäre ADR** [ADR-064](#adr-064)

<a id="bm-last-047"></a>
#### BM-LAST-047 · Sichere Grenzen des Endlasttests

[Quelle](05-verbraucher.md#bm-last-047)

**Vertrag** Die Endlastdiagnose muss Kaskadenbetrieb und Schutzereignisse an ihrem Aktor-Lock koordinieren.

**Abnahmekriterium** Hands-off, Störung, laufende Wake-/Proof-Transition und ein freigegebenes Mitglied verweigern den Teststart. Ein zweiter Aufruf oder globaler Schutz kann den laufenden Test abbrechen.

**Quelle** KD

**Stand** B/R

**Prüfhinweis** TC · [test_terminal_tool_action_rejects_unsafe_start_and_can_be_cancelled](../../tests/ha/test_cascade_manager.py#L3928), [test_terminal_tool_action_global_cancel_and_failed_recovery](../../tests/ha/test_cascade_manager.py#L4057), [test_new_terminal_test_rejects_already_released_member](../../tests/ha/test_cascade_manager.py#L6653) · [test_terminal_cleanup_only_blocks_its_own_safety_stop](../../tests/ha/test_cascade_handover.py#L137)

**Anwendungsfälle** [UC-0043](#uc-0043)

**Primäre ADR** [ADR-064](#adr-064)

<a id="bm-last-048"></a>
#### BM-LAST-048 · Kaskadenenergie beim Verbrauchslernen

[Quelle](05-verbraucher.md#bm-last-048)

**Vertrag** Das Verbrauchslernen muss durchgeleitete Kaskadenenergie nur am zugeordneten Root-Eingang abziehen.

**Abnahmekriterium** Nachgelagerte gleiche Durchleitung und interne Auslieferung aus Speicher werden nicht erneut vom Hausverbrauch abgezogen. Andere eigenständige Lasten bleiben nach ihren Zuordnungen nutzbar.

**Quelle** KL

**Stand** B/R

**Prüfhinweis** TR · [test_cascade_learning_preserves_historical_attribution](../../tests/ha/test_history_recorder.py#L1104)

**Anwendungsfälle** [UC-0041](#uc-0041)

**Primäre ADR** [ADR-065](#adr-065)

<a id="bm-last-049"></a>
#### BM-LAST-049 · Zeitgültige Verbrauchszuordnung

[Quelle](05-verbraucher.md#bm-last-049)

**Vertrag** Das Verbrauchslernen muss die je Stunde gültige Konfigurationsepoche verwenden.

**Abnahmekriterium** Eine Stunde mit Zuordnungswechsel bleibt ungelernt. Ein unveränderter Stand erzeugt keine neue Epoche. Historische gültige Stunden behalten ihre Werte und Tagestypen.

**Quelle** KL

**Stand** B/R

**Prüfhinweis** TR · [test_cascade_learning_preserves_historical_attribution](../../tests/ha/test_history_recorder.py#L1104), [test_failed_second_epoch_retries_whole_missing_day](../../tests/ha/test_history_recorder.py#L1252)

**Anwendungsfälle** [UC-0041](#uc-0041)

**Primäre ADR** [ADR-065](#adr-065)

<a id="bm-last-050"></a>
#### BM-LAST-050 · Explizite Reparatur des Verbrauchsprofils

[Quelle](05-verbraucher.md#bm-last-050)

**Vertrag** Die Integration muss historische AC-Tageswerte ausschließlich auf ausdrücklich bestätigtem Zeitraum und bei erfolgreicher Reparatur ersetzen.

**Abnahmekriterium** `repair_consumption_history` benötigt `since` und bestätigte Zuordnung. Ältere Tage, DC und Recorder-Rohwerte bleiben erhalten. Fehler oder keine brauchbaren AC-Stunden erhalten den bisherigen Stand.

**Quelle** KL

**Stand** B/R

**Prüfhinweis** TR · [test_explicit_repair_only_changes_confirmed_ac_days](../../tests/ha/test_history_recorder.py#L1185), [test_repair_failure_preserves_previous_state](../../tests/ha/test_history_recorder.py#L1224)

**Anwendungsfälle** [UC-0041](#uc-0041)

**Primäre ADR** [ADR-065](#adr-065)

<a id="bm-last-051"></a>
#### BM-LAST-051 · Optionale Gerätewerte

[Quelle](05-verbraucher.md#bm-last-051)

**Vertrag** Die Gerätekonfiguration muss Leistung, kumulierte Energie, Gesamtlaufzeit und Restlaufzeit einzeln zuordnen oder entfernen können.

**Abnahmekriterium** Ein Gerät bleibt ohne diese Felder konfigurierbar. Nach Entfernen wird der frühere Eingabewert nicht weiter verwendet.

**Quelle** AT

**Stand** B/R

**Prüfhinweis** TK · [test_appliance_optional_sensors_can_be_saved_and_removed](../../tests/ha/test_config_flow.py#L2574)

**Anwendungsfälle** [UC-0044](#uc-0044)

**Primäre ADR** [ADR-066](#adr-066)

<a id="bm-last-052"></a>
#### BM-LAST-052 · Normierte Gerätezeiten

[Quelle](05-verbraucher.md#bm-last-052)

**Vertrag** Die Laufzeitprognose muss gültige Dauerformate und Zeitpunkte vereinheitlichen.

**Abnahmekriterium** s/min/h, HH:MM und HH:MM:SS ergeben äquivalente Dauerwerte, Werte ohne Einheit gelten als Minuten. Ein Restzeit-Timestamp bezeichnet das Programmende. Ungültige Daten fallen auf die vorhandene Dauerlogik zurück.

**Quelle** AT

**Stand** B/R

**Prüfhinweis** TG · [test_duration_units_and_invalid_values](../../tests/ha/test_appliance_learning.py#L45), [test_duration_end_timestamp](../../tests/ha/test_appliance_learning.py#L50), [test_timestamp_live_snapshot_restored_mid_run_and_invalid_total](../../tests/ha/test_appliance_learning.py#L396)

**Anwendungsfälle** [UC-0044](#uc-0044)

**Primäre ADR** [ADR-066](#adr-066)

<a id="bm-last-053"></a>
#### BM-LAST-053 · Tatsächlicher Programmstart

[Quelle](05-verbraucher.md#bm-last-053)

**Vertrag** Die Lauferkennung muss vom Betriebszustand ausgehen.

**Abnahmekriterium** Eine allein gemeldete Restzeit startet keinen Lauf. Eine erkannte Pause gehört zum selben Lauf, Fehler oder Abbruch verhindern die Lernübernahme.

**Quelle** AT, AS

**Stand** B/R

**Prüfhinweis** TG · [test_duration_does_not_detect_activity_and_kw_is_normalized](../../tests/ha/test_appliance_learning.py#L283), [test_pause_is_one_cycle_and_abort_does_not_teach](../../tests/ha/test_appliance_learning.py#L364)

**Anwendungsfälle** [UC-0044](#uc-0044)

**Primäre ADR** [ADR-066](#adr-066)

<a id="bm-last-054"></a>
#### BM-LAST-054 · Prognose eines laufenden Programms

[Quelle](05-verbraucher.md#bm-last-054)

**Vertrag** Die Laufzeitprognose muss die gültige gemeldete Gesamt- und Restdauer vorrangig nutzen.

**Abnahmekriterium** Gültige Gesamtdauer übersteuert gelernte Dauer. Gültige Restdauer übersteuert berechnete Restzeit. Restenergie entspricht höchstens der Energie eines Laufs.

**Quelle** AT, AP

**Stand** B/R

**Prüfhinweis** TD · [test_active_program_and_reported_times_match_planner_inputs](../../tests/ha/test_appliance_views.py#L144), TG · [test_coordinator_uses_live_duration_and_learned_energy](../../tests/ha/test_appliance_learning.py#L233)

**Anwendungsfälle** [UC-0044](#uc-0044)

**Primäre ADR** [ADR-066](#adr-066)

<a id="bm-last-055"></a>
#### BM-LAST-055 · Vollständiger Lernlauf

[Quelle](05-verbraucher.md#bm-last-055)

**Vertrag** Das Gerätelernen muss nur nach beobachtetem Stillstand und Start einen vollständigen störungsfreien Messlauf übernehmen.

**Abnahmekriterium** Ein Abbruch, Erkennungsausfall, defekte Reihe oder eine Messlücke von mehr als zehn Minuten führt zu keiner Probe. Ein Neustart kann einen laufenden Vorgang weiterhin prognostizieren, verwirft aber dessen offene Lernmessung.

**Quelle** AT, AP

**Stand** B/R

**Prüfhinweis** TG · [test_incomplete_or_invalid_cycles_do_not_teach](../../tests/ha/test_appliance_learning.py#L198), [test_detection_dropout_invalidates_measured_cycle](../../tests/ha/test_appliance_learning.py#L440), [test_program_profile_persistence_and_midrun_start](../../tests/ha/test_appliance_learning.py#L614)

**Anwendungsfälle** [UC-0044](#uc-0044)

**Primäre ADR** [ADR-067](#adr-067)

<a id="bm-last-056"></a>
#### BM-LAST-056 · Energie aus Messlauf

[Quelle](05-verbraucher.md#bm-last-056)

**Vertrag** Das Gerätelernen muss gültige Zählerdifferenzen bevorzugen und andernfalls vollständige Leistungsmessungen integrieren.

**Abnahmekriterium** Ein Zählerrücksprung verwirft dessen Teilreihe. Eine vollständige normierte Leistungsreihe kann die Probe weiterhin liefern.

**Quelle** AT

**Stand** B/R

**Prüfhinweis** TG · [test_complete_cycle_learns_meter_or_integrated_power](../../tests/ha/test_appliance_learning.py#L176), [test_reset_counter_can_fall_back_to_complete_power_measurement](../../tests/ha/test_appliance_learning.py#L211)

**Anwendungsfälle** [UC-0044](#uc-0044)

**Primäre ADR** [ADR-067](#adr-067)

<a id="bm-last-057"></a>
#### BM-LAST-057 · Programmzuordnung

[Quelle](05-verbraucher.md#bm-last-057)

**Vertrag** Die Konfiguration muss aktives Programm und Programmauswahl als getrennte optionale Eingänge anbieten.

**Abnahmekriterium** Sensor, Select und Input Select sind als Zuordnung möglich. Aus Laufphase, Gerätename und Leistung wird kein Programm erzeugt.

**Quelle** AP

**Stand** B/R

**Prüfhinweis** TK · [test_appliance_optional_sensors_can_be_saved_and_removed](../../tests/ha/test_config_flow.py#L2574), TG · [test_program_names_require_an_explicit_valid_state](../../tests/ha/test_appliance_learning.py#L486)

**Anwendungsfälle** [UC-0044](#uc-0044)

**Primäre ADR** [ADR-066](#adr-066)

<a id="bm-last-058"></a>
#### BM-LAST-058 · Zuordnung einer Lernprobe

[Quelle](05-verbraucher.md#bm-last-058)

**Vertrag** Das Gerätelernen muss den ersten gültigen gemeldeten aktiven Programmnamen während des Laufs binden.

**Abnahmekriterium** Eine späte erste Meldung wird angenommen. Später unbekannt oder Reset am Ende ändert die Bindung nicht. Ein widersprechender gültiger Name verwirft die Laufmessung.

**Quelle** AP

**Stand** B/R

**Prüfhinweis** TG · [test_late_program_arrival_and_conflict_do_not_mislabel_cycles](../../tests/ha/test_appliance_learning.py#L519)

**Anwendungsfälle** [UC-0044](#uc-0044)

**Primäre ADR** [ADR-067](#adr-067)

<a id="bm-last-059"></a>
#### BM-LAST-059 · Programmspezifisches Profil

[Quelle](05-verbraucher.md#bm-last-059)

**Vertrag** Das Gerätelernen muss Medianwerte aus den letzten 20 gültigen Energie-Dauer-Paaren des Geräts und Programms bilden.

**Abnahmekriterium** Es bleiben höchstens 32 zuletzt gelernte Programme gespeichert. Energie über 10 kWh, Dauer über 24 Stunden und nichtpositive Werte werden verworfen. Unbekannte Programme fallen auf Gerätewerte oder Konfiguration zurück.

**Quelle** AP, AT

**Stand** B/R

**Prüfhinweis** TG · [test_program_storage_validation_and_bounds](../../tests/ha/test_appliance_learning.py#L546), [test_program_profiles_keep_separate_energy_duration_and_aggregate_fallback](../../tests/ha/test_appliance_learning.py#L506)

**Anwendungsfälle** [UC-0044](#uc-0044)

**Primäre ADR** [ADR-067](#adr-067)

<a id="bm-last-060"></a>
#### BM-LAST-060 · Speicherung abgeschlossener Profile

[Quelle](05-verbraucher.md#bm-last-060)

**Vertrag** Die Integration muss abgeschlossene Gerätemessungen und Programme nach Neustart wiederverwenden können.

**Abnahmekriterium** Ein gültiges gespeichertes Profil ist wieder verfügbar. Fehlerhafte gespeicherte Werte werden verworfen und ein offener Lauf erhält keine früher unbeobachtete Lernzeit.

**Quelle** AP, AT

**Stand** B/R

**Prüfhinweis** TG · [test_program_profile_persistence_and_midrun_start](../../tests/ha/test_appliance_learning.py#L614), [test_learning_store_roundtrip_and_sensor_tracking](../../tests/ha/test_appliance_learning.py#L415)

**Anwendungsfälle** [UC-0044](#uc-0044)

**Primäre ADR** [ADR-067](#adr-067)

<a id="bm-last-061"></a>
#### BM-LAST-061 · Programmauswahl für Vorschau

[Quelle](05-verbraucher.md#bm-last-061)

**Vertrag** Die Startempfehlung muss bei stillstehendem Gerät eine gültige Programmauswahl als Vorschau verwenden.

**Abnahmekriterium** Die Vorschau nutzt das gewählte Profil anstelle der veralteten Gesamtdauer eines vorherigen Programms. Die Auswahl kennzeichnet keine Messprobe.

**Quelle** AP

**Stand** B/R

**Prüfhinweis** TG · [test_selected_program_preview_and_active_program_learning](../../tests/ha/test_appliance_learning.py#L571)

**Anwendungsfälle** [UC-0044](#uc-0044)

**Primäre ADR** [ADR-066](#adr-066)

<a id="bm-last-062"></a>
#### BM-LAST-062 · Geschaltete Geräteversorgung

[Quelle](05-verbraucher.md#bm-last-062)

**Vertrag** Die Gerätebeobachtung muss eine bestätigte Unterbrechung der zugeordneten Versorgung als Laufunterbrechung behandeln.

**Abnahmekriterium** Nachgeschaltete Sensoren dürfen bei OFF fehlen. Ein unterbrochener Lauf erzeugt keine abgeschlossene Messprobe. Vor dem erneuten Einschalten publizierte Werte können den neuen Lauf nicht belegen.

**Quelle** AV

**Stand** B/L

**Prüfhinweis** TD · [test_switched_supply_interrupts_cycle_and_requires_new_observation](../../tests/ha/test_appliance_views.py#L735), [test_switched_program_and_duration_require_an_actual_new_report](../../tests/ha/test_appliance_views.py#L791)

**Anwendungsfälle** [UC-0045](#uc-0045)

**Primäre ADR** [ADR-067](#adr-067)

<a id="bm-last-063"></a>
#### BM-LAST-063 · Optionale Ausfallsperre für Haushaltsgeräte

[Quelle](05-verbraucher.md#bm-last-063)

**Vertrag** Die Gerätebeobachtung muss bei aktivierter Ausfallsperre fehlende konfigurierte Signale als Sperre für Beobachtung und Startvorschlag anwenden.

**Abnahmekriterium** Ein Sensorverlust pausiert das betroffene Gerät. Die Beobachtungssperre bleibt auch bei abgeschalteter Startempfehlung erkennbar. In der Standardeinstellung bleibt bei ausgeschalteter Versorgung ein manuell nutzbarer Startvorschlag möglich.

**Quelle** AV

**Stand** B/L

**Prüfhinweis** TD · [test_configured_sensor_dropout_can_suspend_one_appliance](../../tests/ha/test_appliance_views.py#L847), [test_start_advice_for_a_manually_powered_appliance](../../tests/ha/test_appliance_views.py#L888)

**Anwendungsfälle** [UC-0045](#uc-0045)

**Primäre ADR** [ADR-067](#adr-067)

<a id="bm-last-064"></a>
#### BM-LAST-064 · Geräteenergie im Verbrauchsprofil

[Quelle](05-verbraucher.md#bm-last-064)

**Vertrag** Das Verbrauchslernen muss den Geräteabzug aus gültiger Messung oder aus über die Stunde belegtem ausbleibendem Verbrauch bestimmen. Die optionale Einstellung für im ausgeschalteten Zustand offline meldende Geräte erfordert getrennte Erkennungs- und Leistungsquellen.

**Abnahmekriterium** Ein kompatibler eindeutig zugeordneter Energiezähler oder lückenlose Evidenz für 0 Wh erlaubt die AC-Bereinigung. Eine Zählerdifferenz erfordert benachbarte physische Stunden derselben Bindung sowie konsistente Summen und Zählerstände. Reset, Lücke und Bindungswechsel sperren das betroffene Paar. Ein Widerspruch etwa durch bestätigten Lauf sperrt auch einen rechnerischen Nullwert. Nach gemeldetem AUS und gemeldeten 0 W beginnt ein Offline-Nachweis erst mit der zweiten ausdrücklich gemeldeten Nichterreichbarkeit im selben belegten Recorder-Lauf. Abweichende Meldungen oder eine Recorder-Grenze beenden ihn. Ein zugeordneter Versorgungsschalter oder die Ausfallsperre sperrt diese Annahme. Unbelegte oder widersprüchliche Energie lässt AC ungeklärt, DC bleibt unabhängig. Altbestand ohne zusätzliche Zuordnung behält seine Behandlung.

**Quelle** AV, AT

**Stand** B/L

**Prüfhinweis** TR · [test_meter_behind_switched_supply_only_cleans_proven_hours](../../tests/ha/test_history_recorder.py#L1346), [test_meter_gap_preserves_legacy_or_explicit_suspension](../../tests/ha/test_history_recorder.py#L1414) · [test_appliance_subentry_reconfigure_updates_title_and_data](../../tests/ha/test_config_flow.py#L1509) · [test_ac_learns_when_zero_power_and_confirmed_off_cover_the_hour](../../tests/ha/test_history_recorder.py#L1454) · [test_appliance_counter_rejects_adjusted_sum_disagreeing_with_register](../../tests/ha/test_history_recorder.py#L1755) · [test_appliance_counter_uses_adjacent_rows_within_its_binding](../../tests/ha/test_history_recorder.py#L1573) · [test_appliance_zero_energy_conflict_excludes_only_ac](../../tests/ha/test_history_recorder.py#L1627) · [test_appliance_zero_statistics_require_timely_power_after_supply_edge](../../tests/ha/test_history_recorder.py#L1703) · [test_offline_opt_in_requires_joint_explicit_shutdown_in_one_recorder_run](../../tests/ha/test_history_recorder.py#L1493)

**Anwendungsfälle** [UC-0045](#uc-0045)

**Primäre ADR** [ADR-065](#adr-065)

<a id="bm-last-065"></a>
#### BM-LAST-065 · Geräteempfehlung zur manuellen Nutzung

[Quelle](05-verbraucher.md#bm-last-065)

**Vertrag** Die Integration muss ein Startfenster als Empfehlung für den Betreiber veröffentlichen, wenn die Prognose den vollständigen Durchgang ohne Mehrimport und innerhalb der SOC-Grenzen abdeckt.

**Abnahmekriterium** Ein zu kurzer Horizont und verletzte Import- oder SOC-Grenzen entziehen die Empfehlung. Ein aktualisiertes Programm oder ein Schutzstopp entwertet einen alten Startvorschlag. Die Veröffentlichung erzeugt keinen Gerätebefehl.

**Quelle** AS, AP

**Stand** B/R

**Prüfhinweis** TD · [test_program_change_and_floor_guard_revoke_current_start_advice](../../tests/ha/test_appliance_views.py#L574), [test_registered_start_window_updates_on_program_change_and_floor_guard](../../tests/ha/test_appliance_views.py#L694), [Planungsberatung](../../tests/core/test_appliance_advisories.py) · [test_advisory_reasons_identify_actual_failed_gates](../../tests/core/test_appliance_advisories.py#L50) · [running sensor immediately withdraws start advice through late and failed refreshes](../../tests/browser/appliances.spec.mjs#L280)

**Anwendungsfälle** [UC-0044](#uc-0044)

**Primäre ADR** [ADR-068](#adr-068)

<a id="bm-last-070"></a>
#### BM-LAST-070 · Erreichbarer Tageshöchststand

[Quelle](05-verbraucher.md#bm-last-070)

**Vertrag** Der Planner muss den ohne Lasten erreichbaren Tageshöchststand am Ladeziel bei Lastbuchungen erhalten.

**Abnahmekriterium** Ein zulässiger kontinuierlicher Pre-Drain kann dafür bis zu einen SOC-Prozentpunkt pro lokalem Tag beanspruchen. Folgebuchungen teilen diese Toleranz. Import- und Schutzgrenzen gelten weiter.

**Quelle** SU

**Stand** B/R

**Prüfhinweis** TO · [test_r5_plan_reaches_soc_max_on_every_day_the_base_does](../../tests/core/test_optimize.py#L4324), [Einspeisepriorität](../../tests/core/test_feedin_load_priority.py) · [test_predrain_peak_tolerance_survives_later_day_allocation](../../tests/core/test_feedin_load_priority.py#L177)

**Anwendungsfälle** [UC-0038](#uc-0038)

**Primäre ADR** [ADR-034](#adr-034)

<a id="bm-last-072"></a>
#### BM-LAST-072 · Mindestladeziel eines Speichers

[Quelle](05-verbraucher.md#bm-last-072)

**Vertrag** Der Planner muss ein gesetztes bevorzugtes Mindestladeziel für eigenständige energielimitierte Speicher und Kaskaden berücksichtigen.

**Abnahmekriterium** Fehlende Altwerte bleiben neutral. Ein Defizit oberhalb von max(50 Wh, 2 % der Kapazität) kann belegte Recovery auslösen. Neues Laden benötigt mindestens 15 Minuten oder die längere konfigurierte Mindestlaufzeit und mindestens 50 Wh AC-Eingangsenergie. Bereits bestätigtes Laden kann am oberen Ziel kürzer enden.

**Quelle** HS

**Stand** B/R

**Prüfhinweis** TZ · [test_disabled_minimum_is_a_neutral_constructor_default](../../tests/core/test_storage_recovery.py#L56), [test_new_standalone_storage_without_recovery_obeys_time_and_ac_energy_minima](../../tests/core/test_storage_recovery.py#L987), [test_observed_ongoing_charge_can_finish_at_gate_after_physical_dwell_expired](../../tests/core/test_storage_recovery.py#L1021)

**Anwendungsfälle** [UC-0038](#uc-0038)

**Primäre ADR** [ADR-062](#adr-062)

<a id="bm-last-073"></a>
#### BM-LAST-073 · Reihenfolge der Speicheraufgaben

[Quelle](05-verbraucher.md#bm-last-073)

**Vertrag** Der Planner muss geschützten Hausdienst, gewöhnliche Nutzlasten und Recovery vor Speicher-Top-up und steuerbarer Einspeisung berücksichtigen.

**Abnahmekriterium** Hausdienst kann erreichbare Recovery verdrängen. Innerhalb der vorrangigen Geräteaufgaben gilt der konfigurierte Rang. Auch Speicher ohne Mindestziel verdrängen fremde erreichbare Recovery nicht durch Top-up.

**Quelle** HS

**Stand** B/R

**Prüfhinweis** TZ · [test_public_plan_preserves_available_dcdc_before_optional_storage_charging](../../tests/core/test_storage_recovery.py#L635), [test_primary_tasks_follow_configured_priority](../../tests/core/test_storage_recovery.py#L103), [test_all_storage_topups_follow_foreign_minimum_recovery](../../tests/core/test_storage_recovery.py#L82)

**Anwendungsfälle** [UC-0038](#uc-0038)

**Primäre ADR** [ADR-062](#adr-062)

<a id="bm-last-074"></a>
#### BM-LAST-074 · Erfasster Lauf in der Referenz

[Quelle](05-verbraucher.md#bm-last-074)

**Vertrag** Die Planung muss Restverbrauch eines schon laufenden Haushaltsgeräts einmal in der Referenz führen.

**Abnahmekriterium** Die Hausgrundlast verwendet keine doppelt eingerechnete gemessene Geräteenergie. Ein bekannter Lauf bleibt an seinem tatsächlichen Zeitpunkt berücksichtigt.

**Quelle** HS

**Stand** B/R

**Prüfhinweis** [Recorder](../../tests/ha/test_history_recorder.py) · [test_appliance_exclusion_and_coverage_rule](../../tests/ha/test_history_recorder.py#L829), [Lastzeitreihe](../../tests/core/test_series.py) · [test_runtime_release_keeps_appliance_profile_at_original_time](../../tests/core/test_series.py#L489).

**Anwendungsfälle** [UC-0044](#uc-0044)

**Primäre ADR** [ADR-066](#adr-066)

<a id="bm-last-075"></a>
#### BM-LAST-075 · Lernen typischer Lastleistung

[Quelle](05-verbraucher.md#bm-last-075)

**Vertrag** Der Battery Manager muss die Planungsleistung automatisch gesteuerter Lasten aus belegtem Betrieb robust schätzen.

**Abnahmekriterium** Stillstand und manuelle Läufe trainieren die Schätzung nicht. Ein kurzer Einschaltspitzenwert dominiert den zeitgewichteten Median nicht.

**Quelle** RP, LS

**Stand** B/R

**Prüfhinweis** TS · [test_learned_power_is_robust_estimate](../../tests/ha/test_load_switching.py#L3549), [test_standby_power_never_seeds_ema](../../tests/ha/test_load_switching.py#L561), [test_manual_run_never_trains_planning_power](../../tests/ha/test_load_switching.py#L596) · [test_818_incident_transient_never_learned](../../tests/ha/test_load_switching.py#L3670)

**Anwendungsfälle** [UC-0046](#uc-0046)

**Primäre ADR** [ADR-037](#adr-037)

<a id="bm-last-076"></a>
#### BM-LAST-076 · Manuelle Leistungskalibrierung

[Quelle](05-verbraucher.md#bm-last-076)

**Vertrag** Die Integration muss unterstützten Speicherlasten eine ausdrücklich gestartete Messung der Planungsleistung anbieten.

**Abnahmekriterium** Nur bestätigte Aktivierung beginnt die Messung. Erfolgreicher Lauf übernimmt den Median. Abbruch, Timeout oder Unterbrechung vor Neustart erhalten den alten Wert.

**Quelle** KA, LS

**Stand** B/R

**Prüfhinweis** TS · [test_manual_power_calibration_bypasses_plan_and_learns_median](../../tests/ha/test_load_switching.py#L3248), [test_manual_power_calibration_requires_confirmed_activation](../../tests/ha/test_load_switching.py#L3442), [test_manual_power_calibration_timeout_preserves_value](../../tests/ha/test_load_switching.py#L3415), [test_interrupted_power_calibration_is_stopped_before_planning](../../tests/ha/test_load_switching.py#L3470)

**Anwendungsfälle** [UC-0046](#uc-0046)

**Primäre ADR** [ADR-037](#adr-037)

<a id="bm-last-077"></a>
#### BM-LAST-077 · Anhaltende Leistungsabweichung

[Quelle](05-verbraucher.md#bm-last-077)

**Vertrag** Der Battery Manager muss eine anhaltend gemessene Abweichung einer automatischen Last nach der konfigurierten Dauer und Schwelle anzeigen.

**Abnahmekriterium** Kurzzeitige Abweichung und manueller Betrieb lösen keine Warnung aus. Schwelle 0 % deaktiviert die Warnung.

**Quelle** BW, LS

**Stand** B/R

**Prüfhinweis** TS · [test_power_warning_after_sustained_deviation](../../tests/ha/test_load_switching.py#L661), [test_power_warning_ignores_manual_runs](../../tests/ha/test_load_switching.py#L711), [test_power_warning_disabled_at_zero_percent](../../tests/ha/test_load_switching.py#L761)

**Anwendungsfälle** [UC-0046](#uc-0046)

**Primäre ADR** [ADR-069](#adr-069)

<a id="bm-last-078"></a>
#### BM-LAST-078 · Gelatchte Last im Schattenplan

[Quelle](05-verbraucher.md#bm-last-078)

**Vertrag** Der Battery Manager muss eine gelatchte Last anhand gemessener Leistung und des sonst zulässigen ungestörten Startpfads bewerten.

**Abnahmekriterium** Eine Bediener-Rücksetzung oder Rückkehr gemessener Leistung ins Sollband löst die Sperre. Ein durch den Schattenplan gedeckter Lauf kann unter den Schutzgrenzen bleiben, auch wenn die normale Buchung wegen der kleinen Messleistung anders ausfällt.

**Quelle** BW

**Stand** B/R

**Prüfhinweis** TS · [test_f5_latched_warning_plans_measured_power](../../tests/ha/test_load_switching.py#L1036), [test_f11_shadow_plan_holds_battery_fed_pass2_run](../../tests/ha/test_load_switching.py#L1449), [test_f10_hold_back_in_band_releases_latch_and_learns](../../tests/ha/test_load_switching.py#L1364) · [test_f10_reset_clears_latch_without_learning](../../tests/ha/test_load_switching.py#L1144)

**Anwendungsfälle** [UC-0046](#uc-0046)

**Primäre ADR** [ADR-069](#adr-069)

<a id="bm-last-079"></a>
#### BM-LAST-079 · Behälterprognose als Hinweis

[Quelle](05-verbraucher.md#bm-last-079)

**Vertrag** Der Battery Manager muss eine aktivierte Behälterprognose auf Hinweise beschränken.

**Abnahmekriterium** Bei geplantem Lauf kann vor Erreichen der geschätzten Füllung einmal benachrichtigt werden. Die Schätzung erzeugt keinen Ausschaltauftrag und keine reduzierte Planner-Laufzeit.

**Quelle** BW

**Stand** B/R

**Prüfhinweis** TS · [test_v6_tank_notification_once_below_lead](../../tests/ha/test_load_switching.py#L1546), [test_v6_tank_no_notification_when_not_planned](../../tests/ha/test_load_switching.py#L1597), [test_v6_tank_prediction_never_caps_planner_state](../../tests/ha/test_load_switching.py#L1106)

**Anwendungsfälle** [UC-0046](#uc-0046)

**Primäre ADR** [ADR-069](#adr-069)

<a id="bm-last-080"></a>
#### BM-LAST-080 · Mindestpause nach kurzer Planunterbrechung

[Quelle](05-verbraucher.md#bm-last-080)

**Vertrag** Der Battery Manager muss die dokumentierte kurze Fortsetzungsregel auf bloße Empfehlungsunterbrechungen begrenzen.

**Abnahmekriterium** Nur ein berechtigter schneller Wiedereinstieg kann die Mindestauszeit aussetzen. Schutzstopps, abgelaufenes Fenster und überschrittenes Wiederanlauflimit behalten die Mindestauszeit.

**Quelle** NL

**Stand** B/R

**Prüfhinweis** TS · [test_flicker_continuation_waives_min_off](../../tests/ha/test_load_switching.py#L4462), [test_flicker_after_window_keeps_min_off](../../tests/ha/test_load_switching.py#L4486), [test_g4_stop_is_not_a_flicker_continuation](../../tests/ha/test_load_switching.py#L4509), [test_flicker_pingpong_cap_restores_min_off](../../tests/ha/test_load_switching.py#L4544)

**Anwendungsfälle** [UC-0046](#uc-0046)

**Primäre ADR** [ADR-039](#adr-039)

<a id="bm-last-081"></a>
#### BM-LAST-081 · Fossibot-Ladesteuerung

[Quelle](05-verbraucher.md#bm-last-081)

**Vertrag** Der separat installierte Ladepausen-Blueprint muss bestätigten Eingang und numerisch verfügbaren Gerätetimer prüfen, bevor er den Ladehelfer in einen Gerätebefehl übersetzt.

**Abnahmekriterium** Exakt `on` setzt den Timer auf null. Sonst setzt der Adapter zehn Minuten und erneuert alle zwei Minuten. Der Adapter schaltet weder Eingang noch Ausgang.

**Quelle** FP

**Stand** B/R

**Prüfhinweis** TF · [test_timer_contract_has_ten_minute_pause_and_two_minute_renewal](../../tests/ha/test_fossibot_charge_pause.py#L133), [test_only_explicit_on_allows_charge_without_switching_passthrough](../../tests/ha/test_fossibot_charge_pause.py#L157), [test_unpowered_or_unknown_socket_never_receives_device_commands](../../tests/ha/test_fossibot_charge_pause.py#L203)

**Anwendungsfälle** [UC-0047](#uc-0047)

**Primäre ADR** [ADR-070](#adr-070)

<a id="bm-last-082"></a>
#### BM-LAST-082 · Abgleich der Fossibot-Ladepause

[Quelle](05-verbraucher.md#bm-last-082)

**Vertrag** Der Ladepausen-Blueprint muss nach Neustart und Rückkehr des Geräts den aktuellen Helferzustand erneut abgleichen.

**Abnahmekriterium** Ein Offline-Gerät wird nach Wiederkehr versorgt. Die Pausenerneuerung hängt nicht vom angezeigten Countdown ab. Ein abgelaufener Timer während Ausfall kann wieder Laden zulassen.

**Quelle** FP

**Stand** B/R

**Prüfhinweis** TF · [test_offline_device_is_reconciled_after_socket_wake](../../tests/ha/test_fossibot_charge_pause.py#L184), [test_reload_reconciles_without_helper_edge](../../tests/ha/test_fossibot_charge_pause.py#L225), [test_renewal_does_not_depend_on_countdown_telemetry](../../tests/ha/test_fossibot_charge_pause.py#L171)

**Anwendungsfälle** [UC-0047](#uc-0047)

**Primäre ADR** [ADR-070](#adr-070)

<a id="bm-last-083"></a>
#### BM-LAST-083 · Meldung fehlender physischer Ladepause

[Quelle](05-verbraucher.md#bm-last-083)

**Vertrag** Der Ladepausen-Blueprint muss fortgesetztes physisch gemeldetes Laden bei gesperrter Freigabe und eingeschaltetem Eingang nach zwei Minuten als Störung melden.

**Abnahmekriterium** Die Meldung entsteht auch bei nicht verfügbarem Timer. Sie endet bei neuer Freigabe oder bestätigtem OFF des Eingangs oder der Ladung.

**Quelle** FP

**Stand** B/R

**Prüfhinweis** TF · [test_failed_pause_warning_survives_unavailable_timer_and_clears_on_recovery](../../tests/ha/test_fossibot_charge_pause.py#L254), [test_brief_feedback_lag_does_not_raise_failure_warning](../../tests/ha/test_fossibot_charge_pause.py#L278)

**Anwendungsfälle** [UC-0047](#uc-0047)

**Primäre ADR** [ADR-070](#adr-070)

<a id="bm-last-085"></a>
#### BM-LAST-085 · Ausführungsgrenzen in der Lastenanzeige

[Quelle](05-verbraucher.md#bm-last-085)

**Vertrag** Die Lasten- und Kaskadenkarten müssen die veröffentlichten Ausführungsgrenzen eines Lastpfads erläutern.

**Abnahmekriterium** Eine gebuchte Frist, ein unverbindlicher Vorschlag und ein unbestätigter Wiederanlauf werden unterschiedlich dargestellt.

**Quelle** KK, LK

**Stand** B/R

**Prüfhinweis** TD · [execution constraints distinguish deadlines, proposals and unconfirmed restart in both languages](../../tests/frontend/cascade-card.test.mjs#L1081)

**Anwendungsfälle** [UC-0046](#uc-0046)

**Primäre ADR** [ADR-071](#adr-071)

<a id="bm-last-086"></a>
#### BM-LAST-086 · Freeze-Nachweis bei Stillstand

[Quelle](05-verbraucher.md#bm-last-086)

**Vertrag** Die Ausführung muss eine falsche F4-Sperre bei belegtem Stillstand freigeben.

**Abnahmekriterium** Unterhalb der Standby-Schwelle beginnen gleichbleibender SOC und Leistung keinen Freeze-Nachweis. Ein bestätigt ausgeschalteter Eingang kann die Freigabe mit gespeichertem Standby-Wert belegen, ein unerreichbarer Eingang nicht. Eine belegte G2-Sperre bleibt getrennt.

**Quelle** LS, [Freeze-Wächter](../CURRENT_CONTRACTS.md#fossibot-stillstand-und-freeze-wächter-ab-0591)

**Stand** B/R

**Prüfhinweis** TS · [test_idle_freeze_false_positive_recovers_after_reload](../../tests/ha/test_load_switching.py#L4734), [test_offline_freeze_repair_requires_confirmed_off_and_standby_evidence](../../tests/ha/test_load_switching.py#L4797)

**Anwendungsfälle** [UC-0046](#uc-0046)

**Primäre ADR** [ADR-061](#adr-061)

<a id="bm-last-087"></a>
#### BM-LAST-087 · Freeze-Nachweis bei Ladepause

[Quelle](05-verbraucher.md#bm-last-087)

**Vertrag** Die Ausführung muss bei bestätigt ausgeschaltetem Lade-Gate die Erfassung neuer F4-Evidenz unterbrechen.

**Abnahmekriterium** Konstante positive Passthrough-Leistung zählt allein nicht. Ein unbekanntes Gate löscht beobachtete Evidenz nicht. Vorher belegte positive F4- oder G2-Sperren bleiben wirksam.

**Quelle** FP, LS

**Stand** B/R

**Prüfhinweis** TS · [test_paused_passthrough_resets_freeze_clock_until_charge_gate_reopens](../../tests/ha/test_load_switching.py#L4901), [test_unknown_charge_gate_does_not_discard_freeze_evidence](../../tests/ha/test_load_switching.py#L4944), [test_charge_gate_off_preserves_existing_freeze_fault](../../tests/ha/test_load_switching.py#L4968)

**Anwendungsfälle** [UC-0046](#uc-0046)

**Primäre ADR** [ADR-061](#adr-061)

<a id="bm-last-088"></a>
#### BM-LAST-088 · Zeitstempel der Last-SOC-Ablesung

[Quelle](05-verbraucher.md#bm-last-088)

**Vertrag** Die Prognose muss den verwendeten Last-SOC mit Herkunft und beobachteter Meldungszeit ausweisen.

**Abnahmekriterium** Livewert, Cache und unbekannter SOC sind unterscheidbar. Ein Reread setzt das Alter nicht neu. Fehlt eine gültige Meldungszeit, bleiben Zeit und Alter unbekannt.

**Quelle** [SOC-Diagnose](../CURRENT_CONTRACTS.md#soc-diagnose-und-recorder-0641)

**Stand** B/R

**Prüfhinweis** TS · [test_soc_diagnostic_publication_survives_reread_and_sleep](../../tests/ha/test_load_switching.py#L5810), [test_soc_diagnostic_unknown_age_never_uses_cache_reread_time](../../tests/ha/test_load_switching.py#L5851), [test_soc_diagnostic_plan_capture_is_coherent_during_async_planning](../../tests/ha/test_load_switching.py#L5876)

**Anwendungsfälle** [UC-0040](#uc-0040)

**Primäre ADR** [ADR-061](#adr-061)

<a id="bm-last-089"></a>
#### BM-LAST-089 · Unbelegte historische Kaskadenzuordnung

[Quelle](05-verbraucher.md#bm-last-089)

**Vertrag** Das Verbrauchslernen muss bestehende historische AC-Werte ohne belegte Kaskadenzuordnung vom aktiven Profil ausschließen.

**Abnahmekriterium** Der Bestand bleibt erhalten. Neue oder ausdrücklich reparierte Werte werden mit gültiger Konfiguration einbezogen.

**Quelle** [Kaskaden im Verbrauchslernen](../F-CASCADE-CONSUMPTION.md) R5

**Stand** B/R

**Prüfhinweis** [Verbrauchsprofile](../../tests/ha/test_history_profile.py) · [test_legacy_cascade_history_is_preserved_but_not_used](../../tests/ha/test_history_profile.py#L441)

**Anwendungsfälle** [UC-0041](#uc-0041)

**Primäre ADR** [ADR-065](#adr-065)

<a id="bm-last-090"></a>
#### BM-LAST-090 · Gerätewerte nach fehlgeschlagener Planung

[Quelle](05-verbraucher.md#bm-last-090)

**Vertrag** Die Gerätesicht muss bekannte Beobachtungen und Profile nach fehlgeschlagener Neuplanung verfügbar halten.

**Abnahmekriterium** Ein abgelaufener Startvorschlag bleibt bei Planungsverlust gesperrt. Das vorhandene Geräteprofil bleibt einsehbar.

**Quelle** [Gerätesichtbarkeit](../APPLIANCE_VISIBILITY.md)

**Stand** B/R

**Prüfhinweis** [Geräteansichten](../../tests/ha/test_appliance_views.py) · [test_advisories_expire_and_do_not_hide_profiles_after_plan_failure](../../tests/ha/test_appliance_views.py#L319) · [running sensor immediately withdraws start advice through late and failed refreshes](../../tests/browser/appliances.spec.mjs#L280)

**Anwendungsfälle** [UC-0044](#uc-0044)

**Primäre ADR** [ADR-068](#adr-068)

<a id="bm-last-091"></a>
#### BM-LAST-091 · Begründete Lernbeobachtungen

[Quelle](05-verbraucher.md#bm-last-091)

**Vertrag** Die Gerätesicht muss die letzten 20 angenommenen oder verworfenen Lernbeobachtungen mitsamt konkretem Ergebnis erläutern.

**Abnahmekriterium** Eine verworfene Messung zeigt den Grund. Einzelne Programmproben bleiben als Einzelmessung erkennbar. Altprofile ohne Zeit oder Dauer zeigen diese Werte als unbekannt.

**Quelle** [Gerätesichtbarkeit](../APPLIANCE_VISIBILITY.md)

**Stand** B/R

**Prüfhinweis** [Lernhistorie](../../tests/ha/test_appliance_history.py) · [test_history_is_bounded_without_truncating_legacy_profile_samples](../../tests/ha/test_appliance_history.py#L245), [test_rejected_cycles_have_concrete_reasons](../../tests/ha/test_appliance_history.py#L131), [test_profile_statistics_preserve_legacy_unknown_dates_and_device_energy_only](../../tests/ha/test_appliance_history.py#L25)

**Anwendungsfälle** [UC-0044](#uc-0044)

**Primäre ADR** [ADR-067](#adr-067)

<a id="bm-last-096"></a>
#### BM-LAST-096 · Nur ausgewählten Speicher laden

[Quelle](05-verbraucher.md#bm-last-096)

**Vertrag** Die Einzel- und Kaskadensteuerung müssen die Ladefreigabe auf den bestellten Zusatzspeicher begrenzen.

**Abnahmekriterium** B2 darf nach bestätigten Vorstufen über B1 laden. Dessen Lade-Gate bleibt aus. Ein bereits fremd geführter Durchleitungsaktor bleibt in fremder Hand.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_downstream_grid_charge_requires_real_feedback_at_each_stage](../../tests/ha/test_grid_storage.py#L366) · [test_selected_storage_charges_on_foreign_passthrough_and_stops_at_target](../../tests/ha/test_grid_storage.py#L155) · [test_downstream_probe_uses_only_the_required_supply_actors](../../tests/ha/test_grid_probe.py#L516)

**Anwendungsfälle** [UC-0071](#uc-0071)

**Primäre ADR** [ADR-120](#adr-120)

<a id="bm-last-097"></a>
#### BM-LAST-097 · Schutz vorhandener Lastpfade

[Quelle](05-verbraucher.md#bm-last-097)

**Vertrag** Netzladung muss Schutz, Gerätezeiten, Kalibrierung, geschützte Endlasten und manuelle Eingriffe respektieren.

**Abnahmekriterium** Ein geschützter Pfad schaltet nicht ein. Ein manuell ausgeschaltetes Gate beendet den aktuellen Zusatzauftrag ohne erneuten Start.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_cascade_readiness_distinguishes_disabled_route_from_enabled_route](../../tests/ha/test_grid_storage.py#L653) · [test_detected_draw_above_device_capacity_interrupts_active_grid_charge](../../tests/ha/test_grid_storage.py#L641) · [test_grid_charge_cannot_take_over_a_protected_cascade](../../tests/ha/test_grid_storage.py#L551) · [test_manual_gate_off_during_charge_interrupts_the_order](../../tests/ha/test_grid_storage.py#L583) · [test_single_charge_respects_minimum_off_and_calibration](../../tests/ha/test_grid_storage.py#L348) · [test_manual_gate_stop_faults_and_removes_portable_order](../../tests/ha/test_grid_charge.py#L2860) · [test_manual_setpoint_revokes_active_probe](../../tests/ha/test_grid_probe.py#L358) · [test_manual_input_off_does_not_repeat_the_probe](../../tests/ha/test_grid_probe.py#L371) · [test_auto_with_sleeping_output_and_long_input_dwell_skips_early_probe](../../tests/ha/test_grid_probe.py#L301) · [test_a_probe_cannot_create_cascade_dwell_overlapping_the_regular_slot](../../tests/ha/test_grid_probe.py#L318) · [test_manual_handover_survives_restart_without_a_state_change](../../tests/ha/test_grid_probe.py#L383) · [test_observed_off_then_neutral_on_does_not_restore_probe_ownership](../../tests/ha/test_grid_probe.py#L402) · [test_probe_without_valid_confirmation_cannot_claim_a_neutral_on](../../tests/ha/test_grid_probe.py#L428) · [test_probe_booking_without_an_on_command_never_stops_a_foreign_input](../../tests/ha/test_grid_probe.py#L457) · [test_cascade_probe_restart_never_switches_a_foreign_gate](../../tests/ha/test_grid_probe.py#L548)

**Anwendungsfälle** [UC-0071](#uc-0071)

**Primäre ADR** [ADR-120](#adr-120)

<a id="bm-last-098"></a>
#### BM-LAST-098 · Aufwecken mit neuer SOC-Meldung

[Quelle](05-verbraucher.md#bm-last-098)

**Vertrag** Ein schlafender Zusatzspeicher muss nach dem Aufwecken einen neuen gültigen SOC melden, bevor sein Lade-Gate geöffnet wird.

**Abnahmekriterium** Fehlt auch der Planungswert, darf der Manager innerhalb des bestätigten Auftragsfensters vor der günstigen Ladezeit einmal kurz die Versorgung zum Messen einschalten. Eine Vorschau, ein gültiger Planungswert oder ein ungültiges Signal lösen kein vorzeitiges Aufwecken aus. Laufende Ladungen, Gerätezeiten, Netzbudget und Schutzprüfungen haben Vorrang. Würde die anschließende Mindestpause den geplanten Ladebeginn verhindern, entfällt die vorgezogene Messung. Ohne neue Meldung bleibt das Gate aus. Ein gespeicherter Wert am oder über dem Ziel beendet keinen Auftrag. Der Auftrag wartet ohne Ladebefehl auf eine aktuelle Messung. Diese ersetzt die Schätzung sofort und bestimmt die weitere Planung und den Zielstopp. Bei Zeitablauf endet die Abfrage. Eigene Eingänge werden zurückgestellt, sobald Mindestlaufzeiten und der Schutz der Durchleitung dies erlauben.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_wake_requires_new_soc_and_times_out_with_the_gate_closed](../../tests/ha/test_grid_storage.py#L310) · [test_wake_starts_charging_only_after_a_post_command_soc_report](../../tests/ha/test_grid_storage.py#L331) · [test_sleeping_storage_soc_estimate_plans_only_the_cheap_top_up](../../tests/ha/test_grid_charge.py#L566) · [test_sleeping_storage_at_estimated_target_waits_for_live_soc](../../tests/ha/test_grid_charge.py#L635) · [test_downstream_grid_charge_requires_real_feedback_at_each_stage](../../tests/ha/test_grid_storage.py#L366) · [test_probe_journals_before_on_and_replans_on_the_new_soc](../../tests/ha/test_grid_probe.py#L97) · [test_probe_feedback_during_input_command_cannot_open_gate](../../tests/ha/test_grid_probe.py#L136) · [test_timeout_and_update_keep_the_regular_wake_opportunity](../../tests/ha/test_grid_probe.py#L154) · [test_probe_restart_reconciles_input_without_another_attempt](../../tests/ha/test_grid_probe.py#L180) · [test_moving_the_order_out_of_its_window_stops_an_active_probe](../../tests/ha/test_grid_probe.py#L210) · [test_invalid_signal_never_starts_probe](../../tests/ha/test_grid_probe.py#L232) · [test_cached_soc_never_starts_probe](../../tests/ha/test_grid_probe.py#L243) · [test_probe_requires_protection_and_device_permission](../../tests/ha/test_grid_probe.py#L255) · [test_wake_can_measure_with_sleeping_output_and_protects_later_passthrough](../../tests/ha/test_grid_probe.py#L282) · [test_manual_input_off_does_not_repeat_the_probe](../../tests/ha/test_grid_probe.py#L371) · [test_regular_order_preempts_an_active_probe](../../tests/ha/test_grid_probe.py#L487) · [test_probe_journal_failure_never_enables_input](../../tests/ha/test_grid_probe.py#L496) · [test_downstream_probe_uses_only_the_required_supply_actors](../../tests/ha/test_grid_probe.py#L516) · [test_grid_gate_rejects_soc_reported_before_supply_command](../../tests/ha/test_grid_storage.py#L410) · [test_auto_with_sleeping_output_and_long_input_dwell_skips_early_probe](../../tests/ha/test_grid_probe.py#L301) · [test_a_probe_cannot_create_cascade_dwell_overlapping_the_regular_slot](../../tests/ha/test_grid_probe.py#L318) · [test_probe_needs_confirmed_write_of_attempt_and_on_booking](../../tests/ha/test_grid_charge.py#L918)

**Anwendungsfälle** [UC-0071](#uc-0071)

**Primäre ADR** [ADR-120](#adr-120)

<a id="bm-last-099"></a>
#### BM-LAST-099 · Zusatzladung bei Ziel oder Widerruf beenden

[Quelle](05-verbraucher.md#bm-last-099)

**Vertrag** Der Manager muss den eigenen Ladepfad eines Zusatzspeichers bei Zielerfüllung oder Widerruf zurücknehmen.

**Abnahmekriterium** Widerruf vor oder während einer Gate-Bestätigung und verspätete Rückmeldungen führen zur Rückstellung. Fremde Durchleitung bleibt bestehen.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_late_gate_feedback_is_stopped_after_authorization_is_withdrawn](../../tests/ha/test_grid_storage.py#L564) · [test_revocation_during_gate_confirmation_immediately_closes_it](../../tests/ha/test_grid_storage.py#L189) · [test_selected_storage_charges_on_foreign_passthrough_and_stops_at_target](../../tests/ha/test_grid_storage.py#L155) · [test_manual_setpoint_revokes_active_probe](../../tests/ha/test_grid_probe.py#L358) · [test_cancel_stops_running_grid_storage_despite_journal_write_failure](../../tests/ha/test_grid_charge.py#L1910) · [test_manual_grid_cancellation_releases_even_from_action_with_unwritable_journal](../../tests/ha/test_grid_charge.py#L2074)

**Anwendungsfälle** [UC-0071](#uc-0071)

**Primäre ADR** [ADR-120](#adr-120)

<a id="bm-last-100"></a>
#### BM-LAST-100 · Rückstellpflicht im Zusatzladepfad

[Quelle](05-verbraucher.md#bm-last-100)

**Vertrag** Eigene Zusatzladebefehle brauchen vor der Ausführung eine dauerhaft gesicherte Rückstellpflicht.

**Abnahmekriterium** Sie bleibt bei Neustart, offener Aktorquittung und nachgewiesener fortgesetzter Ladeleistung auch ohne aktuelle Netzladefreigabe bestehen. Eine journalbedingte Sicherheitsabschaltung erfordert dieselben physischen Aktoren. Bei geänderten Aktoren bleibt deren Ersatz unberührt und das Ende des alten Weges muss durch eigene Rückmeldungen belegt werden. Ein ungültiges Journal begründet keinen Aktorbesitz.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_gate_off_does_not_clear_still_active_charging_feedback](../../tests/ha/test_grid_storage.py#L534) · [test_invalid_storage_journal_never_creates_a_cleanup_claim](../../tests/ha/test_grid_storage.py#L611) · [test_released_input_keeps_cleanup_obligation_until_both_actors_report_off](../../tests/ha/test_grid_storage.py#L596) · [test_start_requires_a_durable_stop_obligation](../../tests/ha/test_grid_storage.py#L523) · [test_stop_obligation_survives_restart_and_waits_for_confirmed_off](../../tests/ha/test_grid_storage.py#L200) · [test_undispatched_gate_is_removed_from_pending_edges_if_receipt_fails](../../tests/ha/test_grid_storage.py#L665) · [test_restored_cascade_shutdown_keeps_changed_actors_untouched](../../tests/ha/test_grid_storage.py#L478) · [test_restored_cascade_shutdown_retries_matching_actors](../../tests/ha/test_grid_storage.py#L511) · [test_probe_needs_confirmed_write_of_attempt_and_on_booking](../../tests/ha/test_grid_charge.py#L918) · [test_manual_handover_survives_restart_without_a_state_change](../../tests/ha/test_grid_probe.py#L383) · [test_probe_without_valid_confirmation_cannot_claim_a_neutral_on](../../tests/ha/test_grid_probe.py#L428) · [test_probe_booking_without_an_on_command_never_stops_a_foreign_input](../../tests/ha/test_grid_probe.py#L457) · [test_cascade_probe_restart_never_switches_a_foreign_gate](../../tests/ha/test_grid_probe.py#L548) · [test_grid_shutdown_releases_and_defers_journal_to_ha_final_write](../../tests/ha/test_grid_charge.py#L1933) · [test_normal_unload_can_retry_unconfirmed_grid_journal](../../tests/ha/test_grid_charge.py#L2011)

**Anwendungsfälle** [UC-0071](#uc-0071)

**Primäre ADR** [ADR-120](#adr-120)

<a id="bm-last-101"></a>
#### BM-LAST-101 · Keine Freigabe gewöhnlicher Lasten

[Quelle](05-verbraucher.md#bm-last-101)

**Vertrag** Der Netzladeauftrag darf gewöhnlichen Überschusslasten keine zusätzliche Netzfreigabe geben.

**Abnahmekriterium** Ein bestehender Netzbezugswächter nimmt die gewöhnliche Last zurück, während der freigegebene Speicher im selben Zyklus weiterladen darf.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_selected_storage_charges_on_foreign_passthrough_and_stops_at_target](../../tests/ha/test_grid_storage.py#L155)

**Anwendungsfälle** [UC-0071](#uc-0071)

**Primäre ADR** [ADR-120](#adr-120)

<a id="bm-last-102"></a>
#### BM-LAST-102 · Ladestand eines Einzelspeichers manuell abfragen

[Quelle](05-verbraucher.md#bm-last-102)

**Vertrag** Administratoren müssen bei einem schlafenden, als energielimitierte Einzellast eingerichteten Speicher mit aktiver Netzladeunterstützung eine einmalige SOC-Abfrage anfordern können. Die Aktion erfordert bestätigtes AUS am eindeutig gebundenen Eingang und am separaten Lade-Gate, einen betriebsbereiten Controller, normale Schutzfreigabe und Netzleistungsreserve, stillstehende Einspeisung sowie bestätigte AC-Entladesperre.

**Abnahmekriterium** Die bestätigte Abfrage aus der Speicherübersicht und die HA-Aktion verwenden denselben Dienst mit denselben Schutzprüfungen. Der Dienst erhält HA-Eintrag und Speicher als Ziel. Die Aktionsmetadaten verlangen genau die beiden Pflichtfelder `entry_id` und `storage_id`. Der HA-Konfigurationseintrag erscheint als erweiterte Auswahl. Die Aktion und ihre Felder sind auf Deutsch und Englisch beschrieben. Laufende Aufträge, konkurrierende Schaltvorgänge, bekannte Schutz- oder Verfügbarkeitskonflikte und Kaskaden sperren den Start. Bei Eingangspolitik `auto` darf ein konfigurierter Ausgang Schlaf melden, wenn das Lade-Gate bestätigt AUS ist und sämtliche übrigen Freigaben gelten. Der Abfragevorgang darf nur den eigenen Eingang einschalten. Die Messfreigabe gilt höchstens für die konfigurierte Geräteweckzeit und maximal 120 Sekunden. Eine neue gültige Live-Meldung beendet die Weckfreigabe vorzeitig und aktualisiert Messwert und Messzeit. Alte Werte genügen nicht. Das Lade-Gate bleibt aus und es entsteht kein Ladeauftrag. Fristablauf oder Störung widerrufen die Messfreigabe. Der Manager stellt den für diese Abfrage selbst eingeschalteten Eingang nach gültigem SOC oder Fristablauf zurück, sobald bestätigte Rückmeldungen und Besitz es erlauben. Die reguläre Mindest-Einschaltdauer gilt bei Last- und Ladebetrieb. Ein aktiver oder unbestätigter Ausgang kann den Abschaltzeitpunkt über die Messfrist hinaus verschieben. Die offene Rückstellpflicht bleibt journalisiert und überdauert den Neustart. Alte Ausgangs- und Ladebestätigungen werden nach einer Umkonfiguration erneut geprüft. Eine Übergabe der Aktoren beendet den alten Besitzanspruch auch beim Wiederanlauf. Bei Entfernen des Eintrags bleibt eine noch laufende Rückstellung an die unveränderte gespeicherte Bindung gekoppelt und ohne reguläre Aktorsteuerung aktiv. Eine Buchung vor dem Ein-Befehl reicht für den Besitznachweis nicht. Ein Abschaltbefehl erfordert aktuell qualifiziertes EIN und einen eigenen Befehlskontext oder eine noch gültige gespeicherte Bestätigung. Bei unbekannter Stellung wartet die Rückstellung. Bestätigtes AUS erledigt die Buchung ohne Abschaltbefehl, sobald keine ältere Ein-Anforderung offensteht. Ein neuer qualifizierter AUS-Bericht am Eingang erledigt auch die passende alte Einschaltanforderung der Messabfrage, selbst wenn der Zustand unverändert ist. Bleibt nach der Weckfrist nur das alte AUS, darf die Integration den zugeordneten Matter-Knoten einmal pro Rückstellung und geladenem Integrationseintrag neu auslesen. Weder der Ablauf der Frist noch das Auslesen allein bestätigen AUS. Auf ein zwischenzeitliches AUS folgendes fremdes EIN entzieht den alten Besitznachweis. Ausstehende eindeutig eigene Exportvorgaben werden über den bestehenden Stoppweg zurückgenommen. Ein inzwischen fremder Sollwert bleibt gewahrt. Bestätigter fremder Einschaltbesitz bleibt gewahrt. Bei eindeutig passiver Rückstellung mit bestätigt ausgeschaltetem Lade-Gate, ohne offenen Gate-Start und ohne aktive oder ungeklärte Lade-Rückmeldung bleibt der betroffene Speicher gesperrt. Unabhängige Netzladeaufträge dürfen anhand ihrer eigenen Schutzbedingungen fortfahren. Geht der Nachweis verloren, nimmt die anlagenweite Sperre automatische Einspeisung und AC-Entladung erneut physisch zurück. Eine ausstehende Eingangsrückstellung darf diese Schutzschritte nicht verzögern. Der konfigurierte ESS-Helfer muss beim Start und während der Messung den gültigen einspeisefreien Sollwert bestätigen. Ein zulässiger positiver Grundsollwert bleibt erhalten.

**Quelle** [Seitenleiste](../F-PANEL.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_manual_soc_refresh_discards_start_rejected_before_dispatch](../../tests/ha/test_grid_charge.py#L3865) · [test_manual_soc_refresh_off_leaves_other_start_requests_intact](../../tests/ha/test_grid_charge.py#L3763) · [test_manual_soc_refresh_restart_handles_late_on_in_grid_journal_only](../../tests/ha/test_grid_charge.py#L3796) · [test_manual_soc_refresh_retires_correlated_start_after_same_off_report](../../tests/ha/test_grid_charge.py#L3686) · [test_manual_wake_losing_dispatch_ownership_leaves_no_phantom_command](../../tests/ha/test_grid_storage.py#L770) · [test_manual_soc_refresh_shutdown_during_setup_preserves_journal](../../tests/ha/test_grid_charge.py#L3896) · [test_quiet_matter_input_needs_a_real_report_after_manual_wake](../../tests/ha/test_grid_storage.py#L696) · [test_manual_soc_refresh_auto_obeys_the_five_minute_input_runtime](../../tests/ha/test_grid_charge.py#L1253) · [test_manual_soc_refresh_auto_waits_for_confirmed_output_without_blocking_ess](../../tests/ha/test_grid_charge.py#L1319) · [test_manual_soc_refresh_rechecks_output_at_input_off_dispatch](../../tests/ha/test_grid_charge.py#L1399) · [test_manual_soc_refresh_blocks_unsafe_input_commands](../../tests/ha/test_grid_charge.py#L1855) · [test_manual_soc_refresh_does_not_close_a_foreign_gate_during_feedback](../../tests/ha/test_grid_charge.py#L1195) · [test_manual_soc_refresh_keeps_pending_rollback_when_entry_is_removed](../../tests/ha/test_grid_charge.py#L1438) · [test_manual_soc_refresh_lost_gate_protection_withdraws_inflight_export](../../tests/ha/test_grid_charge.py#L1705) · [test_manual_soc_refresh_preserves_the_confirmed_positive_baseline](../../tests/ha/test_grid_charge.py#L1804) · [test_manual_soc_refresh_reads_live_sensor_and_stops_without_an_order](../../tests/ha/test_grid_charge.py#L973) · [test_manual_soc_refresh_rejects_an_unconfirmed_or_exporting_setpoint](../../tests/ha/test_grid_charge.py#L1776) · [test_manual_soc_refresh_requires_safe_cleanup_of_sleeping_output](../../tests/ha/test_grid_charge.py#L1225) · [test_manual_soc_refresh_restart_honors_registry_handover](../../tests/ha/test_grid_charge.py#L1075) · [test_manual_soc_refresh_restart_retains_previous_output_safety](../../tests/ha/test_grid_charge.py#L1119) · [test_manual_soc_refresh_restart_only_restores_the_input_stop](../../tests/ha/test_grid_charge.py#L1049) · [test_manual_soc_refresh_restart_waits_without_confirmed_input_ownership](../../tests/ha/test_grid_charge.py#L1162) · [test_manual_soc_refresh_timeout_is_bounded_and_does_not_repeat](../../tests/ha/test_grid_charge.py#L1023) · [test_manual_soc_refresh_withdraws_on_confirmed_charging_feedback](../../tests/ha/test_grid_charge.py#L1824) · [test_manual_soc_refresh_removal_only_returns_the_owned_export](../../tests/ha/test_grid_charge.py#L1594) · [test_manual_soc_refresh_removal_preserves_foreign_input_taken_during_unload](../../tests/ha/test_grid_charge.py#L1506) · [test_manual_soc_refresh_removal_returns_late_contextless_export](../../tests/ha/test_grid_charge.py#L1653) · [test_services_translations_symmetric](../../tests/ha/test_services_metadata.py#L101) · [test_services_yaml_documents_every_service](../../tests/ha/test_services_metadata.py#L53) · [test_services_yaml_entry_id_uses_config_entry_selector](../../tests/ha/test_services_metadata.py#L68) · [storage wake requires an eligible individual path, permission and confirmation, and waits for telemetry](../../tests/browser/panel.spec.mjs#L1779)

**Anwendungsfälle** [UC-0079](#uc-0079)

**Primäre ADR** [ADR-120](#adr-120)

<a id="bm-last-103"></a>
#### BM-LAST-103 · Überschusslast über das HA-Gerät pausieren

[Quelle](05-verbraucher.md#bm-last-103)

**Vertrag** Das Deaktivieren des zugeordneten Battery-Manager-Geräts im HA-Geräteverzeichnis muss die eingerichtete Überschusslast pausieren.

**Abnahmekriterium** Einrichtung und zuvor gespeicherte Automatikfreigabe bleiben erhalten. Die pausierte Last erhält keine neue Planung und keine weiteren Aktoraufträge des Battery Managers. Dieser übergibt die Aktoren ohne eigene Schalthandlung. Die Oberfläche unterdrückt aktuelle Verfügbarkeits- und Leistungswarnungen für diese Last und kennzeichnet das pausierte Gerät, wenn es sichtbar ist. Nach Wiederaktivierung gelten die gespeicherte Freigabe und eine neue Prüfung der Betriebsbedingungen. Ein alter Plan bleibt gesperrt, auch wenn HA vor der Neuplanung neu startet. Bei einer pausierten Last in einer Kaskade folgen Planung und Ausführung derselben Pfadsperre.

**Quelle** [Battery-Manager-Anleitung](../BATTERY_MANAGER_GUIDE.md#überschusslast-saisonal-pausieren)

**Stand** B/L

**Prüfhinweis** [test_registry_disable_hands_off_only_its_load_and_suppresses_warnings](../../tests/ha/test_load_control_release.py#L35) · [test_manual_soc_refresh_restart_honors_registry_handover](../../tests/ha/test_grid_charge.py#L1075) · [test_registry_reenable_invalidates_existing_plan_and_respects_bm_preference](../../tests/ha/test_load_control_release.py#L111) · [test_restart_revokes_legacy_requests_and_preserves_old_wiring](../../tests/ha/test_load_control_release.py#L244) · [test_off_on_during_confirmation_cannot_restore_old_input_ownership](../../tests/ha/test_load_control_release.py#L303) · [test_registry_reenable_restore_retains_handover_until_fresh_plan](../../tests/ha/test_load_control_release.py#L151) · [test_registry_disabled_load_blocks_cascade_but_not_independent_load](../../tests/ha/test_cascade_manager.py#L1761) · [test_registry_reenabled_terminal_blocks_test_and_grid_until_fresh_plan](../../tests/ha/test_cascade_manager.py#L1808) · [test_soc_forecast_sensor_keeps_cascade_timeline](../../tests/ha/test_frontend.py#L122) · [intentionally disabled loads have a neutral status and leave other warnings visible](../../tests/frontend/panel-status.test.mjs#L140)

**Anwendungsfälle** [UC-0039](#uc-0039)

**Primäre ADR** [ADR-132](#adr-132)

### Bedienung, Schnittstellen und Betrieb

<a id="bm-bet-001"></a>
#### BM-BET-001 · Ressource

[Quelle](06-betrieb.md#bm-bet-001)

**Vertrag** Die Integration muss die Karten über das gemeinsame Frontend-Modul bereitstellen.

**Abnahmekriterium** Nach erneutem Einrichten verweist die Ressourcenliste einmal auf die aktuelle Bundle-URL.

**Quelle** D, LK 1

**Stand** B/R

**Prüfhinweis** [test_card_resource_created_updated_never_duplicated](../../tests/ha/test_frontend.py#L185)

**Anwendungsfälle** [UC-0048](#uc-0048)

**Primäre ADR** [ADR-072](#adr-072)

<a id="bm-bet-002"></a>
#### BM-BET-002 · Inverteranzeige

[Quelle](06-betrieb.md#bm-bet-002)

**Vertrag** Die ausführliche Prognosekarte muss die geplante Inverterfreigabe als eigene Größe neben angefordertem und gemeldetem Gerätelimit darstellen.

**Abnahmekriterium** Bei einem Planlimit von 0 W und bestätigtem Gerätelimit von 2300 W sind beide Werte ihren Rollen zugeordnet.

**Quelle** D

**Stand** B/R

**Prüfhinweis** [inverter permission distinguishes the captured plan, command and physical feedback](../../tests/frontend/reports.test.mjs#L268)

**Anwendungsfälle** [UC-0048](#uc-0048)

**Primäre ADR** [ADR-072](#adr-072)

<a id="bm-bet-003"></a>
#### BM-BET-003 · Letzter Plan

[Quelle](06-betrieb.md#bm-bet-003)

**Vertrag** Eine Karte in der Vollansicht muss den zuletzt empfangenen Plan derselben Entität bei deren Ausfall als letzten bekannten Stand kennzeichnen.

**Abnahmekriterium** Entfernt HA während der Störung alle Attribute, bleibt der zuvor empfangene Plan als veraltet erkennbar.

**Quelle** D

**Stand** B/R

**Prüfhinweis** [stripped unavailable/unknown publications retain only the same entity's last plan](../../tests/frontend/plan-state.test.mjs#L8) · [forecast keeps long names within the frame and selects half-open load boundaries without SOC](../../tests/browser/dashboard.spec.mjs#L696)

**Anwendungsfälle** [UC-0048](#uc-0048)

**Primäre ADR** [ADR-072](#adr-072)

<a id="bm-bet-004"></a>
#### BM-BET-004 · Entitätswechsel

[Quelle](06-betrieb.md#bm-bet-004)

**Vertrag** Die Anzeige muss einen alten Plan beim Wechsel der zugeordneten Entität verwerfen.

**Abnahmekriterium** Eine frisch ausgewählte Entität ohne Plan zeigt keine Werte ihrer Vorgängerin.

**Quelle** D

**Stand** B/R

**Prüfhinweis** [missing entities, empty valid publications and initial outages never invent a plan](../../tests/frontend/plan-state.test.mjs#L29) · [stripped unavailable/unknown publications retain only the same entity's last plan](../../tests/frontend/plan-state.test.mjs#L8)

**Anwendungsfälle** [UC-0048](#uc-0048)

**Primäre ADR** [ADR-072](#adr-072)

<a id="bm-bet-005"></a>
#### BM-BET-005 · Quellengesundheit

[Quelle](06-betrieb.md#bm-bet-005)

**Vertrag** Die Ansicht muss den vom Backend gemeldeten Qualitätszustand für die jeweilige Quellenrolle anzeigen.

**Abnahmekriterium** Unkonfiguriert, veraltet und nicht verfügbar sind auch bei gleicher fehlender Zahl unterscheidbar.

**Quelle** D

**Stand** B/R

**Prüfhinweis** [source roles retain unavailable, stale and unconfigured distinctions without inferring freshness](../../tests/frontend/reports.test.mjs#L371)

**Anwendungsfälle** [UC-0048](#uc-0048)

**Primäre ADR** [ADR-072](#adr-072)

<a id="bm-bet-006"></a>
#### BM-BET-006 · Marktquelle

[Quelle](06-betrieb.md#bm-bet-006)

**Vertrag** Markt- und Quellenansicht müssen die zugrunde liegende Preisquelle und die tatsächlich bekannten Zeiträume auch beim Rückfall ausweisen.

**Abnahmekriterium** Für bekannte Preise von 09 bis 10 und 11 bis 12 Uhr erscheinen beide Abschnitte und die Lücke von 10 bis 11 Uhr. In der Lücke gilt kein aktueller Preis. Nach Ablauf bleiben die früheren Abschnitte mit Ablaufstatus erkennbar. Fehlende, mehrdeutige oder ungültige Reihen begründen keine Abdeckung.

**Quelle** D

**Stand** B/R

**Prüfhinweis** [market fallback includes source and coverage while unavailable forecasts are marked stale](../../tests/frontend/reports.test.mjs#L432) · [test_market_coverage_source_and_economic_fallback](../../tests/ha/test_market_adapter.py#L187) · [test_expired_or_unrelated_future_series_is_not_used](../../tests/ha/test_market_adapter.py#L133) · [test_explicit_source_disable_and_ambiguous_autodiscovery](../../tests/ha/test_market_adapter.py#L59) · [test_malformed_series_falls_back_without_failing_planning](../../tests/ha/test_market_adapter.py#L94) · [forecast shows the same localized market gap and expiry in both reports](../../tests/browser/review-regressions.spec.mjs#L1313) · [both market reports order price coverage and gaps in HA time and retain expired periods](../../tests/frontend/reports.test.mjs#L965) · [invalid market coverage never falls back to legacy outer bounds](../../tests/frontend/reports.test.mjs#L1013) · [market reports distinguish the repeated hour by offset and absolute order](../../tests/frontend/reports.test.mjs#L989) · [test_market_coverage_across_repeated_hour](../../tests/ha/test_market_adapter.py#L262) · [market reports preserve subsecond gaps down to a microsecond in HA time](../../tests/frontend/reports.test.mjs#L1034) · [source report retains a late market diagnosis within the 100 row limit](../../tests/frontend/reports.test.mjs#L1060)

**Anwendungsfälle** [UC-0048](#uc-0048)

**Weitere Prüfungen** [GAP-0018](#gap-0018)

**Primäre ADR** [ADR-072](#adr-072)

<a id="bm-bet-007"></a>
#### BM-BET-007 · Leere Tagesbilanz

[Quelle](06-betrieb.md#bm-bet-007)

**Vertrag** Die Karte muss einen Energievergleich ohne Messabdeckung als unbekannt ausweisen.

**Abnahmekriterium** 0 Stunden gemessene Abdeckung ergeben keine Anzeige von 0 Wh gemessener Energie.

**Quelle** D

**Stand** B/R

**Prüfhinweis** [an empty archive preserves its error and zero measurement coverage remains unknown](../../tests/frontend/reports.test.mjs#L342)

**Anwendungsfälle** [UC-0048](#uc-0048)

**Primäre ADR** [ADR-089](#adr-089)

<a id="bm-bet-008"></a>
#### BM-BET-008 · Auswahl eigenständiger Lasten

[Quelle](06-betrieb.md#bm-bet-008)

**Vertrag** Die Lastenkarte muss Kaskadenmitglieder und deren Endlast von der Liste eigenständiger Überschusslasten ausschließen.

**Abnahmekriterium** Bei gemeinsamer Publikation einer Einzel- und einer Kaskadenlast erscheint nur die Einzellast im entsprechenden Abschnitt.

**Quelle** LK 2

**Stand** B/R

**Prüfhinweis** [standalone card registration, exclusions and exact partial-slot energy](../../tests/frontend/cascade-card.test.mjs#L1340)

**Anwendungsfälle** [UC-0049](#uc-0049)

**Primäre ADR** [ADR-071](#adr-071)

<a id="bm-bet-009"></a>
#### BM-BET-009 · Identität der Zeitraumwahl

[Quelle](06-betrieb.md#bm-bet-009)

**Vertrag** Die ausführliche Lastenkarte muss den ausgewählten Zeitraum beim Neusortieren der Lasten an derselben Last halten.

**Abnahmekriterium** Nach vertauschter Reihenfolge behält die zuvor ausgewählte Last ihren Zeitraum.

**Quelle** LK 2, 6

**Stand** B/R

**Prüfhinweis** [standalone card preserves period by load identity and reports missing data](../../tests/frontend/cascade-card.test.mjs#L1393)

**Anwendungsfälle** [UC-0049](#uc-0049)

**Primäre ADR** [ADR-071](#adr-071)

<a id="bm-bet-010"></a>
#### BM-BET-010 · Teilslotenergie

[Quelle](06-betrieb.md#bm-bet-010)

**Vertrag** Die ausführliche Lastenkarte muss die kumulierte Energie für die tatsächlich gebuchten Teilintervalle ausweisen.

**Abnahmekriterium** Die Summe der dargestellten Teilintervallenergien entspricht der veröffentlichten Buchung.

**Quelle** LK 3–4

**Stand** B/R

**Prüfhinweis** [standalone card registration, exclusions and exact partial-slot energy](../../tests/frontend/cascade-card.test.mjs#L1340)

**Anwendungsfälle** [UC-0049](#uc-0049)

**Primäre ADR** [ADR-071](#adr-071)

<a id="bm-bet-011"></a>
#### BM-BET-011 · Kaskadenenergie

[Quelle](06-betrieb.md#bm-bet-011)

**Vertrag** Die ausführliche Kaskadenkarte muss die an der Endlast aus Speichern ankommende Energie als eigenen Bilanzwert ausweisen.

**Abnahmekriterium** Eingang, gespeicherte Energie und Entnahme einschließlich Verlusten erhöhen die Kennzahl „an Endlast“ nicht zusätzlich.

**Quelle** KK

**Stand** B/R

**Prüfhinweis** [charge, stored energy, withdrawal and terminal delivery remain separate](../../tests/frontend/cascade-card.test.mjs#L121)

**Anwendungsfälle** [UC-0049](#uc-0049)

**Primäre ADR** [ADR-071](#adr-071)

<a id="bm-bet-012"></a>
#### BM-BET-012 · Anlagenzeit

[Quelle](06-betrieb.md#bm-bet-012)

**Vertrag** Die Karten müssen Tagesgrenzen nach der in HA eingestellten Zeitzone auswerten.

**Abnahmekriterium** Am Zeitumstellungstag enthält die Tagesbilanz die tatsächlichen 23 bzw. 25 Stunden.

**Quelle** KK, D

**Stand** B/R

**Prüfhinweis** [HA timezone day boundaries include both DST transitions](../../tests/frontend/cascade-card.test.mjs#L88)

**Anwendungsfälle** [UC-0049](#uc-0049)

**Primäre ADR** [ADR-073](#adr-073)

<a id="bm-bet-013"></a>
#### BM-BET-013 · Doppelte Lokalzeit

[Quelle](06-betrieb.md#bm-bet-013)

**Vertrag** Die Anzeige muss die beiden gleich benannten Stunden bei der Zeitumstellung anhand ihres UTC-Offsets unterscheidbar machen.

**Abnahmekriterium** Beim Abruf beider Herbststunden erscheint je ein unterschiedlicher Offset.

**Quelle** D

**Stand** B/R

**Prüfhinweis** [repeated DST readouts disclose distinct offsets while ordinary hours stay concise](../../tests/frontend/reports.test.mjs#L466) · [repeated Berlin hour separates equal readings and Escape clears the shared cursor](../../tests/browser/dashboard.spec.mjs#L640) · [a single half-hour edge identifies its Berlin offset without a matching sample](../../tests/browser/dashboard.spec.mjs#L751)

**Anwendungsfälle** [UC-0049](#uc-0049)

**Primäre ADR** [ADR-073](#adr-073)

<a id="bm-bet-014"></a>
#### BM-BET-014 · Bedienung per Tastatur

[Quelle](06-betrieb.md#bm-bet-014)

**Vertrag** Die interaktiven Diagramme müssen dem Benutzer die Auswahl der Prognosezeit über die Tastatur ermöglichen.

**Abnahmekriterium** Die Pfeiltasten bewegen den gemeinsamen Cursor zwischen den darstellbaren Zeiten.

**Quelle** D, KK

**Stand** B/R

**Prüfhinweis** [diagram click and Enter open history while arrow keys keep selecting forecast time](../../tests/frontend/cascade-card.test.mjs#L691) · [repeated Berlin hour separates equal readings and Escape clears the shared cursor](../../tests/browser/dashboard.spec.mjs#L640) · [forecast keeps long names within the frame and selects half-open load boundaries without SOC](../../tests/browser/dashboard.spec.mjs#L696) · [a single half-hour edge identifies its Berlin offset without a matching sample](../../tests/browser/dashboard.spec.mjs#L751)

**Anwendungsfälle** [UC-0049](#uc-0049)

**Primäre ADR** [ADR-073](#adr-073)

<a id="bm-bet-015"></a>
#### BM-BET-015 · Haushaltsgeräte-Sensoren

[Quelle](06-betrieb.md#bm-bet-015)

**Vertrag** Der Battery Manager muss je Haushaltsgerät die acht Geräteansichten Betriebszustand, Programm, Restzeit, erwartetes Ende, laufender Energieverbrauch, Planenergie, Plandauer und Lernstatus anbieten.

**Abnahmekriterium** Auch bei deaktivierter Startberatung besitzt das Gerät diese acht Sensoren.

**Quelle** G

**Stand** B/R

**Prüfhinweis** [test_sensors_remain_available_without_forecast_and_keep_attributes_small](../../tests/ha/test_appliance_views.py#L88)

**Anwendungsfälle** [UC-0050](#uc-0050)

**Primäre ADR** [ADR-068](#adr-068)

<a id="bm-bet-016"></a>
#### BM-BET-016 · Verfügbare Gerätedaten

[Quelle](06-betrieb.md#bm-bet-016)

**Vertrag** Die Geräteansicht muss bereits bekannte Gerätedaten während einer ausstehenden Erstplanung anzeigen.

**Abnahmekriterium** Ohne Plan sind ein beobachteter Gerätezustand und ein vorhandener Energie-Lernwert sichtbar.

**Quelle** G

**Stand** B/R

**Prüfhinweis** [test_sensors_remain_available_without_forecast_and_keep_attributes_small](../../tests/ha/test_appliance_views.py#L88)

**Anwendungsfälle** [UC-0050](#uc-0050)

**Primäre ADR** [ADR-068](#adr-068)

<a id="bm-bet-017"></a>
#### BM-BET-017 · Sprache der Karten

[Quelle](06-betrieb.md#bm-bet-017)

**Vertrag** Die Karte muss die HA-Benutzersprache auch nach einem Sprachwechsel ohne neue Sensordaten übernehmen.

**Abnahmekriterium** Beim Wechsel von Deutsch zu Englisch ändern sich die Beschriftungen für dasselbe Zustandsobjekt.

**Quelle** SP R1

**Stand** B/R

**Prüfhinweis** [all cards react to a UI language change without a sensor update](../../tests/frontend/cascade-card.test.mjs#L325)

**Anwendungsfälle** [UC-0050](#uc-0050)

**Primäre ADR** [ADR-074](#adr-074)

<a id="bm-bet-018"></a>
#### BM-BET-018 · Sprachrückfall

[Quelle](06-betrieb.md#bm-bet-018)

**Vertrag** Die Karte muss bei einer nicht unterstützten Benutzersprache englische Beschriftungen anzeigen.

**Abnahmekriterium** Die Auswahl einer dritten Sprache liefert den entsprechenden englischen Text.

**Quelle** SP R1

**Stand** B/R

**Prüfhinweis** [frontend dictionaries have matching keys and unsupported languages use English](../../tests/frontend/cascade-card.test.mjs#L469)

**Anwendungsfälle** [UC-0050](#uc-0050)

**Primäre ADR** [ADR-074](#adr-074)

<a id="bm-bet-019"></a>
#### BM-BET-019 · Sprache der Nachricht

[Quelle](06-betrieb.md#bm-bet-019)

**Vertrag** Der Battery Manager muss den Text automatisch erzeugter Benachrichtigungen aus der HA-Systemsprache bestimmen.

**Abnahmekriterium** Ein Benachrichtigungsdienst erhält bei deutscher Systemsprache den deutschen Text.

**Quelle** SP R3

**Stand** B/R

**Prüfhinweis** [test_actual_notifications_use_system_language](../../tests/ha/test_localization.py#L61)

**Anwendungsfälle** [UC-0050](#uc-0050)

**Primäre ADR** [ADR-074](#adr-074)

<a id="bm-bet-020"></a>
#### BM-BET-020 · Zustandsübersetzung

[Quelle](06-betrieb.md#bm-bet-020)

**Vertrag** Die Kaskadenansicht muss die Phase `recovering` als ausstehende Wiederaufladung anzeigen.

**Abnahmekriterium** Die deutsche Anzeige bei `recovering` enthält keine Aussage, dass der Speicher bereits lädt.

**Quelle** SP R4

**Stand** B/R

**Prüfhinweis** [cascade title, root details and every backend phase are bilingual](../../tests/frontend/cascade-card.test.mjs#L367) · [all cards react to a UI language change without a sensor update](../../tests/frontend/cascade-card.test.mjs#L325)

**Anwendungsfälle** [UC-0049](#uc-0049)

**Primäre ADR** [ADR-074](#adr-074)

<a id="bm-bet-093"></a>
#### BM-BET-093 · Entitäten der vorgezogenen Einspeisung

[Quelle](06-betrieb.md#bm-bet-093)

**Vertrag** Die Integration muss den Einspeise-Laufzeitschalter und den Sensor für den Modus nur bei aktivierter Einspeiseoption bereitstellen.

**Abnahmekriterium** Bei aktivierter Option existieren Schalter und Modussensor. Der Modussensor zeigt im Automatikbetrieb `auto` und nach bestätigter Übernahme `manual`. Bei deaktivierter Option fehlen beide Entitäten.

**Quelle** [Vorgezogene Einspeisung](../F-FEEDIN.md) R13

**Stand** B/R

**Prüfhinweis** [test_entities_exist_with_config_toggle](../../tests/ha/test_feedin.py#L875), [test_entities_absent_without_config_toggle](../../tests/ha/test_feedin.py#L891), [test_external_override_enters_manual_mode_until_midnight](../../tests/ha/test_feedin.py#L424)

**Anwendungsfälle** [UC-0048](#uc-0048)

**Primäre ADR** [ADR-075](#adr-075)

<a id="bm-bet-094"></a>
#### BM-BET-094 · Veröffentlichte Einspeiseplanung

[Quelle](06-betrieb.md#bm-bet-094)

**Vertrag** Die Prognose muss die gebuchte vorgezogene Einspeisung je Zeitabschnitt in W und je Kalendertag als geplante kWh veröffentlichen.

**Abnahmekriterium** Die SOC-Kurve bildet den Plan mit Einspeisung ab. Der verbleibende Export stammt aus derselben Rechnung. Ohne gebuchte Einspeisung im Plan zeigt die Veröffentlichung keine positive Einspeiseleistung und keinen Einspeisetageswert.

**Quelle** [Vorgezogene Einspeisung](../F-FEEDIN.md) R13

**Stand** B/R

**Prüfhinweis** [test_feed_in_daily_energy_and_residual_export_share_published_plan](../../tests/ha/test_early_feed_in.py#L11) · [test_runtime_switch_updates_forecast_for_all_days_and_resumes](../../tests/ha/test_feedin.py#L1254)

**Anwendungsfälle** [UC-0048](#uc-0048)

**Primäre ADR** [ADR-075](#adr-075)

<a id="bm-bet-095"></a>
#### BM-BET-095 · Energie des ausgewählten Einspeiseintervalls

[Quelle](06-betrieb.md#bm-bet-095)

**Vertrag** Die ausführliche Prognosekarte muss für die Einspeisespur die Energie des gerade ausgewählten Zeitabschnitts aus geplanter Leistung mal tatsächlicher Dauer anzeigen.

**Abnahmekriterium** 100 W für 30 Minuten zeigen 50 Wh und der benachbarte Abschnitt mit 200 W für eine Stunde zeigt 200 Wh. Ein Wechsel an der Intervallgrenze übernimmt den Wert des neu ausgewählten Abschnitts.

**Quelle** [Vorgezogene Einspeisung](../F-FEEDIN.md) R14

**Stand** B/R

**Prüfhinweis** [feed-in hover reports the selected partial slot energy at exact boundaries](../../tests/browser/cards.spec.mjs#L104)

**Anwendungsfälle** [UC-0048](#uc-0048)

**Primäre ADR** [ADR-075](#adr-075)

<a id="bm-bet-096"></a>
#### BM-BET-096 · Tageswerte der vorgezogenen Einspeisung

[Quelle](06-betrieb.md#bm-bet-096)

**Vertrag** Die ausführliche Prognosekarte muss geplante Einspeiseenergie für heute und morgen aus den veröffentlichten Tageswerten anzeigen, wenn das Feld bereitgestellt ist.

**Abnahmekriterium** Die Karte mit `planned_feedin_kwh` weist die jeweiligen Werte aus. Eine Publikation ohne das Feld blendet die Angabe aus.

**Quelle** [Vorgezogene Einspeisung](../F-FEEDIN.md) R14

**Stand** B/R

**Prüfhinweis** [forecast replaces estimates with measured shares, handles partial ledgers and removes absent feed-in days](../../tests/browser/dashboard.spec.mjs#L72)

**Anwendungsfälle** [UC-0048](#uc-0048)

**Primäre ADR** [ADR-075](#adr-075)

<a id="bm-bet-021"></a>
#### BM-BET-021 · Profil exportieren

[Quelle](06-betrieb.md#bm-bet-021)

**Vertrag** Die Aktion `battery_manager.export_learned_profiles` muss die gelernten Verbrauchsprofile des gewählten Eintrags auf Anforderung als JSON liefern können.

**Abnahmekriterium** Die erzeugte JSON-Datei enthält die gelernte Profilaufnahme des Eintrags.

**Quelle** S, X

**Stand** B/R

**Prüfhinweis** [test_export_learned_writes_json_snapshot](../../tests/ha/test_export_services.py#L270)

**Anwendungsfälle** [UC-0051](#uc-0051)

**Primäre ADR** [ADR-076](#adr-076)

<a id="bm-bet-022"></a>
#### BM-BET-022 · Stundenplan exportieren

[Quelle](06-betrieb.md#bm-bet-022)

**Vertrag** Die Aktion `battery_manager.export_hourly_details` muss die Stundenwerte des letzten verfügbaren Plans exportieren können.

**Abnahmekriterium** Ein Export im Tabellenformat enthält die Stundenwerte des letzten Plans.

**Quelle** S, X

**Stand** B/R

**Prüfhinweis** [test_export_hourly_as_table_writes_ascii_table](../../tests/ha/test_export_services.py#L104)

**Anwendungsfälle** [UC-0051](#uc-0051)

**Primäre ADR** [ADR-076](#adr-076)

<a id="bm-bet-023"></a>
#### BM-BET-023 · Exportziel

[Quelle](06-betrieb.md#bm-bet-023)

**Vertrag** Der Export muss einen angeforderten Pfad außerhalb des erlaubten Exportbereichs zurückweisen.

**Abnahmekriterium** Pfadtraversierung oder ein Link aus dem erlaubten Verzeichnis heraus führt zu einem Fehler ohne Zieldatei.

**Quelle** X

**Stand** B/R

**Prüfhinweis** [test_export_rejects_unsafe_paths](../../tests/ha/test_export_services.py#L203) · [test_export_rejects_external_symlink](../../tests/ha/test_export_services.py#L319)

**Anwendungsfälle** [UC-0051](#uc-0051)

**Weitere Prüfungen** [GAP-0012](#gap-0012)

**Primäre ADR** [ADR-076](#adr-076)

<a id="bm-bet-024"></a>
#### BM-BET-024 · Dateityp

[Quelle](06-betrieb.md#bm-bet-024)

**Vertrag** Der Export muss Zieldateien auf die freigegebenen Endungen .txt und .json beschränken.

**Abnahmekriterium** Ein Export mit einer anderen Endung führt zu einem Aktionsfehler.

**Quelle** X

**Stand** B/R

**Prüfhinweis** [test_export_rejects_disallowed_extension](../../tests/ha/test_export_services.py#L220)

**Anwendungsfälle** [UC-0051](#uc-0051)

**Primäre ADR** [ADR-076](#adr-076)

<a id="bm-bet-025"></a>
#### BM-BET-025 · Ablauf eines Downloads

[Quelle](06-betrieb.md#bm-bet-025)

**Vertrag** Die Integration muss jeden Download nach einer Stunde sperren und den zugehörigen Inhalt und Hinweis entfernen.

**Abnahmekriterium** Bei 3.599 Sekunden ist der Abruf möglich, bei 3.600 Sekunden endet er. Andere Downloads behalten die eigene Frist.

**Quelle** X

**Stand** B/79

**Prüfhinweis** [test_download_bound_to_creator_and_independent_expiry](../../tests/ha/test_export_services.py#L347)

**Anwendungsfälle** [UC-0051](#uc-0051)

**Weitere Prüfungen** [GAP-0007](#gap-0007), [GAP-0012](#gap-0012)

**Primäre ADR** [ADR-077](#adr-077)

<a id="bm-bet-026"></a>
#### BM-BET-026 · Neustart während der Downloadfrist

[Quelle](06-betrieb.md#bm-bet-026)

**Vertrag** Ein Neustart muss die ursprünglich gebuchte Ablaufzeit erhalten.

**Abnahmekriterium** Ein registrierter Download verfällt nach der verbleibenden Restzeit. Fremde Dateien werden weder über die Registrierung noch über Verzeichnisbereinigung entfernt.

**Quelle** X

**Stand** B/79

**Prüfhinweis** [test_download_bound_to_creator_and_independent_expiry](../../tests/ha/test_export_services.py#L347) · [test_anonymous_download_stays_private_and_never_touches_legacy_tree](../../tests/ha/test_export_services.py#L300) · [test_download_restore_isolates_invalid_private_entries](../../tests/ha/test_export_services.py#L684) · [test_private_download_keeps_original_expiry_after_restore](../../tests/ha/test_documented_contracts.py#L166)

**Anwendungsfälle** [UC-0051](#uc-0051)

**Weitere Prüfungen** [GAP-0007](#gap-0007)

**Primäre ADR** [ADR-077](#adr-077)

<a id="bm-bet-027"></a>
#### BM-BET-027 · Ziel des Endlasttests

[Quelle](06-betrieb.md#bm-bet-027)

**Vertrag** Die Aktion `battery_manager.test_cascade_terminal` muss ausschließlich eine eindeutig ausgewählte Kaskade prüfen.

**Abnahmekriterium** Widersprüchliche Geräte- und Eintragsangaben führen zu einem Aktionsfehler.

**Quelle** S, KT

**Stand** B/R

**Prüfhinweis** [test_cascade_action_rejects_missing_or_inconsistent_targets](../../tests/ha/test_export_services.py#L522)

**Anwendungsfälle** [UC-0052](#uc-0052)

**Primäre ADR** [ADR-064](#adr-064)

<a id="bm-bet-028"></a>
#### BM-BET-028 · Reparaturzeitraum

[Quelle](06-betrieb.md#bm-bet-028)

**Vertrag** Die Aktion `battery_manager.repair_consumption_history` muss den Beginn der AC-Neuberechnung aus dem angegebenen Anlagendatum bestimmen.

**Abnahmekriterium** Für einen gültigen Starttag erhält die Neuberechnung genau das vom Betreiber gewählte Datum.

**Quelle** S, VR

**Stand** B/R

**Prüfhinweis** [test_repair_history_service_validates_date_and_refreshes](../../tests/ha/test_export_services.py#L593)

**Anwendungsfälle** [UC-0052](#uc-0052)

**Primäre ADR** [ADR-065](#adr-065)

<a id="bm-bet-029"></a>
#### BM-BET-029 · WebSocket-Zugang

[Quelle](06-betrieb.md#bm-bet-029)

**Vertrag** HA muss den Zugriff auf `battery_manager/appliances` an eine authentifizierte Verbindung mit aktivem HA-Konto binden.

**Abnahmekriterium** Der Zugriff ohne angemeldeten HA-Benutzer liefert keine Gerätesnapshots.

**Quelle** G

**Stand** B/R

**Prüfhinweis** [test_appliance_api_requires_websocket_authentication](../../tests/ha/test_appliance_views.py#L512)

**Anwendungsfälle** [UC-0052](#uc-0052)

**Primäre ADR** [ADR-078](#adr-078)

<a id="bm-bet-030"></a>
#### BM-BET-030 · WebSocket-Einträge

[Quelle](06-betrieb.md#bm-bet-030)

**Vertrag** Die Abfrage `battery_manager/appliances` muss ohne `entry_id` die für das Konto sichtbaren geladenen Einträge mit Kennung und Titel liefern.

**Abnahmekriterium** Für einen zugänglichen geladenen Eintrag enthält die Antwort genau dessen ID und Titel.

**Quelle** G

**Stand** B/R

**Prüfhinweis** [test_websocket_discovery_filter_validation_and_reads_do_not_observe](../../tests/ha/test_appliance_views.py#L462)

**Anwendungsfälle** [UC-0052](#uc-0052)

**Primäre ADR** [ADR-078](#adr-078)

<a id="bm-bet-031"></a>
#### BM-BET-031 · WebSocket-Geräte

[Quelle](06-betrieb.md#bm-bet-031)

**Vertrag** Die Geräteabfrage muss die Antwort bei gesetztem `appliance_ids` auf die angefragten und lesbaren Geräte des Eintrags beschränken.

**Abnahmekriterium** Bei Zugriff auf den Eintrag ergibt eine fremde oder gesperrte Geräte-ID `not_found`. Ein entladener oder unzugänglicher Eintrag ergibt `not_loaded`.

**Quelle** G

**Stand** B/R

**Prüfhinweis** [test_websocket_discovery_filter_validation_and_reads_do_not_observe](../../tests/ha/test_appliance_views.py#L462)

**Anwendungsfälle** [UC-0052](#uc-0052)

**Primäre ADR** [ADR-078](#adr-078)

<a id="bm-bet-032"></a>
#### BM-BET-032 · Lesender Zugriff

[Quelle](06-betrieb.md#bm-bet-032)

**Vertrag** Das Lesen eines Gerätesnapshots muss den Lernzustand unverändert lassen.

**Abnahmekriterium** Die Lernmetadaten sind vor und nach derselben erfolgreichen WebSocket-Abfrage identisch.

**Quelle** G

**Stand** B/R

**Prüfhinweis** [test_websocket_discovery_filter_validation_and_reads_do_not_observe](../../tests/ha/test_appliance_views.py#L462)

**Anwendungsfälle** [UC-0052](#uc-0052)

**Primäre ADR** [ADR-078](#adr-078)

<a id="bm-bet-033"></a>
#### BM-BET-033 · Geheimnisse in Diagnosen

[Quelle](06-betrieb.md#bm-bet-033)

**Vertrag** Die Diagnose muss in den dafür vorgesehenen Konfigurationsfeldern enthaltene Geheimnisse vor der Ausgabe redigieren.

**Abnahmekriterium** Ein als geheim definiertes Feld in den Optionen einer Subentry erscheint im Download redigiert. Entity-Namen und Haushaltsprofile können weiterhin Personenbezug haben.

**Quelle** [HA-Diagnose](../../custom_components/battery_manager/diagnostics.py)

**Stand** I/R

**Prüfhinweis** [test_subentry_options_are_redacted](../../tests/ha/test_diagnostics.py#L69)

**Anwendungsfälle** [UC-0052](#uc-0052)

**Primäre ADR** [ADR-079](#adr-079)

<a id="bm-bet-034"></a>
#### BM-BET-034 · Lokale Betriebsdaten

[Quelle](06-betrieb.md#bm-bet-034)

**Vertrag** Der Battery Manager muss die Betriebsaufzeichnung ohne automatischen Versand an externe Empfänger führen.

**Abnahmekriterium** Bei normaler Aufzeichnung bleibt das Archiv beim HA-Eintrag. Eine Weitergabe eines Exports entscheidet der Betreiber.

**Quelle** [Betriebsaufzeichnung](../F-OPERATION-HISTORY.md) 6

**Stand** B/R

**Prüfhinweis** [test_operation_export_excludes_unassigned_simultaneous_measurement](../../tests/ha/test_operation_recorder.py#L387) · [test_sources_capture_values_and_passive_edges_without_replan](../../tests/ha/test_operation_recorder.py#L142) · Ergänzende Inspektion der lokalen Datenwege im Prüfregister. · [test_archive_roundtrip_evicts_disordered_old_event_and_preserves_gap](../../tests/ha/test_archive_contract.py#L50)

**Anwendungsfälle** [UC-0052](#uc-0052)

**Weitere Prüfungen** [GAP-0007](#gap-0007)

**Primäre ADR** [ADR-079](#adr-079)

<a id="bm-bet-089"></a>
#### BM-BET-089 · Standardablage für Exporte

[Quelle](06-betrieb.md#bm-bet-089)

**Vertrag** Die Integration muss Stunden- und Profilexporte standardmäßig unter `<config>/battery_manager/` ablegen.

**Abnahmekriterium** Ohne gesetztes `download: true` gehört das Ziel ausschließlich zu diesem Verzeichnis.

**Quelle** S, X, [Exportdokumentation](../../README.md#debug-export)

**Stand** B/R

**Prüfhinweis** [test_export_writes_into_subdirectory](../../tests/ha/test_export_services.py#L85) · [test_export_learned_writes_json_snapshot](../../tests/ha/test_export_services.py#L270)

**Anwendungsfälle** [UC-0051](#uc-0051)

**Weitere Prüfungen** [GAP-0012](#gap-0012)

**Primäre ADR** [ADR-076](#adr-076)

<a id="bm-bet-090"></a>
#### BM-BET-090 · Angemeldeter Browserdownload

[Quelle](06-betrieb.md#bm-bet-090)

**Vertrag** Bei `download: true` darf nur das anfordernde angemeldete HA-Konto den Export über die authentifizierte Schnittstelle abrufen. Ohne Benutzerkontext bleibt der Export im privaten Verzeichnis.

**Abnahmekriterium** Fremdes Konto, ungültige Kennung und abgelaufene Sitzung erhalten keinen Inhalt. Kein neuer Export wird unter `/local/` abgelegt.

**Quelle** S, X, [Exportdokumentation](../../README.md#debug-export)

**Stand** B/79

**Prüfhinweis** [test_download_bound_to_creator_and_independent_expiry](../../tests/ha/test_export_services.py#L347) · [test_anonymous_download_stays_private_and_never_touches_legacy_tree](../../tests/ha/test_export_services.py#L300) · [Downloads are discarded across logout even for the same account](../../tests/browser/download.spec.mjs#L2) · [test_download_restore_isolates_invalid_private_entries](../../tests/ha/test_export_services.py#L684) · [test_private_download_denies_deactivated_owner](../../tests/ha/test_documented_contracts.py#L139) · [test_private_download_denies_expired_ha_access_token](../../tests/ha/test_download_session.py#L67)

**Anwendungsfälle** [UC-0051](#uc-0051)

**Weitere Prüfungen** [GAP-0012](#gap-0012), [GAP-0017](#gap-0017)

**Primäre ADR** [ADR-077](#adr-077)

<a id="bm-bet-091"></a>
#### BM-BET-091 · Hinweis zum Downloadzugriff

[Quelle](06-betrieb.md#bm-bet-091)

**Vertrag** Die Downloadmeldung muss erklären, welches Konto bis wann Zugriff hat.

**Abnahmekriterium** Sowohl die deutsche als auch die englische Meldung nennen das anfordernde Konto und eine Stunde Gültigkeit.

**Quelle** [Exportdokumentation](../../README.md#debug-export), [Meldungstexte](../../custom_components/battery_manager/localization.py#L54)

**Stand** B/79

**Prüfhinweis** [test_download_bound_to_creator_and_independent_expiry](../../tests/ha/test_export_services.py#L347)

**Anwendungsfälle** [UC-0051](#uc-0051)

**Primäre ADR** [ADR-077](#adr-077)

<a id="bm-bet-092"></a>
#### BM-BET-092 · Stundenexport ohne Plan

[Quelle](06-betrieb.md#bm-bet-092)

**Vertrag** Der Exportdienst für Stundenwerte muss ohne vorhandene Stundenplandaten mit einem Home-Assistant-Dienstfehler abbrechen.

**Abnahmekriterium** Wird der Export vor der ersten gültigen Planung aufgerufen, meldet der Dienst `No hourly details`.

**Quelle** S, X

**Stand** B/R

**Prüfhinweis** [test_export_hourly_without_data_raises](../../tests/ha/test_export_services.py#L249)

**Anwendungsfälle** [UC-0051](#uc-0051)

**Primäre ADR** [ADR-076](#adr-076)

<a id="bm-bet-035"></a>
#### BM-BET-035 · Planbezug einer Messung

[Quelle](06-betrieb.md#bm-bet-035)

**Vertrag** Die Betriebsaufzeichnung muss einen Messabschnitt dem während dieses Abschnitts gültigen Plan zuordnen.

**Abnahmekriterium** Ein Planwechsel schließt das davor liegende Intervall mit der alten Planreferenz ab. Die Betriebsaufzeichnung veröffentlicht den tatsächlichen Messabschluss. Bei unterbrochener Beobachtung fehlt dieser Zeitwert.

**Quelle** O 1, 3

**Stand** B/R

**Prüfhinweis** [test_replan_closes_previous_interval_and_replay_is_exact](../../tests/ha/test_operation_history.py#L49) · [test_recorder_closes_interval_with_previous_plan_on_activation](../../tests/ha/test_operation_recorder.py#L274)

**Anwendungsfälle** [UC-0053](#uc-0053)

**Primäre ADR** [ADR-080](#adr-080)

<a id="bm-bet-036"></a>
#### BM-BET-036 · Schaltbeobachtung

[Quelle](06-betrieb.md#bm-bet-036)

**Vertrag** Das Betriebsjournal muss eine physische Zustandsmeldung als eigenständiges Ereignis gegenüber Schaltanforderung und Dienstergebnis kennzeichnen.

**Abnahmekriterium** Ein fehlgeschlagener Dienst und eine spätere Zustandsflanke bleiben als zwei Ereignisse erkennbar.

**Quelle** O 1, 5

**Stand** B/R

**Prüfhinweis** [test_commands_passive_changes_and_failures_are_separate](../../tests/ha/test_operation_history.py#L245)

**Anwendungsfälle** [UC-0053](#uc-0053)

**Primäre ADR** [ADR-080](#adr-080)

<a id="bm-bet-037"></a>
#### BM-BET-037 · Begrenzung der Messquellen

[Quelle](06-betrieb.md#bm-bet-037)

**Vertrag** Bei der Betriebsaufzeichnung muss der Battery Manager die Messdaten auf die zugeordneten Betriebsentitäten beschränken.

**Abnahmekriterium** Eine gleichzeitig aktualisierte, unzugeordnete Entität erscheint nicht im Journal.

**Quelle** O 2

**Stand** B/R

**Prüfhinweis** [test_operation_export_excludes_unassigned_simultaneous_measurement](../../tests/ha/test_operation_recorder.py#L387) · [test_sources_capture_values_and_passive_edges_without_replan](../../tests/ha/test_operation_recorder.py#L142)

**Anwendungsfälle** [UC-0053](#uc-0053)

**Primäre ADR** [ADR-080](#adr-080)

<a id="bm-bet-038"></a>
#### BM-BET-038 · Messlücke

[Quelle](06-betrieb.md#bm-bet-038)

**Vertrag** Die Energiebilanz muss Abschnitte ohne gültigen Leistungswert als unbekannt führen.

**Abnahmekriterium** Ein nichtnumerischer Wert ergibt keine gemessene Nullenergie.

**Quelle** O 3

**Stand** B/R

**Prüfhinweis** [test_missing_or_invalid_measurement_stays_unknown](../../tests/ha/test_operation_history.py#L94)

**Anwendungsfälle** [UC-0053](#uc-0053)

**Primäre ADR** [ADR-080](#adr-080)

<a id="bm-bet-039"></a>
#### BM-BET-039 · Integrationsdauer

[Quelle](06-betrieb.md#bm-bet-039)

**Vertrag** Die Energiebilanz muss die Fortschreibung eines gültigen Leistungswerts auf seine Frischegrenze und höchstens 300 Sekunden beschränken.

**Abnahmekriterium** Nur der noch gültige Teil eines unterbrochenen Messintervalls trägt Energie bei.

**Quelle** O 4

**Stand** B/R

**Prüfhinweis** [test_partial_freshness_keeps_valid_minutes_and_soc_includes_latest_point](../../tests/ha/test_operation_history.py#L395) · [test_legacy_grid_estimates_follow_each_fresh_channel_through_reload](../../tests/ha/test_operation_history.py#L575)

**Anwendungsfälle** [UC-0053](#uc-0053)

**Primäre ADR** [ADR-080](#adr-080)

<a id="bm-bet-040"></a>
#### BM-BET-040 · Tageszuordnung

[Quelle](06-betrieb.md#bm-bet-040)

**Vertrag** Der Tagesbericht muss Messabschnitte an der lokalen Mitternacht teilen.

**Abnahmekriterium** Ein Intervall über Mitternacht geht mit genau seiner Gesamtdauer in die beiden Tage ein.

**Quelle** O 4

**Stand** B/R

**Prüfhinweis** [test_local_midnight_splits_the_same_plan_without_double_counting](../../tests/ha/test_operation_history.py#L219)

**Anwendungsfälle** [UC-0053](#uc-0053)

**Primäre ADR** [ADR-080](#adr-080)

<a id="bm-bet-041"></a>
#### BM-BET-041 · HA-Ausfallzeit

[Quelle](06-betrieb.md#bm-bet-041)

**Vertrag** Die Aufzeichnung muss die Zeit zwischen Ende der Beobachtung und HA-Wiederanlauf aus der gemessenen Energie herauslassen.

**Abnahmekriterium** Ein Neustart nach einer Messpause fügt für die Pause keine Energie hinzu.

**Quelle** O 4

**Stand** B/R

**Prüfhinweis** [test_gap_is_not_integrated_and_restart_has_no_phantom_energy](../../tests/ha/test_operation_history.py#L121)

**Anwendungsfälle** [UC-0053](#uc-0053)

**Primäre ADR** [ADR-080](#adr-080)

<a id="bm-bet-042"></a>
#### BM-BET-042 · Detailalter

[Quelle](06-betrieb.md#bm-bet-042)

**Vertrag** Das Archiv muss Detailereignisse und komprimierte Pläne spätestens nach sieben Tagen aus dem aufbewahrten Detailbestand entfernen.

**Abnahmekriterium** Detailereignisse über der Altersgrenze fehlen im aktuellen Detailbestand.

**Quelle** A, O 6

**Stand** B/R

**Prüfhinweis** [test_retention_prunes_details_but_keeps_reports](../../tests/ha/test_operation_history.py#L261) · [test_archive_roundtrip_evicts_disordered_old_event_and_preserves_gap](../../tests/ha/test_archive_contract.py#L50) · [test_production_archive_budgets](../../tests/ha/test_archive_contract.py#L18)

**Anwendungsfälle** [UC-0054](#uc-0054)

**Weitere Prüfungen** [GAP-0013](#gap-0013)

**Primäre ADR** [ADR-081](#adr-081)

<a id="bm-bet-043"></a>
#### BM-BET-043 · Ereignisbudget

[Quelle](06-betrieb.md#bm-bet-043)

**Vertrag** Das Archiv muss höchstens 100 000 Detailereignisse über alle seine Segmente aufbewahren.

**Abnahmekriterium** Auch nach einem Segmentwechsel bleibt die Gesamtsumme innerhalb des konfigurierten Limits.

**Quelle** A, O 6

**Stand** B/R

**Prüfhinweis** [test_segments_share_global_event_budget](../../tests/ha/test_operation_archive.py#L43) Produktionsgrenze in [`MAX_EVENTS`](../../custom_components/battery_manager/operation_history.py#L26) und [`EVENT_BUDGET`](../../custom_components/battery_manager/archive_storage.py#L47). · [test_production_archive_budgets](../../tests/ha/test_archive_contract.py#L18)

**Anwendungsfälle** [UC-0054](#uc-0054)

**Weitere Prüfungen** [GAP-0013](#gap-0013)

**Primäre ADR** [ADR-081](#adr-081)

<a id="bm-bet-044"></a>
#### BM-BET-044 · Speicherplatz auf Disk

[Quelle](06-betrieb.md#bm-bet-044)

**Vertrag** Das Archiv muss seinen Plattenbedarf einschließlich Transaktionsdateien auf 64 MiB begrenzen.

**Abnahmekriterium** Eine Transaktion mit zu großem Bedarf scheitert vor dem Anlegen der neuen Transaktionsdatei.

**Quelle** A, O 6

**Stand** B/R

**Prüfhinweis** [test_disk_bound_is_checked_before_creating_transaction_files](../../tests/ha/test_archive_storage.py#L421) Produktionsgrenze in [`DISK_BUDGET_BYTES`](../../custom_components/battery_manager/archive_storage.py#L43). · [test_production_archive_budgets](../../tests/ha/test_archive_contract.py#L18) · [test_transaction_accepts_exact_disk_limit_but_refuses_one_byte_more](../../tests/ha/test_archive_contract.py#L28)

**Anwendungsfälle** [UC-0054](#uc-0054)

**Weitere Prüfungen** [GAP-0013](#gap-0013)

**Primäre ADR** [ADR-081](#adr-081)

<a id="bm-bet-045"></a>
#### BM-BET-045 · Aufbewahrte Datenblöcke

[Quelle](06-betrieb.md#bm-bet-045)

**Vertrag** Das Archiv muss den Bestand aufbewahrter Datenblöcke auf 48 MiB begrenzen.

**Abnahmekriterium** Bei zusätzlichem Platzbedarf wird ein alter Block verdrängt, bis der aufbewahrte Bestand das Budget einhält.

**Quelle** A, O 6

**Stand** B/R

**Prüfhinweis** [test_retained_byte_limit_evicts_only_the_oldest_chunk](../../tests/ha/test_archive_storage.py#L437) Produktionsgrenze in [`RETAINED_BUDGET_BYTES`](../../custom_components/battery_manager/archive_storage.py#L46). · [test_production_archive_budgets](../../tests/ha/test_archive_contract.py#L18)

**Anwendungsfälle** [UC-0054](#uc-0054)

**Weitere Prüfungen** [GAP-0013](#gap-0013)

**Primäre ADR** [ADR-081](#adr-081)

<a id="bm-bet-046"></a>
#### BM-BET-046 · Logischer Speicherumfang

[Quelle](06-betrieb.md#bm-bet-046)

**Vertrag** Das Betriebsjournal muss die logische Größe komprimierter Pläne und Ereignisse auf 256 MiB begrenzen.

**Abnahmekriterium** Bei Erreichen des logischen Limits werden alte Details verdrängt. Die Größe bezeichnet das Journal innerhalb des Prozesses.

**Quelle** A

**Stand** B/R

**Prüfhinweis** [test_byte_limit_releases_old_plan_before_discarding_new_evidence](../../tests/ha/test_operation_history.py#L412) Produktionsgrenze in [`MAX_BYTES`](../../custom_components/battery_manager/operation_history.py#L30). · [test_production_archive_budgets](../../tests/ha/test_archive_contract.py#L18)

**Anwendungsfälle** [UC-0054](#uc-0054)

**Weitere Prüfungen** [GAP-0013](#gap-0013)

**Primäre ADR** [ADR-081](#adr-081)

<a id="bm-bet-047"></a>
#### BM-BET-047 · Tagesberichtsgrenze

[Quelle](06-betrieb.md#bm-bet-047)

**Vertrag** Das Archiv muss Tagesberichte auf höchstens 30 Tage begrenzen.

**Abnahmekriterium** Ein Wechsel der Anlagenzeitzone vervielfacht das Aufbewahrungsbudget der Berichte nicht.

**Quelle** O 6

**Stand** B/R

**Prüfhinweis** [test_timezone_changes_share_the_report_budget](../../tests/ha/test_operation_archive.py#L72) und [test_retention_prunes_details_but_keeps_reports](../../tests/ha/test_operation_history.py#L261) · [test_production_archive_budgets](../../tests/ha/test_archive_contract.py#L18)

**Anwendungsfälle** [UC-0054](#uc-0054)

**Weitere Prüfungen** [GAP-0013](#gap-0013)

**Primäre ADR** [ADR-081](#adr-081)

<a id="bm-bet-048"></a>
#### BM-BET-048 · Schreibsperre beim Start

[Quelle](06-betrieb.md#bm-bet-048)

**Vertrag** Die Archivierung muss vorhandene Dateien während der ausstehenden Wiederherstellung erhalten.

**Abnahmekriterium** Ein angeforderter Flush vor Abschluss des Ladens ersetzt das vorhandene Archiv nicht.

**Quelle** W 1

**Stand** B/R

**Prüfhinweis** [test_pending_restore_cannot_publish_an_empty_archive](../../tests/ha/test_archive_startup.py#L158)

**Anwendungsfälle** [UC-0055](#uc-0055)

**Primäre ADR** [ADR-082](#adr-082)

<a id="bm-bet-049"></a>
#### BM-BET-049 · Schreibfreigabe

[Quelle](06-betrieb.md#bm-bet-049)

**Vertrag** Die Archivierung muss die Speicherung nach erfolgreicher Übernahme eines gültigen Archivs freigeben.

**Abnahmekriterium** Nach der Übernahme enthält das gespeicherte Archiv alte und neu hinzugekommene Beobachtungen.

**Quelle** W 2

**Stand** B/R

**Prüfhinweis** [test_save_before_restore_keeps_archive_then_appends_after_adoption](../../tests/ha/test_archive_startup.py#L136)

**Anwendungsfälle** [UC-0055](#uc-0055)

**Primäre ADR** [ADR-082](#adr-082)

<a id="bm-bet-050"></a>
#### BM-BET-050 · Erstinstallation

[Quelle](06-betrieb.md#bm-bet-050)

**Vertrag** Der Battery Manager muss die Archivierung beim ersten Start ohne vorhandene Archivdatei ermöglichen.

**Abnahmekriterium** Ein fehlendes Altarchiv führt in den schreibbereiten Zustand.

**Quelle** W 2

**Stand** B/R

**Prüfhinweis** [test_fresh_start_allows_persistence_after_absent_archive](../../tests/ha/test_archive_startup.py#L363)

**Anwendungsfälle** [UC-0055](#uc-0055)

**Primäre ADR** [ADR-082](#adr-082)

<a id="bm-bet-051"></a>
#### BM-BET-051 · Fehlgeschlagene Wiederherstellung

[Quelle](06-betrieb.md#bm-bet-051)

**Vertrag** Die Archivierung muss ein unlesbares Archiv ohne gültigen Ersatz vor Überschreiben schützen.

**Abnahmekriterium** Nach fehlgeschlagener Wiederherstellung entspricht der persistente Inhalt dem ursprünglichen Bestand.

**Quelle** W 3

**Stand** B/R

**Prüfhinweis** [test_failed_restore_keeps_durable_archive](../../tests/ha/test_archive_startup.py#L199)

**Anwendungsfälle** [UC-0055](#uc-0055)

**Primäre ADR** [ADR-082](#adr-082)

<a id="bm-bet-052"></a>
#### BM-BET-052 · Beschädigter Teilbestand

[Quelle](06-betrieb.md#bm-bet-052)

**Vertrag** Die Wiederherstellung muss gültige Stunden bei einem einzelnen beschädigten Datenblock erhalten.

**Abnahmekriterium** Ein beschädigter Block verdrängt weder eine andere gültige Stunde noch deren Berichte.

**Quelle** W 4, A

**Stand** B/R

**Prüfhinweis** [test_one_corrupt_chunk_preserves_other_hour_and_reports](../../tests/ha/test_archive_storage.py#L152)

**Anwendungsfälle** [UC-0055](#uc-0055)

**Primäre ADR** [ADR-083](#adr-083)

<a id="bm-bet-053"></a>
#### BM-BET-053 · Atomare Veröffentlichung

[Quelle](06-betrieb.md#bm-bet-053)

**Vertrag** Das Archiv muss bei fehlgeschlagener Veröffentlichung die zuletzt erfolgreich gespeicherte Generation wiederherstellbar halten.

**Abnahmekriterium** Scheitert die Publikation des neuen Manifests, lädt ein Neustart die vorherige Generation.

**Quelle** A

**Stand** B/R

**Prüfhinweis** [test_atomic_commit_failure_keeps_previous_manifest_authoritative](../../tests/ha/test_archive_storage.py#L166)

**Anwendungsfälle** [UC-0055](#uc-0055)

**Primäre ADR** [ADR-084](#adr-084)

<a id="bm-bet-054"></a>
#### BM-BET-054 · Reproduzierbare Planeingabe

[Quelle](06-betrieb.md#bm-bet-054)

**Vertrag** Die Diagnose muss zum aufgezeichneten Plan dessen effektive Konfiguration und Eingaben liefern.

**Abnahmekriterium** Eine später geänderte Option verändert den erneut berechneten archivierten Plan nicht.

**Quelle** P, O 1

**Stand** B/R

**Prüfhinweis** [test_diagnostics_replays_captured_effective_config_not_current_options](../../tests/ha/test_diagnostics.py#L106)

**Anwendungsfälle** [UC-0056](#uc-0056)

**Primäre ADR** [ADR-085](#adr-085)

<a id="bm-bet-055"></a>
#### BM-BET-055 · Offline-Vergleich

[Quelle](06-betrieb.md#bm-bet-055)

**Vertrag** Das lokale Plan-Replay muss eine Abweichung des nachgerechneten Ergebnisses gegenüber der Aufzeichnung ausweisen.

**Abnahmekriterium** Der unveränderte Eingabesatz reproduziert das Ergebnis. Ein geänderter Eingabewert kann den Vergleich fehlschlagen lassen.

**Quelle** P

**Stand** B/R

**Prüfhinweis** [test_recording_reproduces_complete_plan_and_detects_changed_inputs](../../tests/core/test_replay.py#L13)

**Anwendungsfälle** [UC-0056](#uc-0056)

**Primäre ADR** [ADR-085](#adr-085)

<a id="bm-bet-056"></a>
#### BM-BET-056 · Beobachtungsintervalle

[Quelle](06-betrieb.md#bm-bet-056)

**Vertrag** Die Offline-Auswertung muss doppelte Beobachtungen desselben Planintervalls ablehnen.

**Abnahmekriterium** Bei einem doppelt gelieferten Messintervall wird kein Tagesergebnis aus doppelt gezählter Energie gebildet.

**Quelle** P

**Stand** B/R

**Prüfhinweis** [test_duplicate_intervals_cannot_double_count_a_day](../../tests/core/test_evaluate_plan.py#L67)

**Anwendungsfälle** [UC-0056](#uc-0056)

**Primäre ADR** [ADR-086](#adr-086)

<a id="bm-bet-057"></a>
#### BM-BET-057 · Energieabweichung

[Quelle](06-betrieb.md#bm-bet-057)

**Vertrag** Die Auswertung muss die gemessene Energieabweichung einer Last in Laufzeit- und Leistungsanteil zerlegen.

**Abnahmekriterium** Die beiden Anteile summieren sich zur Differenz zwischen gemessener und geplanter Energie.

**Quelle** P

**Stand** B/R

**Prüfhinweis** [test_runtime_and_power_errors_sum_to_measured_energy_difference](../../tests/core/test_evaluate_plan.py#L34)

**Anwendungsfälle** [UC-0056](#uc-0056)

**Primäre ADR** [ADR-086](#adr-086)

<a id="bm-bet-058"></a>
#### BM-BET-058 · Rastervergleich

[Quelle](06-betrieb.md#bm-bet-058)

**Vertrag** Der Offline-Rastervergleich muss den Originalplan als unveränderte Referenz für alternative Zeitraster erhalten.

**Abnahmekriterium** Die Referenz bleibt nach den Alternativrechnungen reproduzierbar.

**Quelle** [Rastervergleich](../PLAN-GRID-COMPARISON.md)

**Stand** B/R

**Prüfhinweis** [test_three_plans_keep_original_recording_and_do_not_claim_an_optimum](../../tests/core/test_compare_plan_grids.py#L63)

**Anwendungsfälle** [UC-0056](#uc-0056)

**Primäre ADR** [ADR-086](#adr-086)

<a id="bm-bet-059"></a>
#### BM-BET-059 · Erste Planung

[Quelle](06-betrieb.md#bm-bet-059)

**Vertrag** HA muss den Eintrag mit den eingerichteten Entitäten bereitstellen können, während die erste wirtschaftliche Planung noch aussteht.

**Abnahmekriterium** Eine künstlich angehaltene erste Planung verhindert die Registrierung der Entitäten nicht.

**Quelle** Z 1

**Stand** B/R

**Prüfhinweis** [test_setup_registers_entities_while_initial_plan_waits](../../tests/ha/test_planning.py#L137)

**Anwendungsfälle** [UC-0057](#uc-0057)

**Primäre ADR** [ADR-040](#adr-040)

<a id="bm-bet-060"></a>
#### BM-BET-060 · Serielle Planung

[Quelle](06-betrieb.md#bm-bet-060)

**Vertrag** Der Battery Manager muss je Eintrag höchstens eine wirtschaftliche Planung gleichzeitig ausführen.

**Abnahmekriterium** Zwei gleichzeitige Aktualisierungsanforderungen erzeugen keine überlappenden Planerläufe.

**Quelle** Z 2

**Stand** B/R

**Prüfhinweis** [test_direct_refreshes_never_run_two_planners_at_once](../../tests/ha/test_planning.py#L256)

**Anwendungsfälle** [UC-0057](#uc-0057)

**Primäre ADR** [ADR-040](#adr-040)

<a id="bm-bet-061"></a>
#### BM-BET-061 · Schutz unter Rechenlast

[Quelle](06-betrieb.md#bm-bet-061)

**Vertrag** Während einer laufenden wirtschaftlichen Planung muss der Battery Manager den unabhängigen Schutz spätestens alle fünf Sekunden prüfen.

**Abnahmekriterium** Eine angehaltene Planberechnung hindert die Schutzprüfung unter virtueller Uhr nicht am nächsten Aufruf.

**Quelle** Z 6

**Stand** B/R

**Prüfhinweis** [test_runner_reports_phase_and_checks_protection_on_controlled_time](../../tests/ha/test_planning.py#L35) und [test_protection_interval_contract](../../tests/ha/test_planning.py#L331)

**Anwendungsfälle** [UC-0057](#uc-0057)

**Primäre ADR** [ADR-040](#adr-040)

<a id="bm-bet-062"></a>
#### BM-BET-062 · Veralteter Plan

[Quelle](06-betrieb.md#bm-bet-062)

**Vertrag** Die Ausführung muss einen überholten ersten Planslot als Grundlage für einen neuen Start verwerfen.

**Abnahmekriterium** Liegt der aktuelle Zeitpunkt bereits außerhalb des ersten Slots, ergeht keine neue Startfreigabe aus diesem Plan.

**Quelle** Z 7

**Stand** B/R

**Prüfhinweis** [test_expired_slot_and_shutdown_cannot_authorize_old_plan](../../tests/ha/test_planning.py#L306)

**Anwendungsfälle** [UC-0057](#uc-0057)

**Primäre ADR** [ADR-011](#adr-011)

<a id="bm-bet-063"></a>
#### BM-BET-063 · Entladen der Integration

[Quelle](06-betrieb.md#bm-bet-063)

**Vertrag** Beim Entladen des Eintrags muss der Battery Manager das Ende seiner abgebrochenen Planungsarbeit abwarten.

**Abnahmekriterium** Der Test hält die Rechenarbeit zurück und beobachtet, dass das Entladen erst nach deren Beendigung abschließt.

**Quelle** Z 8

**Stand** B/R

**Prüfhinweis** [test_entry_unload_waits_for_cancelled_cpu_worker](../../tests/ha/test_betrieb_planning.py#L16) · [test_runner_cancel_signals_cpu_work_and_drains_it](../../tests/ha/test_planning.py#L69)

**Anwendungsfälle** [UC-0057](#uc-0057)

**Primäre ADR** [ADR-040](#adr-040)

<a id="bm-bet-064"></a>
#### BM-BET-064 · Zuordnung des Exportzählers

[Quelle](06-betrieb.md#bm-bet-064)

**Vertrag** Die Integration muss die zählerbasierte Überschussauswertung beim Entfernen des Exportzählers aus der publizierten Prognose entfernen.

**Abnahmekriterium** Ohne Exportzähler fehlt der Schlüssel `realized`. Nach Entfernen des Zählers veröffentlicht auch der neu geladene Eintrag keinen Ist-Block.

**Quelle** R R1, R13

**Stand** B/R

**Prüfhinweis** [test_soc_forecast_attribute_omits_realized_without_meter](../../tests/ha/test_realized_surplus.py#L816), [test_stale_realized_sensors_removed_when_gates_close](../../tests/ha/test_realized_surplus.py#L929)

**Anwendungsfälle** [UC-0058](#uc-0058)

**Primäre ADR** [ADR-089](#adr-089)

<a id="bm-bet-065"></a>
#### BM-BET-065 · Erste Ablesung

[Quelle](06-betrieb.md#bm-bet-065)

**Vertrag** Die Ist-Bilanz muss den ersten gültigen Stand jedes zugeordneten Energiezählers als Ausgangswert behandeln.

**Abnahmekriterium** Die erste gültige Ablesung wird als Bezugsstand übernommen und erhöht die Energiesumme noch nicht.

**Quelle** R R2–R3

**Stand** B/R

**Prüfhinweis** [test_first_refresh_learns_baseline_without_deltas](../../tests/ha/test_realized_surplus.py#L252)

**Anwendungsfälle** [UC-0058](#uc-0058)

**Primäre ADR** [ADR-087](#adr-087)

<a id="bm-bet-066"></a>
#### BM-BET-066 · Zählereinheit

[Quelle](06-betrieb.md#bm-bet-066)

**Vertrag** Die Bilanz muss Differenzen eines Energiezählers gemäß dessen eigener Energieeinheit umrechnen.

**Abnahmekriterium** Wh, kWh, MWh und GJ werden in dieselbe Energiebilanz umgerechnet.

**Quelle** R R4

**Stand** B/R

**Prüfhinweis** [test_export_counter_in_wh_is_scaled_by_its_own_unit](../../tests/ha/test_realized_surplus.py#L450) · [test_counter_unit_change_survives_reload](../../tests/ha/test_realized_surplus.py#L1001)

**Anwendungsfälle** [UC-0058](#uc-0058)

**Primäre ADR** [ADR-087](#adr-087)

<a id="bm-bet-067"></a>
#### BM-BET-067 · Zählersprung

[Quelle](06-betrieb.md#bm-bet-067)

**Vertrag** Die Ist-Bilanz muss einen unplausiblen Zählersprung von der Gutschrift ausschließen.

**Abnahmekriterium** Ein negativer Sprung oder ein Anstieg über dem Dreifachen der plausiblen Energie seit der letzten Wertänderung bringt keine Gutschrift. Beim Lastzähler bestimmt die gelernte bzw. nominale Lastleistung und beim Exportzähler die PV-Spitzenleistung die Plausibilitätsgrenze. Ein gleicher Zählerwert hält das Zeitfenster offen. Ein verworfener Sprung setzt den Bezugsstand für die nächste Ablesung auf den neu gemeldeten Zahlenwert.

**Quelle** R R4

**Stand** B/R

**Prüfhinweis** [test_jump_filter_drops_implausible_negative_and_relearns](../../tests/ha/test_realized_surplus.py#L471), [test_export_delta_after_a_cycle_gap_is_booked_not_dropped](../../tests/ha/test_realized_surplus.py#L425)

**Anwendungsfälle** [UC-0058](#uc-0058)

**Primäre ADR** [ADR-087](#adr-087)

<a id="bm-bet-068"></a>
#### BM-BET-068 · Korrektur externer Lasten

[Quelle](06-betrieb.md#bm-bet-068)

**Vertrag** Der korrigierte Export muss gemessene Energie externer, außerhalb der Hausmessung versorgter Lasten vom Roh-Export abziehen.

**Abnahmekriterium** Bei 0,5 kWh gemessenem Export und 0,1 kWh nachgewiesenem externen Verbrauch bleiben 0,4 kWh korrigierter Export.

**Quelle** R R5

**Stand** B/R

**Prüfhinweis** [test_corrected_export_subtracts_external_load](../../tests/ha/test_realized_surplus.py#L282)

**Anwendungsfälle** [UC-0058](#uc-0058)

**Primäre ADR** [ADR-088](#adr-088)

<a id="bm-bet-069"></a>
#### BM-BET-069 · Übertrag aus externer Messung

[Quelle](06-betrieb.md#bm-bet-069)

**Vertrag** Die Ist-Bilanz muss noch nicht verrechenbare externe Energie in die folgenden Abrechnungszyklen übertragen.

**Abnahmekriterium** Meldet die Last vor dem Exportzähler, verringert ihre Differenz den folgenden Export. Das gilt auch bei unverändertem Exportzähler. Der kumulierte Export fällt nicht.

**Quelle** R R5

**Stand** B/R

**Prüfhinweis** [test_external_correction_debt_is_applied_on_later_cycles](../../tests/ha/test_realized_surplus.py#L352), [test_external_delta_without_export_movement_becomes_debt](../../tests/ha/test_realized_surplus.py#L396)

**Anwendungsfälle** [UC-0058](#uc-0058)

**Primäre ADR** [ADR-088](#adr-088)

<a id="bm-bet-070"></a>
#### BM-BET-070 · Geschätzte Lastenergie

[Quelle](06-betrieb.md#bm-bet-070)

**Vertrag** Die Bilanz des verhinderten Exports muss bei einer Last ohne Energiezähler den Zuwachs gebuchter Laufzeit mit deren Planungsleistung bewerten.

**Abnahmekriterium** Eine Last mit Zähler liefert ihre gemessene Differenz, eine zweite ohne Zähler trägt Laufzeit mal Planungsleistung zur Summe bei.

**Quelle** R R6

**Stand** B/R

**Prüfhinweis** [test_prevented_sums_energy_deltas_and_runtime_estimate](../../tests/ha/test_realized_surplus.py#L538)

**Anwendungsfälle** [UC-0058](#uc-0058)

**Primäre ADR** [ADR-088](#adr-088)

<a id="bm-bet-071"></a>
#### BM-BET-071 · Vorgezogener Export im Tagesbericht

[Quelle](06-betrieb.md#bm-bet-071)

**Vertrag** Der Sensor für realisierte vorgezogene Einspeisung muss das vom Einspeisepfad geführte Tagesintegral ausweisen.

**Abnahmekriterium** Der Wert ist bei aktivierter Einspeisefunktion auch ohne den optionalen Exportzähler abrufbar. Der Sensor bleibt bei deaktivierter Einspeisefunktion aus. Das Integral beruht auf dem geschriebenen Sollwert. Ist ein Exportzähler zugeordnet, enthält dessen Messung am Netzanschluss auch die vorgezogene Einspeisung.

**Quelle** R R1, R7, R12

**Stand** B/R

**Prüfhinweis** [test_export_meter_and_written_feedin_integral_are_reported_separately](../../tests/ha/test_realized_surplus.py#L1244) · [test_realized_data_block_shape_and_composition](../../tests/ha/test_realized_surplus.py#L744) · [test_early_feed_in_realized_sensor_gate_and_value](../../tests/ha/test_realized_surplus.py#L893) · [test_early_feed_in_realized_sensor_absent_without_feedin](../../tests/ha/test_realized_surplus.py#L913)

**Anwendungsfälle** [UC-0059](#uc-0059)

**Primäre ADR** [ADR-089](#adr-089)

<a id="bm-bet-072"></a>
#### BM-BET-072 · Tagesprognose mit Istanteil

[Quelle](06-betrieb.md#bm-bet-072)

**Vertrag** Die veröffentlichte Überschussbilanz muss den verlorenen Überschuss und den verhinderten Export jeweils aus ihrem eigenen Ist-Anteil und ihrer eigenen Restprognose ableiten.

**Abnahmekriterium** Für beide Größen enthält heute den jeweiligen Ist-Anteil plus Restprognose. Morgen enthält den jeweiligen reinen Prognosewert. Der Ist-Wert steht separat. Die veröffentlichten kWh-Werte werden auf drei Dezimalstellen gerundet.

**Quelle** R R8, R13

**Stand** B/R

**Prüfhinweis** [test_export_meter_and_written_feedin_integral_are_reported_separately](../../tests/ha/test_realized_surplus.py#L1244) · [test_realized_data_block_shape_and_composition](../../tests/ha/test_realized_surplus.py#L744)

**Anwendungsfälle** [UC-0059](#uc-0059)

**Primäre ADR** [ADR-089](#adr-089)

<a id="bm-bet-073"></a>
#### BM-BET-073 · Tageswechsel der Zähler

[Quelle](06-betrieb.md#bm-bet-073)

**Vertrag** Die Ist-Bilanz muss die Tageszähler beim Wechsel des lokalen Datums neu beginnen.

**Abnahmekriterium** Verlust, verhinderter Export und Einspeiseintegral beginnen ihren neuen lokalen Kalendertag bei null. Die letzten Messstände bleiben als Ausgangswerte erhalten, der kumulierte korrigierte Export steigt weiter.

**Quelle** R R9

**Stand** B/R

**Prüfhinweis** [test_midnight_rollover_resets_day_counters_keeps_total](../../tests/ha/test_realized_surplus.py#L595)

**Anwendungsfälle** [UC-0059](#uc-0059)

**Primäre ADR** [ADR-088](#adr-088)

<a id="bm-bet-074"></a>
#### BM-BET-074 · Wiederaufnahme der Zähler

[Quelle](06-betrieb.md#bm-bet-074)

**Vertrag** Die Ist-Bilanz muss nach einem Neustart am selben Tag an den gespeicherten Werten anknüpfen.

**Abnahmekriterium** Neuladen mit unveränderten Messwerten erzeugt keine doppelte Gutschrift. Bei einem Speicherstand vom Vortag bleiben der kumulierte Export und die letzten Ablesungen erhalten, die Tageswerte beginnen neu.

**Quelle** R R9–R10

**Stand** B/R

**Prüfhinweis** [test_restart_same_day_restores_counters_and_readings](../../tests/ha/test_realized_surplus.py#L648), [test_restart_stale_date_starts_day_counters_at_zero](../../tests/ha/test_realized_surplus.py#L672), [test_restart_via_flush_and_reload_restores_counters](../../tests/ha/test_realized_surplus.py#L694)

**Anwendungsfälle** [UC-0059](#uc-0059)

**Primäre ADR** [ADR-088](#adr-088)

<a id="bm-bet-075"></a>
#### BM-BET-075 · Energiedashboard

[Quelle](06-betrieb.md#bm-bet-075)

**Vertrag** Die Integration muss den kumulierten korrigierten Export in kWh als monotonen Energiezähler für das HA-Energiedashboard veröffentlichen.

**Abnahmekriterium** Der Sensor trägt die Zustandsklasse `total_increasing`. Die täglich neu beginnenden Werte sind separat.

**Quelle** R R12

**Stand** B/R

**Prüfhinweis** [test_realized_sensors_exist_with_state_classes_and_values](../../tests/ha/test_realized_surplus.py#L833)

**Anwendungsfälle** [UC-0059](#uc-0059)

**Primäre ADR** [ADR-089](#adr-089)

<a id="bm-bet-076"></a>
#### BM-BET-076 · Anzeige des Istanteils

[Quelle](06-betrieb.md#bm-bet-076)

**Vertrag** Die ausführliche Prognosekarte muss für die heutige Überschussbilanz den bereits realisierten Anteil kenntlich machen, wenn die Ist-Auswertung vorliegt.

**Abnahmekriterium** Mit Ist-Block ersetzt die Angabe heute/morgen samt Ist-Anteil die rein prognostizierten Zeilenanteile für Verlust und verhinderten Export. Ein positives Ist-Einspeiseintegral erhält eine eigene Angabe. Der kumulierte korrigierte Export gehört zum HA-Energiedashboard. Ohne Ist-Block erscheint die reine Prognose. Bei einem vorhandenen Block setzt die Karte einzelne fehlende Felder in der Bilanzzeile auf 0,0 kWh.

**Quelle** R R14

**Stand** B/R

**Prüfhinweis** [forecast replaces estimates with measured shares, handles partial ledgers and removes absent feed-in days](../../tests/browser/dashboard.spec.mjs#L72)

**Anwendungsfälle** [UC-0059](#uc-0059)

**Primäre ADR** [ADR-089](#adr-089)

<a id="bm-bet-077"></a>
#### BM-BET-077 · Rückwirkungsfreie Messung

[Quelle](06-betrieb.md#bm-bet-077)

**Vertrag** Der Battery Manager muss bei identischen Planereingaben unabhängig von der optionalen Ist-Überschussanzeige dieselben Energieentscheidungen liefern.

**Abnahmekriterium** Vergleich zweier Läufe mit ansonsten identischen Eingangsdaten und ein- bzw. ausgeschalteter Anzeige ergibt identische Lastbuchungen.

**Quelle** R R15

**Stand** B/R

**Prüfhinweis** [test_optional_realized_measurement_keeps_positive_load_bookings](../../tests/ha/test_realized_surplus.py#L1307)

**Anwendungsfälle** [UC-0059](#uc-0059)

**Primäre ADR** [ADR-089](#adr-089)

<a id="bm-bet-097"></a>
#### BM-BET-097 · Ungültige Energiezählerwerte

[Quelle](06-betrieb.md#bm-bet-097)

**Vertrag** Die Ist-Bilanz muss nicht endliche Zählerwerte aus der Differenzbildung ausschließen.

**Abnahmekriterium** Nach NaN oder ±∞ dient der folgende gültige Zählerstand nur als neuer Ausgangswert. Erst der nächste gültige Zuwachs fließt in die endliche Energiesumme ein.

**Quelle** [Reviewkorrekturen](../F-REVIEW-HARDENING.md) R13

**Stand** B/R

**Prüfhinweis** [test_nan_counter_does_not_poison_realized_ledger](../../tests/ha/test_realized_surplus.py#L961)

**Anwendungsfälle** [UC-0058](#uc-0058)

**Primäre ADR** [ADR-087](#adr-087)

<a id="bm-bet-098"></a>
#### BM-BET-098 · Beschädigte gespeicherte Energiebilanz

[Quelle](06-betrieb.md#bm-bet-098)

**Vertrag** Die Wiederherstellung der Ist-Bilanz muss beschädigte nicht endliche Energiewerte und Zählerstände verwerfen.

**Abnahmekriterium** Nach Neustart erscheinen nur endliche Energiesummen. Der nächste gültige Bericht eines betroffenen Zählers setzt eine neue Ausgangsmessung.

**Quelle** [Reviewkorrekturen](../F-REVIEW-HARDENING.md) R13

**Stand** B/R

**Prüfhinweis** [test_restart_discards_nonfinite_stored_ledger_and_relearns](../../tests/ha/test_realized_surplus.py#L1072)

**Anwendungsfälle** [UC-0058](#uc-0058)

**Primäre ADR** [ADR-087](#adr-087)

<a id="bm-bet-101"></a>
#### BM-BET-101 · Entfernte Ist-Sensoren

[Quelle](06-betrieb.md#bm-bet-101)

**Vertrag** Die Integration muss überholte Ist-Sensoren aus dem HA-Entitätsregister entfernen, wenn ihre jeweilige Freigabe entfällt.

**Abnahmekriterium** Nach Entfernen des Exportzählers verschwinden dessen sieben Ist-Sensoren. Eine zugleich deaktivierte Einspeiseoption entfernt den davon getrennt geführten Einspeise-Istsensor.

**Quelle** R R1, R12

**Stand** B/R

**Prüfhinweis** [test_stale_realized_sensors_removed_when_gates_close](../../tests/ha/test_realized_surplus.py#L929), [test_early_feed_in_realized_sensor_gate_and_value](../../tests/ha/test_realized_surplus.py#L893)

**Anwendungsfälle** [UC-0058](#uc-0058)

**Primäre ADR** [ADR-089](#adr-089)

<a id="bm-bet-102"></a>
#### BM-BET-102 · Aktualisierung bei Zählermeldung

[Quelle](06-betrieb.md#bm-bet-102)

**Vertrag** Der Battery Manager muss neue Werte zugeordneter Energiezähler ereignisgesteuert in die Ist-Bilanz übernehmen.

**Abnahmekriterium** Meldet der Exportzähler einen neuen Stand bei gültigem Plan, aktualisiert der entprellte Messpfad die Ist-Bilanz ohne Neuplanung und erhält den Zeitbezug des Plans. Ein optional zugeordneter Lastzähler ist ebenfalls ein Aktualisierungsauslöser.

**Quelle** R R2, [Telemetrievertrag](../CURRENT_CONTRACTS.md#telemetrie-und-wirtschaftliche-neuplanung-ab-0551)

**Stand** B/R

**Prüfhinweis** [test_load_counter_report_alone_updates_ledger](../../tests/ha/test_realized_surplus.py#L1117) · [test_export_meter_updates_realized_energy_without_planning](../../tests/ha/test_fast_updates.py#L398)

**Anwendungsfälle** [UC-0058](#uc-0058)

**Primäre ADR** [ADR-089](#adr-089)

<a id="bm-bet-103"></a>
#### BM-BET-103 · Neue Ausgangsmessung nach Ausfall

[Quelle](06-betrieb.md#bm-bet-103)

**Vertrag** Die Ist-Bilanz muss bei einer im laufenden HA-Prozess gesetzten Ausfallmarkierung nach `unknown` oder `unavailable` den nächsten gültigen Zählerstand ohne Gutschrift als neuen Bezugsstand übernehmen.

**Abnahmekriterium** Die Energiedifferenz über die Meldelücke bleibt ungebucht. Eine weitere gültige, plausible Differenz erhöht die Summe wieder. Die Ausfallmarkierung ist flüchtig. Ist die erste Ablesung nach einem HA-Neustart bereits gültig, gilt für die Differenz zu einem wiederhergestellten Stand ohne Zeitstempel [BM-BET-104](#bm-bet-104).

**Quelle** R R3, R10

**Stand** B/R

**Prüfhinweis** [test_restart_during_unknown_gap_relearns_first_valid_report](../../tests/ha/test_realized_surplus.py#L1138) · [test_jump_filter_drops_implausible_negative_and_relearns](../../tests/ha/test_realized_surplus.py#L471) · Wird während der Lücke gespeichert, entfällt der alte Bezugsstand. Die erste gültige Meldung wird dann zur Basis.

**Anwendungsfälle** [UC-0058](#uc-0058)

**Primäre ADR** [ADR-087](#adr-087)

<a id="bm-bet-104"></a>
#### BM-BET-104 · Zählersprung ohne Zeitbezug

[Quelle](06-betrieb.md#bm-bet-104)

**Vertrag** Die Ist-Bilanz muss für die erste Differenz seit einem wiederhergestellten Stand ohne Zeitstempel die absolute Sprunggrenze von 2.000 Wh verwenden.

**Abnahmekriterium** Ein Neustart mit einer plausiblen Differenz unter der Grenze bucht diese Energie. Eine größere Differenz bleibt ungebucht und setzt den neuen Bezugsstand. Bei vorhandener Zeitmessung gilt wieder die leistungsbezogene Grenze für die laufende Ablesung.

**Quelle** R R4

**Stand** B/R

**Prüfhinweis** [test_restart_absolute_jump_limit_without_timestamp](../../tests/ha/test_realized_surplus.py#L1100)

**Anwendungsfälle** [UC-0058](#uc-0058)

**Primäre ADR** [ADR-087](#adr-087)

<a id="bm-bet-105"></a>
#### BM-BET-105 · Ersatz für unbekannte Zählereinheit

[Quelle](06-betrieb.md#bm-bet-105)

**Vertrag** Die Ist-Bilanz muss eine unbekannte Zählereinheit als kWh interpretieren und darüber je Entität einmal warnen.

**Abnahmekriterium** Zwei Abfragen derselben unbekannten Einheit verwenden den Faktor 1.000 Wh je Einheit und erzeugen eine Warnung.

**Quelle** R R4

**Stand** B/R

**Prüfhinweis** [test_unknown_energy_unit_falls_back_once_and_zero_curve_is_unscaled](../../tests/ha/test_coordinator.py#L2229)

**Anwendungsfälle** [UC-0058](#uc-0058)

**Primäre ADR** [ADR-087](#adr-087)

<a id="bm-bet-106"></a>
#### BM-BET-106 · Korrekturschuld über Abrechnungsgrenzen

[Quelle](06-betrieb.md#bm-bet-106)

**Vertrag** Die Ist-Bilanz muss eine noch offene Korrekturschuld bei lokaler Mitternacht und Neustart für die nächste Exportdifferenz erhalten.

**Abnahmekriterium** Die ersten neuen Exportdifferenzen begleichen zuerst den offenen Betrag, auch wenn die Tageswerte bereits neu begonnen haben. Erst ein übersteigender Betrag erhöht den Tagesverlust und den kumulierten Export.

**Quelle** R R5, R9, R10

**Stand** B/R

**Prüfhinweis** [test_external_debt_offsets_first_reports_after_local_midnight](../../tests/ha/test_realized_surplus.py#L1164) · [test_counter_unit_changes_retain_external_debt](../../tests/ha/test_realized_surplus.py#L1050)

**Anwendungsfälle** [UC-0058](#uc-0058)

**Primäre ADR** [ADR-088](#adr-088)

<a id="bm-bet-107"></a>
#### BM-BET-107 · Ist-Attribut der SOC-Prognose

[Quelle](06-betrieb.md#bm-bet-107)

**Vertrag** Der SOC-Prognosesensor muss die veröffentlichte Ist-Bilanz als identischen Block `realized` an die Oberfläche weiterreichen.

**Abnahmekriterium** Mit Zähler enthält der Block `date`, die Verlustwerte `lost_surplus_{realized,today,tomorrow}_kwh`, die Verhinderungswerte `prevented_export_{realized,today,tomorrow}_kwh` sowie `early_feed_in_realized_kwh` und `true_export_total_kwh`. Ohne Zähler fehlt der Schlüssel.

**Quelle** R R8, R13

**Stand** B/R

**Prüfhinweis** [test_realized_data_block_shape_and_composition](../../tests/ha/test_realized_surplus.py#L744), [test_soc_forecast_attribute_carries_realized_block](../../tests/ha/test_realized_surplus.py#L802), [test_soc_forecast_attribute_omits_realized_without_meter](../../tests/ha/test_realized_surplus.py#L816)

**Anwendungsfälle** [UC-0059](#uc-0059)

**Primäre ADR** [ADR-089](#adr-089)

<a id="bm-bet-108"></a>
#### BM-BET-108 · Laufzeitschätzung nach Neustart

[Quelle](06-betrieb.md#bm-bet-108)

**Vertrag** Die Ist-Bilanz muss bei Lasten ohne Energiezähler die bestehende Laufzeit beim ersten Einlesen nach Neustart als neuen Bezugsstand übernehmen.

**Abnahmekriterium** Vorher erfasste Laufzeit erscheint nach Neustart nicht erneut als Lastenergie. Neu beobachtete zusätzliche Laufzeit zählt mit der gelernten oder konfigurierten Planungsleistung. Geschätzte Lastenergie fließt nicht in die Korrektur des gemessenen Exports ein.

**Quelle** R R5, R6, R10

**Stand** B/R

**Prüfhinweis** [test_runtime_baseline_after_reload_excludes_old_run_from_export](../../tests/ha/test_realized_surplus.py#L1210)

**Anwendungsfälle** [UC-0058](#uc-0058)

**Primäre ADR** [ADR-088](#adr-088)

<a id="bm-bet-109"></a>
#### BM-BET-109 · Wiederaufnahme des Einspeiseintegrals

[Quelle](06-betrieb.md#bm-bet-109)

**Vertrag** Die Ist-Bilanz muss bei Neustart am selben lokalen Tag das gespeicherte Einspeiseintegral wiederverwenden.

**Abnahmekriterium** Für den gleichen Tag ist der bisherige Wert sofort verfügbar. Ausfallzeit schreibt keine zusätzliche Einspeiseenergie gut. Ein gespeichertes Integral des Vortags startet keinen neuen Tageswert.

**Quelle** R R7, R9, R10

**Stand** B/R

**Prüfhinweis** [test_first_boot_tick_does_not_integrate_downtime_after_active_write](../../tests/ha/test_realized_surplus.py#L1283)

**Anwendungsfälle** [UC-0059](#uc-0059)

**Primäre ADR** [ADR-089](#adr-089)

<a id="bm-bet-110"></a>
#### BM-BET-110 · Tageswerte als Energiesensoren

[Quelle](06-betrieb.md#bm-bet-110)

**Vertrag** Die Integration muss die sieben Tageswerte der Ist-Überschussrechnung als Energie-Sensoren in kWh mit Zustandsklasse `total` führen.

**Abnahmekriterium** Die sechs vom Exportzähler abhängigen Tageswerte und der separat freigegebene Einspeise-Istwert unterscheiden sich in ihrer Zustandsklasse vom fortlaufenden Exportzähler nach BM-BET-075.

**Quelle** R R1, R12

**Stand** B/R

**Prüfhinweis** [test_realized_sensors_exist_with_state_classes_and_values](../../tests/ha/test_realized_surplus.py#L833), [test_early_feed_in_realized_sensor_gate_and_value](../../tests/ha/test_realized_surplus.py#L893)

**Anwendungsfälle** [UC-0059](#uc-0059)

**Primäre ADR** [ADR-089](#adr-089)

<a id="bm-bet-111"></a>
#### BM-BET-111 · Messstand bei Planpublikation

[Quelle](06-betrieb.md#bm-bet-111)

**Vertrag** Die Integration muss bei Veröffentlichung eines neuen Plans die bis dahin eingegangenen Zählerwerte in die Ist-Bilanz einrechnen.

**Abnahmekriterium** Ein während der Berechnung erfasster Exportzuwachs bleibt erhalten. Eine neuere Ablesung vor der Publikation wird zusätzlich erfasst. Bereits verbuchte Differenzen werden nicht erneut gutgeschrieben.

**Quelle** R R11, [Telemetrievertrag](../CURRENT_CONTRACTS.md#telemetrie-und-wirtschaftliche-neuplanung-ab-0551)

**Stand** B/R

**Prüfhinweis** [test_finished_plan_accounts_meter_readings_at_publication](../../tests/ha/test_fast_updates.py#L412)

**Anwendungsfälle** [UC-0058](#uc-0058)

**Primäre ADR** [ADR-089](#adr-089)

<a id="bm-bet-078"></a>
#### BM-BET-078 · Sprachvarianten der Integration

[Quelle](06-betrieb.md#bm-bet-078)

**Vertrag** Die Integration muss die übersetzbaren HA-Konfigurationstexte, Zustands- und Fehlermeldungen mit denselben Schlüsseln und Einsetzfeldern in Englisch und Deutsch bereitstellen.

**Abnahmekriterium** Beim Vergleich der Sprachdateien fehlt in keiner Sprache ein Schlüssel oder Platzhalter.

**Quelle** SP R2

**Stand** B/R

**Prüfhinweis** [test_every_translation_and_placeholder_exists_in_both_languages](../../tests/ha/test_localization.py#L42)

**Anwendungsfälle** [UC-0050](#uc-0050)

**Primäre ADR** [ADR-074](#adr-074)

<a id="bm-bet-079"></a>
#### BM-BET-079 · Sprache des Tabellenexports

[Quelle](06-betrieb.md#bm-bet-079)

**Vertrag** Der Battery Manager muss für lesbare Exporttabellen die HA-Systemsprache verwenden.

**Abnahmekriterium** Derselbe Ergebniswert erscheint in der deutschen und englischen Tabelle unter der jeweiligen Spaltenbezeichnung.

**Quelle** SP R3

**Stand** B/R

**Prüfhinweis** [test_human_readable_exports_are_bilingual](../../tests/ha/test_localization.py#L166)

**Anwendungsfälle** [UC-0050](#uc-0050)

**Primäre ADR** [ADR-074](#adr-074)

<a id="bm-bet-080"></a>
#### BM-BET-080 · Eigener Kartentitel

[Quelle](06-betrieb.md#bm-bet-080)

**Vertrag** Die Karte muss einen vom Betreiber vorgegebenen Titel bei einem Sprachwechsel beibehalten.

**Abnahmekriterium** Ein benutzerdefinierter Titel erscheint in deutscher und englischer Oberfläche unverändert.

**Quelle** SP R5

**Stand** B/R

**Prüfhinweis** [cascade title, root details and every backend phase are bilingual](../../tests/frontend/cascade-card.test.mjs#L367)

**Anwendungsfälle** [UC-0050](#uc-0050)

**Primäre ADR** [ADR-074](#adr-074)

<a id="bm-bet-081"></a>
#### BM-BET-081 · Dateiname eines Downloads

[Quelle](06-betrieb.md#bm-bet-081)

**Vertrag** Der Downloadlink enthält eine eindeutige Kennung. Der private Zielpfad gehört nicht in die URL.

**Abnahmekriterium** Ein Dokument aus einem Unterordner mit Leerzeichen, Umlaut und Raute wird unter dem richtigen Dateinamen angeboten.

**Quelle** RH R14

**Stand** B/79

**Prüfhinweis** [test_download_bound_to_creator_and_independent_expiry](../../tests/ha/test_export_services.py#L347)

**Anwendungsfälle** [UC-0051](#uc-0051)

**Weitere Prüfungen** [GAP-0012](#gap-0012)

**Primäre ADR** [ADR-077](#adr-077)

<a id="bm-bet-082"></a>
#### BM-BET-082 · Sichtbare Archiv-Schreibfreigabe

[Quelle](06-betrieb.md#bm-bet-082)

**Vertrag** Die Diagnose muss den Zustand der Archiv-Schreibfreigabe in `operation_report.persistence_ready` ausweisen.

**Abnahmekriterium** Während der Wiederherstellung ist die Archivspeicherung gesperrt. Einrichtung und erste Planung können abschließen. Status und Messzeiten machen die Bereitstellung des Archivs sichtbar.

**Quelle** W 6

**Stand** B/R

**Prüfhinweis** [test_runtime_flush_writes_disk_while_archive_restore_is_blocked](../../tests/ha/test_operation_recorder.py#L419) · [test_entry_setup_and_first_plan_complete_during_archive_restore](../../tests/ha/test_archive_startup.py#L31) · [test_exit_during_archive_read_preserves_existing_archive](../../tests/ha/test_archive_startup.py#L475)

**Anwendungsfälle** [UC-0055](#uc-0055)

**Primäre ADR** [ADR-082](#adr-082)

<a id="bm-bet-083"></a>
#### BM-BET-083 · Getrennte Persistenz

[Quelle](06-betrieb.md#bm-bet-083)

**Vertrag** Die Integration muss kleine Laufzeitdaten auch während der Schreibsperre des Betriebsarchivs unabhängig sichern können.

**Abnahmekriterium** Ein Flush sichert fällige Laufzeitdaten trotz blockierter Archivwiederherstellung. Frühe Befehle und ihre Ergebnisse bleiben bei erfolgreicher Übernahme eindeutig zugeordnet.

**Quelle** W 5

**Stand** B/R

**Prüfhinweis** [test_runtime_flush_writes_disk_while_archive_restore_is_blocked](../../tests/ha/test_operation_recorder.py#L419) · [test_early_command_and_plan_survive_archive_adoption](../../tests/ha/test_archive_startup.py#L218) · [test_reload_waits_for_outstanding_backup_removal](../../tests/ha/test_archive_startup.py#L560)

**Anwendungsfälle** [UC-0055](#uc-0055)

**Primäre ADR** [ADR-082](#adr-082)

<a id="bm-bet-084"></a>
#### BM-BET-084 · Cursor in einer Lücke

[Quelle](06-betrieb.md#bm-bet-084)

**Vertrag** Die ausführliche Verbrauchskarte muss bei einer ausgewählten Zeit in einer Lücke das Fehlen eines zugehörigen Slotwerts anzeigen.

**Abnahmekriterium** 10:45 liegt im Intervall 10–11; ohne dieses Intervall erscheint kein Wert aus dem Nachbarslot.

**Quelle** D

**Stand** B/R

**Prüfhinweis** [consumption hover selects the containing interval and exposes gaps](../../tests/browser/review-regressions.spec.mjs#L498)

**Anwendungsfälle** [UC-0049](#uc-0049)

**Primäre ADR** [ADR-073](#adr-073)

<a id="bm-bet-085"></a>
#### BM-BET-085 · Teilintervall am Horizont

[Quelle](06-betrieb.md#bm-bet-085)

**Vertrag** Die ausführliche Verbrauchskarte muss die dargestellte Energiemenge an der gewählten Horizontgrenze beschneiden.

**Abnahmekriterium** Ein Punkt genau am Ende fügt der Energiesumme keine weitere Stunde hinzu.

**Quelle** RH R11

**Stand** B/R

**Prüfhinweis** [consumption horizon clips boundary and partial slots without adding an hour](../../tests/frontend/cascade-card.test.mjs#L481)

**Anwendungsfälle** [UC-0049](#uc-0049)

**Primäre ADR** [ADR-073](#adr-073)

<a id="bm-bet-086"></a>
#### BM-BET-086 · Eintragsspezifischer Abruf

[Quelle](06-betrieb.md#bm-bet-086)

**Vertrag** Die Haushaltsgerätekarte muss eine verspätete Antwort aus einer älteren Abfragegeneration verwerfen.

**Abnahmekriterium** Nach Wechsel von A nach B und zurück zu A bleibt die erste A-Antwort wirkungslos.

**Quelle** D

**Stand** B/R

**Prüfhinweis** [appliance card rejects the first entry response after switching A to B to A](../../tests/browser/dashboard.spec.mjs#L121) · [appliances editor ignores a delayed response after returning to a previously selected entry](../../tests/browser/appliances.spec.mjs#L230)

**Anwendungsfälle** [UC-0050](#uc-0050)

**Primäre ADR** [ADR-068](#adr-068)

<a id="bm-bet-087"></a>
#### BM-BET-087 · Replay-Datenformat

[Quelle](06-betrieb.md#bm-bet-087)

**Vertrag** Das Plan-Replay muss nicht unterstützte oder nicht zulässige Datentypen in einer Aufzeichnung zurückweisen.

**Abnahmekriterium** Eine Aufzeichnung mit nicht zugelassenem Typ ergibt keinen Plan. Ein früher Plan bleibt beim Archivstart in beiden Richtungen eines Uhrkontext-Wechsels reproduzierbar. Ein bloßes Datum in einem Zeitstempelfeld wird weiterhin zurückgewiesen.

**Quelle** P, [F-080 A · Replay-Zeittypen](../F-080.md#nachtrag-a--replay-zeittypen-beim-archivstart)

**Stand** B/R

**Prüfhinweis** [test_schema_preserves_date_keys_and_rejects_executable_or_invalid_types](../../tests/core/test_replay.py#L36) · [test_archive_adoption_replays_early_plan_across_clock_contexts](../../tests/ha/test_archive_startup.py#L661) · [test_timestamp_requires_time_of_day](../../tests/core/test_replay.py#L193)

**Anwendungsfälle** [UC-0056](#uc-0056)

**Primäre ADR** [ADR-085](#adr-085)

**Ergänzende ADR** [ADR-098](#adr-098)

<a id="bm-bet-088"></a>
#### BM-BET-088 · Tagesrekonstruktion

[Quelle](06-betrieb.md#bm-bet-088)

**Vertrag** Die lokale Betriebsauswertung muss Tagesberichte aus einem gespeicherten Archiv wiederherstellen können.

**Abnahmekriterium** Ein veränderter gespeicherter Tagesbericht wird beim Offline-Abgleich erkannt.

**Quelle** O 8

**Stand** B/R

**Prüfhinweis** [test_offline_operation_cli_replays_compares_and_detects_changed_reports](../../tests/ha/test_operation_history.py#L361) · [test_legacy_grid_replay_preserves_exact_values_after_followup](../../tests/ha/test_operation_history.py#L608)

**Anwendungsfälle** [UC-0056](#uc-0056)

**Primäre ADR** [ADR-085](#adr-085)

<a id="bm-bet-099"></a>
#### BM-BET-099 · Abschaltung nach Topologieänderung

[Quelle](06-betrieb.md#bm-bet-099)

**Vertrag** Der Kaskadencontroller muss die letzte vollständige Aktorzuordnung zur späteren Abschaltung sichern, bevor er die Kaskade ausführt.

**Abnahmekriterium** Nach Entfernen eines Mitglieds, der Endlast oder der Kaskade werden noch geführte alte Aktoren nach einem Neustart geordnet abgeschaltet.

**Quelle** RH R8

**Stand** B/R

**Prüfhinweis** [test_removed_topology_stops_persisted_actors_after_reload](../../tests/ha/test_cascade_manager.py#L4373), [test_missing_legacy_terminal_still_stops_surviving_output](../../tests/ha/test_cascade_manager.py#L4400)

**Anwendungsfälle** [UC-0060](#uc-0060)

**Primäre ADR** [ADR-063](#adr-063)

<a id="bm-bet-100"></a>
#### BM-BET-100 · Ausstehende Altaktor-Abschaltung

[Quelle](06-betrieb.md#bm-bet-100)

**Vertrag** Der Kaskadencontroller muss die alte Zuordnung und den Besitz bei fehlgeschlagener Abschaltung für die nächste Prüfung erhalten.

**Abnahmekriterium** Ein weiterhin eingeschalteter alter Endlastaktor gehört bis zum erfolgreichen Stopp zur bisherigen Kaskade. Nach bestätigter Abschaltung bleibt ihre ungültige Automatik deaktiviert und bereits abgeschaltete Aktoren erhalten keinen weiteren Auftrag.

**Quelle** RH R8

**Stand** B/R

**Prüfhinweis** [test_failed_topology_cleanup_retains_old_actor_ownership_for_retry](../../tests/ha/test_cascade_manager.py#L4527)

**Anwendungsfälle** [UC-0060](#uc-0060)

**Primäre ADR** [ADR-063](#adr-063)

<a id="bm-presence-01"></a>
#### BM-PRESENCE-01 · Anwesenheit und Urlaub

[Quelle](06-betrieb.md#bm-presence-01)

**Vertrag** Die optionale Erkennung arbeitet ausgeschaltet, beobachtend oder automatisch mit Türkontakt, vier disjunkten Melderstufen und einstellbaren Fristen.

**Abnahmekriterium** Mindestens ein hoher oder normaler Melder ist erforderlich. Doppelzuordnungen verhindern die Speicherung. Abschalten entfernt nur die vier Diagnosen.

**Quelle** [Anwesenheit](../F-PRESENCE.md)

**Stand** B/79

**Prüfhinweis** [test_presence_options_defaults_and_flat_persistence](../../tests/ha/test_presence_options.py#L36) · [test_all_invalid_sections_are_expanded_and_keep_edits](../../tests/ha/test_presence_options.py#L112) · [test_presence_registry_cycle_only_removes_diagnostics](../../tests/ha/test_presence.py#L925) · [test_presence_options_reject_failed_contract](../../tests/ha/test_presence_options.py#L79)

**Anwendungsfälle** [UC-0061](#uc-0061)

**Primäre ADR** [ADR-090](#adr-090)

<a id="bm-presence-02"></a>
#### BM-PRESENCE-02 · Evidenz und Haustiere

[Quelle](06-betrieb.md#bm-presence-02)

**Vertrag** Hohe Präsenz zählt sofort. Ohne weitere Evidenz wirkt normale Präsenz erst nach mehr als 180 s, niedrige ab 600 s. Unterstützende Melder entscheiden nie allein.

**Abnahmekriterium** Auch wiederholte oder dauerhafte Tierbewegung unterbricht einen Urlaub nicht. Verlorene entscheidende Quellen beweisen keine Abreise.

**Quelle** [Anwesenheit](../F-PRESENCE.md)

**Stand** B/79

**Prüfhinweis** [test_thresholds_sleep_and_corroboration](../../tests/ha/test_presence.py#L94) · [test_december_replay](../../tests/ha/test_presence.py#L68) · [test_gaps_and_restart_do_not_create_departure](../../tests/ha/test_presence.py#L127)

**Anwendungsfälle** [UC-0061](#uc-0061)

**Primäre ADR** [ADR-090](#adr-090)

<a id="bm-presence-03"></a>
#### BM-PRESENCE-03 · Abreise und Rückkehr

[Quelle](06-betrieb.md#bm-presence-03)

**Vertrag** Ein geschlossener Türzyklus und 15 Minuten bestätigter Leerstand begründen Abwesenheit. Nach zwölf Stunden ist Urlaub möglich. Eintritt und Melder werden bis fünf Sekunden vor oder nach Öffnung verbunden.

**Abnahmekriterium** Bei längerer Verzögerung genügt kein Einzelimpuls. Ohne neuen Türzyklus entsteht beim Schlafen keine Abreise.

**Quelle** [Anwesenheit](../F-PRESENCE.md)

**Stand** B/79

**Prüfhinweis** [test_entry_order_counts_the_first_door_as_entry](../../tests/ha/test_presence.py#L878) · [test_door_lead_requires_prompt_evidence](../../tests/ha/test_presence.py#L954) · [test_short_high_impulse_can_precede_entry_but_not_prove_return_alone](../../tests/ha/test_presence.py#L913)

**Anwendungsfälle** [UC-0061](#uc-0061)

**Primäre ADR** [ADR-090](#adr-090)

<a id="bm-presence-04"></a>
#### BM-PRESENCE-04 · Besuchsfrist

[Quelle](06-betrieb.md#bm-presence-04)

**Vertrag** Bis zum vollständigen Leerstand gilt eine gemeinsame Frist ab dem ersten Besuch. Ein rechtzeitiger Ausgang darf nach Fristablauf bestätigt werden.

**Abnahmekriterium** Ausgang nach genau 30 Minuten erhält bei anschließendem Leerstand den Urlaub. Längere bestätigte Anwesenheit beendet einen automatisch gesteuerten Urlaub.

**Quelle** [Anwesenheit](../F-PRESENCE.md)

**Stand** B/79

**Prüfhinweis** [test_visit_deadline_and_sensor_tail](../../tests/ha/test_presence.py#L114) · [test_followup_visit_starts_fresh_only_after_confirmed_quiet](../../tests/ha/test_presence.py#L895)

**Anwendungsfälle** [UC-0061](#uc-0061)

**Primäre ADR** [ADR-090](#adr-090)

<a id="bm-presence-05"></a>
#### BM-PRESENCE-05 · Schalthoheit und Beobachtung

[Quelle](06-betrieb.md#bm-presence-05)

**Vertrag** Manuelle Wahl und bestätigte Zeitpunkte bleiben über Reload erhalten. Beobachten schaltet und trainiert nicht und endet erst mit einer expliziten Betriebswahl.

**Abnahmekriterium** Manuelles AUS schützt dieselbe Reise. Die nächste Reise kann wieder automatisch beginnen. Manuelles EIN bleibt bestehen.

**Quelle** [Anwesenheit](../F-PRESENCE.md)

**Stand** B/79

**Prüfhinweis** [test_manual_off_persists_until_a_new_trip](../../tests/ha/test_presence.py#L756) · [test_runtime_switch_and_diagnostics](../../tests/ha/test_presence.py#L473) · [test_manual_vacation_survives_reload_without_presence_model](../../tests/ha/test_presence.py#L836) · [test_outage_and_observation_do_not_create_training_time](../../tests/ha/test_presence.py#L604) · [test_broken_profile_keeps_manual_choice_and_consumed_handover](../../tests/ha/test_presence.py#L1018) · [test_legacy_energy_recovery_without_p80_preserves_manual_choice](../../tests/ha/test_learning_evidence.py#L284)

**Anwendungsfälle** [UC-0061](#uc-0061)

**Primäre ADR** [ADR-091](#adr-091)

<a id="bm-presence-06"></a>
#### BM-PRESENCE-06 · Verbrauch und Korrektur

[Quelle](06-betrieb.md#bm-presence-06)

**Vertrag** Kurze Abwesenheiten werden separat verglichen. Urlaub zählt rückwirkend ab Abreise. Nur nachweisbar rekonstruierbare historische Korrekturen dürfen zurückgenommen werden.

**Abnahmekriterium** Eine Stunde zählt pro Profil nur einmal. Die Tagesklassifikation benötigt zwölf verstrichene Stunden. Unbetroffene und später gelernte Werte bleiben erhalten.

**Quelle** [Anwesenheit](../F-PRESENCE.md)

**Stand** B/79

**Prüfhinweis** [test_vacation_union_at_elapsed_12_hours_on_dst_days](../../tests/ha/test_presence_history.py#L50) · [test_manual_correction_only_changes_contributing_hours_and_can_be_reversed](../../tests/ha/test_presence_history.py#L355) · [test_reverting_later_correction_restores_post_learning_estimates](../../tests/ha/test_presence_history.py#L469) · [test_manual_vacation_excludes_short_absence_overlap](../../tests/ha/test_presence_history.py#L427)

**Anwendungsfälle** [UC-0061](#uc-0061)

**Primäre ADR** [ADR-092](#adr-092)

<a id="bm-presence-07"></a>
#### BM-PRESENCE-07 · Diagnose und Aktualisierung

[Quelle](06-betrieb.md#bm-presence-07)

**Vertrag** Zustand, Grund, Beginn, Dauer, Melderbeiträge, Profil, manuelle Sperre und nächste Entscheidungsfrist sind auch bei Planfehlern erkennbar.

**Abnahmekriterium** Ein Melderwechsel aktualisiert die betroffenen Diagnosen. Der Lernstand wird innerhalb einer Ereignisfolge nur einmal gemeinsam gesichert.

**Quelle** [Anwesenheit](../F-PRESENCE.md)

**Stand** B/79

**Prüfhinweis** [test_reasons_and_deadlines_use_current_evidence](../../tests/ha/test_presence.py#L966) · [test_live_presence_link_survives_plan_failure](../../tests/ha/test_presence.py#L730) · [test_presence_burst_copies_no_learning_history](../../tests/ha/test_presence_performance.py#L15) · [consumption presence follows entry assignment changes without a new sensor sample](../../tests/browser/quality.spec.mjs#L1069)

**Anwendungsfälle** [UC-0061](#uc-0061)

**Primäre ADR** [ADR-090](#adr-090)

<a id="bm-bet-120"></a>
#### BM-BET-120 · Erreichbarer Planungszustand

[Quelle](06-betrieb.md#bm-bet-120)

**Vertrag** Ein eigenständiger Diagnosesensor muss bei unverfügbarer SOC-Prognose den Zustand, Eingabe, Grund und Phase der letzten Verwerfung, die maßgeblichen Zeitpunkte und die Erholung angeben.

**Abnahmekriterium** Die numerische Entität meldet beim Verwerfen unverfügbar und behält den Link zur Diagnose. Bei einer gültigen Folgeplanung werden Dauer und Erholungszeit nachvollziehbar.

**Quelle** [F-080 A](../F-080.md#a--spezifikation-für-stabilität-und-leistung)

**Stand** B/80

**Prüfhinweis** [test_real_refresh_rejects_stale_input_and_immediately_recovers](../../tests/ha/test_plan_health.py#L111) · [test_second_discard_stops_and_independent_entity_remains_available](../../tests/ha/test_plan_health.py#L208) · [test_startup_waiting_becomes_valid_on_first_soc_report](../../tests/ha/test_plan_health.py#L982)

**Anwendungsfälle** [UC-0057](#uc-0057)

**Weitere Prüfungen** [GAP-0010](#gap-0010)

**Primäre ADR** [ADR-072](#adr-072)

<a id="bm-bet-121"></a>
#### BM-BET-121 · Archivübernahme neben dem ersten Plan

[Quelle](06-betrieb.md#bm-bet-121)

**Vertrag** Archivzugriff und Validierung dürfen Einrichtung und erste gültige Planung nicht verzögern. Früh aufgezeichnete Ereignisse und Planverweise müssen nach der Übernahme erhalten bleiben.

**Abnahmekriterium** Ein blockierter Lese- oder Prüfauftrag lässt den ersten regulären Plan zu. Frühzeitige Schreibversuche bleiben gesperrt. Frühe Befehle und Pläne erscheinen nach Übernahme im Journal.

**Quelle** [F-080 A](../F-080.md#a--spezifikation-für-stabilität-und-leistung)

**Stand** B/80

**Prüfhinweis** [test_entry_setup_and_first_plan_complete_during_archive_restore](../../tests/ha/test_archive_startup.py#L31) · [test_save_before_restore_keeps_archive_then_appends_after_adoption](../../tests/ha/test_archive_startup.py#L136) · [test_early_command_and_plan_survive_archive_adoption](../../tests/ha/test_archive_startup.py#L218)

**Anwendungsfälle** [UC-0055](#uc-0055)

**Primäre ADR** [ADR-082](#adr-082)

<a id="bm-bet-122"></a>
#### BM-BET-122 · Schreibsperre bei verweigertem Archivzugriff

[Quelle](06-betrieb.md#bm-bet-122)

**Vertrag** Ein verweigerter Zugriff auf Manifest, Chunk oder Legacy-Sicherung muss die Schreibfreigabe für diese Wiederherstellung verhindern.

**Abnahmekriterium** Der Recorder meldet fehlgeschlagene Wiederherstellung. Sobald der Lesezugriff wieder möglich ist, verändern planmäßige Speicherung und Entladen die vorhandenen Dateien in diesem Lauf weiterhin nicht.

**Quelle** [F-080 A · Archivprüfung](../F-080.md#a--ergänzung-nach-archivprüfung)

**Stand** B/80

**Prüfhinweis** [test_archive_access_error_keeps_recorder_read_only_after_access_returns](../../tests/ha/test_archive_storage.py#L564) · [test_failed_restore_keeps_durable_archive](../../tests/ha/test_archive_startup.py#L199)

**Anwendungsfälle** [UC-0055](#uc-0055)

**Primäre ADR** [ADR-082](#adr-082)

<a id="bm-bet-123"></a>
#### BM-BET-123 · Intakte Nachbarchunks und echte Dateigrößen

[Quelle](06-betrieb.md#bm-bet-123)

**Vertrag** Beim Laden und nachfolgenden Schreiben muss der BM bestätigte Bytezahlen für die Aufbewahrung verwenden. Ein fehlerhafter Chunk darf intakte Nachbarn, deren Kennungen oder Tagesberichte nicht verdrängen.

**Abnahmekriterium** Falsche Größen lösen keine Verdrängung aus. Ein beschädigter Chunk wird einmal als verworfen gezählt. Der gültige Nachbar bleibt auch bei abgebrochenem Folge-Commit lesbar.

**Quelle** [F-080 A · Archivprüfung](../F-080.md#a--ergänzung-nach-archivprüfung)

**Stand** B/80

**Prüfhinweis** [test_claimed_chunk_bytes_cannot_evict_valid_history_on_next_commit](../../tests/ha/test_archive_storage.py#L609) · [test_chunk_validation_keeps_only_the_intact_neighbor](../../tests/ha/test_archive_storage.py#L640) · [test_bad_chunk_name_does_not_unprotect_later_references](../../tests/ha/test_archive_storage.py#L680)

**Anwendungsfälle** [UC-0054](#uc-0054)

**Primäre ADR** [ADR-083](#adr-083)

<a id="bm-bet-124"></a>
#### BM-BET-124 · Integrität beim Archiv-Replay

[Quelle](06-betrieb.md#bm-bet-124)

**Vertrag** Eine bereits dekodierte Planaufzeichnung darf nur für dieselben nachweislich geprüften Blob-Inhalte die Wiederholungsprüfung einsparen. Fremde, manipulierte und migrierte Aufzeichnungen werden vollständig geprüft.

**Abnahmekriterium** Mutierter oder künstlich konstruierter Prüfnachweis und falsche Legacy-Hashes scheitern. Die unveränderte Dekodierung erhält den exakten Planverweis.

**Quelle** [F-080 A · Archivprüfung](../F-080.md#a--ergänzung-nach-archivprüfung)

**Stand** B/80

**Prüfhinweis** [test_only_exact_decoded_plan_blobs_reuse_checksum](../../tests/ha/test_archive_storage.py#L457) · [test_forged_decoded_plans_must_pass_external_checksum_verification](../../tests/ha/test_archive_storage.py#L707) · [test_migration_backup_cannot_claim_plan_verification](../../tests/ha/test_archive_storage.py#L503)

**Anwendungsfälle** [UC-0063](#uc-0063)

**Primäre ADR** [ADR-083](#adr-083)

<a id="bm-bet-125"></a>
#### BM-BET-125 · Messphasen der Archivübernahme

[Quelle](06-betrieb.md#bm-bet-125)

**Vertrag** Die Archivdiagnose muss Warteschlange, I/O, Dekodierung, Rekonstruktion, Verifikation und Thread-CPU getrennt ausweisen.

**Abnahmekriterium** Virtuelle Uhren ordnen Executor-Wartezeit, Dateizugriff und Codec-Arbeit ihrer Messphase zu. Fehlende Validierungsdauer bleibt unbekannt. Spätere Speicherfehler zählen separat und ein Fehler nach bestätigtem Commit wird einmal erfasst. Alte Summen ohne Bezugsgröße bleiben unbekannt. Ein gemessener Nullwert bleibt sichtbar.

**Quelle** [F-080 A](../F-080.md#a--spezifikation-für-stabilität-und-leistung)

**Stand** B/80

**Prüfhinweis** [test_restore_separates_executor_queue_cpu_and_io](../../tests/ha/test_archive_storage.py#L548) · [test_chunk_measurements_attribute_cost_to_correct_phase](../../tests/ha/test_archive_storage.py#L519) · [test_archive_validation_and_write_failure_have_separate_denominators](../../tests/ha/test_operating_quality.py#L1031) · [test_real_post_commit_archive_error_is_counted_once](../../tests/ha/test_operating_quality.py#L1060) · [test_old_archive_validation_totals_without_a_sample_count_stay_unknown](../../tests/ha/test_quality_window.py#L388) · [test_missing_validation_duration_is_unknown_but_measured_zero_is_preserved](../../tests/ha/test_quality_window.py#L398)

**Anwendungsfälle** [UC-0063](#uc-0063)

**Primäre ADR** [ADR-082](#adr-082)

<a id="bm-presence-08"></a>
#### BM-PRESENCE-08 · Vormerkung schützt manuellen Urlaub

[Quelle](06-betrieb.md#bm-presence-08)

**Vertrag** Ein Wechsel in den Automatikmodus allein lässt eine aktive manuelle Urlaubswahl geschützt. Eine explizite Vormerkung an den gültigen Türkontakt wartet über Reload auf eine beobachtete Geschlossen-zu-offen-Flanke.

**Abnahmekriterium** Bereits offene, unbekannte, nicht verfügbare oder angenommene oder wiederhergestellte Werte lösen die Vormerkung nicht aus. Automatische Hoheit beginnt einmalig mit der tatsächlichen Flanke bei weiter wirksamem Urlaubsprofil.

**Quelle** [F-080 B](../F-080.md#b--spezifikation-für-urlaub-und-lernen)

**Stand** B/80

**Prüfhinweis** [test_handover_options_preserve_manual_vacation_until_observed_edge](../../tests/ha/test_presence.py#L215) · [test_handover_arm_requires_automatic_mode](../../tests/ha/test_presence.py#L459) · [test_broken_profile_keeps_manual_choice_and_consumed_handover](../../tests/ha/test_presence.py#L1018) · [test_damaged_handover_cannot_rearm_same_command_after_reload](../../tests/ha/test_presence.py#L1045)

**Anwendungsfälle** [UC-0062](#uc-0062)

**Weitere Prüfungen** [GAP-0010](#gap-0010)

**Primäre ADR** [ADR-091](#adr-091)

<a id="bm-presence-09"></a>
#### BM-PRESENCE-09 · Widerruf und manuelle Neubewertung

[Quelle](06-betrieb.md#bm-presence-09)

**Vertrag** Der Benutzer muss eine Vormerkung widerrufen können. Bedienung des Urlaubsschalters, auch erneutes EIN, sowie Wechsel des Türkontakts oder Verlassen des Automatikmodus beenden eine offene Vormerkung.

**Abnahmekriterium** Widerrufene oder verbrauchte Aufträge laufen nach Reload und neuer Türöffnung nicht wieder an. Ein manueller Eingriff nach bereits erfolgter Übergabe übernimmt die Hoheit.

**Quelle** [F-080 B](../F-080.md#b--spezifikation-für-urlaub-und-lernen)

**Stand** B/80

**Prüfhinweis** [test_handover_can_be_revoked_and_does_not_rearm](../../tests/ha/test_presence.py#L424) · [test_damaged_handover_cannot_rearm_same_command_after_reload](../../tests/ha/test_presence.py#L1045)

**Anwendungsfälle** [UC-0062](#uc-0062)

**Primäre ADR** [ADR-091](#adr-091)

<a id="bm-presence-10"></a>
#### BM-PRESENCE-10 · Besuch und Lernzeit nach Übergabe

[Quelle](06-betrieb.md#bm-presence-10)

**Vertrag** Die Auswertung muss die erste Türöffnung für das Besuchsmodell verwenden, mit regulärer Evidenz bis fünf Sekunden davor oder danach. Dieselbe bestätigte Urlaubszeit zählt beim Lernen einmal.

**Abnahmekriterium** Ein rechtzeitiger Ausgang einschließlich Fristende hält bei bestätigtem Leerstand das Urlaubsprofil. Längere bestätigte Rückkehr beendet es. Ein älterer Einzelimpuls zählt nicht, automatische und manuelle Profilzeiten werden vereinigt.

**Quelle** [F-080 B](../F-080.md#b--spezifikation-für-urlaub-und-lernen)

**Stand** B/80

**Prüfhinweis** [test_handover_counts_entry_and_inclusive_visit_limit](../../tests/ha/test_presence.py#L349) · [test_handover_door_does_not_pair_with_stale_activity](../../tests/ha/test_presence.py#L396) · [test_manual_vacation_excludes_short_absence_overlap](../../tests/ha/test_presence_history.py#L427)

**Anwendungsfälle** [UC-0062](#uc-0062)

**Primäre ADR** [ADR-092](#adr-092)

<a id="bm-bet-126"></a>
#### BM-BET-126 · UTC-Beobachtungsfenster

[Quelle](06-betrieb.md#bm-bet-126)

**Vertrag** Betriebsqualität muss die letzten 24, 72 und 168 verstrichenen Stunden auf Minutenbasis auswerten. Fehlende Messzeiten und unbelegte Quoten bleiben unbekannt.

**Abnahmekriterium** Beide Herbststunden zählen getrennt. Der linke Rand bleibt offen und die begonnene Minute ist enthalten. Acht Tage mit nachgereichten Minuten bleiben nach Reload lesbar. Ein Uhrzeitrücksprung oder Neustart erzeugt keine doppelt gezählte Beobachtungszeit. Widersprüchliche Minutensummen verändern keine wieder ladbare Beobachtung.

**Quelle** [F-080 C](../F-080.md#c--spezifikation-für-betriebsqualität-und-karten)

**Stand** B/80

**Prüfhinweis** [test_rolling_window_counts_both_dst_folds_and_excludes_the_left_edge](../../tests/ha/test_quality_window.py#L17) · [test_rolling_ratios_use_sample_counts_and_observation_seconds](../../tests/ha/test_quality_window.py#L115) · [test_unload_retains_only_aggregates_and_restart_does_not_fill_its_gap](../../tests/ha/test_operating_quality.py#L522) · [test_late_minute_order_keeps_eight_days_of_observations_reloadable](../../tests/ha/test_quality_window.py#L303) · [test_backward_clock_and_reload_never_count_observed_seconds_twice](../../tests/ha/test_quality_window.py#L328) · [test_invalid_live_totals_cannot_change_a_reloadable_minute](../../tests/ha/test_quality_window.py#L412)

**Anwendungsfälle** [UC-0064](#uc-0064)

**Weitere Prüfungen** [GAP-0010](#gap-0010)

**Primäre ADR** [ADR-093](#adr-093)

<a id="bm-bet-127"></a>
#### BM-BET-127 · Abweichung zu vorher veröffentlichten Prognosen

[Quelle](06-betrieb.md#bm-bet-127)

**Vertrag** SOC-, AC-Verbrauchs- und Netzbezugsfehler müssen sich auf zuvor veröffentlichte Prognosen beziehen. Messabdeckung, gerichtete Abweichung und ihr absoluter Betrag sind getrennt zu bestimmen.

**Abnahmekriterium** Die Frischegrenze beendet die Zuordnung. Gleichzeitige Publikation überschreibt keine vorherige Messung, unveröffentlichte Kandidaten verändern die Referenz nicht. Ein qualifizierter SOC-Wendepunkt verändert die SOC-Interpolation und lässt die Leistungsintervalle unverändert.

**Quelle** [F-080 C](../F-080.md#c--spezifikation-für-betriebsqualität-und-karten)

**Stand** B/80

**Prüfhinweis** [test_real_plan_meter_reports_and_outage_keep_their_own_clock](../../tests/ha/test_operating_quality.py#L112) · [test_same_instant_publication_keeps_the_meter_and_does_not_rewrite_old_energy](../../tests/ha/test_quality_window.py#L254) · [test_power_coverage_ends_at_freshness_or_last_forecast_boundary](../../tests/ha/test_quality_window.py#L233) · [test_soc_reports_are_compared_once_and_must_follow_current_publication](../../tests/ha/test_quality_window.py#L214) · [test_qualified_soc_turn_changes_soc_only_preserving_power_slot_alignment](../../tests/ha/test_quality_window.py#L428) · [test_soc_diagnostic_uses_same_qualified_turn_as_forecast_sensor](../../tests/ha/test_operating_quality.py#L1090)

**Anwendungsfälle** [UC-0064](#uc-0064)

**Weitere Prüfungen** [GAP-0008](#gap-0008)

**Primäre ADR** [ADR-093](#adr-093)

<a id="bm-bet-128"></a>
#### BM-BET-128 · Getrennte Betriebsereignisse

[Quelle](06-betrieb.md#bm-bet-128)

**Vertrag** Die Qualitätserfassung muss Schaltanforderung, Dienstergebnis, beobachtete Rückmeldung sowie aus dem Archiv tatsächlich entfernte Ereignisse getrennt zählen.

**Abnahmekriterium** Ein Dienstfehler erhöht seinen eigenen Zähler. Eine beobachtete Rückmeldung zählt separat. Das Entfernen von Archivzeilen verändert den Qualitätszähler um genau deren Zahl. Bereits vor Abschluss des Ladevorgangs erfasste Aufträge bleiben zusammen mit der bisherigen Historie genau einmal erhalten.

**Quelle** [F-080 C](../F-080.md#c--spezifikation-für-betriebsqualität-und-karten)

**Stand** B/80

**Prüfhinweis** [test_switch_request_service_result_and_physical_feedback_are_distinct](../../tests/ha/test_operating_quality.py#L483) · [test_unload_retains_only_aggregates_and_restart_does_not_fill_its_gap](../../tests/ha/test_operating_quality.py#L522) · [test_switch_counts_before_and_during_quality_store_load](../../tests/ha/test_operating_quality.py#L576) · [test_adopting_restored_history_preserves_independent_startup_counters](../../tests/ha/test_quality_window.py#L345) · [test_stop_during_quality_store_load](../../tests/ha/test_operating_quality.py#L710) · [test_quality_shutdown_confirms_final_write](../../tests/ha/test_operating_quality.py#L827)

**Anwendungsfälle** [UC-0064](#uc-0064)

**Weitere Prüfungen** [GAP-0010](#gap-0010)

**Primäre ADR** [ADR-093](#adr-093)

<a id="bm-bet-129"></a>
#### BM-BET-129 · Ausfallisolierung und Datenminimierung

[Quelle](06-betrieb.md#bm-bet-129)

**Vertrag** Die passive Qualitätsmessung muss ihre verdichteten Zähler getrennt vom Betriebsarchiv halten. Kaputte oder fehlende Qualitätsdaten dürfen Planung und Schutz nicht blockieren.

**Abnahmekriterium** Die Qualität bleibt beim Plan- oder Archivfehler separat erreichbar. Beim Reload bleiben Zähler ohne persönliche Ereignislisten erhalten, eine kaputte Qualitätsablage sperrt die Planung nicht.

**Quelle** [F-080 C](../F-080.md#c--spezifikation-für-betriebsqualität-und-karten)

**Stand** B/80

**Prüfhinweis** [test_corrupt_storage_leaves_the_controller_and_diagnostics_available](../../tests/ha/test_operating_quality.py#L684) · [test_unload_retains_only_aggregates_and_restart_does_not_fill_its_gap](../../tests/ha/test_operating_quality.py#L522) · [test_archive_failure_is_reported_without_discarding_operating_quality](../../tests/ha/test_operating_quality.py#L897)

**Anwendungsfälle** [UC-0064](#uc-0064)

**Weitere Prüfungen** [GAP-0007](#gap-0007), [GAP-0010](#gap-0010)

**Primäre ADR** [ADR-093](#adr-093)

<a id="bm-bet-130"></a>
#### BM-BET-130 · Versorgungs- und Lernabdeckung

[Quelle](06-betrieb.md#bm-bet-130)

**Vertrag** Qualitätsdiagnosen müssen den Anteil der Publikationen mit gültigen Messrollen bzw. bestätigter 48-V-Rückmeldung von Schätzleistung und simuliertem DC-Defizit trennen. Profilabweichung wird nur aus abgeschlossenen und zuvor veröffentlichten Paaren gebildet.

**Abnahmekriterium** Eine Teilstunde liefert eine auf ihren tatsächlichen Zeitraum bezogene geschätzte Leistung. Bei fehlendem Vergleich bleibt der Profilfehler leer. Passend veröffentlichte Vergleiche über die Herbstumstellung ergeben die unabhängig berechnete Abdeckung. Der Live-Messstatus altert auch ohne Neuplanung.

**Quelle** [F-080 C](../F-080.md#c--spezifikation-für-betriebsqualität-und-karten)

**Stand** B/80

**Prüfhinweis** [test_supply_summary_weights_only_published_validity_and_partial_estimate](../../tests/ha/test_operating_quality.py#L956) · [test_learning_quality_reuses_completed_published_dst_pairs](../../tests/ha/test_operating_quality.py#L1133) · [test_supply_snapshot_rechecks_live_meter_age_without_replanning](../../tests/ha/test_operating_quality.py#L1006)

**Anwendungsfälle** [UC-0064](#uc-0064)

**Primäre ADR** [ADR-093](#adr-093)

<a id="bm-bet-131"></a>
#### BM-BET-131 · Gemeinsame unabhängige Kartenansicht

[Quelle](06-betrieb.md#bm-bet-131)

**Vertrag** Alle fünf Karten müssen in der Vollansicht dieselbe aufklappbare Betriebsqualität je Konfigurationseintrag anbieten. Wartende Urlaubsübergabe und aktuelle Messungen bleiben auch bei fehlender numerischer Prognose auffindbar.

**Abnahmekriterium** Alle Kartentypen zeigen die drei Fenster mit unbekannten Werten als Lücke. Bei verworfener Prognose bleiben Qualitätsabschnitt, Verwerfungsgrund und physische Rückmeldungen sichtbar. Der verknüpfte Status hat Vorrang vor einem noch scheinbar gültigen numerischen Stand. Fehlende, ältere oder einem anderen Eintrag zugeordnete Diagnosen können auch im Screenreader keine aktuelle Prognose begründen. Haushaltsgeräte-Hinweise warten auf die passende aktuelle Veröffentlichung. Der erste ungültige Status sperrt die aktuelle Empfehlung auch bei gleichem Zeitstempel. Eine explizit leere Diagnoseverknüpfung ist von einer älteren Karte ohne Verknüpfung zu unterscheiden. Bei unveränderter zugeordneter Registry lösen fremde Zustandsupdates keinen Vollscan aus. Eine neue Planquelle oder ein Wechsel der Quelle erfordert eine frische Geräteantwort. Die eindeutige Gerätezuordnung ermöglicht dieselbe gezielte Aktualisierung. Eine fremde oder mehrdeutige Diagnose sperrt die Empfehlung.

**Quelle** [F-080 C](../F-080.md#c--spezifikation-für-betriebsqualität-und-karten)

**Stand** B/80

**Prüfhinweis** [all five cards show the shared live quality comparison for their entry](../../tests/browser/quality.spec.mjs#L250) · [live plan rejection keeps quality and measurement evidence available without presenting old estimates](../../tests/browser/quality.spec.mjs#L310) · [quality invalidates a numeric plan using the linked status before the numeric entity updates](../../tests/frontend/quality.test.mjs#L6) · [missing and invalid linked diagnostics cannot revive the last plan](../../tests/frontend/quality.test.mjs#L73) · [quality accepts only corroborated publication timestamps and entry identities](../../tests/frontend/quality.test.mjs#L138) · [missing or rejected diagnostics label retained charts for screen readers in both languages](../../tests/browser/quality.spec.mjs#L422) · [quality waits for the same publication and hides impossible percentages](../../tests/browser/quality.spec.mjs#L619) · [an appliance waits for fresh advice when planning vetoes first](../../tests/browser/quality.spec.mjs#L697) · [an appliance waits for fresh advice when quality vetoes first](../../tests/browser/quality.spec.mjs#L703) · [an appliance discovers a late-registered plan with the same registry in ${language}](../../tests/browser/quality.spec.mjs#L816) · [an appliance discovers a late-unregistered plan with the same registry in ${language}](../../tests/browser/quality.spec.mjs#L822) · [an appliance discovers a late-placeholder plan with the same registry in ${language}](../../tests/browser/quality.spec.mjs#L834) · [an invalid update from either dedicated diagnosis vetoes the same published plan](../../tests/frontend/quality.test.mjs#L234) · [explicitly empty modern references are unsafe but an unlinked legacy plan is usable](../../tests/frontend/quality.test.mjs#L278) · [an appliance distinguishes an empty modern link from a legacy fixture](../../tests/browser/quality.spec.mjs#L786) · [an assigned registry ignores immutable unrelated updates and picks up a newly registered plan](../../tests/frontend/appliances-card.test.mjs#L386) · [an appliance discovers a late-unregistered plan with mixed registry entries in ${language}](../../tests/browser/quality.spec.mjs#L828) · [a device-backed registry avoids full scans on unrelated updates](../../tests/frontend/appliances-card.test.mjs#L581) · [a foreign or ambiguous device diagnosis cannot justify start advice](../../tests/frontend/appliances-card.test.mjs#L645) · [a first plan arriving in place invalidates a pending advice response once](../../tests/frontend/appliances-card.test.mjs#L703) · [empty plan placeholders retain independent evidence only for their own entry](../../tests/browser/quality.spec.mjs#L905) · [conflicting plan device blocks advice on the first appliance publication](../../tests/browser/quality.spec.mjs#L966) · [narrow quality comparison keeps every window value with its unit at double zoom](../../tests/browser/quality.spec.mjs#L1025) · [appliance discovery checks published and registry ownership independently before fallback](../../tests/frontend/quality.test.mjs#L374) · [consumption presence follows entry assignment changes without a new sensor sample](../../tests/browser/quality.spec.mjs#L1069) · [foreign plan claims are rechecked with a stable registry without refreshing on unrelated publications](../../tests/frontend/appliances-card.test.mjs#L736) · [an appliance card remembers its linked entry when its plan entity disappears](../../tests/frontend/quality.test.mjs#L200) · [quality uses the appliance card entry ID before any forecast or device publishes](../../tests/frontend/quality.test.mjs#L46) · [a linked foreign diagnosis leaves only the last known plan in both languages](../../tests/browser/quality.spec.mjs#L481)

**Anwendungsfälle** [UC-0064](#uc-0064)

**Weitere Prüfungen** [GAP-0015](#gap-0015)

**Primäre ADR** [ADR-094](#adr-094)

<a id="bm-bet-132"></a>
#### BM-BET-132 · Tastatur, Sprache und Kartenbreite

[Quelle](06-betrieb.md#bm-bet-132)

**Vertrag** Zeitfenster, Aufklappzustände und Auswahl der Vollansicht müssen per Tastatur bedienbar sein und bei separater Zustandsveröffentlichung erhalten bleiben. Die Qualitätsansicht muss Deutsch und Englisch und die vorgesehenen Breiten und Zoomstufen unterstützen.

**Abnahmekriterium** Separates Publizieren erhält Tastaturfokus und Fensterwahl. Die Browserprüfung deckt 320, 390, 768 und 1200 px sowie 200 Prozent Zoom und die deutsche und englische Ansicht ab. Gründe der Versorgung und Eingabekennungen werden in beiden Sprachen erläutert.

**Quelle** [F-080 C](../F-080.md#c--spezifikation-für-betriebsqualität-und-karten)

**Stand** B/80

**Prüfhinweis** [keyboard time-window selection and focus survive an independent publication](../../tests/browser/quality.spec.mjs#L369) · [quality comparison fits all cards at 320, 390, 768 and 1200 px and 200 percent zoom](../../tests/browser/quality.spec.mjs#L557) · [live plan rejection keeps quality and measurement evidence available without presenting old estimates](../../tests/browser/quality.spec.mjs#L310) · [quality translates shared supply reasons and planning sources in both languages](../../tests/frontend/quality.test.mjs#L115) · [narrow quality comparison keeps every window value with its unit at double zoom](../../tests/browser/quality.spec.mjs#L1025) · [cascade forecast controls keep metric focus across reordered publications and close](../../tests/browser/dashboard.spec.mjs#L669) · [quality translates rejected price and consumption profile inputs in both languages](../../tests/frontend/quality.test.mjs#L318)

**Anwendungsfälle** [UC-0064](#uc-0064)

**Primäre ADR** [ADR-094](#adr-094)

<a id="bm-bet-133"></a>
#### BM-BET-133 · Vergleich an der passenden Messgrenze

[Quelle](06-betrieb.md#bm-bet-133)

**Vertrag** Der AC-Vergleich muss geplante Extraverbraucher außerhalb der Messgrenze des Hauses abziehen. Ein geeigneter saldierter Gesamt-Netzmesser darf den positiven Bezug nur ergänzen, wenn kein separater Bezugszähler konfiguriert ist.

**Abnahmekriterium** Separat geplante Lasten erhöhen den AC-Fehler nicht. Einspeisung zählt am saldierten Netzkanal als null Bezug. Angenommene, wiederhergestellte oder widersprüchlich zugeordnete Messwerte bleiben außen vor. Gleichlautende neue Berichte setzen die Beobachtung fort. Werte außerhalb der plausiblen Messgrenze lassen eine Lücke, auch am saldierten Netzkanal. Die ungültige Zuordnung bleibt ausdrücklich ungemessen. Einen als Sollwert verwendeten Wohnungsmesser auslassen. Den gültigen separaten Netzbezug weiter auswerten. Kein Netzteilausgang gilt als Standortbezug.

**Quelle** [F-080 C · Messgrenzen](../F-080.md#c--ergänzung-zu-messgrenzen)

**Stand** B/80

**Prüfhinweis** [test_ac_forecast_subtracts_loads_outside_the_house_meter_boundary](../../tests/ha/test_quality_window.py#L289) · [test_signed_site_meter_uses_actual_reports_sign_and_freshness](../../tests/ha/test_operating_quality.py#L192) · [test_failed_explicit_import_meter_does_not_fall_back_to_site_meter](../../tests/ha/test_operating_quality.py#L243) · [test_conflicting_site_meter_and_setpoint_are_unmeasured](../../tests/ha/test_operating_quality.py#L276) · [test_explicit_meters_report_directly_and_reject_assumed_or_restored_values](../../tests/ha/test_operating_quality.py#L438) · [test_unplausible_meters_leave_a_gap_and_cannot_poison_the_saved_window](../../tests/ha/test_operating_quality.py#L300) · [test_extreme_signed_grid_report_leaves_an_unmeasured_interval](../../tests/ha/test_operating_quality.py#L417) · [test_ac_setpoint_alias_does_not_disqualify_the_separate_grid_meter](../../tests/ha/test_operating_quality.py#L344) · [test_psu_output_is_not_site_grid_evidence](../../tests/ha/test_operating_quality.py#L372) · [test_single_feed_site_and_converter_port_can_share_its_meter](../../tests/ha/test_operating_quality.py#L394)

**Anwendungsfälle** [UC-0064](#uc-0064)

**Weitere Prüfungen** [GAP-0015](#gap-0015)

**Primäre ADR** [ADR-093](#adr-093)

<a id="bm-bet-134"></a>
#### BM-BET-134 · Letzte geprüfte Archivgeneration

[Quelle](06-betrieb.md#bm-bet-134)

**Vertrag** Ein strukturell unbrauchbares oder übergroßes Primärmanifest darf bei einem Folgeschreiben die letzte nachweislich verwendbare Sicherung nicht verdrängen.

**Abnahmekriterium** Ohne Rückfallgeneration bleibt der Recorder schreibgesperrt. Mit gültiger Sicherung sieht der nächste Reload nach abgebrochenem Commit denselben bestätigten Bestand.

**Quelle** [F-080 A · Folgeschreiben](../F-080.md#a--archivübernahme-und-folgeschreiben)

**Stand** B/80

**Prüfhinweis** [test_bad_primary_structure_cannot_replace_verified_fallback](../../tests/ha/test_archive_storage.py#L739) · [test_invalid_chunk_container_without_backup_keeps_archive_read_only](../../tests/ha/test_archive_storage.py#L805)

**Anwendungsfälle** [UC-0063](#uc-0063)

**Primäre ADR** [ADR-084](#adr-084)

<a id="bm-bet-135"></a>
#### BM-BET-135 · Exakte Archivsequenzen bei Folgeschreiben

[Quelle](06-betrieb.md#bm-bet-135)

**Vertrag** Der BM muss die vollständige Sequenzfolge bei der Wiederverwendung des Chunks und beim Abgleich mit dem RAM berücksichtigen. Doppelte Referenzen erzeugen keine zusätzliche Verlustzählung.

**Abnahmekriterium** Verschachtelte Sequenzen derselben Stunde bleiben nach dem nächsten Schreiben vollständig. Bei einem Uhrzeitrücksprung entfernt die Aufbewahrung genau die bestätigten Sequenzen und erhält spätere Meldungen. Eine redundante vollständige Primärgeneration behält die neueren Ereignisse, ein widersprüchlicher Mehrfachverweis nutzt die bestätigte Sicherung.

**Quelle** [F-080 A · Folgeschreiben](../F-080.md#a--archivübernahme-und-folgeschreiben)

**Stand** B/80

**Prüfhinweis** [test_interleaved_same_hour_chunks_rewrite_the_complete_sequence](../../tests/ha/test_archive_storage.py#L845) · [test_duplicate_chunk_reference_never_counts_a_retained_event_as_lost](../../tests/ha/test_archive_storage.py#L873) · [test_retention_retires_middle_sequence_but_keeps_later_live_reports](../../tests/ha/test_archive_storage.py#L940) · [test_current_verified_rows_and_backup_survive_interrupted_followup](../../tests/ha/test_archive_storage.py#L1282)

**Anwendungsfälle** [UC-0063](#uc-0063)

**Primäre ADR** [ADR-084](#adr-084)

<a id="bm-bet-136"></a>
#### BM-BET-136 · Nachgelagert nutzbare Archivereignisse

[Quelle](06-betrieb.md#bm-bet-136)

**Vertrag** Ein beschädigter Zeiteintrag oder ein Ereignis mit fehlenden Replay-Pflichtangaben muss vor Übernahme in die Betriebschronik isoliert werden.

**Abnahmekriterium** UTC-Unterlauf und fehlende Mess- oder Aktorangaben verwerfen nur den betroffenen Chunk. Die Nachbarereignisse bleiben nach Speichern und Laden lesbar und die Verlustzahl bleibt konsistent. Bei ungültiger neuer Zeile oder ungültigen Zusatzdaten bleiben Sequenz, bestehende Chunk-Referenzen und letzte intakte Sicherung unverändert.

**Quelle** [F-080 A · Folgeschreiben](../F-080.md#a--archivübernahme-und-folgeschreiben)

**Stand** B/80

**Prüfhinweis** [test_unreplayable_chunk_isolated_before_followup_write](../../tests/ha/test_archive_storage.py#L916) · [test_recorder_refuses_overdeep_extra_without_consuming_sequence_or_signature](../../tests/ha/test_archive_storage.py#L1439) · [test_writer_preflight_keeps_committed_files_when_external_input_is_invalid](../../tests/ha/test_archive_storage.py#L1464)

**Anwendungsfälle** [UC-0063](#uc-0063)

**Primäre ADR** [ADR-083](#adr-083)

<a id="bm-bet-137"></a>
#### BM-BET-137 · Nachweisbare Archivgeneration und Legacy-Zähler

[Quelle](06-betrieb.md#bm-bet-137)

**Vertrag** Eine widersprüchliche Archivgeneration darf die letzte intakte Sicherung nicht verdrängen. Beim Übergang aus älteren Formaten bleiben historische Verlustzähler erhalten.

**Abnahmekriterium** Widersprüchliche Obergrenzen und leere Verweise lösen Rückfall oder Schreibsperre aus. Ein Legacy-Archiv erhält bei zwei Folgespeicherungen neue Meldungen, ohne historische Gesamtverluste dem aktuellen Segment zuzuschreiben. Unerklärte Alt-Lücken bleiben nach Folgeschreiben und erneutem Start sichtbar. Das Fehlen einer Chunk-Referenz bei historischem Zählerüberhang und nicht auswertbare Tagesmetadaten schützen die intakte Rückfallgeneration. Bei passendem Zähler alter Writer werden nachgewiesen fehlende, noch benötigte Vorgängerereignisse ergänzt. Bei fortgeschriebener Aufbewahrung bleiben neuere Ereignisse und getrennte Zähler erhalten. Ein veränderter Nachweis schützt die Sicherung auch beim Folgeabbruch. Gültige Grenztiefen bleiben nach der Migration in Sicherung und BMAR lesbar. Auch nach Uhrsprung werden belegte Referenzen rekonstruiert. Ein leeres Altsegment mit Tagesbericht bleibt neben neueren Ereignissen erhalten. Bei mehrdeutig belegtem Verlust bleiben Sicherung und lesbare jüngere Daten bei wiederholtem Speicheranlauf erhalten. Die Grenztiefe gilt ebenso für Tagesberichte.

**Quelle** [F-080 A · Vollständigkeit des Archivs](../F-080.md#a--vollständigkeit-des-gespeicherten-archivs)

**Stand** B/80

**Prüfhinweis** [test_bad_primary_structure_cannot_replace_verified_fallback](../../tests/ha/test_archive_storage.py#L739) · [test_invalid_chunk_container_without_backup_keeps_archive_read_only](../../tests/ha/test_archive_storage.py#L805) · [test_legacy_loss_surplus_survives_two_new_commits](../../tests/ha/test_archive_storage.py#L986) · [test_partial_primary_does_not_displace_intact_previous_generation](../../tests/ha/test_archive_storage.py#L1259) · [test_legacy_with_unexplained_gap_is_warned_and_new_events_reload](../../tests/ha/test_archive_storage.py#L1348) · [test_ambiguous_generation_never_replaces_intact_backup](../../tests/ha/test_archive_storage.py#L1386) · [test_tampered_modern_loss_counter_keeps_verified_newer_rows](../../tests/ha/test_archive_storage.py#L1888) · [test_recovered_reference_survives_clock_rollback_and_followup_abort](../../tests/ha/test_archive_storage.py#L1668) · [test_empty_legacy_segment_keeps_historical_loss_and_newer_timezone](../../tests/ha/test_archive_storage.py#L1721) · [test_unresolved_legacy_candidates_protect_previous_through_two_retries](../../tests/ha/test_archive_storage.py#L1853) · [test_legacy_daily_metadata_uses_same_depth_at_write_and_reload](../../tests/ha/test_archive_storage.py#L1789) · [test_previous_rows_expose_missing_reference_even_when_counter_matches](../../tests/ha/test_archive_storage.py#L1497) · [test_old_writer_retirement_and_local_age_loss_preserve_newer_rows](../../tests/ha/test_archive_storage.py#L1549) · [test_loss_receipt_cannot_certify_changed_chunk_inventory](../../tests/ha/test_archive_storage.py#L1587) · [test_valid_legacy_depth_is_preserved_in_backup_and_bmar](../../tests/ha/test_archive_storage.py#L1627) · [test_last_reference_in_old_timezone_is_restored_without_losing_newer_events](../../tests/ha/test_archive_storage.py#L1919) · [test_conflicting_episode_preserves_independent_verified_newer_episode](../../tests/ha/test_archive_storage.py#L2045) · [test_last_reference_without_verified_predecessor_cannot_be_resealed](../../tests/ha/test_archive_storage.py#L2080) · [test_complete_retired_episode_does_not_block_repair_of_newer_episode](../../tests/ha/test_archive_storage.py#L2106) · [test_corrupt_daily_generation_recovers_writable_report](../../tests/ha/test_archive_storage.py#L2389)

**Anwendungsfälle** [UC-0063](#uc-0063)

**Weitere Prüfungen** [GAP-0013](#gap-0013)

**Primäre ADR** [ADR-084](#adr-084)

<a id="bm-bet-138"></a>
#### BM-BET-138 · Beschädigte Archivdatei zwischen zwei Schreibvorgängen

[Quelle](06-betrieb.md#bm-bet-138)

**Vertrag** Vor Sicherungsrotation und Wiederverwendung muss der BM die referenzierten Chunk-Inhalte erneut prüfen.

**Abnahmekriterium** Die Veränderung desselben Dateinamens und derselben Dateigröße wird erkannt. Bei verfügbarem RAM-Inhalt wird der Chunk repariert. Bei abgebrochenem Manifestwechsel bleibt die vorherige intakte Generation lesbar. Bei unveränderter Sequenz und Stunde muss die Vorprüfung veränderte, unzulässige Ereignisdaten vor jeder Rotation abweisen. Eine numerische Schlüsseldarstellung oder ein geänderter Planblob unter derselben Kennung umgeht die Vorprüfung auch bei einem Cache-Treffer nicht. Wiederholtes Speichern übernimmt vollständig geprüfte, unveränderte Recorder-Gruppen ohne erneute Prüfung aller historischen Ereignisbäume. Angefügte Zeilen betreffen nur ihre Gruppe. Externe Eingaben, geänderte Planblobs, beschädigte Dateien und abgebrochene Veröffentlichungen behalten ihre Prüfungen. Beim ersten Speichern nach Wiederanlauf bleiben exakt bestätigte Gruppen bereits wiederverwendbar. Frühe oder abweichende Zeilen werden in ihrer Gruppe geprüft.

**Quelle** [F-080 A · Vollständigkeit des Archivs](../F-080.md#a--vollständigkeit-des-gespeicherten-archivs)

**Stand** B/80

**Prüfhinweis** [test_warm_chunk_corruption_is_repaired_without_replacing_intact_backup](../../tests/ha/test_archive_storage.py#L1033) · [test_cached_chunk_preflight_rejects_json_alias_and_unverified_blobs](../../tests/ha/test_archive_storage.py#L1816) · [test_same_sequence_and_hour_still_reject_untrusted_cache_content](../../tests/ha/test_archive_storage.py#L1649) · [test_reconstructs_missing_reference_without_readding_partial_hour_prefix](../../tests/ha/test_archive_storage.py#L1964) · [test_recorder_reuses_confirmed_groups_on_schedule_and_flush](../../tests/ha/test_archive_storage.py#L2155) · [test_failed_recorder_write_does_not_issue_new_group_proof](../../tests/ha/test_archive_storage.py#L2209) · [test_warm_recorder_groups_do_not_bypass_plan_validation](../../tests/ha/test_archive_storage.py#L2253) · [test_first_recorder_save_reuses_verified_disk_groups_after_restore](../../tests/ha/test_archive_storage.py#L2283) · [test_recorder_restore_binds_only_the_exact_verified_contents](../../tests/ha/test_archive_storage.py#L2371)

**Anwendungsfälle** [UC-0063](#uc-0063)

**Primäre ADR** [ADR-084](#adr-084)

<a id="bm-bet-139"></a>
#### BM-BET-139 · Sichtbarer Commit und wartende Speicherung

[Quelle](06-betrieb.md#bm-bet-139)

**Vertrag** Der BM muss die nach Manifestwechsel freigegebenen Sequenzen einmalig aus dem RAM und der bereits wartenden Momentaufnahme entfernen. Schreibfehler und ursprüngliche Wiederherstellungswarnungen bleiben beobachtbar.

**Abnahmekriterium** Ein mittlerer Verlust wird weder durch die wartende Momentaufnahme wieder eingeführt noch doppelt gemeldet. Ein Abbruch, ein Fehler beim Synchronisieren des Archivverzeichnisses oder eine gescheiterte Bereinigung nach Austausch des Manifests unterdrückt die Bestätigung nicht.

**Quelle** [F-080 A · Vollständigkeit des Archivs](../F-080.md#a--vollständigkeit-des-gespeicherten-archivs)

**Stand** B/80

**Prüfhinweis** [test_pending_snapshot_cannot_resurrect_evicted_middle_row](../../tests/ha/test_archive_storage.py#L1081) · [test_visible_commit_acknowledges_retention_once](../../tests/ha/test_archive_storage.py#L1140) · [test_recovery_warning_survives_later_write_retry](../../tests/ha/test_archive_storage.py#L1230)

**Anwendungsfälle** [UC-0063](#uc-0063)

**Primäre ADR** [ADR-084](#adr-084)

<a id="bm-bet-140"></a>
#### BM-BET-140 · Tatsächliche Aufbewahrungszeit und nutzbare Ereignisdaten

[Quelle](06-betrieb.md#bm-bet-140)

**Vertrag** Aufbewahrung und zeitliche Grenzen der Chronik müssen die tatsächlichen Zeitwerte berücksichtigen. Eingehende Ereignisse müssen für die nachgelagerte Auswertung nutzbar bleiben.

**Abnahmekriterium** Eine mittlere, überalterte Zeile wird nach Uhrzeitrücksprung entfernt. Bei der Übernahme bleiben die tatsächlichen Sequenzlücken erhalten. Unbrauchbare numerische Werte, Zeitgrenzen und zu tiefe Verschachtelung isolieren nur den betroffenen Chunk. Eine durch das Zeilenlimit entfernte Anfangszeile wird beim Neustart weder aus alter noch aus neuer Manifestgeneration wieder aufgenommen.

**Quelle** [F-080 A · Vollständigkeit des Archivs](../F-080.md#a--vollständigkeit-des-gespeicherten-archivs)

**Stand** B/80

**Prüfhinweis** [test_age_retention_and_startup_preserve_actual_middle_gap](../../tests/ha/test_archive_storage.py#L1207) · [test_unreplayable_chunk_isolated_before_followup_write](../../tests/ha/test_archive_storage.py#L916) · [test_prefix_budget_eviction_does_not_restore_deliberately_removed_row](../../tests/ha/test_archive_storage.py#L1761) · [test_aged_predecessor_cannot_substitute_corrupt_recent_event](../../tests/ha/test_archive_storage.py#L1999) · [test_archive_roundtrip_evicts_disordered_old_event_and_preserves_gap](../../tests/ha/test_archive_contract.py#L50)

**Anwendungsfälle** [UC-0054](#uc-0054)

**Weitere Prüfungen** [GAP-0013](#gap-0013)

**Primäre ADR** [ADR-081](#adr-081)

<a id="bm-bet-141"></a>
#### BM-BET-141 · Bedingte SOC-Kurve als Hauptanzeige

[Quelle](06-betrieb.md#bm-bet-141)

**Vertrag** Bei gültig belegter fortgesetzter vergleichbarer Versorgung muss der SOC-Sensor die bedingte Prognose als Hauptwert und die Prognosekarte genau diese eine Kurve anzeigen. Ablesung und barrierefreie Beschreibung beziehen sich auf dieselbe Linie. Zu dieser Kurve gehören die Leistungsintervalle an der Hauptspeichergrenze und erkennbare Hinweise zu Messbasis, Gültigkeitsende, konservativem Verlauf und Reserve.

**Abnahmekriterium** Die bedingte Kurve reicht bei einem Plan jenseits von 24 Stunden bis zum letzten physischen Planendpunkt oder bis zu einem ausdrücklich früheren Gültigkeitsende. Bei Widerruf fallen veröffentlichte Prognosewerte gemeinsam auf den Sicherheitsplan zurück. Die darauf folgende Planung kann ohne gültige bedingte Schätzung einen qualifizierten Betriebsverlauf verwenden. Ein Quellenwechsel oder ungültiger Anzeigedatensatz übernimmt keine überholte Schätzung. Beim Wechsel auf den Sicherheitsplan wechseln die zugehörigen Leistungen mit. Das Ende der Netzteilstützung ist als Änderung innerhalb der betroffenen Stunde sichtbar.

**Quelle** [F-SOC-OUTLOOK · Hauptprognose](../F-SOC-OUTLOOK.md#hauptprognose-und-auswertung)

**Stand** B/80

**Prüfhinweis** [the expected SOC becomes the primary curve on older payloads and expires on a source change](../../tests/browser/review-regressions.spec.mjs#L1108) · [the outlook reaches a plan end beyond 24 hours and falls back for invalid data](../../tests/browser/review-regressions.spec.mjs#L1224) · [the outlook supersedes the published operating forecast and retains its final point](../../tests/browser/review-regressions.spec.mjs#L1160) · [the published operating forecast stays flat to the measured endpoint](../../tests/browser/review-regressions.spec.mjs#L52) · [test_grid_import_expectation_publishes_only_observed_partial_slot](../../tests/ha/test_psu_forecast_display.py#L339) · [test_light_charging_publishes_zero_residual_at_low_soc](../../tests/ha/test_psu_forecast_display.py#L511) · [the published partial-hour SOC stays consistent across inputs until supply is revoked](../../tests/browser/review-regressions.spec.mjs#L115) · [test_partial_hour_soc_sensor_snapshot_reverts_on_supply_loss](../../tests/ha/test_psu_forecast_display.py#L648) · [test_small_winter_discharge_keeps_conditional_soc_and_matching_power](../../tests/ha/test_psu_forecast_display.py#L916)

**Anwendungsfälle** [UC-0065](#uc-0065)

**Weitere Prüfungen** [GAP-0008](#gap-0008), [GAP-0009](#gap-0009)

**Primäre ADR** [ADR-111](#adr-111)

<a id="bm-bet-142"></a>
#### BM-BET-142 · Fremde Aktualisierungen gezielt verarbeiten

[Quelle](06-betrieb.md#bm-bet-142)

**Vertrag** Die Gerätekarte muss bei stabiler und eindeutig zugeordneter Registry fremde Zustandsupdates ohne Vollscan und ohne erneutes Rendern verarbeiten.

**Abnahmekriterium** Bei 5.000 fremden Entitäten und 100 unabhängigen Updates bleiben die Zähler für Vollscans und Renderings jeweils bei null, auch mit neuen Zustandsobjekten.

**Quelle** [F-080 · Nachtrag C](../F-080.md#nachtrag-c--gezielte-planquellensuche-der-gerätekarte)

**Stand** B/80

**Prüfhinweis** [100 unrelated HA updates leave an open history intact with 5000 other entities](../../tests/browser/publications.spec.mjs#L4) · [a device-backed registry avoids full scans on unrelated updates](../../tests/frontend/appliances-card.test.mjs#L581) · [an assigned registry ignores immutable unrelated updates and picks up a newly registered plan](../../tests/frontend/appliances-card.test.mjs#L386)

**Anwendungsfälle** [UC-0050](#uc-0050)

**Weitere Prüfungen** [GAP-0014](#gap-0014)

**Primäre ADR** [ADR-094](#adr-094)

<a id="bm-bet-143"></a>
#### BM-BET-143 · Offenen Geräteverlauf erhalten

[Quelle](06-betrieb.md#bm-bet-143)

**Vertrag** Bei unabhängigen Aktualisierungen muss die ausführliche Gerätekarte den Fokus und den Scrollstand des geöffneten Verlaufs erhalten.

**Abnahmekriterium** Bei 5.000 fremden Entitäten und 100 unabhängigen Updates bleibt der Tastaturfokus auf der geöffneten Überschrift und der zuvor eingestellte Scrollstand ist unverändert.

**Quelle** [F-080 · Nachtrag C](../F-080.md#nachtrag-c--gezielte-planquellensuche-der-gerätekarte)

**Stand** B/80

**Prüfhinweis** [100 unrelated HA updates leave an open history intact with 5000 other entities](../../tests/browser/publications.spec.mjs#L4)

**Anwendungsfälle** [UC-0050](#uc-0050)

**Weitere Prüfungen** [GAP-0014](#gap-0014)

**Primäre ADR** [ADR-094](#adr-094)

<a id="bm-bet-144"></a>
#### BM-BET-144 · Verspätete Planquelle erkennen

[Quelle](06-betrieb.md#bm-bet-144)

**Vertrag** Eine verspätete passende Planmeldung muss auch bei unvollständiger Registry und nach einer Platzhaltermeldung in der Gerätekarte sichtbar werden.

**Abnahmekriterium** Bleibt die Registry während des Wechsels unverändert, zeigt die Karte nach Eingang der passenden Meldung deren Gültigkeit. Ein späterer Ablauf entzieht die angezeigte Startempfehlung.

**Quelle** [F-080 · Nachtrag C](../F-080.md#nachtrag-c--gezielte-planquellensuche-der-gerätekarte)

**Stand** B/80

**Prüfhinweis** [an appliance discovers a late-placeholder plan with the same registry in ${language}](../../tests/browser/quality.spec.mjs#L834) · [an appliance discovers a late-unregistered plan with mixed registry entries in ${language}](../../tests/browser/quality.spec.mjs#L828) · [an appliance discovers a late-unregistered plan with the same registry in ${language}](../../tests/browser/quality.spec.mjs#L822)

**Anwendungsfälle** [UC-0050](#uc-0050)

**Weitere Prüfungen** [GAP-0014](#gap-0014)

**Primäre ADR** [ADR-094](#adr-094)

<a id="bm-bet-145"></a>
#### BM-BET-145 · Autorisierte speicherbezogene Aktionen

[Quelle](06-betrieb.md#bm-bet-145)

**Vertrag** Home Assistant muss Netzladeaktionen auf Administratoren und freigegebene Speicher beschränken.

**Abnahmekriterium** Unberechtigte Aktionsversuche und Aktionen für nicht freigegebene oder fehlende Aufträge lösen keinen Aktorbefehl aus.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_services_require_admin_enabled_storage_and_existing_order](../../tests/ha/test_grid_charge.py#L382)

**Anwendungsfälle** [UC-0072](#uc-0072), [UC-0077](#uc-0077)

**Primäre ADR** [ADR-121](#adr-121)

<a id="bm-bet-146"></a>
#### BM-BET-146 · Ein Auftrag pro Speicher

[Quelle](06-betrieb.md#bm-bet-146)

**Vertrag** Die HA-Aktionen müssen einen einmaligen Netzladeauftrag pro Speicher anlegen, ändern und abbrechen können.

**Abnahmekriterium** Ein zweiter Start desselben Speichers scheitert. Eine Änderung ersetzt sein Ziel und ein Abbruch entfernt seinen Auftrag.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_services_preview_update_cancel_and_sensor_publication](../../tests/ha/test_grid_charge.py#L334) · [test_cancel_stops_running_grid_storage_despite_journal_write_failure](../../tests/ha/test_grid_charge.py#L1910)

**Anwendungsfälle** [UC-0072](#uc-0072)

**Primäre ADR** [ADR-121](#adr-121)

<a id="bm-bet-147"></a>
#### BM-BET-147 · Betriebssichere Auftragsdaten

[Quelle](06-betrieb.md#bm-bet-147)

**Vertrag** Ein Netzladeauftrag darf nur nach erfolgreicher Speicherung und mit gültiger Gerätebindung ausgeführt werden.

**Abnahmekriterium** Fehlgeschlagene Speicherung hinterlässt keinen Start. Nach Neustart werden gültige, nicht abgelaufene Aufträge nur mit nachgewiesener Bindung und freigegebener Netzladung übernommen und anhand aktueller Rückmeldungen neu beurteilt. Neue Auftragsbindungen berücksichtigen auch AC-Ausgang, Leistungsmeldung der Zusatzgeräte und Kaskaden-Endlast. Im bekannten Altformat lässt sich nur die Übereinstimmung der damals gespeicherten Geräte-, Mess- und Topologierollen prüfen. Der frühere administrative Automationseintrag wird dabei ausgelassen.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_start_does_not_transfer_order_when_battery_binding_changes](../../tests/ha/test_grid_charge.py#L708) · [test_start_restores_only_valid_bound_order_and_tracks_soc_events](../../tests/ha/test_grid_charge.py#L660) · [test_start_store_failure_rolls_back_order_without_actuation](../../tests/ha/test_grid_charge.py#L890) · [test_restored_order_accepts_legacy_automation_binding](../../tests/ha/test_grid_charge.py#L720) · [test_restored_order_rejects_changed_legacy_device_binding](../../tests/ha/test_grid_charge.py#L736) · [test_start_rejects_order_when_additional_binding_changes](../../tests/ha/test_grid_charge.py#L751) · [test_disabled_runtime_discards_order_without_open_stop](../../tests/ha/test_grid_charge.py#L2213) · [test_read_only_grid_journal_blocks_a_new_order](../../tests/ha/test_grid_charge.py#L904) · [test_cancelled_journal_write_drains_before_compensating_save](../../tests/ha/test_grid_charge.py#L2034) · [test_grid_shutdown_releases_and_defers_journal_to_ha_final_write](../../tests/ha/test_grid_charge.py#L1933) · [test_grid_stop_state_does_not_confirm_a_new_on_booking](../../tests/ha/test_grid_charge.py#L1973) · [test_grid_final_write_replaces_queued_intermediate_state](../../tests/ha/test_grid_charge.py#L1990) · [test_normal_unload_can_retry_unconfirmed_grid_journal](../../tests/ha/test_grid_charge.py#L2011) · [test_disabled_grid_orders_still_withdraw_previous_import_with_read_only_journal](../../tests/ha/test_grid_charge.py#L2270)

**Anwendungsfälle** [UC-0070](#uc-0070)

**Primäre ADR** [ADR-119](#adr-119)

<a id="bm-bet-148"></a>
#### BM-BET-148 · Änderungsfreie Vorschau

[Quelle](06-betrieb.md#bm-bet-148)

**Vertrag** Eine Vorschau über dieselbe HA-Aktion muss ohne Speicherung oder Schaltung berechnet werden.

**Abnahmekriterium** Eine Vorschau eines neuen Auftrags legt keinen Eintrag an. Die einer Änderung erhält den aktuellen Auftrag samt Ziel.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_preview_identifies_live_obstacles_without_scheduling_or_actuating](../../tests/ha/test_grid_charge.py#L2848) · [test_services_preview_update_cancel_and_sensor_publication](../../tests/ha/test_grid_charge.py#L334)

**Anwendungsfälle** [UC-0072](#uc-0072), [UC-0077](#uc-0077)

**Primäre ADR** [ADR-121](#adr-121)

<a id="bm-bet-149"></a>
#### BM-BET-149 · Getrennte Plan- und Ist-Anzeige

[Quelle](06-betrieb.md#bm-bet-149)

**Vertrag** Netzladezustand und Vorschau müssen Planzeiten, erwartete Energie, Preisabschnitte und geschätzte Kosten von Ist-Messungen trennen und Sperrgründe ausweisen.

**Abnahmekriterium** Die Schätzung für einen schlafenden Speicher zeigt den letzten bekannten Ladestand und seine Messzeit getrennt vom Livewert. Unbekannte Kosten und anhand des Zeitfensters unerreichbare Ziele werden kenntlich. Preisabschnitte werden an den Grenzen des Fensters abgeschnitten.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [grid charge preview distinguishes scheduled prices and energy from live readings before submitting a DST window](../../tests/browser/grid-charge.spec.mjs#L158) · [test_preview_identifies_live_obstacles_without_scheduling_or_actuating](../../tests/ha/test_grid_charge.py#L2848) · [test_allocation_uses_selected_tariff_and_marks_unknown_or_unreachable_preview](../../tests/ha/test_grid_inputs.py#L198) · [test_preview_price_series_respects_window_boundaries_and_retains_real_rates](../../tests/ha/test_grid_inputs.py#L342) · [grid charge labels sleeping storage estimates in status and preview until live SOC returns](../../tests/browser/grid-charge.spec.mjs#L324)

**Anwendungsfälle** [UC-0072](#uc-0072), [UC-0077](#uc-0077)

**Primäre ADR** [ADR-121](#adr-121)

<a id="bm-bet-150"></a>
#### BM-BET-150 · Karten folgen den Speicherentitäten

[Quelle](06-betrieb.md#bm-bet-150)

**Vertrag** Prognose-, Lasten- und Kaskadenkarte müssen in der Vollansicht für Administratoren ihre Netzladeeinträge an den zugehörigen Live-Speicherentitäten erkennen.

**Abnahmekriterium** Die Netzladung erscheint auf jeder Karte zunächst eingeklappt. Bedienung per Tastatur und Zeiger ist möglich. Live-Aktualisierungen erhalten die gewählte Aufklappstellung und den Entwurf. Umbenannte Entitäten und Meldungen ohne PV-Plan gelten. Die Lastenkarte zeigt Einzelspeicher und die Kaskadenkarte Kaskadenmitglieder.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [grid charge cards filter renamed live sensors independently of forecast publication](../../tests/browser/grid-charge.spec.mjs#L87) · [grid charge discovery uses live sensor attributes and filters storage types](../../tests/frontend/grid-charge.test.mjs#L127)

**Anwendungsfälle** [UC-0072](#uc-0072)

**Primäre ADR** [ADR-122](#adr-122)

<a id="bm-bet-151"></a>
#### BM-BET-151 · Zeitauswahl in HA-Ortszeit

[Quelle](06-betrieb.md#bm-bet-151)

**Vertrag** Die ausführlichen Karten müssen für Administratoren Zeitfenster in der HA-Ortszeit aufnehmen und mit eindeutigem UTC-Bezug übertragen.

**Abnahmekriterium** Neue Aufträge öffnen mit einem Zeitfenster vom Öffnungszeitpunkt bis genau 24 Stunden später und ausgeschalteter Preisoptimierung. Live-Meldungen verschieben den Entwurf nicht. Bei Zeitumstellung gilt die verstrichene Zeit. Die Karte wählt bei der Vorgabe die passende Ausprägung einer doppelten Ortszeit. Manuell eingegebene doppelte Zeiten erfordern eine Auswahl, ausgelassene Ortszeiten scheitern. Sofortladung bleibt wählbar. Bereits gespeicherte Grenzen bleiben bei Bearbeitung exakt erhalten.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [grid charge preview distinguishes scheduled prices and energy from live readings before submitting a DST window](../../tests/browser/grid-charge.spec.mjs#L158) · [grid charge payload preserves exact existing boundaries and limits price choice to a window](../../tests/frontend/grid-charge.test.mjs#L57) · [grid charge resolves missing and repeated HA local times including half-hour clock changes](../../tests/frontend/grid-charge.test.mjs#L16)

**Anwendungsfälle** [UC-0072](#uc-0072)

**Primäre ADR** [ADR-122](#adr-122)

<a id="bm-bet-152"></a>
#### BM-BET-152 · Aufträge in den Karten bedienen

[Quelle](06-betrieb.md#bm-bet-152)

**Vertrag** Die ausführlichen Karten müssen Administratoren speicherbezogen Vorschau, Beauftragung, Bearbeitung und Abbruch über die HA-Aktionen ermöglichen.

**Abnahmekriterium** Ein Dienstfehler erhält den Entwurf zur Wiederholung. Eine nachfolgende Live-Meldung aktualisiert den sichtbaren Status. Die Vorschau bleibt bei einer Breite von 330 Pixeln bedienbar.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [grid charge edits, retries a service error and cancels a single live request](../../tests/browser/grid-charge.spec.mjs#L465) · [grid charge preview distinguishes scheduled prices and energy from live readings before submitting a DST window](../../tests/browser/grid-charge.spec.mjs#L158)

**Anwendungsfälle** [UC-0072](#uc-0072)

**Primäre ADR** [ADR-122](#adr-122)

<a id="bm-bet-153"></a>
#### BM-BET-153 · Auftragsdaten am Speichergerät

[Quelle](06-betrieb.md#bm-bet-153)

**Vertrag** Home Assistant muss die Auftragsentität dem jeweiligen Speichergerät zuordnen und den aktuellen Status veröffentlichen.

**Abnahmekriterium** Der Hauptspeicher verwendet das Hauptgerät. Zusatzspeicher verwenden ihr jeweiliges Lastgerät.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_sensor_platform_places_order_entities_on_their_battery_device](../../tests/ha/test_grid_charge.py#L2381) · [test_services_preview_update_cancel_and_sensor_publication](../../tests/ha/test_grid_charge.py#L334)

**Anwendungsfälle** [UC-0072](#uc-0072)

**Primäre ADR** [ADR-121](#adr-121)

<a id="bm-bet-154"></a>
#### BM-BET-154 · Ziel und Zeitgrenzen validieren

[Quelle](06-betrieb.md#bm-bet-154)

**Vertrag** Bei einmaliger Netzladung des Hauptspeichers muss ein Ziel über 0 bis einschließlich 100 % wählbar sein. Das reguläre SOC-Maximum bleibt die Voreinstellung und gilt weiterhin im Normalbetrieb. Bei Zusatzspeichern bleibt das konfigurierte Geräteziel die Obergrenze. Zeitfenster müssen eindeutig sein.

**Abnahmekriterium** Bei 95 % Voreinstellung sind 97,5 % und 100 % für Vorschau, Start, Änderung und Wiederanlauf zulässig. Erst der beauftragte Zielstand zählt für den Abschluss. Zielwerte außerhalb der Grenze, fehlende UTC-Versätze, beendete Fenster und Preiswahl ohne ein Ende werden abgewiesen.

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_invalid_charge_request_is_rejected](../../tests/core/test_grid_charge_plan.py#L421) · [grid charge payload preserves exact existing boundaries and limits price choice to a window](../../tests/frontend/grid-charge.test.mjs#L57) · [test_invalid_order_rejects_missing_dates_elapsed_end_and_excess_soc](../../tests/ha/test_grid_inputs.py#L107) · [test_storage_mapping_keeps_device_maximum_and_reserves_largest_demand](../../tests/ha/test_grid_inputs.py#L156) · [grid charge preview distinguishes scheduled prices and energy from live readings before submitting a DST window](../../tests/browser/grid-charge.spec.mjs#L158) · [test_main_charge_completes_only_at_live_soc_then_restores_interlock](../../tests/ha/test_grid_charge.py#L458) · [test_portable_charge_waits_for_confirmed_discharge_block_and_stops_on_grid_loss](../../tests/ha/test_grid_charge.py#L419) · [test_services_preview_update_cancel_and_sensor_publication](../../tests/ha/test_grid_charge.py#L334) · [test_start_restores_only_valid_bound_order_and_tracks_soc_events](../../tests/ha/test_grid_charge.py#L660)

**Anwendungsfälle** [UC-0072](#uc-0072)

**Primäre ADR** [ADR-121](#adr-121)

<a id="bm-bet-155"></a>
#### BM-BET-155 · Netzladespur in der SOC-Prognose

[Quelle](06-betrieb.md#bm-bet-155)

**Vertrag** Die ausführliche Prognosekarte muss Administratoren die geplanten Ladeabschnitte des Hauptspeichers als eigene Spur auf der Zeitachse der SOC-Prognose zeigen.

**Abnahmekriterium** Die Balken bilden die geplanten Zeitgrenzen auf derselben Skala wie die SOC-Prognose ab. Die SOC-Kurve behält ihre Werte. Geplante Leistung wird separat in Watt angezeigt.

**Quelle** [Bedienvertrag](../F-GRID-CHARGE.md#karten-und-automationen)

**Stand** B/L

**Prüfhinweis** [grid charge adds the main storage schedule to the SOC forecast time axis](../../tests/browser/grid-charge.spec.mjs#L524)

**Anwendungsfälle** [UC-0072](#uc-0072)

**Primäre ADR** [ADR-122](#adr-122)

<a id="bm-bet-156"></a>
#### BM-BET-156 · Eigener Menüeintrag

[Quelle](06-betrieb.md#bm-bet-156)

**Vertrag** Home Assistant muss nach erfolgreichem Einrichten genau einen eigenen Eintrag unter `/battery-manager` mit der versionierten Kartenressource bereitstellen.

**Abnahmekriterium** Reload erhält ein funktionsfähiges Menü und den direkten Planeinstieg. Entladen entfernt nur den eigenen Eintrag. Ein belegter Pfad oder eine fehlgeschlagene Registrierung lässt die fremde Seite, den Download und die Planung unberührt.

**Quelle** [Seitenleiste](../F-PANEL.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_panel_reload_owns_only_its_registered_path](../../tests/ha/test_panel.py#L137) · [test_panel_never_overwrites_or_removes_foreign_path](../../tests/ha/test_panel.py#L166) · [test_panel_failure_keeps_inventory_and_planning_online](../../tests/ha/test_panel.py#L184) · [real HA sidebar opens the versioned panel and retains navigation across reload](../../tests/browser/panel-ha.spec.mjs#L53)

**Anwendungsfälle** [UC-0074](#uc-0074)

**Primäre ADR** [ADR-123](#adr-123)

<a id="bm-bet-157"></a>
#### BM-BET-157 · Anlage ohne gültigen Plan

[Quelle](06-betrieb.md#bm-bet-157)

**Vertrag** Die Geräteübersicht muss registrierte Rollen, freigegebene Funktionen und geordnete Kaskadenbeziehungen unabhängig von der Prognose beziehen.

**Abnahmekriterium** Auch beim Warten auf die Erstplanung sind Hauptspeicher, Zusatzspeicher, Endlast und Haushaltsgeräte einander zugeordnet. Die Übersicht kann den DC-Austausch und beide Seiten des DC/DC-Wandlers einzeln aus zugeordneten Leistungssensoren beziehen. Eine ausdrückliche Zuordnung für den Austausch hat Vorrang. Ohne sie genügt nur ein eindeutig als Victron-DC-Systemleistung registrierter DC-Lastsensor. Änderungen an Kennung, Bereich, Verfügbarkeit im Register oder Kontorechten lösen eine neue Abfrage aus.

**Quelle** [Seitenleiste](../F-PANEL.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_inventory_live_roles_and_ordered_members_survive_missing_plan](../../tests/ha/test_panel.py#L194) · [test_inventory_invalidations_follow_registry_and_account](../../tests/ha/test_panel.py#L263) · [test_inventory_dc_exchange_requires_victron_system_power](../../tests/ha/test_panel.py#L489) · [test_panel_display_changes_keep_running_controller](../../tests/ha/test_panel.py#L544) · [test_inventory_counter_never_proves_psu_power](../../tests/ha/test_panel.py#L820) · [test_inventory_preserves_dc_boundaries_on_conflicting_bindings](../../tests/ha/test_panel.py#L607) · [test_inventory_reserved_meter_rename_survives_display_edit](../../tests/ha/test_panel.py#L658)

**Anwendungsfälle** [UC-0074](#uc-0074)

**Primäre ADR** [ADR-124](#adr-124)

<a id="bm-bet-158"></a>
#### BM-BET-158 · Rechte für Geräte und Quellen

[Quelle](06-betrieb.md#bm-bet-158)

**Vertrag** Die Bestandsabfrage muss Lesen und Bedienen je HA-Entität getrennt prüfen. Vollständige Haushaltsgerätedaten erfordern Leserechte an den eigenen Sensoren und allen im Snapshot verwendeten Quellen. Alternative Messrollen der Übersicht erfordern eine gültige Entitätszuordnung und Leserechte.

**Abnahmekriterium** Verdeckte Geräte, Pfadteile und Quellen fehlen in der Antwort. Eine leere Liste freigegebener Versorgungspfade bleibt leer. Die Anzeige übernimmt Rückmeldungen nur für die zugänglichen Pfade mit den erforderlichen Rechten an den beteiligten Quellen. Der gesonderte Abruf von Meldezeiten liefert nur Kennung und Zeitangaben je lesbarer Leistungsrolle des Haupteintrags. Eine frei gewählte Entität wird abgewiesen. Ein lesbarer Rohschalter gewährt keine Bedienung. Der Entzug einer einzelnen Quellfreigabe sperrt die Detailabfrage. Ein deaktiviertes Konto erhält keine Daten.

**Quelle** [Seitenleiste](../F-PANEL.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [test_inventory_read_and_control_are_independent](../../tests/ha/test_panel.py#L349) · [test_appliance_details_require_own_sensors_and_all_snapshot_sources](../../tests/ha/test_panel.py#L838) · [test_inventory_live_roles_and_ordered_members_survive_missing_plan](../../tests/ha/test_panel.py#L194) · [filtered inventories hide removed branches and preserve independent authorized measurements](../../tests/frontend/supply-flow.test.mjs#L539) · [test_inventory_dc_exchange_requires_victron_system_power](../../tests/ha/test_panel.py#L489) · [test_panel_display_changes_keep_running_controller](../../tests/ha/test_panel.py#L544) · [test_inventory_supply_read_permissions](../../tests/ha/test_panel.py#L753) · [test_inventory_power_reports_follow_identical_samples_and_grants](../../tests/ha/test_panel.py#L685) · [test_inventory_live_load_sources_and_efficiencies_follow_permissions](../../tests/ha/test_panel.py#L393) · [test_inventory_rail_voltages_follow_permissions_and_live_binding](../../tests/ha/test_panel.py#L436)

**Anwendungsfälle** [UC-0074](#uc-0074), [UC-0078](#uc-0078)

**Primäre ADR** [ADR-124](#adr-124)

<a id="bm-bet-159"></a>
#### BM-BET-159 · Kompakte Karten und Vollansicht

[Quelle](06-betrieb.md#bm-bet-159)

**Vertrag** Alle fünf Kartentypen müssen ohne zusätzliche Konfiguration als bedienbarer Link mit Kennwerten und Hinweisen erscheinen. Editor und YAML müssen die bisherige Ansicht mit `view: full` anbieten.

**Abnahmekriterium** Tastatur und Touch öffnen Planung, Verbrauch oder die passende Geräteliste ohne Schaltbefehl. Die Ansicht lässt sich auf derselben Karte wechseln. Name und Gerätefilter des Haushaltsgeräte-Editors bleiben erhalten.

**Quelle** [Seitenleiste](../F-PANEL.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [all five compact defaults link to their section without full reports or HA writes](../../tests/browser/compact.spec.mjs#L165) · [compact and full card views switch in place and the editors preserve user choices](../../tests/browser/compact.spec.mjs#L353) · [compact cards follow a renamed SOC role and navigate with touch without scanning other states](../../tests/browser/compact.spec.mjs#L417)

**Anwendungsfälle** [UC-0075](#uc-0075)

**Primäre ADR** [ADR-125](#adr-125)

<a id="bm-bet-160"></a>
#### BM-BET-160 · Kennwerte und Gültigkeit

[Quelle](06-betrieb.md#bm-bet-160)

**Vertrag** Die Kompaktkarten müssen den gemessenen SOC vom Prognoseminimum, die Verbrauchsprognose vom Profilstand und geplante Aktivität von gemessener Leistung trennen. Kaskaden zeigen Ladestände und Phase, Haushaltsgeräte Programm, Restzeit und eine aktuell belegte Startempfehlung. Die Programmanzeige verwendet lesbare und für bekannte Codes lokalisierte Bezeichnungen. Andere Programmnamen bleiben als Text erhalten.

**Abnahmekriterium** Eine fehlende SOC-Messung bleibt unbekannt. Die Kurzkurve berücksichtigt das Ende der bedingten Versorgung. Verbrauchslücken ergeben keine Nullenergie. Ein abgelaufener Plan entfernt Kurve und Empfehlung, während verfügbare Messungen erhalten bleiben. Die Kurzkurve nennt den sichtbaren Zeitraum in HA-Ortszeit. Der Link öffnet denselben Bereich.

**Quelle** [Seitenleiste](../F-PANEL.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [compact forecast separates measured SOC from the conditional minimum and stale plans](../../tests/frontend/compact.test.mjs#L73) · [compact daily energy clips actual HA days and preserves gaps and unknown layers](../../tests/frontend/compact.test.mjs#L6) · [compact device selection preserves identities across duplicate names and hidden cascades](../../tests/frontend/compact.test.mjs#L45) · [compact fallback retains live readings and drops recommendations on invalidation and user change](../../tests/browser/compact.spec.mjs#L273) · [all five compact defaults link to their section without full reports or HA writes](../../tests/browser/compact.spec.mjs#L165) · [compact forecast opens the same custom period and keeps it through planning navigation](../../tests/browser/compact.spec.mjs#L226) · [appliance program is formatted in current status, history and profiles](../../tests/frontend/device-labels.test.mjs#L95) · [program labels recognize known codes and preserve raw unknown or empty values](../../tests/frontend/device-labels.test.mjs#L74) · [two explicitly offline appliance sources differ from lost running telemetry and a device error](../../tests/frontend/panel-status.test.mjs#L191) · [a compact custom hours window uses the same range in planning and caps at the available plan](../../tests/frontend/planning-display.test.mjs#L129) · [consumption and planning join exact HA microsecond edges and preserve a one-microsecond gap](../../tests/frontend/planning-display.test.mjs#L23)

**Anwendungsfälle** [UC-0075](#uc-0075)

**Primäre ADR** [ADR-125](#adr-125)

<a id="bm-bet-161"></a>
#### BM-BET-161 · Leistung, Energie und Preise je Intervall

[Quelle](06-betrieb.md#bm-bet-161)

**Vertrag** Die Planung muss Solarertrag samt verfügbarem Prognoseband, Bezug, Abgabe und Preise mit den Zeitgrenzen derselben Planung darstellen. Die Bilanz trennt Netzbezug, Netzeinspeisung, Ladung und Entladung des Hauptspeichers. Lade- und Entladeleistung des Hauptspeichers müssen am gewählten Zeitpunkt aus der ausgewählten SOC-Kurve stammen.

**Abnahmekriterium** 500 Wh PV-Ertrag in einer halben Stunde gehören zu diesem Teilintervall. Für Leistungswerte zählt die tatsächliche Dauer. Eine fehlende Bandgrenze oder ein fehlendes Preisintervall bleibt offen. Negative und kostenlose Preise bleiben unterscheidbar. Die Bilanz zeigt mittlere W und Wh im Intervall sowie kWh im Zeitraum. Gekürzte Randintervalle zählen anteilig. Netzbezug und -abgabe teilen eine W-Skala, ebenso Batterieladung und -entladung. Unbekannte Werte und fehlende Zeitabdeckung bleiben je Fluss offen. Der positive Netzregelungs-Sollwert ist separat sichtbar. Geringere erwartete Netzteilaufnahme kann den prognostizierten Bezug bis auf 0 senken. Höhere Aufnahme kann vorhandenen Export mindern. Die Korrektur erzeugt keine zusätzliche Einspeisung oder Batterieenergie. Der Beitrag vorgezogener Einspeisung bleibt separat sichtbar. Nur ein veröffentlichter Nullwert belegt den fehlenden Einspeiseauftrag. Eine Änderung innerhalb einer Stunde ist am tatsächlichen Übergang ablesbar. Leistung mal verstrichener Zeit ergibt die jeweilige Energie an der Speichergrenze mit eingerechneten Wirkungsgraden. Die getrennten Stundenwerte der Bilanz bleiben nutzbar.

**Quelle** [Seitenleiste](../F-PANEL.md#spezifikation-und-abnahme) · [Betriebsprognose](../F-SOC-OUTLOOK.md)

**Stand** B/L

**Prüfhinweis** [test_panel_forecast_uses_captured_pv_band_grid_and_spot_intervals](../../tests/ha/test_panel.py#L878) · [plan slots keep end-tagged feed-in independent of supply samples and price gaps](../../tests/frontend/panel-plan.test.mjs#L82) · [balance distinguishes paired grid flows, simultaneous main battery directions and export correction](../../tests/browser/panel-plan.spec.mjs#L206) · [balance integrates four independent plan flows on a complete clipped interval and keeps gaps unknown](../../tests/frontend/planning-display.test.mjs#L69) · [test_lower_psu_intake_never_invents_export_or_battery_energy](../../tests/ha/test_consumption_projection.py#L249) · [test_direct_helper_baseline_round_trip_and_restart](../../tests/ha/test_grid_charge.py#L2956) · [test_partial_pv_after_charge_serves_bus_once_before_any_verified_support](../../tests/core/test_psu_supply.py#L1323) · [test_psu_milliseconds_at_five_minute_edge](../../tests/core/test_psu_supply.py#L112) · [test_battery_net_expectation_is_limited_to_observed_night](../../tests/ha/test_psu_forecast_display.py#L196) · [SoC tracks follow a mid-slot battery boundary and end without a fictitious reading](../../tests/browser/panel-plan.spec.mjs#L332) · [test_battery_power_keeps_both_directions_and_submicrosecond_energy](../../tests/ha/test_psu_forecast_display.py#L880) · [test_small_winter_discharge_keeps_conditional_soc_and_matching_power](../../tests/ha/test_psu_forecast_display.py#L916)

**Anwendungsfälle** [UC-0065](#uc-0065), [UC-0076](#uc-0076)

**Primäre ADR** [ADR-126](#adr-126)

<a id="bm-bet-162"></a>
#### BM-BET-162 · Gemeinsame Zeitwahl

[Quelle](06-betrieb.md#bm-bet-162)

**Vertrag** Die Zeitwahl muss SOC, Verbrauch, PV, Preise, Bilanz und Schaltspuren an denselben absoluten Zeitpunkt binden. Ortskalendertage und feste Laufzeiten sind getrennt zu behandeln. Kompakte Verweise und Navigation erhalten den gewählten Zeitraum. Zeitwahl und Zeitachse berücksichtigen auch die Lade- und Entladegrenzen der SOC-Kurve. Das Planungsfenster Heute verbindet den lesbaren HA-Verlauf seit Ortsmitternacht mit der Prognose des restlichen Tages. Rest heute hält die reine Prognose getrennt verfügbar.

**Abnahmekriterium** Eine Schaltkante nach fünf Minuten ist per Tastatur erreichbar. Die doppelte Ortsstunde erhält verschiedene UTC-Offsets. Fokus und Zeitpunkt bleiben bei erneuter Planpublikation erhalten, der Bereichswechsel übernimmt den Zeitpunkt. Direkt benachbarte Intervalle mit Mikrosekunden berühren sich, eine echte Lücke unterbricht die Abdeckung. Der Direktlink übernimmt positive Teilstunden bis zum Planende. Ohne gültigen Zeitraum greifen die Standardfenster. Ein Sprung auf eine Leistungsgrenze aktualisiert beide Speicherleistungen gemeinsam mit dem SOC. Die Ist-Spur bewahrt die Zeitpunkte und Werte des HA-Recorders. Nur die Zeichnung darf dicht benachbarte Werte leicht filtern und überzählige Bildpunkte unter Erhalt der Extremstellen und Lücken zusammenfassen. Die Auswahl zeigt Sekunden und ungefilterte Messwerte. Fehlende Messungen verbinden keine Linien. Die Aufteilung von Ist und Prognose folgt dem Abfrageende. Plankurven halten ihre Intervallgrenzen ein.

**Quelle** [Seitenleiste](../F-PANEL.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [plan cursor synchronizes partial slots, charging edges, DST and deep links without fabricating samples](../../tests/browser/panel-plan.spec.mjs#L123) · [plan windows follow Berlin midnights across 23 and 25 hour days and cap elapsed horizons](../../tests/frontend/panel-plan.test.mjs#L54) · [late auxiliary cascade intervals remain linked and a removed last charging target returns to all devices](../../tests/browser/panel.spec.mjs#L1186) · [compact forecast opens the same custom period and keeps it through planning navigation](../../tests/browser/compact.spec.mjs#L226) · [a compact custom hours window uses the same range in planning and caps at the available plan](../../tests/frontend/planning-display.test.mjs#L129) · [calendar plan windows retain fractional millisecond ends on either side of midnight](../../tests/frontend/planning-display.test.mjs#L154) · [consumption and planning join exact HA microsecond edges and preserve a one-microsecond gap](../../tests/frontend/planning-display.test.mjs#L23) · [SoC tracks follow a mid-slot battery boundary and end without a fictitious reading](../../tests/browser/panel-plan.spec.mjs#L332) · [the numeric outlook endpoint and ISO battery switch share a single microsecond stop](../../tests/frontend/panel-plan.test.mjs#L21) · [whole today uses both Berlin midnights independently from forecast bounds](../../tests/frontend/plan-history.test.mjs#L20) · [historical signals keep original intervals and gaps with independent signs and units](../../tests/frontend/plan-history.test.mjs#L36) · [smoothing changes only closely spaced chart values and preserves gaps and dense extrema](../../tests/frontend/plan-history.test.mjs#L73) · [today plots measured and forecast geometry on the same axis without joining gaps](../../tests/frontend/plan-history.test.mjs#L164) · [today joins native resolution HA readings with the remaining forecast](../../tests/browser/panel.spec.mjs#L1902)

**Anwendungsfälle** [UC-0075](#uc-0075), [UC-0076](#uc-0076)

**Primäre ADR** [ADR-126](#adr-126)

<a id="bm-bet-163"></a>
#### BM-BET-163 · Gefilterte Planung und Schutzmeldungen

[Quelle](06-betrieb.md#bm-bet-163)

**Vertrag** Der Plan muss auf schmalen und breiten Ansichten die Geräteauswahl und relevante Schutzmeldungen zugänglich halten. Netzladespuren erfordern Administratorrechte und eine aktive Zuordnung zu Eintrag und Speicher. Die Schaltanzeige muss bestätigten Stillstand, offene Aktionen, Erreichbarkeit, aktuelle Leistungsabweichung und gespeicherte Leistungswarnungen unterscheiden. Gerätemeldungen müssen die fehlende Rückmeldung oder Messung konkret benennen und bei einer Leistungsabweichung den verfügbaren Soll- und Istwert mit einem passenden nächsten Schritt zeigen.

**Abnahmekriterium** Die Suche nach einem gleichnamigen Gerät lässt eine offene Bestätigung eines anderen Geräts sichtbar. Ein Touch-Sprung übernimmt die Gerätekennung und den Zeitpunkt. Nach Rechteentzug oder Planverlust verschwinden unzulässige Spuren. Ein bestätigter Ruhezustand erzeugt keine offene Schaltmeldung. Relevante Schutzmeldungen und gespeicherte Abweichungen bleiben erkennbar. Fehlende Leistung bei einem inaktiven Gerät ist ein Hinweis. Ein laufendes Gerät ohne aktuelle Messung erhält eine Warnung. Ein schlafender Speicher erhält ohne tatsächlich ausstehenden Aktorauftrag keine Aufforderung zur wiederkehrenden Handbestätigung. Bei ausstehender Schaltung ist keine konkurrierende SOC-Abfrage verfügbar.

**Quelle** [Seitenleiste](../F-PANEL.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [plan filter preserves protection and matching devices while touch, rights and unavailable plans change](../../tests/browser/panel-plan.spec.mjs#L166) · [plan charge tracks use only active administrator-visible storage of the current entry](../../tests/frontend/panel-plan.test.mjs#L162) · [German planning and overview fit narrow layouts and keep their absolute minimum and selection](../../tests/browser/panel-plan.spec.mjs#L290) · [test_recommendation_only_input_diagnostics_preserve_unknown_feedback](../../tests/ha/test_load_switching.py#L5648) · [overview shows total AC load and separate PSU input without duplicate idle warnings](../../tests/browser/panel.spec.mjs#L1247) · [an inactive missing meter is information, a running loss or a measured deviation remains a warning](../../tests/frontend/panel-status.test.mjs#L74) · [idle off storage is quiet without clearing genuine protection or changing feed-in readiness](../../tests/frontend/panel-status.test.mjs#L37) · [two explicitly offline appliance sources differ from lost running telemetry and a device error](../../tests/frontend/panel-status.test.mjs#L191)

**Anwendungsfälle** [UC-0076](#uc-0076)

**Primäre ADR** [ADR-126](#adr-126)

<a id="bm-bet-164"></a>
#### BM-BET-164 · Belegte Energieflüsse und Speicherstände

[Quelle](06-betrieb.md#bm-bet-164)

**Vertrag** Die Übersicht muss die Flussrichtung aus den verfügbaren Messungen bestimmen, die Tagesbilanz sowie nächste Ereignisse zeigen und gespeicherte Beobachtungen von aktuellen Ladeständen unterscheiden. Alternative Messungen müssen eindeutig der jeweiligen AC- oder DC-Grenze zugeordnet sein. Die 48-V-Seite zeigt die Spannung am Batterieanschluss. Für 24 V darf eine separate Spannungsmessung zugeordnet werden. Jede belegte Messgrenze muss ihre Richtung unabhängig von einer Messung auf der Gegenseite zeigen. Eine Zuordnung einzelner Quellen zu Verbrauchern unterbleibt. Übersicht und Planung stellen je Energieart die Messung seit HA-Ortsmitternacht, die Restprognose und die erwartete Tagessumme gegenüber.

**Abnahmekriterium** Ein saldierter Netzsensor hat Vorrang. Ersatzweise müssen beide Richtungen vorliegen. Falsche Einheiten und veraltete Messungen bleiben unberücksichtigt. Eine neue HA-Meldung mit unverändertem Wert zählt nur bei passender Rolle, Entität und letzter Zustandsänderung. Ohne passenden Zeitnachweis läuft die Messung regulär ab. Ein SOC von 0 % ist ein Messwert. Der letzte Stand eines schlafenden Speichers gilt nur für das passende Ziel. Die AC-Last gesamt einschließlich beider Netzteile stammt aus einem entsprechend zugeordneten Gesamtlastsensor oder aus Netzsaldo plus AC-Out minus AC-In plus separat belegter AC-Erzeugungsleistung. Der zugeordnete Netzsensor muss zum selben Messkreis gehören und dieselbe Quelle wie der saldierte Netzsensor sein. Die Zwischenbilanz wird vor Addition der AC-Erzeugung nicht gekappt. Allgemeine Solar- und Tagesverbrauchsrollen allein belegen die Messgrenze nicht. Aus 178 W Netz, 108 W AC-Erzeugung und 20 W Nettoaufnahme des Wechselrichters folgen 266 W AC-Last gesamt. Nur bei vollständigen, eindeutigen und stimmigen AC-Eingangswerten aller konfigurierten Netzteile lässt sich der AC-Hausverbrauch bestimmen. Bei insgesamt 266 W und gemessenen Eingängen von 34 W und 0 W bleiben 232 W. Jedes Netzteil speist nur seine eigene Schiene. Der DC/DC-Wandler führt von 48 V zu 24 V. Eingänge und Ausgänge erfordern getrennte Leistungsmessungen. Eine bestätigte Schaltstellung ersetzt keine Leistungsmessung. Bei vollständigen Messungen ergeben die Ausgänge des 24-V-Netzteils und des Wandlers zusammen die 24-V-Last. Die 48-V-Last entspricht der Abgabe des 48-V-Netzteils plus Austausch minus Wandlereingang. Fehlt ein DC-Beitrag, kann die Last anhand der gemessenen Gegenseite und hinterlegter Wirkungsgrade geschätzt werden. Frisch bestätigtes AUS darf als geschätzter Nullbeitrag am DC-Pfad verwendet werden. Eine fehlende AC-Aufnahme lässt sich daraus nicht ableiten. Schätzungen werden sichtbar gekennzeichnet und ergeben keinen Pfeil für eine gemessene Leistung. Negative gemessene Summen bleiben als Widerspruch erkennbar; unplausible Schätzungen bleiben offen. Positiver DC-Austausch führt vom Batterieanschluss zum 48-V-Kreis. Bei −15 W Austausch und 0 W Batteriesaldo fließen 15 W zum Anschluss, die Batterie bleibt in Ruhe. Feste Pfeile zeigen die Richtung, Punkte bewegen sich abhängig von der Leistung. Reduzierte Bewegung erhält die Pfeile. Bei 0 W, ungültigen oder widersprüchlichen Messungen bleibt der betroffene Abschnitt ohne Bewegung. Pfeile und Einzelmesswerte bleiben auf belegte Leitungsabschnitte beschränkt. Für die Spannungsanzeige zählen getrennte, lesbare und höchstens 30 Sekunden alte Messwerte in V oder mV einschließlich gemessener 0 V. Die Batteriespannung wird als solche beschriftet. Spannung allein belegt keinen Strompfeil. Ein Archivmittel erfordert vollständige Zeitabdeckung, realisierte Zähler verwenden die bestehenden Tageswerte. Die Tagessumme setzt passende Mess- und Restwerte desselben Ortskalendertags voraus. Die Restprognose beginnt am bereits erfassten Messabschluss, falls dieser nach Planbeginn liegt. Die Lastsumme erfordert eindeutige Zähler und durchgehende Zeitabdeckung aller einbezogenen Einzellasten. Eine fehlende oder unzureichend belegte Teilspanne bleibt mit Grund sichtbar. Die Tagesbilanz läuft an HA-Ortsmitternacht auch ohne neuen Plan oder Messwert ab.

**Quelle** [Seitenleiste](../F-PANEL.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [power flow uses measured signed watts once and withholds stale or assumed data](../../tests/frontend/panel.test.mjs#L81) · [sleeping battery observations stay distinct from live SOC, forecasts and another order](../../tests/frontend/panel.test.mjs#L127) · [overview uses measured SOC, hides absent functions and retains a renamed or removed device](../../tests/browser/panel.spec.mjs#L160) · [real HA sidebar opens the versioned panel and retains navigation across reload](../../tests/browser/panel-ha.spec.mjs#L53) · [test_inventory_live_roles_and_ordered_members_survive_missing_plan](../../tests/ha/test_panel.py#L194) · [overview shows total AC load and separate PSU input without duplicate idle warnings](../../tests/browser/panel.spec.mjs#L1247) · [AC load requires distinct fresh signed sources and explicitly metered AC generation](../../tests/frontend/panel-status.test.mjs#L262) · [test_recorder_closes_interval_with_previous_plan_on_activation](../../tests/ha/test_operation_recorder.py#L274) · [today separates booked amounts from forecast, handles repeated local hours and never totals gaps](../../tests/frontend/panel-plan.test.mjs#L205) · [an open balance expires at HA midnight without waiting for another plan or meter event](../../tests/browser/panel.spec.mjs#L1891) · [supply balances separate the signed shunt from battery power and split both PSU inputs once](../../tests/frontend/supply-flow.test.mjs#L85) · [partial paths never use a switch or an hourly estimate as a missing meter](../../tests/frontend/supply-flow.test.mjs#L119) · [power and feedback expire on their own clocks and reject invalid evidence](../../tests/frontend/supply-flow.test.mjs#L141) · [conflicting directions, duplicate meters and impossible sums isolate only the affected paths](../../tests/frontend/supply-flow.test.mjs#L583) · [only current independent power publications can restore a rejected DC measurement](../../tests/frontend/supply-flow.test.mjs#L672) · [test_inventory_counter_never_proves_psu_power](../../tests/ha/test_panel.py#L820) · [circuit arrows distinguish AC branches, the shunt, and individually metered converter sides](../../tests/browser/panel.spec.mjs#L1494) · [circuit labels and arrowheads fit narrow and wide layouts in either language](../../tests/browser/panel.spec.mjs#L1650) · [overview refreshes only matching HA report times and stops on navigation](../../tests/browser/panel.spec.mjs#L1734) · [power particles speed up without restarting and expire independently of reduced motion](../../tests/browser/panel.spec.mjs#L1579) · [AC readings and balances reject reused meters except for grid and PV aliases](../../tests/frontend/supply-flow.test.mjs#L627) · [decimal balance roundoff cannot create a fictitious flow or conceal a real deficit](../../tests/frontend/supply-flow.test.mjs#L773) · [unchanged HA readings require a recent report for the same role, entity and state version](../../tests/frontend/supply-flow.test.mjs#L720) · [test_inventory_power_reports_follow_identical_samples_and_grants](../../tests/ha/test_panel.py#L685) · [test_inventory_preserves_dc_boundaries_on_conflicting_bindings](../../tests/ha/test_panel.py#L607) · [DC load estimates respect independent inputs, confirmed off paths and measured zero](../../tests/frontend/supply-flow.test.mjs#L806) · [test_inventory_live_load_sources_and_efficiencies_follow_permissions](../../tests/ha/test_panel.py#L393) · [rail voltage uses fresh independent measurements and converts millivolts](../../tests/frontend/supply-flow.test.mjs#L857) · [test_inventory_rail_voltages_follow_permissions_and_live_binding](../../tests/ha/test_panel.py#L436)

**Anwendungsfälle** [UC-0074](#uc-0074)

**Primäre ADR** [ADR-127](#adr-127)

<a id="bm-bet-165"></a>
#### BM-BET-165 · Navigation und stabile Geräteauswahl

[Quelle](06-betrieb.md#bm-bet-165)

**Vertrag** Die Seite muss abhängig von Anlage und Zugriff die verfügbaren Bereiche anzeigen. Das Geräteverzeichnis muss nach Typ und Kaskade gliedern und auch gleich benannte Geräte über ihre stabile Kennung auffindbar machen. Ein Geräteblatt muss Status, zugeordnete Messwerte und Planung zeigen. Die eingebettete Planung ist auf die ausgewählte Last, ihre zugehörige Kaskade oder die gewählte Maschine begrenzt.

**Abnahmekriterium** Tastatur und Touch erreichen die verfügbaren Bereiche auf Deutsch und Englisch zwischen 320 und 1920 Pixeln einschließlich 200 % Zoom. Suche und Filter bleiben beim Zurückgehen aus dem Geräteblatt erhalten. Ein entfallenes Ziel führt mit Hinweis zur Liste. Bei Planverlust bleibt das Geräteblatt erreichbar. Die Detailplanung enthält keine globalen Ladeformulare.

**Quelle** [Seitenleiste](../F-PANEL.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [adaptive panel stays navigable with keyboard and touch across themes, widths and zoom](../../tests/browser/panel.spec.mjs#L324) · [device search preserves equal names and identity while the registry changes](../../tests/browser/panel.spec.mjs#L368) · [overview uses measured SOC, hides absent functions and retains a renamed or removed device](../../tests/browser/panel.spec.mjs#L160) · [late auxiliary cascade intervals remain linked and a removed last charging target returns to all devices](../../tests/browser/panel.spec.mjs#L1186) · [duplicate storage names show a bounded path before submitting and export cannot inflate the import margin](../../tests/browser/panel.spec.mjs#L476) · [circuit labels and arrowheads fit narrow and wide layouts in either language](../../tests/browser/panel.spec.mjs#L1650)

**Anwendungsfälle** [UC-0076](#uc-0076)

**Primäre ADR** [ADR-127](#adr-127)

<a id="bm-bet-166"></a>
#### BM-BET-166 · Ladeweg und Ladeziel

[Quelle](06-betrieb.md#bm-bet-166)

**Vertrag** Die Seite muss Administratoren bei der Netzladung die ausgewählte Batterie, den bekannten Ladeweg und die verfügbare Bezugsleistung zur Prüfung zeigen. Ein zum Ziel passender gespeicherter Speicherstand erscheint als letzter bekannter Wert mit Zeitangabe. Bei einem sicher gebundenen schlafenden Einzelspeicher ist die einmalige SOC-Abfrage für Administratoren am Speicher und in passenden Hinweisen zugänglich.

**Abnahmekriterium** In der Übersicht sind Gerätelink und Aktualisieren-Symbol getrennte Tippziele. Der lokalisierte Hinweis zur Abfrage erscheint bei Mauszeiger und Tastaturfokus. Escape schließt den Hinweis und lässt den Fokus auf der Taste. Erst eine bestätigte Aktion startet die Abfrage. Für B2 über B1 bleibt B2 das einzige Ziel. Fehlende Pfadteile werden nicht ergänzt. Export erhöht den Bezugsspielraum nicht. Meldungen und Planverlust erhalten Eingabe und Fokus. Nach Verlust der Administratorrechte verschwindet das Formular. Der archivierte Stand bleibt eine frühere Beobachtung. Eine aktuelle Meldung ersetzt ihn in der Anzeige. Die Ladefreigabe erfordert den vorgesehenen Auftragsablauf. Ausstehende Abfrage, begrenzte Messdauer und Grund einer fehlenden Freigabe beziehen sich auf das gewählte Ziel. Der Bestätigungsdialog erklärt, dass eine Rückstellung bei ausstehender sicherer Schalterrückmeldung länger dauern kann. Der Dienst prüft die Freigabe beim Aufruf erneut.

**Quelle** [Seitenleiste](../F-PANEL.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [charging B2 through B1 keeps its draft and focus through live updates and a lost plan](../../tests/browser/panel.spec.mjs#L228) · [duplicate storage names show a bounded path before submitting and export cannot inflate the import margin](../../tests/browser/panel.spec.mjs#L476) · [inactive grid charge keeps the last reported SOC and time apart from live readings](../../tests/browser/grid-charge.spec.mjs#L419) · [storage wake requires an eligible individual path, permission and confirmation, and waits for telemetry](../../tests/browser/panel.spec.mjs#L1779)

**Anwendungsfälle** [UC-0077](#uc-0077), [UC-0079](#uc-0079)

**Primäre ADR** [ADR-128](#adr-128)

<a id="bm-bet-167"></a>
#### BM-BET-167 · Betrieb und Rückmeldung

[Quelle](06-betrieb.md#bm-bet-167)

**Vertrag** Betriebsaktionen müssen sich nach den Steuerrechten richten, die gewählte Entität und die Aktion eindeutig und lokalisiert benennen und die Bestätigung des Aufrufs von der anschließenden Rückmeldung unterscheiden. Binäre Funktionen müssen bestätigten Zustand und Bedienbarkeit per Tastatur und Touch als Schalter anbieten. Einmalige Aktionen verwenden Schaltflächen. Manuelle Eingangs- und Ausgangsbefehle verlangen die bestätigte Geräteübergabe und eindeutige Aktorbindung. Der Aktormodus `shared` allein darf weder die Übernahme noch die Bedienung sperren. Der manuelle AC-Ausgang erlaubt einen direkten Gegenbefehl vor der Rückmeldung. Eine frische Zielmeldung bestätigt den AC-Ausgang auch bei noch laufendem Dienst. Bis zum Dienstende bleiben konkurrierende Schaltaufrufe gesperrt. Verspätete passende Rückmeldungen beenden den zugehörigen Zeitfehler. Eine manuelle Übergabe allein gilt nicht als Geräteausfall. Vor einer Trennung bei aktivem AC-Ausgang muss der Betreiber das Versorgungsrisiko bestätigen. Unbekannte konfigurierte Ausgangszustände sperren das Trennen. Ladeaufträge verlangen Automatik. Eine zugeordnete Programmauswahl darf nur bei bestätigtem Stillstand bedient werden.

**Abnahmekriterium** Abbrechen sendet keinen Befehl. Nach Bestätigung geht genau ein Schaltaufruf an das gewählte Ziel. Ablehnung oder ausbleibende Meldung geben die Bedienung mit Hinweis wieder frei. Es gibt keinen automatischen Wiederholungsversuch. Der zugängliche Schalterzustand wechselt nach HA-Rückmeldung. Die Bestätigung einer Bedienaktion löst allein keinen Zustandswechsel in der Anzeige aus.

**Quelle** [Seitenleiste](../F-PANEL.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [switch requests wait for actual feedback and require confirmation before dispatch](../../tests/browser/panel.spec.mjs#L299) · [rejected and unconfirmed cascade activations unlock safely without retrying](../../tests/browser/panel.spec.mjs#L595) · [charging B2 through B1 keeps its draft and focus through live updates and a lost plan](../../tests/browser/panel.spec.mjs#L228) · [all entity control roles have distinct localized labels](../../tests/frontend/device-labels.test.mjs#L9) · [test_manual_feedback_is_bounded_and_device_local](../../tests/ha/test_device_control.py#L335) · [test_manual_switch_requires_current_authority_and_identity](../../tests/ha/test_device_control.py#L260) · [test_manual_takeover_separates_wake_output_and_charge](../../tests/ha/test_device_control.py#L188) · [test_program_selection_only_for_idle_configured_appliance](../../tests/ha/test_device_control.py#L677) · [appliance program selection uses authorized idle controls and reports rejection in English](../../tests/browser/panel.spec.mjs#L1074) · [grid charging stays gated by upstream mode while cancellation remains available](../../tests/browser/panel.spec.mjs#L1034) · [manual device controls require feedback and confirm the risk of switching the socket](../../tests/browser/panel.spec.mjs#L712) · [test_manual_cascade_guards_the_entire_power_path](../../tests/ha/test_device_control.py#L712) · [pending handover can be saved again from operations with a current binding](../../tests/browser/panel.spec.mjs#L982) · [test_manual_output_acknowledges_before_service_finishes](../../tests/ha/test_device_control.py#L492) · [test_manual_output_keeps_reservations_on_cancel](../../tests/ha/test_device_control.py#L764) · [test_manual_output_rejects_unconfirmed_or_invalid_feedback](../../tests/ha/test_device_control.py#L602)

**Anwendungsfälle** [UC-0078](#uc-0078)

**Primäre ADR** [ADR-129](#adr-129)

<a id="bm-bet-168"></a>
#### BM-BET-168 · Sitzungswechsel und Rechteentzug

[Quelle](06-betrieb.md#bm-bet-168)

**Vertrag** Panel, Karten und Geräteeditor müssen beim Wechsel von Konto, Rolle oder Verbindung geschützte Inhalte und ausstehende Antworten der vorigen Sitzung verwerfen. Ein Rechteentzug muss auch bei unveränderten Sensorzuständen wirken.

**Abnahmekriterium** Nach Entzug der Freigabe verschwinden Lernhistorie, fremde Quellen, betroffene Leistungsflüsse und Gerätezustände sowie alte Empfehlungen. Nur die geöffnete Übersicht fragt zusätzliche Meldezeiten ab. Beim Verlassen der Seite oder Wechsel des Inventars verfallen bisherige Abfragen. Ein verweigerter Geräteabruf darf keinen alten Verlauf als Ersatz zeigen. Eine verspätete Antwort kann weder den neuen Bestand noch die aktuelle Geräteansicht überschreiben.

**Quelle** [Seitenleiste](../F-PANEL.md#spezifikation-und-abnahme)

**Stand** B/L

**Prüfhinweis** [inventory sharing discards obsolete responses, disconnected data and earlier permissions](../../tests/frontend/panel.test.mjs#L9) · [full cards and editor discard old sessions, delayed history and revoked sources without a sensor change](../../tests/browser/compact.spec.mjs#L457) · [compact fallback retains live readings and drops recommendations on invalidation and user change](../../tests/browser/compact.spec.mjs#L273) · [filtered inventories hide removed branches and preserve independent authorized measurements](../../tests/frontend/supply-flow.test.mjs#L539) · [only current independent power publications can restore a rejected DC measurement](../../tests/frontend/supply-flow.test.mjs#L672) · [test_inventory_supply_read_permissions](../../tests/ha/test_panel.py#L753) · [circuit arrows distinguish AC branches, the shunt, and individually metered converter sides](../../tests/browser/panel.spec.mjs#L1494) · [overview refreshes only matching HA report times and stops on navigation](../../tests/browser/panel.spec.mjs#L1734) · [test_inventory_power_reports_follow_identical_samples_and_grants](../../tests/ha/test_panel.py#L685) · [today fetch discards outdated grants and extends history only while active](../../tests/frontend/plan-history.test.mjs#L101) · [today waits for new inventory rights even when the planning tab changes](../../tests/browser/panel.spec.mjs#L2020)

**Anwendungsfälle** [UC-0074](#uc-0074), [UC-0075](#uc-0075), [UC-0077](#uc-0077), [UC-0078](#uc-0078)

**Primäre ADR** [ADR-130](#adr-130)

<a id="bm-bet-169"></a>
#### BM-BET-169 · Ersatzwert für Leistung in der Live-Anzeige

[Quelle](06-betrieb.md#bm-bet-169)

**Vertrag** Die Anzeige muss eine belegte längere Lücke einer zugeordneten Momentan-Leistungsquelle mit gekennzeichneten 0 W darstellen.

**Abnahmekriterium** Nach mindestens 180 Sekunden mit `unknown` oder `unavailable` erscheint ≈ 0 W. Ein gültiger Nullwert ohne weitere Meldung wird erst nach Ablauf der Rollenfrische und der 180 Sekunden zum Ersatzwert. Eine frische Messung gilt sofort. Abgeleitete Werte übernehmen die Kennzeichnung, echte Flüsse an unabhängigen Messstellen bleiben sichtbar. Fehlende Zuordnungen, ungültige Einheiten, widersprüchliche Zustände, Spannung und SOC erhalten keinen Leistungsschätzwert.

**Quelle** [Live-Energiefluss](../F-PANEL.md#energiefluss-und-speicherbedienung-ab-0890)

**Stand** B/L

**Prüfhinweis** [configured power gaps start at 180 seconds and fresh zero or signed power recovers immediately](../../tests/frontend/supply-flow.test.mjs#L210) · [power fallback rejects unproven gaps, invalid readings and crossed boundaries](../../tests/frontend/supply-flow.test.mjs#L266) · [power estimates mark their derived loads and leave independently measured paths intact](../../tests/frontend/supply-flow.test.mjs#L308) · [battery, surplus load and appliance rows show fallback power without inferring an operating state](../../tests/frontend/supply-flow.test.mjs#L473) · [solar outage estimates appear after three minutes and recover to measured flows](../../tests/browser/panel.spec.mjs#L1401)

**Anwendungsfälle** [UC-0080](#uc-0080)

**Primäre ADR** [ADR-131](#adr-131)

<a id="bm-bet-170"></a>
#### BM-BET-170 · Ersatzzeiten separat auswerten

[Quelle](06-betrieb.md#bm-bet-170)

**Vertrag** Die Betriebsdiagnose muss belegte Abschnitte mit ausgefallener Leistungsmessung ab der Ersatzfrist je Quelle getrennt von tatsächlichen Messungen ausweisen.

**Abnahmekriterium** Der Bericht führt Ersatzstunden und die zugehörige Planenergie separat. Messdauer und erfasste Istenergie behalten ihre Bedeutung. Neustart, Quellwechsel und unbelegte Archivlücken begrenzen die Ersatzzeit. Die allgemeine Planentität erhält die neuen Ersatzstatistiken nicht.

**Quelle** [Betriebsaufzeichnung](../F-OPERATION-HISTORY.md)

**Stand** B/L

**Prüfhinweis** [test_power_zero_fallback_is_separate_from_measured_plan_comparison](../../tests/ha/test_operation_history.py#L153) · [test_power_zero_fallback_respects_observation_and_restart_boundaries](../../tests/ha/test_operation_history.py#L177) · [test_power_fallback_keeps_raw_sample_and_admin_only_evidence](../../tests/ha/test_operation_recorder.py#L95) · [test_archive_rejects_malformed_power_fallback_provenance](../../tests/ha/test_operation_history.py#L210)

**Anwendungsfälle** [UC-0080](#uc-0080)

**Primäre ADR** [ADR-131](#adr-131)

<a id="bm-bet-171"></a>
#### BM-BET-171 · Ersatzbedarf ohne Schaltfreigabe

[Quelle](06-betrieb.md#bm-bet-171)

**Vertrag** Die Planung muss die 0-W-Ersatzleistung einer sicher inaktiven Überschusslast kennzeichnen. Die Schaltfreigabe und der Schutz müssen weiterhin ihre echten Eingänge prüfen.

**Abnahmekriterium** Nach 180 Sekunden Ausfall kann die inaktive Last mit Quelle `sensor_absence` und Ersatzbedarf 0 W aus der Belegung herausfallen. Eine noch laufende Last behält Bedarf und Mindestlaufzeit. Ungelöste Schaltung und Kaskadenpfade behalten ihre Planungsmessgrenzen. Die Planung des Aufweckens eines Speichers behält dessen Leistungsgrenzen. Rohmessung und Sollwertdiagnose bleiben getrennt von der Ersatzschätzung.

**Quelle** [Ersatzwerte](../BATTERY_MANAGER_GUIDE.md#ersatzwerte-bei-fehlender-leistungsmessung)

**Stand** B/L

**Prüfhinweis** [test_long_power_outage_is_estimated_in_plan_without_load_authority](../../tests/ha/test_coordinator.py#L1303) · [test_power_outage_estimate_keeps_raw_state_and_rejects_other_quantities](../../tests/ha/test_source_health.py#L65) · [test_grid_expectation_source_health_matches_measurement_roles](../../tests/ha/test_source_health.py#L170)· [test_planning_power_precedence_measured_learned_nominal](../../tests/core/test_optimize.py#L1397)· [grid charging margin requires measured grid power](../../tests/browser/panel.spec.mjs#L266)

**Anwendungsfälle** [UC-0080](#uc-0080)

**Primäre ADR** [ADR-131](#adr-131)

<a id="bm-bet-172"></a>
#### BM-BET-172 · Bidirektionale AC-Leistung des Wechselrichters

[Quelle](06-betrieb.md#bm-bet-172)

**Vertrag** Der Wechselrichter muss im Energiefluss einen eigenen Knoten mit AC- und DC-Anschluss haben. Der AC-Pfad muss die Richtung der gemessenen Nettoleistung zeigen.

**Abnahmekriterium** Getrennte aktuelle Portmessungen ergeben AC-In minus AC-Out. Ein positiver Wert zeigt vom AC-Verteiler zum Wechselrichter, ein negativer zurück. Bei 0 W oder einer unbelegten Portmessung entfällt der Richtungspfeil. Die Batterie zeigt eigenen Ladestand und eigene Leistung. Der 48-V-Austausch bleibt unabhängig. Die Ansicht zeigt in beiden Richtungen feste Pfeile und bewegte Punkte. Bei reduzierter Bewegung bleiben die Pfeile erkennbar.

**Quelle** [Energiefluss jetzt](../BATTERY_MANAGER_GUIDE.md#energiefluss-jetzt)

**Stand** B/L

**Prüfhinweis** [inverter AC net power shows both directions and measured zero independently of battery and shunt](../../tests/frontend/supply-flow.test.mjs#L378) · [missing, stale, estimated or shared AC ports never show inverter power or a direction](../../tests/frontend/supply-flow.test.mjs#L420) · [AC ports expose an inverter even without rails and a minimal battery keeps its original path](../../tests/frontend/supply-flow.test.mjs#L455) · [inverter reverses measured AC flow and keeps the separate battery flow](../../tests/browser/panel.spec.mjs#L1439) · [circuit labels and arrowheads fit narrow and wide layouts in either language](../../tests/browser/panel.spec.mjs#L1650)

**Anwendungsfälle** [UC-0074](#uc-0074)

**Primäre ADR** [ADR-127](#adr-127)

<a id="teil-3"></a>
## Architekturentscheidungen

<a id="adr-001"></a>
#### ADR-001 · Ein HA-Haupteintrag

[Quelle](entscheidungen.md)

**Status** Aktiv dokumentiert · fachliche Validierung offen

**Kontext** **Ein HA-Haupteintrag.** Ein Netzanschluss braucht eine eindeutige Steuerung.

**Alternativen** Mehrere aktive Haupteinträge derselben Domain betreiben.

**Beschluss** Ein Netzanschluss braucht eine eindeutige Steuerung. HACS installiert das Paket. Home Assistant lädt die Integration und der Einrichtungsdialog legt die Anlage an.

**Folgen** Der Dialog sperrt weitere Haupteinträge. Die Installation bleibt separat nachzuweisen.

**Grundlage** [BM-ANL-001](01-anlage.md#bm-anl-001) · [BM-ANL-002](01-anlage.md#bm-anl-002)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-001)

**Betroffene Regeln** [BM-ANL-001](#bm-anl-001), [BM-ANL-002](#bm-anl-002), [BM-ANL-003](#bm-anl-003)

**Implementierung** [`async_setup_entry`](../../custom_components/battery_manager/__init__.py#L364), [`BatteryManagerConfigFlow.async_step_control`](../../custom_components/battery_manager/config_flow.py#L1334), [`BatteryManagerConfigFlow.async_step_user`](../../custom_components/battery_manager/config_flow.py#L1161)

<a id="adr-002"></a>
#### ADR-002 · Geräte nach Untereintrag

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Geräte nach Untereintrag.** HA muss Gerätestatus und Ausrüstung zuordnen können.

**Alternativen** Alle Entitäten einem gemeinsamen Geräteobjekt zuordnen.

**Beschluss** HA muss Gerätestatus und Ausrüstung zuordnen können. Entitäten folgen der Identität ihrer Untereinträge.

**Folgen** Nur eingerichtete Stützpfade erhalten Sensoren. Beim Entfernen eines Untereintrags oder nach einem fehlgeschlagenen Aufbau müssen Zuordnungen und Beobachter bereinigt werden.

**Grundlage** [BM-ANL-004](01-anlage.md#bm-anl-004) · [BM-ANL-005](01-anlage.md#bm-anl-005)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-002)

**Betroffene Regeln** [BM-ANL-004](#bm-anl-004), [BM-ANL-005](#bm-anl-005)

**Implementierung** [`async_setup_entry`](../../custom_components/battery_manager/__init__.py#L364), [`async_unload_entry`](../../custom_components/battery_manager/__init__.py#L559), [`async_setup_entry`](../../custom_components/battery_manager/binary_sensor.py#L42), [`async_add_by_subentry`](../../custom_components/battery_manager/entity.py#L19), [`ensure_devices`](../../custom_components/battery_manager/entity.py#L41)

<a id="adr-003"></a>
#### ADR-003 · Speicher abhängig vom Lasttyp konfigurieren

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Speicher abhängig vom Lasttyp konfigurieren.** Geschützte Durchleitung braucht eine unabhängige Ladefreigabe.

**Alternativen** Allen Lasten dieselben Speicherfelder anbieten.

**Beschluss** Geschützte Durchleitung braucht eine unabhängige Ladefreigabe. Der Speicherschritt wird typabhängig validiert.

**Folgen** Entfernte Felder bleiben leer und alte Anlagen erhalten kein implizites Nachladeziel.

**Grundlage** [BM-ANL-006](01-anlage.md#bm-anl-006) · [BM-ANL-023](01-anlage.md#bm-anl-023)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-003)

**Betroffene Regeln** [BM-ANL-006](#bm-anl-006), [BM-ANL-023](#bm-anl-023), [BM-ANL-024](#bm-anl-024), [BM-ANL-026](#bm-anl-026), [BM-LAST-031](#bm-last-031)

**Implementierung** [`SurplusLoadSubentryFlow._handle_basic`](../../custom_components/battery_manager/config_flow.py#L2125), [`SurplusLoadSubentryFlow.async_step_storage`](../../custom_components/battery_manager/config_flow.py#L2194), [`_validate_load_control`](../../custom_components/battery_manager/config_flow.py#L965), [`_loads`](../../custom_components/battery_manager/system_config.py#L146)

<a id="adr-004"></a>
#### ADR-004 · Kaskadentopologie vor dem Schreiben prüfen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Kaskadentopologie vor dem Schreiben prüfen.** Elektrische Reihenfolge und eindeutige Aktoren bestimmen die Gültigkeit der gesamten Kette.

**Alternativen** Verbindungen erst nach Speichern im Betrieb prüfen.

**Beschluss** Elektrische Reihenfolge und eindeutige Aktoren bestimmen die Gültigkeit der gesamten Kette.

**Folgen** Die Prüfung schließt geänderte Mitglieder ein, bevor Ränge oder Einträge wechseln.

**Grundlage** [BM-ANL-007](01-anlage.md#bm-anl-007) · [BM-ANL-025](01-anlage.md#bm-anl-025)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-004)

**Betroffene Regeln** [BM-ANL-007](#bm-anl-007), [BM-ANL-025](#bm-anl-025), [BM-ANL-027](#bm-anl-027), [BM-LAST-035](#bm-last-035)

**Implementierung** [`CascadeSubentryFlow._validate`](../../custom_components/battery_manager/config_flow.py#L2399), [`CascadeSubentryFlow._validate_entry`](../../custom_components/battery_manager/config_flow.py#L2403), [`SurplusLoadSubentryFlow._finish`](../../custom_components/battery_manager/config_flow.py#L1987), [`SystemConfig.__post_init__`](../../custom_components/battery_manager/core/model.py#L856)

<a id="adr-005"></a>
#### ADR-005 · Exklusiver Aktorbesitz

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Exklusiver Aktorbesitz.** Konkurrierende Pfade könnten einander abschalten.

**Alternativen** Konkurrierende Aktoren nach Reihenfolge der Befehle behandeln.

**Beschluss** Konkurrierende Pfade könnten einander abschalten. Ansprüche werden bei Einrichtung und vor Befehlen abgeglichen.

**Folgen** Altkonflikte sperren betroffene Lasten und erzeugen einen Reparaturhinweis.

**Grundlage** [BM-ANL-008](01-anlage.md#bm-anl-008) · [BM-ANL-009](01-anlage.md#bm-anl-009)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-005)

**Betroffene Regeln** [BM-ANL-008](#bm-anl-008), [BM-ANL-009](#bm-anl-009), [BM-ANL-010](#bm-anl-010), [BM-ENER-029](#bm-ener-029)

**Implementierung** [`actor_claims`](../../custom_components/battery_manager/actor_ownership.py#L45), [`actor_conflicts`](../../custom_components/battery_manager/actor_ownership.py#L80), [`blocked_load_ids`](../../custom_components/battery_manager/actor_ownership.py#L88), [`command_allowed`](../../custom_components/battery_manager/actor_ownership.py#L103), [`BatteryManagerCoordinator._reconcile_actor_ownership`](../../custom_components/battery_manager/coordinator.py#L4628)

<a id="adr-006"></a>
#### ADR-006 · Messstellen einzeln ersetzen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Messstellen einzeln ersetzen.** Beim Quellentausch bleibt der vorhandene Eintrag maßgeblich.

**Alternativen** Neuinstallation oder vollständige Eingabe aller Basisrollen verlangen.

**Beschluss** Beim Quellentausch bleibt der vorhandene Eintrag maßgeblich. Nur geänderte oder geleerte Rollen werden aktualisiert. Die drei optionalen Leistungsmesser für DC-Austausch und Wandler sind reine Anzeigequellen. Ihr Wechsel lässt Steuerung und Lernprofil in Betrieb.

**Folgen** Tagesprognosen genügen und unabhängige Einstellungen bleiben erhalten.

**Grundlage** [BM-ANL-011](01-anlage.md#bm-anl-011) · [BM-ANL-012](01-anlage.md#bm-anl-012)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-006)

**Betroffene Regeln** [BM-ANL-011](#bm-anl-011), [BM-ANL-012](#bm-anl-012), [BM-ANL-013](#bm-anl-013), [BM-ANL-014](#bm-anl-014), [BM-ANL-028](#bm-anl-028), [BM-SIG-015](#bm-sig-015)

**Implementierung** [`BatteryManagerConfigFlow.async_step_reconfigure`](../../custom_components/battery_manager/config_flow.py#L1194), [`BatteryManagerOptionsFlow.async_step_init`](../../custom_components/battery_manager/config_flow.py#L1437), [`_display_meter_valid`](../../custom_components/battery_manager/config_flow.py#L283), [`_power_schema_fields`](../../custom_components/battery_manager/config_flow.py#L654), [`_support_meter_errors`](../../custom_components/battery_manager/config_flow.py#L311), [`update_display`](../../custom_components/battery_manager/panel.py#L86)

<a id="adr-007"></a>
#### ADR-007 · Betriebsgrenzen im Dialog validieren

[Quelle](entscheidungen.md)

**Status** Aktiv dokumentiert · Fachstatus je Regel

**Kontext** **Betriebsgrenzen im Dialog validieren.** Widersprüchliche Schwellen können Schutz und Freigabe gleichzeitig auslösen.

**Alternativen** Widersprüchliche Werte erst bei der Ausführung abfangen.

**Beschluss** Widersprüchliche Schwellen können Schutz und Freigabe gleichzeitig auslösen. Der Dialog prüft Reihenfolgen und Einspeisevoraussetzungen.

**Folgen** Fehlerhafte Werte gelangen nicht in die Steuerung.

**Grundlage** [BM-ANL-015](01-anlage.md#bm-anl-015) · [BM-ANL-016](01-anlage.md#bm-anl-016) · [BM-ANL-018](01-anlage.md#bm-anl-018)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-007)

**Betroffene Regeln** [BM-ANL-015](#bm-anl-015), [BM-ANL-016](#bm-anl-016), [BM-ANL-017](#bm-anl-017), [BM-ANL-018](#bm-anl-018), [BM-ANL-019](#bm-anl-019)

**Implementierung** [`_validate_feedin`](../../custom_components/battery_manager/config_flow.py#L898), [`_validate_pv_windows`](../../custom_components/battery_manager/config_flow.py#L537), [`_validate_soc_bounds`](../../custom_components/battery_manager/config_flow.py#L517), [`_validate_support_hysteresis`](../../custom_components/battery_manager/config_flow.py#L565)

<a id="adr-008"></a>
#### ADR-008 · Versionierte Konfigurationsmigration

[Quelle](entscheidungen.md)

**Status** Aktiv dokumentiert · fachliche Validierung offen

**Kontext** **Versionierte Konfigurationsmigration.** Alte Anlagen können relative Schwellen enthalten.

**Alternativen** Alle Altwerte durch neue Standardwerte ersetzen.

**Beschluss** Alte Anlagen können relative Schwellen enthalten. Fehlen alle vier absoluten Eskalationsschwellen, leitet die Migration den Satz aus den bisherigen Anlageneinstellungen ab.

**Folgen** Bereits eine explizite Vorgabe verhindert die Ableitung des ganzen Satzes. Eine zukünftige Hauptversion wird abgelehnt.

**Grundlage** [BM-ANL-020](01-anlage.md#bm-anl-020) · [BM-ANL-021](01-anlage.md#bm-anl-021)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-008)

**Betroffene Regeln** [BM-ANL-020](#bm-anl-020), [BM-ANL-021](#bm-anl-021), [BM-ANL-022](#bm-anl-022)

**Implementierung** [`async_migrate_entry`](../../custom_components/battery_manager/__init__.py#L703)

<a id="adr-009"></a>
#### ADR-009 · PV-Tagesanker nach Herkunft und Datum

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **PV-Tagesanker nach Herkunft und Datum.** Rollierende Sensoren wechseln ihre Rolle.

**Alternativen** Nur die Bezeichnung heute oder morgen ohne Publikationsdatum verwenden.

**Beschluss** Rollierende Sensoren wechseln ihre Rolle. Der Cache bindet normierte Energie an Reihe und lokalen Zieltag.

**Folgen** Ersatz ist auf 72 Stunden begrenzt. Ohne heutigen Anker greift die Ausfallbehandlung.

**Grundlage** [BM-SIG-002](02-signale.md#bm-sig-002) · [BM-SIG-003](02-signale.md#bm-sig-003)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-009)

**Betroffene Regeln** [BM-PLAN-006](#bm-plan-006), [BM-PLAN-008](#bm-plan-008), [BM-SIG-002](#bm-sig-002), [BM-SIG-003](#bm-sig-003), [BM-SIG-004](#bm-sig-004)

**Implementierung** [`BatteryManagerCoordinator._get_forecasts`](../../custom_components/battery_manager/coordinator.py#L1432), [`BatteryManagerCoordinator._note_data_loss`](../../custom_components/battery_manager/coordinator.py#L1618), [`DailyPVCache.read`](../../custom_components/battery_manager/daily_pv.py#L64), [`_source`](../../custom_components/battery_manager/daily_pv.py#L39), [`forecast_energy_wh`](../../custom_components/battery_manager/daily_pv.py#L22)

<a id="adr-010"></a>
#### ADR-010 · Stundenpublikation vor Tagesmodell

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Stundenpublikation vor Tagesmodell.** Stunden und Quantile gehören zur selben Publikation.

**Alternativen** Stündliche Werte und ein statisches Tagesmodell gleichrangig behandeln.

**Beschluss** Stunden und Quantile gehören zur selben Publikation. Gültige Abschnitte haben Vorrang bei der Verteilung der Restenergie.

**Folgen** Lücken erhalten nur ihren Fensteranteil. Für Zukunftstage ohne Tagesmenge zählen allein belegte Stunden. Für heute ist der Tagesanker erforderlich.

**Grundlage** [BM-SIG-005](02-signale.md#bm-sig-005) · [BM-SIG-006](02-signale.md#bm-sig-006)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-010)

**Betroffene Regeln** [BM-PLAN-007](#bm-plan-007), [BM-PLAN-060](#bm-plan-060), [BM-SIG-005](#bm-sig-005), [BM-SIG-006](#bm-sig-006), [BM-SIG-007](#bm-sig-007)

**Implementierung** [`BatteryManagerCoordinator._get_pv_hourly`](../../custom_components/battery_manager/coordinator.py#L1846), [`BatteryManagerCoordinator._pv_publication_curves`](../../custom_components/battery_manager/coordinator.py#L1752), [`aggregate_hours`](../../custom_components/battery_manager/core/forecast_hours.py#L28), [`coverage_and_residual`](../../custom_components/battery_manager/core/forecast_hours.py#L48), [`_daily_shares`](../../custom_components/battery_manager/core/series.py#L114), [`_pv_wh_hourly`](../../custom_components/battery_manager/core/series.py#L187)

<a id="adr-011"></a>
#### ADR-011 · Widerruf der aufgenommenen Freigabe

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Widerruf der aufgenommenen Freigabe.** Während der Berechnung können Preis, Profil, PV, SOC oder Zeitgrenzen wechseln.

**Alternativen** Vorläufige Freigaben bis zum natürlichen Ablauf erhalten.

**Beschluss** Während der Berechnung können Preis, Profil, PV, SOC oder Zeitgrenzen wechseln. Die Veröffentlichung prüft die Aufnahme erneut.

**Folgen** Überholte Kopien und wartende Starts verlieren vor dem Folgeversuch ihre Berechtigung. Ein separat belegter Tagesexport bleibt höchstens im bisherigen Leistungs- und Zeitrahmen zulässig.

**Grundlage** [BM-SIG-008](02-signale.md#bm-sig-008) · [BM-ENER-350](04-energie.md#bm-ener-350)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-011)

**Betroffene Regeln** [BM-BET-062](#bm-bet-062), [BM-ENER-350](#bm-ener-350), [BM-ENER-354](#bm-ener-354), [BM-PLAN-100](#bm-plan-100), [BM-SIG-008](#bm-sig-008)

**Implementierung** [`BatteryManagerCoordinator._check_revision`](../../custom_components/battery_manager/coordinator.py#L4966), [`BatteryManagerCoordinator._plan_evidence_change`](../../custom_components/battery_manager/coordinator.py#L4943), [`BatteryManagerCoordinator._revoke_plan_authority`](../../custom_components/battery_manager/coordinator.py#L4415), [`BatteryManagerCoordinator._withdraw_invalid_pv_authority`](../../custom_components/battery_manager/coordinator.py#L4395), [`revoke_guarded_starts`](../../custom_components/battery_manager/load_actuation.py#L1133), [`PlanAuthority.revoke`](../../custom_components/battery_manager/plan_health.py#L191)

<a id="adr-012"></a>
#### ADR-012 · Messqualität je Rolle prüfen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Messqualität je Rolle prüfen.** Ein publizierter Wert kann physikalisch unbrauchbar sein.

**Alternativen** Ein gemeinsames Frische- und Werteprofil für sämtliche Messrollen verwenden.

**Beschluss** Ein publizierter Wert kann physikalisch unbrauchbar sein. Rollenprüfung und Energievergleich erkennen falsche Einheiten oder eingefrorenen SOC.

**Folgen** Nur für die Planung ist ein begrenzter SOC-Ersatz bis sechs Stunden zulässig.

**Grundlage** [BM-SIG-009](02-signale.md#bm-sig-009) · [BM-SIG-010](02-signale.md#bm-sig-010)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-012)

**Betroffene Regeln** [BM-ENER-066](#bm-ener-066), [BM-SIG-009](#bm-sig-009), [BM-SIG-010](#bm-sig-010), [BM-SIG-028](#bm-sig-028)

**Implementierung** [`BatteryManagerCoordinator._get_soc`](../../custom_components/battery_manager/coordinator.py#L1280), [`BatteryManagerCoordinator._update_house_soc_watchdog`](../../custom_components/battery_manager/coordinator.py#L1309), [`SocConsistencyMonitor.observe`](../../custom_components/battery_manager/soc_consistency.py#L134), [`normalized_measurement`](../../custom_components/battery_manager/source_health.py#L52), [`soc_percent`](../../custom_components/battery_manager/source_health.py#L32), [`source_health`](../../custom_components/battery_manager/source_health.py#L103)

<a id="adr-013"></a>
#### ADR-013 · Vollständige Live-AC-Bilanz

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Vollständige Live-AC-Bilanz.** Direkte Portmessung und Ersatz aus Hauslast und PV haben verschiedene Grenzen.

**Alternativen** Einzelne direkte Werte mit indirekten Ersatzwerten kombinieren.

**Beschluss** Direkte Portmessung und Ersatz aus Hauslast und PV haben verschiedene Grenzen. Jede konfigurierte direkte Rolle verlangt den vollständigen Messsatz.

**Folgen** Bei unvollständiger oder veralteter Messung entfällt der schnelle Messpfad. Die planmäßige Freigabe hat eigene Voraussetzungen.

**Grundlage** [BM-SIG-011](02-signale.md#bm-sig-011) · [BM-SIG-012](02-signale.md#bm-sig-012)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-013)

**Betroffene Regeln** [BM-ENER-036](#bm-ener-036), [BM-SIG-011](#bm-sig-011), [BM-SIG-012](#bm-sig-012), [BM-SIG-013](#bm-sig-013), [BM-SIG-014](#bm-sig-014)

**Implementierung** [`live_ac_decision`](../../custom_components/battery_manager/core/live_ac.py#L34), [`LiveACRuntime.measured_demand`](../../custom_components/battery_manager/live_ac.py#L177), [`LiveACRuntime.refresh`](../../custom_components/battery_manager/live_ac.py#L508)

<a id="adr-014"></a>
#### ADR-014 · Lieferleistung an die Quelle binden

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Lieferleistung an die Quelle binden.** Eine Schaltquittung belegt keine abgegebene Energie.

**Alternativen** Aus dem gemeldeten Schalterzustand die gelieferte Leistung ableiten.

**Beschluss** Eine Schaltquittung belegt keine abgegebene Energie. Das Messfenster gilt pro Quelle, Phase und Richtung.

**Folgen** Ein konfigurierter DC-Abgabemesser hat Vorrang. Unbelegte Lieferung bleibt unbekannt.

**Grundlage** [BM-SIG-016](02-signale.md#bm-sig-016) · [BM-SIG-017](02-signale.md#bm-sig-017)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-014)

**Betroffene Regeln** [BM-ENER-016](#bm-ener-016), [BM-ENER-042](#bm-ener-042), [BM-ENER-063](#bm-ener-063), [BM-SIG-016](#bm-sig-016), [BM-SIG-017](#bm-sig-017), [BM-SIG-018](#bm-sig-018)

**Implementierung** [`CascadeManager._handover`](../../custom_components/battery_manager/cascade_manager.py#L4438), [`CascadeManager._power_proven`](../../custom_components/battery_manager/cascade_manager.py#L4556), [`present_delivery_w`](../../custom_components/battery_manager/core/voltage_gate.py#L60), [`_Topology.from_owner`](../../custom_components/battery_manager/net_discharge.py#L214), [`PsuObservationCapture._observed_on_delivery`](../../custom_components/battery_manager/psu_observation.py#L496), [`PsuObservationCapture.capture`](../../custom_components/battery_manager/psu_observation.py#L545), [`PsuObservationCapture.expected48`](../../custom_components/battery_manager/psu_observation.py#L502)

<a id="adr-015"></a>
#### ADR-015 · Nettoentladung der Batterie belegen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Nettoentladung der Batterie belegen.** PV und Topologiewechsel verfälschen den Akkunachweis.

**Alternativen** Momentaufnahme oder AC-Portbilanz als Akku-Nettonachweis verwenden.

**Beschluss** PV und Topologiewechsel verfälschen den Akkunachweis. Gemeinsame Originalmeldungen müssen bei belegter Dunkelheit oder PV-Null vorliegen.

**Folgen** Der reguläre Nachweis braucht 30 Minuten und bleibt unabhängig von AC-Ports.

**Grundlage** [BM-SIG-019](02-signale.md#bm-sig-019) · [BM-SIG-020](02-signale.md#bm-sig-020)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-015)

**Betroffene Regeln** [BM-SIG-019](#bm-sig-019), [BM-SIG-020](#bm-sig-020), [BM-SIG-021](#bm-sig-021), [BM-SIG-022](#bm-sig-022)

**Implementierung** [`NetDischargeCapture._conditions`](../../custom_components/battery_manager/net_discharge.py#L744), [`NetDischargeCapture.publication`](../../custom_components/battery_manager/net_discharge.py#L794), [`_Episode.advance`](../../custom_components/battery_manager/net_discharge.py#L518), [`_certified_dark_until`](../../custom_components/battery_manager/net_discharge.py#L153)

<a id="adr-016"></a>
#### ADR-016 · Standortbezug als alternativer Nachweis

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Standortbezug als alternativer Nachweis.** Nur saldierter Bezug oberhalb des wirksamen Sollwerts ist aussagekräftig.

**Alternativen** Reinen positiven Netzbezug ohne passenden Bedarfs- und Batteriebeleg ansetzen.

**Beschluss** Der saldierte Bezug muss den größeren Wert aus null und wirksamem Sollwert um mehr als 50 W übersteigen. Hinzu kommen Batterieruhe und die Grenzen für Impulse.

**Folgen** Erst ein gemeinsames 1.800-Sekunden-Fenster qualifiziert die Projektion. Fehler bleiben je Rolle sichtbar.

**Grundlage** [BM-SIG-023](02-signale.md#bm-sig-023) · [BM-SIG-024](02-signale.md#bm-sig-024)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-016)

**Betroffene Regeln** [BM-ENER-060](#bm-ener-060), [BM-SIG-023](#bm-sig-023), [BM-SIG-024](#bm-sig-024), [BM-SIG-025](#bm-sig-025), [BM-SIG-027](#bm-sig-027)

**Implementierung** [`NetDischargeCapture._grid_conditions`](../../custom_components/battery_manager/net_discharge.py#L862), [`NetDischargeCapture._grid_publication`](../../custom_components/battery_manager/net_discharge.py#L911), [`_GridEpisode.advance_grid`](../../custom_components/battery_manager/net_discharge.py#L549), [`grid_measurement_health`](../../custom_components/battery_manager/net_discharge.py#L471)

<a id="adr-017"></a>
#### ADR-017 · Betriebsprognose nach dem Sicherheitsplan

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Betriebsprognose nach dem Sicherheitsplan.** Eine empirische Versorgungsschätzung darf keine Entnahme genehmigen. Die kleine Restentladung erhält einen eigenen Beleg für die Anzeige nach vollständiger Beobachtung.

**Alternativen** Erwartete Versorgung schon als Eingabe der Sicherheitsplanung verwenden.

**Beschluss** Eine empirische Versorgungsschätzung darf keine Entnahme genehmigen. Nur physisch vergleichbare Schritte erhalten nach erneuter Prüfung einen Beitrag. Für die vollständige Beobachtung mit geringer Restentladung nutzt die Anzeige die bereits im strengeren Nachweis verwendete 1-W-Messtoleranz und prüft konservative Entladung, Stromreserve und plausible AC-Aufnahme. Der reguläre Nachweis, Vergleichslernen und PV-Rückkehr verwenden ihre eigenen Grenzen.

**Folgen** Bei Widerruf gelten wieder konservative Kurve und zugehörige Defizitbilanz. Erneute Prüfung verlangt denselben Belegtyp. Ein Ersatz durch einen anderen Nachweis ist bei der Veröffentlichung eines bereits berechneten Plans unzulässig.

**Grundlage** [BM-SIG-026](02-signale.md#bm-sig-026) · [BM-ENER-061](04-energie.md#bm-ener-061)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-017)

**Betroffene Regeln** [BM-ENER-061](#bm-ener-061), [BM-ENER-062](#bm-ener-062), [BM-ENER-353](#bm-ener-353), [BM-SIG-026](#bm-sig-026)

**Implementierung** [`project_soc_with_net_battery_discharge`](../../custom_components/battery_manager/core/psu_expectation.py#L87), [`_matching_bands`](../../custom_components/battery_manager/core/psu_supply.py#L272), [`_return_power`](../../custom_components/battery_manager/core/psu_supply.py#L329), [`operating_supply`](../../custom_components/battery_manager/core/psu_supply.py#L520), [`OutlookLearning.update`](../../custom_components/battery_manager/outlook_learning.py#L100), [`OutlookReferences.match`](../../custom_components/battery_manager/outlook_learning.py#L284), [`SocOutlook._check_draw_end`](../../custom_components/battery_manager/soc_outlook.py#L1194), [`SocOutlook._low_draw_capture`](../../custom_components/battery_manager/soc_outlook.py#L1828), [`SocOutlook.capture`](../../custom_components/battery_manager/soc_outlook.py#L1494), [`SocOutlook.publish`](../../custom_components/battery_manager/soc_outlook.py#L1958), [`deficit_diagnostics`](../../custom_components/battery_manager/supply_diagnostics.py#L24)

<a id="adr-018"></a>
#### ADR-018 · Unabhängige Schutzstopps

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Unabhängige Schutzstopps.** Bei anhaltendem Pflichtdatenverlust oder hohem Netzbezug darf eine langsame Kaskade fremde Abschaltungen nicht verzögern.

**Alternativen** Unabhängige Schutzreaktion bis zum nächsten Plan verschieben.

**Beschluss** Bei anhaltendem Pflichtdatenverlust oder hohem Netzbezug darf eine langsame Kaskade fremde Abschaltungen nicht verzögern.

**Folgen** Erreichbare eigene Lasten werden unabhängig gestoppt. Innerhalb der Kaskade gilt ihre Abschaltfolge.

**Grundlage** [BM-SIG-029](02-signale.md#bm-sig-029) · [BM-LAST-023](05-verbraucher.md#bm-last-023)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-018)

**Betroffene Regeln** [BM-ENER-051](#bm-ener-051), [BM-LAST-023](#bm-last-023), [BM-SIG-029](#bm-sig-029)

**Implementierung** [`CascadeManager.async_safety_off`](../../custom_components/battery_manager/cascade_manager.py#L3466), [`CascadeManager.async_safety_off_active`](../../custom_components/battery_manager/cascade_manager.py#L3511), [`BatteryManagerCoordinator._execute_stale_load_shed`](../../custom_components/battery_manager/coordinator.py#L7803), [`BatteryManagerCoordinator._note_data_loss`](../../custom_components/battery_manager/coordinator.py#L1618), [`await_independent_stops`](../../custom_components/battery_manager/load_safety.py#L47), [`stop_unsafe_loads`](../../custom_components/battery_manager/load_safety.py#L247)

<a id="adr-019"></a>
#### ADR-019 · Unveränderliche Eingabe und reale Intervalle

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Unveränderliche Eingabe und reale Intervalle.** Alle Varianten brauchen dieselbe physische Basis.

**Alternativen** Eingänge während der Rechnung nachlesen und Zeit in nominellen Stunden zählen.

**Beschluss** Alle Varianten brauchen dieselbe physische Basis. Der Kern validiert IDs, Werte und Chronologie und teilt die gemeinsame Zeitachse.

**Folgen** Teilenergie folgt der realen Dauer bis zur lokalen Tagesgrenze. Gegenrechnungen sind reproduzierbar.

**Grundlage** [BM-PLAN-001](03-planung.md#bm-plan-001) · [BM-PLAN-002](03-planung.md#bm-plan-002)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-019)

**Betroffene Regeln** [BM-PLAN-001](#bm-plan-001), [BM-PLAN-002](#bm-plan-002), [BM-PLAN-003](#bm-plan-003), [BM-PLAN-058](#bm-plan-058)

**Implementierung** [`HourSlot.__post_init__`](../../custom_components/battery_manager/core/model.py#L958), [`PlanInputs.__post_init__`](../../custom_components/battery_manager/core/model.py#L1440), [`PlanResult.__post_init__`](../../custom_components/battery_manager/core/model.py#L1900), [`SystemConfig.__post_init__`](../../custom_components/battery_manager/core/model.py#L856), [`_slot_duration_hours`](../../custom_components/battery_manager/core/series.py#L26), [`build_slots`](../../custom_components/battery_manager/core/series.py#L364), [`slot_starts`](../../custom_components/battery_manager/core/series.py#L89), [`split_slot`](../../custom_components/battery_manager/core/simulation_steps.py#L20), [`calculate`](../../custom_components/battery_manager/planning_cycle.py#L83)

<a id="adr-020"></a>
#### ADR-020 · PV-Bänder nach Evidenz bewerten

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **PV-Bänder nach Evidenz bewerten.** Kollabierte Quantile können auf eine zu kurze Historie hinweisen.

**Alternativen** Ausschließlich pauschalen Unsicherheitsfaktor verwenden.

**Beschluss** Kollabierte Quantile können auf eine zu kurze Historie hinweisen. Das Modell ersetzt unbrauchbare Bänder je Intervall durch skalare Faktoren.

**Folgen** Stresspfad, oberer Speicherraumpfad und angezeigte Abdeckung beruhen auf derselben Bandprüfung. Die Anwendung der Stresskurve hängt vom Buchungsverfahren ab.

**Grundlage** [BM-PLAN-011](03-planung.md#bm-plan-011) · [BM-PLAN-061](03-planung.md#bm-plan-061)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-020)

**Betroffene Regeln** [BM-PLAN-011](#bm-plan-011), [BM-PLAN-061](#bm-plan-061), [BM-PLAN-062](#bm-plan-062), [BM-PLAN-063](#bm-plan-063)

**Implementierung** [`BatteryManagerCoordinator._quantile_coverage`](../../custom_components/battery_manager/coordinator.py#L1949), [`_ramped_stress_floors`](../../custom_components/battery_manager/core/planning_rules.py#L86), [`pv_windows`](../../custom_components/battery_manager/core/planning_rules.py#L208), [`effective_uncertainty`](../../custom_components/battery_manager/core/uncertainty.py#L51), [`quantile_band_slots`](../../custom_components/battery_manager/core/uncertainty.py#L26)

<a id="adr-021"></a>
#### ADR-021 · Verbrauchsquantile mit Reifegrad

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Verbrauchsquantile mit Reifegrad.** Wenige Messungen helfen dem Median früher als dem oberen Quantil.

**Alternativen** Profil erst bei voller Reife veröffentlichen oder aus wenigen Tagen vollständige Quantile bilden.

**Beschluss** Wenige Messungen helfen dem Median früher als dem oberen Quantil. Der Lerner gewichtet Beobachtungen nach Alter und Herkunft je Stunde.

**Folgen** Vorläufige, etablierte, beibehaltene und statische Werte bleiben unterscheidbar.

**Grundlage** [BM-PLAN-013](03-planung.md#bm-plan-013) · [BM-PLAN-014](03-planung.md#bm-plan-014)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-021)

**Betroffene Regeln** [BM-PLAN-013](#bm-plan-013), [BM-PLAN-014](#bm-plan-014), [BM-PLAN-015](#bm-plan-015), [BM-PLAN-085](#bm-plan-085)

**Implementierung** [`aggregate_bins`](../../custom_components/battery_manager/core/load_profile.py#L145), [`weighted_quantile`](../../custom_components/battery_manager/core/load_profile.py#L124), [`ProfileLearner._aggregate_profiles`](../../custom_components/battery_manager/history_profile.py#L1833), [`ProfileLearner._coverage_detail`](../../custom_components/battery_manager/history_profile.py#L2037), [`ProfileLearner._retain_unchanged_bins`](../../custom_components/battery_manager/history_profile.py#L1968)

<a id="adr-022"></a>
#### ADR-022 · Verbrauch an getrennten Messgrenzen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Verbrauch an getrennten Messgrenzen.** Geräte und Netzteile dürfen die Grundlast nicht doppelt erhöhen.

**Alternativen** AC- und DC-Verbrauch in einer gemeinsamen Messgrenze lernen.

**Beschluss** Geräte und Netzteile dürfen die Grundlast nicht doppelt erhöhen. Vollständige Zuflüsse und Abflüsse werden pro AC- und DC-Pfad korrigiert.

**Folgen** Eine Messlücke sperrt nur den betroffenen Pfad. Historische Netzteilbilanzen behalten ihre frühere Lesart.

**Grundlage** [BM-PLAN-075](03-planung.md#bm-plan-075) · [BM-PLAN-076](03-planung.md#bm-plan-076)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-022)

**Betroffene Regeln** [BM-ENER-012](#bm-ener-012), [BM-PLAN-075](#bm-plan-075), [BM-PLAN-076](#bm-plan-076), [BM-PLAN-077](#bm-plan-077), [BM-PLAN-093](#bm-plan-093)

**Implementierung** [`balance_day`](../../custom_components/battery_manager/core/load_profile.py#L61), [`clean_day`](../../custom_components/battery_manager/core/load_profile.py#L84), [`_settle_slot`](../../custom_components/battery_manager/core/psu_supply.py#L70), [`replay`](../../custom_components/battery_manager/core/replay.py#L154), [`ProfileLearner._fetch_days`](../../custom_components/battery_manager/history_profile.py#L2542), [`ProfileLearner._psu48_series`](../../custom_components/battery_manager/history_profile.py#L3286), [`ProfileLearner._psu_meter_series`](../../custom_components/battery_manager/history_profile.py#L3238), [`ProfileLearner._subtractions`](../../custom_components/battery_manager/history_profile.py#L3658)

<a id="adr-023"></a>
#### ADR-023 · Lokale Tagtypen und stündliche Ersatzwerte

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Lokale Tagtypen und stündliche Ersatzwerte.** Urlaub, Workday und lokale Stunde beeinflussen die zu erwartende Last.

**Alternativen** Gleiches Profil für alle Kalendertypen oder statischen Ersatz für den ganzen Tag wählen.

**Beschluss** Urlaub, Workday und lokale Stunde beeinflussen die zu erwartende Last. AC und DC werden getrennt ausgewählt.

**Folgen** Fehlende Stunden erhalten ihren vorgesehenen Ersatz. Leistung wird über die tatsächliche Dauer integriert.

**Grundlage** [BM-PLAN-078](03-planung.md#bm-plan-078) · [BM-PLAN-079](03-planung.md#bm-plan-079)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-023)

**Betroffene Regeln** [BM-PLAN-078](#bm-plan-078), [BM-PLAN-079](#bm-plan-079), [BM-PLAN-080](#bm-plan-080), [BM-PLAN-081](#bm-plan-081), [BM-PLAN-082](#bm-plan-082)

**Implementierung** [`BatteryManagerCoordinator._learned_series`](../../custom_components/battery_manager/coordinator.py#L4100), [`day_type`](../../custom_components/battery_manager/core/load_profile.py#L41), [`profile_value`](../../custom_components/battery_manager/core/load_profile.py#L225), [`build_slots`](../../custom_components/battery_manager/core/series.py#L364), [`ProfileLearner._update_future_daytypes`](../../custom_components/battery_manager/history_profile.py#L2256), [`ProfileLearner.planning_daytype`](../../custom_components/battery_manager/history_profile.py#L2294)

<a id="adr-024"></a>
#### ADR-024 · Lerndaten atomar an Quellen binden

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Lerndaten atomar an Quellen binden.** Ein abgebrochener Lernlauf darf neue Bindungen nicht mit alten Werten verbinden.

**Alternativen** Profil, Bindung und Erfolgszeit nacheinander unabhängig übernehmen.

**Beschluss** Ein abgebrochener Lernlauf darf neue Bindungen nicht mit alten Werten verbinden. Ein Arbeitsstand sammelt Änderungen.

**Folgen** Erfolgreich übernommene, aktuelle und passend gebundene Profile sind je Messpfad nutzbar. Fehlende Stunden erhalten ihren eigenen Rückfall.

**Grundlage** [BM-PLAN-083](03-planung.md#bm-plan-083) · [BM-PLAN-084](03-planung.md#bm-plan-084)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-024)

**Betroffene Regeln** [BM-PLAN-083](#bm-plan-083), [BM-PLAN-084](#bm-plan-084)

**Implementierung** [`ProfileLearner._binding_changed`](../../custom_components/battery_manager/history_profile.py#L992), [`ProfileLearner._commit_working_copy`](../../custom_components/battery_manager/history_profile.py#L929), [`ProfileLearner._learned_sources`](../../custom_components/battery_manager/history_profile.py#L1004), [`ProfileLearner._run_learning_working_copy`](../../custom_components/battery_manager/history_profile.py#L1414), [`ProfileLearner.async_load`](../../custom_components/battery_manager/history_profile.py#L649), [`ProfileLearner.profiles_for_planning`](../../custom_components/battery_manager/history_profile.py#L972)

<a id="adr-025"></a>
#### ADR-025 · Dynamischer Reservepuffer

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Dynamischer Reservepuffer.** Der Mehrverbrauch bis zum ersten PV-Überschuss hängt von den Entladeverlusten des Pfades ab.

**Alternativen** Nur feste Reserve oder gemeinsame Korrektur von Reserve und Netzteil-Schutzschwellen verwenden.

**Beschluss** Der Mehrverbrauch bis zum ersten PV-Überschuss hängt von den Entladeverlusten des Pfades ab. Die P80-P50-Differenz wird auf Speicherenergie umgerechnet.

**Folgen** Der Puffer bleibt begrenzt und fällt bei fehlender Evidenz auf einen festen Wert zurück. Netzteilschwellen bleiben unabhängig.

**Grundlage** [BM-PLAN-086](03-planung.md#bm-plan-086) · [BM-PLAN-087](03-planung.md#bm-plan-087)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-025)

**Betroffene Regeln** [BM-PLAN-086](#bm-plan-086), [BM-PLAN-087](#bm-plan-087), [BM-PLAN-088](#bm-plan-088), [BM-PLAN-089](#bm-plan-089), [BM-PLAN-090](#bm-plan-090)

**Implementierung** [`_validate_buffer_clamps`](../../custom_components/battery_manager/config_flow.py#L508), [`BatteryManagerCoordinator._consumption_uncertainty_snapshot`](../../custom_components/battery_manager/coordinator.py#L4051), [`BatteryManagerCoordinator._dynamic_buffer`](../../custom_components/battery_manager/coordinator.py#L4240), [`build`](../../custom_components/battery_manager/system_config.py#L312)

<a id="adr-026"></a>
#### ADR-026 · Prognosefehler gegen die Veröffentlichung messen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Prognosefehler gegen die Veröffentlichung messen.** Späteres Nachlernen verändert rückwirkend den Median.

**Alternativen** Fehler aus nachträglich rekonstruierten Zeitreihen statt der jeweils veröffentlichten Prognosen berechnen.

**Beschluss** Späteres Nachlernen verändert rückwirkend den Median. Der Vergleich bewahrt deshalb die tatsächlich verwendeten Stundenwerte.

**Folgen** MAE und gerichteter Fehler beruhen auf denselben Paaren. Anhaltende Abweichung erzeugt einen Hinweis.

**Grundlage** [BM-PLAN-091](03-planung.md#bm-plan-091) · [BM-PLAN-092](03-planung.md#bm-plan-092)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-026)

**Betroffene Regeln** [BM-PLAN-091](#bm-plan-091), [BM-PLAN-092](#bm-plan-092)

**Implementierung** [`ProfileLearner._bias_alert`](../../custom_components/battery_manager/history_profile.py#L2234), [`ProfileLearner._published_hour_pairs`](../../custom_components/battery_manager/history_profile.py#L1202), [`ProfileLearner._recorded_validation`](../../custom_components/battery_manager/history_profile.py#L1273), [`ProfileLearner._validate_yesterday`](../../custom_components/battery_manager/history_profile.py#L2137), [`ProfileLearner.record_forecasts`](../../custom_components/battery_manager/history_profile.py#L1158)

<a id="adr-027"></a>
#### ADR-027 · Hausversorgung als feste Referenz

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Hausversorgung als feste Referenz.** Veränderte Quellen verfälschen den Kandidatenvergleich.

**Alternativen** Haushalt und optionale Lasten gemeinsam ohne feste Vergleichsbasis optimieren.

**Beschluss** Veränderte Quellen verfälschen den Kandidatenvergleich. Die Rechnung hält manuelle Vorgaben und den durchgehenden Horizont konstant.

**Folgen** Die niedrigere Inverter-Schwelle braucht Reservebeleg. Optionale Lasten unterliegen zusätzlich der absoluten Importgrenze.

**Grundlage** [BM-PLAN-017](03-planung.md#bm-plan-017) · [BM-PLAN-018](03-planung.md#bm-plan-018)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-027)

**Betroffene Regeln** [BM-LAST-016](#bm-last-016), [BM-LAST-094](#bm-last-094), [BM-PLAN-017](#bm-plan-017), [BM-PLAN-018](#bm-plan-018), [BM-PLAN-019](#bm-plan-019), [BM-PLAN-034](#bm-plan-034)

**Implementierung** [`_Allocation.import_ok`](../../custom_components/battery_manager/core/allocation.py#L522), [`_forced_support_schedules`](../../custom_components/battery_manager/core/optimize.py#L383), [`_prefer_house_supply`](../../custom_components/battery_manager/core/optimize.py#L398), [`_simulate_reserve_reference`](../../custom_components/battery_manager/core/reserve.py#L1299)

<a id="adr-028"></a>
#### ADR-028 · Konservative Reserve vor optionaler Entladung

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Konservative Reserve vor optionaler Entladung.** Natürlicher DC-Bedarf, begrenzte PV-Streuung und Verluste bestimmen den verbleibenden Speicherraum.

**Alternativen** Optionale Entnahme vor Reservierung von zukünftigem DC-Bedarf zulassen.

**Beschluss** Natürlicher DC-Bedarf, begrenzte PV-Streuung und Verluste bestimmen den verbleibenden Speicherraum. Binäre AC-Schritte belegen auch den Nebenverbrauch.

**Folgen** Nur vorhandene Quellen zählen. Die Reserve löst weder gezielten Rückkauf noch speichergetriebenen Notexport aus.

**Grundlage** [BM-PLAN-020](03-planung.md#bm-plan-020) · [BM-PLAN-021](03-planung.md#bm-plan-021)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-028)

**Betroffene Regeln** [BM-ENER-014](#bm-ener-014), [BM-ENER-015](#bm-ener-015), [BM-ENER-017](#bm-ener-017), [BM-ENER-054](#bm-ener-054), [BM-ENER-055](#bm-ener-055), [BM-ENER-056](#bm-ener-056), [BM-ENER-057](#bm-ener-057), [BM-PLAN-020](#bm-plan-020), [BM-PLAN-021](#bm-plan-021), [BM-PLAN-022](#bm-plan-022), [BM-PLAN-023](#bm-plan-023), [BM-PLAN-024](#bm-plan-024), [BM-PLAN-025](#bm-plan-025), [BM-PLAN-026](#bm-plan-026)

**Implementierung** [`effective_config`](../../custom_components/battery_manager/coordinator.py#L347), [`_prepare_reserve`](../../custom_components/battery_manager/core/reserve.py#L1401), [`_simulate_reserve_policy`](../../custom_components/battery_manager/core/reserve.py#L1564), [`BatteryStep.project`](../../custom_components/battery_manager/core/reserve_energy.py#L180), [`preparation_envelope`](../../custom_components/battery_manager/core/reserve_schedule.py#L37), [`source_choices`](../../custom_components/battery_manager/core/reserve_sources.py#L91), [`reserve_preparation_scales`](../../custom_components/battery_manager/core/uncertainty.py#L94), [`reserve_diagnostics`](../../custom_components/battery_manager/reserve_runtime.py#L152), [`build`](../../custom_components/battery_manager/system_config.py#L312)

<a id="adr-029"></a>
#### ADR-029 · Marktverteilung unter physischen Grenzen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Marktverteilung unter physischen Grenzen.** Preisintervalle sind teils unvollständig und häufiges Umschalten belastet Aktoren.

**Alternativen** AC und DC getrennt nach Grenzpreisen ohne gemeinsame physische Nachsimulation umbuchen.

**Beschluss** Preisintervalle sind teils unvollständig und häufiges Umschalten belastet Aktoren. Fehlzeiten werden neutral gewichtet und Quellenzeiten gebündelt.

**Folgen** Gemeinsame Verschiebungen und geglättete Blöcke brauchen eine vollständige physische Gegenrechnung.

**Grundlage** [BM-PLAN-027](03-planung.md#bm-plan-027) · [BM-PLAN-028](03-planung.md#bm-plan-028)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-029)

**Betroffene Regeln** [BM-PLAN-027](#bm-plan-027), [BM-PLAN-028](#bm-plan-028), [BM-PLAN-029](#bm-plan-029), [BM-PLAN-064](#bm-plan-064), [BM-PLAN-065](#bm-plan-065)

**Implementierung** [`preserves_dc_service`](../../custom_components/battery_manager/core/dc_service.py#L68), [`dispatch`](../../custom_components/battery_manager/core/joint_dispatch.py#L228), [`proof_failure`](../../custom_components/battery_manager/core/joint_dispatch.py#L107), [`slot_weights`](../../custom_components/battery_manager/core/market.py#L53), [`_finalize_joint_plan`](../../custom_components/battery_manager/core/optimize.py#L1344), [`market_sources`](../../custom_components/battery_manager/core/reserve_sources.py#L161), [`valid_shift`](../../custom_components/battery_manager/core/reserve_sources.py#L381), [`smooth_sources`](../../custom_components/battery_manager/core/source_stability.py#L67)

<a id="adr-030"></a>
#### ADR-030 · Feste Rückladebelege schützen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Feste Rückladebelege schützen.** Eine Entnahme kann dieselbe spätere Energie mehrfach beanspruchen.

**Alternativen** Rückladeziel je Kandidat verschieben oder ausschließlich nominal prüfen.

**Beschluss** Eine Entnahme kann dieselbe spätere Energie mehrfach beanspruchen. Der Referenztermin bleibt bei Folgeprüfungen unverändert.

**Folgen** Durchgehende Bedarfsdaten und nominaler sowie pessimistischer Nachweis sind im gemeinsamen Suchbudget erforderlich.

**Grundlage** [BM-PLAN-030](03-planung.md#bm-plan-030) · [BM-PLAN-031](03-planung.md#bm-plan-031)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-030)

**Betroffene Regeln** [BM-PLAN-030](#bm-plan-030), [BM-PLAN-031](#bm-plan-031), [BM-PLAN-032](#bm-plan-032), [BM-PLAN-066](#bm-plan-066), [BM-PLAN-067](#bm-plan-067)

**Implementierung** [`certified_windows_failure`](../../custom_components/battery_manager/core/recharge.py#L79), [`certify`](../../custom_components/battery_manager/core/recharge.py#L208), [`fixed_anchors`](../../custom_components/battery_manager/core/recharge.py#L41), [`preserves_certificates`](../../custom_components/battery_manager/core/recharge.py#L183), [`_simulate_recharge`](../../custom_components/battery_manager/core/reserve.py#L553), [`recharge_preserved`](../../custom_components/battery_manager/core/reserve.py#L932)

<a id="adr-031"></a>
#### ADR-031 · Speicher aus realen Energieflüssen fortschreiben

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Speicher aus realen Energieflüssen fortschreiben.** Haus, Lasten, Netzteile, Charger und Export teilen einen AC-Anschluss.

**Alternativen** Ziel-SOC als direkte Umbuchung ohne gemessenen oder simulierten Energiefluss verwenden.

**Beschluss** Haus, Lasten, Netzteile, Charger und Export teilen einen AC-Anschluss. Leistungsgrenzen und Verluste werden im selben Zeitschritt bilanziert.

**Folgen** Nur tatsächlich übertragene Energie verändert den Speicherinhalt. Der Charger-Durchsatz wird einmal vergeben.

**Grundlage** [BM-PLAN-033](03-planung.md#bm-plan-033) · [BM-ENER-011](04-energie.md#bm-ener-011)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-031)

**Betroffene Regeln** [BM-ENER-011](#bm-ener-011), [BM-ENER-013](#bm-ener-013), [BM-PLAN-033](#bm-plan-033)

**Implementierung** [`_build_plan`](../../custom_components/battery_manager/core/cascade.py#L553), [`BatteryStep.project`](../../custom_components/battery_manager/core/reserve_energy.py#L180), [`charger_dc_demand`](../../custom_components/battery_manager/core/reserve_energy.py#L57), [`step_hour`](../../custom_components/battery_manager/core/simulate.py#L37), [`storage_diagnostics`](../../custom_components/battery_manager/core/storage.py#L111)

<a id="adr-032"></a>
#### ADR-032 · Versorgbarkeit je physischem Abschnitt

[Quelle](entscheidungen.md)

**Status** Aktiv dokumentiert · Fachstatus je Regel

**Kontext** **Versorgbarkeit je physischem Abschnitt.** Stundenmittel können Unterdeckung und Überlast verdecken.

**Alternativen** Nur End-SOC und Gesamtenergie vergleichen.

**Beschluss** Stundenmittel können Unterdeckung und Überlast verdecken. Jeder Kandidat wird mit vorhandenen Buchungen, Pfadverlusten und SOC-Grenzen geprüft.

**Folgen** Spätere PV kann einen früheren Leistungsengpass nicht ausgleichen.

**Grundlage** [BM-PLAN-035](03-planung.md#bm-plan-035) · [BM-PLAN-052](03-planung.md#bm-plan-052) · [BM-PLAN-074](03-planung.md#bm-plan-074)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-032)

**Betroffene Regeln** [BM-PLAN-035](#bm-plan-035), [BM-PLAN-052](#bm-plan-052), [BM-PLAN-074](#bm-plan-074)

**Implementierung** [`_Allocation._gate_trial`](../../custom_components/battery_manager/core/allocation.py#L601), [`_Allocation.slots_serviceable`](../../custom_components/battery_manager/core/allocation.py#L537), [`_direct_storage_supply`](../../custom_components/battery_manager/core/allocation.py#L1629), [`physical_inputs`](../../custom_components/battery_manager/core/allocation_candidates.py#L17), [`preserves_dc_service`](../../custom_components/battery_manager/core/dc_service.py#L68), [`_respects_path_power_limits`](../../custom_components/battery_manager/core/planning_rules.py#L393), [`_slot_serviceable`](../../custom_components/battery_manager/core/planning_rules.py#L145), [`split_slot`](../../custom_components/battery_manager/core/simulation_steps.py#L20)

<a id="adr-033"></a>
#### ADR-033 · Vorentnahme bis zur realen Erholung absichern

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Vorentnahme bis zur realen Erholung absichern.** Vorverlagerung braucht ein lokales PV-Fenster und Rückladung einschließlich Umwandlungsverlusten.

**Alternativen** Vorentnahme mit einem Tageswert ohne zeitliches Erholungsfenster zulassen.

**Beschluss** Vorverlagerung braucht ein lokales PV-Fenster und Rückladung einschließlich Umwandlungsverlusten. Für energielimitierte Einzelbuchungen im zweiten Durchgang reicht die Stressprüfung bis zur tatsächlichen Wiederauffüllung oder dem späteren Buchungsende.

**Folgen** Fremde Kalendertage begründen keine Tagesbuchung. Die zeitliche Grenze der Schwellenwahl folgt ihrer eigenen Regel. Der Dauerlastblock folgt ADR-036.

**Grundlage** [BM-PLAN-036](03-planung.md#bm-plan-036) · [BM-PLAN-039](03-planung.md#bm-plan-039)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-033)

**Betroffene Regeln** [BM-PLAN-036](#bm-plan-036), [BM-PLAN-039](#bm-plan-039), [BM-PLAN-048](#bm-plan-048), [BM-PLAN-049](#bm-plan-049), [BM-PLAN-069](#bm-plan-069)

**Implementierung** [`_Allocation.allocate_storage_preconditioning`](../../custom_components/battery_manager/core/allocation.py#L920), [`_threshold_merge_probe`](../../custom_components/battery_manager/core/optimize.py#L165), [`_crossday_daytime_bet`](../../custom_components/battery_manager/core/planning_rules.py#L125), [`_refill_index`](../../custom_components/battery_manager/core/planning_rules.py#L241), [`_z4_reject`](../../custom_components/battery_manager/core/planning_rules.py#L175)

<a id="adr-034"></a>
#### ADR-034 · Erreichbares Ladeziel und vermiedener Export

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Erreichbares Ladeziel und vermiedener Export.** Eine Last soll realen Überschuss nutzen.

**Alternativen** Nur die beim letzten Lauf gebuchte Lastenergie als vermiedenen Export ausgeben.

**Beschluss** Eine Last soll realen Überschuss nutzen. Für den vermiedenen Export vergleicht der Planner Referenz und Buchung je Tag ohne Netzteile.

**Folgen** Kontinuierliche Vorentnahmen teilen sich höchstens einen SOC-Prozentpunkt Toleranz am erreichbaren Tageshöchststand je lokalem Tag. Import- und Schutzgrenzen bleiben bestehen.

**Grundlage** [BM-PLAN-037](03-planung.md#bm-plan-037) · [BM-PLAN-038](03-planung.md#bm-plan-038)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-034)

**Betroffene Regeln** [BM-LAST-070](#bm-last-070), [BM-PLAN-037](#bm-plan-037), [BM-PLAN-038](#bm-plan-038)

**Implementierung** [`_Allocation.preserves_daily_max`](../../custom_components/battery_manager/core/allocation.py#L562), [`allocate_loads`](../../custom_components/battery_manager/core/allocation.py#L231), [`_plan_legacy`](../../custom_components/battery_manager/core/optimize.py#L1044), [`daily_surplus_breakdown`](../../custom_components/battery_manager/plan_output.py#L8)

<a id="adr-035"></a>
#### ADR-035 · Lasten rangweise und in Laufzeitquanten buchen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Lasten rangweise und in Laufzeitquanten buchen.** Konkurrierende Lasten teilen begrenzte Energie.

**Alternativen** Immer ganze Slots buchen oder flexible Energie stets in der frühesten Stunde vergeben.

**Beschluss** Konkurrierende Lasten teilen begrenzte Energie. Eine stabile Rangfolge ordnet direkten Überschuss vor später geprüfter Vorentnahme.

**Folgen** Restbedarf, Laufzeitquantum und steuerbare Restladung begrenzen jede begründete Buchung.

**Grundlage** [BM-PLAN-040](03-planung.md#bm-plan-040) · [BM-PLAN-041](03-planung.md#bm-plan-041)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-035)

**Betroffene Regeln** [BM-LAST-017](#bm-last-017), [BM-LAST-018](#bm-last-018), [BM-PLAN-040](#bm-plan-040), [BM-PLAN-041](#bm-plan-041), [BM-PLAN-042](#bm-plan-042), [BM-PLAN-043](#bm-plan-043), [BM-PLAN-044](#bm-plan-044), [BM-PLAN-045](#bm-plan-045), [BM-PLAN-050](#bm-plan-050)

**Implementierung** [`SurplusLoadSubentryFlow._renumber_siblings`](../../custom_components/battery_manager/config_flow.py#L2080), [`_Allocation._accept_candidate`](../../custom_components/battery_manager/core/allocation.py#L701), [`_Allocation.allocate_direct_surplus`](../../custom_components/battery_manager/core/allocation.py#L806), [`_Allocation.allocate_storage_preconditioning`](../../custom_components/battery_manager/core/allocation.py#L920), [`_quantised_hours`](../../custom_components/battery_manager/core/planning_rules.py#L279), [`ordered_load_subentries`](../../custom_components/battery_manager/system_config.py#L121)

<a id="adr-036"></a>
#### ADR-036 · Tagesblock für Dauerlasten

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Tagesblock für Dauerlasten.** Wiederholte Einzelwetten erzeugen Schaltflattern.

**Alternativen** Vorentnahme aus unabhängigen beliebig kurzen Impulsen zusammensetzen.

**Beschluss** Wiederholte Einzelbuchungen können Schaltflattern erzeugen. Der zusammenhängende Tagesblock orientiert sich am ersten relevanten Tagespeak und endet vor eigener Buchung. Im dritten Durchgang gelten der nominale Verlauf und die eigene Tageshöchststandstoleranz.

**Folgen** Mindestlänge und erneute Planbestätigung sichern den Neustart. Eine bereits laufende Last muss die Stabilitätswartezeit nicht erneut durchlaufen.

**Grundlage** [BM-PLAN-046](03-planung.md#bm-plan-046) · [BM-PLAN-047](03-planung.md#bm-plan-047)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-036)

**Betroffene Regeln** [BM-PLAN-046](#bm-plan-046), [BM-PLAN-047](#bm-plan-047), [BM-PLAN-068](#bm-plan-068)

**Implementierung** [`BatteryManagerCoordinator._predrain_block_attr`](../../custom_components/battery_manager/coordinator.py#L2048), [`BatteryManagerCoordinator._update_predrain_block_evidence`](../../custom_components/battery_manager/coordinator.py#L1986), [`_Allocation.allocate_continuous_blocks`](../../custom_components/battery_manager/core/allocation.py#L1225)

<a id="adr-037"></a>
#### ADR-037 · Typische Lastleistung lernen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Typische Lastleistung lernen.** Nennleistung kann systematisch vom Betrieb abweichen.

**Alternativen** Nennleistung dauerhaft festschreiben oder die letzte Momentanmessung ungeprüft verwenden.

**Beschluss** Nennleistung kann systematisch vom Betrieb abweichen. Belegte Laufwerte oder ein ausdrücklich gestarteter Messlauf liefern eine robuste Schätzung.

**Folgen** Der gelernte Wert überdauert Neustarts. Für die Planung hat die Sättigung Vorrang, danach folgen aktuelle Messung, Lernwert und Nennwert. Die wirksame Herkunft bleibt erkennbar.

**Grundlage** [BM-PLAN-051](03-planung.md#bm-plan-051) · [BM-PLAN-070](03-planung.md#bm-plan-070)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-037)

**Betroffene Regeln** [BM-LAST-075](#bm-last-075), [BM-LAST-076](#bm-last-076), [BM-PLAN-051](#bm-plan-051), [BM-PLAN-070](#bm-plan-070), [BM-PLAN-071](#bm-plan-071)

**Implementierung** [`BatteryManagerCoordinator.load_planning_power_diagnostics`](../../custom_components/battery_manager/coordinator.py#L3132), [`SurplusLoadState.planning_power_w`](../../custom_components/battery_manager/core/model.py#L297), [`robust_power_estimate`](../../custom_components/battery_manager/core/power_learning.py#L96), [`run`](../../custom_components/battery_manager/power_calibration.py#L204), [`load_learning`](../../custom_components/battery_manager/runtime_restore.py#L132)

<a id="adr-038"></a>
#### ADR-038 · Vorgezogene Einspeisung zuletzt planen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Vorgezogene Einspeisung zuletzt planen.** Export konkurriert mit Haus, Netzteilen und Dauerlasten.

**Alternativen** Frühen Export vor der Lastallokation oder ausschließlich nach Preis buchen.

**Beschluss** Export konkurriert mit Haus, Netzteilen und Dauerlasten. Die Automatik verwendet nur verbleibende direkte PV bis zur Frist.

**Folgen** Restbudget und erneute Stressprüfung begrenzen die automatische Einspeisereihe. Bei Handvorgabe folgt die Anzeige für heute dem übernommenen Sollwert ohne automatische Tageszielmenge und Frist.

**Grundlage** [BM-PLAN-053](03-planung.md#bm-plan-053) · [BM-PLAN-054](03-planung.md#bm-plan-054)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-038)

**Betroffene Regeln** [BM-LAST-020](#bm-last-020), [BM-PLAN-053](#bm-plan-053), [BM-PLAN-054](#bm-plan-054), [BM-PLAN-055](#bm-plan-055)

**Implementierung** [`_continuous_loads_cover_to_max`](../../custom_components/battery_manager/core/allocation.py#L2001), [`_served_feedin`](../../custom_components/battery_manager/core/optimize.py#L810), [`plan_feedin`](../../custom_components/battery_manager/core/optimize.py#L470), [`step_feedin`](../../custom_components/battery_manager/core/simulation_steps.py#L66)

<a id="adr-039"></a>
#### ADR-039 · Bestätigte Laufzeiten über Plangrenzen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Bestätigte Laufzeiten über Plangrenzen.** Ein Stundenwechsel ist keine physische Pause.

**Alternativen** Bestätigten Lauf bei jeder Slot- bzw. Planrevision neu starten.

**Beschluss** Ein Stundenwechsel ist keine physische Pause. Der Plan berücksichtigt laufende Verpflichtungen und tatsächliche AUS-Zeiten.

**Folgen** Nahtlose Buchungen verlängern den Lauf ohne AUS. Nach einer reinen Empfehlungslücke kann der begrenzte schnelle Wiedereinstieg die Pause aussetzen. Schutzstopps behalten die Mindestpause.

**Grundlage** [BM-PLAN-056](03-planung.md#bm-plan-056) · [BM-PLAN-059](03-planung.md#bm-plan-059)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-039)

**Betroffene Regeln** [BM-LAST-027](#bm-last-027), [BM-LAST-028](#bm-last-028), [BM-LAST-080](#bm-last-080), [BM-PLAN-056](#bm-plan-056), [BM-PLAN-059](#bm-plan-059), [BM-PLAN-072](#bm-plan-072)

**Implementierung** [`BatteryManagerCoordinator._flicker_continuation_ok`](../../custom_components/battery_manager/coordinator.py#L7550), [`BatteryManagerCoordinator._load_not_before`](../../custom_components/battery_manager/coordinator.py#L9081), [`BatteryManagerCoordinator._seamless_extension_ok`](../../custom_components/battery_manager/coordinator.py#L7293), [`BatteryManagerCoordinator._update_load_runtime`](../../custom_components/battery_manager/coordinator.py#L3230), [`_Allocation.book_confirmed_dwell`](../../custom_components/battery_manager/core/allocation.py#L734), [`run_timing_allowed`](../../custom_components/battery_manager/core/allocation_candidates.py#L100), [`_allocate_aux_now`](../../custom_components/battery_manager/core/cascade.py#L93), [`LoadPlan.active_run_hours`](../../custom_components/battery_manager/core/model.py#L1795), [`SurplusLoadState.can_start_at`](../../custom_components/battery_manager/core/model.py#L263), [`elapsed`](../../custom_components/battery_manager/elapsed_time.py#L11)

<a id="adr-040"></a>
#### ADR-040 · Planungsarbeit serialisieren und Schutz freihalten

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Planungsarbeit serialisieren und Schutz freihalten.** Rechenzeit darf weder Einrichtung noch Schutz blockieren.

**Alternativen** Wirtschaftliche Rechnung parallel ausführen oder den Schutz an ihr Ende koppeln.

**Beschluss** Rechenzeit darf weder Einrichtung noch Schutz blockieren. Ein Hintergrundlauf je Eintrag plant mit Vorlauf und fasst Folgeauslöser zusammen.

**Folgen** Ein wartender Grenzlauf hat Vorrang. Beim Entladen endet die Arbeit kontrolliert.

**Grundlage** [BM-PLAN-057](03-planung.md#bm-plan-057) · [BM-PLAN-101](03-planung.md#bm-plan-101)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-040)

**Betroffene Regeln** [BM-BET-059](#bm-bet-059), [BM-BET-060](#bm-bet-060), [BM-BET-061](#bm-bet-061), [BM-BET-063](#bm-bet-063), [BM-PLAN-057](#bm-plan-057), [BM-PLAN-101](#bm-plan-101), [BM-PLAN-104](#bm-plan-104)

**Implementierung** [`_async_setup_coordinator`](../../custom_components/battery_manager/__init__.py#L434), [`async_unload_entry`](../../custom_components/battery_manager/__init__.py#L559), [`BatteryManagerCoordinator._async_planning_protection`](../../custom_components/battery_manager/coordinator.py#L4439), [`BatteryManagerCoordinator._async_update_data_serial`](../../custom_components/battery_manager/coordinator.py#L4676), [`BatteryManagerCoordinator._queue_plan_retry`](../../custom_components/battery_manager/coordinator.py#L4599), [`PlanningRunner.async_run`](../../custom_components/battery_manager/planning.py#L133), [`PlanningRunner.lead_seconds`](../../custom_components/battery_manager/planning.py#L110)

<a id="adr-041"></a>
#### ADR-041 · Begrenzte gemeinsame Marktsuche

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Begrenzte gemeinsame Marktsuche.** Zwei Empfänger können dieselben Spender benötigen.

**Alternativen** Ohne Begrenzung nach einem globalen Optimum suchen.

**Beschluss** Zwei Empfänger können dieselben Spender benötigen. Die Suche prüft auch paarweise Varianten unter einem gemeinsamen Simulationsbudget.

**Folgen** Ohne vollständigen Beleg bleibt die Referenz. Ungeprüfte Alternativen sind sichtbar.

**Grundlage** [BM-PLAN-096](03-planung.md#bm-plan-096) · [BM-PLAN-097](03-planung.md#bm-plan-097)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-041)

**Betroffene Regeln** [BM-PLAN-096](#bm-plan-096), [BM-PLAN-097](#bm-plan-097), [BM-PLAN-098](#bm-plan-098), [BM-PLAN-099](#bm-plan-099)

**Implementierung** [`balanced_proposals`](../../custom_components/battery_manager/core/joint_balance.py#L69), [`JointDiagnostics.summary`](../../custom_components/battery_manager/core/joint_diagnostics.py#L123), [`ValidationBudget.record`](../../custom_components/battery_manager/core/joint_dispatch.py#L48), [`dispatch`](../../custom_components/battery_manager/core/joint_dispatch.py#L228)

<a id="adr-042"></a>
#### ADR-042 · Wiederverwendung am Ergebnis prüfen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Wiederverwendung am Ergebnis prüfen.** Wiederholte physisch identische Berechnungen kosten Zeit.

**Alternativen** Teilrechnung global cachen oder ausschließlich Laufzeit statt Ergebnisidentität messen.

**Beschluss** Wiederholte physisch identische Berechnungen kosten Zeit. Lokale Wiederverwendung ist an gleichwertige Eingaben gebunden.

**Folgen** Der Benchmark trennt Ergebnisidentität, Arbeitsanzahl, CPU-Zeit, Wandzeit und Speicherlauf.

**Grundlage** [BM-PLAN-102](03-planung.md#bm-plan-102) · [BM-PLAN-103](03-planung.md#bm-plan-103)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-042)

**Betroffene Regeln** [BM-PLAN-102](#bm-plan-102), [BM-PLAN-103](#bm-plan-103)

**Implementierung** [`_aggregate_hourly`](../../custom_components/battery_manager/core/reserve.py#L248), [`_expanded_slots`](../../custom_components/battery_manager/core/reserve.py#L314), [`_probe_key`](../../custom_components/battery_manager/core/reserve.py#L271), [`count_work`](../../scripts/benchmark_planner.py#L82), [`main`](../../scripts/benchmark_planner.py#L128)

<a id="adr-043"></a>
#### ADR-043 · Quellenwechsel nach D1 und D2

[Quelle](entscheidungen.md)

**Status** Aktiv dokumentiert · Fachstatus je Regel

**Kontext** **Quellenwechsel nach D1 und D2.** Der 24-V-Pfad braucht während des Wechsels eine belegte Versorgung.

**Alternativen** Je nach Umschaltrichtung oder Invertersteuerung unterschiedliche Nachweise verlangen.

**Beschluss** Der 24-V-Pfad braucht während des Wechsels eine belegte Versorgung. Beide Automatikpfade prüfen Ziel, durchgängige Überlappung und Berechtigung vor AUS.

**Folgen** Bei Unklarheit bleibt die Ersatzquelle erhalten und der nächste abhängige Schritt gesperrt.

**Grundlage** [D1 und D2 im Schutzvertrag](../F-SAFE-TRANSITIONS.md) · Herkunft je Installation zu belegen.

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-043)

**Betroffene Regeln** [BM-ENER-001](#bm-ener-001), [BM-ENER-002](#bm-ener-002), [BM-ENER-003](#bm-ener-003), [BM-ENER-004](#bm-ener-004), [BM-ENER-031](#bm-ener-031), [BM-ENER-301](#bm-ener-301), [BM-ENER-302](#bm-ener-302), [BM-ENER-303](#bm-ener-303), [BM-ENER-304](#bm-ener-304), [BM-ENER-305](#bm-ener-305), [BM-ENER-321](#bm-ener-321)

**Implementierung** [`_Transition._transfer_rail`](../../custom_components/battery_manager/coordinated_supply.py#L1088), [`_Transition.transfer_verified`](../../custom_components/battery_manager/coordinated_supply.py#L1393), [`BatteryManagerCoordinator._legacy_dc24_transfer`](../../custom_components/battery_manager/coordinator.py#L6781), [`BatteryManagerCoordinator._note_support_switch_result`](../../custom_components/battery_manager/coordinator.py#L7189), [`RailOverlap.may_dispatch`](../../custom_components/battery_manager/rail_transfer.py#L287), [`RailOverlap.observe_target_report`](../../custom_components/battery_manager/rail_transfer.py#L228), [`RailOverlap.transfer`](../../custom_components/battery_manager/rail_transfer.py#L336)

<a id="adr-044"></a>
#### ADR-044 · Kanalbestätigung und KNX-Wiederholung

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Kanalbestätigung und KNX-Wiederholung.** Ein Dienstaufruf beweist den Kanalzustand nicht.

**Alternativen** Befehlsecho als Flanke behandeln oder unbestätigtes EIN ohne Klärung wiederholen.

**Beschluss** Ein Dienstaufruf beweist den Kanalzustand nicht. Qualifizierte Rückmeldung und Verbindungsbezug kennzeichnen unerfüllte Aufträge.

**Folgen** Das Wiederholungsrisiko wird vor erneutem EIN gespeichert und sperrt eine unsichere Übergabe.

**Grundlage** [Bestätigung je Aktorkanal](../F-SAFE-TRANSITIONS.md#freigegebene-betreiberentscheidungen-zu-24-v) · Je Installation den realen Kanalnachweis prüfen.

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-044)

**Betroffene Regeln** [BM-ENER-322](#bm-ener-322), [BM-ENER-324](#bm-ener-324), [BM-ENER-325](#bm-ener-325), [BM-ENER-326](#bm-ener-326)

**Implementierung** [`BatteryManagerCoordinator._ensure_support_commands_settled`](../../custom_components/battery_manager/coordinator.py#L5954), [`RailFeedback.invalidate_connection`](../../custom_components/battery_manager/rail_feedback.py#L196), [`RailFeedback.knx_dcdc_on_unmet`](../../custom_components/battery_manager/rail_feedback.py#L114), [`RailFeedback.report`](../../custom_components/battery_manager/rail_feedback.py#L157), [`RuntimeStore.async_book_knx_on_retry`](../../custom_components/battery_manager/runtime_store.py#L92)

<a id="adr-045"></a>
#### ADR-045 · Versorgung bei Netzwechsel sichern

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Versorgung bei Netzwechsel sichern.** Automatische Netzübernahme verlangt frischen Netzstatus und bestätigten autonomen Rückfall.

**Alternativen** Versorgung auf ein Wiederanlaufen der Wirtschaftlichkeitsprüfung verschieben.

**Beschluss** Automatische Netzübernahme verlangt frischen Netzstatus und bestätigten autonomen Rückfall. Vor Schutzstart ist die Invertersperre zu bestätigen.

**Folgen** Bei Netzausfall hat die nötige DC/DC-Wiederherstellung Vorrang vor dem Warten auf den Inverter.

**Grundlage** [BM-ENER-306](04-energie.md#bm-ener-306) · [BM-ENER-315](04-energie.md#bm-ener-315)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-045)

**Betroffene Regeln** [BM-ENER-052](#bm-ener-052), [BM-ENER-053](#bm-ener-053), [BM-ENER-306](#bm-ener-306), [BM-ENER-315](#bm-ener-315)

**Implementierung** [`_Transition._block_before_transfer`](../../custom_components/battery_manager/coordinated_supply.py#L951), [`_Transition._handle_outage`](../../custom_components/battery_manager/coordinated_supply.py#L744), [`_Transition.restore_dcdc_without_shedding`](../../custom_components/battery_manager/coordinated_supply.py#L1385), [`BatteryManagerCoordinator._reserve_grid_available`](../../custom_components/battery_manager/coordinator.py#L6310), [`grid_report_value`](../../custom_components/battery_manager/rail_transfer.py#L40)

<a id="adr-046"></a>
#### ADR-046 · Bedienerhoheit pro Schiene

[Quelle](entscheidungen.md)

**Status** Aktiv dokumentiert · Fachstatus je Regel

**Kontext** **Bedienerhoheit pro Schiene.** Ein Handwechsel umfasst alle zugehörigen Quellen und verlangt geklärte Aufträge.

**Alternativen** Zuständigkeit aus berichteter Schalterstellung ableiten.

**Beschluss** Ein Handwechsel umfasst alle zugehörigen Quellen und verlangt geklärte Aufträge. Die Übergabe wird an die Aktoren gebunden gespeichert.

**Folgen** Nach Rückgabe oder anderer Zuordnung ist eine frische Bewertung nötig.

**Grundlage** [BM-ENER-005](04-energie.md#bm-ener-005) · [BM-ENER-025](04-energie.md#bm-ener-025)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-046)

**Betroffene Regeln** [BM-ENER-005](#bm-ener-005), [BM-ENER-025](#bm-ener-025), [BM-ENER-026](#bm-ener-026), [BM-ENER-027](#bm-ener-027), [BM-ENER-028](#bm-ener-028), [BM-ENER-307](#bm-ener-307)

**Implementierung** [`BatteryManagerCoordinator._async_set_support_handover`](../../custom_components/battery_manager/coordinator.py#L5971), [`BatteryManagerCoordinator._ensure_support_commands_settled`](../../custom_components/battery_manager/coordinator.py#L5954), [`BatteryManagerCoordinator._legacy_source_owned`](../../custom_components/battery_manager/coordinator.py#L6998), [`BatteryManagerCoordinator._update_support_modes`](../../custom_components/battery_manager/coordinator.py#L5343), [`BatteryManagerCoordinator.support_handover_binding`](../../custom_components/battery_manager/coordinator.py#L5945), [`supply`](../../custom_components/battery_manager/runtime_restore.py#L241)

<a id="adr-047"></a>
#### ADR-047 · Geordnete Null nach D3

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Geordnete Null nach D3.** Ein alter Exportauftrag kann nach dem Schutzstopp wirksam werden.

**Alternativen** Angezeigte Null sofort als Ende aller offenen Exportaufträge behandeln.

**Beschluss** Ein alter Exportauftrag kann nach dem Schutzstopp wirksam werden. Die Steuerung verwirft offene Freigaben und prüft die Befehlsfolge am zugehörigen Helfer.

**Folgen** Sind die Schutzgründe entfallen und alle überholten Aufträge geklärt, erlaubt erst eine neue gültige Prüfung nach bestätigter Null den Export. Eine bereits stabile Null ohne offenen Altauftrag braucht kein weiteres Schreiben.

**Grundlage** [D3 im Entscheidungsprotokoll](abnahme.md#verbindliche-betreiberentscheidungen) · Laufnachweis für überholte Aufträge getrennt führen.

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-047)

**Betroffene Regeln** [BM-ENER-006](#bm-ener-006), [BM-ENER-007](#bm-ener-007), [BM-ENER-008](#bm-ener-008), [BM-ENER-009](#bm-ener-009), [BM-ENER-048](#bm-ener-048), [BM-ENER-308](#bm-ener-308), [BM-ENER-309](#bm-ener-309), [BM-ENER-310](#bm-ener-310), [BM-ENER-311](#bm-ener-311), [BM-ENER-323](#bm-ener-323)

**Implementierung** [`BatteryManagerCoordinator._complete_feedin_stop`](../../custom_components/battery_manager/coordinator.py#L8299), [`BatteryManagerCoordinator._feedin_protection_reason`](../../custom_components/battery_manager/coordinator.py#L8359), [`BatteryManagerCoordinator._request_feedin_stop`](../../custom_components/battery_manager/coordinator.py#L8201), [`BatteryManagerCoordinator._settle_feedin_stop`](../../custom_components/battery_manager/coordinator.py#L8250), [`observe`](../../custom_components/battery_manager/feedin_actuation.py#L369), [`write`](../../custom_components/battery_manager/feedin_actuation.py#L109)

<a id="adr-048"></a>
#### ADR-048 · Sollwertbesitz und offene Stopps

[Quelle](entscheidungen.md)

**Status** Aktiv dokumentiert · Fachstatus je Regel

**Kontext** **Sollwertbesitz und offene Stopps.** Eine fremde Änderung ist von verspäteter eigener Rückmeldung zu unterscheiden.

**Alternativen** Fremdänderung automatisch überschreiben oder verspätete eigene Meldung als Übernahme zählen.

**Beschluss** Eine fremde Änderung ist von verspäteter eigener Rückmeldung zu unterscheiden. Die Ausführung merkt sich betroffenen Helfer und offene Aufträge.

**Folgen** Eigene Nullsetzungen werden bei Wiedererreichbarkeit fortgesetzt. Bedienerwerte bleiben geschützt und offene Risiken sichtbar.

**Grundlage** [BM-ENER-010](04-energie.md#bm-ener-010) · [BM-ENER-044](04-energie.md#bm-ener-044)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-048)

**Betroffene Regeln** [BM-ENER-010](#bm-ener-010), [BM-ENER-044](#bm-ener-044), [BM-ENER-045](#bm-ener-045), [BM-ENER-049](#bm-ener-049), [BM-ENER-312](#bm-ener-312), [BM-ENER-313](#bm-ener-313), [BM-ENER-314](#bm-ener-314)

**Implementierung** [`BatteryManagerCoordinator._feedin_enter_manual`](../../custom_components/battery_manager/coordinator.py#L8099), [`BatteryManagerCoordinator._feedin_manual_owns`](../../custom_components/battery_manager/coordinator.py#L8140), [`BatteryManagerCoordinator._feedin_release_orphan`](../../custom_components/battery_manager/coordinator.py#L8111), [`BatteryManagerCoordinator._handle_feedin_orphan_feedback`](../../custom_components/battery_manager/coordinator.py#L8666), [`BatteryManagerCoordinator.feedin_stop_diagnostic`](../../custom_components/battery_manager/coordinator.py#L8535), [`_known_context`](../../custom_components/battery_manager/feedin_actuation.py#L261)

<a id="adr-049"></a>
#### ADR-049 · Laufenden Export begrenzen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Laufenden Export begrenzen.** Verfügbare Deckung kann während eines Schreibauftrags sinken.

**Alternativen** Export bis zum nächsten regulären Plan mit unverändertem Sollwert belassen.

**Beschluss** Verfügbare Deckung kann während eines Schreibauftrags sinken. Konfiguration, Laufzeitschalter und aktuelle Leistungsgrenzen wirken gemeinsam.

**Folgen** Absenkungen greifen sofort und Erhöhungen gedämpft. Übergaben beachten beide Grenzen und die Frist.

**Grundlage** [BM-ENER-043](04-energie.md#bm-ener-043) · [BM-ENER-046](04-energie.md#bm-ener-046)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-049)

**Betroffene Regeln** [BM-ENER-043](#bm-ener-043), [BM-ENER-046](#bm-ener-046), [BM-ENER-047](#bm-ener-047), [BM-ENER-050](#bm-ener-050), [BM-ENER-355](#bm-ener-355)

**Implementierung** [`BatteryManagerCoordinator._effective_feedin_permission`](../../custom_components/battery_manager/coordinator.py#L8404), [`BatteryManagerCoordinator._enforce_feedin_pv_limit`](../../custom_components/battery_manager/coordinator.py#L8454), [`BatteryManagerCoordinator._permitted_feedin_power`](../../custom_components/battery_manager/coordinator.py#L8394), [`execute`](../../custom_components/battery_manager/feedin_control.py#L401), [`trim_target`](../../custom_components/battery_manager/feedin_control.py#L56), [`write_needed`](../../custom_components/battery_manager/feedin_control.py#L120)

<a id="adr-050"></a>
#### ADR-050 · Spannungsabhängige 48-V-Stützung

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Spannungsabhängige 48-V-Stützung.** Eine BMS-Nachkalibrierung kann die bisherige SOC-Koordinate entwerten.

**Alternativen** 48-V-Stütze ausschließlich aus SOC ohne gegenwärtige Phase oder Spannung ableiten.

**Beschluss** Eine BMS-Nachkalibrierung kann die bisherige SOC-Koordinate entwerten. Spannung und Phase bilden eine eigene Schutzprüfung.

**Folgen** Ungültige Spannung liefert keinen Leistungsbeleg. Schutz überstimmt wirtschaftliche Phasen und alte Entnahmefreigaben.

**Grundlage** [BM-ENER-018](04-energie.md#bm-ener-018) · [BM-ENER-019](04-energie.md#bm-ener-019)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-050)

**Betroffene Regeln** [BM-ENER-018](#bm-ener-018), [BM-ENER-019](#bm-ener-019), [BM-ENER-020](#bm-ener-020), [BM-ENER-041](#bm-ener-041)

**Implementierung** [`BatteryManagerCoordinator._run_dc48_controller`](../../custom_components/battery_manager/coordinator.py#L5543), [`gate_band`](../../custom_components/battery_manager/core/voltage_gate.py#L6), [`voltage_request`](../../custom_components/battery_manager/core/voltage_gate.py#L21), [`GateLearner.begin_epoch`](../../custom_components/battery_manager/gate_learning.py#L73), [`GateLearner.evaluate`](../../custom_components/battery_manager/gate_learning.py#L206), [`GateLearner.observe`](../../custom_components/battery_manager/gate_learning.py#L132), [`_coordinate_action_allowed`](../../custom_components/battery_manager/load_actuation.py#L1804), [`VoltageGateRuntime.apply`](../../custom_components/battery_manager/voltage_gate.py#L454), [`VoltageGateRuntime.coordinate_permission_valid`](../../custom_components/battery_manager/voltage_gate.py#L278), [`requested_dc48`](../../custom_components/battery_manager/voltage_gate.py#L58)

<a id="adr-051"></a>
#### ADR-051 · Wirtschaftliche Quellenphasen ab Bestätigung

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Wirtschaftliche Quellenphasen ab Bestätigung.** Schaltauftrag und reale Flanke können auseinanderliegen.

**Alternativen** Wirtschaftliche Frist beim Senden eines Dienstaufrufs starten oder bei Planwechsel neu setzen.

**Beschluss** Schaltauftrag und reale Flanke können auseinanderliegen. Nur bestätigte eigene Wechsel starten die begrenzte Phase.

**Folgen** Eine passende Bindung behält beim Neustart ihre Frist. Geänderte Phasen entwerten ältere Entwürfe. Der zusätzliche SOC-Abstand bei einem wirtschaftlichen Neustart gilt unabhängig von der Mindestdauer.

**Grundlage** [BM-ENER-021](04-energie.md#bm-ener-021) · [BM-ENER-022](04-energie.md#bm-ener-022)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-051)

**Betroffene Regeln** [BM-ENER-021](#bm-ener-021), [BM-ENER-022](#bm-ener-022), [BM-ENER-023](#bm-ener-023), [BM-ENER-058](#bm-ener-058), [BM-ENER-059](#bm-ener-059)

**Implementierung** [`_Transition.phase_changed`](../../custom_components/battery_manager/coordinated_supply.py#L1439), [`_simulate_reserve_policy`](../../custom_components/battery_manager/core/reserve.py#L1564), [`phase_locks`](../../custom_components/battery_manager/core/reserve_sources.py#L20), [`SourcePhases.confirmed`](../../custom_components/battery_manager/source_phases.py#L306), [`SourcePhases.diagnostic`](../../custom_components/battery_manager/source_phases.py#L400), [`SourcePhases.restore`](../../custom_components/battery_manager/source_phases.py#L375)

<a id="adr-052"></a>
#### ADR-052 · Versorgungssignale getrennt ausweisen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Versorgungssignale getrennt ausweisen.** Getrennte Kanäle haben verschiedene Messgrenzen.

**Alternativen** Lieferfähigkeit, Bereitschaft und prognostizierte Wirkung als gemeinsamen Zustand führen.

**Beschluss** Getrennte Kanäle haben verschiedene Messgrenzen. Die Diagnose trennt Quelle, Alter, Qualität und physische Schaltmeldung.

**Folgen** Bei fehlender frischer DC-Leistung setzt ein gültiger Plan die Prognoseleistung mit Puffer je fester Stunde an. Die Startreserve wird davon getrennt geprüft.

**Grundlage** [BM-ENER-024](04-energie.md#bm-ener-024) · [BM-ENER-351](04-energie.md#bm-ener-351)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-052)

**Betroffene Regeln** [BM-ENER-024](#bm-ener-024), [BM-ENER-351](#bm-ener-351), [BM-ENER-352](#bm-ener-352)

**Implementierung** [`BatteryManagerCoordinator._reserve_power_value`](../../custom_components/battery_manager/coordinator.py#L6301), [`pv_covers_dc`](../../custom_components/battery_manager/core/live_dc.py#L14), [`Dc24Stability.feedback_diagnostics`](../../custom_components/battery_manager/dc24_stability.py#L795), [`Dc24Stability.measurement_diagnostics`](../../custom_components/battery_manager/dc24_stability.py#L709), [`Dc24Stability.supply_diagnostics`](../../custom_components/battery_manager/dc24_stability.py#L754), [`LiveACRuntime.pv_source_permission`](../../custom_components/battery_manager/live_ac.py#L379), [`LiveACRuntime.set_plan`](../../custom_components/battery_manager/live_ac.py#L133)

<a id="adr-053"></a>
#### ADR-053 · Inverter und Quellen gemeinsam bestätigen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Inverter und Quellen gemeinsam bestätigen.** Ein verzögerter Auftrag kann auf eine geänderte Quellenlage treffen.

**Alternativen** Erst Inverter freigeben und danach die konkurrierenden automatischen Quellen prüfen.

**Beschluss** Ein verzögerter Auftrag kann auf eine geänderte Quellenlage treffen. Die Ausführung prüft Revision und automatische Quellen erneut unter Aktorsperre.

**Folgen** Nur bestätigte Limits werden freigegeben. Bei Widerruf bleibt eine nötige Sperre bis zur Quittung offen.

**Grundlage** [BM-ENER-030](04-energie.md#bm-ener-030) · [BM-ENER-316](04-energie.md#bm-ener-316)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-053)

**Betroffene Regeln** [BM-ENER-030](#bm-ener-030), [BM-ENER-316](#bm-ener-316), [BM-ENER-317](#bm-ener-317), [BM-ENER-318](#bm-ener-318), [BM-ENER-319](#bm-ener-319), [BM-ENER-320](#bm-ener-320)

**Implementierung** [`_Transition._release_inverter`](../../custom_components/battery_manager/coordinated_supply.py#L1281), [`_refresh_request`](../../custom_components/battery_manager/coordinated_supply.py#L302), [`execute_coordinated_support`](../../custom_components/battery_manager/coordinated_supply.py#L237), [`BatteryManagerCoordinator._confirm_inverter_limit`](../../custom_components/battery_manager/coordinator.py#L6391), [`BatteryManagerCoordinator._write_inverter_limit`](../../custom_components/battery_manager/coordinator.py#L6413), [`LiveACRuntime.run`](../../custom_components/battery_manager/live_ac.py#L672)

<a id="adr-054"></a>
#### ADR-054 · Binäre Live-AC-Freigabe

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Binäre Live-AC-Freigabe.** Der Inverter schaltet auf volle Leistung.

**Alternativen** Beliebige Zwischenwerte zulassen oder langsamen Plan ohne aktuelle Leistungsprüfung übernehmen.

**Beschluss** Der Inverter schaltet auf volle Leistung. Hysterese, 35-Sekunden-Energiereserve und Gültigkeit des Quellslots begrenzen die schnelle Entscheidung.

**Folgen** Nur null oder Maximalleistung sind zulässig. Die gemeinsame Marktverteilung bleibt bindend.

**Grundlage** [BM-ENER-035](04-energie.md#bm-ener-035) · [BM-ENER-037](04-energie.md#bm-ener-037)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-054)

**Betroffene Regeln** [BM-ENER-035](#bm-ener-035), [BM-ENER-037](#bm-ener-037), [BM-ENER-038](#bm-ener-038), [BM-ENER-039](#bm-ener-039), [BM-ENER-040](#bm-ener-040)

**Implementierung** [`live_ac_decision`](../../custom_components/battery_manager/core/live_ac.py#L34), [`LiveACRuntime._tick`](../../custom_components/battery_manager/live_ac.py#L110), [`LiveACRuntime.planned_limit`](../../custom_components/battery_manager/live_ac.py#L612), [`LiveACRuntime.refresh`](../../custom_components/battery_manager/live_ac.py#L508)

<a id="adr-055"></a>
#### ADR-055 · Optionale und bindende Lastsignale

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Optionale und bindende Lastsignale.** Ein fehlender Messwert hat je nach Geräteausrüstung andere Bedeutung.

**Alternativen** Alle Sensoren grundsätzlich verlangen oder alle Verluste idempotent ignorieren.

**Beschluss** Ein fehlender Messwert hat je nach Geräteausrüstung andere Bedeutung. Pflichtmessung und Verfügbarkeit werden getrennt konfiguriert.

**Folgen** Bestätigte Null bleibt gültig. Nach Rückkehr der Quelle wird neu bewertet.

**Grundlage** [BM-LAST-001](05-verbraucher.md#bm-last-001) · [BM-LAST-002](05-verbraucher.md#bm-last-002)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-055)

**Betroffene Regeln** [BM-LAST-001](#bm-last-001), [BM-LAST-002](#bm-last-002), [BM-LAST-003](#bm-last-003), [BM-LAST-004](#bm-last-004), [BM-LAST-005](#bm-last-005), [BM-LAST-013](#bm-last-013), [BM-LAST-014](#bm-last-014), [BM-LAST-015](#bm-last-015)

**Implementierung** [`SurplusLoadSubentryFlow._basic_schema`](../../custom_components/battery_manager/config_flow.py#L1801), [`_validate_load_control`](../../custom_components/battery_manager/config_flow.py#L965), [`BatteryManagerCoordinator._observe_load_availability`](../../custom_components/battery_manager/coordinator.py#L8727), [`availability_reported`](../../custom_components/battery_manager/load_safety.py#L57), [`load_sources_available`](../../custom_components/battery_manager/load_safety.py#L66)

<a id="adr-056"></a>
#### ADR-056 · Lastaufträge bis zur Rückmeldung überwachen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Lastaufträge bis zur Rückmeldung überwachen.** Eine Freigabe kann zwischen Planung und Versand entfallen.

**Alternativen** Auftrag bei erfolgreichem HA-Dienst als abgeschlossen buchen.

**Beschluss** Eine Freigabe kann zwischen Planung und Versand entfallen. Der Ausführungspfad prüft Besitz, Verfügbarkeit und Zielstellung erneut.

**Folgen** Eigene erreichbare Pfade stoppen, fremde Aktoren bleiben unangetastet und Wiederholungen sind begrenzt.

**Grundlage** [BM-LAST-006](05-verbraucher.md#bm-last-006) · [BM-LAST-007](05-verbraucher.md#bm-last-007)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-056)

**Betroffene Regeln** [BM-LAST-006](#bm-last-006), [BM-LAST-007](#bm-last-007), [BM-LAST-008](#bm-last-008), [BM-LAST-009](#bm-last-009), [BM-LAST-010](#bm-last-010), [BM-LAST-021](#bm-last-021), [BM-LAST-022](#bm-last-022)

**Implementierung** [`SurplusLoadRecommendationSensor.is_on`](../../custom_components/battery_manager/binary_sensor.py#L177), [`_execute_load_switching`](../../custom_components/battery_manager/load_actuation.py#L1919), [`reconcile_feedback`](../../custom_components/battery_manager/load_actuation.py#L1526), [`reject_foreign_load_on`](../../custom_components/battery_manager/load_actuation.py#L924), [`queue_unavailable_load_stop`](../../custom_components/battery_manager/load_safety.py#L80)

<a id="adr-057"></a>
#### ADR-057 · Kaskaden stufenweise in Betrieb nehmen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Kaskaden stufenweise in Betrieb nehmen.** Eine nachgelagerte Last braucht jeden vorgelagerten Pfad.

**Alternativen** Alle Kaskadenstufen mit einer einzigen Auftragssalve einschalten.

**Beschluss** Eine nachgelagerte Last braucht jeden vorgelagerten Pfad. Neue Messungen, Ausgang und Leistung belegen den Fortschritt.

**Folgen** Ein Ausfall blockiert den betroffenen Abschnitt. Beim Wechsel bleiben notwendige bestätigte Ausgänge erhalten.

**Grundlage** [BM-LAST-011](05-verbraucher.md#bm-last-011) · [BM-LAST-012](05-verbraucher.md#bm-last-012)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-057)

**Betroffene Regeln** [BM-LAST-011](#bm-last-011), [BM-LAST-012](#bm-last-012), [BM-LAST-040](#bm-last-040), [BM-LAST-041](#bm-last-041), [BM-LAST-042](#bm-last-042)

**Implementierung** [`CascadeManager._handover`](../../custom_components/battery_manager/cascade_manager.py#L4438), [`CascadeManager._load_sources_available`](../../custom_components/battery_manager/cascade_manager.py#L4629), [`CascadeManager._power_proven`](../../custom_components/battery_manager/cascade_manager.py#L4556), [`CascadeManager._reconcile_after_restart`](../../custom_components/battery_manager/cascade_manager.py#L3706), [`CascadeManager._wake`](../../custom_components/battery_manager/cascade_manager.py#L3597), [`CascadeManager.planning_blocked_load_ids`](../../custom_components/battery_manager/cascade_manager.py#L1028)

<a id="adr-058"></a>
#### ADR-058 · Laststeuerung dauerhaft abgeben

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Laststeuerung dauerhaft abgeben.** Ein abgegebenes Gerät darf auch in einer Kaskade keine alten Startrechte behalten.

**Alternativen** Aktuellen Automatikplan bei Rückgabe ohne neue Freigabe wieder aufnehmen.

**Beschluss** Ein abgegebenes Gerät darf auch in einer Kaskade keine alten Startrechte behalten. Die Übergabe widerruft laufende Berechtigungen und speichert den Zustand.

**Folgen** Erneute Steuerung verlangt frische Freigaben.

**Grundlage** [BM-LAST-024](05-verbraucher.md#bm-last-024) · [BM-LAST-025](05-verbraucher.md#bm-last-025)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-058)

**Betroffene Regeln** [BM-LAST-024](#bm-last-024), [BM-LAST-025](#bm-last-025), [BM-LAST-044](#bm-last-044)

**Implementierung** [`CascadeManager._set_enabled_locked`](../../custom_components/battery_manager/cascade_manager.py#L1087), [`CascadeManager.async_set_enabled`](../../custom_components/battery_manager/cascade_manager.py#L1049), [`CascadeManager.release_member_control`](../../custom_components/battery_manager/cascade_manager.py#L347), [`BatteryManagerCoordinator._release_load_control`](../../custom_components/battery_manager/coordinator.py#L2814), [`BatteryManagerCoordinator.async_release_load`](../../custom_components/battery_manager/coordinator.py#L2710), [`BatteryManagerCoordinator.set_load_enabled`](../../custom_components/battery_manager/coordinator.py#L2863), [`load_ownership`](../../custom_components/battery_manager/runtime_restore.py#L45), [`RuntimeStore.async_book_handover`](../../custom_components/battery_manager/runtime_store.py#L107)

<a id="adr-059"></a>
#### ADR-059 · Schutz vor Mindestlaufzeit

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Schutz vor Mindestlaufzeit.** Frischer Netzbezug oder ein erreichtes Ladeziel kann einen laufenden Auftrag unzulässig machen.

**Alternativen** Schutzmaßnahme erst nach Ablauf der Mindestlaufzeit auslösen.

**Beschluss** Frischer Netzbezug oder ein erreichtes Ladeziel kann einen laufenden Auftrag unzulässig machen. Schutz wirkt vor der Laufzeitbindung.

**Folgen** Ein separates Gate beendet die Ladung. Die Neustartpause zählt ab bestätigtem AUS.

**Grundlage** [BM-LAST-026](05-verbraucher.md#bm-last-026) · [BM-ENER-064](04-energie.md#bm-ener-064)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-059)

**Betroffene Regeln** [BM-ENER-064](#bm-ener-064), [BM-ENER-065](#bm-ener-065), [BM-LAST-026](#bm-last-026), [BM-LAST-095](#bm-last-095)

**Implementierung** [`_execute_load_switching`](../../custom_components/battery_manager/load_actuation.py#L1919), [`confirm_state`](../../custom_components/battery_manager/load_actuation.py#L1316), [`_apply_dwell`](../../custom_components/battery_manager/load_decision.py#L416), [`_target`](../../custom_components/battery_manager/load_decision.py#L226), [`confirmation_grid_stop`](../../custom_components/battery_manager/load_safety.py#L223), [`grid_import_w`](../../custom_components/battery_manager/load_safety.py#L149), [`start_blocked`](../../custom_components/battery_manager/load_safety.py#L232)

<a id="adr-060"></a>
#### ADR-060 · Eingang und Lade-Gate trennen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Eingang und Lade-Gate trennen.** Durchleitung kann nach Ladeende weiter nötig sein.

**Alternativen** Laden bei geschütztem Passthrough allein über gemeinsamen Eingang beenden.

**Beschluss** Durchleitung kann nach Ladeende weiter nötig sein. Die Eingangspolitik wertet Schalthoheit, Ausgangsstatus und explizite Abschaltwahl aus.

**Folgen** Herkunft und Bindung schützen fremd eingeschaltete Eingänge. Beim regulären Ende eines geführten Ladevorgangs greift die ausdrückliche Wahl `always_off` auch ohne eigene Einschaltflanke. Beim Verlust der Lastfreigabe gilt deren Schutzregel.

**Grundlage** [BM-LAST-029](05-verbraucher.md#bm-last-029) · [BM-LAST-030](05-verbraucher.md#bm-last-030)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-060)

**Betroffene Regeln** [BM-LAST-029](#bm-last-029), [BM-LAST-030](#bm-last-030), [BM-LAST-034](#bm-last-034), [BM-LAST-093](#bm-last-093)

**Implementierung** [`BatteryManagerCoordinator.async_release_load`](../../custom_components/battery_manager/coordinator.py#L2710), [`BatteryManagerCoordinator.take_over_load_input`](../../custom_components/battery_manager/coordinator.py#L2756), [`_on_origin`](../../custom_components/battery_manager/load_actuation.py#L859), [`input_decision`](../../custom_components/battery_manager/load_actuation.py#L1349), [`input_off_allowed`](../../custom_components/battery_manager/load_actuation.py#L1382), [`restore_load_on_edges`](../../custom_components/battery_manager/load_actuation.py#L621), [`RuntimeStore.async_book_handover`](../../custom_components/battery_manager/runtime_store.py#L107)

<a id="adr-061"></a>
#### ADR-061 · SOC schlafender Speicher qualifizieren

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **SOC schlafender Speicher qualifizieren.** Schlafende Geräte melden zeitweise keinen SOC.

**Alternativen** Bei jedem Schlafzustand einen leeren Speicher annehmen oder den letzten Last-SOC unbegrenzt oder über wechselnde Entitäten hinweg übernehmen.

**Beschluss** Schlafende Geräte melden zeitweise keinen SOC. Letzte Meldung, Bindung und tatsächlicher Ladebetrieb begrenzen den Ersatz. Die Netzladeplanung nutzt dieselbe Quelle für die Energieschätzung.

**Folgen** Stillstand und Ladepause verfälschen den Freeze-Nachweis nicht. Die Herkunft bleibt sichtbar.

**Grundlage** [BM-LAST-032](05-verbraucher.md#bm-last-032) · [BM-LAST-033](05-verbraucher.md#bm-last-033)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-061)

**Betroffene Regeln** [BM-LAST-032](#bm-last-032), [BM-LAST-033](#bm-last-033), [BM-LAST-086](#bm-last-086), [BM-LAST-087](#bm-last-087), [BM-LAST-088](#bm-last-088)

**Implementierung** [`BatteryManagerCoordinator._cached_load_soc`](../../custom_components/battery_manager/coordinator.py#L2574), [`BatteryManagerCoordinator._get_load_states`](../../custom_components/battery_manager/coordinator.py#L3572), [`BatteryManagerCoordinator._remember_load_soc`](../../custom_components/battery_manager/coordinator.py#L2549), [`BatteryManagerCoordinator._soc_observation`](../../custom_components/battery_manager/coordinator.py#L2600), [`BatteryManagerCoordinator._update_soc_stale`](../../custom_components/battery_manager/coordinator.py#L3349), [`BatteryManagerCoordinator._update_telemetry_freeze`](../../custom_components/battery_manager/coordinator.py#L3421), [`_usable_soc`](../../custom_components/battery_manager/core/cascade.py#L43), [`Storage.planning_soc`](../../custom_components/battery_manager/grid_inputs.py#L120), [`allocation`](../../custom_components/battery_manager/grid_inputs.py#L256), [`cached_soc`](../../custom_components/battery_manager/grid_storage.py#L372), [`remember_live_soc`](../../custom_components/battery_manager/grid_storage.py#L514), [`soc_source_sleeping`](../../custom_components/battery_manager/source_health.py#L42), [`BatteryManagerLoadsCard._socObservation`](../../frontend/loads-card.js#L109)

<a id="adr-062"></a>
#### ADR-062 · Endlast und Wiederaufladung vor Zusatzladung

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Endlast und Wiederaufladung vor Zusatzladung.** Aux-Entladung verbraucht zuvor verfügbare Energie.

**Alternativen** Zusatzladung vor Endlast und notwendiger Wiederaufladung einplanen.

**Beschluss** Aux-Entladung verbraucht zuvor verfügbare Energie. Jede Wiederaufladung braucht gleichzeitige verbleibende PV hinter der Hausversorgung.

**Folgen** Nutzlasten und erreichbare Mindestziele gehen zusätzlicher Speicherladung vor.

**Grundlage** [BM-LAST-036](05-verbraucher.md#bm-last-036) · [BM-LAST-037](05-verbraucher.md#bm-last-037)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-062)

**Betroffene Regeln** [BM-LAST-036](#bm-last-036), [BM-LAST-037](#bm-last-037), [BM-LAST-038](#bm-last-038), [BM-LAST-039](#bm-last-039), [BM-LAST-072](#bm-last-072), [BM-LAST-073](#bm-last-073)

**Implementierung** [`_Allocation.storage_phase`](../../custom_components/battery_manager/core/allocation.py#L1523), [`_allocate_recovery_after_continuous_loads`](../../custom_components/battery_manager/core/allocation.py#L1665), [`_direct_storage_supply`](../../custom_components/battery_manager/core/allocation.py#L1629), [`_allocate_aux_now`](../../custom_components/battery_manager/core/cascade.py#L93), [`_recovers_by`](../../custom_components/battery_manager/core/cascade.py#L1034), [`augment_cascade_plans`](../../custom_components/battery_manager/core/cascade.py#L1063)

<a id="adr-063"></a>
#### ADR-063 · Kaskaden in sicherer Reihenfolge abbauen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Kaskaden in sicherer Reihenfolge abbauen.** Eine Topologieänderung kann noch aktive Altaktoren hinterlassen.

**Alternativen** Vorgelagerte Ausgänge vor Abwurf der abhängigen Lade-Gates öffnen.

**Beschluss** Eine Topologieänderung kann noch aktive Altaktoren hinterlassen. Der Controller behält Zuordnung und Besitz bis zur bestätigten Abschaltung.

**Folgen** Lade-Gates gehen vor vorgelagerten Ausgängen aus. Fehler bleiben zur Wiederholung vorgemerkt.

**Grundlage** [BM-LAST-043](05-verbraucher.md#bm-last-043) · [BM-BET-099](06-betrieb.md#bm-bet-099)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-063)

**Betroffene Regeln** [BM-BET-099](#bm-bet-099), [BM-BET-100](#bm-bet-100), [BM-LAST-043](#bm-last-043)

**Implementierung** [`CascadeManager._off_order`](../../custom_components/battery_manager/cascade_manager.py#L904), [`CascadeManager.async_reconcile_topologies`](../../custom_components/battery_manager/cascade_manager.py#L918), [`CascadeManager.async_safe_off`](../../custom_components/battery_manager/cascade_manager.py#L3333), [`CascadeManager.persistent_state_snapshot`](../../custom_components/battery_manager/cascade_manager.py#L755)

<a id="adr-064"></a>
#### ADR-064 · Expliziter Endlasttest mit Wiederherstellung

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Expliziter Endlasttest mit Wiederherstellung.** Der Test verändert reale Aktoren.

**Alternativen** Schnellprüfung ohne gemeinsamen Lock und vorher gespeicherte Stellung durchführen.

**Beschluss** Der Test verändert reale Aktoren. Eine eindeutige Kaskade, gemeinsame Sperre und gespeicherter Ausgangszustand begrenzen den Versuch.

**Folgen** Auch nach Abbruch oder Neustart bleibt die Wiederherstellung erforderlich.

**Grundlage** [BM-LAST-045](05-verbraucher.md#bm-last-045) · [BM-LAST-046](05-verbraucher.md#bm-last-046)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-064)

**Betroffene Regeln** [BM-BET-027](#bm-bet-027), [BM-LAST-045](#bm-last-045), [BM-LAST-046](#bm-last-046), [BM-LAST-047](#bm-last-047)

**Implementierung** [`_cascade_service_target`](../../custom_components/battery_manager/__init__.py#L883), [`CascadeManager._restore_terminal_test_snapshot`](../../custom_components/battery_manager/cascade_manager.py#L1516), [`CascadeManager.async_cancel_terminal_tests`](../../custom_components/battery_manager/cascade_manager.py#L1951), [`CascadeManager.async_recover_terminal_tests`](../../custom_components/battery_manager/cascade_manager.py#L2067), [`CascadeManager.async_test_terminal`](../../custom_components/battery_manager/cascade_manager.py#L1610)

<a id="adr-065"></a>
#### ADR-065 · Historische Messgrenze rekonstruieren

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Historische Messgrenze rekonstruieren.** Kaskaden und vorgeschaltete Versorgungen ändern die Zuordnung im Zeitverlauf. Ein belegter Abschaltvorgang kann einen erwarteten Ausfall von einer Messlücke unterscheiden.

**Alternativen** Historischen Durchleitungsabzug an die aktuelle statt an die damalige Konfiguration binden.

**Beschluss** Kaskaden und vorgeschaltete Versorgungen ändern die Zuordnung im Zeitverlauf. Der Lerner nutzt zeitgültige Konfiguration und belegte Geräteanteile. Ein ausdrücklich gewählter Offline-Modus nutzt nachgewiesenen Ruhezustand innerhalb belegter Recorder-Läufe.

**Folgen** Root-Energie zählt einmal. Unbelegte Stunden bleiben ausgeschlossen und Reparaturen gelten nur für den gewählten Zeitraum.

**Grundlage** [BM-LAST-048](05-verbraucher.md#bm-last-048) · [BM-LAST-049](05-verbraucher.md#bm-last-049)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-065)

**Betroffene Regeln** [BM-BET-028](#bm-bet-028), [BM-LAST-048](#bm-last-048), [BM-LAST-049](#bm-last-049), [BM-LAST-050](#bm-last-050), [BM-LAST-064](#bm-last-064), [BM-LAST-089](#bm-last-089)

**Implementierung** [`_register_services`](../../custom_components/battery_manager/__init__.py#L220), [`ProfileLearner._appliance_subtractions`](../../custom_components/battery_manager/history_profile.py#L3404), [`ProfileLearner._fetch_configuration_epochs`](../../custom_components/battery_manager/history_profile.py#L2499), [`ProfileLearner._load_series`](../../custom_components/battery_manager/history_profile.py#L3386), [`ProfileLearner.async_repair_history`](../../custom_components/battery_manager/history_profile.py#L2407), [`_reported_offline_spans`](../../custom_components/battery_manager/history_profile.py#L3918)

<a id="adr-066"></a>
#### ADR-066 · Lauf und Programmwahl getrennt behandeln

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Lauf und Programmwahl getrennt behandeln.** Eine Auswahl kann lange vor dem Start vorliegen.

**Alternativen** Programmauswahl im Stillstand als aktiven Lauf interpretieren.

**Beschluss** Eine Auswahl kann lange vor dem Start vorliegen. Betriebszustand und normierte Dauer bestimmen den aktiven Lauf.

**Folgen** Die Vorschau verwendet die Auswahl im Stillstand. Restverbrauch laufender Programme zählt einmal.

**Grundlage** [BM-LAST-051](05-verbraucher.md#bm-last-051) · [BM-LAST-052](05-verbraucher.md#bm-last-052)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-066)

**Betroffene Regeln** [BM-LAST-051](#bm-last-051), [BM-LAST-052](#bm-last-052), [BM-LAST-053](#bm-last-053), [BM-LAST-054](#bm-last-054), [BM-LAST-057](#bm-last-057), [BM-LAST-061](#bm-last-061), [BM-LAST-074](#bm-last-074)

**Implementierung** [`duration_hours`](../../custom_components/battery_manager/appliance_learning.py#L168), [`ApplianceRuntime.planning_values`](../../custom_components/battery_manager/appliance_runtime.py#L164), [`ApplianceSubentryFlow._schema`](../../custom_components/battery_manager/config_flow.py#L2229), [`BatteryManagerCoordinator._get_appliance_runs`](../../custom_components/battery_manager/coordinator.py#L3920), [`_apply_appliance_runs`](../../custom_components/battery_manager/core/series.py#L458), [`appliance_run_energy`](../../custom_components/battery_manager/core/series.py#L491), [`insert_appliance_run`](../../custom_components/battery_manager/core/series.py#L510)

<a id="adr-067"></a>
#### ADR-067 · Geräteprofile aus vollständigen Läufen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Geräteprofile aus vollständigen Läufen.** Versorgungsverlust und Messlücken können einen Abschluss vortäuschen.

**Alternativen** Unvollständige Läufe und aktuelle Vorschau in dieselbe Lernstichprobe aufnehmen.

**Beschluss** Versorgungsverlust und Messlücken können einen Abschluss vortäuschen. Die Beobachtung bindet das aktive Programm und bevorzugt Zählerdifferenzen.

**Folgen** Nur vollständige Paare bilden den Programmmedian. Abgelehnte Proben bleiben mit Grund sichtbar.

**Grundlage** [BM-LAST-055](05-verbraucher.md#bm-last-055) · [BM-LAST-056](05-verbraucher.md#bm-last-056)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-067)

**Betroffene Regeln** [BM-LAST-055](#bm-last-055), [BM-LAST-056](#bm-last-056), [BM-LAST-058](#bm-last-058), [BM-LAST-059](#bm-last-059), [BM-LAST-060](#bm-last-060), [BM-LAST-062](#bm-last-062), [BM-LAST-063](#bm-last-063), [BM-LAST-091](#bm-last-091)

**Implementierung** [`ApplianceLearning._finish`](../../custom_components/battery_manager/appliance_learning.py#L493), [`ApplianceLearning._measurement`](../../custom_components/battery_manager/appliance_learning.py#L473), [`ApplianceLearning.observe`](../../custom_components/battery_manager/appliance_learning.py#L374), [`ApplianceLearning.restore_programs`](../../custom_components/battery_manager/appliance_learning.py#L326), [`observation_block`](../../custom_components/battery_manager/appliance_learning.py#L118), [`ApplianceRuntime._snapshot`](../../custom_components/battery_manager/appliance_runtime.py#L360), [`ApplianceSensor.extra_state_attributes`](../../custom_components/battery_manager/appliance_sensor.py#L97)

<a id="adr-068"></a>
#### ADR-068 · Gerätedaten unabhängig vom Startrat

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Gerätedaten unabhängig vom Startrat.** Bekannte Profile bleiben bei ausstehendem Plan nützlich.

**Alternativen** Gerätestatus nur zusammen mit erfolgreicher Planung bereitstellen.

**Beschluss** Bekannte Profile bleiben bei ausstehendem Plan nützlich. Empfehlungen erfordern einen vollständigen versorgbaren Lauf und eine aktuelle Antwortgeneration.

**Folgen** Start bleibt Bedienersache. Veraltete Antworten dürfen keinen Rat zurückbringen.

**Grundlage** [BM-LAST-065](05-verbraucher.md#bm-last-065) · [BM-LAST-090](05-verbraucher.md#bm-last-090)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-068)

**Betroffene Regeln** [BM-BET-015](#bm-bet-015), [BM-BET-016](#bm-bet-016), [BM-BET-086](#bm-bet-086), [BM-LAST-065](#bm-last-065), [BM-LAST-090](#bm-last-090)

**Implementierung** [`ApplianceRuntime._recommendation`](../../custom_components/battery_manager/appliance_runtime.py#L341), [`ApplianceRuntime.plan_failed`](../../custom_components/battery_manager/appliance_runtime.py#L336), [`ApplianceSensor.native_value`](../../custom_components/battery_manager/appliance_sensor.py#L72), [`appliance_windows`](../../custom_components/battery_manager/core/optimize.py#L827), [`BatteryManagerAppliancesCard._acceptsResponse`](../../frontend/appliances-card.js#L313), [`BatteryManagerAppliancesCard._refresh`](../../frontend/appliances-card.js#L235)

<a id="adr-069"></a>
#### ADR-069 · Auffällige Laufleistung getrennt behandeln

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Auffällige Laufleistung getrennt behandeln.** Leistungsabweichung, gehaltene Last und Behälterprognose brauchen unterschiedliche Reaktionen.

**Alternativen** Aus anhaltender Abweichung ohne belegtes Messfenster Schutz oder neue Lernleistung ableiten.

**Beschluss** Leistungsabweichung, gehaltene Last und Behälterprognose brauchen unterschiedliche Reaktionen. Gehaltene Läufe nutzen eine Gegenplanung. Für Meldungen bietet der Dialog nur geeignete Benachrichtigungsziele an.

**Folgen** Abweichungen und Füllprognosen bleiben als Hinweise erkennbar. Schalten setzt den zulässigen Lastpfad voraus.

**Grundlage** [BM-LAST-077](05-verbraucher.md#bm-last-077) · [BM-LAST-078](05-verbraucher.md#bm-last-078)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-069)

**Betroffene Regeln** [BM-LAST-077](#bm-last-077), [BM-LAST-078](#bm-last-078), [BM-LAST-079](#bm-last-079)

**Implementierung** [`_notify_services`](../../custom_components/battery_manager/config_flow.py#L340), [`_notify_targets`](../../custom_components/battery_manager/config_flow.py#L352), [`BatteryManagerCoordinator._latch_hold_ok`](../../custom_components/battery_manager/coordinator.py#L7648), [`BatteryManagerCoordinator._latch_shadow_active`](../../custom_components/battery_manager/coordinator.py#L7606), [`BatteryManagerCoordinator._update_power_warnings`](../../custom_components/battery_manager/coordinator.py#L2135), [`BatteryManagerCoordinator._update_tank_forecast`](../../custom_components/battery_manager/coordinator.py#L2358)

<a id="adr-070"></a>
#### ADR-070 · Fossibot über separaten Blueprint ansteuern

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Fossibot über separaten Blueprint ansteuern.** Das Gerät verlangt einen erreichbaren Timer und versorgten Eingang.

**Alternativen** Pausenlogik als integralen Batterieaktor ohne getrennte HA-Automation behandeln.

**Beschluss** Das Gerät verlangt einen erreichbaren Timer und versorgten Eingang. Die Automation gleicht die Berechtigung auch bei Rückkehr und Neustart ab.

**Folgen** Fortgesetztes Laden bei gesperrtem Helfer erzeugt nach zwei Minuten eine Störungsmeldung.

**Grundlage** [BM-LAST-081](05-verbraucher.md#bm-last-081) · [BM-LAST-082](05-verbraucher.md#bm-last-082)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-070)

**Betroffene Regeln** [BM-LAST-081](#bm-last-081), [BM-LAST-082](#bm-last-082), [BM-LAST-083](#bm-last-083)

**Implementierung** [`actions`](../../blueprints/automation/battery_manager/fossibot_charge_pause.yaml#L109), [`triggers.charge_pause_failed`](../../blueprints/automation/battery_manager/fossibot_charge_pause.yaml#L96), [`triggers.device_returned`](../../blueprints/automation/battery_manager/fossibot_charge_pause.yaml#L72), [`triggers.permission_changed`](../../blueprints/automation/battery_manager/fossibot_charge_pause.yaml#L64), [`triggers.startup`](../../blueprints/automation/battery_manager/fossibot_charge_pause.yaml#L99)

<a id="adr-071"></a>
#### ADR-071 · Lastansichten an den elektrischen Pfad binden

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Lastansichten an den elektrischen Pfad binden.** Eine Kaskade darf nicht zugleich als eigenständige Last erscheinen.

**Alternativen** Kaskadenkomponenten zusätzlich als eigenständige Lasten ausweisen.

**Beschluss** Eine Kaskade darf nicht zugleich als eigenständige Last erscheinen. Auswahl und Energie folgen Lastidentität und tatsächlich gebuchten Intervallen.

**Folgen** Ausführungsgrenzen und aus Speichern gelieferte Endlastenergie bleiben nachvollziehbar.

**Grundlage** [BM-LAST-085](05-verbraucher.md#bm-last-085) · [BM-BET-008](06-betrieb.md#bm-bet-008)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-071)

**Betroffene Regeln** [BM-BET-008](#bm-bet-008), [BM-BET-009](#bm-bet-009), [BM-BET-010](#bm-bet-010), [BM-BET-011](#bm-bet-011), [BM-LAST-085](#bm-last-085)

**Implementierung** [`execution_attributes`](../../custom_components/battery_manager/execution.py#L132), [`BatteryManagerCascadeCard._decisions`](../../frontend/cascade-card.js#L1058), [`BatteryManagerCascadeCard._energy`](../../frontend/cascade-card.js#L377), [`BatteryManagerLoadsCard._allCascades`](../../frontend/loads-card.js#L36), [`BatteryManagerLoadsCard._renderCascade`](../../frontend/loads-card.js#L134), [`executionLines`](../../frontend/reports.js#L436)

<a id="adr-072"></a>
#### ADR-072 · Planstatus und Gerätewirklichkeit sichtbar halten

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Planstatus und Gerätewirklichkeit sichtbar halten.** Das gemeinsame Kartenmodul kann auf eine ausgefallene Prognose treffen.

**Alternativen** Alten Plan als frisch darstellen, alle Geräteinformationen bei Planverlust verbergen oder bei Preislücken nur den äußeren Zeitraum anzeigen.

**Beschluss** Das gemeinsame Kartenmodul kann auf eine ausgefallene Prognose treffen. Der letzte Stand bleibt an dieselbe Entität gebunden und der Planungsstatus unabhängig abrufbar.

**Folgen** Kennzeichnung, Quellenqualität und Inverter-Istwert grenzen die Anzeige von einer aktuellen Freigabe ab. Die Markt- und Quellenberichte verwenden dieselben zusammenhängenden Preisabschnitte. Benachbarte Intervalle werden nach absoluter Zeit zusammengefasst. Dadurch bleiben Lücken und frühere Zeiträume abgelaufener Reihen sichtbar, ohne die wirtschaftliche Freigabe zu ändern. Bei gekürzter Quellenliste bleibt ein Platz für die Marktquelle reserviert.

**Grundlage** [BM-BET-001](06-betrieb.md#bm-bet-001) · [BM-BET-002](06-betrieb.md#bm-bet-002) · [BM-BET-006](06-betrieb.md#bm-bet-006)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-072)

**Betroffene Regeln** [BM-BET-001](#bm-bet-001), [BM-BET-002](#bm-bet-002), [BM-BET-003](#bm-bet-003), [BM-BET-004](#bm-bet-004), [BM-BET-005](#bm-bet-005), [BM-BET-006](#bm-bet-006), [BM-BET-120](#bm-bet-120)

**Implementierung** [`_async_setup_card`](../../custom_components/battery_manager/__init__.py#L161), [`_coverage_intervals`](../../custom_components/battery_manager/market.py#L44), [`read_prices`](../../custom_components/battery_manager/market.py#L56), [`calculate`](../../custom_components/battery_manager/planning_cycle.py#L83), [`BatteryManagerSocForecastSensor.extra_state_attributes`](../../custom_components/battery_manager/sensor.py#L756), [`PlanningStatusSensor.extra_state_attributes`](../../custom_components/battery_manager/sensor.py#L621), [`BatteryManagerConsumptionCard._renderChart`](../../frontend/consumption-card.js#L321), [`BatteryManagerForecastCard._showSlot`](../../frontend/forecast-card.js#L1140), [`PlanDisplay.read`](../../frontend/plan-state.js#L4), [`coverageRows`](../../frontend/reports.js#L322), [`inverterControlReport`](../../frontend/reports.js#L269), [`reserveReport`](../../frontend/reports.js#L727), [`sourceHealthReport`](../../frontend/reports.js#L400), [`stateNotice`](../../frontend/reports.js#L249)

<a id="adr-073"></a>
#### ADR-073 · Diagramme auf realer Zeitachse bedienen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Diagramme auf realer Zeitachse bedienen.** Lokale Stunden können doppelt auftreten und Zeitreihen Lücken haben.

**Alternativen** Slotindex und lokale Stundenbeschriftung ohne Offset oder reale Zeitachse verwenden.

**Beschluss** Lokale Stunden können doppelt auftreten und Zeitreihen Lücken haben. Auswahl, Zeitzone und Grenzen werden gemeinsam ausgewertet.

**Folgen** Tastatur und Zeiger zeigen den passenden Abschnitt und begrenzen Teilenergie am Horizont.

**Grundlage** [BM-BET-012](06-betrieb.md#bm-bet-012) · [BM-BET-013](06-betrieb.md#bm-bet-013)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-073)

**Betroffene Regeln** [BM-BET-012](#bm-bet-012), [BM-BET-013](#bm-bet-013), [BM-BET-014](#bm-bet-014), [BM-BET-084](#bm-bet-084), [BM-BET-085](#bm-bet-085)

**Implementierung** [`BatteryManagerCascadeCard._bindCharts`](../../frontend/cascade-card.js#L1266), [`BatteryManagerConsumptionCard._renderChart`](../../frontend/consumption-card.js#L321), [`BatteryManagerConsumptionCard._showSlot`](../../frontend/consumption-card.js#L963), [`BatteryManagerForecastCard._onKeyDown`](../../frontend/forecast-card.js#L1077), [`dateTimeFormat`](../../frontend/time.js#L30), [`selectionTime`](../../frontend/time.js#L49)

<a id="adr-074"></a>
#### ADR-074 · Sprache nach Empfänger wählen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Sprache nach Empfänger wählen.** Benutzersprache und Anlagensprache können abweichen.

**Alternativen** Kartensprache und Systemsprache stets aus derselben Einstellung ableiten.

**Beschluss** Benutzersprache und Anlagensprache können abweichen. Karten übersetzen bei Sprachwechsel, Meldungen und Exporttabellen verwenden die Systemsprache.

**Folgen** Englischer Rückfall und eigene Titel bleiben erhalten. Übersetzungsschlüssel und Platzhalter müssen übereinstimmen.

**Grundlage** [BM-BET-017](06-betrieb.md#bm-bet-017) · [BM-BET-018](06-betrieb.md#bm-bet-018)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-074)

**Betroffene Regeln** [BM-BET-017](#bm-bet-017), [BM-BET-018](#bm-bet-018), [BM-BET-019](#bm-bet-019), [BM-BET-020](#bm-bet-020), [BM-BET-078](#bm-bet-078), [BM-BET-079](#bm-bet-079), [BM-BET-080](#bm-bet-080)

**Implementierung** [`format_hourly_details_table`](../../custom_components/battery_manager/debug_utils.py#L29), [`format_learned_profiles_table`](../../custom_components/battery_manager/debug_utils.py#L100), [`message`](../../custom_components/battery_manager/localization.py#L65), [`BatteryManagerCascadeCard._phaseTitle`](../../frontend/cascade-card.js#L962), [`localize`](../../frontend/translations.js#L1462), [`uiLanguage`](../../frontend/translations.js#L1452)

<a id="adr-075"></a>
#### ADR-075 · Einspeiseplan als eigene Reihe veröffentlichen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Einspeiseplan als eigene Reihe veröffentlichen.** Geplante Leistung und Tagesenergie beschreiben unterschiedliche Zeiträume.

**Alternativen** Einspeiseplan nur als Gesamtmenge oder als nicht getrennte SOC-Spur zeigen.

**Beschluss** Geplante Leistung und Tagesenergie beschreiben unterschiedliche Zeiträume. Die Integration veröffentlicht beide und richtet die Steuerentitäten bedarfsabhängig ein.

**Folgen** Die Auswahl multipliziert die Leistung mit der realen Dauer. Tageswerte stammen aus der veröffentlichten Bilanz.

**Grundlage** [BM-BET-093](06-betrieb.md#bm-bet-093) · [BM-BET-094](06-betrieb.md#bm-bet-094)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-075)

**Betroffene Regeln** [BM-BET-093](#bm-bet-093), [BM-BET-094](#bm-bet-094), [BM-BET-095](#bm-bet-095), [BM-BET-096](#bm-bet-096)

**Implementierung** [`_forecast_fields`](../../custom_components/battery_manager/plan_publication.py#L321), [`async_setup_entry`](../../custom_components/battery_manager/sensor.py#L186), [`async_setup_entry`](../../custom_components/battery_manager/switch.py#L30), [`BatteryManagerForecastCard._showSlot`](../../frontend/forecast-card.js#L1140), [`BatteryManagerForecastCard._statsLine`](../../frontend/forecast-card.js#L333)

<a id="adr-076"></a>
#### ADR-076 · Dateiexporte lokal begrenzen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Dateiexporte lokal begrenzen.** Profile und Stundenpläne enthalten private Betriebsdaten.

**Alternativen** Beliebige Dateipfade zulassen oder Dienste auf öffentliche Webdateien beschränken.

**Beschluss** Profile und Stundenpläne enthalten private Betriebsdaten. Der Dienst prüft Eintrag, Zielbereich und Dateiendung.

**Folgen** Ohne Stundenplan entsteht ein Dienstfehler. Standardziele bleiben im privaten Konfigurationsbereich.

**Grundlage** [Zugriff und Exportpfad](../F-079.md) · Die [Sicherheitsrichtlinie](../../SECURITY.md#security-relevant-design) beschreibt seit der [Korrektur](offene-punkte.md#gap-0012) die private Ablage und Kontobindung.

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-076)

**Betroffene Regeln** [BM-BET-021](#bm-bet-021), [BM-BET-022](#bm-bet-022), [BM-BET-023](#bm-bet-023), [BM-BET-024](#bm-bet-024), [BM-BET-089](#bm-bet-089), [BM-BET-092](#bm-bet-092)

**Implementierung** [`_async_export_hourly_details`](../../custom_components/battery_manager/__init__.py#L984), [`_async_export_learned_profiles`](../../custom_components/battery_manager/__init__.py#L1006), [`_async_write_export`](../../custom_components/battery_manager/__init__.py#L937), [`_validate_file_path`](../../custom_components/battery_manager/__init__.py#L97)

<a id="adr-077"></a>
#### ADR-077 · Download an Konto und Frist binden

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Download an Konto und Frist binden.** Eine URL darf weder Zugriff gewähren noch den privaten Pfad offenlegen.

**Alternativen** Öffentliche Datei oder kontoungebundene Freigabe mit bei Neustart neuer Frist verwenden.

**Beschluss** Eine URL darf weder Zugriff gewähren noch den privaten Pfad offenlegen. Ein privates Register speichert Inhalt, Konto und Ablauf.

**Folgen** Abrufe prüfen Berechtigung und ursprüngliche Stundenfrist auch nach Neustart. Der Hinweis erläutert den Zugriff.

**Grundlage** [Zugriff und Exportpfad](../F-079.md) · Kontobindung und Ablauf separat belegen.

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-077)

**Betroffene Regeln** [BM-BET-025](#bm-bet-025), [BM-BET-026](#bm-bet-026), [BM-BET-081](#bm-bet-081), [BM-BET-090](#bm-bet-090), [BM-BET-091](#bm-bet-091)

**Implementierung** [`Downloads._schedule`](../../custom_components/battery_manager/downloads.py#L74), [`Downloads.create`](../../custom_components/battery_manager/downloads.py#L99), [`Downloads.restore`](../../custom_components/battery_manager/downloads.py#L48), [`read_download`](../../custom_components/battery_manager/downloads.py#L131), [`BatteryManagerDownload.showRequest`](../../frontend/download-panel.js#L28)

<a id="adr-078"></a>
#### ADR-078 · Lesende Geräteabfrage über HA

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Lesende Geräteabfrage über HA.** Die Geräteansicht braucht leseberechtigte Detaildaten ohne Lernvorgang.

**Alternativen** Gerätebestand ohne authentifizierte HA-Verbindung liefern oder beim Lesen Lernarbeit auslösen.

**Beschluss** Die Geräteansicht braucht leseberechtigte Detaildaten ohne Lernvorgang. Der WebSocket prüft das aktive Konto und beschränkt Antworten auf zugängliche Einträge und ausgewählte Geräte.

**Folgen** Fremde Geräte und entladene Einträge werden zurückgewiesen.

**Grundlage** [BM-BET-029](06-betrieb.md#bm-bet-029) · [BM-BET-030](06-betrieb.md#bm-bet-030)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-078)

**Betroffene Regeln** [BM-BET-029](#bm-bet-029), [BM-BET-030](#bm-bet-030), [BM-BET-031](#bm-bet-031), [BM-BET-032](#bm-bet-032)

**Implementierung** [`appliance_snapshot`](../../custom_components/battery_manager/appliance_api.py#L71), [`async_register_appliance_api`](../../custom_components/battery_manager/appliance_api.py#L59), [`ApplianceRuntime.payload`](../../custom_components/battery_manager/appliance_runtime.py#L530)

<a id="adr-079"></a>
#### ADR-079 · Diagnosen und Journal lokal halten

[Quelle](entscheidungen.md)

**Status** Aktiv dokumentiert · Fachstatus je Regel

**Kontext** **Diagnosen und Journal lokal halten.** Konfiguration und Betriebsverlauf enthalten private Informationen.

**Alternativen** Journal und Diagnosen an einen externen Dienst senden oder gesamte Konfiguration ungefiltert ausgeben.

**Beschluss** Konfiguration und Betriebsverlauf enthalten private Informationen. Diagnosen redigieren Geheimnisse und die Aufzeichnung nutzt lokalen Speicher.

**Folgen** Eine Diagnoseausgabe erfordert keinen automatischen externen Versand.

**Grundlage** [Sicherheitsrichtlinie](../../SECURITY.md#security-relevant-design) · Der Umgang mit persönlichen Diagnosedaten bleibt Betreiberverantwortung.

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-079)

**Betroffene Regeln** [BM-BET-033](#bm-bet-033), [BM-BET-034](#bm-bet-034)

**Implementierung** [`_core_config`](../../custom_components/battery_manager/diagnostics.py#L37), [`_subentries`](../../custom_components/battery_manager/diagnostics.py#L47), [`async_get_config_entry_diagnostics`](../../custom_components/battery_manager/diagnostics.py#L101), [`OperationRecorder.schedule_storage`](../../custom_components/battery_manager/operation_recorder.py#L497)

<a id="adr-080"></a>
#### ADR-080 · Messungen dem wirksamen Plan zuordnen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Messungen dem wirksamen Plan zuordnen.** Aktoranfrage, Dienstergebnis und Rückmeldung sind verschiedene Ereignisse.

**Alternativen** Dienst und spätere physische Rückmeldung zu einem Ereignis zusammenziehen.

**Beschluss** Aktoranfrage, Dienstergebnis und Rückmeldung sind verschiedene Ereignisse. Das Journal erfasst gebundene Quellen und teilt Intervalle beim Plan- oder Tageswechsel.

**Folgen** Frischegrenze und maximal 300 Sekunden begrenzen die Integration. Ausfälle zählen als Lücke. Der veröffentlichte Abschlusszeitpunkt ordnet die gemessene Spanne der heutigen Bilanz zu. Bei unterbrochener Beobachtung fehlt der Zeitwert.

**Grundlage** [BM-BET-035](06-betrieb.md#bm-bet-035) · [BM-BET-036](06-betrieb.md#bm-bet-036)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-080)

**Betroffene Regeln** [BM-BET-035](#bm-bet-035), [BM-BET-036](#bm-bet-036), [BM-BET-037](#bm-bet-037), [BM-BET-038](#bm-bet-038), [BM-BET-039](#bm-bet-039), [BM-BET-040](#bm-bet-040), [BM-BET-041](#bm-bet-041)

**Implementierung** [`OperationHistory._interval`](../../custom_components/battery_manager/operation_history.py#L590), [`OperationHistory.break_observation`](../../custom_components/battery_manager/operation_history.py#L694), [`OperationHistory.measured_until`](../../custom_components/battery_manager/operation_history.py#L520), [`OperationHistory.sample`](../../custom_components/battery_manager/operation_history.py#L524), [`OperationRecorder._observe`](../../custom_components/battery_manager/operation_recorder.py#L288), [`OperationRecorder._sources`](../../custom_components/battery_manager/operation_recorder.py#L199), [`OperationRecorder.plan`](../../custom_components/battery_manager/operation_recorder.py#L406)

<a id="adr-081"></a>
#### ADR-081 · Archivbestand mehrfach begrenzen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Archivbestand mehrfach begrenzen.** Alter, Ereigniszahl, logischer Umfang und physische Dateigröße können auseinanderlaufen.

**Alternativen** Ausschließlich Anzahl der Tagesberichte begrenzen.

**Beschluss** Alter, Ereigniszahl, logischer Umfang und physische Dateigröße können auseinanderlaufen. Archiv und Chronik prüfen ihre jeweiligen Grenzen.

**Folgen** Nur zeitlich verwertbare Details und begrenzte Tagesberichte verbleiben. Transaktionsdateien zählen zum Platzbedarf.

**Grundlage** [BM-BET-042](06-betrieb.md#bm-bet-042) · [BM-BET-043](06-betrieb.md#bm-bet-043)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-081)

**Betroffene Regeln** [BM-BET-042](#bm-bet-042), [BM-BET-043](#bm-bet-043), [BM-BET-044](#bm-bet-044), [BM-BET-045](#bm-bet-045), [BM-BET-046](#bm-bet-046), [BM-BET-047](#bm-bet-047), [BM-BET-140](#bm-bet-140)

**Implementierung** [`ArchiveStorage._bounded_atomic`](../../custom_components/battery_manager/archive_storage.py#L1192), [`OperationArchive._trim`](../../custom_components/battery_manager/operation_archive.py#L286), [`OperationHistory._prepare_event`](../../custom_components/battery_manager/operation_history.py#L370), [`OperationHistory._trim`](../../custom_components/battery_manager/operation_history.py#L418), [`OperationHistory.event_time_bounds`](../../custom_components/battery_manager/operation_history.py#L448)

<a id="adr-082"></a>
#### ADR-082 · Archiv parallel und schreibgeschützt übernehmen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Archiv parallel und schreibgeschützt übernehmen.** Eine langsame oder verweigerte Wiederherstellung darf weder erste Planung noch kleine Laufzeitbuchungen blockieren.

**Alternativen** Einrichtung auf vollständige Archivwiederherstellung warten lassen oder vorher überschreiben.

**Beschluss** Eine langsame oder verweigerte Wiederherstellung darf weder erste Planung noch kleine Laufzeitbuchungen blockieren. Frühe Ereignisse werden nachgeführt.

**Folgen** Schreibfreigabe folgt einer gültigen Übernahme oder belegten Erstinstallation. Diagnose zeigt Sperre und Zeitanteile.

**Grundlage** [BM-BET-048](06-betrieb.md#bm-bet-048) · [BM-BET-049](06-betrieb.md#bm-bet-049)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-082)

**Betroffene Regeln** [BM-BET-048](#bm-bet-048), [BM-BET-049](#bm-bet-049), [BM-BET-050](#bm-bet-050), [BM-BET-051](#bm-bet-051), [BM-BET-082](#bm-bet-082), [BM-BET-083](#bm-bet-083), [BM-BET-121](#bm-bet-121), [BM-BET-122](#bm-bet-122), [BM-BET-125](#bm-bet-125)

**Implementierung** [`RestoreTiming.measure`](../../custom_components/battery_manager/archive_codec.py#L39), [`ArchiveStorage.async_load`](../../custom_components/battery_manager/archive_storage.py#L390), [`OperationRecorder.async_restore`](../../custom_components/battery_manager/operation_recorder.py#L95), [`OperationRecorder.restore_diagnostics`](../../custom_components/battery_manager/operation_recorder.py#L437), [`OperationRecorder.start_restore`](../../custom_components/battery_manager/operation_recorder.py#L77), [`RuntimeStore._async_book`](../../custom_components/battery_manager/runtime_store.py#L137)

<a id="adr-083"></a>
#### ADR-083 · Beschädigte Archivteile isolieren

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Beschädigte Archivteile isolieren.** Ein defekter Block kann neben gültigen Stunden liegen.

**Alternativen** Bei einem ungültigen Chunk sämtliche Historie verwerfen.

**Beschluss** Ein defekter Block kann neben gültigen Stunden liegen. Abgleich von Inhalt, Bytezahl, Zeit und Replay-Daten erfolgt vor der Übernahme.

**Folgen** Verifizierte Nachbarn bleiben erhalten. Dekodierte Pläne werden nur bei identischem geprüftem Inhalt wiederverwendet.

**Grundlage** [BM-BET-052](06-betrieb.md#bm-bet-052) · [BM-BET-123](06-betrieb.md#bm-bet-123)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-083)

**Betroffene Regeln** [BM-BET-052](#bm-bet-052), [BM-BET-123](#bm-bet-123), [BM-BET-124](#bm-bet-124), [BM-BET-136](#bm-bet-136)

**Implementierung** [`decode_chunk`](../../custom_components/battery_manager/archive_codec.py#L198), [`ArchiveStorage._decode_archive_chunk`](../../custom_components/battery_manager/archive_storage.py#L713), [`ArchiveStorage._restore_recorded`](../../custom_components/battery_manager/archive_storage.py#L519), [`OperationHistory.restore`](../../custom_components/battery_manager/operation_history.py#L741), [`_DecodedPlans.matches`](../../custom_components/battery_manager/operation_history.py#L76), [`validate_archive_tree`](../../custom_components/battery_manager/operation_history.py#L82)

<a id="adr-084"></a>
#### ADR-084 · Geprüfte Archivgeneration atomar veröffentlichen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Geprüfte Archivgeneration atomar veröffentlichen.** Ein beschädigtes Manifest oder ein nachträglich veränderter Block darf die letzte intakte Sicherung nicht verdrängen.

**Alternativen** Sicherung nach Dateiname oder Größe statt nach validierter Generation auswählen.

**Beschluss** Ein beschädigtes Manifest oder ein nachträglich veränderter Block darf die letzte intakte Sicherung nicht verdrängen. Generationen und vollständige Sequenzen werden abgeglichen.

**Folgen** Erst der sichtbare Manifestwechsel bestätigt die Daten. Auch wartende Schreibstände berücksichtigen die einmalige Freigabe.

**Grundlage** [BM-BET-053](06-betrieb.md#bm-bet-053) · [BM-BET-134](06-betrieb.md#bm-bet-134)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-084)

**Betroffene Regeln** [BM-BET-053](#bm-bet-053), [BM-BET-134](#bm-bet-134), [BM-BET-135](#bm-bet-135), [BM-BET-137](#bm-bet-137), [BM-BET-138](#bm-bet-138), [BM-BET-139](#bm-bet-139)

**Implementierung** [`ArchiveStorage._acknowledge`](../../custom_components/battery_manager/archive_storage.py#L335), [`ArchiveStorage._reconcile_generations`](../../custom_components/battery_manager/archive_storage.py#L728), [`ArchiveStorage._verify_chunk_file`](../../custom_components/battery_manager/archive_storage.py#L1175), [`ArchiveStorage._write`](../../custom_components/battery_manager/archive_storage.py#L932), [`OperationHistory.restore`](../../custom_components/battery_manager/operation_history.py#L741), [`_validate_archive_metadata`](../../custom_components/battery_manager/operation_history.py#L181), [`OperationRecorder.apply_storage_retention`](../../custom_components/battery_manager/operation_recorder.py#L482)

<a id="adr-085"></a>
#### ADR-085 · Reproduzierbares typgeprüftes Replay

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Reproduzierbares typgeprüftes Replay.** Offline-Prüfung benötigt die effektiven Eingaben, Konfiguration und Ergebnisse.

**Alternativen** Aufzeichnung ungeprüft einlesen oder rückwirkend aktuelle Konfiguration einsetzen.

**Beschluss** Offline-Prüfung benötigt die effektiven Eingaben, Konfiguration und Ergebnisse. Das Datenformat erlaubt nur bekannte Typen und Schemata.

**Folgen** Abweichungen bleiben prüfbar und das Betriebsarchiv lässt sich zu Tagesberichten rekonstruieren.

**Grundlage** [BM-BET-054](06-betrieb.md#bm-bet-054) · [BM-BET-055](06-betrieb.md#bm-bet-055)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-085)

**Betroffene Regeln** [BM-BET-054](#bm-bet-054), [BM-BET-055](#bm-bet-055), [BM-BET-087](#bm-bet-087), [BM-BET-088](#bm-bet-088)

**Implementierung** [`decode`](../../custom_components/battery_manager/core/replay.py#L101), [`recording`](../../custom_components/battery_manager/core/replay.py#L142), [`replay`](../../custom_components/battery_manager/core/replay.py#L154), [`timestamp`](../../custom_components/battery_manager/core/replay.py#L92), [`valid_schema`](../../custom_components/battery_manager/core/replay.py#L86), [`replay_history`](../../custom_components/battery_manager/operation_history.py#L864), [`compare`](../../scripts/compare_plan_grids.py#L149), [`evaluate`](../../scripts/evaluate_plan.py#L44), [`compare`](../../scripts/replay_operation.py#L41), [`main`](../../scripts/replay_plan.py#L16)

<a id="adr-086"></a>
#### ADR-086 · Beobachtete Energie zeitgenau vergleichen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Beobachtete Energie zeitgenau vergleichen.** Überlappende Beobachtungen und abweichende Raster verfälschen den Vergleich.

**Alternativen** Beobachtungen unabhängig von Planintervall, Zeitgrenze oder Messabdeckung addieren.

**Beschluss** Überlappende Beobachtungen und abweichende Raster verfälschen den Vergleich. Die Auswertung nutzt eindeutige Intervalle und eine unveränderte Referenz.

**Folgen** Laufzeit und Leistungsabweichung bleiben getrennt. Bekannte Teilflüsse zählen nach tatsächlicher Dauer.

**Grundlage** [BM-BET-056](06-betrieb.md#bm-bet-056) · [BM-BET-057](06-betrieb.md#bm-bet-057)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-086)

**Betroffene Regeln** [BM-BET-056](#bm-bet-056), [BM-BET-057](#bm-bet-057), [BM-BET-058](#bm-bet-058)

**Implementierung** [`expected_interval`](../../custom_components/battery_manager/core/accounting.py#L9), [`compare`](../../scripts/compare_plan_grids.py#L149), [`refine`](../../scripts/compare_plan_grids.py#L34), [`evaluate`](../../scripts/evaluate_plan.py#L44)

<a id="adr-087"></a>
#### ADR-087 · Zählerstände defensiv differenzieren

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Zählerstände defensiv differenzieren.** Neustart, Ausfall und Einheit beeinflussen die Aussagekraft eines Deltas.

**Alternativen** Fehlende Zählermeldung zu Null machen oder den ersten Wert als Zuwachs buchen.

**Beschluss** Neustart, Ausfall und Einheit beeinflussen die Aussagekraft eines Deltas. Je Sensor werden gültige Ausgangswerte und Sprunggrenzen geführt.

**Folgen** Nur plausible Differenzen zählen. Unbekannte Einheiten erhalten den dokumentierten kWh-Ersatz mit Warnung.

**Grundlage** [BM-BET-065](06-betrieb.md#bm-bet-065) · [BM-BET-066](06-betrieb.md#bm-bet-066)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-087)

**Betroffene Regeln** [BM-BET-065](#bm-bet-065), [BM-BET-066](#bm-bet-066), [BM-BET-067](#bm-bet-067), [BM-BET-097](#bm-bet-097), [BM-BET-098](#bm-bet-098), [BM-BET-103](#bm-bet-103), [BM-BET-104](#bm-bet-104), [BM-BET-105](#bm-bet-105)

**Implementierung** [`BatteryManagerCoordinator._counter_delta`](../../custom_components/battery_manager/coordinator.py#L5240), [`BatteryManagerCoordinator._energy_unit_factor`](../../custom_components/battery_manager/coordinator.py#L5219), [`MeterWindow.delta`](../../custom_components/battery_manager/realized_surplus.py#L38), [`meter_balances`](../../custom_components/battery_manager/runtime_restore.py#L421)

<a id="adr-088"></a>
#### ADR-088 · Externe Energie über Abrechnungsgrenzen korrigieren

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Externe Energie über Abrechnungsgrenzen korrigieren.** Außerhalb der Hausmessung betriebene Lasten können Export vortäuschen.

**Alternativen** Externe Energie unmittelbar vollständig abziehen oder offenen Überhang beim Tageswechsel löschen.

**Beschluss** Außerhalb der Hausmessung betriebene Lasten können Export vortäuschen. Nur gemessene externe Lastenergie mindert den Roh-Export. Ein Laufzeitzuwachs ohne Zähler erhöht ausschließlich den verhinderten Export.

**Folgen** Der Tagesstand wechselt lokal. Offene Korrekturschulden überdauern Tageswechsel und Neustart.

**Grundlage** [BM-BET-068](06-betrieb.md#bm-bet-068) · [BM-BET-069](06-betrieb.md#bm-bet-069)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-088)

**Betroffene Regeln** [BM-BET-068](#bm-bet-068), [BM-BET-069](#bm-bet-069), [BM-BET-070](#bm-bet-070), [BM-BET-073](#bm-bet-073), [BM-BET-074](#bm-bet-074), [BM-BET-106](#bm-bet-106), [BM-BET-108](#bm-bet-108)

**Implementierung** [`BatteryManagerCoordinator._update_realized_surplus`](../../custom_components/battery_manager/coordinator.py#L5251), [`update`](../../custom_components/battery_manager/realized_surplus.py#L119), [`persistent_payload`](../../custom_components/battery_manager/runtime_persistence.py#L21), [`meter_balances`](../../custom_components/battery_manager/runtime_restore.py#L421)

<a id="adr-089"></a>
#### ADR-089 · Ist-Anteile getrennt von Planung veröffentlichen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Ist-Anteile getrennt von Planung veröffentlichen.** Zählermeldungen und Plan erscheinen zu verschiedenen Zeiten.

**Alternativen** Ist-Zähler als Planungsinput verwenden oder prognostizierte und gemessene Energie vermischen.

**Beschluss** Zählermeldungen und Plan erscheinen zu verschiedenen Zeiten. Die Darstellung kombiniert den jüngsten Ist-Stand je Größe mit der Restprognose.

**Folgen** Die Bilanz wirkt nicht auf den Plan zurück. Ohne Abdeckung bleibt der Energievergleich unbekannt. Im vorhandenen Ist-Datenblock können einzelne fehlende Werte als null erscheinen. Optionale Energiesensoren folgen der Ausrüstung.

**Grundlage** [BM-BET-007](06-betrieb.md#bm-bet-007) · [BM-BET-064](06-betrieb.md#bm-bet-064)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-089)

**Betroffene Regeln** [BM-BET-007](#bm-bet-007), [BM-BET-064](#bm-bet-064), [BM-BET-071](#bm-bet-071), [BM-BET-072](#bm-bet-072), [BM-BET-075](#bm-bet-075), [BM-BET-076](#bm-bet-076), [BM-BET-077](#bm-bet-077), [BM-BET-101](#bm-bet-101), [BM-BET-102](#bm-bet-102), [BM-BET-107](#bm-bet-107), [BM-BET-109](#bm-bet-109), [BM-BET-110](#bm-bet-110), [BM-BET-111](#bm-bet-111)

**Implementierung** [`BatteryManagerCoordinator._handle_entity_change`](../../custom_components/battery_manager/coordinator.py#L8783), [`BatteryManagerCoordinator.feedin_delivered_today_kwh`](../../custom_components/battery_manager/coordinator.py#L5261), [`publish`](../../custom_components/battery_manager/plan_publication.py#L534), [`project`](../../custom_components/battery_manager/realized_surplus.py#L241), [`BatteryManagerSocForecastSensor.extra_state_attributes`](../../custom_components/battery_manager/sensor.py#L756), [`RealizedSurplusSensor.native_value`](../../custom_components/battery_manager/sensor.py#L521), [`async_setup_entry`](../../custom_components/battery_manager/sensor.py#L186), [`BatteryManagerForecastCard._statsLine`](../../frontend/forecast-card.js#L333)

<a id="adr-090"></a>
#### ADR-090 · Anwesenheit aus gestufter Evidenz bestimmen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Anwesenheit aus gestufter Evidenz bestimmen.** Haustiere und Besuch können einzelne Melder auslösen.

**Alternativen** Jede einzelne Präsenzmeldung gleich behandeln oder die Auswertung immer aktivieren.

**Beschluss** Haustiere und Besuch können einzelne Melder auslösen. Türzyklen, Melderstärke und Fristen bestimmen gemeinsam Abreise und Rückkehr.

**Folgen** Der nächste Entscheidungstermin und die aktuellen Gründe bleiben unabhängig vom Plan sichtbar.

**Grundlage** [BM-PRESENCE-01](06-betrieb.md#bm-presence-01) · [BM-PRESENCE-02](06-betrieb.md#bm-presence-02)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-090)

**Betroffene Regeln** [BM-PRESENCE-01](#bm-presence-01), [BM-PRESENCE-02](#bm-presence-02), [BM-PRESENCE-03](#bm-presence-03), [BM-PRESENCE-04](#bm-presence-04), [BM-PRESENCE-07](#bm-presence-07)

**Implementierung** [`_presence_errors`](../../custom_components/battery_manager/config_flow.py#L457), [`ProfileLearner.async_load`](../../custom_components/battery_manager/history_profile.py#L649), [`PresenceController.update`](../../custom_components/battery_manager/presence.py#L288), [`evaluate`](../../custom_components/battery_manager/presence_model.py#L108), [`next_decision`](../../custom_components/battery_manager/presence_model.py#L274), [`sensor_evidence`](../../custom_components/battery_manager/presence_model.py#L297), [`valid_presence`](../../custom_components/battery_manager/presence_model.py#L320), [`PresenceSensor.extra_state_attributes`](../../custom_components/battery_manager/sensor.py#L659)

<a id="adr-091"></a>
#### ADR-091 · Manuellen Urlaub ausdrücklich übergeben

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Manuellen Urlaub ausdrücklich übergeben.** Ein Moduswechsel allein darf Urlaub nicht beenden.

**Alternativen** Automatikmodus als implizite Aufhebung der manuellen Urlaubswahl verwenden.

**Beschluss** Ein Moduswechsel allein darf Urlaub nicht beenden. Eine widerrufbare Vormerkung wartet an derselben Tür auf die beobachtete Öffnung.

**Folgen** Neustart erhält die Wahl. Erneute Bedienung hebt die Vormerkung auf und Beobachtung bleibt passiv.

**Grundlage** [BM-PRESENCE-05](06-betrieb.md#bm-presence-05) · [BM-PRESENCE-08](06-betrieb.md#bm-presence-08)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-091)

**Betroffene Regeln** [BM-PRESENCE-05](#bm-presence-05), [BM-PRESENCE-08](#bm-presence-08), [BM-PRESENCE-09](#bm-presence-09)

**Implementierung** [`ProfileLearner.async_load`](../../custom_components/battery_manager/history_profile.py#L649), [`ProfileLearner.async_set_vacation`](../../custom_components/battery_manager/history_profile.py#L904), [`PresenceController._checkpoint_handover`](../../custom_components/battery_manager/presence.py#L114), [`PresenceController._restore_handover`](../../custom_components/battery_manager/presence.py#L87), [`PresenceController._takeover`](../../custom_components/battery_manager/presence.py#L201), [`PresenceController.manual`](../../custom_components/battery_manager/presence.py#L229), [`valid_handover_request`](../../custom_components/battery_manager/presence_model.py#L389), [`valid_presence`](../../custom_components/battery_manager/presence_model.py#L320)

<a id="adr-092"></a>
#### ADR-092 · Abwesenheitszeiten eindeutig lernen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Abwesenheitszeiten eindeutig lernen.** Rückwirkender Urlaub und Besuch können sich zeitlich überschneiden.

**Alternativen** Kurzabwesenheit, Urlaub und Anwesenheit im selben Lernprofil sammeln.

**Beschluss** Rückwirkender Urlaub und Besuch können sich zeitlich überschneiden. Der Lerner vereinigt belegte Zeiträume und trennt kurze Abwesenheit.

**Folgen** Jede bestätigte Zeit zählt einmal. Rücknahmen verlangen rekonstruierbare Herkunft. Für Türzeitpunkt und Übergabe gelten ADR-090 und ADR-091.

**Grundlage** [BM-PRESENCE-06](06-betrieb.md#bm-presence-06) · [BM-PRESENCE-10](06-betrieb.md#bm-presence-10)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-092)

**Betroffene Regeln** [BM-PRESENCE-06](#bm-presence-06), [BM-PRESENCE-10](#bm-presence-10)

**Implementierung** [`ProfileLearner._refresh_absence_union`](../../custom_components/battery_manager/history_profile.py#L1678), [`ProfileLearner._short_absence_diagnostics`](../../custom_components/battery_manager/history_profile.py#L1230), [`ProfileLearner.async_correct_absence`](../../custom_components/battery_manager/history_profile.py#L1746), [`ProfileLearner.async_revert_absence`](../../custom_components/battery_manager/history_profile.py#L1756), [`PresenceController._takeover`](../../custom_components/battery_manager/presence.py#L201), [`merge_spans`](../../custom_components/battery_manager/presence_history.py#L48), [`subtract_spans`](../../custom_components/battery_manager/presence_history.py#L67), [`evaluate`](../../custom_components/battery_manager/presence_model.py#L108)

<a id="adr-093"></a>
#### ADR-093 · Betriebsqualität passiv und messgrenzengerecht auswerten

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Betriebsqualität passiv und messgrenzengerecht auswerten.** Prognosefehler sind nur gegenüber vorher veröffentlichten und vergleichbaren Messgrößen sinnvoll.

**Alternativen** Qualität nur aus den zuletzt berechneten Kandidaten oder als aktive Steuerungsgröße ableiten.

**Beschluss** Prognosefehler sind nur gegenüber vorher veröffentlichten und vergleichbaren Messgrößen sinnvoll. Separate UTC-Minutenfenster erfassen Abdeckung, Ereignisarten und Fehler.

**Folgen** 24, 72 und 168 Stunden sind vergleichbar. Unbelegte Quoten bleiben offen und ein Ausfall blockiert keine Steuerung.

**Grundlage** [BM-BET-126](06-betrieb.md#bm-bet-126) · [BM-BET-127](06-betrieb.md#bm-bet-127)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-093)

**Betroffene Regeln** [BM-BET-126](#bm-bet-126), [BM-BET-127](#bm-bet-127), [BM-BET-128](#bm-bet-128), [BM-BET-129](#bm-bet-129), [BM-BET-130](#bm-bet-130), [BM-BET-133](#bm-bet-133)

**Implementierung** [`project_consumption`](../../custom_components/battery_manager/consumption_projection.py#L45), [`projected_grid`](../../custom_components/battery_manager/consumption_projection.py#L111), [`OperatingQuality._attempt`](../../custom_components/battery_manager/operating_quality.py#L335), [`OperatingQuality._sample`](../../custom_components/battery_manager/operating_quality.py#L304), [`ForecastComparison._compare_power`](../../custom_components/battery_manager/quality_window.py#L451), [`ForecastComparison.publish`](../../custom_components/battery_manager/quality_window.py#L378), [`QualityWindow.add`](../../custom_components/battery_manager/quality_window.py#L137), [`QualityWindow.snapshot`](../../custom_components/battery_manager/quality_window.py#L225)

<a id="adr-094"></a>
#### ADR-094 · Kartenqualität an den Eintrag binden

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Kartenqualität an den Eintrag binden.** Qualität und Planung können in der Vollansicht unabhängig erscheinen.

**Alternativen** Pro Karte ungebundene globale Diagnose und eigene Kennzahlen führen.

**Beschluss** Qualität und Planung können in der Vollansicht unabhängig erscheinen. Die Karten gleichen gemeldete Eintragskennung, Entitätsregister und Gerätezuordnung ab. Die Gerätekarte prüft geänderte Planmeldungen auch bei unverändertem Register erneut.

**Folgen** Widersprüchliche Bindungen sperren alte Empfehlungen. Sprache, Fokus und Auswahl bleiben auch auf schmalen Karten nutzbar.

**Grundlage** [BM-BET-131](06-betrieb.md#bm-bet-131) · [BM-BET-132](06-betrieb.md#bm-bet-132)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-094)

**Betroffene Regeln** [BM-BET-131](#bm-bet-131), [BM-BET-132](#bm-bet-132), [BM-BET-142](#bm-bet-142), [BM-BET-143](#bm-bet-143), [BM-BET-144](#bm-bet-144)

**Implementierung** [`BatteryManagerAppliancesCard._acceptsResponse`](../../frontend/appliances-card.js#L313), [`BatteryManagerAppliancesCard._readQuality`](../../frontend/appliances-card.js#L202), [`BatteryManagerAppliancesCard.hass`](../../frontend/appliances-card.js#L102), [`preserveControls`](../../frontend/dom.js#L3), [`replaceCardHTML`](../../frontend/dom.js#L39), [`qualityLocale`](../../frontend/quality-translations.js#L393), [`QualityDisplay.applianceSource`](../../frontend/quality.js#L114), [`QualityDisplay.bind`](../../frontend/quality.js#L274), [`QualityDisplay.read`](../../frontend/quality.js#L135), [`claimsPlan`](../../frontend/quality.js#L79), [`qualityEntityEntry`](../../frontend/quality.js#L44), [`registryClaims`](../../frontend/quality.js#L28), [`renderQuality`](../../frontend/quality.js#L284)

<a id="adr-104"></a>
#### ADR-104 · Wirtschaftliche 24-V-Laufzeit an die Quelle binden

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Wirtschaftliche 24-V-Laufzeit an die Quelle binden.** Ein neuer Plan kann das wirtschaftliche Ziel wechseln, während dieselbe Quelle weiter versorgt.

**Alternativen** Mindestlaufzeit aus neuer Planung statt exklusiver bestätigter Quellenstellung beginnen.

**Beschluss** Ein neuer Plan kann das wirtschaftliche Ziel wechseln, während dieselbe Quelle weiter versorgt. Nur die bestätigte exklusive Stellung startet die Laufzeit.

**Folgen** Beim Neustart bleibt die Frist nach passender Rückmeldung erhalten. Die neu aufzubauenden Messfenster bleiben davon unabhängig.

**Grundlage** [BM-ENER-327](04-energie.md#bm-ener-327) · [BM-ENER-336](04-energie.md#bm-ener-336)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-104)

**Betroffene Regeln** [BM-ENER-327](#bm-ener-327), [BM-ENER-336](#bm-ener-336)

**Implementierung** [`Dc24Stability.binding`](../../custom_components/battery_manager/dc24_stability.py#L347), [`Dc24Stability.export`](../../custom_components/battery_manager/dc24_stability.py#L421), [`Dc24Stability.observe`](../../custom_components/battery_manager/dc24_stability.py#L902), [`Dc24Stability.restore`](../../custom_components/battery_manager/dc24_stability.py#L443), [`economic_block`](../../custom_components/battery_manager/dc24_stability.py#L266)

<a id="adr-105"></a>
#### ADR-105 · Messfenster für wirtschaftliche Quellenziele

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Messfenster für wirtschaftliche Quellenziele.** Die einfache PV-Rückkehr braucht gemessene Leistung und Reserve nach der Übernahme. Beim AC-gekoppelten ESS können stabile Messwerte den ersten Solarwert ersetzen. Die Verlustdifferenz am Lastpunkt und ein Vorrang bei reichlicher PV vermeiden unnötige Wechsel.

**Alternativen** Momentane günstige Messung als ausreichende wirtschaftliche Übernahme behandeln.

**Beschluss** Die einfache PV-Rückkehr braucht gemessene Leistung und Reserve nach der Übernahme. Die Gegenrichtung benötigt anhaltende Entladung. Beim gekoppelten ESS kann der gemessene Überschuss eine zu geringe Planleistung gemäß ADR-099 ausgleichen. Vor der Übernahme zählen die Verluste am Lastpunkt und der Vorrang bei reichlicher PV.

**Folgen** Die einfachen Grenzen von 100 W PV und 50 W Entladung gelten im jeweiligen einfachen Messfenster. Eine Messlücke ist kein Nullwert und unterbricht den Nachweis.

**Grundlage** [BM-ENER-328](04-energie.md#bm-ener-328) · [BM-ENER-329](04-energie.md#bm-ener-329)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-105)

**Betroffene Regeln** [BM-ENER-328](#bm-ener-328), [BM-ENER-329](#bm-ener-329), [BM-ENER-330](#bm-ener-330), [BM-ENER-331](#bm-ener-331)

**Implementierung** [`Dc24Efficiency.evaluate`](../../custom_components/battery_manager/dc24_efficiency.py#L158), [`Dc24Stability._measurement`](../../custom_components/battery_manager/dc24_stability.py#L770), [`Dc24Stability._solar_until`](../../custom_components/battery_manager/dc24_stability.py#L1339), [`Dc24Stability.block`](../../custom_components/battery_manager/dc24_stability.py#L1531), [`Dc24Stability.observe`](../../custom_components/battery_manager/dc24_stability.py#L902), [`Dc24Stability.solar24_ready`](../../custom_components/battery_manager/dc24_stability.py#L965), [`EvidenceWindow.observe`](../../custom_components/battery_manager/dc24_stability.py#L248), [`EvidenceWindow.ready`](../../custom_components/battery_manager/dc24_stability.py#L258)

<a id="adr-106"></a>
#### ADR-106 · Schutzvorrang und bewusste Aktivierung

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Schutzvorrang und bewusste Aktivierung.** Eine nicht eingerichtete Messprüfung darf Altanlagen nicht sperren.

**Alternativen** Messfenster auf Schutzwechsel ausdehnen oder bei Altanlagen stets erzwingen.

**Beschluss** Eine nicht eingerichtete Messprüfung darf Altanlagen nicht sperren. Die konfigurierte wirtschaftliche Prüfung darf umgekehrt keinen Schutzfall aufhalten.

**Folgen** Die Steuerung trennt Schutz und wirtschaftlichen Wechsel. Meldungen nennen den wirksamen Sperrgrund für das Ziel.

**Grundlage** [BM-ENER-332](04-energie.md#bm-ener-332) · [BM-ENER-333](04-energie.md#bm-ener-333)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-106)

**Betroffene Regeln** [BM-ENER-332](#bm-ener-332), [BM-ENER-333](#bm-ener-333), [BM-ENER-334](#bm-ener-334)

**Implementierung** [`async_migrate_entry`](../../custom_components/battery_manager/__init__.py#L703), [`_Transition._describe_targets`](../../custom_components/battery_manager/coordinated_supply.py#L922), [`_Transition._refresh_protection`](../../custom_components/battery_manager/coordinated_supply.py#L577), [`_Transition._select_rail_target`](../../custom_components/battery_manager/coordinated_supply.py#L786), [`Dc24Stability.block`](../../custom_components/battery_manager/dc24_stability.py#L1531), [`Dc24Stability.enabled`](../../custom_components/battery_manager/dc24_stability.py#L395)

<a id="adr-107"></a>
#### ADR-107 · Live-Freigabe in der Überlappung

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Live-Freigabe in der Überlappung.** Das Zuschalten der Zielquelle verändert selbst die gemessene Leistung.

**Alternativen** Freigabe nur beim Zuschalten prüfen oder dessen Eigenaufnahme als neue Fremdlast doppelt berücksichtigen.

**Beschluss** Das Zuschalten der Zielquelle verändert selbst die gemessene Leistung. Der Manager prüft die Freigabe mit dem tatsächlichen Übergang und der laufenden Planrevision erneut.

**Folgen** Fällt der Nachweis weg, bleibt die bisherige Quelle aktiv. Eine bereits übernommene Last wird nur bei erfolgreicher Zuordnung berücksichtigt.

**Grundlage** [BM-ENER-335](04-energie.md#bm-ener-335)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-107)

**Betroffene Regeln** [BM-ENER-335](#bm-ener-335)

**Implementierung** [`_Transition.may_remove`](../../custom_components/battery_manager/coordinated_supply.py#L1489), [`Dc24Stability._witness_covers_overlap`](../../custom_components/battery_manager/dc24_stability.py#L1644), [`Dc24Stability.block`](../../custom_components/battery_manager/dc24_stability.py#L1531), [`Dc24Stability.overlap`](../../custom_components/battery_manager/dc24_stability.py#L1651), [`RailOverlap.may_dispatch`](../../custom_components/battery_manager/rail_transfer.py#L287)

<a id="adr-108"></a>
#### ADR-108 · ESS-Ladepfad nur bei gewählter Betriebsart

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **ESS-Ladepfad nur bei gewählter Betriebsart.** Saldierter Bezug allein beweist bei einem AC-gekoppelten ESS keine solare Ladequelle. Eine bestätigte Grundvorgabe darf die Messprüfung zulassen, der gesamte reale Bezug mindert weiterhin die Reserve.

**Alternativen** Saldierte Bilanz auch bei gewähltem ESS-Pfad ohne Port- und Sollwertevidenz verwenden.

**Beschluss** Saldierter Bezug allein beweist bei einem AC-gekoppelten ESS keine solare Ladequelle. AC-In, AC-Out, Sollwert und Übersteuerung werden gemeinsam mit dem Netzeinfluss ausgewertet.

**Folgen** Die Grundvorgabe ohne aktive Netzladung erlaubt die Prüfung. Positiver Netzbezug mindert die Reserve vollständig. Unvollständige Evidenz sperrt. Bei voller Batterie bleibt der gesonderte Nachweis nutzbaren Exports nach ADR-099 möglich.

**Grundlage** [BM-ENER-337](04-energie.md#bm-ener-337) · [BM-ENER-338](04-energie.md#bm-ener-338)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-108)

**Betroffene Regeln** [BM-ENER-337](#bm-ener-337), [BM-ENER-338](#bm-ener-338), [BM-ENER-339](#bm-ener-339), [BM-ENER-341](#bm-ener-341), [BM-ENER-342](#bm-ener-342), [BM-ENER-343](#bm-ener-343)

**Implementierung** [`Dc24Stability._ess_valid_until`](../../custom_components/battery_manager/dc24_stability.py#L1460), [`Dc24Stability._solar_until`](../../custom_components/battery_manager/dc24_stability.py#L1339), [`Dc24Stability.ess_mode`](../../custom_components/battery_manager/dc24_stability.py#L367), [`ess_path_block`](../../custom_components/battery_manager/dc24_stability.py#L276)

<a id="adr-109"></a>
#### ADR-109 · Unabhängige 48-V-Rückmeldung im ESS

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Unabhängige 48-V-Rückmeldung im ESS.** Ein 48-V-Netzteil kann eine scheinbar ausreichende Ladung erzeugen.

**Alternativen** AUS aus KNX-Abfrage, Dienstecho oder scheinbarer Ladeleistung ableiten.

**Beschluss** Ein 48-V-Netzteil kann eine scheinbar ausreichende Ladung erzeugen. Erst ein zur Bindung und zum Auftrag passendes AUS trägt den Wechsel zum Wandler.

**Folgen** KNX-Abfrage und tatsächliche Meldung werden getrennt. Ihre Gültigkeit muss bis zum Ende der Überlappung reichen.

**Grundlage** [ESS-Spezifikation](../F-DC24-LIVE-STABILITY.md#ladepfad-bei-einphasigem-ac-gekoppeltem-ess) · Schaltflanke und Leistungswirkung sind getrennte Belege.

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-109)

**Betroffene Regeln** [BM-ENER-340](#bm-ener-340)

**Implementierung** [`Dc24Stability._ess_valid_until`](../../custom_components/battery_manager/dc24_stability.py#L1460), [`Dc24Stability._psu48_off_until`](../../custom_components/battery_manager/dc24_stability.py#L1429), [`Dc24Stability._telegram`](../../custom_components/battery_manager/dc24_stability.py#L606), [`Dc24Stability._witness_covers_overlap`](../../custom_components/battery_manager/dc24_stability.py#L1644)

<a id="adr-110"></a>
#### ADR-110 · Parallelbetrieb ohne bekannte Vorquelle auflösen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Parallelbetrieb ohne bekannte Vorquelle auflösen.** Zweimal EIN beweist keine frühere exklusive Versorgung.

**Alternativen** Bei zweimal EIN eine bisherige exklusive Quelle unterstellen und direkt AUS schreiben.

**Beschluss** Zweimal EIN beweist keine frühere exklusive Versorgung. Für die Wiederaufnahme des expliziten Netzplans gelten eine frische Überlappung, bestätigte Invertersperre und erneute Prüfung bis zur Übergabe an den Aktordienst.

**Folgen** Ein nachweislich ungesendeter Auftrag soll dauerhaft storniert werden. Bei Schreibfehler wird die Sicherung nachgeholt, der Erfolg ist dann noch offen. Ein möglicherweise gesendetes AUS bleibt bis zur qualifizierten Rückmeldung offen.

**Grundlage** [BM-ENER-344](04-energie.md#bm-ener-344)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-110)

**Betroffene Regeln** [BM-ENER-344](#bm-ener-344)

**Implementierung** [`_book_rail_off`](../../custom_components/battery_manager/actor_dispatch.py#L490), [`_Transition._select_rail_target`](../../custom_components/battery_manager/coordinated_supply.py#L786), [`_Transition._transfer_rail`](../../custom_components/battery_manager/coordinated_supply.py#L1088), [`_Transition.may_remove`](../../custom_components/battery_manager/coordinated_supply.py#L1489), [`_Transition.startup_plan_valid`](../../custom_components/battery_manager/coordinated_supply.py#L1935), [`RuntimeStore.async_cancel_rail_off`](../../custom_components/battery_manager/runtime_store.py#L81)

<a id="adr-111"></a>
#### ADR-111 · Bedingte SOC-Hauptanzeige vom Schaltplan getrennt publizieren

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Bedingte SOC-Hauptanzeige vom Schaltplan getrennt publizieren.** Fortgesetzte belegte Netzteilversorgung kann eine andere SOC-Erwartung als der Sicherheitsplan ergeben. Wechseln Evidenz und Kurve, gehören die zugehörigen Leistungsspuren zur selben Veröffentlichung.

**Alternativen** Nach gültiger Schätzung zwei konkurrierende Kurven zeigen oder die Betriebserwartung in die Aktorfreigabe übernehmen.

**Beschluss** Fortgesetzte belegte Netzteilversorgung kann eine andere SOC-Erwartung als der Sicherheitsplan ergeben. Die Anzeige folgt einer bedingten Linie bis zum belegten Ende. Die Veröffentlichung führt die Teilenergien der ausgewählten Linie als Leistungsintervalle an der Speichergrenze mit.

**Folgen** Ablesung und zugängliche Beschreibung folgen derselben Kurve. Beim Widerruf fällt die Publikation auf den Sicherheitsplan zurück. Bei Widerruf wechseln SOC, Leistung und zugehörige Diagnose gemeinsam auf die vorbereitete Rücknahme. Stundenwerte bleiben für entsprechende ältere Datensätze nutzbar.

**Grundlage** [Hauptprognose](../F-SOC-OUTLOOK.md#hauptprognose-und-auswertung) · Saisonale Genauigkeit am Standort gesondert beurteilen.

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-111)

**Betroffene Regeln** [BM-BET-141](#bm-bet-141)

**Implementierung** [`_battery_power`](../../custom_components/battery_manager/plan_publication.py#L266), [`publish`](../../custom_components/battery_manager/plan_publication.py#L534), [`BatteryManagerSocForecastSensor.extra_state_attributes`](../../custom_components/battery_manager/sensor.py#L756), [`BatteryManagerSocForecastSensor.native_value`](../../custom_components/battery_manager/sensor.py#L741), [`SocOutlook._withdraw`](../../custom_components/battery_manager/soc_outlook.py#L823), [`BatteryManagerForecastCard._renderChart`](../../frontend/forecast-card.js#L448), [`BatteryManagerForecastCard._showSlot`](../../frontend/forecast-card.js#L1140)

<a id="adr-112"></a>
#### ADR-112 · Laufzeit- und Lernprofildaten beim Entfernen löschen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Laufzeit- und Lernprofildaten beim Entfernen löschen.** Reload und dauerhaftes Entfernen eines HA-Konfigurationseintrags sind verschiedene Lebenszyklusereignisse. Bei erzwungener Entfernung kann die Rückstellung gebuchter eigener Aktoren noch offen sein. Der separate Rückstellmodus stellt die normale Steuerung ein und behält nur die bestehende Pflicht bis zur quittierten Erledigung.

**Alternativen** Reload und dauerhaftes Entfernen gleich behandeln oder beim Entfernen nur den Konfigurationseintrag bereinigen.

**Beschluss** Reload und dauerhaftes Entfernen eines HA-Konfigurationseintrags sind verschiedene Lebenszyklusereignisse. Beim Entfernen werden beide historischen eintragsgebundenen Speicher gelöscht. Erzwingt HA das Entfernen nach abgelehntem Entladen, verschwindet der öffentliche Controller sofort. Die noch offene Rückstellung erhält einen eigenen Beobachter vor dem Abbau der normalen Listener.

**Folgen** Die Daten sind bei Reload weiterhin verfügbar und lassen sich nach echter Entfernung aus diesen Speichern nicht mehr wiederherstellen. Die normale Steuerung endet. Ein bestehender Rückstellbeobachter prüft nur gebuchte Pfade und den bisherigen Besitz. Er hält die Bestätigung über Schreibfehler hinweg offen und gibt nach quittierter Erledigung genau den zugehörigen Besitzer frei. Nach abgearbeiteter Rückstellung in derselben Sitzung wird die Löschung nachgeholt.

**Grundlage** [Datenlokalität](../REQUIREMENTS.md#appendix-deliberate-non-requirements--scope-boundaries) · Die Löschregression prüft beide historischen Speicher beim Reload und beim Entfernen mit und ohne verbliebene Referenz auf den bereits gestoppten Coordinator. [test_remove_entry_clears_owned_stores](../../tests/ha/test_documented_contracts.py#L226)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-112)

**Betroffene Regeln** [BM-ANL-029](#bm-anl-029)

**Implementierung** [`_async_remove_entry_storage`](../../custom_components/battery_manager/__init__.py#L674), [`_async_retire_removed_entry`](../../custom_components/battery_manager/__init__.py#L601), [`async_remove_entry`](../../custom_components/battery_manager/__init__.py#L647), [`BatteryManagerCoordinator.async_cancel_actuation_tasks`](../../custom_components/battery_manager/coordinator.py#L9142), [`GridCharge._tick_retirement`](../../custom_components/battery_manager/grid_charge.py#L704), [`GridCharge.prepare_retirement`](../../custom_components/battery_manager/grid_charge.py#L588), [`GridCharge.resume_retirement`](../../custom_components/battery_manager/grid_charge.py#L631), [`ProfileLearner.async_remove`](../../custom_components/battery_manager/history_profile.py#L924)

<a id="adr-113"></a>
#### ADR-113 · Getrennte Freigaben vor dem Speichern prüfen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Getrennte Freigaben vor dem Speichern prüfen.** Die Netzladung und die Übernahme der AC-Ladesperre brauchen unterschiedliche Mess- und Stellrollen. Die Optionen prüfen nur die gewählte Kombination mit saldierter Netzleistung als einziger Netzleistungsquelle. Der Betreiber beendet vorher die konkurrierende Regelung außerhalb der Integration und bestätigt die Übernahme des Schalters.

**Alternativen** Eine gemeinsame Freigabe oder eine in Home Assistant ausgewählte Vorgängerautomation als Voraussetzung verwenden.

**Beschluss** Die Netzladung und die Übernahme der AC-Ladesperre brauchen unterschiedliche Mess- und Stellrollen. Die Optionen prüfen nur die gewählte Kombination vor dem Speichern. Als Netzleistungsquelle ist für beide Betriebsarten allein der Netzsaldo erforderlich. Die Übergabe der Ladesperre bestätigt der Betreiber nach dem Ende der bisherigen Regelung außerhalb der Integration.

**Folgen** Die Freigaben bleiben getrennt. Das Speichern der Netzladeoptionen entfernt die alten Automations- und Phasenzuordnungen. Die reguläre Schalterbetätigung erfordert die Übernahmebestätigung. Bei abgewählten Freigaben bleibt nur die bestätigte Rücknahme eigener stellrollengebundener Verpflichtungen zulässig.

**Grundlage** [BM-ANL-030](01-anlage.md#bm-anl-030) · [BM-ANL-031](01-anlage.md#bm-anl-031) · [BM-ANL-032](01-anlage.md#bm-anl-032) · [BM-ANL-033](01-anlage.md#bm-anl-033)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-113)

**Betroffene Regeln** [BM-ANL-030](#bm-anl-030), [BM-ANL-031](#bm-anl-031), [BM-ANL-032](#bm-anl-032), [BM-ANL-033](#bm-anl-033)

**Implementierung** [`BatteryManagerOptionsFlow.async_step_init`](../../custom_components/battery_manager/config_flow.py#L1437), [`GridCharge.configured`](../../custom_components/battery_manager/grid_charge.py#L209), [`GridCharge.enabled`](../../custom_components/battery_manager/grid_charge.py#L205), [`ChargeControl.regular`](../../custom_components/battery_manager/grid_control.py#L717), [`baseline`](../../custom_components/battery_manager/grid_settings.py#L75), [`baseline_supported`](../../custom_components/battery_manager/grid_settings.py#L86), [`error`](../../custom_components/battery_manager/grid_settings.py#L121), [`fields`](../../custom_components/battery_manager/grid_settings.py#L38), [`grid_meter`](../../custom_components/battery_manager/grid_settings.py#L32)

<a id="adr-114"></a>
#### ADR-114 · Messwerte anhand ihrer Meldung qualifizieren

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Messwerte anhand ihrer Meldung qualifizieren.** Die Ladefreigabe und der Sperrwächter brauchen aktuelle Gerätebeobachtungen. Der Coordinator prüft Meldungszeit, Zustand und Messwert je Rolle. Für die Netzleistung gilt ausschließlich der Saldo der ausgewählten Quelle. Erkennbare Meldelücken über 30 Sekunden setzen die Haltezeit auch bei Erholung vor dem nächsten Timer zurück.

**Alternativen** Einzelphasen zusätzlich verlangen oder den letzten Zahlenwert unabhängig von seiner Aktualität fortschreiben.

**Beschluss** Die Ladefreigabe und der Sperrwächter brauchen aktuelle Gerätebeobachtungen. Der Coordinator verwendet die bevorzugte Live-Netzsumme oder die vorhandene Standortbindung und prüft je Rolle Meldungszeit, Zustand und Messwert. Der Sperrwächter vergleicht die beobachteten Meldezeitpunkte seiner Pflichtquellen.

**Folgen** Eine fehlende oder ungültige Netzsumme liefert kein Leistungsbudget und unterbricht die Schwellenmessung. Eine erkennbare Meldelücke über 30 Sekunden setzt die Haltezeit auch bei Erholung vor dem nächsten Timer zurück. Einzelphasen werden dafür nicht ausgewertet.

**Grundlage** [BM-SIG-030](02-signale.md#bm-sig-030) · [BM-SIG-031](02-signale.md#bm-sig-031) · [BM-SIG-032](02-signale.md#bm-sig-032)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-114)

**Betroffene Regeln** [BM-SIG-030](#bm-sig-030), [BM-SIG-031](#bm-sig-031), [BM-SIG-032](#bm-sig-032)

**Implementierung** [`ChargeControl.observe`](../../custom_components/battery_manager/grid_control.py#L184), [`fresh`](../../custom_components/battery_manager/grid_inputs.py#L73), [`main_soc`](../../custom_components/battery_manager/grid_inputs.py#L89), [`watts`](../../custom_components/battery_manager/grid_inputs.py#L83), [`grid_meter`](../../custom_components/battery_manager/grid_settings.py#L32), [`soc`](../../custom_components/battery_manager/grid_storage.py#L346)

<a id="adr-115"></a>
#### ADR-115 · Zeitfenster und Preise in UTC planen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Zeitfenster und Preise in UTC planen.** Ortszeit kann einen Abschnitt auslassen oder doppelt bezeichnen. Der Zeitplaner verwendet echte Zeitintervalle und bewertet die Preise der ausgewählten Quelle.

**Alternativen** Den allgemeinen PV-Plan auf ganze Ortsstunden runden und fehlende Preise mit null füllen.

**Beschluss** Ortszeit kann einen Abschnitt auslassen oder doppelt bezeichnen. Der Zeitplaner verwendet echte Zeitintervalle und bewertet die Preise der ausgewählten Quelle.

**Folgen** Sofortbedarf, bekannte Kosten, unbekannte Preise und späteste Restzeit bleiben auswertbar.

**Grundlage** [BM-PLAN-105](03-planung.md#bm-plan-105) · [BM-PLAN-106](03-planung.md#bm-plan-106) · [BM-PLAN-107](03-planung.md#bm-plan-107) · [BM-PLAN-108](03-planung.md#bm-plan-108)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-115)

**Betroffene Regeln** [BM-PLAN-105](#bm-plan-105), [BM-PLAN-106](#bm-plan-106), [BM-PLAN-107](#bm-plan-107), [BM-PLAN-108](#bm-plan-108)

**Implementierung** [`schedule`](../../custom_components/battery_manager/core/grid_charge.py#L431), [`allocation`](../../custom_components/battery_manager/grid_inputs.py#L256), [`parse_order`](../../custom_components/battery_manager/grid_inputs.py#L49)

<a id="adr-116"></a>
#### ADR-116 · Hausbasis und Gerätezeiten im Ladebudget führen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Hausbasis und Gerätezeiten im Ladebudget führen.** Eine kurzzeitige Lastspitze kann einen späteren günstigen Abschnitt fälschlich ausschließen. Der Planer teilt das Ladefenster an den Grenzen der AC-Verbrauchsprognose und berücksichtigt Durchleitung sowie bereits reservierte Leistung. Für Profillücken gilt die AC-Grundlast einschließlich ihres Standardwerts. Nur bei unvollständigen Eingaben ohne Grundlast und ohne jegliches Profil bleibt die Messung der Ersatz. Die Steuerung begrenzt die aktuelle Zuteilung zusätzlich anhand der saldierten Messung.

**Alternativen** Den Momentanbedarf für das gesamte Fenster fortschreiben oder die maximale Leistung jedes Speichers unabhängig buchen.

**Beschluss** Eine kurzzeitige Lastspitze kann einen späteren günstigen Abschnitt fälschlich ausschließen. Der Planer teilt das Ladefenster an den Grenzen der AC-Verbrauchsprognose und berücksichtigt Durchleitung sowie bereits reservierte Leistung. Für Profillücken gilt die AC-Grundlast einschließlich ihres Standardwerts. Nur bei unvollständigen Eingaben ohne Grundlast und ohne jegliches Profil bleibt die Messung der Ersatz. Die Steuerung begrenzt die aktuelle Zuteilung zusätzlich anhand der saldierten Messung.

**Folgen** Nach Frist und Priorität können geregelte Aufträge parallel laufen. Getaktete Geräte erhalten passende zusammenhängende Abschnitte.

**Grundlage** [BM-PLAN-109](03-planung.md#bm-plan-109) · [BM-PLAN-110](03-planung.md#bm-plan-110) · [BM-PLAN-111](03-planung.md#bm-plan-111) · [BM-PLAN-112](03-planung.md#bm-plan-112)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-116)

**Betroffene Regeln** [BM-PLAN-109](#bm-plan-109), [BM-PLAN-110](#bm-plan-110), [BM-PLAN-111](#bm-plan-111), [BM-PLAN-112](#bm-plan-112)

**Implementierung** [`_opportunities`](../../custom_components/battery_manager/core/grid_charge.py#L131), [`schedule`](../../custom_components/battery_manager/core/grid_charge.py#L431), [`GridCharge._headroom`](../../custom_components/battery_manager/grid_charge.py#L1099), [`GridCharge._live_allocation`](../../custom_components/battery_manager/grid_charge.py#L1070), [`_forecast_load`](../../custom_components/battery_manager/grid_inputs.py#L221), [`allocation`](../../custom_components/battery_manager/grid_inputs.py#L256), [`route_loads`](../../custom_components/battery_manager/grid_inputs.py#L192), [`site_base`](../../custom_components/battery_manager/grid_inputs.py#L175), [`storages`](../../custom_components/battery_manager/grid_inputs.py#L124)

<a id="adr-117"></a>
#### ADR-117 · Reguläre Sperrentscheidung eigenständig nachführen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Reguläre Sperrentscheidung eigenständig nachführen.** Die Sperre braucht eine echte Schwellenzeit, auch wenn gerade ein Netzladeauftrag läuft oder die PV-Planung fehlt. Ein eigener Wächter verarbeitet aktuelle Beobachtungen.

**Alternativen** Die Sperrentscheidung ausschließlich im regulären PV-Plan aktualisieren.

**Beschluss** Die Sperre braucht eine echte Schwellenzeit, auch wenn gerade ein Netzladeauftrag läuft oder die PV-Planung fehlt. Ein eigener Wächter verarbeitet aktuelle Beobachtungen.

**Folgen** Unterbrechungen setzen die Dauer zurück. Schutz und Rückstellung laufen auch bei einer fehlenden Prognose.

**Grundlage** [BM-ENER-356](04-energie.md#bm-ener-356) · [BM-ENER-357](04-energie.md#bm-ener-357)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-117)

**Betroffene Regeln** [BM-ENER-356](#bm-ener-356), [BM-ENER-357](#bm-ener-357)

**Implementierung** [`ChargeGuard.update`](../../custom_components/battery_manager/core/grid_charge.py#L30), [`GridCharge._changed`](../../custom_components/battery_manager/grid_charge.py#L521), [`GridCharge._timer`](../../custom_components/battery_manager/grid_charge.py#L576), [`GridCharge.tick`](../../custom_components/battery_manager/grid_charge.py#L1190), [`ChargeControl.observe`](../../custom_components/battery_manager/grid_control.py#L184), [`ChargeControl.regular`](../../custom_components/battery_manager/grid_control.py#L717)

<a id="adr-118"></a>
#### ADR-118 · Sollwert und AC-Ladesperre bestätigt übergeben

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Sollwert und AC-Ladesperre bestätigt übergeben.** Einspeisung und Bezug verwenden denselben Stellpfad. Direkte Eingaben werden im Auftragsjournal an den Helfer gebunden. Der beobachtete Zahlenwert allein genügt nicht als Herkunftsnachweis, weil auch eine Netzladung den Helfer verändert. Ein Neuladen der Integration nach jeder Eingabe könnte eine laufende Rückstellung unterbrechen. Die Steuerung unterscheidet den bestätigten Grundsollwert vom temporären Ladebedarf. Sie speichert den übernommenen Wert für die Rückgabe, damit eine spätere Änderung der Optionen die alte Rückstellpflicht nicht umdeutet. Die Steuerung qualifiziert Besitz, Sperre und korrigierten Sollwert anhand tatsächlicher Aktorrückmeldungen und der eigenen Schutzsignale. Der Sollwertvergleich setzt bei ausgefallener oder nicht zugeordneter optionaler AC-Korrektur 0 W an. Dadurch kann eine gültige ESS-Meldung den Sollwert auch beim Ausfall der Korrekturmessung bestätigen. ESS und Pflichtsignale benötigen eigene gültige Rückmeldungen. Die Steuerung unterscheidet beim Abbruch und Wiederanlauf unerwartete Verschärfungen von eigenen vorläufigen Schutzsperren. Eine erkannte manuelle Sperre beendet den zugehörigen Hauptauftrag auch bei Wiederanlauf.

**Alternativen** Einen geschriebenen Wert ohne Rückmeldung als übernommen oder zurückgestellt verbuchen. Die Rückstellung von einer früheren Automation abhängig machen.

**Beschluss** Einspeisung und Bezug verwenden denselben Stellpfad. Direkte Eingaben werden im Auftragsjournal an den Helfer gebunden. Der beobachtete Zahlenwert allein genügt nicht als Herkunftsnachweis, weil auch eine Netzladung den Helfer verändert. Ein Neuladen der Integration nach jeder Eingabe könnte eine laufende Rückstellung unterbrechen. Die Steuerung unterscheidet den bestätigten Grundsollwert vom temporären Ladebedarf. Sie speichert den übernommenen Wert für die Rückgabe, damit eine spätere Änderung der Optionen die alte Rückstellpflicht nicht umdeutet. Die Steuerung qualifiziert Besitz, Sperre und korrigierten Sollwert vor und während der Übernahme. Die optionale AC-Korrektur liefert bei fehlender nutzbarer Messung 0 W für den Vergleich mit dem tatsächlichen ESS-Wert.

**Folgen** Die ESS-Rückmeldung und die Pflichtsignale müssen weiterhin gültig sein. Ein ausstehender Stopp hält die Hoheit. Auch beim Beenden und Wiederanlauf qualifiziert der Manager die tatsächliche Schalterlage. Eine während des eigenen Bezugs erkannte manuelle Sperre beendet den zugehörigen Auftrag dauerhaft und verschärft die Rückgabeentscheidung bis zu einer erneut belegten Freigabedauer. Eigene vorläufige Schutzsperren bleiben als solche zuordenbar.

**Grundlage** [BM-ENER-358](04-energie.md#bm-ener-358) · [BM-ENER-359](04-energie.md#bm-ener-359) · [BM-ENER-360](04-energie.md#bm-ener-360) · [BM-ENER-361](04-energie.md#bm-ener-361) · [BM-ENER-364](04-energie.md#bm-ener-364)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-118)

**Betroffene Regeln** [BM-ENER-358](#bm-ener-358), [BM-ENER-359](#bm-ener-359), [BM-ENER-360](#bm-ener-360), [BM-ENER-361](#bm-ener-361), [BM-ENER-364](#bm-ener-364), [BM-ENER-366](#bm-ener-366), [BM-ENER-367](#bm-ener-367), [BM-ENER-368](#bm-ener-368)

**Implementierung** [`BatteryManagerCoordinator._feedin_import_protected`](../../custom_components/battery_manager/coordinator.py#L7965), [`BatteryManagerCoordinator._feedin_matches_baseline`](../../custom_components/battery_manager/coordinator.py#L7971), [`BatteryManagerCoordinator.async_set_feedin_enabled`](../../custom_components/battery_manager/coordinator.py#L5800), [`observe`](../../custom_components/battery_manager/feedin_actuation.py#L369), [`visible_revoked_export`](../../custom_components/battery_manager/feedin_actuation.py#L286), [`GridCharge._cancel_manual_orders`](../../custom_components/battery_manager/grid_charge.py#L561), [`GridCharge._dispatch`](../../custom_components/battery_manager/grid_charge.py#L1482), [`GridCharge._release`](../../custom_components/battery_manager/grid_charge.py#L1141), [`GridCharge.authorized`](../../custom_components/battery_manager/grid_charge.py#L1122), [`GridCharge.denied`](../../custom_components/battery_manager/grid_charge.py#L1026), [`GridCharge.manual_input`](../../custom_components/battery_manager/grid_charge.py#L542), [`ChargeControl._demand`](../../custom_components/battery_manager/grid_control.py#L725), [`ChargeControl._report_manual_stop`](../../custom_components/battery_manager/grid_control.py#L266), [`ChargeControl._retain_manual_block`](../../custom_components/battery_manager/grid_control.py#L251), [`ChargeControl._withdraw`](../../custom_components/battery_manager/grid_control.py#L567), [`ChargeControl._withdraw_operator`](../../custom_components/battery_manager/grid_control.py#L444), [`ChargeControl._withdraw_write`](../../custom_components/battery_manager/grid_control.py#L519), [`ChargeControl.baseline_problem`](../../custom_components/battery_manager/grid_control.py#L230), [`ChargeControl.drive`](../../custom_components/battery_manager/grid_control.py#L740), [`ChargeControl.effective`](../../custom_components/battery_manager/grid_control.py#L378), [`ChargeControl.manual_input`](../../custom_components/battery_manager/grid_control.py#L399), [`ChargeControl.observe_operator_feedback`](../../custom_components/battery_manager/grid_control.py#L422), [`ChargeControl.stop`](../../custom_components/battery_manager/grid_control.py#L669), [`_matches_helper`](../../custom_components/battery_manager/grid_control.py#L25), [`GridSetpoint._send_return`](../../custom_components/battery_manager/grid_setpoint.py#L446), [`GridSetpoint._settle_return`](../../custom_components/battery_manager/grid_setpoint.py#L403), [`GridSetpoint.baseline_w`](../../custom_components/battery_manager/grid_setpoint.py#L122), [`GridSetpoint.end_manual`](../../custom_components/battery_manager/grid_setpoint.py#L329), [`GridSetpoint.manual_owns`](../../custom_components/battery_manager/grid_setpoint.py#L135), [`GridSetpoint.observe`](../../custom_components/battery_manager/grid_setpoint.py#L251), [`GridSetpoint.reconcile`](../../custom_components/battery_manager/grid_setpoint.py#L361), [`GridSetpoint.restore`](../../custom_components/battery_manager/grid_setpoint.py#L172), [`GridSetpoint.snapshot`](../../custom_components/battery_manager/grid_setpoint.py#L142), [`OperatorValue.matches`](../../custom_components/battery_manager/grid_setpoint.py#L54), [`whole_watt_target`](../../custom_components/battery_manager/grid_settings.py#L94)

<a id="adr-119"></a>
#### ADR-119 · Absicht und Rückstellung dauerhaft führen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Absicht und Rückstellung dauerhaft führen.** Ein Neustart darf eine alte Startberechtigung nicht fortsetzen oder offene Stellbefehle vergessen. Auftragsbindung und eigene Rückstellpflichten werden dauerhaft gespeichert. Auch ohne gewählte Freigaben verarbeitet der Wiederanlauf ausschließlich belegte eigene Pflichten an denselben Stellrollen. Neue Auftragsbindungen erfassen zusätzliche Mess- und Topologierollen. Die Rückstellpflicht bleibt nach dem Beenden eines manuell gesperrten Auftrags bestehen.

**Alternativen** Einen wiederhergestellten Zustand als neue Schaltfreigabe verwenden, einen manuell gesperrten Hauptauftrag fortsetzen oder die Identität früher nicht erfasster Rollen rückwirkend zusagen.

**Beschluss** Ein Neustart darf eine alte Startberechtigung nicht fortsetzen oder offene Stellbefehle vergessen. Auftragsbindung und eigene Rückstellpflichten werden dauerhaft gespeichert. Die Laufzeit lädt das Journal auch bei abgewählten Freigaben.

**Folgen** Offene Pflichten an identischen Stellrollen werden bis zur Bestätigung bearbeitet. Die Wiederanlaufprüfung beendet den gespeicherten Hauptauftrag bei erkannter manueller Sperre vor erneuter Planung. Neue Auftragsbindungen prüfen zusätzlich AC-Ausgang, Leistungsmeldung der Zusatzgeräte und Kaskaden-Endlast. Beim Altformat zählen nur die damals erfassten Nutzrollen. Bestätigtes Ziel beendet den Auftrag endgültig.

**Grundlage** [BM-ENER-362](04-energie.md#bm-ener-362) · [BM-ENER-363](04-energie.md#bm-ener-363) · [BM-BET-147](06-betrieb.md#bm-bet-147)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-119)

**Betroffene Regeln** [BM-BET-147](#bm-bet-147), [BM-ENER-362](#bm-ener-362), [BM-ENER-363](#bm-ener-363)

**Implementierung** [`GridCharge._cancel_main_order`](../../custom_components/battery_manager/grid_charge.py#L1440), [`GridCharge._cycle`](../../custom_components/battery_manager/grid_charge.py#L1238), [`GridCharge._matches_binding`](../../custom_components/battery_manager/grid_charge.py#L266), [`GridCharge._release`](../../custom_components/battery_manager/grid_charge.py#L1141), [`GridCharge._restore_journal`](../../custom_components/battery_manager/grid_charge.py#L399), [`GridCharge.binding`](../../custom_components/battery_manager/grid_charge.py#L212), [`GridCharge.close`](../../custom_components/battery_manager/grid_charge.py#L728), [`GridCharge.save`](../../custom_components/battery_manager/grid_charge.py#L277), [`GridCharge.start`](../../custom_components/battery_manager/grid_charge.py#L468), [`ChargeControl.restore`](../../custom_components/battery_manager/grid_control.py#L141), [`ChargeControl.snapshot`](../../custom_components/battery_manager/grid_control.py#L72)

<a id="adr-120"></a>
#### ADR-120 · Zusatzspeicher über ihre bestehenden Aktoren führen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Zusatzspeicher über ihre bestehenden Aktoren führen.** Ein Ladepfad umfasst gemeinsame Durchleitung und das einzelne Gate. Die Schätzung bestimmt die Zeitwahl, während das Gate einen aktuellen Ladestand erfordert. Die bestehende Last- und Kaskadensteuerung prüft die Stufen und verwaltet eigene Rückstellpflichten. Eine journalbedingte Sicherheitsabschaltung prüft die Zuordnung vor dem Abschalten. Die einmalige Abfrage ohne Ladung nutzt nur den abgesicherten Eingang der geeigneten Einzellast.

**Alternativen** Alle Geräte zwischen Netzanschluss und Zielspeicher pauschal als eigene Ladung schalten oder alte Rückstellpflichten auf Ersatzaktoren übertragen.

**Beschluss** Ein Ladepfad umfasst gemeinsame Durchleitung und das einzelne Gate. Die gespeicherte SOC-Schätzung gehört ausschließlich zur Planung. Ohne Schätzwert darf der bestehende abgesicherte Pfad einmal vor dem geplanten Ladeabschnitt zur Messung aufwachen. Die Ladefreigabe setzt eine aktuelle Meldung voraus. Die bestehende Last- und Kaskadensteuerung prüft die Stufen und verwaltet eigene Rückstellpflichten. Der Admin-Dienst `battery_manager.refresh_storage_soc` nimmt `entry_id` und `storage_id` an. Die flüchtige Einmalberechtigung verwendet die gemeinsame Sperre für Aufträge und Rückstellungen. Der Einzelgeräte-Weckpfad verwendet die konservative Leistungsreserve und hält das Lade-Gate aus. Bei `auto` kann ein Schlafsignal am konfigurierten Ausgang nach Prüfung des ausgeschalteten Gates und der übrigen Freigaben einen Start zulassen. Das Netzladejournal trägt die Rückstellpflicht der Messabfrage. Beim Start entfernt der Manager passende alte Doppelbuchungen vor der normalen Schaltüberwachung. Der Nachweis eines eigenen EIN bleibt bei reinen Attributänderungen erhalten. Bei fehlender neuer Eingangsmeldung läuft das einmalige Matter-Interview unabhängig vom Schaltpfad. Nur ein neuer qualifizierter Zustandsbericht kann das offene AUS belegen. Die Rückstellung bestätigt den aktuellen Schaltkontext oder die gespeicherte passende Rückmeldung. AUS und ein anschließendes fremdes EIN entziehen den früheren Anspruch. Beim Entfernen greift die Rückstellung für eigene Exportanfragen unter der bestehenden Einspeisesperre auf den bestätigten Bericht und die zugehörige Befehlsbuchung zu. Ein verspäteter kontextloser Bericht kann nur über eine eindeutig passende abgesendete eigene Buchung und den vorhandenen Bestätigungspfad übernommen werden.

**Folgen** Schutzdaten, Entladesperre und bestätigte Stufen bleiben Voraussetzung. Die vom Netzladejournal ausgelöste Sicherheitsabschaltung prüft die physische Aktorbindung, bevor sie schaltet. Bestätigte Abschaltrückmeldungen der alten Aktoren können die Pflicht erledigen. Die Startberechtigung endet bei Live-Meldung, Schutzkonflikt oder Fristablauf und wird nach Neustart verworfen. Die Rückstellung bleibt im bestehenden Journal und nutzt `input_off_allowed` mit Mindestlaufzeit, Schutz eines aktiven oder unbestätigten Ausgangs und fremdem Besitz. Eine nachweislich passive Rückstellung sperrt den betroffenen Speicher. Verlust des Gate-Schutzes setzt die anlagenweite Sperre wieder durch. Verliert eine vorher passive Rückstellung den Ladenachweis, werden Entlade- und Exportschutz unabhängig vom Gerätestopp ausgeführt. Fremde Aktor- und Sollwertmeldungen bleiben gewahrt.

**Grundlage** [BM-ENER-365](04-energie.md#bm-ener-365) · [BM-LAST-096](05-verbraucher.md#bm-last-096) · [BM-LAST-097](05-verbraucher.md#bm-last-097) · [BM-LAST-098](05-verbraucher.md#bm-last-098) · [BM-LAST-099](05-verbraucher.md#bm-last-099) · [BM-LAST-100](05-verbraucher.md#bm-last-100) · [BM-LAST-101](05-verbraucher.md#bm-last-101) · [BM-LAST-102](05-verbraucher.md#bm-last-102)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-120)

**Betroffene Regeln** [BM-ENER-365](#bm-ener-365), [BM-LAST-096](#bm-last-096), [BM-LAST-097](#bm-last-097), [BM-LAST-098](#bm-last-098), [BM-LAST-099](#bm-last-099), [BM-LAST-100](#bm-last-100), [BM-LAST-101](#bm-last-101), [BM-LAST-102](#bm-last-102)

**Implementierung** [`CascadeManager._member_woke`](../../custom_components/battery_manager/cascade_manager.py#L2144), [`CascadeManager._stop_grid_probe`](../../custom_components/battery_manager/cascade_manager.py#L4078), [`CascadeManager.async_grid_charge`](../../custom_components/battery_manager/cascade_manager.py#L3924), [`CascadeManager.grid_probe_off_dwell`](../../custom_components/battery_manager/cascade_manager.py#L511), [`BatteryManagerCoordinator.discard_soc_refresh_start`](../../custom_components/battery_manager/coordinator.py#L2884), [`_settle_write`](../../custom_components/battery_manager/feedin_actuation.py#L182), [`observe`](../../custom_components/battery_manager/feedin_actuation.py#L369), [`GridCharge._cycle`](../../custom_components/battery_manager/grid_charge.py#L1238), [`GridCharge._dispatch`](../../custom_components/battery_manager/grid_charge.py#L1482), [`GridCharge._migrate_soc_refresh_requests`](../../custom_components/battery_manager/grid_charge.py#L357), [`GridCharge._request_soc_refresh_protection`](../../custom_components/battery_manager/grid_charge.py#L1185), [`GridCharge._select_probe`](../../custom_components/battery_manager/grid_charge.py#L1400), [`GridCharge._soc_refresh_authorized`](../../custom_components/battery_manager/grid_charge.py#L932), [`GridCharge._soc_refresh_feedin_idle`](../../custom_components/battery_manager/grid_charge.py#L893), [`GridCharge._soc_refresh_readiness`](../../custom_components/battery_manager/grid_charge.py#L903), [`GridCharge._stop_retirement_exports`](../../custom_components/battery_manager/grid_charge.py#L647), [`GridCharge.authorized`](../../custom_components/battery_manager/grid_charge.py#L1122), [`GridCharge.prepare_soc_refresh_startup`](../../custom_components/battery_manager/grid_charge.py#L342), [`GridCharge.refresh_storage_soc`](../../custom_components/battery_manager/grid_charge.py#L946), [`_GridChargeStore.async_save_confirmed`](../../custom_components/battery_manager/grid_charge.py#L85), [`GridPath.awaiting_feedback`](../../custom_components/battery_manager/grid_storage.py#L94), [`GridPath.matches_soc_refresh_start`](../../custom_components/battery_manager/grid_storage.py#L106), [`StorageControl.observe_retired_probe_input`](../../custom_components/battery_manager/grid_storage.py#L304), [`StorageControl.observe_soc_refresh_input_on`](../../custom_components/battery_manager/grid_storage.py#L284), [`StorageControl.release_probe_input`](../../custom_components/battery_manager/grid_storage.py#L252), [`StorageControl.restore`](../../custom_components/battery_manager/grid_storage.py#L190), [`_check_quiet_input`](../../custom_components/battery_manager/grid_storage.py#L820), [`_discard_refresh_start`](../../custom_components/battery_manager/grid_storage.py#L812), [`_owned_probe_report`](../../custom_components/battery_manager/grid_storage.py#L768), [`_passive_soc_refresh`](../../custom_components/battery_manager/grid_storage.py#L462), [`_read_matter_input`](../../custom_components/battery_manager/grid_storage.py#L841), [`_single`](../../custom_components/battery_manager/grid_storage.py#L865), [`apply`](../../custom_components/battery_manager/grid_storage.py#L1154), [`book`](../../custom_components/battery_manager/grid_storage.py#L594), [`probe_off_dwell`](../../custom_components/battery_manager/grid_storage.py#L729), [`probe_sleeping`](../../custom_components/battery_manager/grid_storage.py#L388), [`probe_timeout`](../../custom_components/battery_manager/grid_storage.py#L710), [`single_refresh_safe`](../../custom_components/battery_manager/grid_storage.py#L399), [`single_refresh_timeout`](../../custom_components/battery_manager/grid_storage.py#L503), [`soc_reading`](../../custom_components/battery_manager/grid_storage.py#L352), [`unsafe_soc_refresh_cleanup`](../../custom_components/battery_manager/grid_storage.py#L495)

<a id="adr-121"></a>
#### ADR-121 · HA-Aktionen und Speicherzustand gemeinsam führen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **HA-Aktionen und Speicherzustand gemeinsam führen.** Karten und HA-Aktionen brauchen eine identische Auftragsquelle. Die Dienste prüfen den Zugriff und berechnen Vorschau und Ist-Anzeige getrennt.

**Alternativen** Aufträge und Status separat in jeder Karte speichern.

**Beschluss** Karten und HA-Aktionen brauchen eine identische Auftragsquelle. Die Dienste prüfen den Zugriff und berechnen Vorschau und Ist-Anzeige getrennt.

**Folgen** Vorschauen bleiben änderungsfrei. Die Auftragsentität ist dem betroffenen HA-Gerät zugeordnet.

**Grundlage** [BM-SIG-033](02-signale.md#bm-sig-033) · [BM-BET-145](06-betrieb.md#bm-bet-145) · [BM-BET-146](06-betrieb.md#bm-bet-146) · [BM-BET-148](06-betrieb.md#bm-bet-148) · [BM-BET-149](06-betrieb.md#bm-bet-149) · [BM-BET-153](06-betrieb.md#bm-bet-153) · [BM-BET-154](06-betrieb.md#bm-bet-154)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-121)

**Betroffene Regeln** [BM-BET-145](#bm-bet-145), [BM-BET-146](#bm-bet-146), [BM-BET-148](#bm-bet-148), [BM-BET-149](#bm-bet-149), [BM-BET-153](#bm-bet-153), [BM-BET-154](#bm-bet-154), [BM-SIG-033](#bm-sig-033)

**Implementierung** [`GridCharge._measure`](../../custom_components/battery_manager/grid_charge.py#L1224), [`GridCharge._row`](../../custom_components/battery_manager/grid_charge.py#L996), [`GridCharge.action`](../../custom_components/battery_manager/grid_charge.py#L775), [`register`](../../custom_components/battery_manager/grid_charge.py#L107), [`describe`](../../custom_components/battery_manager/grid_inputs.py#L312), [`series`](../../custom_components/battery_manager/grid_inputs.py#L351), [`GridChargeSensor`](../../custom_components/battery_manager/sensor.py#L290), [`lastReportedSoc`](../../frontend/grid-charge-view.js#L84), [`GridChargeDisplay.update`](../../frontend/grid-charge.js#L228)

<a id="adr-122"></a>
#### ADR-122 · Gemeinsame Karteneingabe mit HA-Ortszeit

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Gemeinsame Karteneingabe mit HA-Ortszeit.** Die drei ausführlichen Karten zeigen Administratoren ihren Ausschnitt derselben Live-Sensoren und teilen eine Eingabe für lokale Zeitgrenzen mit serverseitiger Vorschau. Der Hauptspeicherplan nutzt zusätzlich die Zeitachse der SOC-Prognose.

**Alternativen** Eine unabhängige Zeitumrechnung je Karte und Browser-Ortszeit als Eingabevertrag verwenden.

**Beschluss** Die drei ausführlichen Karten zeigen Administratoren ihren Ausschnitt derselben Live-Sensoren und teilen eine Eingabe für lokale Zeitgrenzen mit serverseitiger Vorschau. Der Hauptspeicherplan nutzt zusätzlich die Zeitachse der SOC-Prognose.

**Folgen** Doppelte Ortszeiten werden aufgelöst und Dienstfehler lassen den Entwurf stehen. Live-Messwerte und Ladeabschnitte bleiben eindeutig beschriftet.

**Grundlage** [BM-BET-150](06-betrieb.md#bm-bet-150) · [BM-BET-151](06-betrieb.md#bm-bet-151) · [BM-BET-152](06-betrieb.md#bm-bet-152) · [BM-BET-155](06-betrieb.md#bm-bet-155)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-122)

**Betroffene Regeln** [BM-BET-150](#bm-bet-150), [BM-BET-151](#bm-bet-151), [BM-BET-152](#bm-bet-152), [BM-BET-155](#bm-bet-155)

**Implementierung** [`BatteryManagerForecastCard._gridChargeLane`](../../frontend/forecast-card.js#L421), [`BatteryManagerForecastCard._renderChart`](../../frontend/forecast-card.js#L448), [`BatteryManagerForecastCard.hass`](../../frontend/forecast-card.js#L135), [`gridChargeTimeOptions`](../../frontend/grid-charge-time.js#L29), [`gridChargePlan`](../../frontend/grid-charge-view.js#L105), [`GridChargeDisplay.act`](../../frontend/grid-charge.js#L454), [`GridChargeDisplay.mainSchedule`](../../frontend/grid-charge.js#L353), [`gridChargePayload`](../../frontend/grid-charge.js#L85), [`gridChargeStorages`](../../frontend/grid-charge.js#L20)

<a id="adr-123"></a>
#### ADR-123 · Seitenleiste an den aktiven Eintrag binden

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Seitenleiste an den aktiven Eintrag binden.** Ein fremder Pfad darf auch bei einem späteren Austausch nicht verloren gehen.

**Alternativen** Den Menüpfad ungeprüft überschreiben und die Planung an die Registrierung koppeln.

**Beschluss** Das Custom Panel teilt die versionierte Kartenressource und entfernt beim Entladen nur seine eigene Registrierung.

**Folgen** Ein Frontendfehler lässt den Betriebsablauf und das unabhängige Downloadpanel bestehen.

**Grundlage** [BM-BET-156](06-betrieb.md#bm-bet-156)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-123)

**Betroffene Regeln** [BM-BET-156](#bm-bet-156)

**Implementierung** [`async_setup_entry`](../../custom_components/battery_manager/panel.py#L255), [`async_setup_entry.remove_panel`](../../custom_components/battery_manager/panel.py#L370), [`BatteryManagerPanel.connectedCallback`](../../frontend/panel.js#L213), [`route`](../../frontend/panel.js#L104)

<a id="adr-124"></a>
#### ADR-124 · Bestand und Rechte je Entitätsrolle ermitteln

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Bestand und Rechte je Entitätsrolle ermitteln.** Konfiguration, Lesbarkeit und Bedienung können sich unabhängig vom Plan ändern. Das Leserecht an einer Leistungsmessung sagt nichts über das Leserecht an der Rückmeldung desselben Geräts aus.

**Alternativen** Den gesamten Konfigurationseintrag zum Browser übertragen oder Berechtigungen aus dem Namen des Geräts ableiten.

**Beschluss** Das Backend verbindet geordnete Gerätemitglieder und registrierte Rollen mit den aktuellen HA-Rechten. Nur ohne ausdrückliche Zuordnung kann die Registry eine bestehende Victron-DC-Systemmessung für den Austausch qualifizieren. Das Inventar begrenzt Messrollen, sichtbare Versorgungszweige und bestätigte Rückmeldungen getrennt. Es kennzeichnet unvollständige Messsätze für die Berechnung von Teilverbräuchen. Die optionale Abfrage der HA-Meldezeiten prüft die aktuellen Leserechte erneut. Auch nach einer Umbenennung bleiben getrennte Messgrenzen an ihre registrierten Quellen gebunden. Der WebSocket für Haushaltsgeräte prüft auch die Quellen der Detailansicht.

**Folgen** Die Anlagenstruktur bleibt ohne gültigen Plan verfügbar. Lesbare Messquellen begründen keine Steuerrechte.

**Grundlage** [BM-BET-157](06-betrieb.md#bm-bet-157) · [BM-BET-158](06-betrieb.md#bm-bet-158)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-124)

**Betroffene Regeln** [BM-BET-157](#bm-bet-157), [BM-BET-158](#bm-bet-158)

**Implementierung** [`appliance_snapshot`](../../custom_components/battery_manager/appliance_api.py#L71), [`readable_appliances`](../../custom_components/battery_manager/appliance_api.py#L21), [`inventory`](../../custom_components/battery_manager/panel.py#L122), [`inventory_changed`](../../custom_components/battery_manager/panel.py#L229), [`_supply_paths`](../../custom_components/battery_manager/panel_inventory.py#L211), [`_victron_dc_system`](../../custom_components/battery_manager/panel_inventory.py#L151), [`devices`](../../custom_components/battery_manager/panel_inventory.py#L252), [`display_conflicts`](../../custom_components/battery_manager/panel_inventory.py#L164), [`power_reports`](../../custom_components/battery_manager/panel_inventory.py#L584), [`view`](../../custom_components/battery_manager/panel_inventory.py#L457)

<a id="adr-125"></a>
#### ADR-125 · Kartenansicht pro Konfiguration wählen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Kartenansicht pro Konfiguration wählen.** Das Dashboard braucht eine kurze Ablesung und einen direkten Weg zum ausführlichen Bericht.

**Alternativen** Zusätzliche Kartentypen und eine separate Bedienlogik pro Kurzkarte einführen.

**Beschluss** Die Registrierungen kennen eine kompakte Linkansicht und die bisherige Vollansicht. Der gemeinsame Editorwert steuert die aktive Ansicht. Die Kurzansicht wertet nur die passenden Rollen und gültigen Veröffentlichungen aus. Die SOC-Kurzkarte verlinkt den tatsächlich angezeigten Zeitraum.

**Folgen** Ein Kartentyp bleibt unter seiner bisherigen Kennung erreichbar. Eine Änderung der Anzeige löst keine Schaltaktion aus.

**Grundlage** [BM-BET-159](06-betrieb.md#bm-bet-159) · [BM-BET-160](06-betrieb.md#bm-bet-160)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-125)

**Betroffene Regeln** [BM-BET-159](#bm-bet-159), [BM-BET-160](#bm-bet-160)

**Implementierung** [`remainingConsumption`](../../frontend/compact-series.js#L41), [`summaryFor`](../../frontend/compact-summary.js#L319), [`targets`](../../frontend/compact-summary.js#L62), [`CompactView.refreshAdvice`](../../frontend/compact.js#L224), [`CompactView.render`](../../frontend/compact.js#L278), [`viewSchema`](../../frontend/compact.js#L30), [`withCardView`](../../frontend/compact.js#L73), [`programLabel`](../../frontend/program-label.js#L16)

<a id="adr-126"></a>
#### ADR-126 · Gemeinsame Zeitachse aus den Planintervallen bilden

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Gemeinsame Zeitachse aus den Planintervallen bilden.** Ortszeiten können sich wiederholen. Messwerte und Energien haben unterschiedliche zeitliche Bezüge. Mikrosekunden und anteilige Randintervalle beeinflussen Abdeckung und Bilanz. Ein Ende der Stützung innerhalb einer Stunde hat eine eigene Leistungsgrenze.

**Alternativen** Alle Reihen auf Stundenmittel runden und fehlende Preis- oder Leistungswerte aus Nachbarpunkten übernehmen.

**Beschluss** Die Planpublikation erhält die erfassten Ertrags-, Netz- und Preisintervalle. Die Ansicht ordnet ihnen eine absolute Zeitmarke zu und bezieht Schaltkanten in die Auswahl ein. Mikrosekundenpräzise Zeitgrenzen sichern die Abdeckung. Die Bilanz aggregiert jeden Fluss separat. Die Tagesansicht legt Ist-Verlauf und Restprognose auf dieselbe HA-Ortszeitachse. SVG-Glättung verändert den gespeicherten Auswahlwert nicht. `battery_power_forecast` führt eigene Intervalle mit `start`, `end`, `charge_w` und `discharge_w`. Die Zeitwahl verwendet auch diese Grenzen. Gerätemeldungen zum ausgewählten Zeitpunkt verwenden bestätigte Rückmeldungen und verfügbare Messwerte.

**Folgen** Versorgungsende, Preisgrenzen und Schaltzeit können zwischen zwei regulären SOC-Punkten liegen. Schutzmeldungen bleiben beim Filtern erreichbar. Für Speicherleistung zählt die echte Dauer der jeweiligen Teilenergie. Stundenwerte der Bilanz behalten ihre Geltung.

**Grundlage** [BM-BET-161](06-betrieb.md#bm-bet-161) · [BM-BET-162](06-betrieb.md#bm-bet-162) · [BM-BET-163](06-betrieb.md#bm-bet-163)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-126)

**Betroffene Regeln** [BM-BET-161](#bm-bet-161), [BM-BET-162](#bm-bet-162), [BM-BET-163](#bm-bet-163)

**Implementierung** [`project_consumption`](../../custom_components/battery_manager/consumption_projection.py#L45), [`input_diagnostics`](../../custom_components/battery_manager/load_actuation.py#L1477), [`_forecast_fields`](../../custom_components/battery_manager/plan_publication.py#L321), [`BatteryManagerSocForecastSensor.extra_state_attributes`](../../custom_components/battery_manager/sensor.py#L756), [`confirmationPending`](../../frontend/device-status.js#L30), [`powerIssue`](../../frontend/device-status.js#L49), [`planCharts`](../../frontend/panel-plan-charts.js#L9), [`balanceTotals`](../../frontend/panel-plan-model.js#L165), [`chargingPlans`](../../frontend/panel-plan-model.js#L256), [`forecastCurve`](../../frontend/panel-plan-model.js#L53), [`planQuery`](../../frontend/panel-plan-model.js#L185), [`planSeries`](../../frontend/panel-plan-model.js#L65), [`planWindows`](../../frontend/panel-plan-model.js#L199), [`selectionStops`](../../frontend/panel-plan-model.js#L237), [`PanelPlan.select`](../../frontend/panel-plan.js#L735), [`PanelPlan.tracks`](../../frontend/panel-plan.js#L364), [`displayedHistory`](../../frontend/plan-history.js#L215), [`recordedAt`](../../frontend/plan-history.js#L106), [`recordedSeries`](../../frontend/plan-history.js#L87), [`todayWindow`](../../frontend/plan-history.js#L6), [`coveredSegments`](../../frontend/time.js#L14), [`instantUs`](../../frontend/time.js#L2), [`nextDayBoundary`](../../frontend/time.js#L37)

<a id="adr-127"></a>
#### ADR-127 · Messwerte und Geräte über stabile Kennungen verbinden

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Messwerte und Geräte über stabile Kennungen verbinden.** Ein Betreiber soll die vollständige Anlage ebenso wie ein einzelnes Gerät auf dem Telefon prüfen können. Eine Messung kann einen gerichteten Teilpfad belegen, auch wenn am anderen Ende der Anlage ein Messwert fehlt. Die AC- und DC-Leistungsgrenzen bleiben auch bei alternativen Messquellen unterscheidbar. Die Tageserwartung braucht gültige, ihrem Zeitraum zugeordnete Eingänge.

**Alternativen** Für jede Richtung eine gemessene Gegenrichtung voraussetzen oder aus dem Schaltzustand auf Leistung schließen. Allgemeine PV-Leistung zur Gesamtlast addieren und eine geschätzte DC-Last als gemessenen Strompfad darstellen. Geräte nach dem Anzeigenamen zusammenfassen und die aktuelle Ladung aus dem nächsten Prognosewert ableiten.

**Beschluss** Die Übersicht wertet Live-Rollen mit Einheiten und Quellenstatus aus. Geräteziele und Suchergebnisse verwenden dieselbe Kennung wie die zugehörigen Plan- und Auftragsdaten. Die AC-Last gesamt verwendet einen dedizierten Verbrauchssensor oder eine signierte AC-Bilanz mit gesondert belegter AC-Erzeugung. AC-Hausverbrauch ergibt sich nach Abzug aller gemessenen Netzteilaufnahmen. Nur fehlende Beiträge zur DC-Last dürfen aus konfiguriertem Wirkungsgrad und gemessener Gegenseite oder bestätigtem Aus geschätzt werden. Die Anschlüsse der Netzteile und des Wandlers haben getrennte Leistungsmesser. Die Spannungsrollen am Batterieanschluss und im 24-V-Kreis verwenden den Lesepfad des Panels und begründen keine Flussrichtung. Der Austausch mit dem 48-V-Kreis und der Batteriesaldo verwenden unabhängige Vorzeichen am gemeinsamen Batterieanschluss. Der Wechselrichterknoten bindet die Differenz der getrennten AC-Portmessungen an seinen AC-Anschluss. Der DC-Anschluss verbindet die eigenständigen Batterie- und Austauschmessgrenzen. Jede gültige Messgrenze kann einen eigenen gerichteten Teilpfad belegen. Die aktuelle HA-Meldezeit ergänzt den Zustandsstrom bei unveränderten Messwerten, sofern Rolle, Entität und Änderungszeit übereinstimmen. Die Ansicht aktualisiert Werte auf bestehenden Linien. Feste Pfeile erhalten die Richtung auch bei reduzierter Bewegung. Übersicht und Planung verwenden dieselbe Tagesbilanz.

**Folgen** Umbenennungen und gleiche Anzeigenamen verändern die Zuordnung nicht. Fehlende Messungen und Ziele bleiben erkennbar. Archive benötigen volle Zeitabdeckung für einen Mittelwert. Die Tagesbilanz verwendet `measured_until` zur zeitlich lückenfreien Verbindung mit der Restprognose. Der Wechsel des Ortskalendertags aktualisiert eine geöffnete Ansicht.

**Grundlage** [BM-BET-164](06-betrieb.md#bm-bet-164) · [BM-BET-165](06-betrieb.md#bm-bet-165)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-127)

**Betroffene Regeln** [BM-BET-164](#bm-bet-164), [BM-BET-165](#bm-bet-165), [BM-BET-172](#bm-bet-172)

**Implementierung** [`LiveACRuntime.measured_demand`](../../custom_components/battery_manager/live_ac.py#L177), [`OperationRecorder.summary`](../../custom_components/battery_manager/operation_recorder.py#L456), [`ac_pv_source`](../../custom_components/battery_manager/panel_inventory.py#L202), [`devices`](../../custom_components/battery_manager/panel_inventory.py#L252), [`dayBalance`](../../frontend/day-balance.js#L182), [`dayValues`](../../frontend/day-balance.js#L52), [`EnergyFlow.update`](../../frontend/energy-flow.js#L468), [`energyFlowGraph`](../../frontend/energy-flow.js#L18), [`deviceDetail`](../../frontend/panel-devices.js#L334), [`deviceList`](../../frontend/panel-devices.js#L108), [`deviceRows`](../../frontend/panel-model.js#L366), [`measuredIn`](../../frontend/panel-model.js#L41), [`meterHealth`](../../frontend/panel-model.js#L57), [`powerFlow`](../../frontend/panel-model.js#L234), [`publishedAt`](../../frontend/panel-model.js#L104), [`sharedMeters`](../../frontend/panel-model.js#L91), [`upcoming`](../../frontend/panel-model.js#L588), [`overviewBottom`](../../frontend/panel-overview.js#L119), [`overviewTop`](../../frontend/panel-overview.js#L60), [`PanelPlan.balance`](../../frontend/panel-plan.js#L686), [`BatteryManagerPanel.render`](../../frontend/panel.js#L397), [`balanceWatts`](../../frontend/supply-flow.js#L13), [`dcLoad`](../../frontend/supply-flow.js#L110), [`dcSide`](../../frontend/supply-flow.js#L89), [`hasAcBalance`](../../frontend/supply-flow.js#L21), [`supplyFlow`](../../frontend/supply-flow.js#L123)

<a id="adr-128"></a>
#### ADR-128 · Auftrag und Ladeweg an das Ziel binden

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Auftrag und Ladeweg an das Ziel binden.** Ladeweg und Ziel können unterschiedliche Batterien betreffen. Eine frühere Ladezustandsmessung beschreibt den Zustand des Ziels zum Messzeitpunkt. Die Verfügbarkeit der einmaligen Abfrage bildet die beobachtete Bereitschaft des gewählten Ziels ab.

**Alternativen** Den übergeordneten Speicher als Ziel verwenden oder Formulare bei jeder Messung neu anlegen.

**Beschluss** Die Netzladeseite ergänzt den gemeinsamen Ladeeditor um den bekannten Kaskadenpfad und den verbleibenden Bezugsspielraum. Der Auftragszustand stammt vom gewählten Speichersensor. Gerätelink und Aktualisieren-Symbol sind getrennt bedienbar. Das Symbol benennt das Ziel und erklärt bei Mauszeiger und Fokus die einmalige Abfrage. Die Speicherzeile veröffentlicht die Hinweise `soc_refresh_available`, `soc_refresh_pending`, `soc_refresh_reason` und `soc_refresh_timeout_s` für die einmalige SOC-Abfrage.

**Folgen** Ein vorgeschalteter Speicher erhält keinen zweiten Auftrag. Bei Planverlust bleibt die Eingabe am Ziel erhalten. Eine zum Ziel passende frühere Beobachtung trägt einen als solchen bezeichneten letzten Speicherstand. Die Hinweise gelten zum Beobachtungszeitpunkt. Vor dem Aktorauftrag gelten die serverseitigen Freigaben. Der Bestätigungsdialog erläutert die Höchstdauer der Messfreigabe und die mögliche Verzögerung bis zur physischen Rückstellung.

**Grundlage** [BM-BET-166](06-betrieb.md#bm-bet-166)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-128)

**Betroffene Regeln** [BM-BET-166](#bm-bet-166)

**Implementierung** [`single_refresh_timeout`](../../custom_components/battery_manager/grid_storage.py#L503), [`GridChargeDisplay.act`](../../frontend/grid-charge.js#L454), [`GridChargeDisplay.update`](../../frontend/grid-charge.js#L228), [`path`](../../frontend/panel-devices.js#L152), [`chargingTargets`](../../frontend/panel-model.js#L712), [`refreshSoc`](../../frontend/panel-operations.js#L96), [`BatteryManagerPanel.render`](../../frontend/panel.js#L397), [`budget`](../../frontend/panel.js#L142)

<a id="adr-129"></a>
#### ADR-129 · Betriebsbefehle und Rückmeldung trennen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Betriebsbefehle und Rückmeldung trennen.** Die Rückkehr eines HA-Dienstes beweist keine tatsächliche Schaltung. Der binäre Betriebszustand ist Bestandteil der zugänglichen Schalterbeschriftung.

**Alternativen** Nach dem Dienstaufruf einen bestätigten Gerätezustand anzeigen oder die Bedienung ohne neue Eingabe wiederholen.

**Beschluss** Für jede freigegebene Aktion sind Ziel, Bestätigung und die erwartete Rückmeldung getrennt festgelegt. Der Server löst Gerätekennung und Rolle anhand der aktuellen Zuordnung auf und prüft Berechtigung und Schalthoheit erneut. Die Konfliktprüfung unterscheidet den Umgang mit Fremdschaltungen (`shared`) von konkurrierenden Aktorzuordnungen. Eine laufende Übergabe sperrt neue Ladeaufträge auf demselben Pfad. Eine Wartefrist begrenzt die Sperre gegen doppelte Bedienung. Am manuellen AC-Ausgang darf die Gegenrichtung die laufende Rückmeldeprüfung ablösen. Die aktuelle Zielmeldung kann die Bedienung schon vor dem Ende der Geräteabfrage bestätigen. Der Server hält die Pfadsperre bis zum Dienstende, serialisiert Gegenbefehle und prüft die Freigabe erneut. Ein Zeitfehler löst keine Wiederholung aus, weil einzelne Geräte bei erneutem Schreiben den Zustand umkehren. Binäre Zustände nutzen `role=switch` und `aria-checked` anhand der HA-Rückmeldung. Einmalige Aktionen verwenden die vorhandene Schaltfläche und denselben Bestätigungsweg.

**Folgen** Fehler, ausdrückliche Ablehnung und ausstehende Rückmeldung bleiben unterscheidbar. Tastatur und Touch können den Vorgang auslösen. Der bestätigte Zustand stammt aus der aktualisierten Entität.

**Grundlage** [BM-BET-167](06-betrieb.md#bm-bet-167)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-129)

**Betroffene Regeln** [BM-BET-167](#bm-bet-167)

**Implementierung** [`capabilities`](../../custom_components/battery_manager/device_control.py#L496), [`execute`](../../custom_components/battery_manager/device_control.py#L711), [`manual_control_pending`](../../custom_components/battery_manager/grid_storage.py#L685), [`device_control_command`](../../custom_components/battery_manager/panel.py#L163), [`deviceControls`](../../frontend/panel-device-controls.js#L287), [`executeDeviceControl`](../../frontend/panel-device-controls.js#L366), [`acknowledge`](../../frontend/panel-operations.js#L291), [`actions`](../../frontend/panel-operations.js#L234), [`execute`](../../frontend/panel-operations.js#L324), [`refreshSoc`](../../frontend/panel-operations.js#L96)

<a id="adr-130"></a>
#### ADR-130 · Geschützte Daten an die Sitzung binden

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Geschützte Daten an die Sitzung binden.** Ein Rechtewechsel kann alle bisherigen Sensorzustände und Revisionsnummern unverändert lassen.

**Alternativen** Private Daten bis zur nächsten Sensoränderung oder einer neuen erfolgreichen Detailabfrage behalten.

**Beschluss** Panel und Karten teilen ein Inventar je aktiver Verbindung, Benutzerkennung und Administratorstatus. Änderungen verwerfen frühere Abfragen. Der lesende HA-Verlauf verwendet nur die freigegebenen Rollen der laufenden Ansicht. Geräteansicht und Editor entfernen bei Rechteverlust ihre bisherigen Details. Auch gerichtete Messpfade und bestätigte Schaltzustände sind an die aktuelle Freigabe gebunden. Die Übersicht fragt die Meldezeiten im Abstand von 15 Sekunden nach jeder Antwort ab. Mit einem Seiten-, Inventar- oder Sitzungswechsel endet die bisherige Abfrage.

**Folgen** Ein vorhandener HA-Zustand und eine verspätete Antwort reichen nach dem Entzug der Freigabe nicht für eine erneute Anzeige.

**Grundlage** [BM-BET-168](06-betrieb.md#bm-bet-168)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-130)

**Betroffene Regeln** [BM-BET-168](#bm-bet-168)

**Implementierung** [`BatteryManagerAppliancesCard._clearSession`](../../frontend/appliances-card.js#L76), [`BatteryManagerAppliancesCard._fetch`](../../frontend/appliances-card.js#L270), [`BatteryManagerAppliancesEditor._invalidateAccess`](../../frontend/appliances-card.js#L498), [`sessionChanged`](../../frontend/compact.js#L51), [`withCardView`](../../frontend/compact.js#L73), [`PowerReports.stop`](../../frontend/panel-data.js#L151), [`PowerReports.watch`](../../frontend/panel-data.js#L123), [`authorizedHass`](../../frontend/panel-data.js#L7), [`inventorySession`](../../frontend/panel-data.js#L56), [`subscribeInventory`](../../frontend/panel-data.js#L27), [`PanelPlan.invalidateHistory`](../../frontend/panel-plan.js#L213), [`BatteryManagerPanel.reset`](../../frontend/panel.js#L223), [`PlanHistory.stop`](../../frontend/plan-history.js#L204), [`PlanHistory.watch`](../../frontend/plan-history.js#L133)

<a id="adr-131"></a>
#### ADR-131 · Ersatzleistung getrennt von Messungen führen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Ersatzleistung getrennt von Messungen führen.** Nach Ausfall und nächtlicher Solarpause sollen nutzbare Schätzwerte entstehen. Eine Nullschätzung allein liefert keine Aussage zu verfügbarer Netzleistung oder Lastabschaltung.

**Alternativen** Meldelücke ohne Schätzung lassen oder alle Verbraucher des Messwerts mit 0 W versorgen.

**Beschluss** Zeitweise unversorgte Geräte und PV-Quellen melden erwartbare Lücken. Nach drei Minuten belegtem Ausfall darf ein gekennzeichneter Ersatzwert in Anzeige, Auswertung und Planung eingehen.

**Folgen** Schätzungen propagieren ihre Herkunft. Betriebsberichte zählen keine Ersatzzeit zur Messabdeckung. Der Plan behält Bedarf für laufende oder unbestätigte Lasten, die Steuerung verlangt ihre Messnachweise.

**Grundlage** [BM-BET-169](06-betrieb.md#bm-bet-169) · [BM-BET-170](06-betrieb.md#bm-bet-170) · [BM-BET-171](06-betrieb.md#bm-bet-171)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-131)

**Betroffene Regeln** [BM-BET-169](#bm-bet-169), [BM-BET-170](#bm-bet-170), [BM-BET-171](#bm-bet-171)

**Implementierung** [`BatteryManagerCoordinator._get_load_states`](../../custom_components/battery_manager/coordinator.py#L3572), [`SurplusLoadState.planning_power_w`](../../custom_components/battery_manager/core/model.py#L297), [`OperationHistory._interval`](../../custom_components/battery_manager/operation_history.py#L590), [`OperationRecorder.summary`](../../custom_components/battery_manager/operation_recorder.py#L456), [`_load_plans`](../../custom_components/battery_manager/plan_publication.py#L91), [`power_zero_after`](../../custom_components/battery_manager/source_health.py#L82), [`deviceRows`](../../frontend/panel-model.js#L366), [`powerFlow`](../../frontend/panel-model.js#L234), [`supplyFlow`](../../frontend/supply-flow.js#L123)

<a id="adr-132"></a>
#### ADR-132 · HA-Gerätedeaktivierung als Steuerpause berücksichtigen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **HA-Gerätedeaktivierung als Steuerpause berücksichtigen.** Ein saisonal getrenntes Gerät bleibt für eine spätere Wiederinbetriebnahme eingerichtet. Die HA-Geräteregistry markiert bewusst deaktivierte Geräte unabhängig von den Einstellungen der Überschusslast.

**Alternativen** Die Last beim Deaktivieren löschen oder ihre gespeicherte Automatikpräferenz dauerhaft überschreiben.

**Beschluss** Die aktuelle HA-Registry-Zuordnung ergänzt die gespeicherte Freigabe der Überschusslast. Eine Registry-Änderung nutzt dieselbe schaltfreie Übergabe wie die manuelle Rückgabe und macht alte Pläne ungültig.

**Folgen** Die vorhandenen Zuordnungen und die frühere Automatikpräferenz bleiben erhalten. Ausführung und Planung respektieren die Pause. Die Ebene für aktuelle Meldungen kennzeichnet die absichtliche Pause.

**Grundlage** [BM-LAST-103](05-verbraucher.md#bm-last-103)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-132)

**Betroffene Regeln** [BM-LAST-103](#bm-last-103)

**Implementierung** [`BatteryManagerCoordinator._load_device_changed`](../../custom_components/battery_manager/coordinator.py#L2657), [`BatteryManagerCoordinator.load_device_disabled`](../../custom_components/battery_manager/coordinator.py#L2629), [`protectionNotices`](../../frontend/collection.js#L131), [`powerIssue`](../../frontend/device-status.js#L49)

<a id="adr-095"></a>
#### ADR-095 · Modulabdeckung einzeln prüfen

[Quelle](entscheidungen.md)

**Status** Aktiv · Qualitätssicherung

**Kontext** **Modulabdeckung einzeln prüfen.** Die Gesamtquote kann Lücken etwa in der Aktorprüfung verdecken.

**Alternativen** Gesamtdeckung als einziges Kriterium verwenden.

**Beschluss** Die Gesamtquote kann Lücken etwa in der Aktorprüfung verdecken. Jedes HA-Modul muss den Mindestwert erreichen.

**Folgen** Der Kern braucht 100 Prozent, die Gesamtsuite und jedes HA-Modul mindestens 95 Prozent. Auch ein fehlendes Quellmodul im Bericht sperrt die Freigabe.

**Grundlage** [BM-ANL-008](01-anlage.md#bm-anl-008) · [BM-ENER-029](04-energie.md#bm-ener-029)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-095)

**Betroffene Regeln** [BM-ANL-008](#bm-anl-008), [BM-ENER-029](#bm-ener-029)

**Implementierung** [`evaluate_modules`](../../scripts/check_module_coverage.py#L28)

<a id="adr-096"></a>
#### ADR-096 · Installationsstand eindeutig halten

[Quelle](entscheidungen.md)

**Status** Aktiv · Qualitätssicherung

**Kontext** **Installationsstand eindeutig halten.** Installationspaket und deklarierter Projektstand müssen dieselbe Version tragen.

**Alternativen** Paketmanifest, Python-Projektversion und Tag unabhängig voneinander wählen.

**Beschluss** Installationspaket und deklarierter Projektstand müssen dieselbe Version tragen. Die Prüfung vergleicht auch das angeforderte Tag.

**Folgen** Widersprüche sperren die Paketfreigabe.

**Grundlage** [BM-ANL-001](01-anlage.md#bm-anl-001)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-096)

**Betroffene Regeln** [BM-ANL-001](#bm-anl-001)

**Weitere Prüfungen** [GAP-0011](#gap-0011)

**Implementierung** [`validate`](../../scripts/check_release.py#L10)

<a id="adr-097"></a>
#### ADR-097 · Geprüften Release-Stand identifizieren

[Quelle](entscheidungen.md)

**Status** Aktiv · Qualitätssicherung

**Kontext** **Geprüften Release-Stand identifizieren.** Ein grüner Lauf auf fremdem Stand kann das Installationsziel nicht absichern.

**Alternativen** Jeden grünen Qualitätssicherungslauf für die Freigabe akzeptieren.

**Beschluss** Ein grüner Lauf auf fremdem Stand kann das Installationsziel nicht absichern. Nur passende Workflow- und Commitnachweise zählen.

**Folgen** Ein früherer Vorbereitungslauf kommt nur für dasselbe Tag und denselben Zielcommit mit belegter Herkunft und gleichem Prüfvertrag infrage. Andernfalls ist ein neuer Nachweis erforderlich.

**Grundlage** [BM-ANL-001](01-anlage.md#bm-anl-001)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-097)

**Betroffene Regeln** [BM-ANL-001](#bm-anl-001)

**Weitere Prüfungen** [GAP-0011](#gap-0011)

**Implementierung** [`find_quality_run`](../../scripts/release_quality.py#L319)

<a id="adr-098"></a>
#### ADR-098 · Testidentität bis zum Lauf erhalten

[Quelle](entscheidungen.md)

**Status** Aktiv · Qualitätssicherung

**Kontext** **Testidentität bis zum Lauf erhalten.** Verschobene Zeilen und gleichnamige Tests können Prüfnachweise verfälschen.

**Alternativen** Aus Testnamen, Zeilennummern oder Gesamterfolg allein einen konkreten Laufnachweis ableiten.

**Beschluss** Verschobene Zeilen und gleichnamige Tests können Prüfnachweise verfälschen. Die Prüfung verbindet Definition, Regel und JUnit-Identität getrennt je Suite.

**Folgen** Fehlerhafte Verweise und fehlende Ausführung verhindern die Softwareabnahme, auch bei der Installationsprüfung und beim Replay.

**Grundlage** [Testqualitätsregeln](../TEST_QUALITY_AUDIT.md) · Ausführung und konkrete Aussage sind getrennte Nachweise. [Testkonzept](../TESTKONZEPT.md) · Ein Teillauf dient der Entwicklung. Beide vollständigen parallelen Messläufe priorisieren teure Module, ohne die Sammlung zu kürzen.

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-098)

**Betroffene Regeln** [BM-ANL-001](#bm-anl-001), [BM-BET-087](#bm-bet-087)

**Weitere Prüfungen** [GAP-0011](#gap-0011)

**Implementierung** [`check_runner_evidence`](../../scripts/check_test_execution.py#L181), [`verify_inventory`](../../scripts/check_test_execution.py#L133), [`trace`](../../scripts/check_traceability.py#L219), [`series`](../../scripts/dev_benchmark.py#L312), [`verify_python`](../../scripts/dev_cases.py#L57), [`observed`](../../scripts/dev_context.py#L21), [`changes`](../../scripts/dev_impact.py#L163), [`measure`](../../scripts/dev_mutations.py#L152), [`Recorder`](../../scripts/dev_pytest.py#L54), [`exclusive`](../../scripts/dev_queue.py#L323), [`status`](../../scripts/dev_queue.py#L488), [`report`](../../scripts/dev_report.py#L88), [`execute`](../../scripts/dev_run.py#L222), [`select`](../../scripts/dev_select.py#L517), [`develop`](../../scripts/dev_workflow.py#L67), [`full`](../../scripts/dev_workflow.py#L19), [`pytest_collection_modifyitems`](../../scripts/pytest_order.py#L16), [`check_adr_tables`](../../scripts/requirements/catalog.py#L77), [`check_decision_context`](../../scripts/requirements/catalog.py#L233), [`check_effects`](../../scripts/requirements/catalog.py#L370), [`decision_sections`](../../scripts/requirements/catalog.py#L217), [`browser_execution`](../../scripts/requirements/execution_evidence.py#L122), [`node_execution`](../../scripts/requirements/execution_evidence.py#L112), [`pytest_collection`](../../scripts/requirements/execution_evidence.py#L83), [`CollectionEvidence.pytest_sessionfinish`](../../scripts/requirements/execution_pytest.py#L85), [`validate_history`](../../scripts/requirements/register.py#L74), [`export`](../../scripts/requirements/render.py#L182), [`review_test_sources`](../../scripts/requirements/revision.py#L66), [`check`](../../scripts/requirements/validation.py#L126), [`commands`](../../scripts/test_plan.py#L400), [`git_paths`](../../scripts/test_plan.py#L185), [`make_plan`](../../scripts/test_plan.py#L328), [`rule_tests`](../../scripts/test_plan.py#L264), [`definitions`](../../scripts/update_test_references.py#L39)

<a id="adr-099"></a>
#### ADR-099 · PV-Übernahme im laufenden Betrieb

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **PV-Übernahme im laufenden Betrieb.** Ab 0.77.9 zählt bei gekoppelten automatischen Netzteilen das Verhältnis von Plan und Messung je Zweig.

**Alternativen** Nur saldierten Netzbezug oder einzelne Momentanmessung für alle Versorgungszweige verwenden.

**Beschluss** Ab 0.77.9 zählt bei aktiver koordinierter Reserve und eingeschalteter Live-Prüfung für gekoppelte automatische Netzteile das Verhältnis von Plan und Messung je Zweig. Zehn von 15 Minuten und die aktuelle Messung müssen die Richtung stützen. Vor dem Entfernen einer Quelle prüfen wir die aktuelle Deckung, stabile Messfenster, Pfadgrenzen und physische Rückmeldungen.

**Folgen** Eine kurzfristige Wolke allein beendet die Übernahme nicht. Abgelaufene Evidenz oder anhaltender Mehrverbrauch erfordern die erneute Pfadprüfung. Geplante Nachtentladung und zusätzliches Defizit bleiben getrennt.

**Grundlage** [Präzisierung je Zweig](../F-DC24-LIVE-STABILITY.md#plan-und-messwerte-je-zweig) · Elektrische Wirkung je Installation getrennt prüfen.

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-099)

**Betroffene Regeln** [BM-ENER-015](#bm-ener-015), [BM-ENER-020](#bm-ener-020), [BM-ENER-030](#bm-ener-030), [BM-ENER-328](#bm-ener-328), [BM-ENER-329](#bm-ener-329), [BM-ENER-330](#bm-ener-330), [BM-ENER-340](#bm-ener-340), [BM-ENER-343](#bm-ener-343), [BM-ENER-352](#bm-ener-352)

**Implementierung** [`pv_covers_dc`](../../custom_components/battery_manager/core/live_dc.py#L14), [`BalanceWindow.ready`](../../custom_components/battery_manager/dc24_stability.py#L219), [`Dc24Stability._observe_pair`](../../custom_components/battery_manager/dc24_stability.py#L1074), [`Dc24Stability.block`](../../custom_components/battery_manager/dc24_stability.py#L1531), [`Dc24Stability.pv_valid_until`](../../custom_components/battery_manager/dc24_stability.py#L1243), [`Dc24Stability.require48`](../../custom_components/battery_manager/dc24_stability.py#L1180), [`Dc24Stability.sustained_deficit`](../../custom_components/battery_manager/dc24_stability.py#L1133), [`DcPowerPlan.from_plan`](../../custom_components/battery_manager/dc24_stability.py#L108), [`LiveACRuntime._reconcile_pv_sources`](../../custom_components/battery_manager/live_ac.py#L456)

<a id="adr-100"></a>
#### ADR-100 · Bestätigte Versorgung befristet übergeben

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Bestätigte Versorgung befristet übergeben.** Beim Wechsel des Plans kann die Rückmeldung noch ausstehen.

**Alternativen** Bei Planwechsel alte Bestätigung sofort verlieren oder unbegrenzt fortführen.

**Beschluss** Beim Wechsel des Plans kann die Rückmeldung noch ausstehen. Eine physisch belegte Quelle darf nur mit gültigem Bezug zur Veröffentlichung bis zur Übergabefrist weiterlaufen.

**Folgen** Die Frist überbrückt nur die bisher nachgewiesene Versorgung. Eine neue Planrevision erbt keine alte Freigabe. Schutz vor Netzverlust oder unzulässiger Spannung bleibt vorrangig.

**Grundlage** [BM-ENER-020](04-energie.md#bm-ener-020) · [BM-ENER-022](04-energie.md#bm-ener-022)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-100)

**Betroffene Regeln** [BM-ENER-020](#bm-ener-020), [BM-ENER-022](#bm-ener-022), [BM-ENER-030](#bm-ener-030)

**Implementierung** [`SourcePhases.cancel_handover`](../../custom_components/battery_manager/source_phases.py#L115), [`SourcePhases.handover_sources`](../../custom_components/battery_manager/source_phases.py#L222), [`SourcePhases.observe_handover`](../../custom_components/battery_manager/source_phases.py#L172), [`SourcePhases.publish_handover`](../../custom_components/battery_manager/source_phases.py#L90)

<a id="adr-101"></a>
#### ADR-101 · DC-Unterdeckung beim Planvergleich begrenzen

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **DC-Unterdeckung beim Planvergleich begrenzen.** Gleicher End-SOC kann eine Versorgungslücke verdecken.

**Alternativen** Identischen End-SOC als ausreichenden Schutz für DC-Hausdienst werten.

**Beschluss** Gleicher End-SOC kann eine Versorgungslücke verdecken. Der Vergleich prüft die zeitlich aufgelöste DC-Unterdeckung im Referenz- und Kandidatenlauf.

**Folgen** Die gemeinsame Toleranz gilt einmal für den Horizont. Eine neue Lücke lässt sich nicht mit einer Verbesserung zu anderer Zeit verrechnen. Ohne historische Intervallbelege werden Stundensummen verglichen.

**Grundlage** [BM-PLAN-017](03-planung.md#bm-plan-017) · [BM-PLAN-035](03-planung.md#bm-plan-035)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-101)

**Betroffene Regeln** [BM-ENER-353](#bm-ener-353), [BM-PLAN-017](#bm-plan-017), [BM-PLAN-035](#bm-plan-035)

**Implementierung** [`dc_service_regression_wh`](../../custom_components/battery_manager/core/dc_service.py#L55), [`first_dc_service_regression`](../../custom_components/battery_manager/core/dc_service.py#L43), [`preserves_dc_service`](../../custom_components/battery_manager/core/dc_service.py#L68)

<a id="adr-102"></a>
#### ADR-102 · Messstunden nach realer Dauer gewichten

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Messstunden nach realer Dauer gewichten.** Eine lokale Stunde kann beim Uhrwechsel fehlen oder zweimal auftreten.

**Alternativen** Jede lokale Stunde einheitlich als exakt 60 Minuten zählen.

**Beschluss** Eine lokale Stunde kann beim Uhrwechsel fehlen oder zweimal auftreten. Bei der Rekonstruktion werden die tatsächlichen Zeitabschnitte erfasst und Energie und Einschaltdauer der passenden Stunde zugeordnet.

**Folgen** Eine doppelte Meldung ersetzt keine fehlende zweite Stunde. Alte mehrdeutige Daten werden beim Lernen ausgespart.

**Grundlage** [BM-PLAN-075](03-planung.md#bm-plan-075) · [BM-PLAN-076](03-planung.md#bm-plan-076) · [BM-PLAN-078](03-planung.md#bm-plan-078)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-102)

**Betroffene Regeln** [BM-PLAN-075](#bm-plan-075), [BM-PLAN-076](#bm-plan-076), [BM-PLAN-078](#bm-plan-078)

**Implementierung** [`local_hour_durations`](../../custom_components/battery_manager/core/load_profile.py#L310), [`on_fractions`](../../custom_components/battery_manager/core/load_profile.py#L240), [`ProfileLearner._migrate_hour_durations`](../../custom_components/battery_manager/history_profile.py#L792), [`_day_series`](../../custom_components/battery_manager/history_profile.py#L4161), [`_rows_to_hour_map`](../../custom_components/battery_manager/history_profile.py#L4085)

<a id="adr-103"></a>
#### ADR-103 · Laufzeitspeicher getrennt migrieren

[Quelle](entscheidungen.md)

**Status** Aktiv · belegter Fachvertrag

**Kontext** **Laufzeitspeicher getrennt migrieren.** Änderungen am Speicherformat des Coordinators sind unabhängig von der Version des HA-Konfigurationseintrags.

**Alternativen** Speicherformat und Version des Konfigurationseintrags gemeinsam migrieren.

**Beschluss** Änderungen am Speicherformat des Coordinators sind unabhängig von der Version des HA-Konfigurationseintrags. Die Migration übernimmt lesbare Altwerte wie den letzten Last-SOC und prüft beim Wiederherstellen die einzelnen Daten.

**Folgen** Eine abweichende Nebenversion bleibt lesbar. Lehnt HA eine neuere Hauptversion ab, startet der Eintrag mit Warnung ohne die unbekannten Cachewerte.

**Grundlage** [BM-LAST-032](05-verbraucher.md#bm-last-032) · [BM-LAST-022](05-verbraucher.md#bm-last-022)

**Details** [Entscheidungsgrundlage](adr-kontext.md#adr-103)

**Betroffene Regeln** [BM-LAST-022](#bm-last-022), [BM-LAST-032](#bm-last-032)

**Implementierung** [`BatteryManagerCoordinator.async_load_persistent_state`](../../custom_components/battery_manager/coordinator.py#L902), [`load_ownership`](../../custom_components/battery_manager/runtime_restore.py#L45), [`RuntimeStore._async_migrate_func`](../../custom_components/battery_manager/runtime_store.py#L176)

<a id="teil-4"></a>
## Offene Punkte und zusätzliche Prüfungen

<a id="gap-0001"></a>
#### GAP-0001 · HACS-Erstinstallation

[Quelle](offene-punkte.md#gap-0001)

**Priorität** P1

**Art** manuell

**Bezug** BM-ANL-001

**Quelle** [Abnahme 1.2](abnahme.md#fassung-12-vom-26-dezember-2026)

**Auswirkung** Eine HA-Setup-Fixture belegt die Auffindbarkeit und Installation durch HACS nicht.

**Verfahren** Manuell · Auf einer frischen kompatiblen HA-Testinstanz den veröffentlichten Stand regulär in HACS suchen, installieren, neu laden und über den Systemdialog einrichten.

**Erwartung** Paketversion, Domain und eingerichtete Entitäten entsprechen der geprüften Veröffentlichung.

**Betroffene Regeln** [BM-ANL-001](#bm-anl-001)

<a id="gap-0002"></a>
#### GAP-0002 · Physische 24-V-Lastübernahme

[Quelle](offene-punkte.md#gap-0002)

**Priorität** P1

**Art** extern

**Bezug** BM-ENER-001 BM-ENER-004 BM-ENER-321 BM-ENER-322

**Quelle** [KNX-Rückmeldung](abnahme.md#knx-rückmeldung-am-standort)

**Auswirkung** Aktormeldungen belegen Flanken. Die tatsächlich gelieferte Energie und eine unterbrechungsfreie Lastversorgung benötigen eigene Messung.

**Verfahren** Extern · Am Standort reguläre Übergaben lesend mit Kanalstatus und unabhängiger elektrischer Messung bei vorhandener Last korrelieren.

**Erwartung** Ziel-EIN, vollständige Überlappung, Quell-AUS und tatsächliche Lastdeckung sind getrennt und zeitlich zuordenbar belegt.

**Betroffene Regeln** [BM-ENER-001](#bm-ener-001), [BM-ENER-004](#bm-ener-004), [BM-ENER-321](#bm-ener-321), [BM-ENER-322](#bm-ener-322)

<a id="gap-0003"></a>
#### GAP-0003 · Positives Energiebudget im Inverter-Schutzfenster

[Quelle](offene-punkte.md#gap-0003)

**Priorität** P1

**Art** extern

**Bezug** BM-ENER-035 BM-ENER-038 BM-ENER-039

**Quelle** [Budgetprüfung](04-energie.md#bm-ener-038) · [Standortbeleg](abnahme.md#knx-rückmeldung-am-standort)

**Auswirkung** Die jüngere Standortprobe meldete 0 Wh bei gesperrtem Inverter. Ein älterer positiver Wert reichte nicht für das gesamte Fenster. Die Wirkung einer zulässigen zusätzlichen Freigabe wurde nur synthetisch geprüft.

**Verfahren** Extern · Eine reguläre Situation mit positivem Budget lesend erfassen und Plan, Messrollen, Inverteranforderung und qualifizierte Rückmeldung zusammen auswerten.

**Erwartung** Das positive Budget ist für das ganze 35-Sekunden-Schutzfenster belegt. Freigabe und tatsächliche Rückmeldung passen zu Quellslot und Frist.

**Betroffene Regeln** [BM-ENER-035](#bm-ener-035), [BM-ENER-038](#bm-ener-038), [BM-ENER-039](#bm-ener-039)

<a id="gap-0004"></a>
#### GAP-0004 · Reale Gerätekurve am feineren Zeitraster

[Quelle](offene-punkte.md#gap-0004)

**Priorität** P2

**Art** extern

**Bezug** BM-PLAN-074

**Quelle** [Intervallauflösung](zuordnung.md#quelle-live-audit-2026-11-27)

**Auswirkung** Die synthetische Referenzrechnung liefert noch keine Standortvalidierung der Gleichzeitigkeit.

**Verfahren** Extern · Unveränderten Originalplan und hinreichend aufgelöste PV-, Leistungs- und Gerätekurve an einer Anlage lesend vergleichen.

**Erwartung** Reale Abschnitte der PV-Erzeugung und Geräteleistung sind auf denselben Zeitpunkten nachweisbar. Die Auflösung trägt die quantitative Aussage.

**Betroffene Regeln** [BM-PLAN-074](#bm-plan-074)

<a id="gap-0005"></a>
#### GAP-0005 · Geordnete Null und später alter Export

[Quelle](offene-punkte.md#gap-0005)

**Priorität** P1

**Art** belegt

**Bezug** BM-ENER-008 BM-ENER-309 BM-ENER-310 BM-ENER-312 BM-ENER-313 BM-ENER-314 BM-ENER-323

**Quelle** [D3 und Schutznachweise](abnahme.md#verbindliche-betreiberentscheidungen)

**Auswirkung** Wirkung am Helfer, historische Zustellung und Dienstquittung sind getrennt geprüft. Die Proben verwenden simulierte Aktoren.

**Verfahren** Belegt · TEST-03248 hält zuerst den alten, danach den neuen Versand offen. Dieselbe virtuelle Uhr prüft beide Wiederfreigaben und die bestätigte Handübernahme. TEST-01882 und TEST-01909 ergänzen die Fälle ohne eindeutigen Kontext. Die Gegenproben mit Ersatzhelfer stehen bei [offener Null](04-energie.md#bm-ener-313).

**Erwartung** Historische Null beendet keinen offenen Auftrag. Bei erneuter alter Wirkung wird geordnet korrigiert, während bestätigte Handübernahme keine neuen automatischen Schreibaufträge bekommt.

**Betroffene Regeln** [BM-ENER-008](#bm-ener-008), [BM-ENER-309](#bm-ener-309), [BM-ENER-310](#bm-ener-310), [BM-ENER-312](#bm-ener-312), [BM-ENER-313](#bm-ener-313), [BM-ENER-314](#bm-ener-314), [BM-ENER-323](#bm-ener-323)

**Prüffälle** TEST-01882 · [test_contextless_same_export_leaves_order_unconfirmed](../../tests/ha/test_feedin.py#L1469), TEST-01909 · [test_old_current_export_reopens_stop_but_historical_event_does_not](../../tests/ha/test_feedin.py#L1366), TEST-03248 · [test_ordered_stop_after_old_export_feedback](../../tests/ha/test_ordered_export_stop.py#L20)

<a id="gap-0006"></a>
#### GAP-0006 · Lebenszyklus der zwei eintragsgebundenen Speicher

[Quelle](offene-punkte.md#gap-0006)

**Priorität** P1

**Art** belegt

**Bezug** BM-ANL-029

**Quelle** [Löschung](01-anlage.md#bm-anl-029)

**Auswirkung** Der Eingangsstand prüfte den Lernspeicher einzeln. Der ergänzte Test deckt die beiden historischen Schlüssel sowie angrenzende Ablagen mit und ohne verbliebene Referenz auf den bereits gestoppten Coordinator ab.

**Verfahren** Belegt · [test_remove_entry_clears_owned_stores](../../tests/ha/test_documented_contracts.py#L226) prüft beide Pfade. Beide Speicher vor Reload und Entfernung befüllen, zweite Eintrags-ID als Fremddaten-Gegenprobe verwenden und HA-Konfigurationseintrag regulär entfernen.

**Erwartung** Reload erhält die Daten. Nach Entfernen fehlen der Laufzeit- und Lernprofilschlüssel der entfernten ID, und zweite ID oder wartende Schreibvorgänge verändern das Ergebnis nicht.

**Betroffene Regeln** [BM-ANL-029](#bm-anl-029)

<a id="gap-0007"></a>
#### GAP-0007 · Abgrenzung weiterer Daten beim Entfernen

[Quelle](offene-punkte.md#gap-0007)

**Priorität** P1

**Art** belegt

**Bezug** BM-ANL-029 BM-BET-025 BM-BET-026 BM-BET-034 BM-BET-129

**Quelle** [Sicherheitsrichtlinie](../../SECURITY.md#user-best-practices) · [Entfernen eines Eintrags](01-anlage.md#entfernen-eines-eintrags)

**Auswirkung** Die frühere allgemeine Deinstallationsaussage unterschied nicht zwischen HA-Eintrag, Konto und eigenständiger Datei. Wer nur den Integrationscode deinstalliert, kann von der Bereinigung des Eintrags nicht ausgehen.

**Verfahren** Belegt · [Ablagen nach Eigentümer](01-anlage.md#entfernen-eines-eintrags) und Sicherheitsrichtlinie vergleichen. TEST-03205 entfernt den zuvor entladenen Eintrag mit und ohne verbliebene Referenz auf den gestoppten Coordinator. Die zweite ID dient als Kontrolle. TEST-03204 prüft die ursprüngliche Frist beim Wiederherstellen des Downloadregisters.

**Erwartung** Jede Ablage hat eine begründete Lösch- oder Aufbewahrungsregel für Entfernen, Reload und Ablauf. Fälle außerhalb des Vertrags der zwei historischen Speicher sind ausdrücklich zugeordnet.

**Betroffene Regeln** [BM-ANL-029](#bm-anl-029), [BM-BET-025](#bm-bet-025), [BM-BET-026](#bm-bet-026), [BM-BET-034](#bm-bet-034), [BM-BET-129](#bm-bet-129)

**Prüffälle** TEST-03204 · [test_private_download_keeps_original_expiry_after_restore](../../tests/ha/test_documented_contracts.py#L166), TEST-03205 · [test_remove_entry_clears_owned_stores](../../tests/ha/test_documented_contracts.py#L226)

<a id="gap-0008"></a>
#### GAP-0008 · Bedingte SOC-Genauigkeit am Standort

[Quelle](offene-punkte.md#gap-0008)

**Priorität** P2

**Art** extern

**Bezug** BM-BET-141 BM-BET-127 BM-ENER-061 BM-SIG-026

**Quelle** [Hauptprognose und Auswertung](../F-SOC-OUTLOOK.md#hauptprognose-und-auswertung)

**Auswirkung** Funktionierende Anzeige und simulierte Replays belegen keine saisonal gültige Prognosegüte für eine Anlage.

**Verfahren** Extern · Bereits veröffentlichte Prognosen für 1, 6, 12 und 24 Stunden gegen reale spätere SOC-Beobachtungen vergleichen und stabile Phasen sowie Übergänge getrennt auswerten.

**Erwartung** Abdeckung und Fehler je Horizont sind sichtbar. Fehlende Beobachtungen bleiben unbekannt. Die Auswertung begründet keine Schaltfreigabe.

**Betroffene Regeln** [BM-BET-127](#bm-bet-127), [BM-BET-141](#bm-bet-141), [BM-ENER-061](#bm-ener-061), [BM-SIG-026](#bm-sig-026)

<a id="gap-0009"></a>
#### GAP-0009 · Identischer SOC-Verlauf in Sensor, Anzeige und Bedienhilfe

[Quelle](offene-punkte.md#gap-0009)

**Priorität** P2

**Art** belegt

**Bezug** BM-BET-141 BM-ENER-062

**Quelle** [Hauptanzeige](06-betrieb.md#bm-bet-141)

**Auswirkung** Eine synthetische, vom HA-Sensor veröffentlichte Referenz verbindet Planer und Browser. Die Probe begrenzt die Laufzeit nach erfolgreicher Qualifikation. Sie umfasst die zugängliche Beschreibung des Diagramms und die Tastaturbedienung. Eine Standortmessung oder ein Durchlauf mit einem Screenreader steht damit nicht fest.

**Verfahren** Belegt · TEST-03261 bestätigt eine erste Teilstunde von 45 Minuten, einen Gültigkeitsendpunkt nach 60 Minuten und den Widerruf ohne Neuplanung. TEST-03259 liest dieselben beiden [Sensorstände](../../tests/fixtures/soc-partial-snapshot.json) per Maus und Tastatur aus und vergleicht Kurve, Gültigkeitsende, Fokus und zugängliche Beschreibung vor und nach dem Widerruf.

**Erwartung** Stundenwert, Endpunkt, abgelesene Werte und zugängliche Beschreibung folgen derselben gültigen Kurve. Widerruf entfernt alle betroffenen Werte im selben Veröffentlichungsstand.

**Betroffene Regeln** [BM-BET-141](#bm-bet-141), [BM-ENER-062](#bm-ener-062)

**Prüffälle** TEST-03259 · [the published partial-hour SOC stays consistent across inputs until supply is revoked](../../tests/browser/review-regressions.spec.mjs#L115), TEST-03261 · [test_partial_hour_soc_sensor_snapshot_reverts_on_supply_loss](../../tests/ha/test_psu_forecast_display.py#L648)

<a id="gap-0010"></a>
#### GAP-0010 · Passiver Betrieb nach Installation über reale Fenster

[Quelle](offene-punkte.md#gap-0010)

**Priorität** P2

**Art** extern

**Bezug** BM-BET-120 BM-BET-126 BM-BET-128 BM-BET-129 BM-PRESENCE-08

**Quelle** [F-080 D](../F-080.md#d--spezifikation-für-die-abnahme-und-inbetriebnahme)

**Auswirkung** Kontrollierte Softwareprüfungen reichen für die Beobachtung einer eingerichteten Anlage nach Update nicht aus.

**Verfahren** Extern · Nach regulärer Installation ausschließlich lesende Beobachtungen nach 24, 72 und 168 realen Stunden protokollieren. Keine Schutz-, Ausfall- oder Kalibrierungsvorgänge auslösen.

**Erwartung** Version, Start, Archiv und Qualitätsfenster sind zeitlich zugeordnet. Manuelle Urlaubswahl und vorhandene Versorgung bleiben entsprechend ihrer eigenen Nachweise bewertet.

**Betroffene Regeln** [BM-BET-120](#bm-bet-120), [BM-BET-126](#bm-bet-126), [BM-BET-128](#bm-bet-128), [BM-BET-129](#bm-bet-129), [BM-PRESENCE-08](#bm-presence-08)

<a id="gap-0011"></a>
#### GAP-0011 · Unabhängige Freigabe des Installationsstands

[Quelle](offene-punkte.md#gap-0011)

**Priorität** P1

**Art** extern

**Bezug** BM-ANL-001 · ADR-096 ADR-097 ADR-098

**Quelle** [F-080 D](../F-080.md#d--spezifikation-für-die-abnahme-und-inbetriebnahme)

**Auswirkung** Lokale Logs belegen weder ein veröffentlichtes HACS-Artefakt noch den zugehörigen GitHub-Qualitätslauf.

**Verfahren** Extern · Vor Veröffentlichung unabhängige Abnahme, GitHub-Workflow, Paket und Tag demselben Commit zuordnen und die verifizierte Sicherung beim Einrichter separat festhalten.

**Erwartung** Release- und Standortabnahme sind dem richtigen Stand zugeordnet. Ohne vollständige Freigaben bleibt der Installationsnachweis offen.

**Betroffene Regeln** [BM-ANL-001](#bm-anl-001)

**Entscheidungen** [ADR-096](#adr-096), [ADR-097](#adr-097), [ADR-098](#adr-098)

<a id="gap-0012"></a>
#### GAP-0012 · Ältere Beschreibung des Exportpfads

[Quelle](offene-punkte.md#gap-0012)

**Priorität** P2

**Art** belegt

**Bezug** BM-BET-023 BM-BET-025 BM-BET-081 BM-BET-089 BM-BET-090

**Quelle** [SECURITY](../../SECURITY.md#security-relevant-design) · [F-079](../F-079.md)

**Auswirkung** Die Richtlinie unterscheidet den privaten Dateiexport, befristete Kontodownloads und vorhandene öffentliche Altdateien. Exportierte Kopien haben eine eigene Lebensdauer.

**Verfahren** Belegt · [Bedienhinweis](../../README.md#debug-export) und Sicherheitsrichtlinie mit beiden Diensten abgleichen. TEST-01846 prüft die Pfadgrenze, TEST-01842 und TEST-01849 die Standardziele, TEST-01831 den Aufruf ohne Konto. TEST-01835 und TEST-03247 belegen Kontobindung und ursprüngliche Frist. Die Richtlinie nennt den privaten Meldeweg.

**Erwartung** Pfadgrenze, kontogebundener Abruf, Originalfrist und private Meldung von Sicherheitsproblemen sind widerspruchsfrei dokumentiert.

**Betroffene Regeln** [BM-BET-023](#bm-bet-023), [BM-BET-025](#bm-bet-025), [BM-BET-081](#bm-bet-081), [BM-BET-089](#bm-bet-089), [BM-BET-090](#bm-bet-090)

**Prüffälle** TEST-01831 · [test_anonymous_download_stays_private_and_never_touches_legacy_tree](../../tests/ha/test_export_services.py#L300), TEST-01835 · [test_download_bound_to_creator_and_independent_expiry](../../tests/ha/test_export_services.py#L347), TEST-01842 · [test_export_learned_writes_json_snapshot](../../tests/ha/test_export_services.py#L270), TEST-01846 · [test_export_rejects_unsafe_paths](../../tests/ha/test_export_services.py#L203), TEST-01849 · [test_export_writes_into_subdirectory](../../tests/ha/test_export_services.py#L85), TEST-03247 · [test_private_download_denies_expired_ha_access_token](../../tests/ha/test_download_session.py#L67)

<a id="gap-0013"></a>
#### GAP-0013 · Zähl- und Zeitgrenzen für schreibfähiges Betriebsarchiv

[Quelle](offene-punkte.md#gap-0013)

**Priorität** P1

**Art** belegt

**Bezug** BM-BET-042 BM-BET-043 BM-BET-044 BM-BET-045 BM-BET-046 BM-BET-047 BM-BET-137 BM-BET-140

**Quelle** [Aufbewahrung](06-betrieb.md#tagesbericht-aufbewahrung-und-wiederherstellung) · [F-080 A](../F-080.md#a--vollständigkeit-des-gespeicherten-archivs)

**Auswirkung** Die Konstanten, die Anwendung der Budgets und der unveränderte Speicherlauf sind getrennt geprüft. Die Probe belegt weder gleichzeitige Maximallast noch physischen Datenträgerverbrauch.

**Verfahren** Belegt · [Messgrenzen](nachweise.md#messgrenzen-des-betriebsarchivs) am Code prüfen. TEST-03245 kontrolliert die Produktivwerte, TEST-03246 die Transaktion an der 64-MiB-Grenze und TEST-03244 die Sequenzlücke nach Speichern und Wiederladen.

**Erwartung** Jeder Grenzwert ist mit Einheit und Messgrenze aufgelöst. Die Inspektion bleibt vom Ausführungsbeleg einer verkleinerten Probe unterscheidbar.

**Betroffene Regeln** [BM-BET-042](#bm-bet-042), [BM-BET-043](#bm-bet-043), [BM-BET-044](#bm-bet-044), [BM-BET-045](#bm-bet-045), [BM-BET-046](#bm-bet-046), [BM-BET-047](#bm-bet-047), [BM-BET-137](#bm-bet-137), [BM-BET-140](#bm-bet-140)

**Prüffälle** TEST-03244 · [test_archive_roundtrip_evicts_disordered_old_event_and_preserves_gap](../../tests/ha/test_archive_contract.py#L50), TEST-03245 · [test_production_archive_budgets](../../tests/ha/test_archive_contract.py#L18), TEST-03246 · [test_transaction_accepts_exact_disk_limit_but_refuses_one_byte_more](../../tests/ha/test_archive_contract.py#L28)

<a id="gap-0014"></a>
#### GAP-0014 · Quellensuche der Gerätekarte bei großer Registry

[Quelle](offene-punkte.md#gap-0014)

**Priorität** P2

**Art** belegt

**Bezug** BM-BET-142 BM-BET-143 BM-BET-144

**Quelle** [F-080-Nachtrag zur Planquellensuche](../F-080.md#nachtrag-c--gezielte-planquellensuche-der-gerätekarte)

**Auswirkung** Tests der Antwortgeneration und Diagnosesichtbarkeit allein lassen die Kosten einer Fremdpublikation offen.

**Verfahren** Belegt · TEST-00048 prüft den geöffneten Verlauf. TEST-01067 und TEST-01071 zählen bei neuen Zustandsobjekten Zugriffe und Renderings. TEST-00050, TEST-00052 und TEST-00053 spielen spätere Quellen und Widerruf durch.

**Erwartung** Die im Kapitel vereinbarte Grenze gilt bei stabiler Zuordnung. Ohne Registry belegt die Gegenprobe nur den sichtbaren Zustand und die ausbleibende Neudarstellung.

**Betroffene Regeln** [BM-BET-142](#bm-bet-142), [BM-BET-143](#bm-bet-143), [BM-BET-144](#bm-bet-144)

**Prüffälle** TEST-00048 · [100 unrelated HA updates leave an open history intact with 5000 other entities](../../tests/browser/publications.spec.mjs#L4), TEST-00050 · [an appliance discovers a late-placeholder plan with the same registry in ${language}](../../tests/browser/quality.spec.mjs#L834), TEST-00052 · [an appliance discovers a late-unregistered plan with mixed registry entries in ${language}](../../tests/browser/quality.spec.mjs#L828), TEST-00053 · [an appliance discovers a late-unregistered plan with the same registry in ${language}](../../tests/browser/quality.spec.mjs#L822), TEST-01067 · [a device-backed registry avoids full scans on unrelated updates](../../tests/frontend/appliances-card.test.mjs#L581), TEST-01071 · [an assigned registry ignores immutable unrelated updates and picks up a newly registered plan](../../tests/frontend/appliances-card.test.mjs#L386)

<a id="gap-0015"></a>
#### GAP-0015 · Unabhängige Messrollen und später Ersatzplan

[Quelle](offene-punkte.md#gap-0015)

**Priorität** P1

**Art** belegt

**Bezug** BM-ENER-030 BM-ENER-350 BM-ENER-354 BM-ENER-355 BM-BET-131 BM-BET-133

**Quelle** [Nachträge zu Einzelsteuerung und Messrollen](zuordnung.md#f-080-nachträge-im-einzelnen)

**Auswirkung** Das Einzelreview trennte die ursprüngliche SOC-Probe von einem Spannungseinbruch nach bestätigter Sperre und die Datenprüfung der Diagnose von der zugänglichen Darstellung. Aktorwirkung am Standort und Sprachausgabe eines konkreten Hilfsprogramms bleiben separate Beobachtungen.

**Verfahren** Belegt · TEST-01362 kontrolliert 14 Varianten der Ersatzfrist und bei offener Quittung die rechtzeitige Vormerkung. TEST-01367 prüft 48,95 V erst nach der Sperre mit unverändertem SOC. TEST-02459, TEST-02469 und TEST-02475 unterscheiden konkurrierende und zulässige Messrollen. TEST-00055 und TEST-00056 prüfen die erste Entwertung, TEST-03249 Warnung, Fokus und zugängliche Beschreibung bei Fremdzuordnung.

**Erwartung** Jede als vollständig markierte Verpflichtung ist bis zur konkreten Assertion rückverfolgbar. Ungeklärte Teilbelege bleiben einzeln kenntlich.

**Betroffene Regeln** [BM-BET-131](#bm-bet-131), [BM-BET-133](#bm-bet-133), [BM-ENER-030](#bm-ener-030), [BM-ENER-350](#bm-ener-350), [BM-ENER-354](#bm-ener-354), [BM-ENER-355](#bm-ener-355)

**Prüffälle** TEST-00055 · [an appliance waits for fresh advice when planning vetoes first](../../tests/browser/quality.spec.mjs#L697), TEST-00056 · [an appliance waits for fresh advice when quality vetoes first](../../tests/browser/quality.spec.mjs#L703), TEST-01362 · [test_confirmed_handover_reduction_keeps_new_expiry](../../tests/ha/test_authority_limits.py#L518), TEST-01367 · [test_live_voltage_protection_blocks_queued_source_removal](../../tests/ha/test_authority_limits.py#L327), TEST-02459 · [test_ac_setpoint_alias_does_not_disqualify_the_separate_grid_meter](../../tests/ha/test_operating_quality.py#L344), TEST-02469 · [test_psu_output_is_not_site_grid_evidence](../../tests/ha/test_operating_quality.py#L372), TEST-02475 · [test_single_feed_site_and_converter_port_can_share_its_meter](../../tests/ha/test_operating_quality.py#L394), TEST-03249 · [a linked foreign diagnosis leaves only the last known plan in both languages](../../tests/browser/quality.spec.mjs#L481)

<a id="gap-0016"></a>
#### GAP-0016 · Rekonstruierter Fachstatus der Installationsregel

[Quelle](offene-punkte.md#gap-0016)

**Priorität** P3

**Art** offen

**Bezug** BM-ANL-001

**Quelle** [Installationsziel](01-anlage.md#bm-anl-001)

**Auswirkung** Der Fachstatus I beschreibt eine rekonstruierte Regel. Der Nachweis einer Installation würde die Betreiberentscheidung allein nicht ersetzen.

**Verfahren** Offen · Verantwortliche fachliche Bestätigung des zugesagten Installationsziels an einem kompatiblen HA-Stand nachvollziehbar protokollieren.

**Erwartung** Quelle, Geltungsbereich und tatsächlich erteilter Fachstatus sind gemeinsam belegt.

**Betroffene Regeln** [BM-ANL-001](#bm-anl-001)

<a id="gap-0017"></a>
#### GAP-0017 · Abgelaufene HA-Sitzung beim Download

[Quelle](offene-punkte.md#gap-0017)

**Priorität** P1

**Art** belegt

**Bezug** BM-BET-090

**Quelle** [Angemeldeter Browserdownload](06-betrieb.md#bm-bet-090)

**Auswirkung** Der Ablauf des HA-Zugriffstokens betrifft die Authentifizierung einer neu geöffneten Verbindung. Eine bereits geöffnete Verbindung und die automatische Erneuerung im Browser wurden damit nicht geprüft.

**Verfahren** Belegt · TEST-03247 registriert und liest mit einem aktiven Konto einen Export. Bei unverändertem Download scheitert die erneute WebSocket-Anmeldung mit abgelaufenem HA-Zugriffstoken. Ein neues Token desselben Kontos erlaubt den Abruf mit identischem Inhalt und ursprünglicher Frist.

**Erwartung** Der Abruf mit der abgelaufenen Sitzung liefert keinen Downloadinhalt. Das aktive Konto kann denselben unveränderten Download mit einer gültigen Sitzung bis zum ursprünglichen Ablauf abrufen.

**Betroffene Regeln** [BM-BET-090](#bm-bet-090)

**Prüffälle** TEST-03247 · [test_private_download_denies_expired_ha_access_token](../../tests/ha/test_download_session.py#L67)

<a id="gap-0018"></a>
#### GAP-0018 · Umfang bekannter Marktpreise

[Quelle](offene-punkte.md#gap-0018)

**Priorität** P2

**Art** belegt

**Bezug** BM-BET-006

**Quelle** [Quellenprüfung](../../custom_components/battery_manager/market.py) · [Marktbericht](../../frontend/reports.js)

**Auswirkung** Bis zur Korrektur verdeckte eine einzige Gesamtspanne die fehlende Stunde. Nach Ablauf gingen die historischen Grenzen verloren. Marktbericht und Quellenzeile verwenden jetzt dieselben geprüften Abschnitte.

**Verfahren** Belegt · TEST-03260 prüft beide Sensorpfade und die unveränderte Preisverwendung anhand der [gemeinsamen Referenz](../../tests/fixtures/market-coverage.json). TEST-03263 und TEST-03262 prüfen beide Berichte und die Sprachumschaltung. TEST-03264 prüft Altstände und fehlerhafte Felder. TEST-03265 und TEST-03266 prüfen die wiederholte Stunde anhand der UTC-Offsets. TEST-03267 und TEST-03268 prüfen Sekundenbruchteile und das Zeilenlimit.

**Erwartung** Quelle und tatsächlich bekannte Zeiträume bleiben unterscheidbar. Ein fehlender Zeitraum erscheint weder als bekannter Preis noch als durchgängig belegter Abschnitt.

**Betroffene Regeln** [BM-BET-006](#bm-bet-006)

**Prüffälle** TEST-03260 · [test_market_coverage_source_and_economic_fallback](../../tests/ha/test_market_adapter.py#L187), TEST-03262 · [forecast shows the same localized market gap and expiry in both reports](../../tests/browser/review-regressions.spec.mjs#L1313), TEST-03263 · [both market reports order price coverage and gaps in HA time and retain expired periods](../../tests/frontend/reports.test.mjs#L965), TEST-03264 · [invalid market coverage never falls back to legacy outer bounds](../../tests/frontend/reports.test.mjs#L1013), TEST-03265 · [market reports distinguish the repeated hour by offset and absolute order](../../tests/frontend/reports.test.mjs#L989), TEST-03266 · [test_market_coverage_across_repeated_hour](../../tests/ha/test_market_adapter.py#L262), TEST-03267 · [market reports preserve subsecond gaps down to a microsecond in HA time](../../tests/frontend/reports.test.mjs#L1034), TEST-03268 · [source report retains a late market diagnosis within the 100 row limit](../../tests/frontend/reports.test.mjs#L1060)

<a id="gap-0019"></a>
#### GAP-0019 · Netzlade-Messrollen und Bestätigungen am Standort

[Quelle](offene-punkte.md#gap-0019)

**Priorität** P1

**Art** manuell

**Bezug** BM-ANL-031 BM-ANL-032 BM-SIG-032 BM-ENER-358 BM-ENER-359 BM-ENER-365

**Quelle** [Netzladevertrag](../F-GRID-CHARGE.md#spezifikation-und-abnahme)

**Auswirkung** Die Gerätebindung, ihr Meldeverhalten und die ausschließliche Schalthoheit für die Ladesperre bestimmen die tatsächliche Schutzwirkung.

**Verfahren** Manuell · Vor der Übergabe den bisherigen konkurrierenden Regler außerhalb der Integration beenden und die alleinige Zuständigkeit für den Schalter prüfen. Vor der Freigabe am Standort Netzsaldo, AC-Ausgang, Batterieleistung, Vorzeichen, Einheiten, Meldungszeiten und Aktorquittungen mit der installierten Konfiguration abgleichen.

**Erwartung** Der Betreiber bestätigt die Übergabe erst nach dem Ende der bisherigen Regelung. Die Rückmeldungen unterscheiden freigegebene und gesperrte Pfade eindeutig und erfüllen die vorgesehenen Aktualitätsgrenzen. Ein abgeleiteter Summensensor meldet bei unvollständiger Datenbasis keinen scheinbar gültigen Saldo.

**Betroffene Regeln** [BM-ANL-031](#bm-anl-031), [BM-ANL-032](#bm-anl-032), [BM-ENER-358](#bm-ener-358), [BM-ENER-359](#bm-ener-359), [BM-ENER-365](#bm-ener-365), [BM-SIG-032](#bm-sig-032)
