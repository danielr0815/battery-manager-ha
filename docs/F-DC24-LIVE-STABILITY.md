# Stabile automatische 24-V-Quellenwahl mit Live-Messwerten

Vom Betreiber fachlich freigegeben. Geltungsbereich ist die aktive koordinierte
Reserveautomatik mit schaltbarem 24-V-Netzteil und DC/DC-Wandler. Die
Anforderungen ergänzen die bestehende [Umschaltfolge](F-SAFE-TRANSITIONS.md#24-v-quellenwechsel)
und die [wirtschaftlichen Planungsphasen](F-DC-SOURCE-STABILITY.md). Der
Anlass sind vier Wechsel am 1. Dezember 2026 bei wechselnden PV-Prognosen.
Das Ziel ist eine stabile Versorgung mit weniger kurzlebigen Umschaltungen.

## Fachliche Bezugsgrößen

- **PV-Leistung** ist die gemessene Leistung der zugeordneten PV-Erzeugung
  an einer eindeutigen Bilanzgrenze. In der untersuchten Anlage ist es die
  AC-seitige Solarleistung `sensor.solar_ac_power`. PV-DC und derselbe
  PV-Ertrag hinter dem Wechselrichter werden nur einmal bilanziert.
- **Batterieleistung** ist der Nettowert an den Batterieklemmen. Positive
  Werte bedeuten Laden. Für einen Wechsel zum Wandler wird bei aktivem
  Netzteil der obere Nachweiswert der zusätzlichen DC/DC-Eingangsleistung
  vom gemessenen Ladeüberschuss abgezogen. Netznachladung darf dabei
  kein PV-Signal ersetzen oder eine PV-Freigabe begründen. Liegt kein
  quellgetrennter Nachweis vor, darf der gesamte zeitgleiche positive
  Netzbezug als obere Schranke für mögliche Netznachladung abgezogen
  werden, wenn Bilanzgrenze und mögliche Gegenflüsse dafür qualifiziert
  sind. Ein saldierter Zähler genügt bei möglichen verdeckten Gegenflüssen
  nicht. Ohne einen dieser Nachweise bleibt die PV-Freigabe offen.
- Das Messfenster ist im Entwurf **5 Minuten**, das Höchstalter eines
  Werts **60 Sekunden**. Es zählen qualifizierte Meldungen am
  Auswertungszeitpunkt und über die gesamte Fensterdauer. Messlücken,
  Wechsel der Messquelle oder ein unerwarteter Wechsel der tatsächlichen
  Versorgung unterbrechen die zusammenhängende Evidenz. Null ist ein
  gültiger Messwert.
- Die Mindestlaufzeit ist im Entwurf **30 Minuten je Quelle**. Sie beginnt
  mit dem nachgewiesenen Abschluss der Umschaltfolge. Die Werte sind
  Abnahmeparameter für den Replay, keine freigegebenen Anlagenparameter.

## Anforderungen und Abnahme

### Wiederanlauf mit zwei bestätigten Quellen (BM-ENER-344)

Melden 24-V-Netzteil und DC/DC-Wandler beide belastbar EIN und ist kein
früherer eindeutiger Versorgungspfad bekannt, muss die koordinierte Automatik
einen gültigen Netzversorgungsplan ausführen können. Der aktuelle Plan muss
die 24-V-Netzversorgung ausdrücklich anfordern. Bei verfügbarem Netz,
bestätigter Invertersperre und verifizierter Umschaltung darf der Wandler
nach einer vollständigen, neu begonnenen Überlappung ausgeschaltet werden.
Eine exklusive Netzversorgung beginnt mit dem bestätigten Wandler-AUS.

Zur Abnahme gehören der Neustart im Parallelbetrieb, wiederholte Auswertung
und die verspätete Rückmeldung. Fehlende, alte oder widersprüchliche
Aktornachweise, ungeklärte gegenläufige Aufträge, manuelle Schalthoheit
und ein während der Wartezeit widerrufener Plan müssen das Abschalten durch
diesen Wiederanlauf verhindern. Die vorhandenen Schutzfolgen und die
Wiederherstellung eines bekannten früheren Versorgungspfads haben Vorrang.
Ein Wandlerziel allein erteilt keine Freigabe zur Abschaltung des Netzteils
aus einem Parallelzustand unbekannter Herkunft.

Die Invertersperre muss während der gesamten Überlappung und bis zum
Versand des Wandler-AUS bestätigt bleiben. Nach einer Unterbrechung zählt
erst eine neue vollständige Überlappung. Das anfängliche Netzteil-EIN
begründet bei unbekanntem früherem Versorgungspfad auch über den Schutz-
oder Netzwiederkehrpfad keine eigenständige Abschaltfreigabe. Ein Schutzgrund
muss beim Versand weiterhin vorliegen. Einen nachweislich vor Versand
widerrufenen, bereits gebuchten AUS-Auftrag muss der Manager dauerhaft
stornieren. Nach Neustart darf dessen Buchung einen neuen gültigen Auftrag
nicht sperren. Ein möglicherweise versandter Auftrag bleibt bis zur
qualifizierten Rückmeldung offen.

Die Invertersperre muss bei Beginn der Überlappung qualifiziert sein.
Eine angenommene oder wiederhergestellte Rückmeldung unterbricht den
Nachweis. Unmittelbar vor Versand müssen die aktuellen Sperrwerte bereits
im laufenden Versuch berücksichtigt sein und beide Aktoren weiter unter
der nötigen Schalthoheit stehen. Ein Reload beendet einen noch nicht
versandten gebuchten Auftrag durch dieselbe dauerhafte Stornierung. Der
bewachte gebuchte Wandler-AUS-Auftrag gilt ab Übergabe an den nativen
Ausschalt-Dienst der Aktordomäne als möglicherweise versandt. Die reale
Aktorrückmeldung klärt den Auftrag.

| ID | Verpflichtung | Prüfbarer Fall |
|---|---|---|
| <a id="bm-ener-327"></a>BM-ENER-327 · Wirtschaftlichen Wechsel sperren | Der Battery Manager muss einen wirtschaftlichen Wechsel während der Mindestlaufzeit der zuletzt bestätigt übernommenen Quelle sperren. | Bei wirtschaftlichem Gegenziel nach 29 min 59 s bleibt die Quelle aktiv. Nach 30 min wird das aktuelle Ziel regulär geprüft. Erneute Planung setzt die Laufzeit nicht zurück. |
| <a id="bm-ener-328"></a>BM-ENER-328 · PV-Nachweis für Rückkehr zum Wandler | Der Battery Manager muss einen wirtschaftlich geplanten Wechsel zum DC/DC erst bei über das ganze Messfenster bestätigter PV-Leistung von mindestens 100 W freigeben. | Ein einzelner Leistungssprung oder ein guter Stundenforecast bei PV unter 100 W bleibt gesperrt. |
| <a id="bm-ener-329"></a>BM-ENER-329 · Leistungsreserve für den Wandler | Der Battery Manager muss beim PV-bedingten Wechsel zum DC/DC einen durchgehend nichtnegativen konservativen Batterieleistungswert nach Übernahme der 24-V-Last verlangen. | 90 W Batterieladung bei 100 W nachgewiesener zusätzlicher Wandleraufnahme reichen nicht aus. Nachgewiesene Netzladung oder eine nicht abgrenzbare Ladequelle erteilen keine PV-Freigabe. |
| <a id="bm-ener-330"></a>BM-ENER-330 · Messbare Entladung vor Reservehaltung | Der Battery Manager muss den wirtschaftlichen Wechsel vom DC/DC zum Netzteil zur prognostizierten Reservehaltung sperren, bis die Batterie über das volle Messfenster mit mindestens 50 W entlädt. | Bei geplanter Netzteilphase und weiter ladendem Akku bleibt der Wandler aktiv. Bei stabiler Entladung mit mindestens 50 W wird nach der Mindestlaufzeit regulär geprüft. |
| <a id="bm-ener-331"></a>BM-ENER-331 · Fehlende Messwerte | Der Battery Manager muss bei unvollständiger Evidenz den aktuell bestätigten, versorgungsfähigen Pfad für PV- und Reservehaltungsentscheidungen beibehalten. | Ein Sensor meldet erst 0 W und danach `unavailable`. Nur der zweite Fall unterbricht das Messfenster wegen Datenqualität. Sichere Wiederherstellung bleibt möglich. |
| <a id="bm-ener-332"></a>BM-ENER-332 · Schutz ohne wirtschaftliche Wartezeit | Der Battery Manager muss einen bestehenden Versorgungs- oder Batterieschutzfall in derselben Schutzauswertung behandeln, unabhängig von Mindestlaufzeit und Live-Messfenster. | Netzverlust bei aktivem Netzteil und niedriger SOC bei gültigem Netz werden je einmal eine Sekunde nach bestätigtem Wechsel mit fehlender Live-PV geprüft. Die Schutzfolge beginnt sofort. Die bestehenden Auftrags-, Besitz-, Bestätigungs- und Überlappungsregeln entscheiden über die zulässigen Schaltbefehle. |
| <a id="bm-ener-333"></a>BM-ENER-333 · Messloser Altbestand | Der Battery Manager muss bei Altanlagen ohne zugeordnete Live-Signale das bisherige wirtschaftliche Verhalten beibehalten, bis die neue Stabilisierung ausdrücklich eingerichtet ist. | Migration ohne Zuordnung ändert keinen automatischen Quellenauftrag. Ein späterer Ausfall nach Einrichtung fällt unter BM-ENER-331. |
| <a id="bm-ener-334"></a>BM-ENER-334 · Entscheidungsgrund | Der Battery Manager muss je verworfenem Quellenziel den wirksamen Grund in der Diagnose zeigen. | Wartezeit, PV-Messfenster, Leistungsreserve, unvollständige Evidenz und Schutzvorrang sind im Replay unterscheidbar. |
| <a id="bm-ener-335"></a>BM-ENER-335 · Evidenz während der Überlappung | Der Battery Manager muss vor dem wirtschaftlichen AUS der bisherigen Quelle die Freigabe mit Messwerten der aktuellen Übergangsphase erneut prüfen. | Nach Ziel-EIN zum Wandler gilt die am Ausgangspfad abgeschlossene Vorprüfung für denselben Vorgang. Während der Überlappung wird der bereits übernommene, nachweisbare Wandleranteil kein zweites Mal abgezogen. Bei fehlender eindeutiger Lastzuordnung gilt der volle konservative Abzug. Fällt die PV-Freigabe danach weg, unterbleibt das alte AUS. In Gegenrichtung darf das erwartete Nachlassen der Entladung durch das neu eingeschaltete Netzteil die gültige Vorprüfung alleine nicht entwerten. Ein neues Planziel, fehlende Messwerte oder belastbare Erholung am bisherigen Versorgungspfad verhindern das alte AUS. |
| <a id="bm-ener-336"></a>BM-ENER-336 · Mindestlaufzeit bei Neustart | Der Battery Manager muss nach Neustart eine gespeicherte Restlaufzeit ausschließlich nach erneuter Bestätigung derselben Aktorbindung und Quellenstellung übernehmen. | Eine passende Bestätigung erhält die ursprüngliche Frist. Stimmen Bindung oder Zustand nicht überein, startet eine wirtschaftliche Mindestlaufzeit erst mit dem nach Neustart belegten stabilen Versorgungspfad. Schutz reagiert unverändert sofort. |

### Ladepfad bei einphasigem AC-gekoppeltem ESS

Der Betreiber kann für ein ESS mit PV hinter MultiPlus AC-Out und einem
bekannten Ladepfad auf L1 einen Nachweis anhand der Anschlüsse wählen.
Die saldierte Hauptzählermessung beschreibt dann die Bilanz am Netzanschluss.
Gleichzeitiger Bezug auf einer anderen Phase ist kein Beleg für MultiPlus-Netzladung.
Die Betreiberfreigabe dieses Betriebsmodus bestätigt, dass weitere Ladepfade
außer der überwachten optionalen 48-V-Stützung ausgeschlossen sind.

| ID | Verpflichtung | Prüfbarer Fall |
|---|---|---|
| <a id="bm-ener-337"></a>BM-ENER-337 · AC-Ladepfad zuordnen | Der BM muss vor einer PV-bedingten Wandlerfreigabe im ESS-Modus einen frischen Messwert AC-Out L1 unter 0 W verlangen. | Bei AC-Out 0 W und positivem PV-Messwert bleibt das Messfenster offen. |
| <a id="bm-ener-338"></a>BM-ENER-338 · Bezug am MultiPlus ausschließen | Der BM muss das ESS-Messfenster unterbrechen, sobald AC-In L1 eine positive Leistung meldet. | Ein positiver AC-In-Wert bei saldiert 0 W verwirft die Freigabe und eine laufende Überlappungsfreigabe. |
| <a id="bm-ener-339"></a>BM-ENER-339 · Angeforderte Netzaufnahme ausschließen | Der BM muss im ESS-Modus die PV-Freigabe bei unbekanntem tatsächlichem ESS-Netzsollwert oder positivem Ziel außerhalb des wirksamen Grundsollwerts sperren. Während aktiver Netzladung gilt die Ausnahme nicht. | Der HA-Helfer meldet 0 W, der in Victron wirksame Sollwert beträgt +150 W. Das Fenster läuft nicht an. Dasselbe gilt bei positivem oder unbekanntem zugeordnetem Übersteuerungswert. |
| <a id="bm-ener-340"></a>BM-ENER-340 · Weitere 48-V-Stützung ausschließen | Der BM muss bei konfiguriertem 48-V-Netzteil für die ESS-PV-Freigabe qualifiziertes AUS des Netzteils verlangen. | Alte, ausstehende oder widersprechende Rückmeldung sperrt. Bei optionaler unabhängiger KNX-Rückmeldung zählen nur die konfigurierte Statusadresse und der Absender. |
| <a id="bm-ener-341"></a>BM-ENER-341 · Bilanzschranke im ESS-Modus | Der BM muss im ESS-Modus bei nachgewiesenem Ladepfad die positive Komponente des saldierten Netzbezugs von der Batterieleistungsreserve abziehen. | Bei +260 W Batterieladung, +9 W saldiertem Bezug, AC-In −250 W, AC-Out −500 W, bestätigtem 48-V-AUS und 100 W zusätzlicher Wandlerlast beträgt die konservative Reserve 151 W. |
| <a id="bm-ener-342"></a>BM-ENER-342 · Ausdrückliche Betriebsart | Der BM muss ohne Wahl des ESS-Ladepfads die vorhandene Behandlung des qualifizierten Netzbezugs verwenden. | Fehlende oder später ausgefallene ESS-Nachweise nach Wahl des Modus entwerten die PV-Freigabe. Sie lassen den ESS-Modus nicht in die bisherige Bilanzregel zurückfallen. |
| <a id="bm-ener-343"></a>BM-ENER-343 · Positive Aufnahme des MultiPlus | Der BM muss für den ESS-Ladepfad eine positive Differenz aus AC-In minus AC-Out verlangen. | AC-In −300 W und AC-Out −150 W ergeben eine negative AC-Aufnahme. Ein gleichzeitig gemessener positiver Batteriewert reicht in diesem Fall nicht als PV-Ladenachweis. |

Die Live-Freigabe ergänzt einen aktuellen Plan. Im unten beschriebenen
Betrieb mit zwei automatischen Quellen kann die gestufte Live-Prüfung
eine wirtschaftliche Halteentscheidung korrigieren, etwa bei vollem Akku
und nachgewiesenem Export. Die Messfenster gelten für die
Zielgründe PV-Versorgung und Reservehaltung. Eigenständige Marktentscheidungen
behalten ihre Energienachweise und unterliegen der Mindestlaufzeit ohne die
beiden Messfenster, sofern die stufenweise PV-Übernahme nicht greift.
Bei gekoppelten Netzteilen gilt ab 0.77.9 für freiwillige Abschaltungen
auch bei Markt- und Speicherraumzielen der zusätzliche Nachweis unten.
Notwendiger PV-Speicherraum, ein fehlendes physisch
zulässiges Entnahmebudget, Versorgungs- und Batterieschutz sowie der Ausfall
der versorgenden Quelle werden nach den bestehenden Vorrangregeln bewertet.
Die Mindestlaufzeit bindet nur einen weiterhin zulässigen Versorgungspfad.
Vor dem Abschalten der
bisherigen Quelle gelten weiterhin der echte Aktorstatus, der gültige
Auftrag und die volle Überlappung. Die KNX-Verriegelung wirkt eigenständig.

Zur Schutzabnahme gehören Netzrückkehr bei niedrigem SOC während eines
offenen Wechsels mit Entladesperre vor Netzteil-EIN, Netzausfall bei
ungeklärtem DC/DC-AUS ohne Gegenschalten und Schutzbedarf bei manueller
Schalthoheit. Maßgeblich sind [D1/D2](F-SAFE-TRANSITIONS.md#freigegebene-betreiberentscheidungen-zu-24-v).

**Nachweisstand:** BM-ENER-327 bis 336 sind seit Version 0.73.0 umgesetzt.
BM-ENER-337 bis 343 spezifizieren den zusätzlichen ESS-Nachweis für 0.74.0.
Der historische Gegenlauf prüft die wirtschaftliche Freigabe mit der
produktiven Entscheidungsfunktion. Die
[HA-Vertragstests](../tests/ha/test_dc24_stability.py) prüfen Schutzvorrang,
Messfenster, Neustart und Widerruf in der Überlappung mit virtueller Zeit.
Eine historische Aufzeichnung ohne Schutzereignis kann den Schutzpfad
allein nicht abnehmen.

## Plan und Messwerte je Zweig

Ab 0.77.9 gilt bei aktiver koordinierter Reserve, zugeschalteter Live-Prüfung
und zwei automatisch geführten Netzteilen die folgende Regel für wirtschaftliche
Wechsel. Sie präzisiert die oben beschriebenen Messfenster. Eine geplante
Batterieentnahme und eine allein durch PV begründete Übernahme haben
unterschiedliche Voraussetzungen.

### Planung

Aus dem ersten Zeitintervall des veröffentlichten Plans berechnet der
Manager den nativen 48-V-Bedarf, den 24-V-Bedarf am Wandlereingang und
die erwartete nutzbare Solarleistung. Alle drei Werte sind Leistungen in W,
auch bei angebrochenen Stunden. Der Wandlerbedarf ist die erwartete
Schienenleistung geteilt durch den Wirkungsgrad des DC/DC-Wandlers.
Für beide Wechselrichtungen muss die Schienenlast zur zulässigen
Ausgangsleistung der Zielquelle passen. Zusätzlich gilt die konfigurierte
Obergrenze für den Wandlereingang. Die Solarbilanz berücksichtigt
Hausverbrauch, zusätzliche Lasten, geplante Einspeisung, Ladeleistung,
Standby-Verbrauch und Umwandlungsverluste.

Bei gleichem Netzbezug und solar gedeckter Last kann der Plan die
48-V-Anforderung aufheben, wenn das Netzteil nichts liefert und die
24-V-Versorgung am Netz bestehen bleibt. Für eine durch die Reserveplanung
zugelassene Batteriephase ist kein PV-Ladenachweis erforderlich. Ein hoher
SOC allein ist keine pauschale Entladefreigabe.

### Gestufte Übernahme

1. **48 V prüfen.** Bleibt 24 V am Netz, muss die Solarleistung zuerst den
   nativen Bedarf tragen. Die Batteriemessung enthält bereits den Bedarf
   eines laufenden Wandlers. Positiver Netzbezug mindert den Nachweis.
   Das ESS muss einen plausiblen solaren Ladepfad ohne Netzladeziel melden.
2. **48 V bestätigen.** Nach dem Abschaltauftrag zählen erst die bestätigte
   Quellenstellung und neue Messwerte. Eine verspätete Rückmeldung darf
   weder einen weiteren Auftrag auslösen noch die Frist verlängern.
   Bleibt die Versorgung der nativen Last stabil, ist 48 V aus und 24 V an
   ein zulässiger Dauerzustand.
3. **24 V separat prüfen.** Für den Wechsel auf den Wandler muss der Plan
   beide Lasten tragen oder die unten beschriebene ESS-Live-Prüfung greifen.
   Die gemessene verbleibende Leistung muss den zusätzlichen Wandlerbedarf
   abdecken. Im ESS ist dafür eine unabhängige
   48-V-AUS-Rückmeldung erforderlich. Die bestehende Überlappung und
   Mindestlaufzeit gelten weiter. Bei konfigurierter KNX-Rückmeldung kann
   der Manager die Statusadresse vor Ablauf der 15-minütigen Gültigkeit
   mit `knx.read` abfragen. Die erste Auffrischung ist drei Minuten vor
   Ablauf möglich, eine Wiederholung frühestens nach zwei Minuten. Nur
   eingehende Meldungen von der konfigurierten Adresse und dem passenden
   Absender gelten als Nachweis. Die Abfrage selbst erteilt keine Freigabe.
   Vor dem Zuschalten des Wandlers muss die Gültigkeit noch für die
   vorgesehene Überlappung reichen.
4. **Bei voller Batterie** kann nachgewiesener PV-Export statt zusätzlicher
   Ladung zählen. Der Nachweis berücksichtigt die Grenzen des Ladepfads,
   Eigenbedarf und Wirkungsgrad. Bei 0 W Ladung ohne belegten Überschuss
   gibt es daraus keine Freigabe.

Beispiel mit 35 W nativem Bedarf und 93 W am 24-V-Ausgang. Bei 93 %
Wandlerwirkungsgrad braucht der Wandler 100 W. Für 48 V allein gilt bei
weiterlaufendem Netzteil für 24 V der native Bedarf. Für beide Lasten sind
135 W am Bus erforderlich. Ein Wandler mit 525 W Obergrenze braucht dafür
keine dauerhafte Reserve von 525 W.

### Abweichungen und Rückkehr

Bei einer geplanten Batteriephase zählt die erlaubte Nettoentnahme an den
Batterieklemmen einschließlich einer vorgesehenen AC-Abgabe. Die Steuerung
rechnet die Speicherenergien mit den Lade- und Entladewirkungsgraden auf
diese Messgrenze um. Eine Entladung oberhalb der erlaubten Leistung zuzüglich
5 W Messband ist ein Hinweis auf eine Abweichung. Beim Phasenwechsel zählt die
alte planmäßige Entladung nicht als Fehlzeit.

Für eine wirtschaftliche PV-Entscheidung zählt die Dauer der passenden
Leistungsbilanz in einem 15-Minuten-Fenster. Mindestens zehn Minuten müssen
die Richtung bestätigen. Ein Wasserkocher mit 2 kW für drei Minuten
beeinflusst Energie und SOC. Durch seine hohe Leistung erhält er bei der
Quellenentscheidung kein höheres Gewicht als jede andere dreiminütige
Abweichung. Fällt die Leistung genau vor dem Abschaltauftrag ab,
wartet die Freigabe auf eine aktuelle passende Messung. Eine kurze
Spitze mit anschließender Erholung zählt nicht zum Beginn eines späteren
Defizits. Bei einem länger anhaltenden ungeplanten Defizit soll zunächst
das 24-V-Netzteil übernehmen. Erst wenn die native Last weiterhin nicht
gedeckt ist, wird auch 48 V über die Spannungsregelung angefordert.

Nach einer Überlast während einer geplanten Batteriephase kann sich die
zusätzliche AC-Last nach der Invertersperre ins Netz verlagern. In diesem
Fall prüft der Manager auch den gemessenen Netzbezug. Er berücksichtigt
den erwarteten Hausbedarf, zusätzliche Lasten und die Netzteilaufnahme.
Der Ablauf der Mindestlaufzeit allein erlaubt keinen erneuten Versuch,
solange der Mehrbedarf weiter besteht. Der Rückweg in den Batteriebetrieb
erfordert eine Erholung über das Bewertungsfenster. Eine davon unabhängige
solare Deckung kann den Wechsel ebenfalls erlauben.

Fehlende oder zu alte Daten unterbrechen den Nachweis. Die Höchstdauer
für den 48-V-Versuch beträgt 17 Minuten einschließlich Rückmeldung.
Nach einem gescheiterten Versuch gilt eine Sperre von 30 Minuten. Eine
unveränderte Bindung erhält die Sperre über den Neustart. Ein abgebrochener
Versuch startet sie neu. Messzeiten werden nach einem Neustart neu aufgebaut.
Manuelle Schalthoheit, Netzverlust, SOC-Schutz und elektrische Spannungsgrenzen
sind von der wirtschaftlichen Zeitbewertung unabhängig.


## Lastabhängige Quellenwahl ab 0.92.0

Im automatisch geführten, AC-gekoppelten ESS mit Zweigplan gilt für
wirtschaftliche PV-Wechsel zusätzlich BM-ENER-328/329/339/341. Eine gültige
Grundvorgabe von 20 W erlaubt genau diese positive ESS-Rückmeldung.
Positive Übersteuerung, ein höheres Ziel, aktive Netzladung und fehlende
Nachweise sperren. Auch bei zulässigem Ziel zählt die gesamte gemessene
Bezugsleistung gegen die Reserve.

Bei eingeschaltetem 24-V-Netzteil darf ein belastbarer Live-Überschuss
eine pessimistische Solarprognose überstimmen. Der Plan muss gültig sein.
Erforderlich bleiben bestätigtes 48-V-AUS, der solare Ladepfad, ausreichende
Restleistung, Leistungsgrenzen und die Prüfung bis zum Ende der Überlappung.
Ein kurzer Ausschlag genügt nicht. Die 48-V-Vorprüfung bleibt eigenständig.

Bei gleicher 24-V-Ausgangslast zählen die AC-Aufnahme des Netzteils und
die zusätzliche AC-Aufnahme von Ladegerät und Wandler. Gemessene
Wirkungsgrade gelten nur für vergleichbare Lasten. Ein eigener Opt-in
erlaubt die Auswertung der Messpaare. Ohne geeignete Messung gelten
kenntlich gemachte Konfigurationswerte. Der Wandler erreicht höchstens
95 % im Vergleich und bei der Reserveberechnung. Sind beide Pfade ohne
Messpunkte mit dem neutralen Wert 1,0 konfiguriert, entfällt allein die
wirtschaftliche Sperre.
Kleine Unterschiede rechtfertigen im normalen Ladebetrieb keinen Wechsel.
Bei hohem SOC und reichlicher Solarleistung oder bei voller Batterie mit
belegtem Export erhält der Wandler Vorrang. Ein laufender Wandler bleibt
bis zum belegten Bedarf des Netzteils aktiv. Die Regel ist unabhängig
vom Kalendermonat. Schutz, geplante Batteriephasen, Mindestlaufzeit und
manuelle Übernahme behalten Vorrang.

### Auslegung und Nachweis

Die 24-V-Prüfung nutzt das vorhandene Zeitfenster (zehn von 15 Minuten
und aktuell passende Messung) sowie 30 Minuten Mindestlaufzeit. Bei
fehlender Plandeckung fordert sie 50 W zusätzliche Reserve nach Abzug
von Bezug und Wandlerlast oder belegten Export bei voller Batterie.
Der KNX-Status darf auch für diese Prüfung rechtzeitig angefragt werden.
Ein Wechsel vom Netzteil zum Wandler lohnt ab 2 W weniger AC-Aufnahme.
Bei mindestens 80 % SOC und mindestens 200 W verbleibender Ladeleistung
oder belegtem Export am Ladeende hat PV-Nutzung Vorrang. Beim Ausbleiben
der Freigabe gilt die bisherige Rückkehrregel mit Defizitfenster.

Ein- und Ausgangsmesser müssen unterschiedliche, aktuelle Leistungen der
bestätigten Einzelquelle liefern. Vergleichbare Lastpunkte werden nur
im laufenden Betrieb vorgehalten. Für den inaktiven Pfad ist damit eine
zuvor beobachtete Effizienz nutzbar. Neue Zuordnungen oder Neustart
verwerfen die Stichproben. Die Live-Reserve darf durch eine Messung
gegenüber dem erforderlichen Planbedarf nicht kleiner angesetzt werden.
Am Planlastpunkt und am gemessenen Lastpunkt wird die benötigte
Wandleraufnahme getrennt bestimmt. Es gilt der größte Bedarf. Auch beim
wirtschaftlichen Rückwechsel muss das Netzteil die gemessene Last tragen
können. Bei fehlender eindeutiger Rückmeldung darf die Diagnose keine
alte Freigabe zeigen. Nur der eigene Auftrag der laufenden Umschaltung
darf bei der Prüfung der physischen Überlappung als solcher gelten.
Ein qualifiziert unerfülltes Wandler-EIN bleibt nach den
[KNX-Wiederholungsregeln](F-SAFE-TRANSITIONS.md#wiederaufnahme-nach-unbestätigtem-knx-ein)
erneut zulässig. Solange beide Quellen beitragen, bleibt der letzte
Einzelbedarf die Untergrenze. Ein höherer, gemessener Ausgangsbeitrag
der bisherigen Quelle ist bis zum AUS zu beachten. Messpaare aus
der Überlappung liefern keinen Wirkungsgrad.
Das Ladegerät läuft bei AC-PV-Ladung bereits, deshalb zählt seine
zusätzliche Aufnahme ohne erneuten Standby-Abzug. Der Pfad durchläuft
keinen zusätzlichen Batteriezyklus.

Die Abnahme prüft mit virtueller Zeit Grundbezug, Übersteuerung und
Messausfall, die Verluste beider Pfade, eine zu niedrige Prognose,
Überschuss bei hohem Ladestand und den Widerruf vor dem Netzteil-AUS.
