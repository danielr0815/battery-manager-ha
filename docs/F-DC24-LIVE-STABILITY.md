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

**Nachweisstand:** Fachlich freigegeben und in Version 0.73.0 umgesetzt.
Der historische Gegenlauf prüft die wirtschaftliche Freigabe mit der
produktiven Entscheidungsfunktion. Die
[HA-Vertragstests](../tests/ha/test_dc24_stability.py) prüfen Schutzvorrang,
Messfenster, Neustart und Widerruf in der Überlappung mit virtueller Zeit.
Eine historische Aufzeichnung ohne Schutzereignis kann den Schutzpfad
allein nicht abnehmen.
