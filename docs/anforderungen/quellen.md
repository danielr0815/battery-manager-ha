# Quellen, Bezugsstand und Rückverfolgbarkeit

**24-V-Zusatzverträge.** Die [freigegebene Quellenwahl](../F-DC24-LIVE-STABILITY.md) mit der [Präzisierung ab 0.77.9](../F-DC24-LIVE-STABILITY.md#plan-und-messwerte-je-zweig) begründet die Ergänzung in [Kapitel 04](04-energie.md#live-prüfung-der-24-v-quellenwahl). Die [Entwurfsunterlagen zur Stabilisierung](../DESIGN-DC24-LIVE-STABILITY.md) und zum [ESS-Ladepfad](../DESIGN-DC24-ESS-CHARGE-PATH.md) dokumentieren die Umsetzung.

**Fassung 1.13 für 0.88.0.** Sieben Betreiberbilder und eine lesende Standortprüfung der 0.87.0 motivieren die Präzisierungen zur [Seitenleiste](../F-PANEL.md#spezifikation-und-abnahme). Die [Betriebsprognose](../F-SOC-OUTLOOK.md) legt fest, welche gemessene geringe Restentladung für die bedingte Anzeige zählt und welche Leistungsintervalle zur gewählten Kurve gehören. Der Vorfall dient als Prüfgrundlage. Die nachgeschaltete Freigabe erfordert einen wiederholbaren Nachweis. Die projektspezifische [Entfernung des Eintrags](01-anlage.md#entfernen-eines-eintrags) führt bereits gebuchte Rückstellungen und zugehörige Besitznachweise weiter, falls HA den Eintrag trotz ausstehender Rückstellung entfernt. [Zuordnung](zuordnung.md#fassung-113-für-0880) · [Abnahme](abnahme.md#fassung-113-für-0880)

**Fassung 1.12 für 0.87.1.** Aus den Betreiberbefunden zur [Seitenleiste](../F-PANEL.md#spezifikation-und-abnahme) folgen Präzisierungen zur Messwertzuordnung, Zeitgenauigkeit, Bilanz und Geräteanzeige. Die optionale Erkennung abgeschalteter Haushaltsgeräte präzisiert den bestehenden Geräteabzug im AC-Verbrauchslernen. [Zuordnung](zuordnung.md#fassung-112-für-0871) · [Abnahme](abnahme.md#fassung-112-für-0871)

**Fassung 1.11 für 0.87.0.** Die [Bedienvorgaben für die Seitenleiste](../F-PANEL.md#spezifikation-und-abnahme) führen die Menüseite und den kompakten Karteneinstieg ein. Sie präzisieren den Zugriff auf Gerätequellen sowie die Geltung der früheren Kartenverträge in der Vollansicht. [Zuordnung](zuordnung.md#fassung-111-für-0870) · [Abnahme](abnahme.md#fassung-111-für-0870)

**Fassung 1.8 für 0.83.0.** Der [Betreiberauftrag zur gezielten Netzladung](../F-GRID-CHARGE.md#spezifikation-und-abnahme) begründet die neuen Fachregeln. [Zuordnung nach Fachkapitel](zuordnung.md#fassung-18-für-0830) · [Abnahme](abnahme.md#fassung-18-für-0830)

**Fassung 1.3 für 0.80.0.** Die Ergänzungen mit Stand 80 folgen der [Spezifikation und dem Design für 0.80.0](../F-080.md). Das [Prüfregister](pruefregister.md) führt die Fassungen zusammen. Die Prüfung der Software und die getrennten Standortnachweise stehen in der [Abnahme](abnahme.md).

**Fassung 1.2 vom 26. Dezember 2026.** Auf 0.78.0 (`ce49da4`) folgten die [73 Änderungen für 0.79.0](../F-079.md) und die [Anwesenheitsregeln](../F-PRESENCE.md). Der Stand 79 bezeichnet die damals neuen und ersetzten Verträge. Die Tabelle zum älteren Bezugsstand erklärt die übernommenen Kennzeichen R und L.

[Zur Gesamtspezifikation](README.md) · [Zur Zuordnung der Einzelregeln](zuordnung.md)

Die **[Zuordnung](zuordnung.md)** lässt sich in beide Richtungen lesen. Wer eine alte Regel wie `F-FEEDIN R9` oder `24V-04` kennt, findet darunter die heutigen Einzelanforderungen. Wer mit einer BM-ID beginnt, findet Quelle und Prüffall direkt in der Zeile des Fachkapitels. Dieselbe Bezeichnung „R1“ hat je Ursprungsdokument eine andere Bedeutung.

## Welcher Stand ist beschrieben?

| Ebene | Festgehaltener Stand | Verwendung |
|---|---|---|
| Veröffentlichung | `v0.70.0`, Commit `4bc96b1db52b9010b61a00be00e6eae490efe29c` | Allgemeiner Vergleichsstand für R. Statische oder gezielt getestete Nachweise beschränken sich auf die jeweils genannte Aussage. |
| 24-V-Quellenwahl | Eigener Bezugsstand für BM-ENER-327 bis BM-ENER-344 | Der [24-V-Quellenvertrag](../F-DC24-LIVE-STABILITY.md#anforderungen-und-abnahme) nennt 0.73.0 für die Stabilisierung BM-ENER-327 bis BM-ENER-336 und 0.74.0 für den ESS-Nachweis BM-ENER-337 bis BM-ENER-343. Den später dokumentierten [Wiederanlauf aus Parallelbetrieb](../F-DC24-LIVE-STABILITY.md#wiederanlauf-mit-zwei-bestätigten-quellen-bm-ener-344) ordnet er diesem eigenen Quellen- und Prüfabschnitt zu. |
| Lokale Weiterentwicklung | Arbeitsbaum zu Beginn der Redaktion am 28.11.2026, 10:32 MEZ, Manifestversion 0.71.0. SHA-256 des Eingangsmanifests über die 476 vorgefundenen Versions- und Arbeitsdateien: `88934976ef73c5de5be726ee48b7225e1929aafdc52673fe50669b9de421e075`. | Vergleichsstand für L. Er enthält insbesondere AC/SOC-Entkopplung, Sensorpflicht, geschaltete Geräteversorgung und zugehörige neue Regressionen. Das Manifest mit den Einzelprüfsummen liegt lokal unter `.codex-artifacts/srs/eingangsstand.json`. |
| Schutzverträge | [24-V-Quellenwechsel und Einspeise-Nullbefehl](../F-SAFE-TRANSITIONS.md), Stand 28.11.2026 | Fassung 1.1 enthält die drei ausdrücklich freigegebenen Betreiberentscheidungen. Frühere Teilpflichten, Umsetzung und Nachweis behalten ihre jeweiligen Stände. |
| Anlagenbeobachtung | Lokal gesicherte Originalpläne, Recorder-Auszüge und Ereignis-Replays vom 26./27.11.2026 | Grundlage der konkreten Gegenproben. Datenherkunft, Wiederholbarkeit und Aussagegrenzen stehen im [Abnahmekapitel](abnahme.md#aufgezeichnete-daten). |

Der unveränderte lokale Eingangsbaum ist als Git-Tree `ccde8ee1d3d67bba197ad3714bddafe1affd8ccd` gesichert. Im lokalen Zweig `codex/anforderungsspezifikation-1.0` liegt die Fassung 1.0 unmittelbar auf diesem Quellenstand. Dadurch verweisen die Testlinks beim Checkout auf dieselben Dateien und Zeilen wie im Review.

Die Vorfassung 1.0 ist im lokalen Commit `ffb8f9a` erhalten. Der Betreiber hat D1 bis D3 am 28.11.2026 im Anschluss an die Erläuterung der Varianten freigegeben. Die Standortprüfung für D2 gleicht die geladenen Entitätszuordnungen mit dem ETS-Projekt, eingehenden Telegrammen und aufgezeichneten Schaltzuständen ab. [Entscheidungsprotokoll und Standortprüfung](abnahme.md#knx-rückmeldung-am-standort)

Bei einem Widerspruch zählt eine ausdrücklich dokumentierte Nachfolgeentscheidung für ihren Geltungsbereich. Ein Versionsdatum allein ändert den Vertrag für eine andere Betriebsart nicht. Ein gegenteiliger Codepfad zeigt eine Umsetzungsabweichung. Gibt es nur einen Test oder beobachtbares Verhalten, bleibt die fachliche Validierung sichtbar offen. Ein neuer Schutzvorschlag erhält unabhängig vom bestehenden Normalverhalten einen eigenen Status.

## Beispiele für geklärte Abweichungen

| Fall | Ergebnis des Abgleichs |
|---|---|
| Frühere gewichtete Summe aus Import und Export | Die Zielrangfolge schützt die Versorgung und den Hausverbrauch vor optionaler Nutzung. Der ursprüngliche Zielkatalog wurde in diesem Punkt ersetzt. [Ursprüngliche Ziele](../REQUIREMENTS.md) · [Verbindliche Zielhierarchie](../STRATEGY-CURRENT.md) |
| Archivgröße | Der ältere Replay-Leitfaden nennt 50.000 Ereignisse und 32 MiB. Seit 0.54.0 gelten 100.000 Ereignisse und 64 MiB auf Disk, einschließlich Transaktionen. Innerhalb dieses Budgets stehen 48 MiB für aufbewahrte Blöcke zur Verfügung. Das logische Journal hat ein eigenes 256-MiB-Limit. [Vertrag](../F-OCTOBER-OPTIMIZATIONS.md) · [Aufbewahrungsanforderungen](06-betrieb.md#bm-bet-043) |
| Temporäre Speicherdiagnose | Das Release 0.57.3 entfernte Prozessmessung, Einmal-Tracing und das externe Erfassungsskript. Die Archiv-Schreibsperre beim Start gilt weiter. [Freigabehistorie](../../CHANGELOG.md) · [Archiv-Schreibsperre](06-betrieb.md#bm-bet-048) |
| Gemeinsamer AC-Messpfad | Die Formel für die schnelle AC-Restlast und die Sperre ohne Rückfall auf die alternative Bilanz bei unvollständiger direkter Zuordnung existierten bereits in 0.70.0. Lokal neu ist die Unabhängigkeit des 48-V-Batterienachweises von beiden AC-Ports. [AC-Bilanz](02-signale.md#bm-sig-011) · [Batterienachweis](02-signale.md#bm-sig-022) |
| Konfigurierbare benannte Verbrauchsprofile | Frei benannte Tagesprofile und saisonale Gewichtung sind als Entwurfsentscheidungen dokumentiert. Der beschriebene Bezugsstand nutzt die bestehenden Tagestypen, die gemessenen Lernstunden und deren Rückfallregeln. [Entwurfsquelle](../F-CONSUMPTION-PROFILES.md) · [Verbrauchslernen](03-planung.md#bm-plan-078) |

## Weitere Belegarten

Die Zuordnung enthält die `F-*.md`-Verträge, fachliche Hauptdokumente, den öffentlichen Aktionskatalog sowie die relevanten Vorgänger-IDs. Ergänzend wurden folgende Bestände nach ihrer Funktion betrachtet:

- Die [Projektwissensbasis](../project-knowledge/00-projekt-instruktionen-und-index.md) und der [Betriebsleitfaden](../BATTERY_MANAGER_GUIDE.md) erklären die Anlage. Historische Beispielwerte gelten ausschließlich für die jeweils untersuchte Anlage.
- [Untersuchungen](../investigations/README.md), Releaseberichte und Golden-Replays belegen Anlässe oder Szenarien. Die Anforderungen beziehen sich auf das wiederholbare Verhalten, nicht auf einen einzelnen beobachteten SOC oder Verbrauch.
- Die [Aufträge zum PV-Prognoseanbieter](../orders/balcony-solar-forecast-auftrag-2026-07-24.md) betreffen ein anderes Produkt. Der Battery Manager verantwortet die Verarbeitung der ihm gelieferten Prognose und den Umgang mit ihren Lücken.
- Das [Architekturdokument](../ARCHITECTURE.md), die internen Datenklassen und Klassenbezeichnungen dienen der Zuordnung zum Design. Für einen Prüffall ist die beobachtbare Systemwirkung maßgeblich.
- [Testmatrix](../TEST_MATRIX.md), [Testqualitätsregeln](../TEST_QUALITY_AUDIT.md) und die konkret benannten Tests tragen die Verifikation. Ein Treffer in einem Quelltext oder eine hohe Codeabdeckung ersetzt die Prüfung des speziellen Grenzfalls nicht.

Bei einer späteren Änderung wird zuerst die betroffene BM-ID gesucht. Die Fachentscheidung, ihr Abnahmekriterium und der Bezug zur Vorgängerregel werden gemeinsam angepasst. Ein eigener Implementierungsauftrag kann dann Design und Code auf diese ID beziehen.

## Quellen nach Fachkapitel

Die Tabelle ist der Einstieg je Abschnitt. Die Einzelzuordnung führt die zusätzlichen Quellen, alte Regel-IDs und jeweilige Rolle als Vertrag, Entwurf oder Beleg.

| Fachkapitel und Abschnitte | Rechts- und Quellengeltung |
|---|---|
| [Anlage](01-anlage.md) · Installation, Identität und Topologie | HACS, HA-Konfigurationsdialog und Aktorbesitz begrenzen den Eintrag. HACS-Erstinstallation ist eigener [offener Nachweis](offene-punkte.md#gap-0001). [README und Installation](../../README.md) · [Kaskadentopologie](../F-CASCADE-STORAGE.md) |
| [Anlage](01-anlage.md#ändern-prüfen-und-migrieren) · Ändern, prüfen, migrieren und entfernen | Der neue Dialog ändert einzelne Bindungen. Entfernen folgt dem historischen Vertrag für die zwei eintragsgebundenen Speicher. Aktueller Codepfad und weitere Datenbereiche werden separat geprüft. [PV-Neukonfiguration](../F-RECONFIGURE-PV.md) · [Datenlokalität](../REQUIREMENTS.md#appendix-deliberate-non-requirements--scope-boundaries) |
| [Signale](02-signale.md) · PV, Netzstatus und Signalbindung | Tagesdatum, Publikation, Rolle und Ausfall begründen getrennte Prüfungen. [Quantilbänder](../F-QUANTILE-BANDS.md) · [Ausführungsschutz](../F-EXECUTOR-GUARDS.md) |
| [Signale](02-signale.md#multiplus-und-ac-restlast) · AC-Restlast, 48-V-Lieferung und SOC-Wächter | Direkter AC-Nachweis, Akku-Nettoentladung, alternativer Standortbezug und Prognose gehören zu unterschiedlichen Messpfaden. [AC-Restlast](../F-LIVE-AC-DEMAND.md) · [SOC-Nachführung](../F-SOC-RECONCILIATION.md) · [Betriebsprognose](../F-SOC-OUTLOOK.md) |
| [Planung](03-planung.md) · Kalenderraster, Unsicherheit und Verbrauchslernen | Verbrauchsprofil, Datenreife und dynamischer Puffer folgen den dokumentierten Mess- und Lernbedingungen. Reale Stunden und kürzere Intervalle sind von der früheren Beschreibung der Ortsstunden zu unterscheiden. [Verbrauchsprognose](../CONSUMPTION_FORECAST.md) · [Profilkontinuität](../F-PROFILE-CONTINUITY.md) · [Teilintervalle](../F-SUBHOUR-ALLOCATION.md) |
| [Planung](03-planung.md#hausversorgung-und-reserveplanung) · Hausversorgung, Markt, Überschuss und Export | Hausdienst steht vor optionaler Buchung. Wirtschaftliche Ergebnisse benötigen den physischen Referenzvergleich. Früher Export hat einen eigenen Freigabeweg. [Zielhierarchie](../STRATEGY-CURRENT.md) · [Reserve](../F-YEAR-ROUND-RESERVE.md) · [Markt](../F-JOINT-MARKET.md) · [Lastreihenfolge](../F-LOAD-PRIORITY.md) · [Einspeisung](../F-FEEDIN.md) |
| [Planung](03-planung.md#aktualität-und-reproduzierbarkeit-ab-0800) · Planbefristung, Replay und 0.80.0 | Zeitliche und inhaltliche Aktualität gelten bis zum zugehörigen Auftrag. Rechenarbeit wird nur bei Ergebnisidentität verglichen. [Planzeit](../F-PLAN-TIMING.md) · [Replay](../PLAN-REPLAY.md) · [F-080-Nachträge](zuordnung.md#f-080-nachträge-im-einzelnen) |
| [Energie](04-energie.md#24-v-quellenwechsel) · 24-V-Quellenwahl, Schalthoheit und Nullbefehl | Die ausdrücklich freigegebenen Schutzentscheidungen gelten für die in ihnen genannte Automatik. Stabilisierung und ESS setzen ihre jeweilige Konfiguration voraus. [Schutzvertrag](../F-SAFE-TRANSITIONS.md) · [Stabilisierung](../F-DC24-LIVE-STABILITY.md) · [Koordinierte DC-Stützung](../F-COORDINATED-DC-SUPPORT.md) |
| [Energie](04-energie.md#versorgungsphysik-und-reserve) · Versorgungsphysik, AC-Freigabe, 48-V-Evidenz und Einspeisung | Physische Messgrenze und Aktorbesitz gelten auch nach Planwechsel oder Neustart. Die zeitweilige Betriebsprognose hat eigene, rein darstellende Evidenz. [DC-Topologie](../DC_TOPOLOGY.md) · [Binärer Inverter](../F-BINARY-INVERTER.md) · [Aktuelle Verträge](../CURRENT_CONTRACTS.md) · [F-080-Nachträge](zuordnung.md#f-080-nachträge-im-einzelnen) |
| [Verbraucher](05-verbraucher.md) · Verfügbarkeit, Rangfolge und Eingangsbesitz | Verfügbarkeit, Planbarkeit und Aktorfreigabe sind an verschiedene Rollen und Besitz gebunden. Die Mindestziele sind optional. [Laststeuerung](../LOAD_CONTROL.md) · [Hausrückladung und Speicherziele](../F-HOUSE-RECHARGE-STORAGE.md) |
| [Verbraucher](05-verbraucher.md#kaskadierte-lasten) · Kaskaden, Programme und Betriebsdiagnose | Geräte- oder Kaskadenvarianten haben eigene Quellen und elektrische Messgrenzen. Der separate Blueprint gilt nur bei eigener Installation. [Kaskaden](../F-CASCADE-STORAGE.md) · [Programme](../F-APPLIANCE-PROGRAMS.md) · [Telemetrie](../F-APPLIANCE-TELEMETRY.md) · [Blueprint](../F-FOSSIBOT-CHARGE-PAUSE.md) |
| [Betrieb](06-betrieb.md) · Oberfläche, Dienste und Datenschutz | Dashboard und Geräteansichten verwenden getrennte Rollen für Datenherkunft und Empfehlung. Neue Downloads sind kontogebunden und folgen F-079. Die Repository-Sicherheitsrichtlinie regelt unterstützte Versionen und vertrauliche Meldung. Der [Abgleich der Exportpfade](offene-punkte.md#gap-0012) ersetzt die frühere Beschreibung öffentlicher Dateien. [Karten](../F-DASHBOARD-DIAGNOSTICS.md) · [F-079](../F-079.md) · [Sicherheitsrichtlinie](../../SECURITY.md) |
| [Betrieb](06-betrieb.md#tagesbericht-aufbewahrung-und-wiederherstellung) · Archiv, Replay und gemessene Nutzung | Messlücken, Datentypen, Archivgrenzen und Energiezähler besitzen eigenständige Vertragsbedingungen. [Betriebsjournal](../F-OPERATION-HISTORY.md) · [Archivstart](../F-ARCHIVE-STARTUP.md) · [Realisierter Überschuss](../F-REALIZED-SURPLUS.md) · [F-080-Nachträge](zuordnung.md#f-080-nachträge-im-einzelnen) |
| [Betrieb](06-betrieb.md#anwesenheit-und-urlaubsprofil) · Anwesenheit, Urlaubsübergabe und Betriebsqualität | Passive Beobachtung, manuelle Wahl, Übergabe und Lernprofile sind getrennte Vorgänge. Das spätere Qualitätsfenster liefert keinen Aktorauftrag. [Anwesenheit](../F-PRESENCE.md) · [F-080 B/C](../F-080.md) |
| [Betrieb](06-betrieb.md#bedingte-soc-hauptanzeige) · Bedingte SOC-Hauptkurve | Die bedingte Linie ist eine veröffentlichte Erwartung. Sicherheitsplanung und Ausführung verwenden ihre eigenen Nachweise. Die 0,5-Prozentpunkte-Grenze aus 0.77.6 ist für die Wiederanrechnung seit 0.77.8 abgelöst. [Hauptprognose](../F-SOC-OUTLOOK.md#hauptprognose-und-auswertung) · [Aktuelle Rückkehrregel](../CURRENT_CONTRACTS.md#anlauf-und-rückkehr-nach-pv-ladung-ab-0778) |

## Mehrdeutige Kurzbezeichnungen D1 bis D3

Die Betreiberentscheidungen aus dem Schutzvertrag von November 2026 meinen die [gleichen Nachweise für beide 24-V-Richtungen und beide Automatikpfade, die Herkunft der Schaltbestätigung und die geordnete Null](abnahme.md#verbindliche-betreiberentscheidungen). Die gleichlautenden Kurzbezeichnungen im älteren [Anforderungskatalog](../REQUIREMENTS.md) meinen die parallele Prioritätsordnung von Lasten, das ursprüngliche Fossibot-Ladeverhalten und die damaligen Geräteverträge. Ein unqualifizierter Verweis auf D1, D2 oder D3 wird daher immer anhand der Quelldatei und seines Regelungsgegenstands aufgelöst. F-080 hält die neueren Schutzentscheidungen aufrecht. [Schutzvertrag](../F-SAFE-TRANSITIONS.md) · [F-080 A](../F-080.md#a--spezifikation-für-stabilität-und-leistung)

## Klärung der fachlichen Geltung

Am 27. Dezember 2026 waren zehn Regeln rekonstruiert und sieben vorgeschlagen. Die Spalte F im verlinkten Kapitel führt den aktuellen Status. Hier stehen die Entscheidungsgrundlagen und die Folgen einer weiter offenen Festlegung. Eine ausdrückliche Zustimmung gilt nur für den bezeichneten Umfang. Insbesondere gibt es keine dokumentierte Gesamtfreigabe der Fassung 1.1 über [D1 bis D3](abnahme.md#verbindliche-betreiberentscheidungen) hinaus.

### Rekonstruierte Regeln

Ein öffentlich beschriebener Bedienweg ist bei der Pflege der Anwendung zu berücksichtigen. Eine ältere Anleitung ist noch keine Bestätigung sämtlicher Details des rekonstruierten Fachvertrags.

| Regel | Grundlage und verbleibende Entscheidung | Folge für Abnahme und Wartung |
|---|---|---|
| [BM-ANL-001](01-anlage.md#bm-anl-001) | [Installationsanleitung](../../README.md#hacs-custom-repository) und [HACS-Metadaten](../../hacs.json) beschreiben den Bezug. Das dauerhafte Installationsziel ist als Zusage zu bestätigen. | [Fachstatus](offene-punkte.md#gap-0016) und [Installation eines konkreten Releases](offene-punkte.md#gap-0001) sind getrennte Entscheidungen. Versionsgrenzen stammen aus dem Bezugsstand. |
| [BM-ANL-002](01-anlage.md#bm-anl-002) | Die [öffentliche Anleitung](../../README.md#configuration) nennt ausdrücklich eine Instanz. Zu klären bleibt, ob die Beschränkung auf eine Anlage künftig Teil des verbindlichen Geltungsbereichs ist. | Bei Erweiterung um mehrere Anlagen müssen Besitz und Auswahl von Messstellen und Aktoren neu geprüft werden. |
| [BM-ANL-003](01-anlage.md#bm-anl-003) | [Konfiguration](../../README.md#configuration) und der [Einrichtungsdialog](../../custom_components/battery_manager/config_flow.py) beschreiben die Eingabefolge. Die unterstützte Grundkonfiguration bedarf der Bestätigung. | Ein erfolgreicher Dialog belegt die Einrichtung im geprüften Stand. Er garantiert keine zusätzlichen Importwege. |
| [BM-ANL-015](01-anlage.md#bm-anl-015) | [Dialogprüfung](../../custom_components/battery_manager/config_flow.py#L475) für vertauschte SOC-Grenzen. Der Fachentscheid betrifft die Reihenfolge. | Aus der Negativprobe folgt kein zusätzlicher Mindestabstand. |
| [BM-ANL-016](01-anlage.md#bm-anl-016) | [DC-Topologie](../DC_TOPOLOGY.md) und Dialog trennen Aktivieren und Rückkehr. Die Ablehnung einer Umkehrung ist als Bedienregel zu bestätigen. | Für gleiche Schwellen wird aus dem Umkehrfall keine zusätzliche Sperre abgeleitet. |
| [BM-ANL-017](01-anlage.md#bm-anl-017) | Die [Dialogvalidierung](../../custom_components/battery_manager/config_flow.py) ordnet die PV-Fenster. Zu entscheiden ist die dauerhafte Geltung für das Tagesmodell. | Kennzeichnet weder einen Liefervertrag des PV-Anbieters noch eine Zusage zur Prognosegüte. |
| [BM-ANL-020](01-anlage.md#bm-anl-020) | Die [Migration](../../custom_components/battery_manager/__init__.py#L620) unterscheidet explizite Einstellungen in Daten und Optionen. Die Grenze zum Auffüllen nur teilweise gepflegter Einträge ist zu bestätigen. | TEST-01603 und TEST-03253 unterscheiden Einzelvorgabe und vollständigen Satz. Eine fehlende Einzelangabe bedeutet keine Zustimmung zum Überschreiben des übrigen Satzes. |
| [BM-ANL-021](01-anlage.md#bm-anl-021) | [Historische Ableitung](../../custom_components/battery_manager/__init__.py#L631) für den Fall ohne absolute Schwellen. Die Erhaltung anlagenspezifischer Schaltpunkte ist zu bestätigen. | Ein allgemeiner Standardwert kann den bisherigen Schaltzeitpunkt verschieben. Die Rekonstruktion liefert keine neuen Grenzwerte. |
| [BM-ANL-022](01-anlage.md#bm-anl-022) | Der [Migrationspfad](../../custom_components/battery_manager/__init__.py#L587) erkennt jüngere Hauptversionen. Die Grenze des unterstützten Rückwegs ist festzulegen. | Die Zurückweisung belegt keine Konvertierung neuerer Daten und keine automatische Wiederherstellung. |
| [BM-BET-033](06-betrieb.md#bm-bet-033) | Der [frühere Datenschutzvertrag](../REQUIREMENTS.md#appendix-deliberate-non-requirements--scope-boundaries) benennt generische Geheimnisse. Der genaue [Feldumfang](../../custom_components/battery_manager/diagnostics.py#L34) und die Untereinträge sind gesondert zu bestätigen. | Die Redigierung macht Verbrauchsverläufe und Entitätsnamen nicht anonym. Diagnose vor jeder Weitergabe prüfen. |

### Vorgeschlagene Ergänzungen

Die [24-V-Entscheidungen](../F-SAFE-TRANSITIONS.md#freigegebene-betreiberentscheidungen-zu-24-v) und die [Wiederanlaufentscheidung](../F-SAFE-TRANSITIONS.md#freigegebene-betreiberentscheidung-zum-wiederanlauf) bleiben verbindlich. Die folgenden Punkte konkretisieren zusätzliche Fälle. Das Ausbleiben einer weitergehenden Freigabe hebt bestehende Schutzpflichten nicht auf.

| Regel | Abgrenzung der Entscheidung | Auswirkung |
|---|---|---|
| [BM-ENER-003](04-energie.md#bm-ener-003) | [24V-03](../F-SAFE-TRANSITIONS.md#24-v-quellenwechsel) konkretisiert die Neubewertung für alle genannten Zustandswechsel. D1 regelt insbesondere die Prüfung vor AUS. | Überholte Rückmeldungen dürfen nicht als allgemeines Startsignal interpretiert werden. Die gesamte Ereignisliste ist gesondert zu bestätigen. |
| [BM-ENER-304](04-energie.md#bm-ener-304) | 24V-04 ergänzt D2 um die Darstellung des offenen Schritts und seines Grunds. | Die Qualität der Rückmeldung und der Inhalt der Diagnose haben getrennte Prüfkriterien. |
| [BM-ENER-307](04-energie.md#bm-ener-307) | 24V-05 konkretisiert die Rückgabe aus der Bedienerhoheit und den Umgang mit früheren Aufträgen. | Die Entscheidung betrifft die Übernahme durch die Automatik nach der Rückgabe. Ein Bedienereingriff bleibt vorrangig. |
| [BM-ENER-312](04-energie.md#bm-ener-312) | [NULL-04](../F-SAFE-TRANSITIONS.md#einspeise-nullbefehl) fordert bei unbestätigter Null die Anzeige des Auslösers. D3 entscheidet über die neue Freigabe. | Die Diagnose ist unabhängig von der weiter geltenden Sperre abzunehmen. |
| [BM-ENER-313](04-energie.md#bm-ener-313) | NULL-04 präzisiert die Fortsetzung ohne neue Planung nach Ausfall und Wechsel des Sollwerthelfers. | Der Eignungsnachweis des richtigen Helfers ersetzt keine Entscheidung zur automatischen Fortsetzung. |
| [BM-ENER-314](04-energie.md#bm-ener-314) | NULL-05 ergänzt den Vorrang des Bedieners um die Sichtbarkeit älterer offener Aufträge. | Die Diagnose darf keine neue Schreibberechtigung begründen. |
| [BM-PLAN-074](03-planung.md#bm-plan-074) | [Zeitbezug der Planung](../F-PLAN-TIMING.md) und [Teilstundenentwurf](../F-SUBHOUR-ALLOCATION.md) tragen den Rechenvergleich. Der künftige Einsatz realer Eingangskurven als verbindliches Abnahmekriterium bleibt zu entscheiden. | TEST-00588 trennt Leistungs- von Energiegleichheit. Der [Standortvergleich](offene-punkte.md#gap-0004) bleibt eigenständig. |

Bei einer Entscheidung zuerst Datum, verantwortliche Rolle, genaue IDs, Geltungsbereich und Fundstelle in der [Abnahme](abnahme.md) festhalten. Danach nur die betroffenen F-Werte im Fachkapitel ändern. U und Testerfolg folgen ihren eigenen Nachweisen. Bei Ablehnung die [Regeln für Nachfolger und reservierte IDs](pflege.md#identitäten-und-geltung) beachten.
