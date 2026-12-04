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
| <a id="bm-ener-339"></a>BM-ENER-339 · Angeforderte Netzaufnahme ausschließen | Der BM muss im ESS-Modus die PV-Freigabe bei positivem oder unbekanntem tatsächlichem ESS-Netzsollwert sperren. | Der HA-Helfer meldet 0 W, der in Victron wirksame Sollwert beträgt +150 W. Das Fenster läuft nicht an. Dasselbe gilt bei positivem oder unbekanntem zugeordnetem Übersteuerungswert. |
| <a id="bm-ener-340"></a>BM-ENER-340 · Weitere 48-V-Stützung ausschließen | Der BM muss bei konfiguriertem 48-V-Netzteil für die ESS-PV-Freigabe qualifiziertes AUS des Netzteils verlangen. | Alte, ausstehende oder widersprechende Rückmeldung sperrt. Bei optionaler unabhängiger KNX-Rückmeldung zählen nur die konfigurierte Statusadresse und der Absender. |
| <a id="bm-ener-341"></a>BM-ENER-341 · Bilanzschranke im ESS-Modus | Der BM muss im ESS-Modus bei nachgewiesenem Ladepfad die positive Komponente des saldierten Netzbezugs von der Batterieleistungsreserve abziehen. | Bei +260 W Batterieladung, +9 W saldiertem Bezug, AC-In −250 W, AC-Out −500 W, bestätigtem 48-V-AUS und 100 W zusätzlicher Wandlerlast beträgt die konservative Reserve 151 W. |
| <a id="bm-ener-342"></a>BM-ENER-342 · Ausdrückliche Betriebsart | Der BM muss ohne Wahl des ESS-Ladepfads die vorhandene Behandlung des qualifizierten Netzbezugs verwenden. | Fehlende oder später ausgefallene ESS-Nachweise nach Wahl des Modus entwerten die PV-Freigabe. Sie lassen den ESS-Modus nicht in die bisherige Bilanzregel zurückfallen. |
| <a id="bm-ener-343"></a>BM-ENER-343 · Positive Aufnahme des MultiPlus | Der BM muss für den ESS-Ladepfad eine positive Differenz aus AC-In minus AC-Out verlangen. | AC-In −300 W und AC-Out −150 W ergeben eine negative AC-Aufnahme. Ein gleichzeitig gemessener positiver Batteriewert reicht in diesem Fall nicht als PV-Ladenachweis. |

Die Live-Freigabe ergänzt ein aktuelles zulässiges Planziel. Sie erteilt
keinen eigenen wirtschaftlichen Schaltauftrag. Die Messfenster gelten für die
Zielgründe PV-Versorgung und Reservehaltung. Eigenständige Marktentscheidungen
behalten ihre Energienachweise und unterliegen der Mindestlaufzeit ohne die
beiden Messfenster. Notwendiger PV-Speicherraum, ein fehlendes physisch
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
