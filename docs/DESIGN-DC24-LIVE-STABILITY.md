# Design für die stabile 24-V-Quellenwahl

Grundlage sind [BM-ENER-327 bis 336](F-DC24-LIVE-STABILITY.md) und die
[KNX-Umschaltfolge](DESIGN-24V-FEEDBACK.md). Die neue Entscheidung liegt
vor der bestehenden Aktorfolge im koordinierten Betrieb. Der Schutzpfad
für Netzausfall, Netzrückkehr und niedrigen SOC wird zuerst ausgewertet.

Die Einrichtung ordnet vier Werte zu. Das sind PV- und Batterie-Leistung,
ein ausdrücklich als Obergrenze für Netzladung geeignetes Netzbezugssignal
und die nachgewiesene obere Grenze der Wandleraufnahme in Watt. Die
Kombination gilt als ausdrückliche Einrichtung. Eine unvollständige
Zuordnung erhält das Verhalten des Altbestands. Eine später ausgefallene
Entität sperrt die betreffende Optimierungsfreigabe. Leistung wird in Watt
normalisiert. Herkunft, Messfrische und zusammenhängende Evidenz werden
bei HA-Publikationen verarbeitet. Die Entladefreigabe verwendet direkt
die Batterieleistung. Die PV-Freigabe zieht positive Netzaufnahme und die
konservative Wandlerobergrenze ab. Der Adapter wertet die Wandlerlast
während der Überlappung mangels separatem Nachweis weiterhin mit der vollen
Obergrenze. Ein qualifizierter Netzsensor ist eine Betreiberzuordnung
und wird nicht automatisch aus einem saldierenden Energiemapping gewählt.

Ein isolierter Entscheidungszustand merkt je Richtung den Beginn
ununterbrochener Evidenz und den abgeschlossenen Quellenzustand mit
ursprünglichem Bestätigungszeitpunkt. Der Runtime-Speicher sichert
Bestätigungszeit und Bindungen, keine unvollendeten Messfenster.
Prüfungen verwenden die zur Planrevision gehörende Reserveentscheidung.
Bei Marktplanung wird das geänderte 24-V-Ziel aus dem Vergleich des
ersten akzeptierten Schritts mit dem 24-V-Referenzschritt übernommen.
Der gemeinsame Marktstatus beider Spannungsbereiche erteilt keine
24-V-spezifische Freigabe. Alte Aufzeichnungen haben hier keinen Nachweis.
Ein freigegebener Vorgang kann die Vorprüfung während erwarteter
Überlappung wiederverwenden. Vor AUS werden Daten, Plan und Richtung
erneut geprüft. Zurückgehaltene Transfers werden über reguläre
Neuplanung neu beurteilt. Die Inverterfreigabe berücksichtigt den
tatsächlich beibehaltenen Versorgungspfad.

Der Entscheidungszustand ist separat mit virtueller Zeit prüfbar.
HA-Vertragstests prüfen das Zusammenspiel mit Quellenhoheit, bestätigter
Rückmeldung und Schutz. Der Gegenlauf vom 1. Dezember soll dieselbe
produktiv genutzte Entscheidungslogik an den archivierten
Messfenstern auswerten. Historische Gegenläufe bleiben offene
Energiebilanz-Szenarien ohne Aussage über alternativ gemessenen SOC.
