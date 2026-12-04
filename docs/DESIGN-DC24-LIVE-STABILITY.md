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

Für den Wiederanlauf nach BM-ENER-344 unterscheidet der Executor den
physisch belegten Parallelbetrieb vom fehlenden Kanalnachweis. Ein
veröffentlichter und noch gültiger 24-V-Netzauftrag kann die bestehende
Umschaltfolge zum Netzteil abschließen. Die Prüfung umfasst die aktuelle
Planrevision, den Besitz der Aktoren, den Netzzustand, die Invertersperre
und die offenen Aufträge. Der Executor prüft die Freigabe am letzten
möglichen Zeitpunkt vor Wandler-AUS, auch nach einer dauerhaften Buchung.
Bei Widerruf bleibt die weitere Entscheidung der aktuellen Schutzauswertung
oder dem nächsten gültigen Plan überlassen. Die allgemeine Wiederherstellung
darf aus dem anfänglichen Netzteil-EIN keine erneute Freigabe ableiten.
Ein früher bestätigter Versorgungspfad behält seine bestehenden Regeln.
Der Wiederanlauf verwendet die bestehenden Bestätigungen, Überlappungszeit
und Speicherung des exklusiven Quellenzustands. HA-Tests prüfen die
Befehlsfolge und verspätete Rückmeldungen über den koordinierten Executor.

Die Folge zur koordinierten Netzübernahme beobachtet den Limitwert und die
optionale Inverter-Sperrrückmeldung bis zum Versand des Wandler-AUS. Eine
Unterbrechung entwertet den laufenden Versuch anhand der gemeldeten Werte,
auch wenn die Sperre bei der Schlussprüfung wieder anliegt. Die Herkunft
des Versorgungspfads wird vor den Schutz- und Planentscheidungen festgehalten.
Bei unbekannter Herkunft können die Wiederherstellung und Netzwiederkehr
das bereits eingeschaltete Netzteil nur mit fortbestehendem Schutzgrund als
alleinige Quelle übernehmen. Eine neue Planfreigabe nutzt die normale
Auswertung mit vollständiger Überlappung und wiederholt die Aktornachweise.

Wird eine dauerhafte AUS-Buchung vor dem Versand widerrufen, bestätigt der
Runtime-Speicher unmittelbar einen atomaren Schreibvorgang ohne diesen
Auftragskontext. Die Bestätigung für die Buchung und deren Stornierung wird
jeweils pro Schreibvorgang ermittelt. Aufträge mit möglichem Versand bleiben
offen. HA-Tests decken Unterbrechungen während der Wartezeit und während der
Buchung ab und laden einen neuen Coordinator aus dem geschriebenen Store.

Die Versandgrenze vergleicht den letzten berücksichtigten qualifizierten
Inverterzustand mit dem aktuellen HA-Zustandsobjekt. Eine neue, noch nicht
verarbeitete Meldung ist so bereits vor Ausführung des Listeners sichtbar.
Nach der Buchung prüft dieselbe Versandgrenze die aktuellen Besitzregeln
erneut. Die gemeinsame 24-V-Umschaltfolge übergibt einen gebuchten
AUS-Auftrag direkt an den nativen `turn_off`-Dienst der Aktordomäne. Das
schließt die Wartezeit des allgemeinen Home-Assistant-Weiterleiters aus.
Ab der Übergabe an den nativen Dienst bleibt der Auftrag bis zur
qualifizierten Aktorrückmeldung offen.
Bei Abbruch während der Buchung wartet der Store auf den Abschluss des
bereits begonnenen Schreibens, bevor die Schaltfolge dessen Kontext
storniert. Der Unload wartet auf diese Bereinigung und schreibt erst danach
den abschließenden Stand.

HA-Vertragstests prüfen das Zusammenspiel mit Quellenhoheit, bestätigter
Rückmeldung und Schutz. Der Gegenlauf vom 1. Dezember soll dieselbe
produktiv genutzte Entscheidungslogik an den archivierten
Messfenstern auswerten. Historische Gegenläufe bleiben offene
Energiebilanz-Szenarien ohne Aussage über alternativ gemessenen SOC.
